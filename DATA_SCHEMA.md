# Token Tracker 2.0 — Data contracts and accounting

Status: proposed v2 contract. Exact implementation names may change with an explicit migration note. This is not a description of an existing database. Prefer typed Python dataclasses or simple validated records; JSON for interchange. SQLite is optional; the same logical model works in memory.

## 1. Current implementation and migration

`usage.py` currently emits prompt dictionaries (`id`, `session`, `at`, `text`, `project`, `agent`, `steps`, `model`, `elapsed`, `window`, optional `effort`, `first`, `aborted`). Steps contain `at`, `model`, `calls`, `fresh`, `cached`, `output`, `reason`, `cost`, `saved`, `input_cost`, `cache_cost`. `summarize()` computes totals, model partitions and a 500-character text preview. `call_label()` returns `[name, preview]` with a 320-character target cap. `app.Index` scans changed files and retains a single latest quota snapshot per slot. `antigravity.py` loads only prompt payloads for step type 14 and usage metadata for type 15. Do not assume other payload fields are verified. Preserve compatibility with the current API during incremental migration or document and test synchronized frontend changes.

Migration mapping:

| Legacy field | Canonical field / meaning |
|---|---|
| `id`, `session` | provider-namespaced turn/session ID, preserve original legacy ID as alias if needed |
| `at` | recorded start/step timestamp, seconds since Unix epoch |
| `text` | prompt content; summary preview is not full text |
| `project` | friendly name, not workspace identity |
| `agent` | origin; unknown if absent |
| `fresh` | uncached input tokens |
| `cached` | cached input tokens |
| `output` | output total under documented provider semantics |
| `reason` | reasoning subset where supported |
| `calls` | linked tool events; old previews retained with coverage flag |
| `elapsed`, `first` | elapsed turn and first-token milliseconds |
| `window` | recorded context capacity, not inferred |
| `cost`, `saved` | estimated USD, not provider bill |
| `by_model` | derived step projection, not additional turns |

## 2. Identity and provenance

All primary keys are opaque, stable strings namespaced by provider. Prefer source IDs when stable; otherwise derive a deterministic ID from canonical source/session identity and stable event position/type. Do not hash prompt text alone: identical prompts can be distinct requests. Store deduplication evidence. A file offset is a locator, not necessarily a permanent identity. If a source is replaced, detect generation/version mismatch and reparse rather than reading wrong bytes. Do not expose private path strings in public/share-oriented IDs. No use of language-specific process-random hashes for persistence.

Every record has `id`, `provider_id`, source locator and parser version where applicable. Source locator may include internal source ID, generation/signature, event index/offset or SQLite row key. Keep paths private by default. Attach per-field provenance or group-level provenance with explicit exceptions:

- `recorded`: faithfully read from the source.
- `derived`: deterministic transform of recorded data; describe formula.
- `estimated`: assumptions or pricing involved; supply basis.
- `associated`: link inferred from event ordering, not proven identity or causation.
- `unavailable`: absent, unsupported, invalid or not retained; add reason code.

Useful availability states: `present`, `not_recorded`, `unsupported`, `invalid`, `truncated`, `redacted`, `not_requested`, `stale`, `source_changed`, `ambiguous`. Do not use a redacted string or preview as full content. Provenance and availability are separate; a recorded field can be stale. Numeric zero is valid only if recorded or derived from sufficiently complete information; JSON `null` represents unavailable. Use explicit booleans for coverage rather than defaulting unknown flags to false.

## 3. Logical entities

| Entity | Required keys and relations | Additional fields (nullable when unknown) |
|---|---|---|
| Provider | id, display_name | parser_version, capabilities, diagnostic counters, last scan |
| Source | id, provider_id, generation | path/private locator, status, scan time, last successful parse, schema fingerprint |
| Project | id, provider namespace or explicit alias mapping | display_name, normalized workspace key, repo identity, aliases, source evidence |
| Session | id, provider_id, source_session_id | project_id, parent_session_id, origin, title, started_at, last_activity_at, model IDs, status |
| Turn | id, session_id, order | project_id or event-time project override, prompt ref, origin, started_at, completed_at, elapsed_ms, first_token_ms, status, effort, context_window |
| ModelStep | id, turn_id, order | source_response_id, model_id, raw_model, timestamp, context_window, recorded timing, assistant content ref, usage_id, pricing trace |
| Usage | id, step_id | raw counters, normalized counters, semantic mapping, valid flags, source refs, reconciliation status |
| ToolCall | id, turn_id | step_id nullable, source_call_id, original_name, category, args_ref, target_preview, timestamp, duration_ms, status, association_kind |
| ToolResult | id, turn_id | call_id nullable, source_result_id, content_ref, byte length, exit_code, error, timestamp, duration_ms |
| Content | id, source locator or bounded local payload | MIME/type, full content if requested, preview, size, original length, completeness, truncation reason |
| QuotaSnapshot | id, provider_id, observed_at, slot/window identity | account scope (private/unknown), plan, used_percent, window_minutes, resets_at, source ref |
| PriceRecord | id, version, provider_id, model_id, currency | aliases, valid_from, valid_until, rates, tier rules, source URL, checked_at, verification state, exclusions |
| Annotation | id, turn_id, local revision | tags, bookmark, notes, manual outcome, updated_at |
| Insight | id, rule_id, version, selection fingerprint | evidence IDs, measured values/sample count, explanation, recommendation, copy instruction, limitations, dismissed state |

