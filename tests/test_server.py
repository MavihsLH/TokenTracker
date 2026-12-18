"""Exercise the real loopback handler with empty, isolated provider roots."""
import json
import tempfile
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest import mock

import exports
from app import MAX_POST_BYTES, create_server
from mcp_config import MCPConfigManager


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mcp_config_manager = MCPConfigManager(
            config_paths={
                "vscode": self.root / "copilot" / "mcp-config.json",
                "antigravity": self.root / "antigravity-mcp" / "mcp_config.json",
            },
        )
        server = create_server(port=0, codex_home=self.root / "codex",
                               gemini_home=self.root / "gemini", in_memory_state=True,
                               mcp_config_manager=mcp_config_manager)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.assertEqual(server.server_address[0], "127.0.0.1")
        self.port = server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def request(self, path, status, body=None, **headers):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=4)
        self.addCleanup(conn.close)
        conn.request("GET" if body is None else "POST", path, body,
                     {"X-Tracker": "local", **headers})
        response = conn.getresponse()
        data = response.read()
        self.assertEqual(response.status, status, path)
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
        return response, data

    def test_assets_and_content(self):
        page, _ = self.request("/", 200)
        self.assertIn("frame-ancestors 'none'", page.getheader("Content-Security-Policy"))
        self.assertEqual(page.getheader("X-Content-Type-Options"), "nosniff")
        for path in ("/pricing.json", "/dashboard.js", "/README.md", "/Token%20Tracker.cmd",
                     "/ui/../app.py", "/api/v2/content/missing"):
            self.request(path, 404)
        for path in ("/api/v2/content/../../app.py", "/api/v2/content/%2e%2e%5cpricing.json"):
            self.request(path, 400)

    def test_request_guards(self):
        self.request("/", 403, Host="example.invalid")
        self.request("/api/v2/summary", 403, **{"X-Tracker": ""})
        for origin in ("", "null", "https://example.invalid"):
            self.request("/api/v2/refresh", 403, b"{}", Origin=origin)
        self.request("/api/v2/refresh", 413, b"", Origin=self.origin,
                     **{"Content-Length": str(MAX_POST_BYTES + 1)})

        # Repeated rejected POSTs via urllib must return 403 cleanly without WinError 10053 TCP RST
        for _ in range(15):
            req = urllib.request.Request(
                f"{self.origin}/api/v2/refresh",
                data=b"{}",
                method="POST",
                headers={"X-Tracker": "local", "Content-Type": "application/json", "Origin": "https://evil.example"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 403)

    def test_invalid_body(self):
        for body in (b"[]", b"{", b"[" * 10000 + b"]" * 10000):
            self.request("/api/v2/refresh", 400, body, Origin=self.origin)

    def test_mcp_settings_connect_disconnect(self):
        _, settings_raw = self.request("/api/v2/settings", 200)
        settings = json.loads(settings_raw)
        self.assertEqual(settings["mcp_connections"]["vscode"]["status"], "disconnected")

        connect_body = json.dumps({"action": "mcp_connect", "host": "vscode"}).encode()
        _, connected_raw = self.request(
            "/api/v2/settings",
            200,
            connect_body,
            Origin=self.origin,
        )
        self.assertEqual(json.loads(connected_raw)["connection"]["status"], "configured")
        installed_config = json.loads(
            (self.root / "copilot" / "mcp-config.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            installed_config["mcpServers"]["tokenTracker"]["env"]["TOKEN_TRACKER_URL"],
            self.origin,
        )
        _, settings_raw = self.request("/api/v2/settings", 200)
        self.assertEqual(json.loads(settings_raw)["mcp_connections"]["vscode"]["status"], "configured")

        disconnect_body = json.dumps({"action": "mcp_disconnect", "host": "vscode"}).encode()
        _, disconnected_raw = self.request(
            "/api/v2/settings",
            200,
            disconnect_body,
            Origin=self.origin,
        )
        self.assertEqual(json.loads(disconnected_raw)["connection"]["status"], "disconnected")

        invalid_host = json.dumps({"action": "mcp_connect", "host": "unknown"}).encode()
        self.request("/api/v2/settings", 400, invalid_host, Origin=self.origin)

    def test_frozen_executable_dispatches_mcp_mode(self):
        import app
        import mcp_server

        with mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch.object(sys, "argv", ["TokenTracker.exe", "--mcp-server"]), \
             mock.patch.object(mcp_server, "main") as mcp_main:
            app.main()
        mcp_main.assert_called_once_with()

    def test_export_size_bounds_and_safe_filename_headers(self):
        cdir = self.root / "codex" / "sessions"
        cdir.mkdir(parents=True)
        big_tool_out = "LOG_LINE_0123456789\n" * 13000  # ~260 KiB
        now = int(time.time())
        lines = [
            {"type": "session_meta", "timestamp": now - 60, "payload": {"id": "big_s", "cwd": "/work/big"}},
            {"type": "event_msg", "timestamp": now - 59, "payload": {"type": "user_message", "message": "Run big output"}},
            {"type": "response_item", "timestamp": now - 58, "payload": {"type": "function_call", "call_id": "bc1", "name": "exec_command", "arguments": '{"cmd":"dump"}'}},
            {"type": "token_usage_record", "timestamp": now - 57, "payload": {"response_id": "br1", "model": "gpt-6.2-sol", "usage": {"input_tokens": 500, "cached_input_tokens": 0, "output_tokens": 50, "reasoning_output_tokens": 10}}},
            {"type": "response_item", "timestamp": now - 56, "payload": {"type": "function_call_output", "call_id": "bc1", "output": big_tool_out}},
        ]
        (cdir / "big_s.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        self.request("/api/v2/refresh", 200, b"{}", Origin=self.origin)

        # Verify large tool output stays lazy (not inline) on turn detail, and full via content endpoint
        _, d_raw = self.request("/api/v2/turns/codex:turn:big_s:0", 200)
        detail = json.loads(d_raw)["turn"]
        res_meta = detail["steps"][0]["tool_calls"][0]["results"][0]
        self.assertTrue(res_meta["inline_truncated"])
        self.assertIsNone(res_meta["inline_content"])
        _, c_raw = self.request(f"/api/v2/content/{res_meta['content_id']}", 200)
        self.assertEqual(json.loads(c_raw)["content"]["byte_length"], len(big_tool_out.encode("utf-8")))

        # Enforce pre-serialization bound (100 KiB limit) across export preview, download, and report preview
        small_limit = 100 * 1024
        with mock.patch.object(exports, "prepare_export_model", wraps=exports.prepare_export_model) as spy_prep:
            orig_exec = exports.execute_export

            def bounded_exec(repo, spec, **kw):
                kw.setdefault("max_bytes", small_limit)
                return orig_exec(repo, spec, **kw)

            with mock.patch("app.execute_export", side_effect=bounded_exec), mock.patch("analytics.execute_export", side_effect=bounded_exec):
                full_req = json.dumps({"preset": "full_diagnostic", "format": "csv", "selection": {"scope_kind": "all_history"}}).encode()
                _, prev_raw = self.request("/api/v2/export/preview", 413, full_req, Origin=self.origin)
                self.assertTrue(json.loads(prev_raw)["too_large"])
                _, dl_raw = self.request("/api/v2/export/download", 413, full_req, Origin=self.origin)
                self.assertTrue(json.loads(dl_raw)["too_large"])
                rep_req = json.dumps({"period": "weekly", "preset": "full_diagnostic", "format": "markdown", "selection": {"days": 0}}).encode()
                _, rep_raw = self.request("/api/v2/reports/preview", 413, rep_req, Origin=self.origin)
                self.assertTrue(json.loads(rep_raw)["too_large"])
                # Must reject BEFORE prepare_export_model runs!
                spy_prep.assert_not_called()

                # Omitting raw tool_results (ai_analysis preset) stays well under 100 KiB and succeeds
                safe_req = json.dumps({"preset": "ai_analysis", "format": "markdown", "selection": {"scope_kind": "bad\r\nSet-Cookie: x=1"}}).encode()
                resp_ok, _ = self.request("/api/v2/export/download", 200, safe_req, Origin=self.origin)
                cd = resp_ok.getheader("Content-Disposition") or ""
                self.assertNotIn("\r", cd)
                self.assertNotIn("\n", cd)
                self.assertNotIn("Set-Cookie", cd)

    def test_concurrent_refresh_and_queries(self):
        cdir = self.root / "codex" / "sessions"
        cdir.mkdir(parents=True)
        path = cdir / "conc.jsonl"
        path.write_text(
            "\n".join(
                json.dumps(x)
                for x in [
                    {"type": "session_meta", "timestamp": 100, "payload": {"id": "conc", "cwd": "/work/conc"}},
                    {"type": "event_msg", "timestamp": 101, "payload": {"type": "user_message", "message": "Turn 0"}},
                    {"type": "token_usage_record", "timestamp": 102, "payload": {"response_id": "cr0", "model": "gpt-6.2-sol", "usage": {"input_tokens": 200, "cached_input_tokens": 50, "output_tokens": 20, "reasoning_output_tokens": 5}}},
                ]
            ) + "\n",
            encoding="utf-8",
        )

        def worker(idx):
            if idx % 3 == 0:
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"type": "event_msg", "timestamp": 200 + idx, "payload": {"type": "user_message", "message": f"Turn {idx}"}}) + "\n")
                    fh.write(json.dumps({"type": "token_usage_record", "timestamp": 201 + idx, "payload": {"response_id": f"cr{idx}", "model": "gpt-6.2-sol", "usage": {"input_tokens": 300, "cached_input_tokens": 100, "output_tokens": 30, "reasoning_output_tokens": 5}}}) + "\n")
                self.request("/api/v2/refresh", 200, b"{}", Origin=self.origin)
            elif idx % 3 == 1:
                self.request("/api/v2/summary", 200)
            else:
                self.request("/api/v2/turns", 200)
            return True

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(worker, range(18)))
        self.assertTrue(all(results))
