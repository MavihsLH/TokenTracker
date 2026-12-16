"""Canonical Token Tracker 2.0 entities, deterministic IDs, provenance, and accounting validation."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = "2.0"

PROVENANCE_RECORDED = "recorded"
PROVENANCE_DERIVED = "derived"
PROVENANCE_ESTIMATED = "estimated"
PROVENANCE_ASSOCIATED = "associated"
PROVENANCE_UNAVAILABLE = "unavailable"

AVAIL_PRESENT = "present"
AVAIL_NOT_RECORDED = "not_recorded"
AVAIL_UNSUPPORTED = "unsupported"
AVAIL_INVALID = "invalid"
AVAIL_TRUNCATED = "truncated"
AVAIL_REDACTED = "redacted"
AVAIL_NOT_REQUESTED = "not_requested"
AVAIL_STALE = "stale"
AVAIL_SOURCE_CHANGED = "source_changed"
AVAIL_AMBIGUOUS = "ambiguous"

UNKNOWN_PROJECT_ID = "project:unknown"
UNKNOWN_PROJECT_NAME = "Unknown project"

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:(?:[/\\]|$)")

_TOOL_CATEGORY_EXACT: dict[str, str] = {
    # file_read
    "read_file": "file_read",
    "view_file": "file_read",
    "view_file_outline": "file_read",
    "view_code_item": "file_read",
    "open_file": "file_read",
    "cat": "file_read",
    "get_file": "file_read",
    # search
    "grep": "search",
    "grep_search": "search",
    "ripgrep": "search",
    "rg": "search",
    "find_by_name": "search",
    "search_files": "search",
    "codebase_search": "search",
    "file_search": "search",
    # list
    "list_dir": "list",
    "list_directory": "list",
    "ls": "list",
    "list_files": "list",
    # edit
    "edit_file": "edit",
    "write_file": "edit",
    "write_to_file": "edit",
    "create_file": "edit",
    "replace_file_content": "edit",
    "multi_replace_file_content": "edit",
    "delete_file": "edit",
    # patch
    "apply_patch": "patch",
    "patch": "patch",
    # shell
    "shell": "shell",
    "shell_command": "shell",
    "exec": "shell",
    "exec_command": "shell",
    "run_command": "shell",
    "bash": "shell",
    "powershell": "shell",
    "cmd": "shell",
    "write_stdin": "shell",
    "send_command_input": "shell",
    "command_status": "shell",
    "manage_task": "shell",
    # web
    "web_search": "web",
    "web_search_call": "web",
    "search_web": "web",
    "read_url_content": "web",
    "fetch_url": "web",
    "webfetch": "web",
    "open_url": "web",
    # browser
    "browser": "browser",
    "browser_subagent": "browser",
    "open_browser_url": "browser",
    "click_browser_pixel": "browser",
    "capture_browser_screenshot": "browser",
    # delegation
    "invoke_subagent": "delegation",
    "define_subagent": "delegation",
    "manage_subagents": "delegation",
    "spawn_agent": "delegation",
    "send_message": "delegation",
    "send_input": "delegation",
    "wait": "delegation",
    "subagent": "delegation",
    "delegate": "delegation",
    "task": "delegation",
    "swarm": "delegation",
    "run_workflow": "delegation",
    # mcp
    "call_mcp_tool": "mcp",
    "list_resources": "mcp",
    "read_resource": "mcp",
}


def stable_hash(value: str, length: int = 16) -> str:
    """Deterministic SHA-256 hex prefix independent of Python process hash randomization."""
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()[:length]


def safe_id_token(raw: str | None, fallback_seed: str = "") -> str:
    """Produce a safe opaque ID segment that never leaks filesystem paths."""
    text = (raw or "").strip()
    if text and _SAFE_TOKEN_RE.match(text) and "/" not in text and "\\" not in text and ":" not in text:
        return text
    return stable_hash(text or fallback_seed or "empty", 16)


def make_source_id(provider_id: str, path_str: str) -> str:
    norm = path_str.replace("\\", "/").strip()
    if _WIN_DRIVE_RE.match(norm):
        norm = norm.lower()
    return f"{provider_id}:source:{stable_hash(norm, 16)}"


def normalize_workspace_path(raw_path: str | None) -> tuple[str | None, str]:
    """Lexically normalize workspace path without touching disk or leaking raw paths into IDs.

    Returns `(normalized_key, display_name)`. Empty/absent paths map to `(None, 'Unknown project')`.
    Two distinct workspace directories sharing the same basename keep distinct `normalized_key`s.
    """
    if not raw_path or not isinstance(raw_path, str):
        return None, UNKNOWN_PROJECT_NAME
    cleaned = raw_path.strip()
    if not cleaned:
        return None, UNKNOWN_PROJECT_NAME
    if cleaned.startswith("\\\\?\\"):
        cleaned = cleaned[4:]
    is_windows_style = bool(_WIN_DRIVE_RE.match(cleaned)) or ("\\" in cleaned)
    slash = cleaned.replace("\\", "/")
    is_unc = slash.startswith("//")
    prefix = ""
    rest = slash
    if _WIN_DRIVE_RE.match(slash):
        prefix = slash[:2].lower()
        rest = slash[2:]
        is_abs = rest.startswith("/")
    elif is_unc:
        prefix = "//"
        rest = slash[2:]
        is_abs = True
    else:
        is_abs = slash.startswith("/")

    parts: list[str] = []
    for seg in rest.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            if parts and parts[-1] != "..":
                parts.pop()
            elif not is_abs:
                parts.append("..")
        else:
            parts.append(seg)

    display_name = parts[-1] if parts else (prefix.upper() if prefix and prefix != "//" else "/")
    joined = "/".join(parts)
    if prefix == "//":
        norm = "//" + joined
    elif prefix:
        norm = f"{prefix}/{joined}" if (is_abs or joined) else f"{prefix}/"
    elif is_abs:
        norm = "/" + joined
    else:
        norm = joined

    if not norm:
        return None, UNKNOWN_PROJECT_NAME
    key = norm.lower() if is_windows_style else norm
    return key, display_name


def make_project_id(normalized_workspace_key: str | None) -> str:
    if not normalized_workspace_key:
        return UNKNOWN_PROJECT_ID
    return f"project:{stable_hash(normalized_workspace_key, 16)}"


def categorize_tool(original_name: str | None) -> str:
    if not original_name:
        return "other"
    raw = original_name.strip()
    lower = raw.lower()
    if lower.startswith(("mcp__", "mcp_", "mcp:")):
        return "mcp"
    if lower in _TOOL_CATEGORY_EXACT:
        return _TOOL_CATEGORY_EXACT[lower]
    short = lower.split("__")[-1].split(".")[-1]
    if short in _TOOL_CATEGORY_EXACT:
        return _TOOL_CATEGORY_EXACT[short]
    if "browser" in short:
        return "browser"
    if "search" in short or "grep" in short or "find" in short:
        return "search"
    if "patch" in short:
        return "patch"
    if "read" in short or "view" in short:
        return "file_read"
    if "edit" in short or "write" in short or "replace" in short:
        return "edit"
    if "list" in short:
        return "list"
    if "shell" in short or "exec" in short or "command" in short:
        return "shell"
    if "web" in short or "url" in short or "http" in short:
        return "web"
    if "agent" in short or "delegate" in short:
        return "delegation"
    return "other"


def is_valid_nonneg_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val >= 0


@dataclass
class ContentRecord:
    id: str
    provider_id: str
    source_id: str
    source_generation: str
    kind: str  # 'prompt' | 'assistant' | 'tool_args' | 'tool_result'
    mime_type: str
    preview: str
    full_text: str | None
    char_length: int | None
    byte_length: int | None
    availability: str = AVAIL_PRESENT
    completeness: str = "full"  # 'full' | 'truncated' | 'unavailable'
    truncation_reason: str | None = None


@dataclass
class UsageRecord:
    id: str
    step_id: str
    raw_counters: dict[str, Any]
    input_tokens: int | None
    cached_input_tokens: int | None
    uncached_input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    non_reasoning_output_tokens: int | None
    processed_tokens: int | None
    cache_hit_ratio: float | None
    reasoning_in_output: bool
    provenance: str
    reconciliation_status: str
    field_provenance: dict[str, str] = field(default_factory=dict)
    field_availability: dict[str, str] = field(default_factory=dict)
    valid: bool = True
    invalid_fields: list[str] = field(default_factory=list)
    validation_warnings: list[str] = field(default_factory=list)


def build_validated_usage(
    *,
    usage_id: str,
    step_id: str,
    provider_id: str,
    raw_counters: dict[str, Any],
    input_tokens: Any = None,
    cached_input_tokens: Any = None,
    uncached_input_tokens: Any = None,
    output_tokens: Any = None,
    reasoning_tokens: Any = None,
    reasoning_in_output: bool = True,
    provenance: str = PROVENANCE_RECORDED,
    reconciliation_status: str = "recorded",
    initial_field_provenance: dict[str, str] | None = None,
    initial_field_availability: dict[str, str] | None = None,
) -> UsageRecord:
    """Validate token accounting relationships without silently clamping or turning missing values into 0."""
    f_prov: dict[str, str] = dict(initial_field_provenance or {})
    f_avail: dict[str, str] = dict(initial_field_availability or {})
    invalid_fields: list[str] = []
    warnings: list[str] = []

    def check_int(name: str, val: Any) -> int | None:
        if val is None:
            f_prov.setdefault(name, PROVENANCE_UNAVAILABLE)
            f_avail.setdefault(name, AVAIL_NOT_RECORDED)
            return None
        if not is_valid_nonneg_int(val):
            invalid_fields.append(name)
            warnings.append(f"{name}_invalid_value:{val!r}")
            f_prov[name] = PROVENANCE_UNAVAILABLE
            f_avail[name] = AVAIL_INVALID
            return None
        f_prov.setdefault(name, provenance)
        f_avail.setdefault(name, AVAIL_PRESENT)
        return val

    inp = check_int("input_tokens", input_tokens)
    cached = check_int("cached_input_tokens", cached_input_tokens)
    uncached = check_int("uncached_input_tokens", uncached_input_tokens)
    out = check_int("output_tokens", output_tokens)
    reason = check_int("reasoning_tokens", reasoning_tokens)

    # Derive missing third input component only when the other two are valid and consistent
    if inp is not None and cached is not None and uncached is None:
        if cached > inp:
            for k in ("input_tokens", "cached_input_tokens", "uncached_input_tokens"):
                if k not in invalid_fields:
                    invalid_fields.append(k)
                f_prov[k] = PROVENANCE_UNAVAILABLE
                f_avail[k] = AVAIL_INVALID
            warnings.append(f"cached_exceeds_input:{cached}>{inp}")
            inp = cached = uncached = None
        else:
            uncached = inp - cached
            f_prov["uncached_input_tokens"] = PROVENANCE_DERIVED
            f_avail["uncached_input_tokens"] = AVAIL_PRESENT
    elif uncached is not None and cached is not None and inp is None:
        inp = uncached + cached
        f_prov["input_tokens"] = PROVENANCE_DERIVED
        f_avail["input_tokens"] = AVAIL_PRESENT
    elif inp is not None and uncached is not None and cached is None:
        if uncached > inp:
            for k in ("input_tokens", "cached_input_tokens", "uncached_input_tokens"):
                if k not in invalid_fields:
                    invalid_fields.append(k)
                f_prov[k] = PROVENANCE_UNAVAILABLE
                f_avail[k] = AVAIL_INVALID
            warnings.append(f"uncached_exceeds_input:{uncached}>{inp}")
            inp = cached = uncached = None
        else:
            cached = inp - uncached
            f_prov["cached_input_tokens"] = PROVENANCE_DERIVED
            f_avail["cached_input_tokens"] = AVAIL_PRESENT
    elif inp is not None and cached is not None and uncached is not None:
        if uncached + cached != inp or cached > inp:
            for k in ("input_tokens", "cached_input_tokens", "uncached_input_tokens"):
                if k not in invalid_fields:
                    invalid_fields.append(k)
                f_prov[k] = PROVENANCE_UNAVAILABLE
                f_avail[k] = AVAIL_INVALID
            warnings.append(f"input_sum_mismatch:{uncached}+{cached}!={inp}")
            inp = cached = uncached = None

    # Validate reasoning <= inclusive output when provider includes reasoning in output
    non_reason_out: int | None = None
    if reasoning_in_output and out is not None and reason is not None:
        if reason > out:
            for k in ("output_tokens", "reasoning_tokens", "non_reasoning_output_tokens"):
                if k not in invalid_fields:
                    invalid_fields.append(k)
                f_prov[k] = PROVENANCE_UNAVAILABLE
                f_avail[k] = AVAIL_INVALID
            warnings.append(f"reasoning_exceeds_output:{reason}>{out}")
            out = reason = non_reason_out = None
        else:
            non_reason_out = out - reason
            f_prov["non_reasoning_output_tokens"] = PROVENANCE_DERIVED
            f_avail["non_reasoning_output_tokens"] = AVAIL_PRESENT
    else:
        f_prov["non_reasoning_output_tokens"] = PROVENANCE_UNAVAILABLE
        f_avail["non_reasoning_output_tokens"] = (
            AVAIL_INVALID if "reasoning_tokens" in invalid_fields or "output_tokens" in invalid_fields
            else AVAIL_NOT_RECORDED
        )

    # Check raw total_tokens consistency when present
    raw_total = raw_counters.get("total_tokens")
    if is_valid_nonneg_int(raw_total) and inp is not None and out is not None:
        expected_total = inp + out if reasoning_in_output else inp + out + (reason or 0)
        if raw_total != expected_total:
            warnings.append(f"raw_total_tokens_mismatch:{raw_total}!={expected_total}")

    processed: int | None = None
    if inp is not None and out is not None:
        processed = inp + out if reasoning_in_output else (
            inp + out + reason if reason is not None else None
        )
        if processed is not None:
            f_prov["processed_tokens"] = PROVENANCE_DERIVED
            f_avail["processed_tokens"] = AVAIL_PRESENT
    if processed is None:
        f_prov["processed_tokens"] = PROVENANCE_UNAVAILABLE
        f_avail["processed_tokens"] = (
            AVAIL_INVALID if ("input_tokens" in invalid_fields or "output_tokens" in invalid_fields)
            else AVAIL_NOT_RECORDED
        )

    cache_ratio: float | None = None
    if inp is not None and inp > 0 and cached is not None:
        cache_ratio = cached / inp
        f_prov["cache_hit_ratio"] = PROVENANCE_DERIVED
        f_avail["cache_hit_ratio"] = AVAIL_PRESENT
    else:
        f_prov["cache_hit_ratio"] = PROVENANCE_UNAVAILABLE
        f_avail["cache_hit_ratio"] = (
            AVAIL_INVALID if "cached_input_tokens" in invalid_fields
            else ("zero_input_denominator" if inp == 0 else AVAIL_NOT_RECORDED)
        )

    return UsageRecord(
        id=usage_id,
        step_id=step_id,
        raw_counters=dict(raw_counters),
        input_tokens=inp,
        cached_input_tokens=cached,
        uncached_input_tokens=uncached,
        output_tokens=out,
        reasoning_tokens=reason,
        non_reasoning_output_tokens=non_reason_out,
        processed_tokens=processed,
        cache_hit_ratio=cache_ratio,
        reasoning_in_output=reasoning_in_output,
        provenance=provenance,
        reconciliation_status=reconciliation_status,
        field_provenance=f_prov,
        field_availability=f_avail,
        valid=len(invalid_fields) == 0,
        invalid_fields=invalid_fields,
        validation_warnings=warnings,
    )


@dataclass
class ToolCallRecord:
    id: str
    turn_id: str
    step_id: str | None
    order: int
    source_call_id: str | None
    original_name: str
    display_name: str
    category: str
    target_preview: str
    args_content_id: str | None
    timestamp: float | None
    duration_ms: float | None
    status: str  # 'completed' | 'error' | 'not_recorded'
    association_kind: str  # 'recorded' | 'associated' | 'orphan' | 'ambiguous'
    provenance: str = PROVENANCE_RECORDED


@dataclass
class ToolResultRecord:
    id: str
    turn_id: str
    call_id: str | None
    order: int
    source_call_id: str | None
    content_id: str | None
    preview: str
    byte_length: int | None
    char_length: int | None
    exit_code: int | None
    exit_code_provenance: str
    is_error: bool | None
    error_preview: str | None
    timestamp: float | None
    duration_ms: float | None
    duration_provenance: str
    association_kind: str  # 'recorded_call_id' | 'ordered_fallback' | 'unmatched' | 'ambiguous'


@dataclass
class ModelStepRecord:
    id: str
    turn_id: str
    session_id: str
    provider_id: str
    project_id: str
    order: int
    source_response_id: str | None
    model_id: str
    raw_model: str
    timestamp: float
    context_window: int | None
    duration_ms: float | None
    duration_provenance: str
    assistant_content_id: str | None
    usage: UsageRecord
    cost_usd: float | None
    input_cost_usd: float | None
    cache_cost_usd: float | None
    output_cost_usd: float | None
    saved_usd: float | None
    cost_status: str  # 'priced' | 'unpriced_unknown_model' | 'unpriced_incomplete_usage'
    pricing_trace: dict[str, Any] = field(default_factory=dict)
    tool_call_ids: list[str] = field(default_factory=list)
    is_stale: bool = False


@dataclass
class TurnRecord:
    id: str
    legacy_id: str
    provider_id: str
    source_id: str
    session_id: str
    legacy_session_id: str
    project_id: str
    project_name: str
    order: int
    origin: str  # 'user' | 'subagent' | 'unknown'
    prompt_preview: str
    prompt_content_id: str | None
    prompt_availability: str
    started_at: float
    completed_at: float | None
    elapsed_ms: float | None
    elapsed_provenance: str
    first_token_ms: float | None
    first_token_provenance: str
    status: str  # 'completed' | 'aborted' | 'incomplete' | 'not_recorded'
    effort: str | None
    context_window: int | None
    primary_model: str
    models: list[str] = field(default_factory=list)
    step_ids: list[str] = field(default_factory=list)
    tool_call_ids: list[str] = field(default_factory=list)
    orphan_call_ids: list[str] = field(default_factory=list)
    tool_result_ids: list[str] = field(default_factory=list)
    unmatched_result_ids: list[str] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    is_stale: bool = False


@dataclass
class SessionRecord:
    id: str
    legacy_id: str
    provider_id: str
    source_id: str
    project_id: str
    project_name: str
    parent_session_id: str | None
    parent_link_provenance: str
    origin: str
    title: str
    started_at: float
    last_activity_at: float
    models: list[str] = field(default_factory=list)
    turn_ids: list[str] = field(default_factory=list)
    status: str = "completed"
    is_stale: bool = False
    project_assigned_locally: bool = False


@dataclass
class ProjectRecord:
    id: str
    display_name: str
    normalized_workspace_key: str | None
    is_unknown: bool
    provider_ids: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    provenance: str = PROVENANCE_RECORDED


@dataclass
class QuotaSnapshotRecord:
    id: str
    provider_id: str
    source_id: str
    observed_at: float
    limit_id: str
    slot: str
    plan: str | None
    used_percent: float
    window_minutes: int | None
    resets_at: float | None
    account_scope: str = "unknown_local"


@dataclass
class SourceRecord:
    id: str
    provider_id: str
    private_locator: str
    generation: str
    status: str  # 'ok' | 'stale' | 'unreadable' | 'partial' | 'unsupported_schema' | 'locked'
    last_scan_at: float
    last_success_at: float | None
    last_success_generation: str | None
    is_stale: bool = False
    invalid_records: int = 0
    pending_partial_lines: int = 0
    ambiguous_events: int = 0
    schema_fingerprint: str | None = None
    diagnostics: list[str] = field(default_factory=list)