A turn may have zero steps; a step may have zero or many calls. A call may have zero or many results. Unmatched results and calls without a confidently linked step are retained and visibly flagged. Do not infer model costs for a standalone result. Agent parent links do not imply that usage has been billed twice. Count each canonical step once. Unknown projects are not equivalent to one real workspace. Explicit cross-provider aliases may merge projects for display and aggregation without changing source IDs.

### Example canonical JSON (synthetic)

```json
{
  "schema_version": "2.0",
  "turn": {"id": "codex:turn:demo", "session_id": "codex:session:demo", "started_at": 1797379200, "prompt": {"preview": "Fix the tests", "content_id": "content:p1", "availability": "present"}, "status": "completed", "manual_outcome": "not_assessed"},
  "steps": [{"id": "codex:step:demo:1", "turn_id": "codex:turn:demo", "order": 1, "model_id": "example-model", "usage": {"input_tokens": 1000, "cached_input_tokens": 800, "uncached_input_tokens": 200, "output_tokens": 100, "reasoning_tokens": 60, "reasoning_in_output": true, "provenance": "recorded"}, "cost": {"amount_usd": null, "status": "unpriced"}}],
  "tool_calls": [{"id": "codex:call:demo:1", "turn_id": "codex:turn:demo", "step_id": "codex:step:demo:1", "original_name": "read_file", "category": "file_read", "association_kind": "associated", "target_preview": "example.py", "arguments": null}],
  "tool_results": [],
  "coverage": {"steps": 1, "priced_steps": 0, "tool_results": "not_recorded"}
}
```

## 4. Accounting and aggregation

For compatible counters: `I = fresh + cached`, `processed = I + output_including_reasoning`, `non_reasoning_output = output - reasoning`, `cache_hit = cached / I`. A reasoning count is a subset when the provider specifies it; non-reasoning output is not necessarily visible prose (could include calls). For different provider semantics, normalize from raw using verified mappings, otherwise report only valid fields. If `I == 0`, cache ratio unavailable. If reasoning count unknown, do not make it zero or label all output visible. If cached > input or reasoning > inclusive output, mark affected fields invalid and preserve raw values; do not clamp silently.

Aggregate counts only from unique valid step IDs. Report known sum and coverage (e.g. 9 of 11 steps), not an unqualified total if any values unavailable. Keep distinct turn count from projected model memberships. Parent rollup is a set union of steps, not sum of parent aggregate and child aggregate. Independent sessions remain independent if linkage unavailable.

Peak input = max known `I` within scope. Peak input occupancy = max of each valid `I/window` pair, not ratio of unrelated maxima or sum of input. Label input occupancy, not guaranteed total context use; output headroom may be different. Adjacent request delta = `I_n - I_(n-1)` only within comparable chronological sequence; negative is not proof of compaction. A tool call count does not measure tokens. Timing: use source duration; derived elapsed interval must be labeled; do not subtract unspecified event timestamps and call it inference duration.

Date range uses local calendar boundaries `[start, end)` converted to UTC, including DST. Prompt-start anchored totals are distinct from step-time event totals; include basis in UI/export. Date comparisons use the preceding equivalent calendar interval; label partial current periods. Median and p95 use a documented consistent method (e.g. linear interpolation between sorted values); include sample count, and mark unavailable for no valid records. Rate denominators use only eligible records (duration available, fully priced prompt for cost mean, known status for aborted rate). Use ratio of sums for cache rate rather than unweighted average of prompt ratios.

## 5. Event reconciliation

Codex: parse events into ordered source records first, collect candidate usage observations and tool IDs, then reconcile. Prefer explicit response usage and stable IDs. Cumulative snapshots are baselines and fallback deltas, not independent bills when matched to explicit response records. Compare snapshot deltas with all explicit observations since comparable baseline; suppress mirrors only on evidence. Counter decreases/reset or unknown baselines require a supported last-usage fallback or an ambiguity flag. Identical usage values alone do not prove identity. Handle duplicate response IDs with conflicting payloads by diagnostic, not silent overwrite. Treat partial final JSONL record as pending/retryable; distinguish persistent malformed records. Associate tool output by source call ID; use ordered association only where defensible and label it. Retain events without usage. Test parallel/interleaved calls, delayed snapshots, no IDs, multiple records per snapshot and true repeated equal usage.

Antigravity: keep the currently tested field mapping unless evidence supports a change. Detect table/column/schema version and decode bounds; preserve repeated fields in a suitable representation, avoid last-wins loss where repetition matters. Unsupported field numbers/wires should not corrupt unrelated records. Read a consistent snapshot in read-only mode; do not write or migrate provider DB. Schema diagnostics distinguish unsupported `.pb`, locked DB, partial data and incompatible schema. Document how each discovered field is verified. No speculative reasoning/output mapping; check fixture and source evidence separately.

