import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mcp_config import MCPConfigError, MCPConfigManager, SERVER_KEY, TOOL_NAMES, _default_config_paths


class MCPConfigManagerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.vscode_path = root / "copilot" / "mcp-config.json"
        self.antigravity_path = root / "antigravity" / "mcp_config.json"
        self.manager = MCPConfigManager(
            config_paths={
                "vscode": self.vscode_path,
                "antigravity": self.antigravity_path,
            },
        )

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def test_connect_disconnect_preserves_other_servers_and_is_idempotent(self):
        self.vscode_path.parent.mkdir(parents=True)
        self.vscode_path.write_text(
            json.dumps(
                {
                    "otherSetting": "keep",
                    "mcpServers": {"existingServer": {"command": "existing-command"}},
                }
            ),
            encoding="utf-8",
        )

        connected = self.manager.connect("vscode")
        self.assertEqual(connected["status"], "configured")
        config = self.read_json(self.vscode_path)
        self.assertEqual(config["otherSetting"], "keep")
        self.assertEqual(config["mcpServers"]["existingServer"], {"command": "existing-command"})
        entry = config["mcpServers"][SERVER_KEY]
        self.assertEqual(entry["type"], "stdio")
        self.assertEqual(entry["tools"], TOOL_NAMES)
        self.assertEqual(entry["args"], [str(self.manager.server_script)])
        self.assertEqual(entry["env"]["TOKEN_TRACKER_URL"], "http://127.0.0.1:8765")

        original_bytes = self.vscode_path.read_bytes()
        self.manager.connect("vscode")
        self.assertEqual(self.vscode_path.read_bytes(), original_bytes)

        disconnected = self.manager.disconnect("vscode")
        self.assertEqual(disconnected["status"], "disconnected")
        config = self.read_json(self.vscode_path)
        self.assertEqual(config["otherSetting"], "keep")
        self.assertEqual(config["mcpServers"], {"existingServer": {"command": "existing-command"}})

    def test_antigravity_uses_its_native_tool_allowlist(self):
        result = self.manager.connect("antigravity")
        self.assertEqual(result["status"], "configured")
        entry = self.read_json(self.antigravity_path)["mcpServers"][SERVER_KEY]
        self.assertEqual(entry["enabledTools"], TOOL_NAMES)
        self.assertNotIn("tools", entry)

    def test_existing_managed_entry_can_be_updated_for_a_new_tracker_port(self):
        self.manager.connect("vscode")
        self.manager.set_tracker_port(8766)
        self.assertEqual(self.manager.status("vscode")["status"], "outdated")
        updated = self.manager.connect("vscode")
        self.assertEqual(updated["status"], "configured")
        entry = self.read_json(self.vscode_path)["mcpServers"][SERVER_KEY]
        self.assertEqual(entry["env"]["TOKEN_TRACKER_URL"], "http://127.0.0.1:8766")

    def test_conflicts_and_invalid_json_are_never_overwritten(self):
        self.vscode_path.parent.mkdir(parents=True)
        original = json.dumps({"mcpServers": {SERVER_KEY: {"command": "user-server"}}})
        self.vscode_path.write_text(original, encoding="utf-8")
        self.assertEqual(self.manager.status("vscode")["status"], "conflict")
        with self.assertRaises(MCPConfigError):
            self.manager.connect("vscode")
        with self.assertRaises(MCPConfigError):
            self.manager.disconnect("vscode")
        self.assertEqual(self.vscode_path.read_text(encoding="utf-8"), original)

        self.vscode_path.write_text("{invalid", encoding="utf-8")
        with self.assertRaises(MCPConfigError):
            self.manager.connect("vscode")
        self.assertEqual(self.vscode_path.read_text(encoding="utf-8"), "{invalid")

    def test_disconnect_removes_only_an_exact_manual_tracker_entry(self):
        self.vscode_path.parent.mkdir(parents=True)
        self.vscode_path.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        SERVER_KEY: {
                            "command": "python",
                            "args": [str(self.manager.server_script)],
                        },
                        "another": {"command": "keep"},
                    }
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(self.manager.status("vscode")["status"], "configured")
        self.manager.disconnect("vscode")
        self.assertEqual(self.read_json(self.vscode_path)["mcpServers"], {"another": {"command": "keep"}})

    def test_unknown_host_is_rejected(self):
        with self.assertRaises(MCPConfigError):
            self.manager.connect("other")

    def test_default_user_config_paths(self):
        root = Path(self.tmp.name)
        copilot_home = root / "copilot-home"
        with mock.patch.dict(os.environ, {"COPILOT_HOME": str(copilot_home)}):
            with mock.patch("mcp_config.Path.home", return_value=root):
                paths = _default_config_paths()
        self.assertEqual(paths["vscode"], copilot_home / "mcp-config.json")
        self.assertEqual(paths["antigravity"], root / ".gemini" / "config" / "mcp_config.json")

    def test_frozen_executable_config_uses_mcp_mode(self):
        exe = Path(self.tmp.name) / "TokenTracker.exe"
        with mock.patch("mcp_config.sys.frozen", True, create=True), \
             mock.patch("mcp_config.sys.executable", str(exe)):
            manager = MCPConfigManager(
                config_paths={
                    "vscode": self.vscode_path,
                    "antigravity": self.antigravity_path,
                },
            )
            result = manager.connect("vscode")

        entry = self.read_json(self.vscode_path)["mcpServers"][SERVER_KEY]
        self.assertEqual(result["status"], "configured")
        self.assertEqual(entry["command"], str(exe))
        self.assertEqual(entry["args"], ["--mcp-server"])
        self.assertEqual(entry["cwd"], str(exe.parent))


if __name__ == "__main__":
    unittest.main()
