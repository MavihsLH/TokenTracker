"""Token Tracker — local, read-only HTTP server (v1 + v2 API)."""
from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from analytics import (
    build_periodic_report,
    compare_turns,
    compute_full_analytics,
    compute_insights,
    compute_tools_analytics,
    run_cost_simulator,
)
from exports import ALL_EXPORT_SECTIONS, EXPORT_PRESETS, REDACTION_DISCLAIMER, execute_export
from mcp_config import MCPConfigError, MCPConfigManager
from schema import SCHEMA_VERSION
from store import LocalStateStore, Repository, SelectionQuery, default_user_data_dir

BASE = Path(__file__).resolve().parent
MAX_POST_BYTES = 1024 * 1024  # 1 MiB bounded request body

ASSETS: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/ui/state.js": ("ui/state.js", "text/javascript"),
    "/ui/format.js": ("ui/format.js", "text/javascript"),
    "/ui/charts.js": ("ui/charts.js", "text/javascript"),
    "/ui/views.js": ("ui/views.js", "text/javascript"),
    "/ui/export_dialog.js": ("ui/export_dialog.js", "text/javascript"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}


class Index:
    """Backward-compatible single-provider wrapper backed by the canonical v2 `Repository`."""

    def __init__(self, provider: str, roots: list[Path]) -> None:
        self.provider = provider
        self.roots = [Path(r) for r in roots]
        self.repo = Repository({provider: self.roots})

    @property
    def version(self) -> int:
        return self.repo.version

    def scan(self) -> None:
        self.repo.refresh([self.provider])

    def get(self, query: dict[str, list[str]]) -> dict[str, Any] | None:
        return self.repo.get_legacy_provider_api(self.provider, query)