### Antigravity project attribution (v2)

Read-only metadata checks confirmed that the conversation database filename stem matches `trajectory_meta.cascade_id` and the summary's `conversation_id`. Read only `conversation_id` and `workspace_uris` from the `conversation_summaries` table in each installation's `conversation_summaries.db`. Join by exact ID across configured roots. Accept a JSON array containing one absolute local file URI, decode percent escapes, then use the shared workspace normalization and project identity functions. A matching ACP `.meta` file can supply an absolute `cwd` for its sibling conversation database when no summary workspace is available. Never open a path from these fields. Conflicts, unsupported values and unresolved IDs retain the unknown project. Refresh checks metadata independently of conversation file changes.

The `assign_sessions` settings action accepts 1–500 existing Antigravity session IDs and a named project ID, `new` with a name, or `auto` to clear overrides. Local state stores `session_projects[session_id] = {id, display_name}`. Apply overrides to whole sessions before resolving aliases. The session list and JSON export expose `project_assigned_locally`. Derived turns and steps use the effective project for filtering and aggregation. Keep provider records unchanged so restoring automatic matching uses current metadata.

## 6. Pricing

Price selection uses provider, canonical model, effective UTC interval `[from, until)`, step input size and explicit scenario. Version and retain price snapshot. Decimal rates USD per million; cost = `(fresh*r_input + cached*r_cache + inclusive_output*r_output)/1e6` when all required categories/rates available. Cache savings = `cached*(r_input-r_cache)/1e6` relative to same recorded input at uncached price under identical tier, not subscription savings. Special categories or cache writes require verified provider semantics; exclude otherwise. Report known priced subtotal, priced steps, total steps, full/partial/unpriced status. Never substitute unknown rates with zero. For fully known zero usage, distinguish genuine zero from no priced steps.

Legacy migration fixtures: existing GPT prefix rule for `gpt-6`, `gpt-5.6`, `gpt-5.5`, `gpt-5.4` above 272000 input (strictly greater) applies 2× input/cache and 1.5× output; existing Gemini 3.8 Flash code doubles all rates on/after 1798761600 UTC (2027-01-01). Treat these as legacy configured assumptions, not independently verified pricing. Preserve until evidence-based change is documented; test equality boundary and before/after date. Model alias mapping must be explicit/traceable and not prefix-match an unrelated model.

Quota snapshots: distinguish plan, slot, window duration and reset identity; avoid coalescing unknown accounts into confirmed one account. Never project across resets, plan changes, stale samples or unexplained decreases. Keep latest observed snapshot even after estimated reset, labeled stale. Show projected exhaustion only with adequate compatible observations and a positive observed rate; never claim exact quota formula.

## 7. API, selection and export envelope

Keep `GET /api/codex`, `/api/antigravity` and `id`/`v` query behavior until migration is coordinated. Suggested v2 contracts (not required literal routes): `GET /api/v2/summary`, `/turns`, `/turns/{id}`, `/steps/{id}`, `/tools/{id}`, `/content/{id}`, `/diagnostics`, `/analytics`; POST validated selection/preview/export endpoint for nested requests. Serve only known IDs, never arbitrary paths. Use same-origin checks, explicit `X-Tracker` and request bounds. Return structured errors and source version; no raw content in default summary. Pagination, stable tie-break sort and cancellation/version guards avoid mixed results.

One canonical selection object: dataset_version, provider IDs, project IDs, date interval and anchor, model IDs, origin/status/effort/tool constraints, query and query scope, selected IDs, selection kind and `model_scope` (`matching_steps` or `whole_turn`). Each scope resolves unique record IDs and parent references. Snapshot or revalidate version across preview/download; report a conflict rather than silently including newly arrived data. Scope totals for a tool export are associated step totals, not attributable cost. Filtered model totals must reconcile with its step projection.

Export envelope contains schema_version, generated_at, dataset_version, scope/filters, selected counts, included sections, pricing version/trace, coverage, redaction status, entities and necessary relation IDs. JSON numbers/null retain meaning; currency exact decimal strings acceptable if documented. CSV bundle includes manifest schema, column descriptions and explicit availability columns for nulls; formula-safe strings and UTF-8. Use stable sorting and deterministic fixtures. Content redaction applied before serialization and preview; preview and export use identical transformed records. Redact both structured and text forms, paths in metadata, and error excerpts. Never present automated redaction as guaranteed.

## 8. Storage and migrations

Keep provider files read-only. Prefer lazy content retrieval with validated source generation and bounded payloads. If copying data into a local index, document what is stored, retention, location, user delete/rebuild controls and that other local processes may access it. Local preferences/annotations survive index rebuild; index version migration is rebuildable and does not silently discard user-authored annotations. Preserve stable ID mappings or mark orphaned annotations. Do not commit data directories, exports or actual source logs. No network sync. Validate against synthetic fixtures before migrating.
