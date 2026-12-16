"""Read local Codex activity and provide canonical v2 entities plus legacy v1 adapters.

All timestamps exposed by parsers and APIs are Unix seconds (float/int).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pricing import DEFAULT_CATALOG, PriceCatalog
from schema import (
    AVAIL_AMBIGUOUS,
    AVAIL_NOT_RECORDED,
    AVAIL_PRESENT,
    PROVENANCE_ASSOCIATED,
    PROVENANCE_DERIVED,
    PROVENANCE_RECORDED,
    PROVENANCE_UNAVAILABLE,
    UNKNOWN_PROJECT_ID,
    UNKNOWN_PROJECT_NAME,
    ContentRecord,
    ModelStepRecord,
    ProjectRecord,
    QuotaSnapshotRecord,
    SessionRecord,
    SourceRecord,
    ToolCallRecord,
    ToolResultRecord,
    TurnRecord,
    build_validated_usage,
    categorize_tool,
    is_valid_nonneg_int,
    make_project_id,
    make_source_id,
    normalize_workspace_path,
    safe_id_token,
)

CODEX_PARSER_VERSION = "2.0.0"

PRICES = DEFAULT_CATALOG.legacy_raw
COUNTERS = ("fresh", "cached", "output", "reason")
FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")

_EXIT_CODE_RE = re.compile(r"(?:^|\n)Exit code:\s*(-?\d+)\b")
_WALL_TIME_RE = re.compile(r"(?:^|\n)Wall time:\s*([0-9]+(?:\.[0-9]+)?)\s*seconds?\b")


@dataclass
class ParsedSourceBundle:
    provider_id: str
    parser_version: str
    source: SourceRecord
    projects: dict[str, ProjectRecord] = field(default_factory=dict)
    sessions: list[SessionRecord] = field(default_factory=list)
    turns: list[TurnRecord] = field(default_factory=list)
    steps: list[ModelStepRecord] = field(default_factory=list)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    tool_results: list[ToolResultRecord] = field(default_factory=list)
    contents: dict[str, ContentRecord] = field(default_factory=dict)
    quota_snapshots: list[QuotaSnapshotRecord] = field(default_factory=list)
    legacy_rows: list[dict[str, Any]] = field(default_factory=list)
    legacy_limits: dict[str, dict[str, Any]] = field(default_factory=dict)
    legacy_errors: int = 0


def timestamp(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value / 1000 if value > 1e11 else value)
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    return 0.0


def prompt(session: str, index: int, at: float, text: str = "", project: str = "", agent: bool = False) -> dict[str, Any]:
    return dict(
        id=f"{session}.{index}",
        session=session,
        at=at,
        text=text,
        project=project,
        agent=agent,
        steps=[],
        model="Unknown",
        elapsed=None,
        window=None,
    )


def add_step(
    row: dict[str, Any],
    at: float,
    model: str,
    calls: list[list[str]],
    fresh: int,
    cached: int,
    output: int,
    reason: int,
    catalog: PriceCatalog = DEFAULT_CATALOG,
) -> None:
    res = catalog.price_step(model, fresh, cached, output, timestamp=at, scenario="historical")
    priced = res.status == "priced"
    row["steps"].append(
        dict(
            at=at,
            model=model,
            calls=calls,
            fresh=fresh,
            cached=cached,
            output=output,
            reason=reason,
            cost=res.amount_float if priced else None,
            saved=res.saved_float if priced else None,
            input_cost=res.input_float if priced and res.input_float is not None else 0,
            cache_cost=res.cache_float if priced and res.cache_float is not None else 0,
        )
    )


def summarize(row: dict[str, Any]) -> dict[str, Any]:
    steps = row["steps"]
    summary = {k: v for k, v in row.items() if k != "steps"}
    summary.update({k: sum(s[k] for s in steps) for k in COUNTERS})
    summary["count"] = len(steps)
    summary["tools"] = sum(len(s["calls"]) for s in steps)
    summary["input_cost"] = sum(s.get("input_cost", 0) for s in steps)
    summary["cache_cost"] = sum(s.get("cache_cost", 0) for s in steps)
    summary["missing"] = sum(s["cost"] is None for s in steps)
    for k in ("cost", "saved"):
        summary[k] = sum(s[k] or 0 for s in steps) if summary["missing"] < len(steps) else None
    summary["peak"] = max((s["fresh"] + s["cached"] for s in steps), default=0)
    summary["models"] = list(dict.fromkeys(s["model"] for s in steps)) or [row["model"]]
    summary["model"] = summary["models"][0]
    summary["text"] = row["text"][:500]
    if len(summary["models"]) > 1:
        summary["by_model"] = [
            summarize(dict(row, steps=[s for s in steps if s["model"] == model]))
            for model in summary["models"]
        ]
    return summary


def extract_call_details(name: str, raw: Any) -> tuple[str, str, str, str, str]:
    """Return `(original_name, display_name, category, target_preview, full_args_text)`."""
    original_name = str(name or "tool")
    display_name = original_name
    if isinstance(raw, str):
        full_args_text = raw
        try:
            args = json.loads(raw)
        except ValueError:
            args = {}
    elif raw is None:
        full_args_text = ""
        args = {}
    else:
        try:
            full_args_text = json.dumps(raw, ensure_ascii=False)
        except TypeError:
            full_args_text = str(raw)
        args = raw

    target: Any = ""
    if isinstance(args, dict):
        for key in (
            "cmd",
            "command",
            "CommandLine",
            "path",
            "file_path",
            "Path",
            "AbsolutePath",
            "TargetFile",
            "DirectoryPath",
            "SearchPath",
            "query",
            "queries",
            "url",
            "Url",
            "target",
        ):
            if args.get(key):
                target = args[key]
                break
    if isinstance(target, list):
        target = " ".join(map(str, target))
    raw_str = full_args_text
    if not target and ("*** Begin Patch" in raw_str or display_name == "apply_patch"):
        paths = re.findall(r"\*\*\* (?:Update|Add|Delete) File:\s*([^\r\n`]+)", raw_str)
        if paths:
            display_name, target = "apply_patch", ", ".join(paths)
    if not target and display_name == "exec":
        cmd = re.search(r"\bcmd\s*:\s*([\x22\x27\x60])(.+?)\1", raw_str, re.S)
        if cmd:
            display_name, target = "shell", cmd[2]
        else:
            tool = re.search(r"tools\.([\w_]+)", raw_str)
            if tool:
                display_name = tool[1].split("__")[-1]
            target = raw_str

    preview = " ".join(str(target).split())[:320]
    category = categorize_tool(display_name if original_name == "exec" and display_name != "exec" else original_name)
    return original_name, display_name, category, preview, full_args_text


def call_label(name: str, raw: Any) -> list[str]:
    _, display_name, _, preview, _ = extract_call_details(name, raw)
    return [display_name, preview]


def _extract_tool_output_details(raw_output: Any) -> tuple[str, str, int | None, str, float | None, str, bool | None, str | None]:
    """Extract verbatim text plus evidenced exit code, duration, and error metadata without guessing."""
    exit_code: int | None = None
    exit_prov = PROVENANCE_UNAVAILABLE
    duration_ms: float | None = None
    dur_prov = PROVENANCE_UNAVAILABLE
    is_error: bool | None = None
    error_preview: str | None = None

    if raw_output is None:
        return "", "", None, exit_prov, None, dur_prov, None, None

    if isinstance(raw_output, str):
        full_text = raw_output
        parsed_obj: Any = None
        if raw_output.lstrip().startswith("{"):
            try:
                parsed_obj = json.loads(raw_output)
            except ValueError:
                parsed_obj = None
    elif isinstance(raw_output, list):
        parts = []
        for item in raw_output:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or json.dumps(item, ensure_ascii=False)))
            else:
                parts.append(str(item))
        full_text = "\n".join(parts)
        parsed_obj = None
    elif isinstance(raw_output, dict):
        parsed_obj = raw_output
        full_text = json.dumps(raw_output, ensure_ascii=False)
    else:
        full_text = str(raw_output)
        parsed_obj = None

    preview_source = full_text
    if isinstance(parsed_obj, dict):
        meta = parsed_obj.get("metadata")
        if isinstance(meta, dict):
            ec = meta.get("exit_code")
            if isinstance(ec, int) and not isinstance(ec, bool):
                exit_code = ec
                exit_prov = PROVENANCE_RECORDED
                is_error = ec != 0
            dur_s = meta.get("duration_seconds")
            dur_m = meta.get("duration_ms")
            if isinstance(dur_m, (int, float)) and not isinstance(dur_m, bool) and dur_m >= 0:
                duration_ms = float(dur_m)
                dur_prov = PROVENANCE_RECORDED
            elif isinstance(dur_s, (int, float)) and not isinstance(dur_s, bool) and dur_s >= 0:
                duration_ms = float(dur_s) * 1000.0
                dur_prov = PROVENANCE_RECORDED
        if isinstance(parsed_obj.get("output"), str):
            preview_source = parsed_obj["output"]
        if isinstance(parsed_obj.get("is_error"), bool):
            is_error = parsed_obj["is_error"]
        if isinstance(parsed_obj.get("error"), str) and parsed_obj["error"].strip():
            is_error = True
            error_preview = " ".join(parsed_obj["error"].split())[:200]

    if exit_code is None:
        m_ec = _EXIT_CODE_RE.search(preview_source[:400])
        if m_ec:
            try:
                exit_code = int(m_ec.group(1))
                exit_prov = PROVENANCE_DERIVED
                if is_error is None:
                    is_error = exit_code != 0
            except ValueError:
                pass

    if duration_ms is None:
        m_wt = _WALL_TIME_RE.search(preview_source[:400])
        if m_wt:
            try:
                duration_ms = float(m_wt.group(1)) * 1000.0
                dur_prov = PROVENANCE_DERIVED
            except ValueError:
                pass

    preview = " ".join(preview_source.split())[:320]
    if is_error and not error_preview:
        error_preview = preview[:200] if preview else (f"Exit code {exit_code}" if exit_code is not None else None)

    return full_text, preview, exit_code, exit_prov, duration_ms, dur_prov, is_error, error_preview


def _usage_tuple_if_complete(d: dict[str, Any] | None) -> tuple[int, int, int, int] | None:
    if not isinstance(d, dict):
        return None
    vals: list[int] = []
    for k in FIELDS:
        v = d.get(k, 0)
        if not is_valid_nonneg_int(v):
            return None
        vals.append(int(v))
    return (vals[0], vals[1], vals[2], vals[3])


def _extract_raw_codex_usage(d: dict[str, Any]) -> tuple[dict[str, Any], Any, Any, Any, Any]:
    """Preserve explicit presence vs absence/null in Codex JSON usage objects."""
    raw = {k: d[k] for k in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens") if k in d}
    inp = d["input_tokens"] if "input_tokens" in d else None
    cached = d["cached_input_tokens"] if "cached_input_tokens" in d else None
    out = d["output_tokens"] if "output_tokens" in d else None
    reason = d["reasoning_output_tokens"] if "reasoning_output_tokens" in d else None
    return raw, inp, cached, out, reason


def parse_codex_file(
    path: Path,
    *,
    catalog: PriceCatalog = DEFAULT_CATALOG,
    generation: str = "",
) -> ParsedSourceBundle:
    now = time.time()
    source_id = make_source_id("codex", str(path))
    gen = generation or "0"
    source = SourceRecord(
        id=source_id,
        provider_id="codex",
        private_locator=str(path),
        generation=gen,
        status="ok",
        last_scan_at=now,
        last_success_at=now,
        last_success_generation=gen,
    )
    bundle = ParsedSourceBundle(
        provider_id="codex",
        parser_version=CODEX_PARSER_VERSION,
        source=source,
    )

    raw_bytes = path.read_bytes()
    raw_lines = raw_bytes.splitlines(keepends=True)

    # Pass 1: Decode JSONL into ordered source events, separating partial trailing EOF line from corrupt mid-file lines.
    events: list[tuple[int, float, str, dict[str, Any]]] = []
    for idx, line in enumerate(raw_lines):
        stripped = line.strip()
        if not stripped:
            continue
        is_last = idx == len(raw_lines) - 1
        has_newline = line.endswith((b"\n", b"\r"))
        try:
            rec = json.loads(stripped)
        except ValueError:
            if is_last and not has_newline:
                source.pending_partial_lines += 1
                source.status = "partial"
                source.diagnostics.append(f"line_{idx + 1}:pending_partial_eof_line")
            else:
                source.invalid_records += 1
                source.diagnostics.append(f"line_{idx + 1}:malformed_json")
            continue
        if not isinstance(rec, dict) or not isinstance(rec.get("payload"), dict):
            continue
        try:
            at = timestamp(rec.get("timestamp"))
        except (ValueError, TypeError, OverflowError):
            source.invalid_records += 1
            source.diagnostics.append(f"line_{idx + 1}:invalid_timestamp")
            continue
        t = str(rec.get("type") or "")
        events.append((idx + 1, at, t, rec["payload"]))

    # Pre-index usage observations for mathematically sound reconciliation lookahead
    usage_event_indices: list[tuple[int, str, dict[str, Any]]] = []
    for ev_i, (_, _, t, p) in enumerate(events):
        if t == "token_usage_record" and isinstance(p.get("usage"), dict):
            usage_event_indices.append((ev_i, "explicit", p))
        elif t == "event_msg" and p.get("type") == "token_count":
            info = p.get("info") or {}
            if isinstance(info, dict) and (info.get("total_token_usage") or info.get("last_token_usage")):
                usage_event_indices.append((ev_i, "snapshot", p))

    usage_pos_by_ev: dict[int, int] = {ev_i: pos for pos, (ev_i, _, _) in enumerate(usage_event_indices)}

    def next_snapshot_total_after(u_pos: int) -> tuple[int, int, int, int] | None:
        for _, kind_u, pay_u in usage_event_indices[u_pos + 1 :]:
            if kind_u == "snapshot":
                tot = (pay_u.get("info") or {}).get("total_token_usage")
                return _usage_tuple_if_complete(tot)
        return None

    # Session & workspace tracking
    raw_session_id = path.stem
    current_cwd: str | None = None
    norm_ws, proj_display = normalize_workspace_path(None)
    current_proj_id = UNKNOWN_PROJECT_ID
    origin = "user"
    parent_session_id: str | None = None
    parent_link_prov = PROVENANCE_UNAVAILABLE
    current_model = "Unknown"
    current_effort: str | None = None
    current_window: int | None = None

    def register_project(cwd_val: str | None) -> tuple[str, str]:
        n_ws, d_name = normalize_workspace_path(cwd_val)
        pid = make_project_id(n_ws)
        is_unk = pid == UNKNOWN_PROJECT_ID
        if pid not in bundle.projects:
            bundle.projects[pid] = ProjectRecord(
                id=pid,
                display_name=d_name,
                normalized_workspace_key=n_ws,
                is_unknown=is_unk,
                provider_ids=["codex"],
                provenance=PROVENANCE_UNAVAILABLE if is_unk else PROVENANCE_RECORDED,
            )
        return pid, ("" if is_unk else d_name)

    register_project(None)

    def add_content(content_id: str, kind: str, text: str | None, mime: str = "text/plain", preview_limit: int = 500) -> ContentRecord:
        if text is None:
            rec = ContentRecord(
                id=content_id,
                provider_id="codex",
                source_id=source_id,
                source_generation=gen,
                kind=kind,
                mime_type=mime,
                preview="",
                full_text=None,
                char_length=None,
                byte_length=None,
                availability=AVAIL_NOT_RECORDED,
                completeness="unavailable",
            )
        else:
            b_len = len(text.encode("utf-8", "surrogatepass"))
            prev = text[:preview_limit] if kind in ("prompt", "assistant") else " ".join(text.split())[:preview_limit]
            rec = ContentRecord(
                id=content_id,
                provider_id="codex",
                source_id=source_id,
                source_generation=gen,
                kind=kind,
                mime_type=mime,
                preview=prev,
                full_text=text,
                char_length=len(text),
                byte_length=b_len,
                availability=AVAIL_PRESENT,
                completeness="full",
            )
        bundle.contents[content_id] = rec
        return rec

    # Scan `session_meta` upfront if present at top so session ID is stable across all turns
    for _, _, t, p in events:
        if t == "session_meta":
            raw_session_id = str(p.get("id") or raw_session_id)
            if p.get("cwd"):
                current_cwd = str(p["cwd"])
                current_proj_id, proj_display = register_project(current_cwd)
            is_sub = (
                p.get("thread_source") == "subagent"
                or "subagent" in str(p.get("source") or "").lower()
            )
            origin = "subagent" if is_sub else "user"
            raw_parent = p.get("parent_session_id") or p.get("parent_thread_id") or p.get("parent_id")
            if isinstance(raw_parent, str) and raw_parent.strip():
                parent_session_id = f"codex:session:{safe_id_token(raw_parent)}"
                parent_link_prov = PROVENANCE_RECORDED
            break

    session_token = safe_id_token(raw_session_id, str(path.name))
    canonical_session_id = f"codex:session:{session_token}"

    # Per-turn state
    active_turn: TurnRecord | None = None
    active_legacy_row: dict[str, Any] | None = None
    active_turn_has_raw_prompt = False
    active_turn_raw_prompt = ""
    pending_calls: list[ToolCallRecord] = []
    pending_legacy_calls: list[list[str]] = []
    turn_calls_by_source_id: dict[str, ToolCallRecord] = {}
    turn_unmatched_no_id_calls: list[ToolCallRecord] = []
    pending_assistant_texts: list[str] = []

    turns_all: list[tuple[TurnRecord, dict[str, Any], bool]] = []

    def open_turn(at_ts: float) -> tuple[TurnRecord, dict[str, Any]]:
        nonlocal active_turn, active_legacy_row, active_turn_has_raw_prompt, active_turn_raw_prompt
        nonlocal pending_calls, pending_legacy_calls, turn_calls_by_source_id, turn_unmatched_no_id_calls, pending_assistant_texts
        idx = len(turns_all)
        turn_id = f"codex:turn:{session_token}:{idx}"
        leg_row = prompt(raw_session_id, idx, at_ts, project=proj_display, agent=(origin == "subagent"))
        leg_row["model"] = current_model
        if current_effort:
            leg_row["effort"] = current_effort
        if current_window:
            leg_row["window"] = current_window
        t_rec = TurnRecord(
            id=turn_id,
            legacy_id=leg_row["id"],
            provider_id="codex",
            source_id=source_id,
            session_id=canonical_session_id,
            legacy_session_id=raw_session_id,
            project_id=current_proj_id,
            project_name=bundle.projects[current_proj_id].display_name,
            order=idx,
            origin=origin,
            prompt_preview="",
            prompt_content_id=None,
            prompt_availability=AVAIL_NOT_RECORDED,
            started_at=at_ts,
            completed_at=None,
            elapsed_ms=None,
            elapsed_provenance=PROVENANCE_UNAVAILABLE,
            first_token_ms=None,
            first_token_provenance=PROVENANCE_UNAVAILABLE,
            status="incomplete",
            effort=current_effort,
            context_window=current_window,
            primary_model=current_model,
        )
        active_turn = t_rec
        active_legacy_row = leg_row
        active_turn_has_raw_prompt = False
        active_turn_raw_prompt = ""
        pending_calls = []
        pending_legacy_calls = []
        turn_calls_by_source_id = {}
        turn_unmatched_no_id_calls = []
        pending_assistant_texts = []
        turns_all.append((t_rec, leg_row, False))
        return t_rec, leg_row

    def finalize_open_turn_orphans() -> None:
        nonlocal pending_calls, pending_legacy_calls, pending_assistant_texts
        if active_turn is not None and pending_calls:
            for c in pending_calls:
                c.step_id = None
                c.association_kind = "orphan"
                if c.id not in active_turn.orphan_call_ids:
                    active_turn.orphan_call_ids.append(c.id)
            pending_calls = []
            pending_legacy_calls = []
        if active_turn is not None and pending_assistant_texts and active_turn.step_ids:
            last_step_id = active_turn.step_ids[-1]
            for st in reversed(bundle.steps):
                if st.id == last_step_id and st.assistant_content_id is None:
                    joined = "\n\n".join(pending_assistant_texts)
                    cid = f"{st.id}:assistant"
                    add_content(cid, "assistant", joined, "text/plain", 500)
                    st.assistant_content_id = cid
                    break
        pending_assistant_texts = []

    # Reconciliation state across the session file
    seen_response_ids: dict[str, dict[str, Any]] = {}
    baseline_total: tuple[int, int, int, int] | None = None
    unmatched_explicit: list[tuple[int, int, int, int]] = []
    suppressed_explicit_ev_indices: set[int] = set()

    for ev_i, (line_no, at, t, p) in enumerate(events):
        try:
            kind = p.get("type")

            if t == "session_meta":
                if p.get("cwd"):
                    current_cwd = str(p["cwd"])
                    current_proj_id, proj_display = register_project(current_cwd)
                continue

            if t == "event_msg" and kind == "task_started":
                finalize_open_turn_orphans()
                if p.get("model_context_window") and is_valid_nonneg_int(p.get("model_context_window")):
                    current_window = int(p["model_context_window"])
                t_rec, leg_row = open_turn(at)
                if p.get("model_context_window") is not None:
                    leg_row["window"] = p.get("model_context_window")
                    if is_valid_nonneg_int(p.get("model_context_window")):
                        t_rec.context_window = int(p["model_context_window"])
                continue

            if t == "turn_context":
                if p.get("model"):
                    current_model = str(p["model"])
                if p.get("cwd"):
                    current_cwd = str(p["cwd"])
                    current_proj_id, proj_display = register_project(current_cwd)
                if "effort" in p and p.get("effort") is not None:
                    current_effort = str(p["effort"])
                if active_turn is not None and active_legacy_row is not None:
                    active_legacy_row.update(model=current_model, project=proj_display, effort=p.get("effort"))
                    active_turn.project_id = current_proj_id
                    active_turn.project_name = bundle.projects[current_proj_id].display_name
                    active_turn.effort = current_effort
                    if not active_turn.step_ids:
                        active_turn.primary_model = current_model
                continue

            # User prompt events (with mirrored user_message / item_completed deduplication)
            user_msg: str | None = None
            if t == "event_msg" and kind == "item_completed":
                item = p.get("item") or {}
                if isinstance(item, dict) and item.get("type") == "UserMessage":
                    content_parts = item.get("content") or []
                    if isinstance(content_parts, list):
                        user_msg = "\n".join(
                            str(part.get("text", "")) for part in content_parts if isinstance(part, dict)
                        )
                elif isinstance(item, dict) and item.get("type") in ("AgentMessage", "AssistantMessage"):
                    content_parts = item.get("content") or []
                    if isinstance(content_parts, list):
                        a_txt = "\n".join(
                            str(part.get("text", "")) for part in content_parts if isinstance(part, dict)
                        ).strip()
                        if a_txt and (not pending_assistant_texts or pending_assistant_texts[-1] != a_txt):
                            pending_assistant_texts.append(a_txt)
                    continue
                else:
                    continue
            elif t == "event_msg" and kind == "user_message":
                user_msg = str(p.get("message") or "")
            elif t == "event_msg" and kind == "agent_message":
                a_txt = str(p.get("message") or "").strip()
                if a_txt and (not pending_assistant_texts or pending_assistant_texts[-1] != a_txt):
                    pending_assistant_texts.append(a_txt)
                continue

            if user_msg is not None:
                cleaned_msg = user_msg.strip()
                display_msg = cleaned_msg or "Attachment"
                # Check if this is an exact delayed mirror of the current turn's prompt
                if (
                    active_turn is not None
                    and active_turn_has_raw_prompt
                    and active_turn_raw_prompt == display_msg
                    and not active_turn.step_ids
                ):
                    continue
                if active_turn is None or (active_turn_has_raw_prompt and active_turn.step_ids):
                    finalize_open_turn_orphans()
                    open_turn(at)
                assert active_turn is not None and active_legacy_row is not None
                active_turn_has_raw_prompt = True
                active_turn_raw_prompt = display_msg
                active_legacy_row.update(text=display_msg, model=current_model)
                cid = f"{active_turn.id}:prompt"
                crec = add_content(
                    cid,
                    "prompt",
                    cleaned_msg if cleaned_msg else display_msg,
                    "text/plain",
                    500,
                )
                if not cleaned_msg:
                    crec.availability = AVAIL_AMBIGUOUS
                active_turn.prompt_content_id = cid
                active_turn.prompt_preview = display_msg[:500]
                active_turn.prompt_availability = AVAIL_PRESENT if cleaned_msg else AVAIL_AMBIGUOUS
                turns_all[-1] = (active_turn, active_legacy_row, True)
                continue

            # Response items: assistant message, reasoning (never retain hidden text!), tool calls, tool outputs
            if t == "response_item":
                if kind == "reasoning":
                    # Never retain or reconstruct hidden reasoning text
                    continue
                if kind == "message" and p.get("role") == "assistant":
                    parts = p.get("content") or []
                    if isinstance(parts, list):
                        texts = [
                            str(part.get("text", ""))
                            for part in parts
                            if isinstance(part, dict) and part.get("type") in ("output_text", "text")
                        ]
                        a_txt = "\n".join(t_part for t_part in texts if t_part).strip()
                        if a_txt and (not pending_assistant_texts or pending_assistant_texts[-1] != a_txt):
                            pending_assistant_texts.append(a_txt)
                    continue

                if kind in ("function_call", "custom_tool_call", "web_search_call"):
                    if active_turn is None:
                        open_turn(at)
                    assert active_turn is not None
                    raw_name = p.get("name") or ("web_search" if kind == "web_search_call" else "tool")
                    raw_args = (
                        p["arguments"]
                        if "arguments" in p
                        else (p["input"] if "input" in p else p.get("action"))
                    )
                    orig_name, disp_name, category, target_prev, full_args = extract_call_details(str(raw_name), raw_args)
                    call_order = len(active_turn.tool_call_ids)
                    call_id = f"{active_turn.id}:call:{call_order}"
                    src_call_id = str(p["call_id"]) if p.get("call_id") else (str(p["id"]) if p.get("id") else None)
                    args_cid: str | None = None
                    if full_args:
                        args_cid = f"{call_id}:args"
                        mime = "application/json" if full_args.lstrip().startswith(("{", "[")) else "text/plain"
                        add_content(args_cid, "tool_args", full_args, mime, 320)
                    call_rec = ToolCallRecord(
                        id=call_id,
                        turn_id=active_turn.id,
                        step_id=None,
                        order=call_order,
                        source_call_id=src_call_id,
                        original_name=orig_name,
                        display_name=disp_name,
                        category=category,
                        target_preview=target_prev,
                        args_content_id=args_cid,
                        timestamp=at or None,
                        duration_ms=None,
                        status="not_recorded",
                        association_kind="associated",
                    )
                    bundle.tool_calls.append(call_rec)
                    active_turn.tool_call_ids.append(call_id)
                    pending_calls.append(call_rec)
                    pending_legacy_calls.append([disp_name, target_prev])
                    if src_call_id:
                        turn_calls_by_source_id[src_call_id] = call_rec
                    else:
                        turn_unmatched_no_id_calls.append(call_rec)
                    continue

                if kind in ("function_call_output", "custom_tool_call_output"):
                    if active_turn is None:
                        open_turn(at)
                    assert active_turn is not None
                    src_call_id = str(p["call_id"]) if p.get("call_id") else (str(p["id"]) if p.get("id") else None)
                    raw_out = p.get("output")
                    (
                        full_out,
                        out_prev,
                        exit_code,
                        exit_prov,
                        dur_ms,
                        dur_prov,
                        is_err,
                        err_prev,
                    ) = _extract_tool_output_details(raw_out)
                    res_order = len(active_turn.tool_result_ids)
                    res_id = f"{active_turn.id}:result:{res_order}"
                    out_cid: str | None = None
                    char_len: int | None = None
                    byte_len: int | None = None
                    if raw_out is not None:
                        out_cid = f"{res_id}:content"
                        crec = add_content(out_cid, "tool_result", full_out, "text/plain", 320)
                        char_len = crec.char_length
                        byte_len = crec.byte_length

                    matched_call: ToolCallRecord | None = None
                    assoc_kind = "unmatched"
                    if src_call_id:
                        matched_call = turn_calls_by_source_id.get(src_call_id)
                        if matched_call is not None:
                            assoc_kind = "recorded_call_id"
                        else:
                            assoc_kind = "unmatched"
                    else:
                        if len(turn_unmatched_no_id_calls) == 1:
                            matched_call = turn_unmatched_no_id_calls.pop(0)
                            assoc_kind = "ordered_fallback"
                        elif len(turn_unmatched_no_id_calls) > 1:
                            assoc_kind = "ambiguous"
                            source.ambiguous_events += 1
                            active_turn.diagnostics.append(f"line_{line_no}:ambiguous_tool_result_without_call_id")
                        else:
                            assoc_kind = "unmatched"

                    if matched_call is not None:
                        matched_call.status = "error" if is_err else "completed"
                        if matched_call.duration_ms is None and dur_ms is not None:
                            matched_call.duration_ms = dur_ms

                    res_rec = ToolResultRecord(
                        id=res_id,
                        turn_id=active_turn.id,
                        call_id=matched_call.id if matched_call else None,
                        order=res_order,
                        source_call_id=src_call_id,
                        content_id=out_cid,
                        preview=out_prev,
                        byte_length=byte_len,
                        char_length=char_len,
                        exit_code=exit_code,
                        exit_code_provenance=exit_prov,
                        is_error=is_err,
                        error_preview=err_prev,
                        timestamp=at or None,
                        duration_ms=dur_ms,
                        duration_provenance=dur_prov,
                        association_kind=assoc_kind,
                    )
                    bundle.tool_results.append(res_rec)
                    active_turn.tool_result_ids.append(res_id)
                    if matched_call is None:
                        active_turn.unmatched_result_ids.append(res_id)
                    continue

            # Turn completion / abort
            if t == "event_msg" and kind in ("task_complete", "turn_aborted"):
                if active_turn is not None and active_legacy_row is not None:
                    finalize_open_turn_orphans()
                    rec_dur = p.get("duration_ms")
                    if isinstance(rec_dur, (int, float)) and not isinstance(rec_dur, bool) and rec_dur >= 0:
                        active_turn.elapsed_ms = float(rec_dur)
                        active_turn.elapsed_provenance = PROVENANCE_RECORDED
                        active_legacy_row["elapsed"] = rec_dur
                    else:
                        derived_ms = max(0.0, at - active_turn.started_at) * 1000.0
                        active_turn.elapsed_ms = derived_ms
                        active_turn.elapsed_provenance = PROVENANCE_DERIVED
                        active_legacy_row["elapsed"] = derived_ms
                    active_turn.completed_at = at
                    active_turn.status = "aborted" if kind == "turn_aborted" else "completed"
                    active_legacy_row["aborted"] = kind == "turn_aborted"
                    ttft = p.get("time_to_first_token_ms")
                    active_legacy_row["first"] = ttft
                    if isinstance(ttft, (int, float)) and not isinstance(ttft, bool) and ttft >= 0:
                        active_turn.first_token_ms = float(ttft)
                        active_turn.first_token_provenance = PROVENANCE_RECORDED
                active_turn = None
                active_legacy_row = None
                pending_calls = []
                pending_legacy_calls = []
                continue

            # Usage Observations & Reconciliation
            step_raw_counters: dict[str, Any] | None = None
            cand_inp: Any = None
            cand_cached: Any = None
            cand_out: Any = None
            cand_reason: Any = None
            step_prov = PROVENANCE_RECORDED
            reconcil_status = "recorded"
            step_response_id: str | None = None

            if t == "token_usage_record" and isinstance(p.get("usage"), dict):
                if ev_i in suppressed_explicit_ev_indices:
                    continue
                rid_raw = p.get("response_id")
                rid = str(rid_raw).strip() if isinstance(rid_raw, str) and rid_raw.strip() else None
                u_obj = p["usage"]
                if rid:
                    if rid in seen_response_ids:
                        if seen_response_ids[rid] != u_obj:
                            source.ambiguous_events += 1
                            source.diagnostics.append(f"line_{line_no}:conflicting_duplicate_response_id:{rid}")
                            if active_turn is not None:
                                active_turn.diagnostics.append(f"conflicting_duplicate_response_id:{rid}")
                        continue
                    seen_response_ids[rid] = dict(u_obj)
                    step_response_id = rid
                else:
                    # Check if a back-to-back missing-ID duplicate exists whose cumulative snapshot proves single step
                    u_pos = usage_pos_by_ev.get(ev_i)
                    u_vec = _usage_tuple_if_complete(u_obj)
                    if u_pos is not None and u_vec is not None and u_pos + 1 < len(usage_event_indices):
                        nxt_ev_i, nxt_kind, nxt_p = usage_event_indices[u_pos + 1]
                        if (
                            nxt_kind == "explicit"
                            and not nxt_p.get("response_id")
                            and _usage_tuple_if_complete(nxt_p.get("usage")) == u_vec
                        ):
                            snap_after = next_snapshot_total_after(u_pos + 1)
                            base = baseline_total or (0, 0, 0, 0)
                            already_queued = tuple(sum(x[i] for x in unmatched_explicit) for i in range(4))
                            expected_single = tuple(base[i] + already_queued[i] + u_vec[i] for i in range(4))
                            if snap_after is not None and snap_after == expected_single:
                                suppressed_explicit_ev_indices.add(nxt_ev_i)
                                source.ambiguous_events += 1
                                source.diagnostics.append(f"line_{line_no}:duplicate_missing_id_usage_suppressed")

                if p.get("model"):
                    current_model = str(p["model"])
                step_raw_counters, cand_inp, cand_cached, cand_out, cand_reason = _extract_raw_codex_usage(u_obj)
                u_vec = _usage_tuple_if_complete(u_obj)
                if u_vec is not None:
                    unmatched_explicit.append(u_vec)

            elif t == "event_msg" and kind == "token_count":
                rate = p.get("rate_limits")
                if isinstance(rate, dict):
                    limit_id = str(rate.get("limit_id") or "codex")
                    plan_type = str(rate["plan_type"]) if rate.get("plan_type") is not None else None
                    for slot in ("primary", "secondary"):
                        entry = rate.get(slot)
                        if isinstance(entry, dict) and isinstance(entry.get("used_percent"), (int, float)) and not isinstance(entry.get("used_percent"), bool):
                            used_pct = float(entry["used_percent"])
                            win_min = entry.get("window_minutes")
                            win_min_val = int(win_min) if is_valid_nonneg_int(win_min) else None
                            res_at = timestamp(entry["resets_at"]) if entry.get("resets_at") else None
                            snap_id = f"codex:quota:{session_token}:{len(bundle.quota_snapshots)}"
                            bundle.quota_snapshots.append(
                                QuotaSnapshotRecord(
                                    id=snap_id,
                                    provider_id="codex",
                                    source_id=source_id,
                                    observed_at=at,
                                    limit_id=limit_id,
                                    slot=slot,
                                    plan=plan_type,
                                    used_percent=used_pct,
                                    window_minutes=win_min_val,
                                    resets_at=res_at,
                                )
                            )
                            if rate.get("limit_id") in (None, "codex"):
                                bundle.legacy_limits[slot] = dict(entry, at=at, plan=rate.get("plan_type"))

                info = p.get("info")
                if not isinstance(info, dict):
                    continue
                if info.get("model_context_window") is not None:
                    if active_legacy_row is not None:
                        active_legacy_row["window"] = info["model_context_window"]
                    if is_valid_nonneg_int(info["model_context_window"]):
                        current_window = int(info["model_context_window"])
                        if active_turn is not None:
                            active_turn.context_window = current_window

                total_obj = info.get("total_token_usage")
                last_obj = info.get("last_token_usage")
                if not (isinstance(total_obj, dict) or isinstance(last_obj, dict)):
                    continue

                curr_vec = _usage_tuple_if_complete(total_obj) if isinstance(total_obj, dict) else None
                old_vec = baseline_total

                if isinstance(total_obj, dict) and curr_vec is None:
                    # Invalid counter types/negatives inside total_token_usage
                    step_raw_counters, cand_inp, cand_cached, cand_out, cand_reason = _extract_raw_codex_usage(total_obj)
                    step_prov = PROVENANCE_RECORDED
                    reconcil_status = "invalid_snapshot"
                elif curr_vec is not None:
                    if old_vec is not None and curr_vec == old_vec:
                        continue
                    base_vec = old_vec or (0, 0, 0, 0)
                    if all(a >= b for a, b in zip(curr_vec, base_vec)):
                        delta_vec = (
                            curr_vec[0] - base_vec[0],
                            curr_vec[1] - base_vec[1],
                            curr_vec[2] - base_vec[2],
                            curr_vec[3] - base_vec[3],
                        )
                        baseline_total = curr_vec

                        if unmatched_explicit:
                            # Match any prefix of queued explicit records
                            acc = [0, 0, 0, 0]
                            matched_k = 0
                            for idx_e, e_vec in enumerate(unmatched_explicit):
                                for c_i in range(4):
                                    acc[c_i] += e_vec[c_i]
                                if tuple(acc) == delta_vec:
                                    matched_k = idx_e + 1
                                    break
                            if matched_k > 0:
                                del unmatched_explicit[:matched_k]
                                continue
                            total_queued = tuple(sum(x[c_i] for x in unmatched_explicit) for c_i in range(4))
                            if all(delta_vec[c_i] >= total_queued[c_i] for c_i in range(4)):
                                rem = tuple(delta_vec[c_i] - total_queued[c_i] for c_i in range(4))
                                unmatched_explicit.clear()
                                if rem[0] == 0 and rem[2] == 0:
                                    continue
                                cand_inp, cand_cached, cand_out, cand_reason = rem
                                step_raw_counters = {
                                    "snapshot_total": dict(total_obj),
                                    "derived_remainder": dict(zip(FIELDS, rem)),
                                }
                                step_prov = PROVENANCE_DERIVED
                                reconcil_status = "snapshot_remainder_after_explicit"
                            else:
                                # Snapshot delta smaller than already recorded explicit items (delayed pre-step mirror)
                                source.ambiguous_events += 1
                                source.diagnostics.append(f"line_{line_no}:delayed_or_overlapping_snapshot_suppressed")
                                continue
                        else:
                            # Check if an explicit record immediately follows for this exact snapshot (snapshot-before-explicit order)
                            u_pos = usage_pos_by_ev.get(ev_i)
                            merged_with_upcoming_explicit = False
                            if u_pos is not None and u_pos + 1 < len(usage_event_indices):
                                nxt_ev_i, nxt_kind, nxt_p = usage_event_indices[u_pos + 1]
                                if nxt_kind == "explicit":
                                    nxt_rid = nxt_p.get("response_id")
                                    if not (isinstance(nxt_rid, str) and nxt_rid in seen_response_ids):
                                        nxt_vec = _usage_tuple_if_complete(nxt_p.get("usage"))
                                        snap_after = next_snapshot_total_after(u_pos + 1)
                                        if nxt_vec == delta_vec and snap_after == curr_vec:
                                            # Cumulative total after upcoming explicit record did not advance: same single step!
                                            unmatched_explicit.clear()
                                            # Pre-seed baseline so upcoming explicit record doesn't remain unmatched
                                            merged_with_upcoming_explicit = True
                            if merged_with_upcoming_explicit:
                                # Let the upcoming explicit record emit the authoritative step; clear its queue entry via sentinel
                                unmatched_explicit.append((-delta_vec[0], -delta_vec[1], -delta_vec[2], -delta_vec[3]))
                                continue

                            cand_inp = delta_vec[0] if (old_vec is None or "input_tokens" in total_obj) else None
                            cand_cached = (
                                delta_vec[1]
                                if ("cached_input_tokens" in total_obj and (old_vec is None or True))
                                else None
                            )
                            cand_out = delta_vec[2] if ("output_tokens" in total_obj) else None
                            cand_reason = (
                                delta_vec[3]
                                if ("reasoning_output_tokens" in total_obj)
                                else None
                            )
                            # When first snapshot had missing optional keys in total_obj, preserve null-vs-zero
                            if "cached_input_tokens" not in total_obj:
                                cand_cached = None
                            if "reasoning_output_tokens" not in total_obj:
                                cand_reason = None
                            step_raw_counters = dict(total_obj)
                            step_prov = PROVENANCE_DERIVED if old_vec is not None else PROVENANCE_RECORDED
                            reconcil_status = "snapshot_delta" if old_vec is not None else "initial_snapshot"
                    else:
                        # Counter decrease / reset!
                        unmatched_explicit.clear()
                        baseline_total = curr_vec
                        if isinstance(last_obj, dict):
                            step_raw_counters, cand_inp, cand_cached, cand_out, cand_reason = _extract_raw_codex_usage(last_obj)
                            step_prov = PROVENANCE_RECORDED
                            reconcil_status = "reset_last_usage_fallback"
                        else:
                            step_raw_counters, cand_inp, cand_cached, cand_out, cand_reason = _extract_raw_codex_usage(total_obj)
                            step_prov = PROVENANCE_DERIVED
                            reconcil_status = "reset_total_fallback_ambiguous"
                            source.ambiguous_events += 1
                            source.diagnostics.append(f"line_{line_no}:counter_reset_without_last_token_usage")
                else:
                    # Only `last_token_usage` was provided without `total_token_usage`
                    assert isinstance(last_obj, dict)
                    step_raw_counters, cand_inp, cand_cached, cand_out, cand_reason = _extract_raw_codex_usage(last_obj)
                    step_prov = PROVENANCE_RECORDED
                    reconcil_status = "last_token_usage_only"
            else:
                continue

            # Clean up pre-merged negative sentinel if present
            if len(unmatched_explicit) >= 2 and unmatched_explicit[0][0] < 0:
                neg = unmatched_explicit[0]
                pos_v = unmatched_explicit[1]
                if (-neg[0], -neg[1], -neg[2], -neg[3]) == pos_v:
                    del unmatched_explicit[:2]

            assert step_raw_counters is not None

            # Check raw validity before step emission
            raw_vals_present = [v for v in (cand_inp, cand_cached, cand_out, cand_reason) if v is not None]
            has_type_error = any(not is_valid_nonneg_int(v) for v in raw_vals_present)
            if has_type_error:
                source.invalid_records += 1

            # Skip zero-input zero-output noise snapshots (when valid and 0)
            if not has_type_error and (cand_inp in (0, None)) and (cand_out in (0, None)):
                if cand_inp == 0 and cand_out == 0:
                    continue
                if cand_inp is None and cand_out is None:
                    continue

            if active_turn is None or active_legacy_row is None:
                open_turn(at)
            assert active_turn is not None and active_legacy_row is not None

            step_order = len(active_turn.step_ids)
            step_id = f"{active_turn.id}:step:{step_order}"
            usage_id = f"{step_id}:usage"

            validated_usage = build_validated_usage(
                usage_id=usage_id,
                step_id=step_id,
                provider_id="codex",
                raw_counters=step_raw_counters,
                input_tokens=cand_inp,
                cached_input_tokens=cand_cached,
                output_tokens=cand_out,
                reasoning_tokens=cand_reason,
                reasoning_in_output=True,
                provenance=step_prov,
                reconciliation_status=reconcil_status,
            )

            if not validated_usage.valid and not has_type_error:
                # Relational invariant failure (e.g. cached > input or reasoning > output)
                source.invalid_records += 1
                active_turn.diagnostics.extend(validated_usage.validation_warnings)

            # If all raw counters failed basic integer validation, preserve legacy behavior of skipping the corrupt step
            # while keeping partially-valid steps (where e.g. input is valid even if reasoning failed relational check)
            if has_type_error and validated_usage.input_tokens is None and validated_usage.output_tokens is None:
                active_turn.diagnostics.extend(validated_usage.validation_warnings)
                continue

            canonical_model, _ = catalog.resolve_model(current_model)
            effective_model_id = canonical_model or current_model
            price_res = catalog.price_step(
                current_model,
                validated_usage.uncached_input_tokens,
                validated_usage.cached_input_tokens,
                validated_usage.output_tokens,
                timestamp=at,
                scenario="historical",
            )

            assistant_cid: str | None = None
            if pending_assistant_texts:
                joined_assistant = "\n\n".join(pending_assistant_texts)
                assistant_cid = f"{step_id}:assistant"
                add_content(assistant_cid, "assistant", joined_assistant, "text/plain", 500)
                pending_assistant_texts = []

            attached_call_ids: list[str] = []
            for call_rec in pending_calls:
                call_rec.step_id = step_id
                call_rec.association_kind = "recorded" if step_response_id else "associated"
                attached_call_ids.append(call_rec.id)

            step_rec = ModelStepRecord(
                id=step_id,
                turn_id=active_turn.id,
                session_id=canonical_session_id,
                provider_id="codex",
                project_id=active_turn.project_id,
                order=step_order,
                source_response_id=step_response_id,
                model_id=effective_model_id,
                raw_model=current_model,
                timestamp=at,
                context_window=active_turn.context_window,
                duration_ms=None,
                duration_provenance=PROVENANCE_UNAVAILABLE,
                assistant_content_id=assistant_cid,
                usage=validated_usage,
                cost_usd=price_res.amount_float,
                input_cost_usd=price_res.input_float,
                cache_cost_usd=price_res.cache_float,
                output_cost_usd=price_res.output_float,
                saved_usd=price_res.saved_float,
                cost_status=price_res.status,
                pricing_trace=price_res.trace,
                tool_call_ids=attached_call_ids,
            )
            bundle.steps.append(step_rec)
            active_turn.step_ids.append(step_id)
            if current_model not in active_turn.models:
                active_turn.models.append(current_model)
            active_turn.primary_model = active_turn.models[0]

            # Populate legacy row step when legacy integer counters are available
            if not has_type_error:
                leg_fresh = (
                    validated_usage.uncached_input_tokens
                    if validated_usage.uncached_input_tokens is not None
                    else max(0, (validated_usage.input_tokens or 0) - (validated_usage.cached_input_tokens or 0))
                )
                leg_cached = validated_usage.cached_input_tokens or 0
                leg_out = validated_usage.output_tokens or 0
                leg_reason = validated_usage.reasoning_tokens or 0
                add_step(
                    active_legacy_row,
                    at,
                    current_model,
                    pending_legacy_calls,
                    leg_fresh,
                    leg_cached,
                    leg_out,
                    leg_reason,
                    catalog=catalog,
                )

            pending_calls = []
            pending_legacy_calls = []

        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            source.invalid_records += 1
            source.diagnostics.append(f"line_{line_no}:unhandled_record_error")

    finalize_open_turn_orphans()

    # Finalize turns and filter empty placeholder turns without steps, prompts, or tool events
    kept_turns: list[TurnRecord] = []
    kept_legacy_rows: list[dict[str, Any]] = []
    for t_rec, leg_row, had_prompt in turns_all:
        if not leg_row["text"]:
            leg_row["text"] = "Subagent task" if (origin == "subagent") else "Prompt unavailable"
        if not had_prompt:
            t_rec.prompt_preview = "Subagent task" if (origin == "subagent") else "Prompt unavailable"
            t_rec.prompt_availability = AVAIL_NOT_RECORDED

        has_any_content = bool(
            t_rec.step_ids
            or t_rec.tool_call_ids
            or t_rec.tool_result_ids
            or had_prompt
        )
        if has_any_content:
            if not t_rec.models:
                t_rec.models = [t_rec.primary_model]
            kept_turns.append(t_rec)
        if leg_row["steps"] or leg_row["text"] != "Prompt unavailable":
            kept_legacy_rows.append(leg_row)

    bundle.turns = kept_turns
    bundle.legacy_rows = kept_legacy_rows
    bundle.legacy_errors = source.invalid_records + source.pending_partial_lines

    if kept_turns:
        session_models: list[str] = []
        for tr in kept_turns:
            for m in tr.models:
                if m not in session_models:
                    session_models.append(m)
        first_turn = kept_turns[0]
        last_at = max(
            [tr.completed_at or tr.started_at for tr in kept_turns]
            + [st.timestamp for st in bundle.steps]
            or [first_turn.started_at]
        )
        sess_status = (
            "aborted"
            if any(tr.status == "aborted" for tr in kept_turns)
            else ("incomplete" if any(tr.status == "incomplete" for tr in kept_turns) else "completed")
        )
        bundle.sessions.append(
            SessionRecord(
                id=canonical_session_id,
                legacy_id=raw_session_id,
                provider_id="codex",
                source_id=source_id,
                project_id=first_turn.project_id,
                project_name=first_turn.project_name,
                parent_session_id=parent_session_id,
                parent_link_provenance=parent_link_prov if origin == "subagent" else PROVENANCE_UNAVAILABLE,
                origin=origin,
                title=first_turn.prompt_preview[:120] or raw_session_id,
                started_at=first_turn.started_at,
                last_activity_at=last_at,
                models=session_models,
                turn_ids=[tr.id for tr in kept_turns],
                status=sess_status,
            )
        )

    return bundle


def codex(path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], int]:
    bundle = parse_codex_file(path, catalog=DEFAULT_CATALOG)
    return bundle.legacy_rows, bundle.legacy_limits, bundle.legacy_errors
