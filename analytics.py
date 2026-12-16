"""Canonical analytics, tool profiler rollups, deterministic insights, comparisons, simulator, and reports."""
from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from exports import execute_export
from schema import AVAIL_NOT_RECORDED, AVAIL_PRESENT, AVAIL_UNSUPPORTED, SCHEMA_VERSION
from store import (
    ANTIGRAVITY_CAPABILITIES,
    CODEX_CAPABILITIES,
    Repository,
    ResolvedSelection,
    SelectionQuery,
    aggregate_canonical,
    local_date_bounds_utc,
)


def quantile_linear(values: list[float | int], q: float) -> float | None:
    """Linear interpolation between sorted eligible observations (`0.0 <= q <= 1.0`)."""
    n = len(values)
    if n == 0:
        return None
    ordered = sorted(float(v) for v in values)
    if n == 1:
        return ordered[0]
    pos = max(0.0, min(1.0, q)) * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] + frac * (ordered[hi] - ordered[lo])


def distribution_summary(values: list[float | int], *, denominator_label: str) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {
            "sample_count": 0,
            "denominator": denominator_label,
            "quantile_method": "linear_interpolation",
            "sum": None,
            "min": None,
            "mean": None,
            "median": None,
            "p95": None,
            "max": None,
        }
    fvals = [float(v) for v in values]
    total = sum(fvals)
    return {
        "sample_count": n,
        "denominator": denominator_label,
        "quantile_method": "linear_interpolation",
        "sum": total,
        "min": min(fvals),
        "mean": total / n,
        "median": quantile_linear(fvals, 0.50),
        "p95": quantile_linear(fvals, 0.95),
        "max": max(fvals),
    }


