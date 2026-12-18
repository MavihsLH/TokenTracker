import json
import tempfile
import threading
import unittest
from io import StringIO
from pathlib import Path

from app import create_server
from mcp_config import MCPConfigManager
from mcp_server import MCPServer, PROTOCOL_VERSION, TrackerAPI, run_stdio


class MCPServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        codex_home = root / "codex"
        sessions = codex_home / "sessions"
        sessions.mkdir(parents=True)
        events = [
            {
                "type": "session_meta",
                "timestamp": 1000,
                "payload": {"id": "mcp_s", "cwd": "C:\\synthetic\\project"},
            },
            {
                "type": "event_msg",
                "timestamp": 1001,
                "payload": {"type": "user_message", "message": "MCP_PRIVATE_PROMPT_MARKER"},
            },
            {
                "type": "token_usage_record",
                "timestamp": 1002,
                "payload": {
                    "response_id": "mcp_r1",
                    "model": "gpt-6.2-sol",
                    "usage": {
                        "input_tokens": 40,
                        "cached_input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_output_tokens": 2,
                    },
                },
            },
        ]
        (sessions / "mcp_s.jsonl").write_text(
            "\n".join(json.dumps(event) for event in events) + "\n",
            encoding="utf-8",
        )
        mcp_config_manager = MCPConfigManager(
            config_paths={
                "vscode": root / "copilot" / "mcp-config.json",
                "antigravity": root / "antigravity-mcp" / "mcp_config.json",
            },
        )
        self.http_server = create_server(
            port=0,
            codex_home=codex_home,
            gemini_home=root / "gemini",
            in_memory_state=True,
            mcp_config_manager=mcp_config_manager,
        )
        self.addCleanup(self.http_server.server_close)
        self.server_thread = threading.Thread(target=self.http_server.serve_forever, daemon=True)
        self.server_thread.start()
        self.addCleanup(self.http_server.shutdown)
        self.api = TrackerAPI(f"http://127.0.0.1:{self.http_server.server_port}")
        self.mcp = MCPServer(self.api)
        self.initialize(self.mcp)

    @staticmethod
    def initialize(server):
        server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
            }
        )
        server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call_tool(self, name, arguments=None):
        response = self.mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            }
        )
        return response["result"]

    def test_stdio_protocol_and_read_only_tool_catalog(self):
        incoming = "\n".join(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
                    }
                ),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
                json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}),
                "",
            ]
        )
        output = StringIO()
        run_stdio(StringIO(incoming), output, MCPServer(self.api))
        messages = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(messages), 3)
        self.assertEqual(messages[0]["result"]["protocolVersion"], PROTOCOL_VERSION)
        tools = messages[1]["result"]["tools"]
        self.assertIn("get_prompt_execution", {tool["name"] for tool in tools})
        self.assertTrue(all(tool["annotations"]["readOnlyHint"] for tool in tools))
        self.assertEqual(messages[2]["result"], {})

    def test_search_and_summary_expose_metadata_only(self):
        search = self.call_tool("search_prompts", {"days": 0})
        self.assertFalse(search["isError"])
        payload = search["structuredContent"]
        self.assertEqual(payload["total_count"], 1)
        self.assertNotIn("prompt_preview", payload["turns"][0])
        self.assertNotIn("MCP_PRIVATE_PROMPT_MARKER", search["content"][0]["text"])

        summary = self.call_tool("get_usage_summary", {"days": 0})
        self.assertFalse(summary["isError"])
        self.assertEqual(summary["structuredContent"]["totals"]["processed_tokens"], 48)
        self.assertNotIn("MCP_PRIVATE_PROMPT_MARKER", summary["content"][0]["text"])

    def test_prompt_content_requires_explicit_opt_in(self):
        search = self.call_tool("search_prompts", {"days": 0})
        turn_id = search["structuredContent"]["turns"][0]["turn_id"]

        metadata = self.call_tool("get_prompt_execution", {"turn_id": turn_id})
        self.assertFalse(metadata["isError"])
        self.assertNotIn("MCP_PRIVATE_PROMPT_MARKER", metadata["content"][0]["text"])
        self.assertIsNone(metadata["structuredContent"]["turn"]["prompt"]["preview"])
        self.assertFalse(metadata["structuredContent"]["content_included"])

        content = self.call_tool(
            "get_prompt_execution",
            {"turn_id": turn_id, "include_content": True},
        )
        self.assertFalse(content["isError"])
        self.assertIn("MCP_PRIVATE_PROMPT_MARKER", content["content"][0]["text"])
        content_id = content["structuredContent"]["turn"]["prompt"]["content_id"]

        no_opt_in = self.call_tool(
            "get_content",
            {"content_id": content_id, "include_content": False},
        )
        self.assertTrue(no_opt_in["isError"])
        self.assertNotIn("MCP_PRIVATE_PROMPT_MARKER", no_opt_in["content"][0]["text"])

        bounded = self.call_tool(
            "get_content",
            {"content_id": content_id, "include_content": True, "max_chars": 5},
        )
        self.assertFalse(bounded["isError"])
        content_obj = bounded["structuredContent"]["content"]
        self.assertEqual(content_obj["content"], "MCP_P")
        self.assertTrue(content_obj["content_range"]["truncated"])

    def test_rejects_non_loopback_tracker_urls(self):
        for url in ("https://127.0.0.1:8765", "http://example.com:8765", "http://127.0.0.1:8765/other"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                TrackerAPI(url)

    def test_invalid_tool_arguments_are_reported(self):
        result = self.call_tool("get_usage_summary", {"days": True})
        self.assertTrue(result["isError"])
        self.assertIn("days must be an integer", result["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
