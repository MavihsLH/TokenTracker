"""Phase 2 contract tests: universal exports, scopes, redaction, escaping, formula defense, and snapshot guard."""
from __future__ import annotations

import csv
import io
import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from contextlib import closing
from pathlib import Path

from app import create_server
from exports import Redactor, csv_safe_cell, execute_export, safe_code_fence
from store import LocalStateStore, Repository, SelectionQuery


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


def _proto_bytes(field_no: int, payload: bytes) -> bytes:
    return _proto_varint((field_no << 3) | 2) + _proto_varint(len(payload)) + payload


def _proto_int(field_no: int, val: int) -> bytes:
    return _proto_varint((field_no << 3) | 0) + _proto_varint(val)


class Phase2ExportsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.codex_dir = self.root / "codex" / "sessions"
        self.ag_dir = self.root / "gemini" / "antigravity" / "conversations"
        self.codex_dir.mkdir(parents=True)
        self.ag_dir.mkdir(parents=True)

        # Build a rich multi-turn, mixed-model, multi-tool synthetic Codex session with secrets, Unicode, fences, XSS, formulas
        self.long_body = (
            "=SUM(A1:A5) Investigate Unicode 日本語 🚀 and code block:\n"
            "````python\n"
            "API_KEY = 'sk-proj-abcdefghijklmnopqrstuvwxyz123456'\n"
            "print('<script>alert(1)</script>')\n"
            "````\n"
            "Contact dev@acme.example or inspect C:\\Users\\alice\\project\\secret.txt and Authorization: Bearer secret_bearer_token_987654321 "
            + ("LONG_TAIL_" * 90)
        )
        lines = [
            {"type": "session_meta", "timestamp": 1000, "payload": {"id": "exp_sess", "cwd": "C:\\Users\\alice\\project"}},
            {"type": "event_msg", "timestamp": 1000, "payload": {"type": "task_started", "model_context_window": 200000}},
            {"type": "turn_context", "timestamp": 1000, "payload": {"model": "gpt-6.2-sol", "effort": "high"}},
            {"type": "event_msg", "timestamp": 1001, "payload": {"type": "user_message", "message": self.long_body}},
            {
                "type": "response_item",
                "timestamp": 1002,
                "payload": {
                    "type": "function_call",
                    "call_id": "call_read",
                    "name": "read_file",
                    "arguments": '{"path":"C:\\\\Users\\\\alice\\\\project\\\\app.py"}',
                },
            },
            {
                "type": "response_item",
                "timestamp": 1002,
                "payload": {
                    "type": "function_call",
                    "call_id": "call_shell",
                    "name": "exec_command",
                    "arguments": '{"cmd":"+echo DB_PASSWORD=my_super_secret_pw"}',
                },
            },
            {
                "type": "token_usage_record",
                "timestamp": 1003,
                "payload": {
                    "response_id": "resp_1",
                    "model": "gpt-6.2-sol",
                    "usage": {"input_tokens": 2000, "cached_input_tokens": 1500, "output_tokens": 200, "reasoning_output_tokens": 100},
                },
            },
            {
                "type": "response_item",
                "timestamp": 1004,
                "payload": {
                    "type": "function_call_output",
                    "call_id": "call_read",
                    "output": "<img src=x onerror=alert('xss')>\n@formula_trigger",
                },
            },
            # Note: call_shell deliberately has NO tool result to test missing result labeling!
            {
                "type": "response_item",
                "timestamp": 1005,
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "Completed second step with mini model."}],
                },
            },
            {
                "type": "token_usage_record",
                "timestamp": 1006,
                "payload": {
                    "response_id": "resp_2",
                    "model": "gpt-5.4-mini",
                    "usage": {"input_tokens": 3200, "cached_input_tokens": 2000, "output_tokens": 150, "reasoning_output_tokens": 0},
                },
            },
            {"type": "event_msg", "timestamp": 1007, "payload": {"type": "task_complete", "duration_ms": 7000}},
            # Turn 2 (sibling turn in same session that MUST NOT leak into single-turn export!)
            {"type": "event_msg", "timestamp": 2000, "payload": {"type": "task_started"}},
            {"type": "event_msg", "timestamp": 2001, "payload": {"type": "user_message", "message": "UNRELATED_SIBLING_TURN_MARKER"}},
            {
                "type": "token_usage_record",
                "timestamp": 2002,
                "payload": {
                    "response_id": "resp_3",
                    "model": "gpt-6.2-sol",
                    "usage": {"input_tokens": 500, "cached_input_tokens": 0, "output_tokens": 40, "reasoning_output_tokens": 10},
                },
            },
            {"type": "event_msg", "timestamp": 2003, "payload": {"type": "task_complete", "duration_ms": 1500}},
        ]
        (self.codex_dir / "exp_sess.jsonl").write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n",
            encoding="utf-8",
        )

        # Antigravity DB with missing reasoning field 9 to verify null vs 0 in JSON and CSV exports
        ag_db = self.ag_dir / "ag_exp.db"
        con = sqlite3.connect(ag_db)
        con.executescript(
            "CREATE TABLE gen_metadata(data BLOB);"
            "CREATE TABLE steps(idx INTEGER,step_type INTEGER,metadata BLOB,step_payload BLOB);"
        )
        con.execute("INSERT INTO gen_metadata VALUES (?)", (_proto_bytes(1, _proto_int(3, 1) + _proto_bytes(19, b"gemini-4-neon")),))
        con.executemany(
            "INSERT INTO steps VALUES (?,?,?,?)",
            [
                (0, 14, _proto_bytes(1, _proto_int(1, 3000)), _proto_bytes(19, _proto_bytes(2, b"AG export prompt"))),
                (1, 15, _proto_bytes(9, _proto_int(1, 1) + _proto_int(2, 600) + _proto_int(3, 80)), None),
            ],
        )
        con.commit()
        con.close()

        self.repo = Repository(
            {"codex": [self.codex_dir], "antigravity": [self.ag_dir]},
            local_state=LocalStateStore(None),
        )
        self.repo.refresh()
        self.turn1_id = "codex:turn:exp_sess:0"
        self.turn2_id = "codex:turn:exp_sess:1"

    def test_antigravity_summary_project_refresh_and_export(self):
        summary = self.ag_dir.parent / "conversation_summaries.db"
        session = "antigravity:session:ag_exp"
        codex_project = self.repo.turns[self.turn1_id].project_id
        with closing(sqlite3.connect(summary)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE conversation_summaries(conversation_id TEXT, workspace_uris TEXT)")
            db.execute("INSERT INTO conversation_summaries VALUES (?,?)",
                       ("ag_exp", json.dumps(["file:///c%3A/Users/alice/project"])))
            db.commit()
            version = self.repo.refresh()
            self.assertEqual(self.repo.sessions[session].project_id, codex_project)
            self.assertEqual(self.repo.refresh(), version)
            db.execute("UPDATE conversation_summaries SET workspace_uris = ?",
                       (json.dumps(["file:///D:/work/New%20App"]),))
            db.commit()
            self.assertGreater(self.repo.refresh(), version)
            project = self.repo.sessions[session].project_id
            sel = self.repo.resolve_selection(SelectionQuery(project_ids=[project]))
            self.assertEqual([t.project_name for t in sel.turns], ["New App"])
            self.assertEqual({step.project_id for step in sel.steps}, {project})
            report = execute_export(self.repo, {"format": "json", "selection": {
                "scope_kind": "project", "project_ids": [project]}})
            self.assertIn("AG export prompt", report["text"])
            self.assertNotIn("UNRELATED_SIBLING_TURN_MARKER", report["text"])
            self.assertNotIn("D:/work", report["text"])
            for invalid in ("", "bad json", '["file:///a","file:///b"]', '["https://example.org"]'):
                db.execute("UPDATE conversation_summaries SET workspace_uris = ?", (invalid,))
                db.commit()
                self.repo.refresh()
                self.assertEqual(self.repo.sessions[session].project_id, "project:unknown")

    def test_antigravity_acp_cwd_is_local_absolute_and_conversation_specific(self):
        root = self.ag_dir.parents[1] / "antigravity-acp" / "conversations"
        root.mkdir(parents=True)
        shutil.copyfile(self.ag_dir / "ag_exp.db", root / "acp.db")
        meta = root / "acp.meta"
        repo = Repository({"antigravity": [root]})
        for path, expected in [
            ("D:/work/local", "local"), ("/work/other", "other"),
            ("relative", "Unknown project"), ("https://example.org", "Unknown project"),
        ]:
            meta.write_text(json.dumps({"cwd": path}), encoding="utf-8")
            repo.refresh()
            self.assertEqual(repo.sessions["antigravity:session:acp"].project_name, expected)
        meta.write_bytes(b"{")
        repo.refresh()
        self.assertEqual(repo.sessions["antigravity:session:acp"].project_id, "project:unknown")

    def test_antigravity_metadata_conflicts_and_manual_assignments(self):
        alternate = self.ag_dir.parents[1] / "antigravity-ide" / "conversations"
        alternate.mkdir(parents=True)
        shutil.copyfile(self.ag_dir / "ag_exp.db", alternate / "second.db")
        for root, path in [(self.ag_dir, "file:///one"), (alternate, "file:///two")]:
            with closing(sqlite3.connect(root.parent / "conversation_summaries.db")) as db:
                db.execute("CREATE TABLE conversation_summaries(conversation_id TEXT, workspace_uris TEXT)")
                db.execute("INSERT INTO conversation_summaries VALUES ('ag_exp', ?)", (json.dumps([path]),))
                if root == self.ag_dir:
                    db.execute("INSERT INTO conversation_summaries VALUES ('second', ?)", (json.dumps([path]),))
                db.commit()
        roots = {"antigravity": [self.ag_dir, alternate]}
        saved = self.root / "tracker"
        repo = Repository(roots, local_state=LocalStateStore(saved))
        repo.refresh()
        first, second = "antigravity:session:ag_exp", "antigravity:session:second"
        self.assertEqual(repo.sessions[first].project_id, "project:unknown")
        self.assertEqual(repo.sessions[second].project_name, "one")
        before = repo.resolve_selection(SelectionQuery()).totals
        with self.assertRaises(ValueError):
            repo.assign_sessions([first, "invalid"], "new", "Partly applied")
        self.assertFalse(repo.local_state.snapshot()["session_projects"])
        repo.assign_sessions([first, second], "new", "Local app")
        project = repo.sessions[first].project_id
        repo = Repository(roots, local_state=LocalStateStore(saved))
        repo.refresh()
        selected = repo.resolve_selection(SelectionQuery(project_ids=[project]))
        self.assertEqual(selected.totals, before)
        self.assertEqual({s.project_id for s in selected.steps}, {project})
        self.assertTrue(all(s.project_assigned_locally for s in selected.sessions))
        repo.assign_sessions([first, second], "auto")
        self.assertEqual(repo.sessions[first].project_id, "project:unknown")
        self.assertEqual(repo.sessions[second].project_name, "one")
        self.assertNotIn(project, repo.projects)
        repo.assign_sessions([first], repo.sessions[second].project_id)
        self.assertEqual(repo.sessions[first].project_name, "one")
        self.assertFalse(repo.sessions[second].project_assigned_locally)

    def test_single_prompt_markdown_redaction_fencing_and_scope_isolation(self) -> None:
        spec = {
            "preset": "ai_analysis",
            "format": "markdown",
            "selection": {
                "scope_kind": "single_turn",
                "turn_ids": [self.turn1_id],
            },
        }
        prev = execute_export(self.repo, spec, preview_only=True)
        dl = execute_export(self.repo, {**spec, "expected_dataset_version": prev["dataset_version"]}, preview_only=False)
        self.assertFalse(prev["conflict"])
        self.assertFalse(dl["conflict"])
        # Preview text and downloaded Markdown are identical
        self.assertEqual(prev["preview_text"], dl["text"])
        md = dl["text"]

        # Unrelated sibling turn MUST NOT appear
        self.assertNotIn("UNRELATED_SIBLING_TURN_MARKER", md)
        # Full prompt (>500 chars) tail MUST appear intact
        self.assertIn("LONG_TAIL_" * 20, md)
        self.assertIn("日本語 🚀", md)
        # 4-backtick block inside prompt must be enclosed by a 5-backtick outer fence
        self.assertIn("`````text", md)
        # Secrets, emails, bearer tokens, and Windows user paths MUST be redacted
        self.assertNotIn("sk-proj-abcdefghijklmnopqrstuvwxyz123456", md)
        self.assertNotIn("dev@acme.example", md)
        self.assertNotIn("secret_bearer_token_987654321", md)
        self.assertNotIn("C:\\Users\\alice", md)
        self.assertIn("[REDACTED_SECRET]", md)
        self.assertIn("[REDACTED_EMAIL]", md)
        self.assertGreaterEqual(prev["privacy"]["total_redactions"], 4)
        # Missing tool result on call_shell is explicitly labeled `not_recorded`
        self.assertIn("results: `not_recorded`", md)
        # Totals match Turn 1 inspector (`2000+3200=5200` input, `200+150=350` output)
        detail = self.repo.get_turn_detail(self.turn1_id)
        self.assertEqual(prev["totals"]["input_tokens"], detail["usage"]["input_tokens"])
        self.assertEqual(prev["totals"]["output_tokens"], detail["usage"]["output_tokens"])
        self.assertAlmostEqual(prev["totals"]["cost_usd"], detail["cost"]["amount_usd"])
        # Safe filename never leaks prompt text
        self.assertTrue(dl["filename"].startswith("tokentracker-single_turn-"))
        self.assertTrue(dl["filename"].endswith(".md"))

    def test_single_step_and_single_tool_attribution_and_mixed_model_scopes(self) -> None:
        # 1. Single step export includes ONLY step 0's usage (2000 input, 200 output)
        step0_id = f"{self.turn1_id}:step:0"
        res_step = execute_export(
            self.repo,
            {
                "format": "json",
                "preset": "technical_analysis",
                "selection": {"scope_kind": "single_step", "step_ids": [step0_id]},
            },
        )
        j_step = json.loads(res_step["text"])
        self.assertEqual(j_step["selected_counts"]["steps"], 1)
        self.assertEqual(j_step["totals"]["input_tokens"], 2000)
        self.assertEqual(j_step["totals"]["output_tokens"], 200)

        # 2. Single tool export never assigns shared step cost as exact isolated tool cost
        call0_id = f"{self.turn1_id}:call:0"
        res_tool = execute_export(
            self.repo,
            {
                "format": "markdown",
                "preset": "ai_analysis",
                "selection": {"scope_kind": "single_tool", "tool_call_ids": [call0_id]},
            },
        )
        self.assertEqual(res_tool["model"]["totals"]["attribution_mode"], "associated_shared_step_context")
        self.assertIsNone(res_tool["model"]["totals"]["exact_tool_token_cost"])
        self.assertEqual(res_tool["model"]["selected_counts"]["tool_calls"], 1)
        self.assertIn("Associated Step API Equivalent", res_tool["text"])

        # 3. Mixed-model scope: `matching_steps` vs `whole_turn`
        mini_match = execute_export(
            self.repo,
            {
                "format": "json",
                "selection": {
                    "scope_kind": "model",
                    "turn_ids": [self.turn1_id],
                    "models": ["gpt-5.4-mini"],
                    "model_scope": "matching_steps",
                },
            },
        )
        mini_whole = execute_export(
            self.repo,
            {
                "format": "json",
                "selection": {
                    "scope_kind": "model",
                    "turn_ids": [self.turn1_id],
                    "models": ["gpt-5.4-mini"],
                    "model_scope": "whole_turn",
                },
            },
        )
        self.assertEqual(mini_match["model"]["totals"]["input_tokens"], 3200)
        self.assertEqual(mini_whole["model"]["totals"]["input_tokens"], 5200)

    def test_json_null_vs_zero_csv_zip_formula_safety_and_html_xss_escaping(self) -> None:
        # 1. JSON preserves null reasoning (Antigravity) vs explicit 0 reasoning (Codex step 2)
        res_json = execute_export(
            self.repo,
            {
                "format": "json",
                "preset": "full_diagnostic",
                "selection": {"scope_kind": "all_history"},
            },
        )
        parsed = json.loads(res_json["text"])
        steps_by_id = {s["id"]: s for s in parsed["entities"]["steps"]}
        self.assertEqual(steps_by_id[f"{self.turn1_id}:step:1"]["usage"]["reasoning_tokens"], 0)
        ag_step = next(s for sid, s in steps_by_id.items() if sid.startswith("antigravity:"))
        self.assertIsNone(ag_step["usage"]["reasoning_tokens"])

        # 2. CSV ZIP relational bundle + formula injection defense + null empty cells
        self.assertEqual(csv_safe_cell("=CMD()"), "'=CMD()")
        self.assertEqual(csv_safe_cell("  +1+2"), "'  +1+2")
        self.assertEqual(csv_safe_cell("-3"), "'-3")
        self.assertEqual(csv_safe_cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(csv_safe_cell(None), "")
        self.assertEqual(csv_safe_cell(0), 0)

        res_csv = execute_export(
            self.repo,
            {
                "format": "csv",
                "preset": "full_diagnostic",
                "selection": {"scope_kind": "all_history"},
            },
        )
        self.assertTrue(res_csv["is_binary"])
        self.assertTrue(res_csv["filename"].endswith(".zip"))
        with zipfile.ZipFile(io.BytesIO(res_csv["bytes"]), "r") as zf:
            self.assertEqual(set(zf.namelist()), {"prompts.csv", "steps.csv", "tools.csv", "results.csv", "manifest.json"})
            prompts_rows = list(csv.DictReader(io.StringIO(zf.read("prompts.csv").decode("utf-8"))))
            t1_row = next(r for r in prompts_rows if r["turn_id"] == self.turn1_id)
            # Prompt starting with `=SUM(A1:A5)` must be prefixed with `'`
            self.assertTrue(t1_row["prompt_text"].startswith("'=SUM(A1:A5)"))
            ag_row = next(r for r in prompts_rows if r["provider_id"] == "antigravity")
            # Missing reasoning tokens must be empty string `""`, NOT `"0"`!
            self.assertEqual(ag_row["reasoning_tokens"], "")
            self.assertEqual(ag_row["reasoning_availability"], "unavailable_or_omitted")

        # 3. Standalone Offline HTML strictly escapes `<script>` and `<img onerror=...>`
        res_html = execute_export(
            self.repo,
            {
                "format": "html",
                "preset": "full_diagnostic",
                "selection": {"scope_kind": "single_turn", "turn_ids": [self.turn1_id]},
            },
        )
        html_doc = res_html["text"]
        self.assertNotIn("<script>alert(1)</script>", html_doc)
        self.assertNotIn("<img src=x onerror=", html_doc)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_doc)
        self.assertIn("&lt;img src=x onerror=", html_doc)
        self.assertIn("default-src 'none'", html_doc)

    def test_http_export_endpoints_and_version_conflict_409(self) -> None:
        srv = create_server(
            port=0,
            codex_home=self.root / "codex",
            gemini_home=self.root / "gemini",
            in_memory_state=True,
        )
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        base = f"http://127.0.0.1:{srv.server_port}"
        headers = {"X-Tracker": "local", "Origin": base, "Content-Type": "application/json"}

        # Trigger initial scan and preview
        req_prev = urllib.request.Request(
            f"{base}/api/v2/export/preview",
            data=json.dumps({"preset": "ai_analysis", "format": "markdown", "selection": {"scope_kind": "single_turn", "turn_ids": [self.turn1_id]}}).encode(),
            method="POST",
            headers=headers,
        )
        with urllib.request.urlopen(req_prev) as resp:
            prev_data = json.loads(resp.read())
            ver = prev_data["dataset_version"]

        # Mutate dataset by adding a new session file and refreshing
        (self.codex_dir / "new_arrival.jsonl").write_text(
            json.dumps({"type": "event_msg", "timestamp": 5000, "payload": {"type": "user_message", "message": "New turn"}}) + "\n",
            encoding="utf-8",
        )
        urllib.request.urlopen(urllib.request.Request(f"{base}/api/v2/refresh", data=b"{}", method="POST", headers=headers)).read()

        # Download using stale `expected_dataset_version` must return HTTP 409 Conflict!
        req_stale_dl = urllib.request.Request(
            f"{base}/api/v2/export/download",
            data=json.dumps(
                {
                    "preset": "ai_analysis",
                    "format": "markdown",
                    "expected_dataset_version": ver,
                    "selection": {"scope_kind": "single_turn", "turn_ids": [self.turn1_id]},
                }
            ).encode(),
            method="POST",
            headers=headers,
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req_stale_dl)
        self.assertEqual(ctx.exception.code, 409)

        # Regenerate preview and download fresh version -> 200 attachment
        with urllib.request.urlopen(req_prev) as resp2:
            fresh_ver = json.loads(resp2.read())["dataset_version"]
        req_ok_dl = urllib.request.Request(
            f"{base}/api/v2/export/download",
            data=json.dumps(
                {
                    "preset": "ai_analysis",
                    "format": "markdown",
                    "expected_dataset_version": fresh_ver,
                    "selection": {"scope_kind": "single_turn", "turn_ids": [self.turn1_id]},
                }
            ).encode(),
            method="POST",
            headers=headers,
        )
        with urllib.request.urlopen(req_ok_dl) as resp_dl:
            self.assertEqual(resp_dl.status, 200)
            self.assertIn("attachment; filename=", resp_dl.headers.get("Content-Disposition", ""))
            body_md = resp_dl.read().decode("utf-8")
            self.assertIn("# Token Tracker — AI Usage Analysis Report", body_md)


if __name__ == "__main__":
    unittest.main()