def _flatten_qs(qs: dict[str, list[str]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, vals in qs.items():
        if not vals:
            continue
        out[k] = vals[0] if len(vals) == 1 else vals
    return out


def _paginate(items: list[Any], params: dict[str, Any], default_per_page: int = 25) -> tuple[list[Any], int, int]:
    try:
        page = max(0, int(params.get("page") or 0))
    except ValueError:
        page = 0
    try:
        per_page = max(1, min(200, int(params.get("per_page") or default_per_page)))
    except ValueError:
        per_page = default_per_page
    last_page = max(0, (len(items) - 1) // per_page) if items else 0
    page = min(page, last_page)
    start = page * per_page
    return items[start : start + per_page], page, per_page


def _sort_with_unknowns_last(items: list[dict[str, Any]], key_fn: Any, id_key: str, direction: int) -> list[dict[str, Any]]:
    known: list[tuple[Any, str, dict[str, Any]]] = []
    unknown: list[tuple[str, dict[str, Any]]] = []
    for it in items:
        val = key_fn(it)
        if val is None:
            unknown.append((str(it.get(id_key) or ""), it))
        else:
            known.append((val, str(it.get(id_key) or ""), it))
    known.sort(key=lambda pair: (pair[0], pair[1]), reverse=(direction < 0))
    unknown.sort(key=lambda pair: pair[0])
    return [pair[2] for pair in known] + [pair[1] for pair in unknown]


def _sort_turn_summaries(items: list[dict[str, Any]], sort_key: str, direction: int) -> list[dict[str, Any]]:
    def _extract(item: dict[str, Any]) -> Any:
        if sort_key in ("at", "started_at"):
            return item.get("started_at")
        if sort_key == "cost":
            return item["cost"]["amount_usd"]
        if sort_key in ("tokens", "processed_tokens"):
            return item["usage"]["processed_tokens"]
        if sort_key in ("input", "input_tokens"):
            return item["usage"]["input_tokens"]
        if sort_key in ("cached", "cached_input_tokens"):
            return item["usage"]["cached_input_tokens"]
        if sort_key in ("fresh", "uncached_input_tokens"):
            return item["usage"]["uncached_input_tokens"]
        if sort_key in ("output", "output_tokens"):
            return item["usage"]["output_tokens"]
        if sort_key in ("reason", "reasoning_tokens"):
            return item["usage"]["reasoning_tokens"]
        if sort_key in ("steps", "count", "step_count"):
            return item.get("step_count")
        if sort_key in ("tools", "tool_call_count"):
            return item.get("tool_call_count")
        if sort_key == "elapsed":
            return item.get("elapsed_ms")
        if sort_key == "peak":
            return item["usage"]["peak_input_tokens"]
        if sort_key == "model":
            return (item.get("primary_model") or "").lower()
        if sort_key == "project":
            return (item.get("project_name") or "").lower()
        if sort_key == "text":
            return (item["prompt"].get("preview") or "").lower()
        return item.get("started_at")

    return _sort_with_unknowns_last(items, _extract, "id", direction)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass

    @property
    def _repo(self) -> Repository:
        repo = getattr(self.server, "repo", None)
        if repo is not None:
            return repo
        indexes = getattr(self.server, "indexes", {})
        roots_map = {pid: idx.roots for pid, idx in indexes.items()}
        repo = Repository(roots_map)
        setattr(self.server, "repo", repo)
        return repo

    @property
    def _mcp_config_manager(self) -> MCPConfigManager:
        manager = getattr(self.server, "mcp_config_manager", None)
        if not isinstance(manager, MCPConfigManager):
            raise RuntimeError("MCP configuration manager is not initialized.")
        return manager

    def _allowed_hosts(self) -> set[str]:
        port = self.server.server_port
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _allowed_origins(self) -> set[str]:
        port = self.server.server_port
        return {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    def _check_host(self) -> bool:
        return self.headers.get("Host", "") in self._allowed_hosts()

    def _check_api_headers(self, *, require_origin: bool = False) -> tuple[bool, int, str]:
        if not self._check_host():
            return False, 403, "Invalid Host header"
        if self.headers.get("X-Tracker") != "local":
            return False, 403, "Missing or invalid X-Tracker header"
        if require_origin:
            origin = self.headers.get("Origin", "")
            if origin not in self._allowed_origins():
                return False, 403, "Missing or untrusted Origin header"
        return True, 200, ""

    def reply(
        self,
        status: int,
        data: bytes = b"",
        mime: str = "text/plain",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; "
            "base-uri 'none'; form-action 'none'",
        )
        if extra_headers:
            for hk, hv in extra_headers.items():
                self.send_header(hk, hv)
        self.end_headers()
        self.wfile.write(data)

    def reply_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.reply(status, body, "application/json")

    def reply_error(self, status: int, code: str, message: str) -> None:
        self.reply_json(status, {"error": {"code": code, "message": message}})

    def _send_export_response(self, res: dict[str, Any], delivery: str | None = None) -> None:
        if res.get("conflict"):
            return self.reply_json(409, res)
        if res.get("too_large"):
            return self.reply_json(413, res)
        if delivery == "json":
            return self.reply_json(
                200,
                {
                    "dataset_version": res["dataset_version"],
                    "filename": res["filename"],
                    "format": res["format"],
                    "mime_type": res["mime_type"],
                    "is_binary": res["is_binary"],
                    "byte_size": res["byte_size"],
                    "text": res["text"],
                },
            )
        self.send_response(200)
        ct = res["mime_type"] if res["is_binary"] else f"{res['mime_type']}; charset=utf-8"
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(res["bytes"])))
        self.send_header("Content-Disposition", f'attachment; filename="{res["filename"]}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(res["bytes"])

    def _read_json_body(self) -> tuple[dict[str, Any] | None, tuple[int, str, str] | None]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            return None, (411, "length_required", "Content-Length header is required")
        try:
            length = int(raw_len)
        except ValueError:
            return None, (400, "invalid_content_length", "Invalid Content-Length header")
        if length < 0 or length > MAX_POST_BYTES:
            return None, (413, "payload_too_large", f"Request body exceeds {MAX_POST_BYTES} bytes")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return None, (400, "invalid_json", "Request body must be valid UTF-8 JSON")
        if not isinstance(parsed, dict):
            return None, (400, "invalid_json_object", "JSON body must be an object")
        return parsed, None

    def do_GET(self) -> None:
        if not self._check_host():
            return self.reply(403)
        route = urlsplit(self.path)
        path = route.path

        if path in ASSETS:
            name, mime = ASSETS[path]
            asset_path = (BASE / name).resolve()
            if not asset_path.is_file() or BASE not in asset_path.parents:
                return self.reply(404)
            return self.reply(200, asset_path.read_bytes(), mime)

        if path in ("/api/codex", "/api/antigravity"):
            ok, code, _ = self._check_api_headers(require_origin=False)
            if not ok:
                return self.reply(code)
            prov = path[5:]
            indexes = getattr(self.server, "indexes", None)
            if indexes and prov in indexes and not hasattr(self.server, "repo"):
                result = indexes[prov].get(parse_qs(route.query))
            else:
                result = self._repo.get_legacy_provider_api(prov, parse_qs(route.query))
            if result is not None:
                return self.reply_json(200, result)
            return self.reply(404)

        if path.startswith("/api/v2/"):
            ok, code, msg = self._check_api_headers(require_origin=False)
            if not ok:
                return self.reply_error(code, "forbidden", msg)
            return self._handle_v2_get(path, parse_qs(route.query))

        self.reply(404)

    def _drain_small_body(self, limit: int = 4096) -> None:
        """Drain tiny request bodies before returning 403/404 to prevent Windows TCP RST races."""
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            return
        try:
            length = int(raw_len)
        except ValueError:
            return
        if 0 < length <= limit:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def do_POST(self) -> None:
        route = urlsplit(self.path)
        path = route.path
        if not path.startswith("/api/v2/"):
            self._drain_small_body()
            return self.reply(404)
        ok, code, msg = self._check_api_headers(require_origin=True)
        if not ok:
            self._drain_small_body()
            return self.reply_error(code, "forbidden", msg)
        body, err = self._read_json_body()
        if err is not None:
            return self.reply_error(err[0], err[1], err[2])
        assert body is not None
        return self._handle_v2_post(path, body)

    def _handle_v2_get(self, path: str, qs: dict[str, list[str]]) -> None:
        repo = self._repo
        params = _flatten_qs(qs)

        if path == "/api/v2/summary":
            q = SelectionQuery.from_dict(params)
            repo.refresh(q.providers)
            if str(params.get("v") or "") == str(repo.version):
                return self.reply_json(
                    200,
                    {"schema_version": SCHEMA_VERSION, "dataset_version": repo.version, "unchanged": True},
                )
            sel = repo.resolve_selection(q)
            diag = repo.get_diagnostics()
            full_an = compute_full_analytics(repo, sel)
            ins = compute_insights(repo, sel, include_dismissed=False)

            steps_by_turn: dict[str, list[Any]] = {}
            for st in sel.steps:
                steps_by_turn.setdefault(st.turn_id, []).append(st)
            calls_by_turn: dict[str, list[Any]] = {}
            for tc in sel.tool_calls:
                calls_by_turn.setdefault(tc.turn_id, []).append(tc)

            recent_turns = [
                repo.serialize_turn_summary(
                    tr,
                    steps_override=steps_by_turn.get(tr.id, []) if (q.models and q.model_scope == "matching_steps") else None,
                    calls_override=calls_by_turn.get(tr.id, []) if (q.models and q.model_scope == "matching_steps") else None,
                )
                for tr in sel.turns[:40]
            ]

            all_models = sorted({st.raw_model for st in repo.steps.values() if st.raw_model})
            all_projects = sorted(
                [
                    {
                        "id": pr.id,
                        "display_name": pr.display_name,
                        "is_unknown": pr.is_unknown,
                        "provider_ids": pr.provider_ids,
                        "aliases": pr.aliases,
                    }
                    for pr in repo.projects.values()
                ],
                key=lambda x: (x["is_unknown"], x["display_name"].lower()),
            )
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": sel.dataset_version,
                    "totals": sel.totals,
                    "time_series": full_an["time_series"],
                    "period_comparison": full_an["period_comparison"],
                    "recent_turns": recent_turns,
                    "overview_insights": ins["insights"][:2],
                    "total_active_insights": ins["total_active"],
                    "available_models": all_models,
                    "available_projects": all_projects,
                    "quotas": repo.get_quota_summary(),
                    "diagnostics": {
                        pid: {
                            "parsed_sources": pinfo["parsed_sources"],
                            "stale_sources": pinfo["stale_sources"],
                            "unreadable_sources": pinfo["unreadable_sources"],
                            "legacy_pb_excluded": pinfo["legacy_pb_excluded"],
                            "duplicate_sources_skipped": pinfo["duplicate_sources_skipped"],
                            "invalid_records": pinfo["invalid_records"],
                            "pending_partial_lines": pinfo["pending_partial_lines"],
                            "ambiguous_events": pinfo["ambiguous_events"],
                            "last_success_scan_at": pinfo["last_success_scan_at"],
                        }
                        for pid, pinfo in diag["providers"].items()
                    },
                    "pricing_version": repo.catalog.version,
                    "preferences": repo.local_state.snapshot().get("preferences"),
                },
            )

        if path == "/api/v2/turns":
            q = SelectionQuery.from_dict(params)
            if str(params.get("refresh", "1")) != "0":
                repo.refresh(q.providers)
            sel = repo.resolve_selection(q)
            steps_by_turn = {}
            for st in sel.steps:
                steps_by_turn.setdefault(st.turn_id, []).append(st)
            calls_by_turn = {}
            for tc in sel.tool_calls:
                calls_by_turn.setdefault(tc.turn_id, []).append(tc)

            summaries = [
                repo.serialize_turn_summary(
                    tr,
                    steps_override=steps_by_turn.get(tr.id, []) if (q.models and q.model_scope == "matching_steps") else None,
                    calls_override=calls_by_turn.get(tr.id, []) if (q.models and q.model_scope == "matching_steps") else None,
                )
                for tr in sel.turns
            ]
            sort_key = str(params.get("sort") or "at")
            direction = -1 if str(params.get("dir", "-1")) != "1" else 1
            sorted_items = _sort_turn_summaries(summaries, sort_key, direction)
            page_items, page, per_page = _paginate(sorted_items, params, 25)
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": sel.dataset_version,
                    "total_count": len(sorted_items),
                    "page": page,
                    "per_page": per_page,
                    "totals": sel.totals,
                    "turns": page_items,
                },
            )

        if path == "/api/v2/sessions":
            q = SelectionQuery.from_dict(params)
            if str(params.get("refresh", "0")) == "1":
                repo.refresh(q.providers)
            sel = repo.resolve_selection(q)
            an = compute_full_analytics(repo, sel)
            sessions_all = an["sessions"]
            sort_key = str(params.get("sort") or "at")
            direction = -1 if str(params.get("dir", "-1")) != "1" else 1

            def _sess_sort(s: dict[str, Any]) -> Any:
                if sort_key == "cost":
                    return s["totals"]["cost_usd"]
                if sort_key in ("tokens", "processed_tokens"):
                    return s["totals"]["processed_tokens"]
                if sort_key in ("steps", "count"):
                    return s["totals"]["total_steps"]
                if sort_key in ("turns", "prompts"):
                    return s["totals"]["distinct_turns"]
                return s.get("last_activity_at")

            sorted_s = _sort_with_unknowns_last(sessions_all, _sess_sort, "session_id", direction)
            page_items, page, per_page = _paginate(sorted_s, params, 25)
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": sel.dataset_version,
                    "total_count": len(sorted_s),
                    "page": page,
                    "per_page": per_page,
                    "sessions": page_items,
                },
            )

        if path == "/api/v2/steps":
            q = SelectionQuery.from_dict(params)
            if str(params.get("refresh", "0")) == "1":
                repo.refresh(q.providers)
            sel = repo.resolve_selection(q)
            turns_map = {t.id: t for t in sel.turns}
            step_items = []
            for st in sel.steps:
                tr = turns_map.get(st.turn_id) or repo.turns.get(st.turn_id)
                u = st.usage
                step_items.append(
                    {
                        "id": st.id,
                        "turn_id": st.turn_id,
                        "session_id": st.session_id,
                        "provider_id": st.provider_id,
                        "project_id": st.project_id,
                        "project_name": tr.project_name if tr else "Unknown project",
                        "prompt_preview": tr.prompt_preview[:140] if tr else "",
                        "order": st.order + 1,
                        "timestamp": st.timestamp,
                        "model": st.raw_model,
                        "canonical_model": st.model_id,
                        "tool_call_count": len(st.tool_call_ids),
                        "input_tokens": u.input_tokens,
                        "cached_input_tokens": u.cached_input_tokens,
                        "uncached_input_tokens": u.uncached_input_tokens,
                        "output_tokens": u.output_tokens,
                        "reasoning_tokens": u.reasoning_tokens,
                        "processed_tokens": u.processed_tokens,
                        "cost_usd": st.cost_usd,
                        "cost_status": st.cost_status,
                        "is_stale": st.is_stale,
                    }
                )
            sort_key = str(params.get("sort") or "at")
            direction = -1 if str(params.get("dir", "-1")) != "1" else 1

            def _st_sort(s: dict[str, Any]) -> Any:
                if sort_key == "cost":
                    return s.get("cost_usd")
                if sort_key in ("tokens", "processed_tokens"):
                    return s.get("processed_tokens")
                if sort_key in ("input", "input_tokens"):
                    return s.get("input_tokens")
                if sort_key in ("output", "output_tokens"):
                    return s.get("output_tokens")
                return s.get("timestamp")

            sorted_st = _sort_with_unknowns_last(step_items, _st_sort, "id", direction)
            page_items, page, per_page = _paginate(sorted_st, params, 25)
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": sel.dataset_version,
                    "total_count": len(sorted_st),
                    "page": page,
                    "per_page": per_page,
                    "steps": page_items,
                },
            )

        if path == "/api/v2/tools":
            q = SelectionQuery.from_dict(params)
            if str(params.get("refresh", "0")) == "1":
                repo.refresh(q.providers)
            sel = repo.resolve_selection(q)
            turns_map = {t.id: t for t in sel.turns}
            steps_map = {s.id: s for s in sel.steps}
            results_by_call: dict[str, list[Any]] = {}
            for r in sel.tool_results:
                if r.call_id:
                    results_by_call.setdefault(r.call_id, []).append(r)

            tool_items = []
            for tc in sel.tool_calls:
                tr = turns_map.get(tc.turn_id) or repo.turns.get(tc.turn_id)
                st = (steps_map.get(tc.step_id) or repo.steps.get(tc.step_id)) if tc.step_id else None
                res_list = results_by_call.get(tc.id, [])
                res_bytes = sum(r.byte_length for r in res_list if r.byte_length is not None) if any(r.byte_length is not None for r in res_list) else None
                exit_c = next((r.exit_code for r in res_list if r.exit_code is not None), None)
                tool_items.append(
                    {
                        "id": tc.id,
                        "turn_id": tc.turn_id,
                        "step_id": tc.step_id,
                        "provider_id": tr.provider_id if tr else "unknown",
                        "project_name": tr.project_name if tr else "Unknown project",
                        "model": st.raw_model if st else (tr.primary_model if tr else "Unknown"),
                        "original_name": tc.original_name,
                        "display_name": tc.display_name,
                        "category": tc.category,
                        "target_preview": tc.target_preview,
                        "timestamp": tc.timestamp or (st.timestamp if st else (tr.started_at if tr else 0)),
                        "duration_ms": tc.duration_ms,
                        "status": tc.status,
                        "association_kind": tc.association_kind,
                        "result_count": len(res_list),
                        "result_bytes": res_bytes,
                        "exit_code": exit_c,
                    }
                )
            sort_key = str(params.get("sort") or "at")
            direction = -1 if str(params.get("dir", "-1")) != "1" else 1

            def _tc_sort(c: dict[str, Any]) -> Any:
                if sort_key == "duration":
                    return c.get("duration_ms")
                if sort_key == "size":
                    return c.get("result_bytes")
                if sort_key == "name":
                    return (c.get("original_name") or "").lower()
                if sort_key == "category":
                    return (c.get("category") or "").lower()
                return c.get("timestamp")

            sorted_tc = _sort_with_unknowns_last(tool_items, _tc_sort, "id", direction)
            page_items, page, per_page = _paginate(sorted_tc, params, 25)
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": sel.dataset_version,
                    "total_count": len(sorted_tc),
                    "page": page,
                    "per_page": per_page,
                    "tool_calls": page_items,
                },
            )

        if path.startswith("/api/v2/turns/"):
            turn_id = unquote(path[len("/api/v2/turns/") :])
            if not turn_id or "/" in turn_id:
                return self.reply_error(400, "invalid_turn_id", "Invalid turn identifier")
            if str(params.get("refresh", "0")) == "1":
                provider_id = turn_id.split(":", 1)[0]
                repo.refresh([provider_id] if provider_id in ("codex", "antigravity") else None)
            include_content = str(params.get("include_content", "1")).lower() in ("1", "true", "yes")
            detail = repo.get_turn_detail(turn_id, include_content=include_content)
            if detail is None:
                return self.reply_error(404, "turn_not_found", "Requested turn was not found")
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": repo.version,
                    "turn": detail,
                },
            )

        if path.startswith("/api/v2/content/"):
            content_id = unquote(path[len("/api/v2/content/") :])
            if not content_id or "/" in content_id or ".." in content_id:
                return self.reply_error(400, "invalid_content_id", "Invalid content identifier")
            c_obj = repo.get_content(content_id)
            if c_obj is None:
                return self.reply_error(404, "content_not_found", "Requested content record was not found")
            if "max_chars" in params or "offset" in params:
                try:
                    offset = int(params.get("offset") or 0)
                    max_chars = int(params.get("max_chars") or 20000)
                except (TypeError, ValueError):
                    return self.reply_error(400, "invalid_content_range", "Content offset and max_chars must be integers.")
                if offset < 0 or offset > 100_000_000 or not 1 <= max_chars <= 50000:
                    return self.reply_error(400, "invalid_content_range", "Content range is outside the supported bounds.")
                full_text = c_obj.get("content")
                if isinstance(full_text, str):
                    start = min(offset, len(full_text))
                    end = min(len(full_text), start + max_chars)
                    c_obj["content"] = full_text[start:end]
                    c_obj["content_range"] = {
                        "start_char": start,
                        "end_char": end,
                        "total_chars": len(full_text),
                        "truncated": end < len(full_text),
                    }
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": repo.version,
                    "content": c_obj,
                },
            )

        if path == "/api/v2/analytics":
            q = SelectionQuery.from_dict(params)
            if str(params.get("refresh", "0")) == "1":
                repo.refresh(q.providers)
            sel = repo.resolve_selection(q)
            return self.reply_json(200, compute_full_analytics(repo, sel))

        if path == "/api/v2/analytics/tools":
            q = SelectionQuery.from_dict(params)
            if str(params.get("refresh", "0")) == "1":
                repo.refresh(q.providers)
            sel = repo.resolve_selection(q)
            return self.reply_json(200, compute_tools_analytics(repo, sel))

        if path == "/api/v2/insights":
            q = SelectionQuery.from_dict(params)
            if str(params.get("refresh", "0")) == "1":
                repo.refresh(q.providers)
            sel = repo.resolve_selection(q)
            inc_dis = str(params.get("include_dismissed", "0")).lower() in ("1", "true", "yes")
            return self.reply_json(200, compute_insights(repo, sel, include_dismissed=inc_dis))

        if path == "/api/v2/diagnostics":
            repo.refresh()
            return self.reply_json(200, repo.get_diagnostics())

        if path == "/api/v2/quotas":
            repo.refresh(["codex"])
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": repo.version,
                    "quotas": repo.get_quota_summary(),
                },
            )

        if path == "/api/v2/settings":
            repo.refresh()
            snap = repo.local_state.snapshot()
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": repo.version,
                    "state": snap,
                    "mcp_connections": self._mcp_config_manager.statuses(),
                    "pricing_catalog": {
                        "version": repo.catalog.version,
                        "records": [r.to_dict() for r in repo.catalog.records],
                    },
                    "projects": [
                        {
                            "id": pr.id,
                            "display_name": pr.display_name,
                            "is_unknown": pr.is_unknown,
                            "provider_ids": pr.provider_ids,
                            "aliases": pr.aliases,
                        }
                        for pr in sorted(repo.projects.values(), key=lambda x: (x.is_unknown, x.display_name.lower()))
                    ],
                },
            )

        if path == "/api/v2/export/presets":
            saved = repo.local_state.snapshot().get("export_presets") or []
            return self.reply_json(
                200,
                {
                    "schema_version": SCHEMA_VERSION,
                    "dataset_version": repo.version,
                    "builtin_presets": EXPORT_PRESETS,
                    "saved_presets": saved,
                    "available_sections": list(ALL_EXPORT_SECTIONS),
                    "redaction_disclaimer": REDACTION_DISCLAIMER,
                },
            )

        return self.reply_error(404, "not_found", f"Unknown v2 endpoint: {path}")

    def _handle_v2_post(self, path: str, body: dict[str, Any]) -> None:
        repo = self._repo
        if path == "/api/v2/refresh":
            provs = body.get("providers")
            prov_list = [str(p) for p in provs] if isinstance(provs, list) else None
            ver = repo.refresh(prov_list)
            return self.reply_json(200, {"schema_version": SCHEMA_VERSION, "dataset_version": ver})

        if path == "/api/v2/index/rebuild":
            ver = repo.rebuild_index()
            return self.reply_json(200, {"schema_version": SCHEMA_VERSION, "dataset_version": ver, "rebuilt": True})

        if path == "/api/v2/export/preview":
            res = execute_export(repo, body, preview_only=True)
            if res.get("conflict"):
                return self.reply_json(409, res)
            if res.get("too_large"):
                return self.reply_json(413, res)
            return self.reply_json(200, res)

        if path == "/api/v2/export/download":
            res = execute_export(repo, body, preview_only=False)
            return self._send_export_response(res, delivery=body.get("delivery"))

        if path == "/api/v2/reports/preview":
            res = build_periodic_report(repo, body, preview_only=True)
            if res.get("conflict"):
                return self.reply_json(409, res)
            if res.get("too_large"):
                return self.reply_json(413, res)
            return self.reply_json(200, res)

        if path == "/api/v2/reports/download":
            res = build_periodic_report(repo, body, preview_only=False)
            return self._send_export_response(res, delivery=body.get("delivery"))

        if path == "/api/v2/compare":
            tids = body.get("turn_ids")
            if not isinstance(tids, list) or len(tids) < 2:
                return self.reply_error(400, "invalid_comparison", "Select at least two prompts to compare")
            return self.reply_json(200, compare_turns(repo, [str(x) for x in tids]))

        if path == "/api/v2/simulate":
            try:
                sim_res = run_cost_simulator(repo, body)
            except ValueError as exc:
                return self.reply_error(400, "invalid_simulation", str(exc))
            return self.reply_json(200, sim_res)

        if path == "/api/v2/annotations":
            if body.get("action") == "clear_all":
                repo.local_state.clear_annotations()
                ver = repo.notify_settings_changed(reprice=False)
                return self.reply_json(200, {"cleared": True, "dataset_version": ver})
            tid = str(body.get("turn_id") or "").strip()
            if not tid:
                return self.reply_error(400, "missing_turn_id", "turn_id is required")
            ann = repo.local_state.set_annotation(
                tid,
                tags=body.get("tags") if isinstance(body.get("tags"), list) else None,
                bookmark=body.get("bookmark") if isinstance(body.get("bookmark"), bool) else None,
                notes=str(body["notes"]) if "notes" in body and body["notes"] is not None else None,
                manual_outcome=str(body["manual_outcome"]) if body.get("manual_outcome") else None,
            )
            ver = repo.notify_settings_changed(reprice=False)
            return self.reply_json(200, {"turn_id": tid, "annotation": ann, "dataset_version": ver})

        if path == "/api/v2/settings":
            action = str(body.get("action") or "update_preferences")
            if action in ("mcp_connect", "mcp_disconnect"):
                host = str(body.get("host") or "")
                try:
                    connection = (
                        self._mcp_config_manager.connect(host)
                        if action == "mcp_connect"
                        else self._mcp_config_manager.disconnect(host)
                    )
                except MCPConfigError as exc:
                    return self.reply_error(exc.status, exc.code, str(exc))
                except OSError:
                    return self.reply_error(
                        500,
                        "mcp_config_io_failed",
                        "Token Tracker could not access the selected MCP configuration.",
                    )
                return self.reply_json(200, {"connection": connection})
            try:
                if action == "update_preferences":
                    prefs = repo.local_state.update_preferences(body.get("preferences") or body)
                    ver = repo.notify_settings_changed(reprice=False)
                    return self.reply_json(200, {"preferences": prefs, "dataset_version": ver})
                if action == "set_price_override":
                    ov = repo.local_state.set_price_override(str(body.get("model_id") or ""), body.get("rates"))
                    ver = repo.notify_settings_changed(reprice=True)
                    return self.reply_json(200, {"price_overrides": ov, "dataset_version": ver})
                if action == "set_model_alias":
                    al = repo.local_state.set_model_alias(str(body.get("raw_model") or ""), body.get("target_model"))
                    ver = repo.notify_settings_changed(reprice=True)
                    return self.reply_json(200, {"model_aliases": al, "dataset_version": ver})
                if action == "assign_sessions":
                    try:
                        ver = repo.assign_sessions(body.get("session_ids"), body.get("project_id"), body.get("name", ""))
                    except OSError:
                        return self.reply_error(500, "save_failed", "Could not save local project assignments.")
                    return self.reply_json(200, {"dataset_version": ver})
                if action == "set_project_alias":
                    pa = repo.local_state.set_project_alias(
                        str(body.get("project_id") or ""),
                        display_name=body.get("display_name"),
                        merged_into=body.get("merged_into"),
                    )
                    ver = repo.notify_settings_changed(reprice=False)
                    return self.reply_json(200, {"project_aliases": pa, "dataset_version": ver})
                if action == "save_filter":
                    sf = repo.local_state.save_filter(str(body.get("name") or ""), body.get("filter") or {})
                    return self.reply_json(200, {"saved_filters": sf})
                if action == "delete_filter":
                    sf = repo.local_state.delete_saved_filter(str(body.get("name") or ""))
                    return self.reply_json(200, {"saved_filters": sf})
                if action == "dismiss_insight":
                    di = repo.local_state.dismiss_insight(
                        str(body.get("fingerprint") or ""),
                        dismissed=bool(body.get("dismissed", True)),
                    )
                    return self.reply_json(200, {"dismissed_insights": di})
                if action == "reset_preferences":
                    repo.local_state.reset_preferences_and_overrides()
                    ver = repo.notify_settings_changed(reprice=True)
                    return self.reply_json(200, {"reset": True, "dataset_version": ver})
            except (ValueError, KeyError, ArithmeticError) as exc:
                return self.reply_error(400, "invalid_setting", str(exc))
            return self.reply_error(400, "unknown_settings_action", f"Unknown settings action: {action}")

        if path == "/api/v2/export/presets":
            action = str(body.get("action") or "save")
            name = str(body.get("name") or "").strip()
            if action == "delete":
                saved = repo.local_state.delete_export_preset(name)
                return self.reply_json(200, {"saved_presets": saved})
            try:
                saved = repo.local_state.save_export_preset(name, body.get("preset") or {})
            except ValueError as exc:
                return self.reply_error(400, "invalid_preset", str(exc))
            return self.reply_json(200, {"saved_presets": saved})

        return self.reply_error(404, "not_found", f"Unknown v2 POST endpoint: {path}")


