"""Canonical multi-provider repository, selection resolver, accounting engine, and local user state."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from antigravity import (
    ANTIGRAVITY_CAPABILITIES, ANTIGRAVITY_PARSER_VERSION, parse_antigravity_file, read_workspace_summaries,
)
from pricing import DEFAULT_CATALOG, PriceCatalog
from schema import (
    AVAIL_NOT_RECORDED,
    AVAIL_PRESENT,
    AVAIL_SOURCE_CHANGED,
    AVAIL_STALE,
    PROVENANCE_RECORDED,
    PROVENANCE_UNAVAILABLE,
    SCHEMA_VERSION,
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
    stable_hash,
)
from usage import CODEX_PARSER_VERSION, ParsedSourceBundle, parse_codex_file, summarize

CODEX_CAPABILITIES: dict[str, str] = {
    "prompts": AVAIL_PRESENT,
    "model_steps": AVAIL_PRESENT,
    "token_usage": AVAIL_PRESENT,
    "reasoning_tokens": AVAIL_PRESENT,
    "tool_calls": AVAIL_PRESENT,
    "tool_results": AVAIL_PRESENT,
    "assistant_messages": AVAIL_PRESENT,
    "workspace_project": AVAIL_PRESENT,
    "context_window": AVAIL_PRESENT,
    "reasoning_effort": AVAIL_PRESENT,
    "first_token_latency": "when_recorded",
    "quota_snapshots": AVAIL_PRESENT,
}


def default_user_data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "TokenTracker"
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else (Path.home() / ".local" / "share")) / "tokentracker"


class LocalStateStore:
    """User-authored annotations, aliases, overrides, presets, and UI preferences.

    Stored separately from provider logs and rebuildable index state. Runs in memory when `data_dir=None`.
    """

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir
        self._lock = threading.Lock()
        self.state: dict[str, Any] = self._default_state()
        if self.data_dir is not None:
            self._load()

    @staticmethod
    def _default_state() -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "annotations": {},  # turn_id -> {tags, bookmark, notes, manual_outcome, revision, updated_at}
            "project_aliases": {},  # project_id -> {display_name, merged_into}
            "session_projects": {},  # session_id -> local project override
            "price_overrides": {},  # model_id -> {input, cached, output, ...}
            "model_aliases": {},  # raw_model -> canonical_model
            "saved_filters": [],
            "export_presets": [],
            "dismissed_insights": {},  # insight_key -> timestamp
            "preferences": {
                "theme": "system",
                "detail_mode": "simple",
                "search_include_tool_results": False,
                "live_refresh": True,
                "export_default_format": "markdown",
                "export_default_preset": "ai_analysis",
                "insight_thresholds": {
                    "high_occupancy_ratio": 0.70,
                    "large_context_jump_tokens": 20000,
                    "high_reasoning_share": 0.60,
                    "min_reasoning_tokens": 4000,
                    "repeated_target_min_count": 3,
                    "large_tool_result_bytes": 32768,
                },
            },
        }

    @property
    def state_file(self) -> Path | None:
        return (self.data_dir / "user_state_v2.json") if self.data_dir is not None else None

    def _load(self) -> None:
        sf = self.state_file
        if sf is None or not sf.exists():
            return
        try:
            loaded = json.loads(sf.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                base = self._default_state()
                for key in base:
                    if key == "preferences" and isinstance(loaded.get("preferences"), dict):
                        prefs = dict(base["preferences"])
                        for pk, pv in loaded["preferences"].items():
                            if pk == "insight_thresholds" and isinstance(pv, dict):
                                th = dict(base["preferences"]["insight_thresholds"])
                                th.update(pv)
                                prefs["insight_thresholds"] = th
                            else:
                                prefs[pk] = pv
                        base["preferences"] = prefs
                    elif key in loaded and type(loaded[key]) is type(base[key]):
                        base[key] = loaded[key]
                self.state = base
        except (OSError, ValueError):
            pass

    def _save_locked(self) -> None:
        sf = self.state_file
        if sf is None:
            return
        sf.parent.mkdir(parents=True, exist_ok=True)
        tmp = sf.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(sf)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self.state))

    def get_annotation(self, turn_id: str) -> dict[str, Any]:
        with self._lock:
            ann = self.state["annotations"].get(turn_id)
            if isinstance(ann, dict):
                return dict(ann)
            return {
                "tags": [],
                "bookmark": False,
                "notes": "",
                "manual_outcome": "not_assessed",
                "revision": 0,
                "updated_at": None,
            }

    def set_annotation(
        self,
        turn_id: str,
        *,
        tags: list[str] | None = None,
        bookmark: bool | None = None,
        notes: str | None = None,
        manual_outcome: str | None = None,
    ) -> dict[str, Any]:
        valid_outcomes = {"not_assessed", "succeeded", "partial", "failed", "aborted"}
        with self._lock:
            curr = dict(
                self.state["annotations"].get(turn_id)
                or {
                    "tags": [],
                    "bookmark": False,
                    "notes": "",
                    "manual_outcome": "not_assessed",
                    "revision": 0,
                    "updated_at": None,
                }
            )
            if tags is not None:
                cleaned_tags = []
                for t in tags:
                    ts = str(t).strip()[:48]
                    if ts and ts not in cleaned_tags:
                        cleaned_tags.append(ts)
                curr["tags"] = cleaned_tags[:20]
            if bookmark is not None:
                curr["bookmark"] = bool(bookmark)
            if notes is not None:
                curr["notes"] = str(notes)[:4000]
            if manual_outcome is not None and manual_outcome in valid_outcomes:
                curr["manual_outcome"] = manual_outcome
            curr["revision"] = int(curr.get("revision", 0)) + 1
            curr["updated_at"] = time.time()

            if (
                not curr["tags"]
                and not curr["bookmark"]
                and not curr["notes"]
                and curr["manual_outcome"] == "not_assessed"
            ):
                self.state["annotations"].pop(turn_id, None)
            else:
                self.state["annotations"][turn_id] = curr
            self._save_locked()
            return dict(curr)

    def set_session_projects(self, session_ids: list[str], target: dict[str, str] | None) -> None:
        with self._lock:
            previous = self.state["session_projects"]
            updated = previous.copy()
            for sid in session_ids:
                if target is None:
                    updated.pop(sid, None)
                else:
                    updated[sid] = target
            self.state["session_projects"] = updated
            try:
                self._save_locked()
            except (OSError, ValueError):
                self.state["session_projects"] = previous
                raise

    def set_project_alias(
        self,
        project_id: str,
        *,
        display_name: str | None = None,
        merged_into: str | None = None,
    ) -> dict[str, Any]:
        if project_id == UNKNOWN_PROJECT_ID:
            raise ValueError("Cannot alias Unknown project into a named workspace")
        with self._lock:
            entry = dict(self.state["project_aliases"].get(project_id) or {})
            if display_name is not None:
                dn = display_name.strip()[:80]
                if dn:
                    entry["display_name"] = dn
                else:
                    entry.pop("display_name", None)
            if merged_into is not None:
                mi = merged_into.strip()
                if mi and mi != project_id and mi != UNKNOWN_PROJECT_ID:
                    entry["merged_into"] = mi
                else:
                    entry.pop("merged_into", None)
            if entry:
                self.state["project_aliases"][project_id] = entry
            else:
                self.state["project_aliases"].pop(project_id, None)
            self._save_locked()
            return dict(self.state["project_aliases"])

    def update_preferences(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            prefs = self.state["preferences"]
            for k in ("theme", "detail_mode", "search_include_tool_results", "live_refresh", "export_default_format", "export_default_preset"):
                if k in patch:
                    prefs[k] = patch[k]
            if isinstance(patch.get("insight_thresholds"), dict):
                for tk, tv in patch["insight_thresholds"].items():
                    if tk in prefs["insight_thresholds"] and isinstance(tv, (int, float)) and not isinstance(tv, bool) and tv >= 0:
                        prefs["insight_thresholds"][tk] = tv
            self._save_locked()
            return dict(prefs)

    def set_price_override(self, model_id: str, rates: dict[str, Any] | None) -> dict[str, Any]:
        m = model_id.strip()
        if not m:
            raise ValueError("Model ID required")
        with self._lock:
            if rates is None:
                self.state["price_overrides"].pop(m, None)
            else:
                inp = Decimal(str(rates["input"]))
                cached = Decimal(str(rates["cached"]))
                out = Decimal(str(rates["output"]))
                if inp < 0 or cached < 0 or out < 0:
                    raise ValueError("Rates must be non-negative")
                self.state["price_overrides"][m] = {
                    "input": str(inp),
                    "cached": str(cached),
                    "output": str(out),
                    "long_context_gt_272k": bool(rates.get("long_context_gt_272k", False)),
                    "source_url": str(rates.get("source_url") or "local-user-override")[:200],
                    "checked_at": datetime.now().astimezone().date().isoformat(),
                }
            self._save_locked()
            return dict(self.state["price_overrides"])

    def set_model_alias(self, raw_model: str, target_model: str | None) -> dict[str, Any]:
        rm = raw_model.strip()
        if not rm:
            raise ValueError("Model name required")
        with self._lock:
            if not target_model or not target_model.strip():
                self.state["model_aliases"].pop(rm, None)
            else:
                self.state["model_aliases"][rm] = target_model.strip()
            self._save_locked()
            return dict(self.state["model_aliases"])

    def save_filter(self, name: str, filter_spec: dict[str, Any]) -> list[dict[str, Any]]:
        clean_name = name.strip()[:60]
        if not clean_name:
            raise ValueError("Filter name required")
        with self._lock:
            items = [f for f in self.state["saved_filters"] if f.get("name") != clean_name]
            items.append({"name": clean_name, "filter": filter_spec, "saved_at": time.time()})
            self.state["saved_filters"] = items[-30:]
            self._save_locked()
            return list(self.state["saved_filters"])

    def delete_saved_filter(self, name: str) -> list[dict[str, Any]]:
        with self._lock:
            self.state["saved_filters"] = [f for f in self.state["saved_filters"] if f.get("name") != name]
            self._save_locked()
            return list(self.state["saved_filters"])

    def save_export_preset(self, name: str, preset_spec: dict[str, Any]) -> list[dict[str, Any]]:
        clean_name = name.strip()[:60]
        if not clean_name:
            raise ValueError("Preset name required")
        with self._lock:
            items = [p for p in self.state["export_presets"] if p.get("name") != clean_name]
            items.append({"name": clean_name, "preset": preset_spec, "saved_at": time.time()})
            self.state["export_presets"] = items[-20:]
            self._save_locked()
            return list(self.state["export_presets"])

    def delete_export_preset(self, name: str) -> list[dict[str, Any]]:
        with self._lock:
            self.state["export_presets"] = [p for p in self.state["export_presets"] if p.get("name") != name]
            self._save_locked()
            return list(self.state["export_presets"])

    def dismiss_insight(self, fingerprint: str, dismissed: bool = True) -> dict[str, Any]:
        with self._lock:
            if dismissed:
                self.state["dismissed_insights"][fingerprint] = time.time()
            else:
                self.state["dismissed_insights"].pop(fingerprint, None)
            self._save_locked()
            return dict(self.state["dismissed_insights"])

    def clear_annotations(self) -> None:
        with self._lock:
            self.state["annotations"] = {}
            self._save_locked()

    def reset_preferences_and_overrides(self) -> None:
        with self._lock:
            defaults = self._default_state()
            self.state["preferences"] = defaults["preferences"]
            self.state["price_overrides"] = {}
            self.state["model_aliases"] = {}
            self.state["dismissed_insights"] = {}
            self._save_locked()


@dataclass
class _CachedFileEntry:
    key: str
    path: Path
    sig: tuple[int, int, int, int]
    generation: str
    bundle: ParsedSourceBundle
    workspace: ProjectRecord | None = None
    is_stale: bool = False
    stale_error: str | None = None


@dataclass
class SelectionQuery:
    scope_kind: str = "filtered_view"
    providers: list[str] | None = None
    project_ids: list[str] | None = None
    session_ids: list[str] | None = None
    turn_ids: list[str] | None = None
    step_ids: list[str] | None = None
    tool_call_ids: list[str] | None = None
    tool_result_ids: list[str] | None = None
    models: list[str] | None = None
    model_scope: str = "matching_steps"  # 'matching_steps' | 'whole_turn'
    origins: list[str] | None = None
    statuses: list[str] | None = None
    efforts: list[str] | None = None
    tool_names: list[str] | None = None
    tool_categories: list[str] | None = None
    days: int | None = None
    date_from: float | None = None
    date_to: float | None = None
    date_anchor: str = "turn_start"  # 'turn_start' | 'step_time'
    min_tokens: int | None = None
    max_tokens: int | None = None
    min_cost: float | None = None
    max_cost: float | None = None
    bookmarks_only: bool = False
    tag: str | None = None
    manual_outcome: str | None = None
    search: str | None = None
    search_include_tool_results: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> SelectionQuery:
        if not data:
            return cls()

        def _str_list(val: Any) -> list[str] | None:
            if val is None or val == "":
                return None
            if isinstance(val, str):
                items = [x.strip() for x in val.split(",") if x.strip()]
                return items or None
            if isinstance(val, list):
                items = [str(x).strip() for x in val if str(x).strip()]
                return items or None
            return None

        def _opt_int(val: Any) -> int | None:
            if val is None or val == "":
                return None
            try:
                return int(val)
            except (ValueError, TypeError):
                return None

        def _opt_float(val: Any) -> float | None:
            if val is None or val == "":
                return None
            try:
                return float(val)
            except (ValueError, TypeError):
                return None

        model_scope = str(data.get("model_scope") or "matching_steps")
        if model_scope not in ("matching_steps", "whole_turn"):
            model_scope = "matching_steps"
        date_anchor = str(data.get("date_anchor") or "turn_start")
        if date_anchor not in ("turn_start", "step_time"):
            date_anchor = "turn_start"

        return cls(
            scope_kind=str(data.get("scope_kind") or "filtered_view"),
            providers=_str_list(data.get("providers") or data.get("provider")),
            project_ids=_str_list(data.get("project_ids") or data.get("project")),
            session_ids=_str_list(data.get("session_ids") or data.get("session")),
            turn_ids=_str_list(data.get("turn_ids") or data.get("turn")),
            step_ids=_str_list(data.get("step_ids") or data.get("step")),
            tool_call_ids=_str_list(data.get("tool_call_ids") or data.get("tool_call")),
            tool_result_ids=_str_list(data.get("tool_result_ids") or data.get("tool_result")),
            models=_str_list(data.get("models") or data.get("model")),
            model_scope=model_scope,
            origins=_str_list(data.get("origins") or data.get("origin")),
            statuses=_str_list(data.get("statuses") or data.get("status")),
            efforts=_str_list(data.get("efforts") or data.get("effort")),
            tool_names=_str_list(data.get("tool_names") or data.get("tool")),
            tool_categories=_str_list(data.get("tool_categories") or data.get("tool_category")),
            days=_opt_int(data.get("days")),
            date_from=_opt_float(data.get("date_from")),
            date_to=_opt_float(data.get("date_to")),
            date_anchor=date_anchor,
            min_tokens=_opt_int(data.get("min_tokens")),
            max_tokens=_opt_int(data.get("max_tokens")),
            min_cost=_opt_float(data.get("min_cost")),
            max_cost=_opt_float(data.get("max_cost")),
            bookmarks_only=str(data.get("bookmarks_only", "")).lower() in ("1", "true", "yes"),
            tag=(str(data["tag"]).strip() if data.get("tag") else None),
            manual_outcome=(str(data["manual_outcome"]).strip() if data.get("manual_outcome") else None),
            search=(str(data["search"]).strip() if data.get("search") else None),
            search_include_tool_results=str(data.get("search_include_tool_results", "")).lower() in ("1", "true", "yes"),
        )


@dataclass
class ResolvedSelection:
    dataset_version: int
    query: SelectionQuery
    turns: list[TurnRecord]
    steps: list[ModelStepRecord]
    tool_calls: list[ToolCallRecord]
    tool_results: list[ToolResultRecord]
    sessions: list[SessionRecord]
    projects: list[ProjectRecord]
    is_tool_associated_scope: bool
    date_window_utc: tuple[float | None, float | None]
    totals: dict[str, Any]


def local_date_bounds_utc(days: int | None, date_from: float | None, date_to: float | None, now_dt: datetime | None = None) -> tuple[float | None, float | None]:
    """Compute DST-safe local calendar interval `[start_utc, end_utc)`."""
    if date_from is not None or date_to is not None:
        return date_from, date_to
    if days is None or days <= 0:
        return None, None
    local_now = (now_dt or datetime.now().astimezone())
    tz = local_now.tzinfo
    today_midnight = datetime(local_now.year, local_now.month, local_now.day, 0, 0, 0, tzinfo=tz)
    start_date = today_midnight.date() - timedelta(days=days - 1)
    start_local = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0, tzinfo=tz)
    return start_local.timestamp(), None


def aggregate_canonical(
    steps: list[ModelStepRecord],
    *,
    turns: list[TurnRecord] | None = None,
    tool_calls: list[ToolCallRecord] | None = None,
    tool_results: list[ToolResultRecord] | None = None,
    is_tool_associated_scope: bool = False,
) -> dict[str, Any]:
    """Single canonical accounting engine. Deduplicates by `step.id` and preserves null vs zero."""
    unique_steps: list[ModelStepRecord] = []
    seen_step_ids: set[str] = set()
    for st in steps:
        if st.id not in seen_step_ids:
            seen_step_ids.add(st.id)
            unique_steps.append(st)

    total_steps = len(unique_steps)
    turn_ids_from_steps = {st.turn_id for st in unique_steps}
    distinct_turn_ids = {tr.id for tr in turns} if turns is not None else turn_ids_from_steps
    session_ids = ({tr.session_id for tr in turns} if turns is not None else set()) | {st.session_id for st in unique_steps}

    inp_sum = 0
    inp_known = 0
    cached_sum = 0
    cached_known = 0
    uncached_sum = 0
    uncached_known = 0
    out_sum = 0
    out_known = 0
    reason_sum = 0
    reason_known = 0
    non_reason_sum = 0
    non_reason_known = 0
    proc_sum = 0
    proc_known = 0

    cache_ratio_num = 0
    cache_ratio_den = 0
    cache_ratio_steps = 0

    peak_input: int | None = None
    peak_occupancy: float | None = None
    occupancy_known_steps = 0

    priced_steps = 0
    cost_dec = Decimal("0")
    saved_dec = Decimal("0")
    in_cost_dec = Decimal("0")
    cache_cost_dec = Decimal("0")
    out_cost_dec = Decimal("0")
    stale_steps = 0
    invalid_usage_steps = 0

    for st in unique_steps:
        u = st.usage
        if st.is_stale:
            stale_steps += 1
        if not u.valid:
            invalid_usage_steps += 1
        if u.input_tokens is not None:
            inp_sum += u.input_tokens
            inp_known += 1
            if peak_input is None or u.input_tokens > peak_input:
                peak_input = u.input_tokens
            if st.context_window and st.context_window > 0:
                occ = u.input_tokens / st.context_window
                occupancy_known_steps += 1
                if peak_occupancy is None or occ > peak_occupancy:
                    peak_occupancy = occ
        if u.cached_input_tokens is not None:
            cached_sum += u.cached_input_tokens
            cached_known += 1
        if u.uncached_input_tokens is not None:
            uncached_sum += u.uncached_input_tokens
            uncached_known += 1
        if u.input_tokens is not None and u.cached_input_tokens is not None:
            cache_ratio_num += u.cached_input_tokens
            cache_ratio_den += u.input_tokens
            cache_ratio_steps += 1
        if u.output_tokens is not None:
            out_sum += u.output_tokens
            out_known += 1
        if u.reasoning_tokens is not None:
            reason_sum += u.reasoning_tokens
            reason_known += 1
        if u.non_reasoning_output_tokens is not None:
            non_reason_sum += u.non_reasoning_output_tokens
            non_reason_known += 1
        if u.processed_tokens is not None:
            proc_sum += u.processed_tokens
            proc_known += 1

        if st.cost_status == "priced" and st.cost_usd is not None:
            priced_steps += 1
            cost_dec += Decimal(str(st.cost_usd))
            saved_dec += Decimal(str(st.saved_usd or 0))
            in_cost_dec += Decimal(str(st.input_cost_usd or 0))
            cache_cost_dec += Decimal(str(st.cache_cost_usd or 0))
            out_cost_dec += Decimal(str(st.output_cost_usd or 0))

    def _val_or_none(s: int, known: int) -> int | None:
        if total_steps == 0:
            return 0
        return s if known > 0 else None

    unpriced_steps = total_steps - priced_steps
    if total_steps == 0:
        pricing_status = "empty"
    elif priced_steps == total_steps:
        pricing_status = "full"
    elif priced_steps > 0:
        pricing_status = "partial"
    else:
        pricing_status = "unpriced"

    cache_hit_ratio = (cache_ratio_num / cache_ratio_den) if (cache_ratio_steps > 0 and cache_ratio_den > 0) else None

    unique_call_ids = (
        {c.id for c in tool_calls}
        if tool_calls is not None
        else {cid for st in unique_steps for cid in st.tool_call_ids}
    )
    unique_result_ids = {r.id for r in tool_results} if tool_results is not None else set()

    result: dict[str, Any] = {
        "distinct_turns": len(distinct_turn_ids),
        "distinct_sessions": len(session_ids),
        "total_steps": total_steps,
        "tool_calls": len(unique_call_ids),
        "tool_results": len(unique_result_ids),
        "input_tokens": _val_or_none(inp_sum, inp_known),
        "cached_input_tokens": _val_or_none(cached_sum, cached_known),
        "uncached_input_tokens": _val_or_none(uncached_sum, uncached_known),
        "output_tokens": _val_or_none(out_sum, out_known),
        "reasoning_tokens": _val_or_none(reason_sum, reason_known) if total_steps > 0 else 0,
        "non_reasoning_output_tokens": _val_or_none(non_reason_sum, non_reason_known) if total_steps > 0 else 0,
        "processed_tokens": _val_or_none(proc_sum, proc_known),
        "cache_hit_ratio": cache_hit_ratio,
        "peak_input_tokens": peak_input,
        "peak_occupancy_ratio": peak_occupancy,
        "cost_usd": float(cost_dec) if priced_steps > 0 else None,
        "cost_usd_decimal": str(cost_dec) if priced_steps > 0 else None,
        "saved_usd": float(saved_dec) if priced_steps > 0 else None,
        "saved_usd_decimal": str(saved_dec) if priced_steps > 0 else None,
        "input_cost_usd": float(in_cost_dec) if priced_steps > 0 else None,
        "cache_cost_usd": float(cache_cost_dec) if priced_steps > 0 else None,
        "output_cost_usd": float(out_cost_dec) if priced_steps > 0 else None,
        "pricing_status": pricing_status,
        "coverage": {
            "total_steps": total_steps,
            "priced_steps": priced_steps,
            "unpriced_steps": unpriced_steps,
            "input_known_steps": inp_known,
            "cached_known_steps": cached_known,
            "uncached_known_steps": uncached_known,
            "output_known_steps": out_known,
            "reasoning_known_steps": reason_known,
            "non_reasoning_known_steps": non_reason_known,
            "processed_known_steps": proc_known,
            "occupancy_known_steps": occupancy_known_steps,
            "stale_steps": stale_steps,
            "invalid_usage_steps": invalid_usage_steps,
        },
        "attribution_mode": "associated_shared_step_context" if is_tool_associated_scope else "measured_steps",
    }
    if is_tool_associated_scope:
        result["exact_tool_token_cost"] = None
        result["attribution_notice"] = (
            "Tool calls share the token record of their enclosing model response step. "
            "Step totals are associated context, not exact isolated per-tool token bills."
        )
    return result


class ProviderIndex:
    """Per-provider incremental scanner tracking generations, WAL updates, duplicates, and stale last-good state."""

    def __init__(self, provider_id: str, roots: list[Path]) -> None:
        self.provider_id = provider_id
        self.is_ag = provider_id == "antigravity"
        self.roots = [Path(r) for r in roots]
        self._entries: dict[str, _CachedFileEntry] = {}
        self._failed_sources: dict[str, SourceRecord] = {}
        self.legacy_pb_excluded = 0
        self.duplicate_sources_skipped = 0
        self.unreadable_count = 0
        self.stale_count = 0
        self.last_scan_at: float | None = None
        self.last_success_scan_at: float | None = None
        self._catalog_version = ""

    def scan(self, catalog: PriceCatalog) -> bool:
        now = time.time()
        self.last_scan_at = now
        found: dict[str, tuple[tuple[int, int, int, int], Path]] = {}
        legacy_stems: set[str] = set()
        unreadable = 0
        duplicates = 0

        for root in self.roots:
            if not root.exists():
                continue
            if self.is_ag:
                try:
                    legacy_stems.update(p.stem for p in root.glob("*.pb"))
                except OSError:
                    pass
            iterator = root.glob("*.db") if self.is_ag else root.rglob("*.jsonl")
            for path in iterator:
                try:
                    st = path.stat()
                    wal_mtime = 0
                    wal_size = 0
                    if self.is_ag:
                        wal = Path(str(path) + "-wal")
                        if wal.exists():
                            wst = wal.stat()
                            wal_mtime = wst.st_mtime_ns
                            wal_size = wst.st_size
                    sig = (st.st_mtime_ns, st.st_size, wal_mtime, wal_size)
                    key = path.stem
                    if key in found:
                        duplicates += 1
                        if found[key][0] < sig:
                            found[key] = (sig, path)
                    else:
                        found[key] = (sig, path)
                except OSError:
                    unreadable += 1

        skipped_legacy = len(legacy_stems - found.keys())
        catalog_changed = self._catalog_version != catalog.version
        changed = (
            self.last_success_scan_at is None
            or catalog_changed
            or set(self._entries.keys()) != (set(found.keys()) & set(self._entries.keys()))
            or any(k not in found for k in self._entries)
            or any(k not in found for k in self._failed_sources)
        )

        # Remove deleted files
        for key in list(self._entries.keys()):
            if key not in found:
                del self._entries[key]
                changed = True
        for key in list(self._failed_sources.keys()):
            if key not in found:
                del self._failed_sources[key]
                changed = True

        workspaces = read_workspace_summaries(self.roots, set(found)) if self.is_ag else {}

        for key, (sig, path) in sorted(found.items(), key=lambda v: v[1][0], reverse=True):
            gen = f"{sig[0]}:{sig[1]}:{sig[2]}:{sig[3]}"
            existing = self._entries.get(key)
            if (
                not catalog_changed
                and existing is not None
                and existing.sig == sig
                and existing.path == path
                and existing.workspace == workspaces.get(key)
                and not existing.is_stale
            ):
                existing.bundle.source.last_scan_at = now
                continue

            try:
                if self.is_ag:
                    bundle = parse_antigravity_file(path, catalog=catalog, generation=gen, workspaces=workspaces)
                else:
                    bundle = parse_codex_file(path, catalog=catalog, generation=gen)
                self._entries[key] = _CachedFileEntry(
                    key=key,
                    path=path,
                    sig=sig,
                    generation=gen,
                    bundle=bundle,
                    workspace=workspaces.get(key),
                    is_stale=False,
                    stale_error=None,
                )
                self._failed_sources.pop(key, None)
                changed = True
            except (OSError, sqlite3.Error, ValueError) as exc:
                unreadable += 1
                err_str = str(exc)
                if existing is not None:
                    # Retain last-successful data explicitly flagged as stale!
                    if not existing.is_stale or existing.sig != sig or existing.stale_error != err_str:
                        changed = True
                    existing.is_stale = True
                    existing.sig = sig
                    existing.stale_error = err_str
                    src = existing.bundle.source
                    src.is_stale = True
                    src.status = "stale"
                    src.generation = gen
                    src.last_scan_at = now
                    diag = f"stale_unreadable:{err_str}"
                    if diag not in src.diagnostics:
                        src.diagnostics.append(diag)
                    for sess in existing.bundle.sessions:
                        sess.is_stale = True
                    for tr in existing.bundle.turns:
                        tr.is_stale = True
                    for st_rec in existing.bundle.steps:
                        st_rec.is_stale = True
                else:
                    is_lock = isinstance(exc, sqlite3.OperationalError) and (
                        "locked" in err_str.lower() or "busy" in err_str.lower()
                    )
                    status_code = "locked" if is_lock else "unreadable"
                    prev_fail = self._failed_sources.get(key)
                    if prev_fail is None or prev_fail.generation != gen or prev_fail.status != status_code:
                        changed = True
                    self._failed_sources[key] = SourceRecord(
                        id=f"{self.provider_id}:source:failed:{key}",
                        provider_id=self.provider_id,
                        private_locator=str(path),
                        generation=gen,
                        status=status_code,
                        last_scan_at=now,
                        last_success_at=None,
                        last_success_generation=None,
                        is_stale=False,
                        diagnostics=[f"{status_code}:{err_str}"],
                    )

        stale_now = sum(1 for e in self._entries.values() if e.is_stale)
        if (
            skipped_legacy != self.legacy_pb_excluded
            or duplicates != self.duplicate_sources_skipped
            or unreadable != self.unreadable_count
            or stale_now != self.stale_count
        ):
            changed = True

        self.legacy_pb_excluded = skipped_legacy
        self.duplicate_sources_skipped = duplicates
        self.unreadable_count = unreadable
        self.stale_count = stale_now
        self._catalog_version = catalog.version
        if changed:
            self.last_success_scan_at = now
        return changed

    def bundles(self) -> list[ParsedSourceBundle]:
        return [e.bundle for e in self._entries.values()]

    def sources(self) -> list[SourceRecord]:
        return [e.bundle.source for e in self._entries.values()] + list(self._failed_sources.values())

    def current_generation_for_source(self, source_id: str) -> tuple[str | None, bool]:
        for e in self._entries.values():
            if e.bundle.source.id == source_id:
                try:
                    st = e.path.stat()
                    wal_m = 0
                    wal_s = 0
                    if self.is_ag:
                        wal = Path(str(e.path) + "-wal")
                        if wal.exists():
                            wst = wal.stat()
                            wal_m = wst.st_mtime_ns
                            wal_s = wst.st_size
                    disk_gen = f"{st.st_mtime_ns}:{st.st_size}:{wal_m}:{wal_s}"
                except OSError:
                    return e.generation, True
                return disk_gen, e.is_stale
        return None, True


class Repository:
    """Unified thread-safe repository across Codex and Antigravity."""

    def __init__(
        self,
        roots_by_provider: dict[str, list[Path]],
        *,
        local_state: LocalStateStore | None = None,
        base_prices: dict[str, list[float | int]] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.local_state = local_state or LocalStateStore(None)
        self._base_prices = base_prices
        self.provider_indexes: dict[str, ProviderIndex] = {
            pid: ProviderIndex(pid, roots) for pid, roots in roots_by_provider.items()
        }
        self.version = int(time.time() * 1000)
        self.catalog = self._build_catalog()

        # Materialized lookup tables rebuilt on scan/settings change
        self.projects: dict[str, ProjectRecord] = {}
        self.sessions: dict[str, SessionRecord] = {}
        self.sessions_by_legacy: dict[tuple[str, str], SessionRecord] = {}
        self.turns: dict[str, TurnRecord] = {}
        self.turns_by_legacy: dict[tuple[str, str], TurnRecord] = {}
        self.steps: dict[str, ModelStepRecord] = {}
        self.tool_calls: dict[str, ToolCallRecord] = {}
        self.tool_results: dict[str, ToolResultRecord] = {}
        self.contents: dict[str, ContentRecord] = {}
        self.quota_snapshots: list[QuotaSnapshotRecord] = []
        self._legacy_results: dict[str, dict[str, Any]] = {}
        self._legacy_rows_by_id: dict[str, dict[str, dict[str, Any]]] = {}
        self._initialized_providers: set[str] = set()

    def _build_catalog(self) -> PriceCatalog:
        snap = self.local_state.snapshot()
        return PriceCatalog(
            self._base_prices,
            overrides=snap.get("price_overrides"),
            model_aliases=snap.get("model_aliases"),
        )

    def refresh(self, providers: list[str] | None = None) -> int:
        with self._lock:
            self.catalog = self._build_catalog()
            targets = providers or list(self.provider_indexes.keys())
            any_changed = False
            for pid in targets:
                p_idx = self.provider_indexes.get(pid)
                if p_idx is None:
                    continue
                was_init = pid in self._initialized_providers
                self._initialized_providers.add(pid)
                if p_idx.scan(self.catalog) or not was_init:
                    any_changed = True
            if any_changed:
                self._rebuild_materialized_locked()
                self.version += 1
            return self.version

    def notify_settings_changed(self, *, reprice: bool = False) -> int:
        with self._lock:
            self.catalog = self._build_catalog()
            if reprice:
                for pid in list(self._initialized_providers):
                    self.provider_indexes[pid].scan(self.catalog)
            self._rebuild_materialized_locked()
            self.version += 1
            return self.version

    def rebuild_index(self) -> int:
        """Clear rebuildable in-memory parsed cache without touching user annotations or settings."""
        with self._lock:
            for pid, p_idx in list(self.provider_indexes.items()):
                self.provider_indexes[pid] = ProviderIndex(pid, p_idx.roots)
            self._initialized_providers.clear()
            return self.refresh()

    def assign_sessions(self, session_ids: list[str], project_id: str, name: str = "") -> int:
        """Assign whole Antigravity conversations, or clear overrides with 'auto'."""
        with self._lock:
            if not isinstance(session_ids, list) or not 1 <= len(session_ids) <= 500:
                raise ValueError("Select between 1 and 500 sessions.")
            for sid in session_ids:
                if not isinstance(sid, str) or sid not in self.sessions or self.sessions[sid].provider_id != "antigravity":
                    raise ValueError("Select existing Antigravity sessions.")
            target = None
            if project_id == "new":
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
                    raise ValueError("Enter a project name of up to 100 characters.")
                name = name.strip()
                if any(p.display_name.casefold() == name.casefold() for p in self.projects.values()):
                    raise ValueError("Choose the existing project or use a different name.")
                target = {"id": "project:local:" + stable_hash(name.casefold()), "display_name": name}
            elif project_id != "auto":
                project = self.projects.get(project_id) if isinstance(project_id, str) else None
                if not project or project.is_unknown:
                    raise ValueError("Choose a named project.")
                target = {"id": project.id, "display_name": project.display_name}
            self.local_state.set_session_projects(session_ids, target)
            return self.notify_settings_changed()

    def _resolve_effective_project_map(
        self, assignments: dict[str, dict[str, str]],
    ) -> tuple[dict[str, ProjectRecord], dict[str, str]]:
        """Apply local project display aliases and explicit project merges without mutating source IDs."""
        state_snap = self.local_state.snapshot()
        aliases_cfg: dict[str, dict[str, Any]] = state_snap.get("project_aliases") or {}

        raw_projects: dict[str, ProjectRecord] = {
            UNKNOWN_PROJECT_ID: ProjectRecord(
                id=UNKNOWN_PROJECT_ID,
                display_name=UNKNOWN_PROJECT_NAME,
                normalized_workspace_key=None,
                is_unknown=True,
                provider_ids=[],
                provenance=PROVENANCE_UNAVAILABLE,
            )
        }
        for pid in self._initialized_providers:
            for bundle in self.provider_indexes[pid].bundles():
                for pr_id, pr in bundle.projects.items():
                    if pr_id not in raw_projects:
                        raw_projects[pr_id] = ProjectRecord(
                            id=pr.id,
                            display_name=pr.display_name,
                            normalized_workspace_key=pr.normalized_workspace_key,
                            is_unknown=pr.is_unknown,
                            provider_ids=list(pr.provider_ids),
                            aliases=list(pr.aliases),
                            provenance=pr.provenance,
                        )
                    else:
                        existing = raw_projects[pr_id]
                        for prov in pr.provider_ids:
                            if prov not in existing.provider_ids:
                                existing.provider_ids.append(prov)

        # Resolve single-hop or multi-hop merges safely (cycle-guarded)
        # Manual projects may have no provider workspace. Keep only targets of
        # sessions present in this scan, and never derive a path from a label.
        for target in assignments.values():
            project_id = target["id"]
            if project_id not in raw_projects:
                raw_projects[project_id] = ProjectRecord(
                    project_id, target["display_name"], None, False, provenance="manual",
                )
            if "antigravity" not in raw_projects[project_id].provider_ids:
                raw_projects[project_id].provider_ids.append("antigravity")

        id_remap: dict[str, str] = {}
        for pr_id in raw_projects:
            curr = pr_id
            visited = {curr}
            while curr in aliases_cfg and aliases_cfg[curr].get("merged_into"):
                nxt = str(aliases_cfg[curr]["merged_into"])
                if nxt in visited or nxt == UNKNOWN_PROJECT_ID or nxt not in raw_projects:
                    break
                visited.add(nxt)
                curr = nxt
            id_remap[pr_id] = curr

        effective_projects: dict[str, ProjectRecord] = {}
        for orig_id, pr in raw_projects.items():
            target_id = id_remap.get(orig_id, orig_id)
            target_raw = raw_projects[target_id]
            cfg = aliases_cfg.get(target_id) or {}
            disp = str(cfg.get("display_name") or target_raw.display_name)
            if target_id not in effective_projects:
                effective_projects[target_id] = ProjectRecord(
                    id=target_id,
                    display_name=disp,
                    normalized_workspace_key=target_raw.normalized_workspace_key,
                    is_unknown=target_raw.is_unknown,
                    provider_ids=list(target_raw.provider_ids),
                    aliases=[orig_id] if orig_id != target_id else [],
                    provenance=target_raw.provenance,
                )
            else:
                eff = effective_projects[target_id]
                for prov in pr.provider_ids:
                    if prov not in eff.provider_ids:
                        eff.provider_ids.append(prov)
                if orig_id != target_id and orig_id not in eff.aliases:
                    eff.aliases.append(orig_id)

        # Disambiguate distinct workspace projects that happen to share the exact same display_name
        by_name: dict[str, list[ProjectRecord]] = {}
        for pr in effective_projects.values():
            if not pr.is_unknown:
                by_name.setdefault(pr.display_name, []).append(pr)
        for name, group in by_name.items():
            if len(group) > 1:
                for pr in group:
                    cfg = aliases_cfg.get(pr.id) or {}
                    if cfg.get("display_name"):
                        continue
                    ws = pr.normalized_workspace_key or ""
                    parts = [seg for seg in ws.split("/") if seg]
                    hint = "/".join(parts[-2:]) if len(parts) >= 2 else pr.id[-6:]
                    pr.display_name = f"{name} ({hint})"

        return effective_projects, id_remap

    def _rebuild_materialized_locked(self) -> None:
        saved = self.local_state.snapshot()["session_projects"]
        assignments = {}
        if saved and "antigravity" in self._initialized_providers:
            for bundle in self.provider_indexes["antigravity"].bundles():
                for session in bundle.sessions:
                    target = saved.get(session.id)
                    if (isinstance(target, dict) and isinstance(target.get("id"), str)
                            and target["id"].startswith("project:") and target["id"] != UNKNOWN_PROJECT_ID
                            and isinstance(target.get("display_name"), str)):
                        assignments[session.id] = target
        eff_projects, proj_remap = self._resolve_effective_project_map(assignments)
        self.projects = eff_projects
        self.sessions.clear()
        self.sessions_by_legacy.clear()
        self.turns.clear()
        self.turns_by_legacy.clear()
        self.steps.clear()
        self.tool_calls.clear()
        self.tool_results.clear()
        self.contents.clear()
        self._legacy_results.clear()
        self._legacy_rows_by_id.clear()

        quota_dedup: dict[tuple[Any, ...], QuotaSnapshotRecord] = {}

        for pid in sorted(self._initialized_providers):
            p_idx = self.provider_indexes[pid]
            leg_rows_map: dict[str, dict[str, Any]] = {}
            leg_limits: dict[str, dict[str, Any]] = {}
            leg_invalid = 0

            for bundle in p_idx.bundles():
                self.contents.update(bundle.contents)
                for sess in bundle.sessions:
                    target = assignments.get(sess.id)
                    eff_pid = proj_remap[target["id"] if target else sess.project_id]
                    sess = replace(sess, project_id=eff_pid, project_name=eff_projects[eff_pid].display_name,
                                   project_assigned_locally=bool(target))
                    self.sessions[sess.id] = sess
                    self.sessions_by_legacy[(pid, sess.legacy_id)] = sess
                for tr in bundle.turns:
                    target = assignments.get(tr.session_id)
                    eff_pid = proj_remap[target["id"] if target else tr.project_id]
                    if tr.project_id != eff_pid or tr.project_name != eff_projects[eff_pid].display_name:
                        tr = replace(tr, project_id=eff_pid, project_name=eff_projects[eff_pid].display_name)
                    self.turns[tr.id] = tr
                    self.turns_by_legacy[(pid, tr.legacy_id)] = tr
                for st in bundle.steps:
                    target = assignments.get(st.session_id)
                    eff_pid = proj_remap[target["id"] if target else st.project_id]
                    if st.project_id != eff_pid:
                        st = replace(st, project_id=eff_pid)
                    self.steps[st.id] = st
                for tc in bundle.tool_calls:
                    self.tool_calls[tc.id] = tc
                for trs in bundle.tool_results:
                    self.tool_results[trs.id] = trs
                for q in bundle.quota_snapshots:
                    q_key = (
                        q.provider_id,
                        q.limit_id,
                        q.slot,
                        q.plan or "",
                        q.observed_at,
                        round(q.used_percent, 4),
                        q.resets_at or 0.0,
                    )
                    quota_dedup.setdefault(q_key, q)

                leg_invalid += bundle.legacy_errors
                for r in bundle.legacy_rows:
                    leg_rows_map[r["id"]] = r
                for slot, entry in bundle.legacy_limits.items():
                    if slot not in leg_limits or entry["at"] > leg_limits[slot]["at"]:
                        leg_limits[slot] = entry

            self._legacy_rows_by_id[pid] = leg_rows_map
            self._legacy_results[pid] = dict(
                rows=[summarize(r) for r in leg_rows_map.values()],
                limits=leg_limits,
                version=self.version,
                files=len(p_idx.bundles()),
                invalid=leg_invalid,
                unreadable=p_idx.unreadable_count,
                legacy=p_idx.legacy_pb_excluded,
                stale=p_idx.stale_count,
                prices=self.catalog.legacy_prices_dict(),
            )

        self.quota_snapshots = sorted(quota_dedup.values(), key=lambda q: (q.observed_at, q.slot, q.id))

    def get_legacy_provider_api(self, provider_id: str, query: dict[str, list[str]]) -> dict[str, Any] | None:
        with self._lock:
            if "id" in query:
                if provider_id not in self._initialized_providers:
                    self.refresh([provider_id])
                return self._legacy_rows_by_id.get(provider_id, {}).get(query["id"][0])
            self.refresh([provider_id])
            if query.get("v", [""])[0] == str(self.version):
                return {"version": self.version}
            res = dict(self._legacy_results.get(provider_id) or {})
            res["version"] = self.version
            return res

    def get_content(self, content_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self.contents.get(content_id)
            if rec is None:
                return None
            p_idx = self.provider_indexes.get(rec.provider_id)
            avail = rec.availability
            if p_idx is not None:
                disk_gen, is_stale = p_idx.current_generation_for_source(rec.source_id)
                if is_stale:
                    avail = AVAIL_STALE
                elif disk_gen is not None and disk_gen != rec.source_generation:
                    avail = AVAIL_SOURCE_CHANGED
            return {
                "id": rec.id,
                "provider_id": rec.provider_id,
                "kind": rec.kind,
                "mime_type": rec.mime_type,
                "preview": rec.preview,
                "content": rec.full_text,
                "char_length": rec.char_length,
                "byte_length": rec.byte_length,
                "availability": avail,
                "completeness": rec.completeness,
                "truncation_reason": rec.truncation_reason,
            }

    def resolve_selection(self, query: SelectionQuery, *, now_dt: datetime | None = None) -> ResolvedSelection:
        """Canonical selection & filtering resolver shared by UI views, analytics, and universal exports."""
        with self._lock:
            target_providers = query.providers or list(self.provider_indexes.keys())
            uninitialized = [p for p in target_providers if p not in self._initialized_providers and p in self.provider_indexes]
            if uninitialized:
                self.refresh(uninitialized)

            start_utc, end_utc = local_date_bounds_utc(query.days, query.date_from, query.date_to, now_dt=now_dt)
            annotations_map = self.local_state.snapshot().get("annotations") or {}

            is_tool_scope = bool(
                query.scope_kind in ("single_tool", "multi_tool")
                or query.tool_call_ids
                or query.tool_result_ids
            )

            # Resolve explicit ID filters (supporting both canonical and legacy IDs)
            allowed_turn_ids: set[str] | None = None
            if query.turn_ids:
                allowed_turn_ids = set()
                for tid in query.turn_ids:
                    if tid in self.turns:
                        allowed_turn_ids.add(tid)
                    else:
                        for pid in target_providers:
                            tr = self.turns_by_legacy.get((pid, tid))
                            if tr:
                                allowed_turn_ids.add(tr.id)

            allowed_session_ids: set[str] | None = None
            if query.session_ids:
                allowed_session_ids = set()
                for sid in query.session_ids:
                    if sid in self.sessions:
                        allowed_session_ids.add(sid)
                    else:
                        for pid in target_providers:
                            sr = self.sessions_by_legacy.get((pid, sid))
                            if sr:
                                allowed_session_ids.add(sr.id)

            allowed_step_ids = set(query.step_ids) if query.step_ids else None
            allowed_call_ids = set(query.tool_call_ids) if query.tool_call_ids else None
            allowed_result_ids = set(query.tool_result_ids) if query.tool_result_ids else None

            # Expand tool result selection -> linked calls / turns, and tool call selection -> enclosing steps / turns
            if allowed_result_ids is not None:
                selected_results = [self.tool_results[rid] for rid in allowed_result_ids if rid in self.tool_results]
                linked_call_ids = {r.call_id for r in selected_results if r.call_id}
                if allowed_call_ids is None:
                    allowed_call_ids = linked_call_ids if linked_call_ids else set()
                else:
                    allowed_call_ids &= linked_call_ids
                res_turn_ids = {r.turn_id for r in selected_results}
                allowed_turn_ids = res_turn_ids if allowed_turn_ids is None else (allowed_turn_ids & res_turn_ids)

            if allowed_call_ids is not None and (query.tool_call_ids is not None or (allowed_result_ids is None)):
                selected_calls = [self.tool_calls[cid] for cid in allowed_call_ids if cid in self.tool_calls]
                call_turn_ids = {c.turn_id for c in selected_calls}
                call_step_ids = {c.step_id for c in selected_calls if c.step_id}
                allowed_turn_ids = call_turn_ids if allowed_turn_ids is None else (allowed_turn_ids & call_turn_ids)
                if allowed_step_ids is None:
                    allowed_step_ids = call_step_ids
                else:
                    allowed_step_ids &= call_step_ids

            if allowed_step_ids is not None and query.step_ids is not None:
                step_turn_ids = {self.steps[sid].turn_id for sid in allowed_step_ids if sid in self.steps}
                allowed_turn_ids = step_turn_ids if allowed_turn_ids is None else (allowed_turn_ids & step_turn_ids)

            prov_set = set(target_providers)
            proj_set = set(query.project_ids) if query.project_ids else None
            origin_set = set(query.origins) if query.origins else None
            status_set = set(query.statuses) if query.statuses else None
            effort_set = set(query.efforts) if query.efforts else None
            model_set = set(query.models) if query.models else None
            tool_name_set = {x.lower() for x in query.tool_names} if query.tool_names else None
            tool_cat_set = {x.lower() for x in query.tool_categories} if query.tool_categories else None
            q_lower = query.search.lower() if query.search else None

            matched_turns: list[TurnRecord] = []
            matched_steps: list[ModelStepRecord] = []
            matched_calls: list[ToolCallRecord] = []
            matched_results: list[ToolResultRecord] = []

            sorted_turns = sorted(self.turns.values(), key=lambda tr: (tr.started_at, tr.order, tr.id), reverse=True)

            for tr in sorted_turns:
                if tr.provider_id not in prov_set:
                    continue
                if allowed_turn_ids is not None and tr.id not in allowed_turn_ids:
                    continue
                if allowed_session_ids is not None and tr.session_id not in allowed_session_ids:
                    continue
                if proj_set is not None and tr.project_id not in proj_set:
                    continue
                if origin_set is not None and tr.origin not in origin_set:
                    continue
                if status_set is not None and tr.status not in status_set:
                    continue
                if effort_set is not None and (tr.effort or "") not in effort_set:
                    continue

                if query.date_anchor == "turn_start":
                    if start_utc is not None and tr.started_at < start_utc:
                        continue
                    if end_utc is not None and tr.started_at >= end_utc:
                        continue

                ann = annotations_map.get(tr.id) or {}
                if query.bookmarks_only and not ann.get("bookmark"):
                    continue
                if query.tag and query.tag not in (ann.get("tags") or []):
                    continue
                if query.manual_outcome:
                    eff_outcome = ann.get("manual_outcome") or "not_assessed"
                    if eff_outcome != query.manual_outcome:
                        continue

                turn_steps_all = [self.steps[sid] for sid in tr.step_ids if sid in self.steps]
                turn_calls_all = [self.tool_calls[cid] for cid in tr.tool_call_ids if cid in self.tool_calls]
                turn_results_all = [self.tool_results[rid] for rid in tr.tool_result_ids if rid in self.tool_results]

                # Step-level filtering (explicit step IDs, model_scope, step_time date anchor)
                cand_steps = turn_steps_all
                if allowed_step_ids is not None:
                    cand_steps = [st for st in cand_steps if st.id in allowed_step_ids]
                if query.date_anchor == "step_time" and (start_utc is not None or end_utc is not None):
                    cand_steps = [
                        st
                        for st in cand_steps
                        if (start_utc is None or st.timestamp >= start_utc)
                        and (end_utc is None or st.timestamp < end_utc)
                    ]
                    if not cand_steps:
                        continue

                if model_set is not None:
                    step_matches_model = [
                        st for st in cand_steps if (st.raw_model in model_set or st.model_id in model_set)
                    ]
                    turn_has_model = bool(step_matches_model) or any(m in model_set for m in tr.models)
                    if not turn_has_model:
                        continue
                    if query.model_scope == "matching_steps":
                        cand_steps = step_matches_model

                # Tool filters
                cand_calls = turn_calls_all
                if allowed_call_ids is not None:
                    cand_calls = [c for c in cand_calls if c.id in allowed_call_ids]
                elif allowed_step_ids is not None or (model_set is not None and query.model_scope == "matching_steps"):
                    valid_sids = {st.id for st in cand_steps}
                    cand_calls = [c for c in cand_calls if c.step_id in valid_sids]

                if tool_name_set is not None or tool_cat_set is not None:
                    filtered_calls = [
                        c
                        for c in cand_calls
                        if (
                            tool_name_set is None
                            or c.original_name.lower() in tool_name_set
                            or c.display_name.lower() in tool_name_set
                        )
                        and (tool_cat_set is None or c.category.lower() in tool_cat_set)
                    ]
                    if not filtered_calls:
                        continue
                    if is_tool_scope:
                        cand_calls = filtered_calls

                cand_call_id_set = {c.id for c in cand_calls}
                if allowed_result_ids is not None:
                    cand_results = [r for r in turn_results_all if r.id in allowed_result_ids]
                elif allowed_call_ids is not None or is_tool_scope:
                    cand_results = [r for r in turn_results_all if r.call_id in cand_call_id_set]
                elif allowed_step_ids is not None or (model_set is not None and query.model_scope == "matching_steps"):
                    cand_results = [r for r in turn_results_all if r.call_id in cand_call_id_set]
                else:
                    cand_results = turn_results_all

                # Token / cost range filters evaluated on the turn's selected steps
                if (
                    query.min_tokens is not None
                    or query.max_tokens is not None
                    or query.min_cost is not None
                    or query.max_cost is not None
                ):
                    turn_agg = aggregate_canonical(cand_steps, turns=[tr])
                    t_tok = turn_agg["processed_tokens"]
                    t_cost = turn_agg["cost_usd"]
                    if query.min_tokens is not None and (t_tok is None or t_tok < query.min_tokens):
                        continue
                    if query.max_tokens is not None and (t_tok is None or t_tok > query.max_tokens):
                        continue
                    if query.min_cost is not None and (t_cost is None or t_cost < query.min_cost):
                        continue
                    if query.max_cost is not None and (t_cost is None or t_cost > query.max_cost):
                        continue

                # Full-text search across full prompt, assistant text, metadata, annotations, tool names/targets,
                # and optionally raw tool result payloads (off by default).
                if q_lower:
                    haystack_parts: list[str] = [
                        tr.prompt_preview,
                        tr.project_name,
                        tr.provider_id,
                        tr.legacy_session_id,
                        " ".join(tr.models),
                        tr.effort or "",
                        " ".join(ann.get("tags") or []),
                        str(ann.get("notes") or ""),
                    ]
                    if tr.prompt_content_id and tr.prompt_content_id in self.contents:
                        full_p = self.contents[tr.prompt_content_id].full_text
                        if full_p:
                            haystack_parts.append(full_p)
                    for st in cand_steps:
                        if st.assistant_content_id and st.assistant_content_id in self.contents:
                            a_full = self.contents[st.assistant_content_id].full_text
                            if a_full:
                                haystack_parts.append(a_full)
                    for c in cand_calls:
                        haystack_parts.append(c.original_name)
                        haystack_parts.append(c.display_name)
                        haystack_parts.append(c.category)
                        haystack_parts.append(c.target_preview)
                    if query.search_include_tool_results:
                        for c in cand_calls:
                            if c.args_content_id and c.args_content_id in self.contents:
                                arg_t = self.contents[c.args_content_id].full_text
                                if arg_t:
                                    haystack_parts.append(arg_t)
                        for r in cand_results:
                            if r.content_id and r.content_id in self.contents:
                                res_t = self.contents[r.content_id].full_text
                                if res_t:
                                    haystack_parts.append(res_t)
                    if not any(q_lower in part.lower() for part in haystack_parts if part):
                        continue

                matched_turns.append(tr)
                matched_steps.extend(cand_steps)
                matched_calls.extend(cand_calls)
                matched_results.extend(cand_results)

            matched_sess_ids = {tr.session_id for tr in matched_turns}
            matched_proj_ids = {tr.project_id for tr in matched_turns}
            matched_sessions = [self.sessions[sid] for sid in matched_sess_ids if sid in self.sessions]
            matched_projects = [self.projects[pid] for pid in matched_proj_ids if pid in self.projects]

            totals = aggregate_canonical(
                matched_steps,
                turns=matched_turns,
                tool_calls=matched_calls,
                tool_results=matched_results,
                is_tool_associated_scope=is_tool_scope,
            )

            return ResolvedSelection(
                dataset_version=self.version,
                query=query,
                turns=matched_turns,
                steps=matched_steps,
                tool_calls=matched_calls,
                tool_results=matched_results,
                sessions=matched_sessions,
                projects=matched_projects,
                is_tool_associated_scope=is_tool_scope,
                date_window_utc=(start_utc, end_utc),
                totals=totals,
            )

    def serialize_turn_summary(
        self,
        tr: TurnRecord,
        *,
        steps_override: list[ModelStepRecord] | None = None,
        calls_override: list[ToolCallRecord] | None = None,
    ) -> dict[str, Any]:
        """Lightweight summary record for list/table endpoints without raw payloads."""
        turn_steps = steps_override if steps_override is not None else [self.steps[sid] for sid in tr.step_ids if sid in self.steps]
        turn_calls = calls_override if calls_override is not None else [self.tool_calls[cid] for cid in tr.tool_call_ids if cid in self.tool_calls]
        agg = aggregate_canonical(turn_steps, turns=[tr], tool_calls=turn_calls)
        ann = self.local_state.get_annotation(tr.id)
        p_meta = self.contents.get(tr.prompt_content_id) if tr.prompt_content_id else None
        models_used = list(dict.fromkeys(st.raw_model for st in turn_steps)) or list(tr.models)
        return {
            "id": tr.id,
            "legacy_id": tr.legacy_id,
            "provider_id": tr.provider_id,
            "session_id": tr.session_id,
            "legacy_session_id": tr.legacy_session_id,
            "project_id": tr.project_id,
            "project_name": tr.project_name,
            "order": tr.order,
            "origin": tr.origin,
            "started_at": tr.started_at,
            "completed_at": tr.completed_at,
            "elapsed_ms": tr.elapsed_ms,
            "elapsed_provenance": tr.elapsed_provenance,
            "first_token_ms": tr.first_token_ms,
            "first_token_provenance": tr.first_token_provenance,
            "status": tr.status,
            "effort": tr.effort,
            "context_window": tr.context_window,
            "primary_model": models_used[0] if models_used else tr.primary_model,
            "models": models_used,
            "is_mixed_model": len(tr.models) > 1,
            "prompt": {
                "preview": tr.prompt_preview,
                "content_id": tr.prompt_content_id,
                "availability": tr.prompt_availability,
                "char_length": p_meta.char_length if p_meta else None,
                "is_truncated_preview": bool(p_meta and p_meta.char_length and p_meta.char_length > len(tr.prompt_preview)),
            },
            "step_count": len(turn_steps),
            "total_turn_steps": len(tr.step_ids),
            "tool_call_count": len(turn_calls),
            "orphan_call_count": len(tr.orphan_call_ids),
            "unmatched_result_count": len(tr.unmatched_result_ids),
            "usage": {
                "input_tokens": agg["input_tokens"],
                "cached_input_tokens": agg["cached_input_tokens"],
                "uncached_input_tokens": agg["uncached_input_tokens"],
                "output_tokens": agg["output_tokens"],
                "reasoning_tokens": agg["reasoning_tokens"],
                "non_reasoning_output_tokens": agg["non_reasoning_output_tokens"],
                "processed_tokens": agg["processed_tokens"],
                "cache_hit_ratio": agg["cache_hit_ratio"],
                "peak_input_tokens": agg["peak_input_tokens"],
                "peak_occupancy_ratio": agg["peak_occupancy_ratio"],
            },
            "cost": {
                "amount_usd": agg["cost_usd"],
                "saved_usd": agg["saved_usd"],
                "input_cost_usd": agg["input_cost_usd"],
                "cache_cost_usd": agg["cache_cost_usd"],
                "output_cost_usd": agg["output_cost_usd"],
                "status": agg["pricing_status"],
                "priced_steps": agg["coverage"]["priced_steps"],
                "total_steps": agg["coverage"]["total_steps"],
            },
            "coverage": agg["coverage"],
            "annotation": ann,
            "diagnostics": list(tr.diagnostics),
            "is_stale": tr.is_stale,
        }

    def get_turn_detail(self, turn_id: str, *, include_content: bool = True) -> dict[str, Any] | None:
        """Full structured execution profiler payload for a single turn, with lazy content metadata for large tool bodies."""
        with self._lock:
            tr = self.turns.get(turn_id)
            if tr is None:
                for (pid, leg_id), cand in self.turns_by_legacy.items():
                    if leg_id == turn_id:
                        tr = cand
                        break
            if tr is None:
                return None

            summary = self.serialize_turn_summary(tr)
            if not include_content:
                summary["prompt"]["preview"] = None
                annotation = summary.get("annotation")
                if isinstance(annotation, dict):
                    summary["annotation"] = {key: value for key, value in annotation.items() if key != "notes"}
            # Include full prompt inline up to 64KB (with content endpoint fallback if larger)
            p_content_obj = (
                self.get_content(tr.prompt_content_id)
                if include_content and tr.prompt_content_id
                else None
            )
            if p_content_obj:
                inline_limit = 65536
                full_txt = p_content_obj["content"] or ""
                is_large = len(full_txt) > inline_limit
                summary["prompt"]["text"] = full_txt[:inline_limit] if is_large else full_txt
                summary["prompt"]["inline_truncated"] = is_large
                summary["prompt"]["byte_length"] = p_content_obj["byte_length"]
                summary["prompt"]["availability"] = p_content_obj["availability"]

            turn_steps = [self.steps[sid] for sid in tr.step_ids if sid in self.steps]
            turn_calls = [self.tool_calls[cid] for cid in tr.tool_call_ids if cid in self.tool_calls]
            turn_results = [self.tool_results[rid] for rid in tr.tool_result_ids if rid in self.tool_results]

            results_by_call: dict[str, list[ToolResultRecord]] = {}
            for r in turn_results:
                if r.call_id:
                    results_by_call.setdefault(r.call_id, []).append(r)

            calls_by_id = {c.id: c for c in turn_calls}

            def _serialize_result_meta(r: ToolResultRecord) -> dict[str, Any]:
                c_meta = self.contents.get(r.content_id) if r.content_id else None
                inline_text: str | None = None
                inline_truncated = False
                if include_content and c_meta and c_meta.full_text is not None:
                    if len(c_meta.full_text) <= 4096:
                        inline_text = c_meta.full_text
                    else:
                        inline_truncated = True
                return {
                    "id": r.id,
                    "call_id": r.call_id,
                    "order": r.order,
                    "source_call_id": r.source_call_id,
                    "content_id": r.content_id,
                    "preview": r.preview if include_content else None,
                    "inline_content": inline_text,
                    "inline_truncated": inline_truncated,
                    "byte_length": r.byte_length,
                    "char_length": r.char_length,
                    "exit_code": r.exit_code,
                    "exit_code_provenance": r.exit_code_provenance,
                    "is_error": r.is_error,
                    "error_preview": r.error_preview if include_content else None,
                    "timestamp": r.timestamp,
                    "duration_ms": r.duration_ms,
                    "duration_provenance": r.duration_provenance,
                    "association_kind": r.association_kind,
                }

            def _serialize_call(c: ToolCallRecord) -> dict[str, Any]:
                a_meta = self.contents.get(c.args_content_id) if c.args_content_id else None
                inline_args: str | None = None
                inline_truncated = False
                if include_content and a_meta and a_meta.full_text is not None:
                    if len(a_meta.full_text) <= 4096:
                        inline_args = a_meta.full_text
                    else:
                        inline_truncated = True
                return {
                    "id": c.id,
                    "turn_id": c.turn_id,
                    "step_id": c.step_id,
                    "order": c.order,
                    "source_call_id": c.source_call_id,
                    "original_name": c.original_name,
                    "display_name": c.display_name,
                    "category": c.category,
                    "target_preview": c.target_preview if include_content else None,
                    "args_content_id": c.args_content_id,
                    "inline_arguments": inline_args,
                    "arguments_inline_truncated": inline_truncated,
                    "arguments_byte_length": a_meta.byte_length if a_meta else None,
                    "timestamp": c.timestamp,
                    "duration_ms": c.duration_ms,
                    "status": c.status,
                    "association_kind": c.association_kind,
                    "provenance": c.provenance,
                    "results": [_serialize_result_meta(r) for r in results_by_call.get(c.id, [])],
                    "results_availability": (
                        "present"
                        if results_by_call.get(c.id)
                        else ("unsupported" if tr.provider_id == "antigravity" else AVAIL_NOT_RECORDED)
                    ),
                }

            serialized_steps: list[dict[str, Any]] = []
            prev_input: int | None = None
            prev_step_calls: list[str] = []
            prev_step_ts: float | None = None

            most_expensive_step_id: str | None = None
            max_cost = -1.0
            largest_input_step_id: str | None = None
            max_inp = -1
            largest_spike_step_id: str | None = None
            max_spike = 0

            for idx, st in enumerate(turn_steps):
                u = st.usage
                inp_delta: int | None = None
                if idx > 0 and u.input_tokens is not None and prev_input is not None:
                    inp_delta = u.input_tokens - prev_input
                    if inp_delta > max_spike:
                        max_spike = inp_delta
                        largest_spike_step_id = st.id

                if u.input_tokens is not None and u.input_tokens > max_inp:
                    max_inp = u.input_tokens
                    largest_input_step_id = st.id
                if st.cost_usd is not None and st.cost_usd > max_cost:
                    max_cost = st.cost_usd
                    most_expensive_step_id = st.id

                elapsed_interval_ms: float | None = None
                if prev_step_ts is not None and st.timestamp >= prev_step_ts:
                    elapsed_interval_ms = (st.timestamp - prev_step_ts) * 1000.0
                elif idx == 0 and st.timestamp >= tr.started_at:
                    elapsed_interval_ms = (st.timestamp - tr.started_at) * 1000.0

                a_meta = self.contents.get(st.assistant_content_id) if st.assistant_content_id else None
                step_calls = [_serialize_call(calls_by_id[cid]) for cid in st.tool_call_ids if cid in calls_by_id]

                corr_note: str | None = None
                if inp_delta is not None and inp_delta != 0:
                    if inp_delta > 0:
                        if prev_step_calls:
                            ops = ", ".join(prev_step_calls[:4])
                            if len(prev_step_calls) > 4:
                                ops += f" (+{len(prev_step_calls) - 4} more)"
                            corr_note = f"Input increased by {inp_delta:,} tokens after preceding operations ({ops}). Correlation only, not isolated tool cost."
                        else:
                            corr_note = f"Input increased by {inp_delta:,} tokens from prior step."
                    else:
                        corr_note = f"Input changed by {inp_delta:,} tokens from prior step (possible context trim, compaction, or turn structure change)."

                serialized_steps.append(
                    {
                        "id": st.id,
                        "order": st.order,
                        "source_response_id": st.source_response_id,
                        "model_id": st.model_id,
                        "raw_model": st.raw_model,
                        "timestamp": st.timestamp,
                        "context_window": st.context_window,
                        "occupancy_ratio": (
                            (u.input_tokens / st.context_window)
                            if (u.input_tokens is not None and st.context_window and st.context_window > 0)
                            else None
                        ),
                        "recorded_duration_ms": st.duration_ms,
                        "recorded_duration_provenance": st.duration_provenance,
                        "observed_event_interval_ms": elapsed_interval_ms,
                        "assistant_message": (
                            {
                                "content_id": a_meta.id,
                                "preview": a_meta.preview if include_content else None,
                                "inline_content": (
                                    a_meta.full_text
                                    if (include_content and a_meta.full_text and len(a_meta.full_text) <= 8192)
                                    else None
                                ),
                                "inline_truncated": bool(
                                    include_content and a_meta.full_text and len(a_meta.full_text) > 8192
                                ),
                                "char_length": a_meta.char_length,
                                "availability": AVAIL_PRESENT,
                            }
                            if a_meta
                            else {
                                "content_id": None,
                                "preview": None,
                                "inline_content": None,
                                "inline_truncated": False,
                                "char_length": None,
                                "availability": "unsupported" if tr.provider_id == "antigravity" else AVAIL_NOT_RECORDED,
                            }
                        ),
                        "usage": asdict(u),
                        "input_delta_tokens": inp_delta,
                        "preceding_operations": list(prev_step_calls) if idx > 0 else [],
                        "context_correlation_note": corr_note,
                        "cost": {
                            "amount_usd": st.cost_usd,
                            "saved_usd": st.saved_usd,
                            "input_cost_usd": st.input_cost_usd,
                            "cache_cost_usd": st.cache_cost_usd,
                            "output_cost_usd": st.output_cost_usd,
                            "status": st.cost_status,
                            "trace": st.pricing_trace,
                        },
                        "tool_calls": step_calls,
                        "is_stale": st.is_stale,
                    }
                )
                prev_input = u.input_tokens if u.input_tokens is not None else prev_input
                prev_step_calls = [c["display_name"] for c in step_calls]
                prev_step_ts = st.timestamp

            orphan_calls = [_serialize_call(calls_by_id[cid]) for cid in tr.orphan_call_ids if cid in calls_by_id]
            unmatched_results = [_serialize_result_meta(r) for r in turn_results if r.id in set(tr.unmatched_result_ids)]

            summary["steps"] = serialized_steps
            summary["orphan_tool_calls"] = orphan_calls
            summary["unmatched_tool_results"] = unmatched_results
            summary["highlights"] = {
                "most_expensive_step_id": most_expensive_step_id,
                "largest_input_step_id": largest_input_step_id,
                "largest_context_spike_step_id": largest_spike_step_id,
                "largest_context_spike_tokens": max_spike if largest_spike_step_id else None,
            }
            summary["provider_capabilities"] = (
                ANTIGRAVITY_CAPABILITIES if tr.provider_id == "antigravity" else CODEX_CAPABILITIES
            )
            return summary

    def get_quota_summary(self, *, now_ts: float | None = None) -> dict[str, Any]:
        """Timestamped quota snapshot history, latest per slot, stale/past-reset labels, and conservative projection."""
        with self._lock:
            now = now_ts if now_ts is not None else time.time()
            codex_snaps = [q for q in self.quota_snapshots if q.provider_id == "codex"]

            latest_by_slot: dict[str, dict[str, Any]] = {}
            series_by_slot: dict[str, list[dict[str, Any]]] = {}

            for q in codex_snaps:
                past_reset = bool(q.resets_at and q.resets_at < now)
                age_sec = max(0.0, now - q.observed_at)
                is_stale = past_reset or (age_sec > 86400)
                item = {
                    "id": q.id,
                    "provider_id": q.provider_id,
                    "observed_at": q.observed_at,
                    "limit_id": q.limit_id,
                    "slot": q.slot,
                    "plan": q.plan,
                    "used_percent": q.used_percent,
                    "remaining_percent": max(0.0, 100.0 - q.used_percent),
                    "window_minutes": q.window_minutes,
                    "resets_at": q.resets_at,
                    "account_scope": q.account_scope,
                    "is_past_reset": past_reset,
                    "is_stale": is_stale,
                }
                series_by_slot.setdefault(q.slot, []).append(item)
                if q.limit_id in ("codex", "") and (
                    q.slot not in latest_by_slot or q.observed_at >= latest_by_slot[q.slot]["observed_at"]
                ):
                    latest_by_slot[q.slot] = dict(item)

            # Optional defensible projection ONLY within active, non-stale comparable window with >= 3 increasing samples
            for slot, latest in latest_by_slot.items():
                history = series_by_slot.get(slot, [])
                projection: dict[str, Any] | None = None
                if (
                    not latest["is_past_reset"]
                    and not latest["is_stale"]
                    and latest.get("resets_at")
                    and latest["used_percent"] < 100.0
                ):
                    # Filter comparable observations from the exact same reset cycle and plan
                    cycle_pts = [
                        pt
                        for pt in history
                        if pt["limit_id"] == latest["limit_id"]
                        and pt["plan"] == latest["plan"]
                        and pt["resets_at"] == latest["resets_at"]
                    ]
                    # Check monotonic non-decreasing (no unexplained decrease) and distinct timestamps
                    distinct_pts: list[dict[str, Any]] = []
                    monotonic = True
                    for pt in cycle_pts:
                        if distinct_pts and pt["used_percent"] < distinct_pts[-1]["used_percent"] - 0.01:
                            monotonic = False
                            break
                        if not distinct_pts or pt["observed_at"] > distinct_pts[-1]["observed_at"]:
                            distinct_pts.append(pt)
                    if monotonic and len(distinct_pts) >= 3:
                        dt_span = distinct_pts[-1]["observed_at"] - distinct_pts[0]["observed_at"]
                        dpct = distinct_pts[-1]["used_percent"] - distinct_pts[0]["used_percent"]
                        if dt_span >= 300 and dpct > 0:
                            rate_per_sec = dpct / dt_span
                            rem_pct = 100.0 - distinct_pts[-1]["used_percent"]
                            exhaust_at = distinct_pts[-1]["observed_at"] + (rem_pct / rate_per_sec)
                            projection = {
                                "projected_exhaustion_at": exhaust_at,
                                "exhausts_before_reset": exhaust_at < latest["resets_at"],
                                "rate_percent_per_hour": round(rate_per_sec * 3600.0, 2),
                                "sample_count": len(distinct_pts),
                                "span_seconds": round(dt_span, 1),
                                "basis": "observed_linear_trend_uncertain",
                                "disclaimer": "Rough linear trend from recent observations in this reset window; never an exact quota formula.",
                            }
                latest["projection"] = projection
                latest["warning_level"] = (
                    "high"
                    if (not latest["is_past_reset"] and latest["used_percent"] >= 85.0)
                    else ("elevated" if (not latest["is_past_reset"] and latest["used_percent"] >= 70.0) else "normal")
                )

            return {
                "codex": {
                    "supported": True,
                    "scope_note": "Provider-scoped observations across local Codex logs, independent of activity filters.",
                    "latest": latest_by_slot,
                    "history": series_by_slot,
                    "snapshot_count": len(codex_snaps),
                },
                "antigravity": {
                    "supported": False,
                    "availability": "unsupported",
                    "reason": "Antigravity local SQLite databases do not record subscription quota snapshots.",
                    "latest": {},
                    "history": {},
                    "snapshot_count": 0,
                },
            }

    def get_diagnostics(self) -> dict[str, Any]:
        with self._lock:
            providers_info: dict[str, Any] = {}
            for pid, p_idx in self.provider_indexes.items():
                srcs = p_idx.sources()
                providers_info[pid] = {
                    "id": pid,
                    "display_name": "Antigravity" if pid == "antigravity" else "Codex",
                    "initialized": pid in self._initialized_providers,
                    "parser_version": ANTIGRAVITY_PARSER_VERSION if pid == "antigravity" else CODEX_PARSER_VERSION,
                    "capabilities": ANTIGRAVITY_CAPABILITIES if pid == "antigravity" else CODEX_CAPABILITIES,
                    "last_scan_at": p_idx.last_scan_at,
                    "last_success_scan_at": p_idx.last_success_scan_at,
                    "roots_configured": len(p_idx.roots),
                    "roots_existing": sum(1 for r in p_idx.roots if r.exists()),
                    "parsed_sources": len(p_idx.bundles()),
                    "total_sources_seen": len(srcs),
                    "stale_sources": p_idx.stale_count,
                    "unreadable_sources": p_idx.unreadable_count,
                    "legacy_pb_excluded": p_idx.legacy_pb_excluded,
                    "duplicate_sources_skipped": p_idx.duplicate_sources_skipped,
                    "invalid_records": sum(s.invalid_records for s in srcs),
                    "pending_partial_lines": sum(s.pending_partial_lines for s in srcs),
                    "ambiguous_events": sum(s.ambiguous_events for s in srcs),
                    "unsupported_schema_sources": sum(1 for s in srcs if s.status == "unsupported_schema"),
                    "locked_sources": sum(1 for s in srcs if s.status == "locked"),
                    "sources": [
                        {
                            "id": s.id,
                            "generation": s.generation,
                            "status": s.status,
                            "is_stale": s.is_stale,
                            "last_scan_at": s.last_scan_at,
                            "last_success_at": s.last_success_at,
                            "invalid_records": s.invalid_records,
                            "pending_partial_lines": s.pending_partial_lines,
                            "ambiguous_events": s.ambiguous_events,
                            "schema_fingerprint": s.schema_fingerprint,
                            "diagnostics": s.diagnostics[:20],
                        }
                        for s in srcs
                    ],
                }
            return {
                "schema_version": SCHEMA_VERSION,
                "dataset_version": self.version,
                "pricing": {
                    "catalog_version": self.catalog.version,
                    "record_count": len(self.catalog.records),
                    "records": [r.to_dict() for r in self.catalog.records],
                },
                "providers": providers_info,
                "entity_counts": {
                    "projects": len(self.projects),
                    "sessions": len(self.sessions),
                    "turns": len(self.turns),
                    "steps": len(self.steps),
                    "tool_calls": len(self.tool_calls),
                    "tool_results": len(self.tool_results),
                    "contents": len(self.contents),
                    "quota_snapshots": len(self.quota_snapshots),
                },
                "local_storage": {
                    "mode": "disk" if self.local_state.data_dir is not None else "memory",
                    "has_state_file": bool(self.local_state.state_file and self.local_state.state_file.exists()),
                    "annotation_count": len(self.local_state.snapshot().get("annotations") or {}),
                    "project_alias_count": len(self.local_state.snapshot().get("project_aliases") or {}),
                    "price_override_count": len(self.local_state.snapshot().get("price_overrides") or {}),
                },
            }
