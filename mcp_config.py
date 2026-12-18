"""Safely manage Token Tracker entries in supported user MCP configuration files."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from mcp_server import DEFAULT_TRACKER_URL, TOOLS

SERVER_KEY = "tokenTracker"
MANAGED_ENV_KEY = "TOKEN_TRACKER_MCP_MANAGED"
MAX_CONFIG_BYTES = 1024 * 1024
TOOL_NAMES = [tool["name"] for tool in TOOLS]
_CONFIG_LOCK = threading.RLock()


class MCPConfigError(RuntimeError):
    def __init__(self, message: str, *, code: str = "mcp_config_error", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _default_config_paths() -> dict[str, Path]:
    copilot_home = os.environ.get("COPILOT_HOME", "").strip()
    copilot_root = (
        Path(copilot_home).expanduser().resolve()
        if copilot_home
        else Path.home() / ".copilot"
    )
    return {
        "vscode": copilot_root / "mcp-config.json",
        "antigravity": Path.home() / ".gemini" / "config" / "mcp_config.json",
    }


class MCPConfigManager:
    """Adds or removes only Token Tracker's named server in fixed host config files."""

    def __init__(
        self,
        *,
        config_paths: dict[str, Path] | None = None,
        server_script: Path | None = None,
        command: str | None = None,
        tracker_port: int = 8765,
    ) -> None:
        self.config_paths = config_paths or _default_config_paths()
        if set(self.config_paths) != {"vscode", "antigravity"}:
            raise ValueError("MCP config paths must define exactly vscode and antigravity.")
        if getattr(sys, "frozen", False):
            self.server_script = Path(sys.executable).resolve()
            self.server_args = ["--mcp-server"]
        else:
            self.server_script = (server_script or Path(__file__).resolve().with_name("mcp_server.py")).resolve()
            self.server_args = [str(self.server_script)]
        self.command = command or sys.executable
        self.set_tracker_port(tracker_port)

    def set_tracker_port(self, port: int) -> None:
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Tracker port must be an integer from 1 to 65535.")
        self.tracker_url = f"http://127.0.0.1:{port}"

    def statuses(self) -> dict[str, dict[str, Any]]:
        return {host: self.status(host) for host in ("vscode", "antigravity")}

    def status(self, host: str) -> dict[str, Any]:
        path = self._config_path(host)
        result: dict[str, Any] = {
            "host": host,
            "config_path": str(path),
            "status": "disconnected",
            "message": "",
        }
        try:
            config = self._read_config(path)
            servers = config.get("mcpServers", {})
            if not isinstance(servers, dict):
                raise MCPConfigError(
                    "The mcpServers value must be a JSON object.",
                    code="invalid_mcp_config",
                    status=409,
                )
            if SERVER_KEY in servers:
                if self._is_managed_entry(servers[SERVER_KEY]):
                    result["status"] = (
                        "configured"
                        if self._is_current_entry(servers[SERVER_KEY], host)
                        else "outdated"
                    )
                    if result["status"] == "outdated":
                        result["message"] = "The managed entry differs from this Token Tracker instance."
                else:
                    result["status"] = "conflict"
                    result["message"] = (
                        f"A different MCP server already uses the name {SERVER_KEY}; "
                        "Token Tracker will not overwrite it."
                    )
        except MCPConfigError as exc:
            result["status"] = "error"
            result["message"] = str(exc)
        except OSError:
            result["status"] = "error"
            result["message"] = "The MCP configuration file could not be read."
        return result

    def connect(self, host: str) -> dict[str, Any]:
        path = self._config_path(host)
        entry = self._server_entry(host)
        with _CONFIG_LOCK:
            config = self._read_config(path)
            servers = config.setdefault("mcpServers", {})
            if not isinstance(servers, dict):
                raise MCPConfigError(
                    "The mcpServers value must be a JSON object.",
                    code="invalid_mcp_config",
                    status=409,
                )
            if SERVER_KEY in servers and not self._is_managed_entry(servers[SERVER_KEY]):
                raise MCPConfigError(
                    f"A different MCP server already uses the name {SERVER_KEY}; it was not changed.",
                    code="mcp_server_name_conflict",
                    status=409,
                )
            if servers.get(SERVER_KEY) != entry:
                servers[SERVER_KEY] = entry
                self._write_config(path, config)
        return self.status(host)

    def disconnect(self, host: str) -> dict[str, Any]:
        path = self._config_path(host)
        with _CONFIG_LOCK:
            config = self._read_config(path)
            servers = config.get("mcpServers", {})
            if not isinstance(servers, dict):
                raise MCPConfigError(
                    "The mcpServers value must be a JSON object.",
                    code="invalid_mcp_config",
                    status=409,
                )
            if SERVER_KEY in servers:
                if not self._is_managed_entry(servers[SERVER_KEY]):
                    raise MCPConfigError(
                        f"The {SERVER_KEY} entry does not match Token Tracker's managed configuration; it was not removed.",
                        code="mcp_server_name_conflict",
                        status=409,
                    )
                del servers[SERVER_KEY]
                if not servers:
                    config.pop("mcpServers", None)
                self._write_config(path, config)
        return self.status(host)

    def _config_path(self, host: str) -> Path:
        if host not in self.config_paths:
            raise MCPConfigError(
                "host must be either vscode or antigravity.",
                code="invalid_mcp_host",
            )
        return self.config_paths[host]

    def _server_entry(self, host: str) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "command": self.command,
            "args": self.server_args,
            "cwd": str(self.server_script.parent),
            "env": {
                MANAGED_ENV_KEY: "1",
                "TOKEN_TRACKER_URL": self.tracker_url,
            },
        }
        if host == "vscode":
            entry["type"] = "stdio"
            entry["tools"] = TOOL_NAMES
        else:
            entry["enabledTools"] = TOOL_NAMES
        return entry

    def _is_managed_entry(self, entry: Any) -> bool:
        if not isinstance(entry, dict):
            return False
        env = entry.get("env")
        if isinstance(env, dict) and env.get(MANAGED_ENV_KEY) == "1":
            return True
        if not self._has_current_script_arg(entry):
            return False
        command = entry.get("command")
        return isinstance(command, str) and Path(command).stem.lower().startswith("python")

    def _is_current_entry(self, entry: Any, host: str) -> bool:
        if entry == self._server_entry(host):
            return True
        if not isinstance(entry, dict) or not self._has_current_script_arg(entry):
            return False
        env = entry.get("env")
        if isinstance(env, dict) and env.get(MANAGED_ENV_KEY) == "1":
            return False
        configured_url = env.get("TOKEN_TRACKER_URL") if isinstance(env, dict) else None
        if configured_url is None:
            return self.tracker_url == DEFAULT_TRACKER_URL
        return configured_url == self.tracker_url

    def _has_current_script_arg(self, entry: dict[str, Any]) -> bool:
        args = entry.get("args")
        if args == self.server_args:
            return True
        if getattr(sys, "frozen", False) or not isinstance(args, list) or len(args) != 1:
            return False
        if not isinstance(args[0], str):
            return False
        try:
            return os.path.normcase(os.path.abspath(args[0])) == os.path.normcase(str(self.server_script))
        except (OSError, ValueError):
            return False

    @staticmethod
    def _read_config(path: Path) -> dict[str, Any]:
        if path.is_symlink():
            raise MCPConfigError(
                "The MCP configuration path is a symbolic link; Token Tracker will not modify it.",
                code="unsafe_mcp_config_path",
                status=409,
            )
        if not path.exists():
            return {}
        if not path.is_file():
            raise MCPConfigError(
                "The MCP configuration path is not a regular file.",
                code="invalid_mcp_config_path",
                status=409,
            )
        raw = path.read_bytes()
        if len(raw) > MAX_CONFIG_BYTES:
            raise MCPConfigError(
                "The MCP configuration exceeds the 1 MiB safety limit.",
                code="mcp_config_too_large",
                status=413,
            )
        try:
            value = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MCPConfigError(
                "The MCP configuration is not valid UTF-8 JSON; it was left unchanged.",
                code="invalid_mcp_config_json",
                status=409,
            ) from exc
        if not isinstance(value, dict):
            raise MCPConfigError(
                "The MCP configuration root must be a JSON object.",
                code="invalid_mcp_config",
                status=409,
            )
        return value

    @staticmethod
    def _write_config(path: Path, config: dict[str, Any]) -> None:
        temporary_path: Path | None = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_symlink():
                raise MCPConfigError(
                    "The MCP configuration path became a symbolic link; no file was changed.",
                    code="unsafe_mcp_config_path",
                    status=409,
                )
            previous_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else None
            fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
            temporary_path = Path(temporary_name)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(config, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            if previous_mode is not None:
                os.chmod(temporary_path, previous_mode)
            os.replace(temporary_path, path)
        except MCPConfigError:
            raise
        except OSError as exc:
            raise MCPConfigError(
                "Token Tracker could not safely write the MCP configuration.",
                code="mcp_config_write_failed",
                status=500,
            ) from exc
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except FileNotFoundError:
                    pass
