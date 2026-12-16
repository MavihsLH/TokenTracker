"""Phase 1 regression and contract tests: canonical data, reconciliation, invariants, pricing, and v2 API."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path

from antigravity import decode_proto, parse_antigravity_file, varint
from app import create_server
from pricing import GEMINI_38_FLASH_EFFECTIVE_UTC, PriceCatalog
from schema import (
    AVAIL_INVALID,
    AVAIL_NOT_RECORDED,
    AVAIL_PRESENT,
    AVAIL_STALE,
    UNKNOWN_PROJECT_ID,
    build_validated_usage,
    make_project_id,
    normalize_workspace_path,
)
from store import LocalStateStore, Repository, SelectionQuery
from usage import parse_codex_file


def _proto_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _proto_bytes_field(field_no: int, payload: bytes) -> bytes:
    tag = (field_no << 3) | 2
    return _proto_varint(tag) + _proto_varint(len(payload)) + payload


def _proto_int_field(field_no: int, val: int) -> bytes:
    tag = (field_no << 3) | 0
    return _proto_varint(tag) + _proto_varint(val)


class Phase1CanonicalTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_codex_delayed_and_multi_explicit_reconciliation(self) -> None:
        """Delayed snapshot S1(total=R1) arriving after R1 and R2 followed by S2(total=R1+R2) must not double-count."""
        p = self.root / "delayed.jsonl"
        u1 = {"input_tokens": 1000, "cached_input_tokens": 800, "output_tokens": 100, "reasoning_output_tokens": 40}
        u2 = {"input_tokens": 1500, "cached_input_tokens": 1200, "output_tokens": 200, "reasoning_output_tokens": 80}
        u_sum = {"input_tokens": 2500, "cached_input_tokens": 2000, "output_tokens": 300, "reasoning_output_tokens": 120}
        lines = [
            {"type": "session_meta", "timestamp": 100, "payload": {"id": "s_delay", "cwd": "/work/alpha"}},
            {"type": "event_msg", "timestamp": 100, "payload": {"type": "task_started", "model_context_window": 200000}},
            {"type": "turn_context", "timestamp": 100, "payload": {"model": "gpt-6.2-sol", "effort": "high"}},
            # Mirrored user messages (should produce 1 turn, not 2)
            {"type": "event_msg", "timestamp": 101, "payload": {"type": "user_message", "message": "Audit parser"}},
            {
                "type": "event_msg",
                "timestamp": 101,
                "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"text": "Audit parser"}]}},
            },
            {"type": "token_usage_record", "timestamp": 102, "payload": {"response_id": "r1", "usage": u1}},
            {"type": "token_usage_record", "timestamp": 103, "payload": {"response_id": "r2", "usage": u2}},
            # Delayed mirror for r1 arriving AFTER r2!
            {"type": "event_msg", "timestamp": 103, "payload": {"type": "token_count", "info": {"total_token_usage": u1}}},
            # Cumulative mirror for r1 + r2 + repeated mirror
            {"type": "event_msg", "timestamp": 104, "payload": {"type": "token_count", "info": {"total_token_usage": u_sum}}},
            {"type": "event_msg", "timestamp": 104, "payload": {"type": "token_count", "info": {"total_token_usage": u_sum}}},
            {"type": "event_msg", "timestamp": 105, "payload": {"type": "task_complete", "duration_ms": 5000}},
        ]
        p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        bundle = parse_codex_file(p)
        self.assertEqual(len(bundle.turns), 1)
        self.assertEqual(len(bundle.steps), 2)
        self.assertEqual([s.usage.input_tokens for s in bundle.steps], [1000, 1500])
        self.assertEqual([s.usage.output_tokens for s in bundle.steps], [100, 200])

    def test_codex_equal_but_distinct_vs_conflicting_duplicate_id(self) -> None:
        p = self.root / "equal_distinct.jsonl"
        u = {"input_tokens": 400, "cached_input_tokens": 100, "output_tokens": 50, "reasoning_output_tokens": 10}
        u_conflict = {"input_tokens": 999, "cached_input_tokens": 100, "output_tokens": 50, "reasoning_output_tokens": 10}
        u_double = {"input_tokens": 800, "cached_input_tokens": 200, "output_tokens": 100, "reasoning_output_tokens": 20}
        lines = [
            {"type": "event_msg", "timestamp": 10, "payload": {"type": "user_message", "message": "Two equal steps"}},
            {"type": "token_usage_record", "timestamp": 11, "payload": {"response_id": "resp_a", "usage": u}},
            # Conflicting duplicate response_id must flag diagnostic and not overwrite resp_a
            {"type": "token_usage_record", "timestamp": 11, "payload": {"response_id": "resp_a", "usage": u_conflict}},
            # Second step has identical usage numbers but distinct response_id -> must NOT be suppressed!
            {"type": "token_usage_record", "timestamp": 12, "payload": {"response_id": "resp_b", "usage": u}},
            {"type": "event_msg", "timestamp": 13, "payload": {"type": "token_count", "info": {"total_token_usage": u_double}}},
        ]
        p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        bundle = parse_codex_file(p)
        self.assertEqual(len(bundle.steps), 2)
        self.assertEqual([s.usage.input_tokens for s in bundle.steps], [400, 400])
        self.assertEqual(bundle.source.ambiguous_events, 1)
        self.assertTrue(any("conflicting_duplicate_response_id:resp_a" in d for d in bundle.source.diagnostics))

    def test_codex_tools_matching_orphans_and_no_hidden_reasoning_text(self) -> None:
        p = self.root / "tools.jsonl"
        long_prompt = "Explain and refactor " + ("X" * 900)
        u = {"input_tokens": 600, "cached_input_tokens": 200, "output_tokens": 120, "reasoning_output_tokens": 60}
        lines = [
            {"type": "event_msg", "timestamp": 20, "payload": {"type": "user_message", "message": long_prompt}},
            {
                "type": "response_item",
                "timestamp": 21,
                "payload": {"type": "reasoning", "summary": [{"text": "SECRET_HIDDEN_THOUGHT_DO_NOT_STORE"}]},
            },
            {
                "type": "response_item",
                "timestamp": 21,
                "payload": {"type": "function_call", "call_id": "c1", "name": "read_file", "arguments": '{"path":"a.py"}'},
            },
            {
                "type": "response_item",
                "timestamp": 21,
                "payload": {"type": "function_call", "call_id": "c2", "name": "exec_command", "arguments": '{"cmd":"pytest"}'},
            },
            {
                "type": "response_item",
                "timestamp": 22,
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "Running checks now."}],
                },
            },
            {"type": "token_usage_record", "timestamp": 22, "payload": {"response_id": "r_step1", "usage": u}},
            # Out-of-order tool results + an unmatched orphan result
            {
                "type": "response_item",
                "timestamp": 23,
                "payload": {
                    "type": "function_call_output",
                    "call_id": "c2",
                    "output": json.dumps({"output": "1 failed", "metadata": {"exit_code": 1, "duration_seconds": 0.45}}),
                },
            },
            {
                "type": "response_item",
                "timestamp": 23,
                "payload": {"type": "function_call_output", "call_id": "c1", "output": "def foo(): pass"},
            },
            {
                "type": "response_item",
                "timestamp": 24,
                "payload": {"type": "function_call_output", "call_id": "c_missing", "output": "orphan result"},
            },
            # Trailing orphan tool call before turn abort
            {
                "type": "response_item",
                "timestamp": 25,
                "payload": {"type": "function_call", "call_id": "c_orphan", "name": "write_file", "arguments": '{"path":"b.py"}'},
            },
            {"type": "event_msg", "timestamp": 26, "payload": {"type": "turn_aborted"}},
        ]
        p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        bundle = parse_codex_file(p)
        tr = bundle.turns[0]
        self.assertEqual(tr.status, "aborted")
        # Full prompt (>500 chars) preserved in content store while preview is 500 chars
        self.assertEqual(len(tr.prompt_preview), 500)
        full_prompt_rec = bundle.contents[tr.prompt_content_id]
        self.assertEqual(full_prompt_rec.full_text, long_prompt)
        # Hidden reasoning text must NEVER exist anywhere in stored contents
        for crec in bundle.contents.values():
            self.assertNotIn("SECRET_HIDDEN_THOUGHT_DO_NOT_STORE", crec.full_text or "")
            self.assertNotIn("SECRET_HIDDEN_THOUGHT_DO_NOT_STORE", crec.preview or "")
        # Assistant reply IS preserved
        st = bundle.steps[0]
        self.assertEqual(bundle.contents[st.assistant_content_id].full_text, "Running checks now.")
        # Out-of-order results matched accurately by call_id
        calls_by_src = {c.source_call_id: c for c in bundle.tool_calls}
        self.assertEqual(calls_by_src["c1"].category, "file_read")
        self.assertEqual(calls_by_src["c1"].status, "completed")
        self.assertEqual(calls_by_src["c2"].category, "shell")
        self.assertEqual(calls_by_src["c2"].status, "error")
        self.assertAlmostEqual(calls_by_src["c2"].duration_ms, 450.0)
        self.assertEqual(calls_by_src["c_orphan"].association_kind, "orphan")
        self.assertIsNone(calls_by_src["c_orphan"].step_id)
        self.assertEqual(len(tr.orphan_call_ids), 1)
        self.assertEqual(len(tr.unmatched_result_ids), 1)

    def test_accounting_invariants_and_null_vs_zero(self) -> None:
        # 1. Missing cached & reasoning counters are None (not_recorded), NOT zero
        u_partial = build_validated_usage(
            usage_id="u1",
            step_id="s1",
            provider_id="codex",
            raw_counters={"input_tokens": 500, "output_tokens": 80},
            input_tokens=500,
            cached_input_tokens=None,
            output_tokens=80,
            reasoning_tokens=None,
        )
        self.assertEqual(u_partial.input_tokens, 500)
        self.assertIsNone(u_partial.cached_input_tokens)
        self.assertIsNone(u_partial.uncached_input_tokens)
        self.assertEqual(u_partial.output_tokens, 80)
        self.assertIsNone(u_partial.reasoning_tokens)
        self.assertIsNone(u_partial.non_reasoning_output_tokens)
        self.assertEqual(u_partial.processed_tokens, 580)
        self.assertEqual(u_partial.field_availability["cached_input_tokens"], AVAIL_NOT_RECORDED)
        self.assertEqual(u_partial.field_availability["reasoning_tokens"], AVAIL_NOT_RECORDED)

        # 2. cached > input marks input split invalid without clamping, while keeping valid output_tokens!
        u_bad_cache = build_validated_usage(
            usage_id="u2",
            step_id="s2",
            provider_id="codex",
            raw_counters={"input_tokens": 100, "cached_input_tokens": 150, "output_tokens": 40, "reasoning_output_tokens": 10},
            input_tokens=100,
            cached_input_tokens=150,
            output_tokens=40,
            reasoning_tokens=10,
        )
        self.assertFalse(u_bad_cache.valid)
        self.assertIsNone(u_bad_cache.input_tokens)
        self.assertIsNone(u_bad_cache.cached_input_tokens)
        self.assertIsNone(u_bad_cache.uncached_input_tokens)
        self.assertEqual(u_bad_cache.raw_counters["cached_input_tokens"], 150)
        self.assertEqual(u_bad_cache.output_tokens, 40)
        self.assertEqual(u_bad_cache.reasoning_tokens, 10)
        self.assertEqual(u_bad_cache.field_availability["cached_input_tokens"], AVAIL_INVALID)

        # 3. reasoning > output marks output/reasoning invalid while keeping valid input split!
        u_bad_reason = build_validated_usage(
            usage_id="u3",
            step_id="s3",
            provider_id="codex",
            raw_counters={"input_tokens": 300, "cached_input_tokens": 100, "output_tokens": 20, "reasoning_output_tokens": 50},
            input_tokens=300,
            cached_input_tokens=100,
            output_tokens=20,
            reasoning_tokens=50,
        )
        self.assertFalse(u_bad_reason.valid)
        self.assertEqual(u_bad_reason.input_tokens, 300)
        self.assertEqual(u_bad_reason.uncached_input_tokens, 200)
        self.assertIsNone(u_bad_reason.output_tokens)
        self.assertIsNone(u_bad_reason.reasoning_tokens)

        # 4. Zero input denominator -> cache_hit_ratio is None
        u_zero_in = build_validated_usage(
            usage_id="u4",
            step_id="s4",
            provider_id="codex",
            raw_counters={"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 10, "reasoning_output_tokens": 0},
            input_tokens=0,
            cached_input_tokens=0,
            output_tokens=10,
            reasoning_tokens=0,
        )
        self.assertTrue(u_zero_in.valid)
        self.assertEqual(u_zero_in.input_tokens, 0)
        self.assertIsNone(u_zero_in.cache_hit_ratio)

    def test_antigravity_repeated_fields_bounds_and_missing_schema(self) -> None:
        # Protobuf bounds tests
        with self.assertRaises(ValueError):
            varint(b"\x80\x80", 0)
        with self.assertRaises(ValueError):
            varint(b"\xff" * 10, 0)  # >64-bit varint overflow
        with self.assertRaises(ValueError):
            decode_proto(b"\x0a\x10abc")  # length 16 > actual 3 bytes
        with self.assertRaises(ValueError):
            decode_proto(b"\x00\x01")  # field number 0 invalid

        # Missing `steps` table handled gracefully as unsupported_schema
        empty_db = self.root / "empty_schema.db"
        con = sqlite3.connect(empty_db)
        con.execute("CREATE TABLE other_table(x INTEGER)")
        con.commit()
        con.close()
        b_empty = parse_antigravity_file(empty_db)
        self.assertEqual(b_empty.source.status, "unsupported_schema")
        self.assertIn("missing_steps_table", b_empty.source.diagnostics)
        self.assertEqual(len(b_empty.turns), 0)

        # Repeated tool calls & repeated prompt parts + absent reasoning field 9
        rich_db = self.root / "rich_ag.db"
        con = sqlite3.connect(rich_db)
        con.executescript(
            "CREATE TABLE gen_metadata(data BLOB);"
            "CREATE TABLE steps(idx INTEGER,step_type INTEGER,metadata BLOB,step_payload BLOB);"
        )
        gm = _proto_bytes_field(1, _proto_int_field(3, 7) + _proto_bytes_field(19, b"Gemini 4 Neon Thinking"))
        con.execute("INSERT INTO gen_metadata VALUES (?)", (gm,))
        # Prompt with two repeated field 19 parts
        user_payload = (
            _proto_bytes_field(19, _proto_bytes_field(2, b"Part one"))
            + _proto_bytes_field(19, _proto_bytes_field(2, b"Part two"))
        )
        # Response step WITHOUT field 9 (reasoning omitted) + TWO repeated field 4 tool calls in one metadata blob
        usage_no_reason = _proto_int_field(1, 7) + _proto_int_field(2, 250) + _proto_int_field(3, 50)
        two_calls = (
            _proto_bytes_field(4, _proto_bytes_field(2, b"view_file") + _proto_bytes_field(3, b'{"path":"one.py"}'))
            + _proto_bytes_field(4, _proto_bytes_field(2, b"grep_search") + _proto_bytes_field(3, b'{"query":"todo"}'))
        )
        step15_md = _proto_bytes_field(1, _proto_int_field(1, 200)) + _proto_bytes_field(9, usage_no_reason) + two_calls
        con.executemany(
            "INSERT INTO steps VALUES (?,?,?,?)",
            [
                (0, 14, _proto_bytes_field(1, _proto_int_field(1, 195)), user_payload),
                (1, 15, step15_md, None),
            ],
        )
        con.commit()
        con.close()

        before = rich_db.read_bytes()
        b_rich = parse_antigravity_file(rich_db)
        self.assertEqual(before, rich_db.read_bytes())
        self.assertEqual(len(b_rich.turns), 1)
        self.assertEqual(b_rich.contents[b_rich.turns[0].prompt_content_id].full_text, "Part one\nPart two")
        self.assertEqual(len(b_rich.tool_calls), 2)
        self.assertEqual([c.original_name for c in b_rich.tool_calls], ["view_file", "grep_search"])
        st = b_rich.steps[0]
        self.assertEqual(st.model_id, "gemini-4-neon")
        self.assertEqual(st.raw_model, "Gemini 4 Neon Thinking")
        self.assertEqual(st.usage.input_tokens, 250)
        self.assertEqual(st.usage.output_tokens, 50)
        # Missing field 9 must stay None (not_recorded), NOT 0!
        self.assertIsNone(st.usage.reasoning_tokens)
        self.assertEqual(st.usage.field_availability["reasoning_tokens"], AVAIL_NOT_RECORDED)
        self.assertEqual(st.usage.field_availability["output_tokens"], AVAIL_PRESENT)

    def test_pricing_boundaries_aliases_and_decimal_precision(self) -> None:
        cat = PriceCatalog()
        # 1. GPT-6.2-sol long-context strictly > 272000 boundary
        at_bound = cat.price_step("gpt-6.2-sol", 272000, 0, 1000, timestamp=1000)
        above_bound = cat.price_step("gpt-6.2-sol", 272001, 0, 1000, timestamp=1000)
        self.assertEqual(at_bound.trace["tier_applied"], "standard")
        self.assertEqual(at_bound.amount_usd, (Decimal(272000) * Decimal("2") + Decimal(1000) * Decimal("10")) / Decimal(1_000_000))
        self.assertEqual(above_bound.trace["tier_applied"], "long_context_gt_272000")
        self.assertEqual(above_bound.amount_usd, (Decimal(272001) * Decimal("4") + Decimal(1000) * Decimal("15")) / Decimal(1_000_000))

        # 2. Gemini 3.8 Flash effective date boundary (1798761600 UTC)
        before_2027 = cat.price_step("gemini-3.8-flash-preview", 1_000_000, 0, 0, timestamp=GEMINI_38_FLASH_EFFECTIVE_UTC - 1)
        at_2027 = cat.price_step("gemini-3.8-flash-preview", 1_000_000, 0, 0, timestamp=GEMINI_38_FLASH_EFFECTIVE_UTC)
        self.assertEqual(before_2027.amount_usd, Decimal("0.75"))
        self.assertEqual(at_2027.amount_usd, Decimal("1.50"))

        # 3. Unrelated GPT variant must NOT silently prefix-match `gpt-5.2`
        unmatched = cat.price_step("gpt-5.2-experimental", 1000, 0, 100, timestamp=1000)
        self.assertEqual(unmatched.status, "unpriced_unknown_model")
        self.assertIsNone(unmatched.amount_usd)

        # 4. Genuine zero usage on priced model is priced $0, distinct from unpriced
        zero_priced = cat.price_step("gpt-6.2-sol", 0, 0, 0, timestamp=1000)
        self.assertEqual(zero_priced.status, "priced")
        self.assertEqual(zero_priced.amount_usd, Decimal("0"))

    def test_project_identity_stale_source_and_cross_provider_reconciliation(self) -> None:
        # Two workspaces with same basename `app` must NOT merge!
        k1, n1 = normalize_workspace_path("C:\\Teams\\Alpha\\app")
        k2, n2 = normalize_workspace_path("C:\\Teams\\Beta\\app")
        self.assertEqual(n1, "app")
        self.assertEqual(n2, "app")
        self.assertNotEqual(make_project_id(k1), make_project_id(k2))

        codex_sessions = self.root / "codex" / "sessions"
        codex_archived = self.root / "codex" / "archived_sessions"
        ag_convs = self.root / "gemini" / "antigravity" / "conversations"
        codex_sessions.mkdir(parents=True)
        codex_archived.mkdir(parents=True)
        ag_convs.mkdir(parents=True)

        # Write mixed-model Codex session + archived older duplicate of same stem
        s_active = codex_sessions / "mix.jsonl"
        s_arch = codex_archived / "mix.jsonl"
        s_arch.write_text(
            json.dumps({"type": "event_msg", "timestamp": 50, "payload": {"type": "user_message", "message": "Old copy"}}) + "\n",
            encoding="utf-8",
        )
        u_a = {"input_tokens": 1000, "cached_input_tokens": 500, "output_tokens": 100, "reasoning_output_tokens": 20}
        u_b = {"input_tokens": 2000, "cached_input_tokens": 1000, "output_tokens": 200, "reasoning_output_tokens": 50}
        s_active.write_text(
            "\n".join(
                json.dumps(x)
                for x in [
                    {"type": "session_meta", "timestamp": 100, "payload": {"id": "mix", "cwd": "/repos/alpha/app"}},
                    {"type": "turn_context", "timestamp": 100, "payload": {"model": "gpt-6.2-sol"}},
                    {"type": "event_msg", "timestamp": 100, "payload": {"type": "user_message", "message": "Mixed model turn"}},
                    {"type": "token_usage_record", "timestamp": 101, "payload": {"response_id": "m1", "model": "gpt-6.2-sol", "usage": u_a}},
                    {"type": "token_usage_record", "timestamp": 102, "payload": {"response_id": "m2", "model": "gpt-5.4-mini", "usage": u_b}},
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        # Write Antigravity DB + legacy .pb file
        (ag_convs / "legacy_only.pb").write_bytes(b"legacy")
        ag_db = ag_convs / "ag_sess.db"
        con = sqlite3.connect(ag_db)
        con.executescript(
            "CREATE TABLE gen_metadata(data BLOB);"
            "CREATE TABLE steps(idx INTEGER,step_type INTEGER,metadata BLOB,step_payload BLOB);"
        )
        con.execute(
            "INSERT INTO gen_metadata VALUES (?)",
            (_proto_bytes_field(1, _proto_int_field(3, 1) + _proto_bytes_field(19, b"gemini-4-neon")),),
        )
        con.executemany(
            "INSERT INTO steps VALUES (?,?,?,?)",
            [
                (0, 14, _proto_bytes_field(1, _proto_int_field(1, 300)), _proto_bytes_field(19, _proto_bytes_field(2, b"AG prompt"))),
                (
                    1,
                    15,
                    _proto_bytes_field(
                        9,
                        _proto_int_field(1, 1)
                        + _proto_int_field(2, 400)
                        + _proto_int_field(3, 60)
                        + _proto_int_field(5, 100)
                        + _proto_int_field(9, 15),
                    ),
                    None,
                ),
            ],
        )
        con.commit()
        con.close()

        repo = Repository(
            {"codex": [codex_sessions, codex_archived], "antigravity": [ag_convs]},
            local_state=LocalStateStore(None),
        )
        repo.refresh()

        diag = repo.get_diagnostics()
        self.assertEqual(diag["providers"]["codex"]["duplicate_sources_skipped"], 1)
        self.assertEqual(diag["providers"]["antigravity"]["legacy_pb_excluded"], 1)

        # Verify cross-provider total reconciles with sum of per-provider and per-model projections
        all_sel = repo.resolve_selection(SelectionQuery())
        self.assertEqual(all_sel.totals["distinct_turns"], 2)
        self.assertEqual(all_sel.totals["total_steps"], 3)
        self.assertEqual(all_sel.totals["input_tokens"], 1000 + 2000 + 500)
        self.assertEqual(all_sel.totals["output_tokens"], 100 + 200 + 60)

        # Model scope `matching_steps` vs `whole_turn` on mixed-model turn
        sol_matching = repo.resolve_selection(SelectionQuery(models=["gpt-6.2-sol"], model_scope="matching_steps"))
        sol_whole = repo.resolve_selection(SelectionQuery(models=["gpt-6.2-sol"], model_scope="whole_turn"))
        self.assertEqual(sol_matching.totals["distinct_turns"], 1)
        self.assertEqual(sol_matching.totals["total_steps"], 1)
        self.assertEqual(sol_matching.totals["input_tokens"], 1000)
        self.assertEqual(sol_whole.totals["total_steps"], 2)
        self.assertEqual(sol_whole.totals["input_tokens"], 3000)

        # Simulate Antigravity DB becoming unreadable/corrupt on disk -> retains last-good data flagged stale!
        good_ag_bytes = ag_db.read_bytes()
        ag_db.write_bytes(b"NOT_A_SQLITE_DB_TEMP_CORRUPT")
        repo.refresh(["antigravity"])
        diag_stale = repo.get_diagnostics()
        self.assertEqual(diag_stale["providers"]["antigravity"]["stale_sources"], 1)
        ag_sel = repo.resolve_selection(SelectionQuery(providers=["antigravity"]))
        self.assertEqual(ag_sel.totals["total_steps"], 1)
        self.assertTrue(ag_sel.turns[0].is_stale)
        c_stale = repo.get_content(ag_sel.turns[0].prompt_content_id)
        self.assertEqual(c_stale["availability"], AVAIL_STALE)

        # Restore valid DB -> stale flag clears!
        ag_db.write_bytes(good_ag_bytes + b"\x00" * 0)
        # Touch mtime/size slightly by vacuum or rewriting
        con2 = sqlite3.connect(ag_db)
        con2.execute("PRAGMA user_version = 2")
        con2.commit()
        con2.close()
        repo.refresh(["antigravity"])
        self.assertEqual(repo.get_diagnostics()["providers"]["antigravity"]["stale_sources"], 0)
        self.assertFalse(repo.resolve_selection(SelectionQuery(providers=["antigravity"])).turns[0].is_stale)

    def test_v2_http_endpoints_and_origin_security(self) -> None:
        codex_dir = self.root / "http_codex" / "sessions"
        codex_dir.mkdir(parents=True)
        (codex_dir / "h1.jsonl").write_text(
            "\n".join(
                json.dumps(x)
                for x in [
                    {"type": "event_msg", "timestamp": 500, "payload": {"type": "user_message", "message": "HTTP v2 test " + ("Z" * 600)}},
                    {
                        "type": "token_usage_record",
                        "timestamp": 501,
                        "payload": {
                            "response_id": "hr1",
                            "model": "gpt-6.2-sol",
                            "usage": {"input_tokens": 800, "cached_input_tokens": 400, "output_tokens": 90, "reasoning_output_tokens": 30},
                        },
                    },
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        srv = create_server(
            port=0,
            codex_home=self.root / "http_codex",
            gemini_home=self.root / "http_gemini",
            in_memory_state=True,
        )
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        port = srv.server_port
        base = f"http://127.0.0.1:{port}"

        # Summary & Turns list (no raw full text in list payload)
        req_turns = urllib.request.Request(f"{base}/api/v2/turns", headers={"X-Tracker": "local"})
        with urllib.request.urlopen(req_turns) as resp:
            payload = json.loads(resp.read())
            self.assertEqual(payload["total_count"], 1)
            turn_item = payload["turns"][0]
            self.assertEqual(len(turn_item["prompt"]["preview"]), 500)
            self.assertTrue(turn_item["prompt"]["is_truncated_preview"])
            self.assertNotIn("text", turn_item["prompt"])
            cid = turn_item["prompt"]["content_id"]

        # Lazy full content retrieval
        req_content = urllib.request.Request(f"{base}/api/v2/content/{cid}", headers={"X-Tracker": "local"})
        with urllib.request.urlopen(req_content) as resp:
            c_payload = json.loads(resp.read())
            self.assertEqual(c_payload["content"]["char_length"], 613)
            self.assertTrue(c_payload["content"]["content"].endswith("Z" * 600))

        # POST without Origin or with cross-site Origin must return 403
        bad_post = urllib.request.Request(
            f"{base}/api/v2/refresh",
            data=b"{}",
            method="POST",
            headers={"X-Tracker": "local", "Content-Type": "application/json", "Origin": "https://evil.example"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(bad_post)
        self.assertEqual(ctx.exception.code, 403)

        # POST with valid same-origin succeeds
        good_post = urllib.request.Request(
            f"{base}/api/v2/refresh",
            data=b"{}",
            method="POST",
            headers={"X-Tracker": "local", "Content-Type": "application/json", "Origin": base},
        )
        with urllib.request.urlopen(good_post) as resp:
            self.assertEqual(resp.status, 200)


if __name__ == "__main__":
    unittest.main()