def _local_bucket_series(
    repo: Repository,
    selection: ResolvedSelection,
    *,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Build local-timezone daily (or monthly when >60 days) time-series buckets."""
    local_now = now_dt or datetime.now().astimezone()
    tz = local_now.tzinfo
    anchor = selection.query.date_anchor

    timestamps: list[float] = []
    if anchor == "step_time":
        timestamps = [st.timestamp for st in selection.steps if st.timestamp > 0]
    else:
        timestamps = [tr.started_at for tr in selection.turns if tr.started_at > 0]

    start_utc, end_utc = selection.date_window_utc
    if start_utc is not None:
        first_dt = datetime.fromtimestamp(start_utc, tz=tz)
    elif timestamps:
        first_dt = datetime.fromtimestamp(min(timestamps), tz=tz)
    else:
        first_dt = local_now

    if end_utc is not None:
        last_dt = datetime.fromtimestamp(max(start_utc or 0, end_utc - 1), tz=tz)
    elif timestamps and start_utc is None:
        last_dt = datetime.fromtimestamp(max(max(timestamps), local_now.timestamp()), tz=tz)
    else:
        last_dt = local_now

    first_day = datetime(first_dt.year, first_dt.month, first_dt.day, 0, 0, 0, tzinfo=tz)
    last_day = datetime(last_dt.year, last_dt.month, last_dt.day, 0, 0, 0, tzinfo=tz)
    if last_day < first_day:
        last_day = first_day

    span_days = (last_day.date() - first_day.date()).days + 1
    granularity = "month" if span_days > 60 else "day"
    if granularity == "month":
        cursor = datetime(first_day.year, first_day.month, 1, 0, 0, 0, tzinfo=tz)
    else:
        cursor = first_day

    buckets_bounds: list[tuple[float, float, str]] = []
    while cursor <= last_day:
        b_start = cursor.timestamp()
        if granularity == "month":
            if cursor.month == 12:
                nxt = datetime(cursor.year + 1, 1, 1, 0, 0, 0, tzinfo=tz)
            else:
                nxt = datetime(cursor.year, cursor.month + 1, 1, 0, 0, 0, tzinfo=tz)
            label = cursor.strftime("%b %Y")
        else:
            nxt = datetime(
                (cursor.date() + timedelta(days=1)).year,
                (cursor.date() + timedelta(days=1)).month,
                (cursor.date() + timedelta(days=1)).day,
                0,
                0,
                0,
                tzinfo=tz,
            )
            label = cursor.strftime("%b %d")
        buckets_bounds.append((b_start, nxt.timestamp(), label))
        cursor = nxt

    steps_by_turn: dict[str, list[Any]] = {}
    for st in selection.steps:
        steps_by_turn.setdefault(st.turn_id, []).append(st)
    calls_by_turn: dict[str, list[Any]] = {}
    calls_by_step: dict[str, list[Any]] = {}
    for tc in selection.tool_calls:
        calls_by_turn.setdefault(tc.turn_id, []).append(tc)
        if tc.step_id:
            calls_by_step.setdefault(tc.step_id, []).append(tc)

    bucket_items: list[dict[str, Any]] = []
    for b_start, b_end, label in buckets_bounds:
        if anchor == "step_time":
            b_steps = [st for st in selection.steps if b_start <= st.timestamp < b_end]
            b_turn_ids = {st.turn_id for st in b_steps}
            b_turns = [tr for tr in selection.turns if tr.id in b_turn_ids]
            b_calls = [tc for st in b_steps for tc in calls_by_step.get(st.id, [])]
        else:
            b_turns = [tr for tr in selection.turns if b_start <= tr.started_at < b_end]
            b_steps = [st for tr in b_turns for st in steps_by_turn.get(tr.id, [])]
            b_calls = [tc for tr in b_turns for tc in calls_by_turn.get(tr.id, [])]

        agg = aggregate_canonical(b_steps, turns=b_turns, tool_calls=b_calls)
        bucket_items.append(
            {
                "start_at": b_start,
                "end_at": b_end,
                "label": label,
                "turn_count": len(b_turns),
                "step_count": agg["total_steps"],
                "tool_calls": agg["tool_calls"],
                "processed_tokens": agg["processed_tokens"],
                "input_tokens": agg["input_tokens"],
                "cached_input_tokens": agg["cached_input_tokens"],
                "uncached_input_tokens": agg["uncached_input_tokens"],
                "output_tokens": agg["output_tokens"],
                "reasoning_tokens": agg["reasoning_tokens"],
                "non_reasoning_output_tokens": agg["non_reasoning_output_tokens"],
                "cost_usd": agg["cost_usd"],
                "input_cost_usd": agg["input_cost_usd"],
                "cache_cost_usd": agg["cache_cost_usd"],
                "output_cost_usd": agg["output_cost_usd"],
                "pricing_status": agg["pricing_status"],
                "unpriced_steps": agg["coverage"]["unpriced_steps"],
            }
        )

    return {
        "granularity": granularity,
        "date_anchor": anchor,
        "anchor_explanation": (
            "Prompt-start attribution groups an entire turn's steps under the local date when the prompt started."
            if anchor == "turn_start"
            else "Step-time attribution places each individual model step on the local date when that step executed."
        ),
        "buckets": bucket_items,
    }


def compute_tools_analytics(
    repo: Repository,
    selection: ResolvedSelection,
    *,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Phase 3 Tools profiler & analytics: categories, original names, exact repeated targets, sizes, durations, errors, orphans."""
    local_now = now_dt or datetime.now().astimezone()
    tz = local_now.tzinfo

    results_by_call: dict[str, list[Any]] = {}
    for r in selection.tool_results:
        if r.call_id:
            results_by_call.setdefault(r.call_id, []).append(r)

    turns_by_id = {t.id: t for t in selection.turns}
    steps_by_id = {s.id: s for s in selection.steps}

    by_category: dict[str, dict[str, Any]] = {}
    by_tool_name: dict[str, dict[str, Any]] = {}
    by_provider: Counter[str] = Counter()
    by_model: Counter[str] = Counter()
    by_project: Counter[str] = Counter()
    daily_counts: dict[str, Counter[str]] = {}

    # Exact target repetition tracking — exclude truncated 320-char previews unless full args match!
    target_groups: dict[tuple[str, str], dict[str, Any]] = {}
    file_access_counts: dict[str, dict[str, Any]] = {}
    truncated_targets_skipped = 0

    orphan_calls_list: list[dict[str, Any]] = []
    error_events_list: list[dict[str, Any]] = []
    all_durations_ms: list[float] = []
    all_result_bytes: list[int] = []

    for tc in selection.tool_calls:
        tr = turns_by_id.get(tc.turn_id) or repo.turns.get(tc.turn_id)
        st = (steps_by_id.get(tc.step_id) or repo.steps.get(tc.step_id)) if tc.step_id else None
        prov = tr.provider_id if tr else "unknown"
        proj_id = tr.project_id if tr else "project:unknown"
        proj_name = tr.project_name if tr else "Unknown project"
        model_name = st.raw_model if st else (tr.primary_model if tr else "Unknown")

        by_provider[prov] += 1
        by_model[model_name] += 1
        by_project[f"{proj_id}::{proj_name}"] += 1

        ts = tc.timestamp or (st.timestamp if st else (tr.started_at if tr else 0))
        if ts > 0:
            day_key = datetime.fromtimestamp(ts, tz=tz).strftime("%Y-%m-%d")
            daily_counts.setdefault(day_key, Counter())[tc.category] += 1

        linked_res = results_by_call.get(tc.id, [])
        has_err = tc.status == "error" or any(r.is_error for r in linked_res)
        dur = tc.duration_ms
        if dur is None:
            for r in linked_res:
                if r.duration_ms is not None:
                    dur = r.duration_ms
                    break
        res_bytes = sum(r.byte_length for r in linked_res if r.byte_length is not None) if any(r.byte_length is not None for r in linked_res) else None

        if dur is not None:
            all_durations_ms.append(dur)
        if res_bytes is not None:
            all_result_bytes.append(res_bytes)

        for bucket_map, b_key in ((by_category, tc.category), (by_tool_name, tc.original_name)):
            entry = bucket_map.get(b_key)
            if entry is None:
                entry = {
                    "key": b_key,
                    "original_name": tc.original_name if bucket_map is by_tool_name else None,
                    "display_name": tc.display_name if bucket_map is by_tool_name else b_key,
                    "category": tc.category,
                    "call_count": 0,
                    "turn_ids": set(),
                    "step_ids": set(),
                    "error_count": 0,
                    "orphan_count": 0,
                    "result_recorded_count": 0,
                    "durations_ms": [],
                    "result_bytes": [],
                }
                bucket_map[b_key] = entry
            entry["call_count"] += 1
            entry["turn_ids"].add(tc.turn_id)
            if tc.step_id:
                entry["step_ids"].add(tc.step_id)
            else:
                entry["orphan_count"] += 1
            if has_err:
                entry["error_count"] += 1
            if linked_res:
                entry["result_recorded_count"] += 1
            if dur is not None:
                entry["durations_ms"].append(dur)
            if res_bytes is not None:
                entry["result_bytes"].append(res_bytes)

        if tc.step_id is None or tc.association_kind == "orphan":
            orphan_calls_list.append(
                {
                    "call_id": tc.id,
                    "turn_id": tc.turn_id,
                    "provider_id": prov,
                    "original_name": tc.original_name,
                    "category": tc.category,
                    "target_preview": tc.target_preview,
                    "timestamp": ts,
                }
            )

        if has_err:
            err_msg = next((r.error_preview for r in linked_res if r.error_preview), None)
            exit_c = next((r.exit_code for r in linked_res if r.exit_code is not None), None)
            error_events_list.append(
                {
                    "call_id": tc.id,
                    "turn_id": tc.turn_id,
                    "step_id": tc.step_id,
                    "provider_id": prov,
                    "original_name": tc.original_name,
                    "category": tc.category,
                    "target_preview": tc.target_preview,
                    "exit_code": exit_c,
                    "error_preview": err_msg,
                    "timestamp": ts,
                }
            )

        # Target repetition check avoiding false equality on truncated 320-char previews
        if tc.target_preview:
            full_args = repo.contents.get(tc.args_content_id).full_text if (tc.args_content_id and tc.args_content_id in repo.contents) else None
            is_possibly_truncated = len(tc.target_preview) >= 320 and not full_args
            if is_possibly_truncated:
                truncated_targets_skipped += 1
            else:
                exact_identity = full_args if (len(tc.target_preview) >= 320 and full_args) else tc.target_preview
                g_key = (tc.category, exact_identity)
                grp = target_groups.get(g_key)
                if grp is None:
                    grp = {
                        "category": tc.category,
                        "tool_names": set(),
                        "target_preview": tc.target_preview,
                        "count": 0,
                        "turn_ids": set(),
                        "call_ids": [],
                        "error_count": 0,
                    }
                    target_groups[g_key] = grp
                grp["tool_names"].add(tc.original_name)
                grp["count"] += 1
                grp["turn_ids"].add(tc.turn_id)
                if len(grp["call_ids"]) < 10:
                    grp["call_ids"].append(tc.id)
                if has_err:
                    grp["error_count"] += 1

                if tc.category in ("file_read", "edit", "patch"):
                    f_entry = file_access_counts.get(tc.target_preview)
                    if f_entry is None:
                        f_entry = {
                            "target": tc.target_preview,
                            "count": 0,
                            "categories": set(),
                            "turn_ids": set(),
                        }
                        file_access_counts[tc.target_preview] = f_entry
                    f_entry["count"] += 1
                    f_entry["categories"].add(tc.category)
                    f_entry["turn_ids"].add(tc.turn_id)

    unmatched_results_list = [
        {
            "result_id": r.id,
            "turn_id": r.turn_id,
            "source_call_id": r.source_call_id,
            "association_kind": r.association_kind,
            "byte_length": r.byte_length,
            "exit_code": r.exit_code,
            "preview": r.preview,
            "timestamp": r.timestamp,
        }
        for r in selection.tool_results
        if r.call_id is None
    ]

    def _finalize_bucket(b: dict[str, Any]) -> dict[str, Any]:
        durs = b["durations_ms"]
        rbytes = b["result_bytes"]
        return {
            "key": b["key"],
            "original_name": b["original_name"],
            "display_name": b["display_name"],
            "category": b["category"],
            "call_count": b["call_count"],
            "distinct_turns": len(b["turn_ids"]),
            "associated_steps": len(b["step_ids"]),
            "error_count": b["error_count"],
            "orphan_count": b["orphan_count"],
            "result_recorded_count": b["result_recorded_count"],
            "duration_known_count": len(durs),
            "median_duration_ms": quantile_linear(durs, 0.50),
            "p95_duration_ms": quantile_linear(durs, 0.95),
            "result_size_known_count": len(rbytes),
            "total_result_bytes": sum(rbytes) if rbytes else None,
            "median_result_bytes": quantile_linear(rbytes, 0.50),
            "max_result_bytes": max(rbytes) if rbytes else None,
        }

    categories_out = sorted([_finalize_bucket(v) for v in by_category.values()], key=lambda x: (-x["call_count"], x["key"]))
    tools_out = sorted([_finalize_bucket(v) for v in by_tool_name.values()], key=lambda x: (-x["call_count"], x["key"]))

    repeated_targets = sorted(
        [
            {
                "category": g["category"],
                "tool_names": sorted(g["tool_names"]),
                "target_preview": g["target_preview"],
                "count": g["count"],
                "distinct_turns": len(g["turn_ids"]),
                "turn_ids": sorted(g["turn_ids"])[:10],
                "call_ids": g["call_ids"],
                "error_count": g["error_count"],
            }
            for g in target_groups.values()
            if g["count"] >= 2
        ],
        key=lambda x: (-x["count"], x["target_preview"]),
    )[:40]

    frequent_files = sorted(
        [
            {
                "target": f["target"],
                "count": f["count"],
                "categories": sorted(f["categories"]),
                "distinct_turns": len(f["turn_ids"]),
                "turn_ids": sorted(f["turn_ids"])[:10],
            }
            for f in file_access_counts.values()
        ],
        key=lambda x: (-x["count"], x["target"]),
    )[:30]

    time_series = [
        {"date": d_key, "total": sum(cat_counter.values()), "by_category": dict(cat_counter)}
        for d_key, cat_counter in sorted(daily_counts.items())
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "dataset_version": selection.dataset_version,
        "summary": {
            "total_calls": len(selection.tool_calls),
            "total_results": len(selection.tool_results),
            "unique_tool_names": len(by_tool_name),
            "unique_categories": len(by_category),
            "orphan_call_count": len(orphan_calls_list),
            "unmatched_result_count": len(unmatched_results_list),
            "recorded_error_count": len(error_events_list),
            "truncated_targets_excluded_from_equality": truncated_targets_skipped,
            "duration_distribution_ms": distribution_summary(
                all_durations_ms,
                denominator_label="tool calls with recorded or wrapper-derived execution duration",
            ),
            "result_size_distribution_bytes": distribution_summary(
                all_result_bytes,
                denominator_label="tool calls with recorded tool result payload",
            ),
        },
        "attribution_notice": (
            "Tool calls share the token usage of their associated model response step. "
            "Repeated targets are candidates for review, not automatically wasted work (e.g., running tests after edits is expected)."
        ),
        "by_category": categories_out,
        "by_tool": tools_out,
        "by_provider": [{"provider_id": k, "call_count": v} for k, v in by_provider.most_common()],
        "by_model": [{"model": k, "call_count": v} for k, v in by_model.most_common()],
        "by_project": [
            {"project_id": k.split("::", 1)[0], "project_name": k.split("::", 1)[1], "call_count": v}
            for k, v in by_project.most_common()
        ],
        "time_series": time_series,
        "repeated_targets": repeated_targets,
        "frequent_files": frequent_files,
        "errors": error_events_list[:50],
        "orphan_calls": orphan_calls_list[:50],
        "unmatched_results": unmatched_results_list[:50],
    }


def compute_full_analytics(
    repo: Repository,
    selection: ResolvedSelection,
    *,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Phase 5 comprehensive analytics: projects, sessions, models, providers, context, timing, patterns, and preceding period."""
    local_now = now_dt or datetime.now().astimezone()
    tz = local_now.tzinfo

    steps_by_turn: dict[str, list[Any]] = {}
    for st in selection.steps:
        steps_by_turn.setdefault(st.turn_id, []).append(st)
    calls_by_turn: dict[str, list[Any]] = {}
    calls_by_step: dict[str, list[Any]] = {}
    for tc in selection.tool_calls:
        calls_by_turn.setdefault(tc.turn_id, []).append(tc)
        if tc.step_id:
            calls_by_step.setdefault(tc.step_id, []).append(tc)

    annotations_map = repo.local_state.snapshot().get("annotations") or {}

    # Per-turn metrics for distributions
    turn_processed_tokens: list[int] = []
    fully_priced_turn_costs: list[float] = []
    partial_turn_count = 0
    partial_turns_known_cost = Decimal("0")
    unpriced_turn_count = 0
    known_status_turns = 0
    aborted_turns = 0
    subagent_turns = 0
    turn_durations_ms: list[float] = []
    recorded_dur_count = 0
    derived_dur_count = 0
    first_token_latencies_ms: list[float] = []

    # Activity pattern counters
    active_local_dates: set[str] = set()
    by_hour = [0] * 24
    by_weekday = [0] * 7  # 0=Mon .. 6=Sun

    # Project & Session grouping
    steps_by_project: dict[str, list[Any]] = {}
    turns_by_project: dict[str, list[Any]] = {}
    calls_by_project: dict[str, list[Any]] = {}

    steps_by_session: dict[str, list[Any]] = {}
    turns_by_session: dict[str, list[Any]] = {}
    calls_by_session: dict[str, list[Any]] = {}

    for tr in selection.turns:
        t_steps = steps_by_turn.get(tr.id, [])
        t_calls = calls_by_turn.get(tr.id, [])
        t_agg = aggregate_canonical(t_steps, turns=[tr], tool_calls=t_calls)

        if t_agg["processed_tokens"] is not None and t_agg["total_steps"] > 0:
            turn_processed_tokens.append(int(t_agg["processed_tokens"]))

        p_status = t_agg["pricing_status"]
        if p_status == "full" and t_agg["cost_usd"] is not None:
            fully_priced_turn_costs.append(float(t_agg["cost_usd"]))
        elif p_status == "partial":
            partial_turn_count += 1
            if t_agg["cost_usd_decimal"]:
                partial_turns_known_cost += Decimal(t_agg["cost_usd_decimal"])
        elif p_status == "unpriced":
            unpriced_turn_count += 1

        if tr.status != "not_recorded":
            known_status_turns += 1
            if tr.status == "aborted":
                aborted_turns += 1
        if tr.origin == "subagent":
            subagent_turns += 1

        if tr.elapsed_ms is not None:
            turn_durations_ms.append(tr.elapsed_ms)
            if tr.elapsed_provenance == "recorded":
                recorded_dur_count += 1
            else:
                derived_dur_count += 1
        if tr.first_token_ms is not None:
            first_token_latencies_ms.append(tr.first_token_ms)

        if tr.started_at > 0:
            dt_loc = datetime.fromtimestamp(tr.started_at, tz=tz)
            active_local_dates.add(dt_loc.strftime("%Y-%m-%d"))
            by_hour[dt_loc.hour] += 1
            by_weekday[dt_loc.weekday()] += 1

        turns_by_project.setdefault(tr.project_id, []).append((tr, t_agg))
        steps_by_project.setdefault(tr.project_id, []).extend(t_steps)
        calls_by_project.setdefault(tr.project_id, []).extend(t_calls)

        turns_by_session.setdefault(tr.session_id, []).append(tr)
        steps_by_session.setdefault(tr.session_id, []).extend(t_steps)
        calls_by_session.setdefault(tr.session_id, []).extend(t_calls)

    # Project rollups
    projects_out: list[dict[str, Any]] = []
    for pid, t_pairs in turns_by_project.items():
        pr = repo.projects.get(pid)
        p_turns = [pair[0] for pair in t_pairs]
        p_steps = steps_by_project.get(pid, [])
        p_calls = calls_by_project.get(pid, [])
        p_agg = aggregate_canonical(p_steps, turns=p_turns, tool_calls=p_calls)
        outcomes_counter: Counter[str] = Counter()
        p_aborts = 0
        p_subagents = 0
        for tr, _ in t_pairs:
            if tr.status == "aborted":
                p_aborts += 1
            if tr.origin == "subagent":
                p_subagents += 1
            ann = annotations_map.get(tr.id) or {}
            outcomes_counter[str(ann.get("manual_outcome") or "not_assessed")] += 1

        top_expensive = sorted(
            [
                {
                    "turn_id": tr.id,
                    "prompt_preview": tr.prompt_preview[:120],
                    "cost_usd": agg["cost_usd"],
                    "processed_tokens": agg["processed_tokens"],
                    "started_at": tr.started_at,
                }
                for tr, agg in t_pairs
                if agg["cost_usd"] is not None or agg["processed_tokens"] is not None
            ],
            key=lambda x: (x["cost_usd"] if x["cost_usd"] is not None else -1.0, x["processed_tokens"] or 0),
            reverse=True,
        )[:3]

        p_models = sorted({st.raw_model for st in p_steps if st.raw_model})
        projects_out.append(
            {
                "project_id": pid,
                "display_name": pr.display_name if pr else "Unknown project",
                "is_unknown": pr.is_unknown if pr else (pid == "project:unknown"),
                "provider_ids": sorted({tr.provider_id for tr in p_turns}),
                "aliases": list(pr.aliases) if pr else [],
                "models": p_models,
                "aborted_turns": p_aborts,
                "subagent_turns": p_subagents,
                "manual_outcomes": dict(outcomes_counter),
                "totals": p_agg,
                "top_turns": top_expensive,
            }
        )
    projects_out.sort(
        key=lambda x: (
            x["is_unknown"],
            -(x["totals"]["processed_tokens"] or 0),
            x["display_name"].lower(),
        )
    )

    # Session rollups + parent/subagent linkage disclosure
    sessions_out: list[dict[str, Any]] = []
    subagent_sessions_total = 0
    subagent_sessions_linked = 0
    for sid, s_turns in turns_by_session.items():
        sess = repo.sessions.get(sid)
        s_steps = steps_by_session.get(sid, [])
        s_calls = calls_by_session.get(sid, [])
        s_agg = aggregate_canonical(s_steps, turns=s_turns, tool_calls=s_calls)
        if sess and sess.origin == "subagent":
            subagent_sessions_total += 1
            if sess.parent_session_id:
                subagent_sessions_linked += 1
        sessions_out.append(
            {
                "session_id": sid,
                "legacy_id": sess.legacy_id if sess else sid,
                "provider_id": sess.provider_id if sess else s_turns[0].provider_id,
                "project_id": sess.project_id if sess else s_turns[0].project_id,
                "project_name": sess.project_name if sess else s_turns[0].project_name,
                "project_assigned_locally": bool(sess and sess.project_assigned_locally),
                "origin": sess.origin if sess else s_turns[0].origin,
                "parent_session_id": sess.parent_session_id if sess else None,
                "parent_link_provenance": sess.parent_link_provenance if sess else "unavailable",
                "title": sess.title if sess else s_turns[0].prompt_preview[:120],
                "started_at": sess.started_at if sess else min(t.started_at for t in s_turns),
                "last_activity_at": sess.last_activity_at if sess else max(t.started_at for t in s_turns),
                "status": sess.status if sess else "completed",
                "models": sess.models if sess else sorted({m for t in s_turns for m in t.models}),
                "totals": s_agg,
            }
        )
    sessions_out.sort(key=lambda x: x["last_activity_at"], reverse=True)

    # Model & Effort rollups (keeping distinct turn memberships separate from unique step totals!)
    steps_by_model: dict[str, list[Any]] = {}
    for st in selection.steps:
        steps_by_model.setdefault(st.raw_model, []).append(st)
    models_out: list[dict[str, Any]] = []
    for raw_m, m_steps in steps_by_model.items():
        m_turn_ids = {st.turn_id for st in m_steps}
        m_calls = [tc for st in m_steps for tc in calls_by_step.get(st.id, [])]
        m_agg = aggregate_canonical(m_steps, tool_calls=m_calls)
        models_out.append(
            {
                "raw_model": raw_m,
                "canonical_model": m_steps[0].model_id,
                "providers": sorted({st.provider_id for st in m_steps}),
                "turn_memberships": len(m_turn_ids),
                "totals": m_agg,
            }
        )
    models_out.sort(key=lambda x: (-(x["totals"]["cost_usd"] or -1.0), -(x["totals"]["processed_tokens"] or 0)))

    steps_by_effort: dict[str, list[Any]] = {}
    turns_by_id = {t.id: t for t in selection.turns}
    for st in selection.steps:
        tr = turns_by_id.get(st.turn_id)
        eff_key = (tr.effort if (tr and tr.effort) else "not_recorded")
        steps_by_effort.setdefault(eff_key, []).append(st)
    efforts_out = [
        {"effort": eff, "totals": aggregate_canonical(e_steps)}
        for eff, e_steps in sorted(steps_by_effort.items())
    ]

    # Provider rollups
    providers_out: list[dict[str, Any]] = []
    for prov_id in ("codex", "antigravity"):
        prov_turns = [t for t in selection.turns if t.provider_id == prov_id]
        prov_steps = [s for s in selection.steps if s.provider_id == prov_id]
        prov_calls = [c for t in prov_turns for c in calls_by_turn.get(t.id, [])]
        providers_out.append(
            {
                "provider_id": prov_id,
                "display_name": "Codex" if prov_id == "codex" else "Antigravity",
                "capabilities": CODEX_CAPABILITIES if prov_id == "codex" else ANTIGRAVITY_CAPABILITIES,
                "totals": aggregate_canonical(prov_steps, turns=prov_turns, tool_calls=prov_calls),
            }
        )

    # Context & step distributions
    step_inputs = [st.usage.input_tokens for st in selection.steps if st.usage.input_tokens is not None]
    step_occupancies: list[float] = []
    occ_buckets = {"lt_25": 0, "25_to_50": 0, "50_to_75": 0, "75_to_90": 0, "gte_90": 0, "window_unknown": 0}
    context_spikes: list[dict[str, Any]] = []

    for tr in selection.turns:
        t_steps = sorted(steps_by_turn.get(tr.id, []), key=lambda s: (s.order, s.timestamp))
        prev_in: int | None = None
        prev_ops: list[str] = []
        for idx, st in enumerate(t_steps):
            inp = st.usage.input_tokens
            if inp is not None:
                if st.context_window and st.context_window > 0:
                    occ = inp / st.context_window
                    step_occupancies.append(occ)
                    if occ < 0.25:
                        occ_buckets["lt_25"] += 1
                    elif occ < 0.50:
                        occ_buckets["25_to_50"] += 1
                    elif occ < 0.75:
                        occ_buckets["50_to_75"] += 1
                    elif occ < 0.90:
                        occ_buckets["75_to_90"] += 1
                    else:
                        occ_buckets["gte_90"] += 1
                else:
                    occ_buckets["window_unknown"] += 1
                if idx > 0 and prev_in is not None:
                    delta = inp - prev_in
                    if delta != 0:
                        context_spikes.append(
                            {
                                "turn_id": tr.id,
                                "step_id": st.id,
                                "step_order": st.order + 1,
                                "provider_id": tr.provider_id,
                                "model": st.raw_model,
                                "delta_tokens": delta,
                                "input_tokens": inp,
                                "preceding_operations": list(prev_ops),
                                "prompt_preview": tr.prompt_preview[:120],
                            }
                        )
                prev_in = inp
            prev_ops = [c.display_name for c in calls_by_step.get(st.id, [])]

    largest_positive_spikes = sorted(
        [sp for sp in context_spikes if sp["delta_tokens"] > 0],
        key=lambda x: x["delta_tokens"],
        reverse=True,
    )[:20]

    # Preceding equivalent calendar interval comparison (when bounded date filter is active)
    period_comparison: dict[str, Any] | None = None
    start_utc, end_utc = selection.date_window_utc
    if start_utc is not None:
        eff_end = end_utc if end_utc is not None else local_now.timestamp()
        interval_sec = max(1.0, eff_end - start_utc)
        if selection.query.days and selection.query.days > 0 and end_utc is None:
            # Align preceding period to exact local calendar day count `[start - N days, start)`
            start_dt_loc = datetime.fromtimestamp(start_utc, tz=tz)
            prev_start_date = start_dt_loc.date() - timedelta(days=selection.query.days)
            prev_start_utc = datetime(
                prev_start_date.year, prev_start_date.month, prev_start_date.day, 0, 0, 0, tzinfo=tz
            ).timestamp()
            prev_end_utc = start_utc
            includes_partial_today = True
        else:
            prev_start_utc = start_utc - interval_sec
            prev_end_utc = start_utc
            today_start = datetime(local_now.year, local_now.month, local_now.day, 0, 0, 0, tzinfo=tz).timestamp()
            includes_partial_today = eff_end > today_start

        prev_q = SelectionQuery(
            scope_kind=selection.query.scope_kind,
            providers=selection.query.providers,
            project_ids=selection.query.project_ids,
            session_ids=selection.query.session_ids,
            models=selection.query.models,
            model_scope=selection.query.model_scope,
            origins=selection.query.origins,
            statuses=selection.query.statuses,
            efforts=selection.query.efforts,
            tool_names=selection.query.tool_names,
            tool_categories=selection.query.tool_categories,
            days=None,
            date_from=prev_start_utc,
            date_to=prev_end_utc,
            date_anchor=selection.query.date_anchor,
            search=selection.query.search,
            search_include_tool_results=selection.query.search_include_tool_results,
        )
        prev_sel = repo.resolve_selection(prev_q, now_dt=now_dt)
        curr_tot = selection.totals
        prev_tot = prev_sel.totals

        def _pct_change(curr_v: float | int | None, prev_v: float | int | None) -> float | None:
            if curr_v is None or prev_v is None or prev_v == 0:
                return None
            return (float(curr_v) - float(prev_v)) / float(prev_v)

        period_comparison = {
            "current_window_utc": [start_utc, eff_end],
            "preceding_window_utc": [prev_start_utc, prev_end_utc],
            "includes_partial_current_day": includes_partial_today,
            "preceding_totals": prev_tot,
            "changes": {
                "processed_tokens_pct": _pct_change(curr_tot["processed_tokens"], prev_tot["processed_tokens"]),
                "distinct_turns_pct": _pct_change(curr_tot["distinct_turns"], prev_tot["distinct_turns"]),
                "cost_usd_pct": _pct_change(curr_tot["cost_usd"], prev_tot["cost_usd"]),
                "cache_hit_ratio_delta": (
                    (curr_tot["cache_hit_ratio"] - prev_tot["cache_hit_ratio"])
                    if (curr_tot["cache_hit_ratio"] is not None and prev_tot["cache_hit_ratio"] is not None)
                    else None
                ),
            },
        }

    return {
        "schema_version": SCHEMA_VERSION,
        "dataset_version": selection.dataset_version,
        "totals": selection.totals,
        "time_series": _local_bucket_series(repo, selection, now_dt=local_now),
        "period_comparison": period_comparison,
        "distributions": {
            "prompt_processed_tokens": distribution_summary(
                turn_processed_tokens,
                denominator_label="turns with at least one step having valid input and output token counts",
            ),
            "fully_priced_prompt_cost_usd": {
                **distribution_summary(
                    fully_priced_turn_costs,
                    denominator_label="fully priced turns (100% of turn steps matched a configured price record)",
                ),
                "partial_turns_excluded": partial_turn_count,
                "partial_turns_known_subtotal_usd": float(partial_turns_known_cost) if partial_turn_count > 0 else None,
                "unpriced_turns_excluded": unpriced_turn_count,
            },
            "step_input_tokens": distribution_summary(
                step_inputs,
                denominator_label="unique model steps with valid input token counts",
            ),
            "step_occupancy_ratio": distribution_summary(
                step_occupancies,
                denominator_label="unique model steps with both valid input tokens and recorded context_window",
            ),
            "turn_duration_ms": {
                **distribution_summary(
                    turn_durations_ms,
                    denominator_label="turns with recorded duration_ms or derived turn completion interval",
                ),
                "recorded_duration_count": recorded_dur_count,
                "derived_interval_count": derived_dur_count,
            },
            "first_token_latency_ms": distribution_summary(
                first_token_latencies_ms,
                denominator_label="turns with recorded time_to_first_token_ms",
            ),
        },
        "rates": {
            "aborted_turn_rate": (aborted_turns / known_status_turns) if known_status_turns > 0 else None,
            "aborted_turns": aborted_turns,
            "known_status_turns": known_status_turns,
            "subagent_turn_share": (subagent_turns / len(selection.turns)) if selection.turns else None,
            "subagent_turns": subagent_turns,
            "total_turns": len(selection.turns),
        },
        "subagent_disclosure": {
            "subagent_sessions_total": subagent_sessions_total,
            "subagent_sessions_with_recorded_parent": subagent_sessions_linked,
            "subagent_sessions_unlinked": subagent_sessions_total - subagent_sessions_linked,
            "rollup_rule": "Cross-session and cross-provider totals take the set union of unique step IDs so subagent usage is never counted twice.",
        },
        "context": {
            "peak_single_request_input_tokens": selection.totals["peak_input_tokens"],
            "cumulative_processed_tokens": selection.totals["processed_tokens"],
            "distinction_note": "Peak single-request input is the largest individual model call; cumulative processed tokens sum re-sent context across every step.",
            "occupancy_buckets": occ_buckets,
            "largest_spikes": largest_positive_spikes,
        },
        "patterns": {
            "active_days_count": len(active_local_dates),
            "turns_by_local_hour": by_hour,
            "turns_by_weekday_mon0": by_weekday,
        },
        "projects": projects_out,
        "sessions": sessions_out[:100],
        "models": models_out,
        "efforts": efforts_out,
        "providers": providers_out,
    }


def compute_insights(
    repo: Repository,
    selection: ResolvedSelection,
    *,
    include_dismissed: bool = False,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Deterministic, evidence-linked rule engine. Requires real measured records and adequate samples."""
    state_snap = repo.local_state.snapshot()
    thresholds = (state_snap.get("preferences") or {}).get("insight_thresholds") or {}
    dismissed_map: dict[str, float] = state_snap.get("dismissed_insights") or {}

    occ_thresh = float(thresholds.get("high_occupancy_ratio", 0.70))
    jump_thresh = int(thresholds.get("large_context_jump_tokens", 20000))
    reason_share_thresh = float(thresholds.get("high_reasoning_share", 0.60))
    min_reason_tok = int(thresholds.get("min_reasoning_tokens", 4000))
    repeat_min = int(thresholds.get("repeated_target_min_count", 3))
    large_res_bytes = int(thresholds.get("large_tool_result_bytes", 32768))

    analytics = compute_full_analytics(repo, selection, now_dt=now_dt)
    tools_data = compute_tools_analytics(repo, selection, now_dt=now_dt)
    totals = selection.totals
    cov = totals["coverage"]

    findings: list[dict[str, Any]] = []

    def _count(n: int, noun: str) -> str:
        return f"{n:,} {noun}" + ("" if n == 1 else "s")

    def _add_finding(
        *,
        rule_id: str,
        group: str,
        title: str,
        evidence_summary: str,
        sample_count: int,
        explanation: str,
        recommendation: str,
        copy_instruction: str | None,
        limitations: str,
        turn_ids: list[str],
        step_ids: list[str] | None = None,
        measured_values: dict[str, Any] | None = None,
    ) -> None:
        anchor_id = turn_ids[0] if turn_ids else "scope"
        fingerprint = f"{rule_id}:{anchor_id}"
        is_dismissed = fingerprint in dismissed_map
        findings.append(
            {
                "id": f"insight:{fingerprint}",
                "fingerprint": fingerprint,
                "rule_id": rule_id,
                "version": "2.0",
                "group": group,  # 'worth_reviewing' | 'context_and_caching' | 'data_coverage'
                "title": title,
                "evidence_summary": evidence_summary,
                "sample_count": sample_count,
                "explanation": explanation,
                "recommendation": recommendation,
                "copy_instruction": copy_instruction,
                "limitations": limitations,
                "evidence_turn_ids": turn_ids[:8],
                "evidence_step_ids": (step_ids or [])[:8],
                "measured_values": measured_values or {},
                "dismissed": is_dismissed,
            }
        )

    steps_by_turn: dict[str, list[Any]] = {}
    for st in selection.steps:
        steps_by_turn.setdefault(st.turn_id, []).append(st)

    # Rule 1: High context window occupancy
    high_occ_turns: list[tuple[float, int, int, Any]] = []
    for tr in selection.turns:
        if not tr.context_window or tr.context_window <= 0:
            continue
        t_steps = steps_by_turn.get(tr.id, [])
        peaks = [s.usage.input_tokens for s in t_steps if s.usage.input_tokens is not None]
        if not peaks:
            continue
        pk = max(peaks)
        occ = pk / tr.context_window
        if occ >= occ_thresh:
            high_occ_turns.append((occ, pk, tr.context_window, tr))
    if high_occ_turns:
        high_occ_turns.sort(key=lambda x: x[0], reverse=True)
        top_occ, top_pk, top_win, top_tr = high_occ_turns[0]
        _add_finding(
            rule_id="high_context_occupancy",
            group="context_and_caching",
            title="Requests approached the recorded context window",
            evidence_summary=f"{_count(len(high_occ_turns), 'prompt')} reached ≥{occ_thresh * 100:.0f}% input occupancy (peak {top_occ * 100:.1f}%: {top_pk:,} / {top_win:,} tokens).",
            sample_count=cov["occupancy_known_steps"],
            explanation="As a session grows close to its context capacity, every follow-up step re-sends that accumulated history and risks compaction or truncation.",
            recommendation="When switching to an unrelated task, start a fresh session with a brief handoff summary rather than continuing a saturated thread.",
            copy_instruction="Summarize the current state, modified files, and remaining tasks in 10 bullet points so we can continue cleanly in a fresh session.",
            limitations="Input occupancy compares request input against recorded context_window; output headroom and Antigravity windows (unsupported) are excluded.",
            turn_ids=[x[3].id for x in high_occ_turns],
            measured_values={"peak_occupancy_ratio": round(top_occ, 4), "threshold": occ_thresh, "affected_turns": len(high_occ_turns)},
        )

    # Rule 2: Large context jumps after preceding operations
    spikes = [sp for sp in analytics["context"]["largest_spikes"] if sp["delta_tokens"] >= jump_thresh]
    if spikes:
        top_sp = spikes[0]
        ops_str = ", ".join(top_sp["preceding_operations"][:3]) or "the previous step"
        _add_finding(
            rule_id="large_context_jump",
            group="context_and_caching",
            title="Input grew between steps",
            evidence_summary=f"{_count(len(spikes), 'step')} added ≥{jump_thresh:,} input tokens (largest +{top_sp['delta_tokens']:,} tokens after {ops_str}).",
            sample_count=totals["total_steps"],
            explanation="Later requests can include earlier messages, file excerpts and tool results.",
            recommendation="Inspect the highlighted step in the waterfall and request line-bounded file reads or filtered command output when exploring large files.",
            copy_instruction="Use targeted searches first and read only the relevant line ranges instead of loading entire large files into context.",
            limitations="Context deltas show chronological correlation with preceding operations, not exact per-tool token measurements.",
            turn_ids=list(dict.fromkeys(sp["turn_id"] for sp in spikes)),
            step_ids=[sp["step_id"] for sp in spikes],
            measured_values={"largest_delta_tokens": top_sp["delta_tokens"], "threshold": jump_thresh, "spike_count": len(spikes)},
        )

    # Rule 3: High reasoning share
    heavy_reason_turns: list[tuple[float, int, int, Any]] = []
    for tr in selection.turns:
        t_steps = steps_by_turn.get(tr.id, [])
        t_agg = aggregate_canonical(t_steps, turns=[tr])
        r_tok = t_agg["reasoning_tokens"]
        o_tok = t_agg["output_tokens"]
        if r_tok is not None and o_tok and o_tok > 0 and r_tok >= min_reason_tok:
            share = r_tok / o_tok
            if share >= reason_share_thresh:
                heavy_reason_turns.append((share, r_tok, o_tok, tr))
    if heavy_reason_turns:
        heavy_reason_turns.sort(key=lambda x: (x[1], x[0]), reverse=True)
        top_sh, top_rt, top_ot, _ = heavy_reason_turns[0]
        _add_finding(
            rule_id="high_reasoning_share",
            group="worth_reviewing",
            title="High reasoning share",
            evidence_summary=f"{_count(len(heavy_reason_turns), 'prompt')} used at least {reason_share_thresh * 100:.0f}% of output for reasoning. At the peak, {top_rt:,} of {top_ot:,} output tokens went to reasoning.",
            sample_count=cov["reasoning_known_steps"],
            explanation="Reasoning counts toward the output estimate. Routine edits may need less reasoning than a complex debugging task.",
            recommendation="Try medium or low reasoning effort for formatting and renaming tasks.",
            copy_instruction="Keep the changes minimal and direct; skip broad exploratory refactoring unrelated to the requested edit.",
            limitations="Only steps that explicitly record reasoning token counts are evaluated.",
            turn_ids=[x[3].id for x in heavy_reason_turns],
            measured_values={"top_reasoning_share": round(top_sh, 4), "top_reasoning_tokens": top_rt, "affected_turns": len(heavy_reason_turns)},
        )

    # Rule 4: Cost outlier prompts against historical median/p95 baseline (requires sample_count >= 4)
    cost_dist = analytics["distributions"]["fully_priced_prompt_cost_usd"]
    if cost_dist["sample_count"] >= 4 and cost_dist["median"] and cost_dist["median"] > 0:
        med_c = float(cost_dist["median"])
        p95_c = float(cost_dist["p95"] or med_c)
        cutoff = max(med_c * 3.0, p95_c, 0.05)
        outliers: list[tuple[float, int, Any]] = []
        for tr in selection.turns:
            t_agg = aggregate_canonical(steps_by_turn.get(tr.id, []), turns=[tr])
            if t_agg["pricing_status"] == "full" and t_agg["cost_usd"] is not None and t_agg["cost_usd"] >= cutoff:
                outliers.append((float(t_agg["cost_usd"]), t_agg["total_steps"], tr))
        if outliers:
            outliers.sort(key=lambda x: x[0], reverse=True)
            top_c, top_st_cnt, _ = outliers[0]
            _add_finding(
                rule_id="expensive_prompt_outliers",
                group="worth_reviewing",
                title="Prompts above the usual API estimate",
                evidence_summary=f"{_count(len(outliers), 'prompt')} exceeded ${cutoff:.2f} against a median of ${med_c:.3f} across {cost_dist['sample_count']} fully priced prompts (highest ${top_c:.2f} over {top_st_cnt} steps).",
                sample_count=cost_dist["sample_count"],
                explanation="Multi-step tasks accumulate input tokens across many tool iterations. High cost often reflects legitimate large-scope engineering work, not necessarily waste.",
                recommendation="Open the highest-cost prompt in the profiler to check whether step count, uncached input, or long-context tier (>272K) drove the estimate.",
                copy_instruction=None,
                limitations="Based on configured API-equivalent token rates across fully priced turns; excludes subscription billing.",
                turn_ids=[x[2].id for x in outliers],
                measured_values={"highest_cost_usd": round(top_c, 4), "median_cost_usd": round(med_c, 4), "sample_count": cost_dist["sample_count"]},
            )

    # Rule 5: Repeated identical non-truncated tool targets within a single turn
    per_turn_repeats: list[tuple[int, str, str, str]] = []
    for tr in selection.turns:
        t_calls = [repo.tool_calls[cid] for cid in tr.tool_call_ids if cid in repo.tool_calls]
        seen_in_turn: Counter[tuple[str, str]] = Counter()
        for tc in t_calls:
            if tc.target_preview and len(tc.target_preview) < 320:
                seen_in_turn[(tc.original_name, tc.target_preview)] += 1
        for (tname, targ), cnt in seen_in_turn.most_common(1):
            if cnt >= repeat_min:
                per_turn_repeats.append((cnt, tname, targ, tr.id))
    if per_turn_repeats:
        per_turn_repeats.sort(key=lambda x: x[0], reverse=True)
        top_cnt, top_tname, top_targ, _ = per_turn_repeats[0]
        _add_finding(
            rule_id="repeated_tool_operations",
            group="worth_reviewing",
            title="Repeated calls to the same target",
            evidence_summary=f"{_count(len(per_turn_repeats), 'prompt')} invoked the same tool and target ≥{repeat_min} times (up to {top_cnt}× `{top_tname}` on `{top_targ[:80]}`).",
            sample_count=tools_data["summary"]["total_calls"],
            explanation="Repeated commands may be completely normal (such as rerunning unit tests after iterative fixes) or may indicate retry loops and redundant file reads.",
            recommendation="Inspect the tool timeline in those turns to distinguish intentional verification runs from avoidable retries.",
            copy_instruction="Batch related edits before running the full test suite, and reuse earlier file context when the file has not changed.",
            limitations="Targets at the 320-character preview cap without full argument text are excluded to avoid false equality.",
            turn_ids=[x[3] for x in per_turn_repeats],
            measured_values={"max_repeats_in_turn": top_cnt, "threshold": repeat_min, "turns_flagged": len(per_turn_repeats)},
        )

    # Rule 6: Large tool result payloads
    large_results = [
        r for r in selection.tool_results if r.byte_length is not None and r.byte_length >= large_res_bytes
    ]
    if large_results:
        large_results.sort(key=lambda r: r.byte_length or 0, reverse=True)
        biggest = large_results[0]
        _add_finding(
            rule_id="large_tool_result_payloads",
            group="context_and_caching",
            title="Large tool results",
            evidence_summary=f"{_count(len(large_results), 'tool result')} reached ≥{large_res_bytes // 1024} KiB (largest {(biggest.byte_length or 0) / 1024:.1f} KiB).",
            sample_count=len(selection.tool_results),
            explanation="Long logs and file contents can increase input when later steps include them.",
            recommendation="Prefer quiet test flags (`-q`), tail/filter noisy logs, or read specific line spans.",
            copy_instruction="Run noisy test or build commands with concise output flags so large logs do not flood the context window.",
            limitations="Only providers that record tool result payloads locally (Codex) are included.",
            turn_ids=list(dict.fromkeys(r.turn_id for r in large_results)),
            measured_values={"largest_bytes": biggest.byte_length, "count": len(large_results)},
        )

    # Rule 7: Context cache reuse summary / low cache hit notice
    if cov["cached_known_steps"] >= 3 and totals["cache_hit_ratio"] is not None:
        hit = float(totals["cache_hit_ratio"])
        if hit < 0.25 and (totals["input_tokens"] or 0) >= 10000:
            _add_finding(
                rule_id="low_cache_reuse",
                group="context_and_caching",
                title="Most input tokens were processed uncached",
                evidence_summary=f"Cache reuse was {hit * 100:.1f}% ({totals['cached_input_tokens']:,} cached of {totals['input_tokens']:,} input tokens across {cov['cached_known_steps']} steps).",
                sample_count=cov["cached_known_steps"],
                explanation="Frequent session restarts, cold prefixes, or isolated single-step prompts process most input at uncached API-equivalent rates.",
                recommendation="Keep closely related follow-up edits in the same active thread while context remains focused and well below window limits.",
                copy_instruction=None,
                limitations="API-equivalent cache rates differ from subscription quota formulas.",
                turn_ids=[t.id for t in selection.turns[:4]],
                measured_values={"cache_hit_ratio": round(hit, 4)},
            )
        elif hit >= 0.50 and totals["saved_usd"] and totals["saved_usd"] > 0:
            _add_finding(
                rule_id="healthy_cache_reuse",
                group="context_and_caching",
                title="Frequent reuse of cached input",
                evidence_summary=f"{hit * 100:.1f}% of recorded input came from cache ({totals['cached_input_tokens']:,} / {totals['input_tokens']:,} tokens), reducing API-equivalent estimate by ${totals['saved_usd']:.2f}.",
                sample_count=cov["cached_known_steps"],
                explanation="Repeated input can qualify for the configured cached rate.",
                recommendation="Continue grouping related edits together, starting a new chat only when switching topics or approaching window capacity.",
                copy_instruction=None,
                limitations="Estimated API-rate savings compare cached input against uncached rates; subscription plans meter quota separately.",
                turn_ids=[t.id for t in selection.turns[:3]],
                measured_values={"cache_hit_ratio": round(hit, 4), "saved_usd": round(float(totals["saved_usd"]), 4)},
            )

    # Rule 8: Period-over-period shift
    pc = analytics.get("period_comparison")
    if pc and (pc["preceding_totals"]["distinct_turns"] or 0) >= 3 and (totals["distinct_turns"] or 0) >= 3:
        tok_chg = pc["changes"]["processed_tokens_pct"]
        if tok_chg is not None and abs(tok_chg) >= 0.30:
            direction_word = "increased" if tok_chg > 0 else "decreased"
            _add_finding(
                rule_id="period_over_period_change",
                group="worth_reviewing",
                title=f"Processed token volume {direction_word} vs preceding period",
                evidence_summary=f"Processed tokens {direction_word} by {abs(tok_chg) * 100:.1f}% ({totals['processed_tokens']:,} vs {pc['preceding_totals']['processed_tokens']:,} in preceding equivalent window).",
                sample_count=totals["distinct_turns"] + pc["preceding_totals"]["distinct_turns"],
                explanation="Comparing equal calendar intervals highlights workload shifts across projects, model choices, or multi-step agent runs.",
                recommendation="Check Analytics > Patterns and Projects to see which workspace or model contributed most to the change.",
                copy_instruction=None,
                limitations="Current period includes today's partial day when using rolling day presets." if pc["includes_partial_current_day"] else "Aligned calendar interval comparison.",
                turn_ids=[t.id for t in selection.turns[:3]],
                measured_values={"processed_tokens_pct_change": round(tok_chg, 4)},
            )

    # Rule 9: Data coverage, stale files, or unpriced steps
    if cov["unpriced_steps"] > 0 or cov["stale_steps"] > 0 or cov["invalid_usage_steps"] > 0:
        bits = []
        if cov["unpriced_steps"] > 0:
            bits.append(f"{cov['unpriced_steps']} of {cov['total_steps']} steps lacked a matching price rate")
        if cov["stale_steps"] > 0:
            bits.append(f"{cov['stale_steps']} steps reflect stale last-successful scans of unreadable source files")
        if cov["invalid_usage_steps"] > 0:
            bits.append(f"{cov['invalid_usage_steps']} steps had invalid raw counter relationships excluded from sums")
        affected_tids = [
            tr.id
            for tr in selection.turns
            if tr.is_stale
            or any(
                st.cost_status != "priced" or not st.usage.valid
                for st in steps_by_turn.get(tr.id, [])
            )
        ]
        _add_finding(
            rule_id="data_and_pricing_coverage_gaps",
            group="data_coverage",
            title="Partial pricing or source coverage in current view",
            evidence_summary="; ".join(bits) + ".",
            sample_count=cov["total_steps"],
            explanation="Token Tracker excludes unpriced or invalid fields rather than substituting zero, so displayed USD totals are partial lower bounds.",
            recommendation="Open Settings > Pricing or Diagnostics to configure a local model rate override or inspect unreadable source files.",
            copy_instruction=None,
            limitations="Local overrides apply only to Token Tracker estimates and never modify provider files.",
            turn_ids=affected_tids,
            measured_values={
                "unpriced_steps": cov["unpriced_steps"],
                "stale_steps": cov["stale_steps"],
                "invalid_usage_steps": cov["invalid_usage_steps"],
            },
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "dataset_version": selection.dataset_version,
        "thresholds": thresholds,
        "total_active": sum(1 for f in findings if not f["dismissed"]),
        "total_dismissed_in_scope": sum(1 for f in findings if f["dismissed"]),
        "insights": [f for f in findings if include_dismissed or not f["dismissed"]],
    }


def compare_turns(repo: Repository, turn_ids: list[str]) -> dict[str, Any]:
    """Side-by-side factual comparison of 2+ turns with zero automatic winner/efficiency scoring."""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_id in turn_ids[:8]:
        detail = repo.get_turn_detail(raw_id)
        if detail and detail["id"] not in seen:
            seen.add(detail["id"])
            cat_counts = Counter(
                tc["category"]
                for st in detail.get("steps", [])
                for tc in st.get("tool_calls", [])
            )
            for oc in detail.get("orphan_tool_calls", []):
                cat_counts[oc["category"]] += 1
            items.append(
                {
                    "id": detail["id"],
                    "provider_id": detail["provider_id"],
                    "project_name": detail["project_name"],
                    "origin": detail["origin"],
                    "started_at": detail["started_at"],
                    "status": detail["status"],
                    "primary_model": detail["primary_model"],
                    "models": detail["models"],
                    "effort": detail["effort"],
                    "prompt_preview": detail["prompt"]["preview"],
                    "prompt_char_length": detail["prompt"]["char_length"],
                    "step_count": detail["step_count"],
                    "tool_call_count": detail["tool_call_count"],
                    "tool_categories": dict(cat_counts),
                    "usage": detail["usage"],
                    "context_window": detail["context_window"],
                    "elapsed_ms": detail["elapsed_ms"],
                    "elapsed_provenance": detail["elapsed_provenance"],
                    "first_token_ms": detail["first_token_ms"],
                    "cost": detail["cost"],
                    "annotation": detail["annotation"],
                    "provider_capabilities": detail["provider_capabilities"],
                }
            )
    return {
        "schema_version": SCHEMA_VERSION,
        "dataset_version": repo.version,
        "count": len(items),
        "comparison_note": (
            "Side-by-side comparison reports recorded counters and user-assessed outcomes without ranking a winner. "
            "Lower token use or cost does not imply higher code quality, and missing provider fields are not zero."
        ),
        "turns": items,
    }


def run_cost_simulator(repo: Repository, body: dict[str, Any]) -> dict[str, Any]:
    """Fixed-workload model cost simulator supporting recorded selection per-step repricing and validated manual inputs."""
    target_model = str(body.get("target_model") or "").strip()
    if not target_model:
        raise ValueError("target_model is required")
    cache_mode = str(body.get("cache_mode") or "recorded")
    if cache_mode not in ("recorded", "no_cache", "custom"):
        cache_mode = "recorded"
    custom_ratio = body.get("custom_cache_ratio")
    custom_ratio_val = float(custom_ratio) if custom_ratio is not None else None
    scenario = str(body.get("scenario") or "current")
    if scenario not in ("current", "historical"):
        scenario = "current"

    mode = str(body.get("mode") or "selection")
    if mode == "manual":
        shape = str(body.get("request_shape") or "unknown")
        inp = int(body.get("input_tokens") or 0)
        cached = int(body.get("cached_input_tokens") or 0)
        out = int(body.get("output_tokens") or 0)
        if inp < 0 or cached < 0 or out < 0 or cached > inp:
            raise ValueError("Manual token counts must be non-negative with cached_input_tokens <= input_tokens")

        canonical_target, _ = repo.catalog.resolve_model(target_model)
        rec = repo.catalog.select_record(canonical_target, None) if canonical_target else None
        if rec and rec.long_context_threshold is not None and shape != "single_request":
            return {
                "status": "rejected_ambiguous_shape",
                "mode": "manual",
                "target_model": target_model,
                "matched_model": canonical_target,
                "message": (
                    f"Model '{canonical_target}' has a per-request >{rec.long_context_threshold:,} input tier rule. "
                    "Aggregate manual totals without per-request step sizes cannot be priced reliably unless request_shape='single_request'."
                ),
            }
        step_dicts = [
            {
                "id": "manual:step:0",
                "input_tokens": inp,
                "cached_input_tokens": cached,
                "uncached_input_tokens": inp - cached,
                "output_tokens": out,
                "timestamp": None,
            }
        ]
        sim = repo.catalog.simulate_steps(
            step_dicts,
            target_model,
            cache_mode=cache_mode,
            custom_cache_ratio=custom_ratio_val,
            scenario=scenario,
        )
        sim["mode"] = "manual"
        sim["original_cost_usd"] = None
        sim["delta_cost_usd"] = None
        return sim

    query = SelectionQuery.from_dict(body.get("selection") if isinstance(body.get("selection"), dict) else {})
    sel = repo.resolve_selection(query)
    step_dicts = [
        {
            "id": st.id,
            "input_tokens": st.usage.input_tokens,
            "cached_input_tokens": st.usage.cached_input_tokens,
            "uncached_input_tokens": st.usage.uncached_input_tokens,
            "output_tokens": st.usage.output_tokens,
            "timestamp": st.timestamp,
        }
        for st in sel.steps
    ]
    sim = repo.catalog.simulate_steps(
        step_dicts,
        target_model,
        cache_mode=cache_mode,
        custom_cache_ratio=custom_ratio_val,
        scenario=scenario,
    )
    orig_cost = sel.totals["cost_usd"]
    sim_cost = sim.get("estimated_cost_usd")
    sim["mode"] = "selection"
    sim["original_cost_usd"] = orig_cost
    sim["original_pricing_status"] = sel.totals["pricing_status"]
    sim["original_priced_steps"] = sel.totals["coverage"]["priced_steps"]
    sim["delta_cost_usd"] = (
        (sim_cost - orig_cost)
        if (sim_cost is not None and orig_cost is not None and sel.totals["pricing_status"] == "full" and sim.get("status") == "ok")
        else None
    )
    return sim


def build_periodic_report(
    repo: Repository,
    body: dict[str, Any],
    *,
    preview_only: bool = False,
) -> dict[str, Any]:
    """Generate weekly (7d) or monthly (30d) deterministic activity reports through the universal export engine."""
    period = str(body.get("period") or "weekly").lower()
    days = 30 if period == "monthly" else 7
    base_sel = dict(body.get("selection") or {})
    base_sel["scope_kind"] = f"{period}_report"
    if not base_sel.get("date_from") and not base_sel.get("date_to"):
        base_sel["days"] = days

    q = SelectionQuery.from_dict(base_sel)
    sel = repo.resolve_selection(q)
    insights_data = compute_insights(repo, sel, include_dismissed=False)

    export_req = {
        "preset": body.get("preset") or "technical_analysis",
        "format": body.get("format") or "markdown",
        "sections": body.get("sections"),
        "privacy": body.get("privacy"),
        "expected_dataset_version": body.get("expected_dataset_version"),
        "allow_latest": body.get("allow_latest", False),
        "selection": base_sel,
    }
    return execute_export(
        repo,
        export_req,
        preview_only=preview_only,
        insights_override=insights_data["insights"],
    )
