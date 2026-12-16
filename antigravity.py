"""Read Antigravity conversation databases in read-only mode without a protobuf runtime."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from pricing import DEFAULT_CATALOG, PriceCatalog
from schema import (
    AVAIL_NOT_RECORDED,
    AVAIL_PRESENT,
    AVAIL_UNSUPPORTED,
    PROVENANCE_ASSOCIATED,
    PROVENANCE_DERIVED,
    PROVENANCE_RECORDED,
    PROVENANCE_UNAVAILABLE,
    UNKNOWN_PROJECT_ID,
    UNKNOWN_PROJECT_NAME,
    ContentRecord,
    ModelStepRecord,
    ProjectRecord,
    SessionRecord,
    SourceRecord,
    ToolCallRecord,
    TurnRecord,
    build_validated_usage,
    make_project_id,
    make_source_id,
    normalize_workspace_path,
    safe_id_token,
)
from usage import (
    PRICES,
    ParsedSourceBundle,
    add_step,
    call_label,
    extract_call_details,
    prompt,
)

ANTIGRAVITY_PARSER_VERSION = "2.1.0"

ANTIGRAVITY_CAPABILITIES: dict[str, str] = {
    "prompts": AVAIL_PRESENT,
    "model_steps": AVAIL_PRESENT,
    "token_usage": AVAIL_PRESENT,
    "reasoning_tokens": "best_effort_when_recorded",
    "tool_calls": AVAIL_PRESENT,
    "tool_results": AVAIL_UNSUPPORTED,
    "assistant_messages": AVAIL_UNSUPPORTED,
    "workspace_project": "when_recorded",
    "context_window": AVAIL_UNSUPPORTED,
    "reasoning_effort": AVAIL_UNSUPPORTED,
    "first_token_latency": AVAIL_UNSUPPORTED,
    "quota_snapshots": AVAIL_UNSUPPORTED,
}


def _workspace_project(value: str) -> ProjectRecord | None:
    """Only a single absolute local file URI is evidence of one workspace."""
    if not isinstance(value, str) or not value or len(value) > 32768:
        return None
    try:
        uris = json.loads(value)
        if not isinstance(uris, list) or len(uris) != 1 or not isinstance(uris[0], str):
            return None
        uri = urlsplit(uris[0])
        if uri.scheme != "file" or uri.netloc or uri.query or uri.fragment:
            return None
        if re.search(r"%(?![a-fA-F0-9]{2})", uri.path):
            return None
        path = unquote(uri.path, errors="strict")
    except (ValueError, RecursionError):
        return None
    if not path.startswith("/"):
        return None
    if re.match(r"^/[a-zA-Z]:/", path):
        path = path[1:]
    return _project_from_path(path)


def _project_from_path(path: str) -> ProjectRecord | None:
    if not isinstance(path, str) or not re.match(r"^(?:/(?!/)|[a-zA-Z]:[/\\])", path):
        return None
    if any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in path):
        return None
    key, name = normalize_workspace_path(path)
    if not key:
        return None
    return ProjectRecord(make_project_id(key), name, key, False, ["antigravity"],
                         provenance=PROVENANCE_ASSOCIATED)


def _acp_workspace(path: Path) -> ProjectRecord | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
            return None
        metadata = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        return None
    return _project_from_path(metadata.get("cwd")) if isinstance(metadata, dict) else None


def read_workspace_summaries(roots: list[Path], conversation_ids: set[str]) -> dict[str, ProjectRecord]:
    """Join by exact conversation ID across installations sharing conversation files."""
    projects: dict[str, ProjectRecord] = {}
    conflicts: set[str] = set()
    for root in roots:
        if root.name != "conversations":
            continue
        path = root.parent / "conversation_summaries.db"
        if not path.is_file() or path.is_symlink():
            continue
        try:
            uri = path.resolve().as_uri() + "?mode=ro"
            # Avoid creating SQLite sidecars for a closed database. Active WALs
            # need normal SQLite snapshot handling with an existing shared index.
            wal = Path(str(path) + "-wal")
            if not wal.exists() or not Path(str(path) + "-shm").exists():
                if wal.exists() and wal.stat().st_size:
                    continue
                uri += "&immutable=1"
            with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                rows = db.execute(
                    "SELECT conversation_id, workspace_uris FROM conversation_summaries"
                ).fetchall()
        except (OSError, sqlite3.Error):
            continue
        for conversation_id, value in rows:
            if conversation_id not in conversation_ids or not value:
                continue
            project = _workspace_project(value)
            existing = projects.get(conversation_id)
            if project is None or (existing and existing.id != project.id):
                conflicts.add(conversation_id)
            else:
                projects[conversation_id] = project
    for root in roots:
        if root.parent.name != "antigravity-acp" or root.name != "conversations":
            continue
        for meta in root.glob("*.meta"):
            if meta.stem not in conversation_ids or meta.stem in projects or not meta.with_suffix(".db").is_file():
                continue
            project = _acp_workspace(meta)
            if project:
                projects[meta.stem] = project
    return {key: project for key, project in projects.items() if key not in conflicts}


def varint(data: bytes | bytearray | memoryview, pos: int) -> tuple[int, int]:
    if not data or pos < 0 or pos >= len(data):
        raise ValueError("Truncated varint")
    value = 0
    for shift in range(0, 64, 7):
        if pos >= len(data):
            raise ValueError("Truncated varint")
        byte = data[pos]
        pos += 1
        if shift == 63 and byte > 1:
            raise ValueError("Varint overflow (>64-bit)")
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("Bad varint")


def decode_proto(data: bytes | bytearray | memoryview | None) -> dict[int, list[int | bytes]]:
    """Decode all occurrences of every field in wire order with strict bounds checking."""
    result: dict[int, list[int | bytes]] = {}
    if not data:
        return result
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("Expected bytes-like protobuf payload")
    pos = 0
    total_len = len(data)
    while pos < total_len:
        tag, pos = varint(data, pos)
        key, wire = tag >> 3, tag & 7
        if key <= 0:
            raise ValueError("Invalid protobuf field number 0")
        if wire == 0:
            val, pos = varint(data, pos)
            result.setdefault(key, []).append(val)
        elif wire == 2:
            size, pos = varint(data, pos)
            if size < 0 or pos + size > total_len:
                raise ValueError("Truncated length-delimited field")
            chunk = bytes(data[pos : pos + size])
            pos += size
            result.setdefault(key, []).append(chunk)
        elif wire == 1:
            if pos + 8 > total_len:
                raise ValueError("Truncated fixed64 field")
            pos += 8
        elif wire == 5:
            if pos + 4 > total_len:
                raise ValueError("Truncated fixed32 field")
            pos += 4
        else:
            raise ValueError(f"Unknown wire type {wire}")
    return result


def fields(data: bytes | bytearray | memoryview | None) -> dict[int, int | bytes]:
    """Return last occurrence of each field for scalar lookups while using strict bounds checks."""
    return {k: vals[-1] for k, vals in decode_proto(data).items()}


def string(msg: dict[int, Any], key: int) -> str:
    value = msg.get(key)
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else ""


def _all_bytes(multi: dict[int, list[int | bytes]], key: int) -> list[bytes]:
    return [v for v in multi.get(key, []) if isinstance(v, bytes)]


def parse_antigravity_file(
    path: Path,
    *,
    catalog: PriceCatalog = DEFAULT_CATALOG,
    generation: str = "",
    workspaces: dict[str, ProjectRecord] | None = None,
) -> ParsedSourceBundle:
    now = time.time()
    source_id = make_source_id("antigravity", str(path))
    gen = generation or "0"
    source = SourceRecord(
        id=source_id,
        provider_id="antigravity",
        private_locator=str(path),
        generation=gen,
        status="ok",
        last_scan_at=now,
        last_success_at=now,
        last_success_generation=gen,
    )
    bundle = ParsedSourceBundle(
        provider_id="antigravity",
        parser_version=ANTIGRAVITY_PARSER_VERSION,
        source=source,
    )
    if workspaces is None:
        workspaces = read_workspace_summaries([path.parent], {path.stem})
    project = workspaces.get(path.stem) or ProjectRecord(
        id=UNKNOWN_PROJECT_ID,
        display_name=UNKNOWN_PROJECT_NAME,
        normalized_workspace_key=None,
        is_unknown=True,
        provider_ids=["antigravity"],
        provenance=PROVENANCE_UNAVAILABLE,
    )
    bundle.projects[project.id] = project

    def add_content(content_id: str, kind: str, text: str | None, mime: str = "text/plain", preview_limit: int = 500) -> ContentRecord:
        if text is None:
            rec = ContentRecord(
                id=content_id,
                provider_id="antigravity",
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
            prev = text[:preview_limit] if kind == "prompt" else " ".join(text.split())[:preview_limit]
            rec = ContentRecord(
                id=content_id,
                provider_id="antigravity",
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

    raw_session_id = path.stem
    session_token = safe_id_token(raw_session_id, str(path.name))
    canonical_session_id = f"antigravity:session:{session_token}"

    # Open strictly read-only (`?mode=ro` + `PRAGMA query_only=ON`)
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=0.25, isolation_level=None)
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        source.status = "locked" if ("locked" in msg or "busy" in msg) else "unreadable"
        source.last_success_at = None
        source.last_success_generation = None
        source.diagnostics.append(f"sqlite_open_error:{exc}")
        raise

    model_map: dict[int, tuple[str, str]] = {}  # enum_id -> (effective_model, raw_model)

    with closing(conn) as db:
        db.execute("PRAGMA query_only=ON")
        # Acquire a consistent read snapshot across `gen_metadata` and `steps`
        in_tx = False
        try:
            db.execute("BEGIN")
            in_tx = True
        except sqlite3.OperationalError:
            in_tx = False

        try:
            tables = {
                str(r[0]): str(r[1])
                for r in db.execute("SELECT name, sql FROM sqlite_master WHERE type='table'")
            }
            source.schema_fingerprint = ",".join(sorted(tables.keys()))
            if "steps" not in tables:
                source.status = "unsupported_schema"
                source.diagnostics.append("missing_steps_table")
                return bundle

            step_cols = {str(r[1]) for r in db.execute("PRAGMA table_info(steps)")}
            required_cols = {"idx", "step_type", "metadata", "step_payload"}
            if not required_cols.issubset(step_cols):
                source.status = "unsupported_schema"
                missing_cols = sorted(required_cols - step_cols)
                source.diagnostics.append("incompatible_steps_columns:missing=" + ",".join(missing_cols))
                return bundle

            if "gen_metadata" in tables:
                gm_cols = {str(r[1]) for r in db.execute("PRAGMA table_info(gen_metadata)")}
                if "data" in gm_cols:
                    for (data,) in db.execute("SELECT data FROM gen_metadata"):
                        try:
                            top_multi = decode_proto(data)
                            for entry_bytes in _all_bytes(top_multi, 1):
                                chat = fields(entry_bytes)
                                raw_name = string(chat, 19) or string(chat, 21)
                                enum_key = chat.get(3)
                                if raw_name and isinstance(enum_key, int):
                                    canonical_m, _ = catalog.resolve_model(raw_name)
                                    if canonical_m:
                                        effective = canonical_m
                                    else:
                                        slug = raw_name.lower().replace(" ", "-")
                                        effective = next(
                                            (
                                                m
                                                for m in PRICES
                                                if m.startswith("gemini-") and slug.startswith(m + "-")
                                            ),
                                            raw_name,
                                        )
                                    model_map[enum_key] = (effective, raw_name)
                        except (ValueError, IndexError, TypeError):
                            source.invalid_records += 1
                            source.diagnostics.append("gen_metadata:malformed_protobuf")
                else:
                    source.diagnostics.append("gen_metadata:missing_data_column")
            else:
                source.diagnostics.append("missing_gen_metadata_table")

            query = """SELECT idx, step_type, metadata,
                              CASE WHEN step_type=14 THEN step_payload END
                       FROM steps ORDER BY idx"""

            active_turn: TurnRecord | None = None
            active_legacy_row: dict[str, Any] | None = None

            def open_turn(db_idx: int, at_ts: float, prompt_text: str, has_real_text: bool, is_agent: bool) -> None:
                nonlocal active_turn, active_legacy_row
                turn_order = len(bundle.turns)
                leg_row = prompt(raw_session_id, db_idx, at_ts, prompt_text, agent=is_agent)
                bundle.legacy_rows.append(leg_row)
                turn_id = f"antigravity:turn:{session_token}:{db_idx}"
                cid: str | None = None
                if has_real_text:
                    cid = f"{turn_id}:prompt"
                    add_content(cid, "prompt", prompt_text, "text/plain", 500)
                t_rec = TurnRecord(
                    id=turn_id,
                    legacy_id=leg_row["id"],
                    provider_id="antigravity",
                    source_id=source_id,
                    session_id=canonical_session_id,
                    legacy_session_id=raw_session_id,
                    project_id=project.id,
                    project_name=project.display_name,
                    order=turn_order,
                    origin="subagent" if is_agent else "user",
                    prompt_preview=prompt_text[:500],
                    prompt_content_id=cid,
                    prompt_availability=AVAIL_PRESENT if has_real_text else AVAIL_NOT_RECORDED,
                    started_at=at_ts,
                    completed_at=None,
                    elapsed_ms=None,
                    elapsed_provenance=PROVENANCE_UNAVAILABLE,
                    first_token_ms=None,
                    first_token_provenance=PROVENANCE_UNAVAILABLE,
                    status="completed",
                    effort=None,
                    context_window=None,
                    primary_model="Unknown",
                )
                bundle.turns.append(t_rec)
                active_turn = t_rec
                active_legacy_row = leg_row

            for idx, kind, metadata, payload in db.execute(query):
                try:
                    md_multi = decode_proto(metadata)
                    md = {k: vals[-1] for k, vals in md_multi.items()}
                    ts_msg = fields(md.get(1)) if isinstance(md.get(1), bytes) else {}
                    at_raw = ts_msg.get(1, 0)
                    at = float(at_raw) if isinstance(at_raw, int) else 0.0

                    if kind == 14:
                        payload_multi = decode_proto(payload)
                        text_chunks: list[str] = []
                        for p19_bytes in _all_bytes(payload_multi, 19):
                            p19_multi = decode_proto(p19_bytes)
                            for s_bytes in _all_bytes(p19_multi, 2):
                                chunk_str = s_bytes.decode("utf-8", "replace").strip()
                                if chunk_str:
                                    text_chunks.append(chunk_str)
                        joined_text = "\n".join(text_chunks).strip()
                        has_text = bool(joined_text)
                        open_turn(
                            int(idx),
                            at,
                            joined_text if has_text else "Attachment or continuation",
                            has_real_text=has_text,
                            is_agent=False,
                        )

                    if kind == 15 and isinstance(md.get(9), bytes):
                        usage = fields(md[9])
                        if active_turn is None or active_legacy_row is None:
                            open_turn(int(idx), at, "Background task", has_real_text=False, is_agent=True)
                        assert active_turn is not None and active_legacy_row is not None

                        enum_key = usage.get(1, md.get(11))
                        if isinstance(enum_key, int) and enum_key in model_map:
                            effective_model, raw_model = model_map[enum_key]
                        elif isinstance(enum_key, int) and enum_key:
                            effective_model = raw_model = f"Model {enum_key}"
                        else:
                            effective_model = raw_model = "Unknown"

                        raw_wire = {f"field_{k}": v for k, v in sorted(usage.items()) if isinstance(v, int)}
                        has_uncached = (2 in usage) or (4 in usage)
                        has_cached = 5 in usage
                        has_output = 3 in usage
                        has_reason = 9 in usage

                        u2 = usage.get(2, 0) if isinstance(usage.get(2, 0), int) else None
                        u4 = usage.get(4, 0) if isinstance(usage.get(4, 0), int) else None
                        fresh_val = ((u2 or 0) + (u4 or 0)) if (u2 is not None and u4 is not None and (has_uncached or has_cached)) else None
                        cached_val = (usage[5] if isinstance(usage[5], int) else None) if has_cached else (0 if has_uncached else None)
                        out_val = (usage[3] if isinstance(usage[3], int) else None) if has_output else None
                        reason_val = (usage[9] if isinstance(usage[9], int) else None) if has_reason else None

                        total_check = (fresh_val or 0) + (cached_val or 0) + (out_val or 0)
                        if total_check > 0 or has_output or has_uncached or has_cached:
                            if total_check == 0 and not (has_output and out_val is None):
                                pass
                            else:
                                step_order = len(active_turn.step_ids)
                                step_id = f"{active_turn.id}:step:{step_order}"
                                init_prov: dict[str, str] = {}
                                if has_uncached:
                                    init_prov["uncached_input_tokens"] = PROVENANCE_RECORDED
                                elif has_cached:
                                    init_prov["uncached_input_tokens"] = PROVENANCE_DERIVED
                                if has_cached:
                                    init_prov["cached_input_tokens"] = PROVENANCE_RECORDED
                                elif has_uncached:
                                    init_prov["cached_input_tokens"] = PROVENANCE_DERIVED

                                validated_usage = build_validated_usage(
                                    usage_id=f"{step_id}:usage",
                                    step_id=step_id,
                                    provider_id="antigravity",
                                    raw_counters=raw_wire,
                                    uncached_input_tokens=fresh_val,
                                    cached_input_tokens=cached_val,
                                    output_tokens=out_val,
                                    reasoning_tokens=reason_val,
                                    reasoning_in_output=True,
                                    provenance=PROVENANCE_RECORDED,
                                    reconciliation_status="recorded",
                                    initial_field_provenance=init_prov,
                                )
                                if not validated_usage.valid:
                                    source.invalid_records += 1
                                    active_turn.diagnostics.extend(validated_usage.validation_warnings)

                                price_res = catalog.price_step(
                                    effective_model,
                                    validated_usage.uncached_input_tokens,
                                    validated_usage.cached_input_tokens,
                                    validated_usage.output_tokens,
                                    timestamp=at,
                                    scenario="historical",
                                )

                                step_rec = ModelStepRecord(
                                    id=step_id,
                                    turn_id=active_turn.id,
                                    session_id=canonical_session_id,
                                    provider_id="antigravity",
                                    project_id=project.id,
                                    order=step_order,
                                    source_response_id=f"step_idx:{idx}",
                                    model_id=price_res.matched_model or effective_model,
                                    raw_model=raw_model,
                                    timestamp=at,
                                    context_window=None,
                                    duration_ms=None,
                                    duration_provenance=PROVENANCE_UNAVAILABLE,
                                    assistant_content_id=None,
                                    usage=validated_usage,
                                    cost_usd=price_res.amount_float,
                                    input_cost_usd=price_res.input_float,
                                    cache_cost_usd=price_res.cache_float,
                                    output_cost_usd=price_res.output_float,
                                    saved_usd=price_res.saved_float,
                                    cost_status=price_res.status,
                                    pricing_trace=price_res.trace,
                                )
                                bundle.steps.append(step_rec)
                                active_turn.step_ids.append(step_id)
                                if effective_model not in active_turn.models:
                                    active_turn.models.append(effective_model)
                                active_turn.primary_model = active_turn.models[0]

                                if total_check > 0:
                                    add_step(
                                        active_legacy_row,
                                        at,
                                        effective_model,
                                        [],
                                        fresh_val or 0,
                                        cached_val or 0,
                                        out_val or 0,
                                        reason_val or 0,
                                        catalog=catalog,
                                    )

                    # Preserve ALL repeated tool calls in metadata field 4
                    call_blobs = _all_bytes(md_multi, 4)
                    if active_turn is not None and call_blobs:
                        for call_bytes in call_blobs:
                            call_msg = fields(call_bytes)
                            c_name = string(call_msg, 2)
                            if not c_name:
                                continue
                            c_raw_args = string(call_msg, 3)
                            orig_n, disp_n, cat, prev, full_args = extract_call_details(c_name, c_raw_args)
                            call_order = len(active_turn.tool_call_ids)
                            call_id = f"{active_turn.id}:call:{call_order}"
                            args_cid: str | None = None
                            if full_args:
                                args_cid = f"{call_id}:args"
                                mime = "application/json" if full_args.lstrip().startswith(("{", "[")) else "text/plain"
                                add_content(args_cid, "tool_args", full_args, mime, 320)

                            target_step_id = active_turn.step_ids[-1] if active_turn.step_ids else None
                            assoc_kind = "associated" if target_step_id else "orphan"
                            c_rec = ToolCallRecord(
                                id=call_id,
                                turn_id=active_turn.id,
                                step_id=target_step_id,
                                order=call_order,
                                source_call_id=None,
                                original_name=orig_n,
                                display_name=disp_n,
                                category=cat,
                                target_preview=prev,
                                args_content_id=args_cid,
                                timestamp=at or None,
                                duration_ms=None,
                                status="not_recorded",
                                association_kind=assoc_kind,
                                provenance=PROVENANCE_ASSOCIATED,
                            )
                            bundle.tool_calls.append(c_rec)
                            active_turn.tool_call_ids.append(call_id)
                            if target_step_id is not None:
                                for st in reversed(bundle.steps):
                                    if st.id == target_step_id:
                                        st.tool_call_ids.append(call_id)
                                        break
                                if active_legacy_row is not None and active_legacy_row["steps"]:
                                    active_legacy_row["steps"][-1]["calls"].append(call_label(c_name, c_raw_args))
                            else:
                                active_turn.orphan_call_ids.append(call_id)

                    if active_turn is not None and active_legacy_row is not None:
                        end_msg = fields(md.get(8)) if isinstance(md.get(8), bytes) else {}
                        end_val = end_msg.get(1)
                        end_ts = float(end_val) if isinstance(end_val, int) else at
                        if end_ts >= active_turn.started_at:
                            elapsed_ms = 1000.0 * (end_ts - active_turn.started_at)
                            prev_el = active_turn.elapsed_ms or 0.0
                            if elapsed_ms >= prev_el:
                                active_turn.elapsed_ms = elapsed_ms
                                active_turn.elapsed_provenance = PROVENANCE_DERIVED
                                active_turn.completed_at = end_ts
                            active_legacy_row["elapsed"] = max(active_legacy_row["elapsed"] or 0, int(elapsed_ms))

                except (ValueError, IndexError, TypeError, AttributeError):
                    source.invalid_records += 1
                    source.diagnostics.append(f"step_idx_{idx}:malformed_record")
        finally:
            if in_tx:
                try:
                    db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass

    bundle.legacy_errors = source.invalid_records
    for tr in bundle.turns:
        if not tr.models:
            tr.models = [tr.primary_model]

    if bundle.turns:
        sess_models: list[str] = []
        for tr in bundle.turns:
            for m in tr.models:
                if m not in sess_models:
                    sess_models.append(m)
        first_t = bundle.turns[0]
        last_at = max(
            [tr.completed_at or tr.started_at for tr in bundle.turns]
            + [st.timestamp for st in bundle.steps]
            or [first_t.started_at]
        )
        bundle.sessions.append(
            SessionRecord(
                id=canonical_session_id,
                legacy_id=raw_session_id,
                provider_id="antigravity",
                source_id=source_id,
                project_id=project.id,
                project_name=project.display_name,
                parent_session_id=None,
                parent_link_provenance=PROVENANCE_UNAVAILABLE,
                origin=first_t.origin,
                title=first_t.prompt_preview[:120] or raw_session_id,
                started_at=first_t.started_at,
                last_activity_at=last_at,
                models=sess_models,
                turn_ids=[tr.id for tr in bundle.turns],
                status="completed",
            )
        )

    return bundle


def antigravity(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any], int]:
    bundle = parse_antigravity_file(path, catalog=DEFAULT_CATALOG)
    return bundle.legacy_rows, bundle.legacy_limits, bundle.legacy_errors