def create_server(
    *,
    port: int = 8765,
    codex_home: Path | None = None,
    gemini_home: Path | None = None,
    data_dir: Path | None = None,
    in_memory_state: bool = False,
    mcp_config_manager: MCPConfigManager | None = None,
) -> ThreadingHTTPServer:
    c_home = codex_home or Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    g_home = (gemini_home or (Path.home() / ".gemini")).resolve()
    roots = {
        "codex": [c_home / "sessions", c_home / "archived_sessions"],
        "antigravity": [
            g_home / d / "conversations"
            for d in ("antigravity", "antigravity-ide", "antigravity-cli", "antigravity-acp")
        ],
    }
    state_store = LocalStateStore(None if in_memory_state else (data_dir or default_user_data_dir()))
    repo = Repository(roots, local_state=state_store)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.repo = repo  # type: ignore[attr-defined]
    config_manager = mcp_config_manager or MCPConfigManager()
    config_manager.set_tracker_port(server.server_port)
    server.mcp_config_manager = config_manager  # type: ignore[attr-defined]
    return server


def main() -> None:
    if getattr(sys, "frozen", False):
        if sys.argv[1:] == ["--mcp-server"]:
            from mcp_server import main as mcp_main

            mcp_main()
            return
        if not sys.argv[1:]:
            sys.argv.append("--open")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Launch the dashboard in your browser")
    parser.add_argument(
        "--codex-home",
        type=Path,
        default=Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")),
    )
    parser.add_argument("--gemini-home", type=Path, default=Path.home() / ".gemini")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=default_user_data_dir(),
        help="Directory for local Token Tracker preferences and annotations (never inside provider logs)",
    )
    args = parser.parse_args()
    with create_server(
        port=args.port,
        codex_home=args.codex_home,
        gemini_home=args.gemini_home,
        data_dir=args.data_dir,
    ) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Token Tracker is running at {url}. Press Ctrl+C to stop.", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
