"""Phase 3, 5, and 6 backend verification: profiler, tools analytics, rollups, insights, simulator, quotas, search, annotations, and reports."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from analytics import (
    build_periodic_report,
    compare_turns,
    compute_full_analytics,
    compute_insights,
    compute_tools_analytics,
    quantile_linear,
    run_cost_simulator,
)
from store import LocalStateStore, Repository, SelectionQuery


class AnalyticsAndAdvancedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.codex_dir = self.root / "codex" / "sessions"
        self.ag_dir = self.root / "gemini" / "antigravity" / "conversations"
        self.codex_dir.mkdir(parents=True)
        self.ag_dir.mkdir(parents=True)
        self.data_dir = self.root / "local_user_state"

        # Anchor synthetic timestamps near a known reference date
        self.now_ts = 1797379200.0  # 2026-12-16 00:00:00 UTC
        self.now_dt = datetime.fromtimestamp(self.now_ts, tz=timezone.utc)

        # Build multi-session synthetic Codex dataset:
        # 1) Primary project session with context jump, high occupancy, high reasoning, repeated commands, large result, quota history
        big_output = "LINE_DATA\n" * 4000  # ~40 KB > 32 KiB threshold
        s1_lines = [
            {"type": "session_meta", "timestamp": self.now_ts - 3600, "payload": {"id": "main_sess", "cwd": "/work/core"}},
            {"type": "event_msg", "timestamp": self.now_ts - 3600, "payload": {"type": "task_started", "model_context_window": 100000}},
            {"type": "turn_context", "timestamp": self.now_ts - 3600, "payload": {"model": "gpt-6.2-sol", "effort": "high"}},
            {
                "type": "event_msg",
                "timestamp": self.now_ts - 3590,
                "payload": {"type": "user_message", "message": "Optimize query planner " + ("PADDING " * 80) + "BEYOND_500_SEARCH_TOKEN"},
            },
            # 3 repeated pytest shell calls in one turn + 1 read_file
            {"type": "response_item", "timestamp": self.now_ts - 3580, "payload": {"type": "function_call", "call_id": "tc1", "name": "read_file", "arguments": '{"path":"planner.py"}'}},
            {"type": "response_item", "timestamp": self.now_ts - 3575, "payload": {"type": "function_call", "call_id": "tc2", "name": "exec_command", "arguments": '{"cmd":"pytest -q"}'}},
            {
                "type": "token_usage_record",
                "timestamp": self.now_ts - 3570,
                "payload": {"response_id": "s1_r1", "usage": {"input_tokens": 20000, "cached_input_tokens": 10000, "output_tokens": 1000, "reasoning_output_tokens": 500}},
            },
            {
                "type": "event_msg",
                "timestamp": self.now_ts - 3570,
                "payload": {
                    "type": "token_count",
                    "info": {"total_token_usage": {"input_tokens": 20000, "cached_input_tokens": 10000, "output_tokens": 1000, "reasoning_output_tokens": 500}},
                    "rate_limits": {"primary": {"used_percent": 20, "window_minutes": 300, "resets_at": self.now_ts + 7200}, "plan_type": "pro"},
                },
            },
            {"type": "response_item", "timestamp": self.now_ts - 3560, "payload": {"type": "function_call_output", "call_id": "tc1", "output": big_output}},
            {"type": "response_item", "timestamp": self.now_ts - 3555, "payload": {"type": "function_call_output", "call_id": "tc2", "output": "Exit code: 1\nWall time: 1.2 seconds\nOutput:\nRAW_RESULT_ONLY_NEEDLE"}},
            {"type": "response_item", "timestamp": self.now_ts - 3500, "payload": {"type": "function_call", "call_id": "tc3", "name": "exec_command", "arguments": '{"cmd":"pytest -q"}'}},
            {"type": "response_item", "timestamp": self.now_ts - 3400, "payload": {"type": "function_call", "call_id": "tc4", "name": "exec_command", "arguments": '{"cmd":"pytest -q"}'}},
            # Step 2 jumps from 20,000 -> 82,000 input (+62,000 spike, 82% occupancy >= 70%), and 5000/6000 = 83% reasoning
            {
                "type": "token_usage_record",
                "timestamp": self.now_ts - 2400,
                "payload": {"response_id": "s1_r2", "usage": {"input_tokens": 82000, "cached_input_tokens": 60000, "output_tokens": 6000, "reasoning_output_tokens": 5000}},
            },
            {
                "type": "event_msg",
                "timestamp": self.now_ts - 2400,
                "payload": {
                    "type": "token_count",
                    "info": {"total_token_usage": {"input_tokens": 102000, "cached_input_tokens": 70000, "output_tokens": 7000, "reasoning_output_tokens": 5500}},
                    "rate_limits": {"primary": {"used_percent": 35, "window_minutes": 300, "resets_at": self.now_ts + 7200}, "plan_type": "pro"},
                },
            },
            {"type": "event_msg", "timestamp": self.now_ts - 1200, "payload": {"type": "task_complete", "duration_ms": 12000, "time_to_first_token_ms": 850}},
            # Third quota observation in same reset cycle (>5 min span, monotonic increasing 20 -> 35 -> 50)
            {
                "type": "event_msg",
                "timestamp": self.now_ts - 600,
                "payload": {
                    "type": "token_count",
                    "info": {},
                    "rate_limits": {"primary": {"used_percent": 50, "window_minutes": 300, "resets_at": self.now_ts + 7200}, "plan_type": "pro"},
                },
            },
        ]
        (self.codex_dir / "main_sess.jsonl").write_text("\n".join(json.dumps(x) for x in s1_lines) + "\n", encoding="utf-8")

        # 2) Linked subagent session + preceding-period turns so sample counts & period comparisons work cleanly
        s2_lines = [
            {
                "type": "session_meta",
                "timestamp": self.now_ts - 3000,
                "payload": {"id": "sub_sess", "cwd": "/work/core", "thread_source": "subagent", "parent_session_id": "main_sess"},
            },
            {"type": "event_msg", "timestamp": self.now_ts - 2990, "payload": {"type": "user_message", "message": "Subagent helper check"}},
            {
                "type": "token_usage_record",
                "timestamp": self.now_ts - 2980,
                "payload": {"response_id": "sub_r1", "model": "gpt-5.4-mini", "usage": {"input_tokens": 4000, "cached_input_tokens": 2000, "output_tokens": 300, "reasoning_output_tokens": 50}},
            },
            {"type": "event_msg", "timestamp": self.now_ts - 2970, "payload": {"type": "task_complete", "duration_ms": 3000}},
        ]
        (self.codex_dir / "sub_sess.jsonl").write_text("\n".join(json.dumps(x) for x in s2_lines) + "\n", encoding="utf-8")

        # 3) Preceding-week session (10 days ago) for 7-day period comparison
        old_ts = self.now_ts - (10 * 86400)
        s3_lines = [
            {"type": "session_meta", "timestamp": old_ts, "payload": {"id": "old_sess", "cwd": "/work/other"}},
            {"type": "event_msg", "timestamp": old_ts + 1, "payload": {"type": "user_message", "message": "Previous week task 1"}},
            {"type": "token_usage_record", "timestamp": old_ts + 2, "payload": {"response_id": "o1", "model": "gpt-5.4-mini", "usage": {"input_tokens": 2000, "cached_input_tokens": 1000, "output_tokens": 100, "reasoning_output_tokens": 0}}},
            {"type": "event_msg", "timestamp": old_ts + 10, "payload": {"type": "user_message", "message": "Previous week task 2"}},
            {"type": "token_usage_record", "timestamp": old_ts + 12, "payload": {"response_id": "o2", "model": "gpt-5.4-mini", "usage": {"input_tokens": 2500, "cached_input_tokens": 1000, "output_tokens": 120, "reasoning_output_tokens": 0}}},
            {"type": "event_msg", "timestamp": old_ts + 20, "payload": {"type": "user_message", "message": "Previous week task 3"}},
            {"type": "token_usage_record", "timestamp": old_ts + 22, "payload": {"response_id": "o3", "model": "gpt-5.4-mini", "usage": {"input_tokens": 3000, "cached_input_tokens": 1500, "output_tokens": 150, "reasoning_output_tokens": 0}}},
        ]
        (self.codex_dir / "old_sess.jsonl").write_text("\n".join(json.dumps(x) for x in s3_lines) + "\n", encoding="utf-8")

        self.state_store = LocalStateStore(self.data_dir)
        self.repo = Repository(
            {"codex": [self.codex_dir], "antigravity": [self.ag_dir]},
            local_state=self.state_store,
        )
        self.repo.refresh()

    def test_quantiles_tools_analytics_and_profiler_highlights(self) -> None:
        self.assertIsNone(quantile_linear([], 0.5))
        self.assertEqual(quantile_linear([10, 20, 30, 40], 0.5), 25.0)

        sel = self.repo.resolve_selection(SelectionQuery(), now_dt=self.now_dt)
        tools_an = compute_tools_analytics(self.repo, sel, now_dt=self.now_dt)
        self.assertEqual(tools_an["summary"]["total_calls"], 4)
        self.assertEqual(tools_an["summary"]["recorded_error_count"], 1)
        # `pytest -q` repeated 3 times
        self.assertEqual(tools_an["repeated_targets"][0]["target_preview"], "pytest -q")
        self.assertEqual(tools_an["repeated_targets"][0]["count"], 3)

        # Turn profiler highlights context spike (+62,000 tokens on step 1)
        detail = self.repo.get_turn_detail("codex:turn:main_sess:0")
        self.assertEqual(detail["highlights"]["largest_context_spike_tokens"], 62000)
        self.assertEqual(detail["highlights"]["largest_context_spike_step_id"], "codex:turn:main_sess:0:step:1")
        # Large 40KB tool result is truncated inline (`inline_truncated=True`) so overview/detail payloads stay lean
        step0_read_res = detail["steps"][0]["tool_calls"][0]["results"][0]
        self.assertTrue(step0_read_res["inline_truncated"])
        self.assertIsNone(step0_read_res["inline_content"])
        # Lazy content retrieval fetches full 40KB text cleanly
        lazy_c = self.repo.get_content(step0_read_res["content_id"])
        self.assertEqual(lazy_c["byte_length"], len(("LINE_DATA\n" * 4000).encode("utf-8")))

    def test_insights_thresholds_dismissal_and_subagent_union(self) -> None:
        sel = self.repo.resolve_selection(SelectionQuery(), now_dt=self.now_dt)
        ins = compute_insights(self.repo, sel, now_dt=self.now_dt)
        rule_ids = {f["rule_id"] for f in ins["insights"]}
        self.assertIn("high_context_occupancy", rule_ids)
        self.assertIn("large_context_jump", rule_ids)
        self.assertIn("high_reasoning_share", rule_ids)
        self.assertIn("repeated_tool_operations", rule_ids)
        self.assertIn("large_tool_result_payloads", rule_ids)

        # Dismiss one insight and confirm it hides by default and reappears with include_dismissed=True
        first_fp = ins["insights"][0]["fingerprint"]
        self.state_store.dismiss_insight(first_fp, dismissed=True)
        ins_after = compute_insights(self.repo, sel, include_dismissed=False, now_dt=self.now_dt)
        self.assertEqual(ins_after["total_dismissed_in_scope"], 1)
        self.assertNotIn(first_fp, {f["fingerprint"] for f in ins_after["insights"]})
        ins_with_dis = compute_insights(self.repo, sel, include_dismissed=True, now_dt=self.now_dt)
        self.assertIn(first_fp, {f["fingerprint"] for f in ins_with_dis["insights"]})

        # Subagent disclosure & unique step set-union check (main_sess + sub_sess in /work/core never double-counted)
        full_an = compute_full_analytics(self.repo, sel, now_dt=self.now_dt)
        self.assertEqual(full_an["subagent_disclosure"]["subagent_sessions_total"], 1)
        self.assertEqual(full_an["subagent_disclosure"]["subagent_sessions_with_recorded_parent"], 1)
        core_proj = next(p for p in full_an["projects"] if p["display_name"] == "core")
        # 20,000 + 82,000 (main_sess) + 4,000 (sub_sess) = 106,000 input tokens exactly once
        self.assertEqual(core_proj["totals"]["input_tokens"], 106000)

    def test_search_scopes_annotations_persistence_and_project_merge(self) -> None:
        # 1. Full-text search beyond 500 chars finds prompt tail
        q_tail = self.repo.resolve_selection(SelectionQuery(search="BEYOND_500_SEARCH_TOKEN"))
        self.assertEqual(len(q_tail.turns), 1)

        # 2. Raw tool result search is OFF by default, ON only when `search_include_tool_results=True`
        q_res_off = self.repo.resolve_selection(SelectionQuery(search="RAW_RESULT_ONLY_NEEDLE", search_include_tool_results=False))
        q_res_on = self.repo.resolve_selection(SelectionQuery(search="RAW_RESULT_ONLY_NEEDLE", search_include_tool_results=True))
        self.assertEqual(len(q_res_off.turns), 0)
        self.assertEqual(len(q_res_on.turns), 1)

        # 3. Annotations persist to disk and survive `rebuild_index()`!
        tid = "codex:turn:main_sess:0"
        self.state_store.set_annotation(tid, tags=["perf", "sql"], bookmark=True, notes="Key spike case", manual_outcome="succeeded")
        self.repo.rebuild_index()
        reloaded_state = LocalStateStore(self.data_dir)
        ann = reloaded_state.get_annotation(tid)
        self.assertTrue(ann["bookmark"])
        self.assertEqual(ann["manual_outcome"], "succeeded")
        self.assertEqual(ann["tags"], ["perf", "sql"])

        # Bookmark & tag filter resolves cleanly
        q_bm = self.repo.resolve_selection(SelectionQuery(bookmarks_only=True, tag="sql"))
        self.assertEqual([t.id for t in q_bm.turns], [tid])

        # 4. Project alias & merge combines `/work/other` into `/work/core` while rejecting `project:unknown`
        with self.assertRaises(ValueError):
            self.state_store.set_project_alias("project:unknown", display_name="Fake")
        proj_ids = {p.display_name: p.id for p in self.repo.projects.values() if not p.is_unknown}
        self.state_store.set_project_alias(proj_ids["other"], merged_into=proj_ids["core"])
        self.state_store.set_project_alias(proj_ids["core"], display_name="Core Monorepo")
        self.repo.notify_settings_changed()
        self.assertEqual(self.repo.projects[proj_ids["core"]].display_name, "Core Monorepo")
        merged_sel = self.repo.resolve_selection(SelectionQuery(project_ids=[proj_ids["core"]]))
        self.assertEqual(merged_sel.totals["distinct_turns"], 5)

    def test_compare_simulator_quota_projection_and_periodic_reports(self) -> None:
        # 1. Prompt comparison (no winner/score fields)
        cmp_res = compare_turns(self.repo, ["codex:turn:main_sess:0", "codex:turn:sub_sess:0"])
        self.assertEqual(cmp_res["count"], 2)
        self.assertNotIn("winner", cmp_res)

        # 2. Cost simulator: recorded vs no_cache vs manual ambiguous shape rejection
        sim_rec = run_cost_simulator(
            self.repo,
            {
                "mode": "selection",
                "target_model": "gpt-5.4-mini",
                "cache_mode": "recorded",
                "selection": {"scope_kind": "single_turn", "turn_ids": ["codex:turn:main_sess:0"]},
            },
        )
        sim_nocache = run_cost_simulator(
            self.repo,
            {
                "mode": "selection",
                "target_model": "gpt-5.4-mini",
                "cache_mode": "no_cache",
                "selection": {"scope_kind": "single_turn", "turn_ids": ["codex:turn:main_sess:0"]},
            },
        )
        self.assertEqual(sim_rec["status"], "ok")
        self.assertLess(sim_rec["estimated_cost_usd"], sim_nocache["estimated_cost_usd"])

        # Manual aggregate without single_request shape rejected on tiered GPT model
        sim_ambig = run_cost_simulator(
            self.repo,
            {"mode": "manual", "target_model": "gpt-6.2-sol", "input_tokens": 400000, "cached_input_tokens": 0, "output_tokens": 2000},
        )
        self.assertEqual(sim_ambig["status"], "rejected_ambiguous_shape")
        sim_single = run_cost_simulator(
            self.repo,
            {
                "mode": "manual",
                "request_shape": "single_request",
                "target_model": "gpt-6.2-sol",
                "input_tokens": 300000,
                "cached_input_tokens": 0,
                "output_tokens": 1000,
            },
        )
        self.assertEqual(sim_single["status"], "ok")
        self.assertAlmostEqual(sim_single["estimated_cost_usd"], 1.215)

        # 3. Quota history & projection within active reset window vs stale past-reset window
        q_active = self.repo.get_quota_summary(now_ts=self.now_ts)
        self.assertEqual(q_active["codex"]["snapshot_count"], 3)
        self.assertFalse(q_active["antigravity"]["supported"])
        prim = q_active["codex"]["latest"]["primary"]
        self.assertFalse(prim["is_past_reset"])
        self.assertIsNotNone(prim["projection"])
        self.assertEqual(prim["projection"]["sample_count"], 3)

        # After reset time passes, snapshot stays at 50%, marked past_reset/stale, and projection is disabled!
        q_expired = self.repo.get_quota_summary(now_ts=self.now_ts + 10000)
        prim_exp = q_expired["codex"]["latest"]["primary"]
        self.assertEqual(prim_exp["used_percent"], 50.0)
        self.assertTrue(prim_exp["is_past_reset"])
        self.assertIsNone(prim_exp["projection"])

        # 4. Periodic weekly report via universal export engine
        rep = build_periodic_report(self.repo, {"period": "weekly", "format": "markdown"}, preview_only=False)
        self.assertFalse(rep["conflict"])
        self.assertIn("weekly_report", rep["text"])
        self.assertIn("## 4. Deterministic Findings", rep["text"])


if __name__ == "__main__":
    unittest.main()
