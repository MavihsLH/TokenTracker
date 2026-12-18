# Token Tracker 2.0 — Implementation status

Last updated: 2026-12-18. Living checkpoint of actual verified v2 implementation in the live repository. Update after every verified increment; do not mark items complete based solely on specification text.

## Current state

- Current phase: Phases 0–7 completed and verified; ready for Phase 8 independent read-only review (`REVIEW.md`). A local read-only MCP bridge is implemented and verified against synthetic loopback data.
- V2 implementation: backend (`schema.py`, `pricing.py`, `usage.py`, `antigravity.py`, `store.py`, `exports.py`, `analytics.py`, `app.py`) and modular frontend (`index.html`, `style.css`, `app.js`, `ui/*.js`) in place. The obsolete `dashboard.js` script and its asset route have been retired.
- MCP: `mcp_server.py` exposes read-only MCP tools over stdio and the running `127.0.0.1` v2 API. Source text is omitted unless explicitly requested; long content can be fetched in bounded sections.
- MCP setup: Settings can add/remove the Token Tracker entry for VS Code Copilot Global and Antigravity IDE/CLI user configs. Configured status reflects the file entry, not a live agent-host connection.
- Windows release: a PyInstaller one-file build and tag-triggered GitHub Actions release workflow are being prepared. The app's assets and bundled MCP mode are included so release builds don't require a separate Python install.

## Phase checkpoints

| Phase | Status | Evidence / next work |
|---|---|---|
| 0 Baseline | Completed & verified | 5/5 baseline unit tests passed; synthetic loopback server & security guards verified |
| 1 Data/parser/pricing foundation | Completed & verified | 13/13 unit tests (`test_tracker.py` + `test_phase1.py`); canonical entities, reconciliation, bounds, Decimal pricing, stale handling, `/api/v2/*` verified |
| 2 Modular exports | Completed & verified | `test_phase2.py`, `test_server.py` (50 MiB pre-serialization export bounds), and Chrome table/prompt/step/tool export copy/download verified |
| 3 Profiler and tools | Completed & verified | `analytics.py` tools rollups, `/api/v2/turns/<id>` profiler, lazy large payloads, Chrome step/tool inspection verified |
| 4 Shell and education | Completed & verified | ES modules, 5/5 Node tests, Chrome light/dark WCAG AA contrast, reduced motion, responsive widths, empty roots, keyboard export & focus restore verified |
| 5 Analytics and insights | Completed & verified | 9 deterministic rules, thresholds, dismiss/restore, Antigravity project recovery/assignment, subagent set-union, period comparison verified |
| 6 Advanced features | Completed & verified | compare, simulator (manual tier rejection), quota projection/staleness, search scopes, annotations persistence, project merge, weekly/monthly reports verified |
| 7 Hardening/conditional features | Completed & verified | 29 Python tests, 5 Node tests, 4 Chrome smoke/contrast tests, synthetic benchmark, pre-serialization 50 MiB export bounds, conditional deferrals documented |
| 8 Review and resolution | Not started | Independent reviewer creates `REVIEW.md` per `AGENT_PROMPTS.md` §4 |

## Baseline verification

The eleven source files in the uploaded snapshot were extracted to a temporary directory and the following command was run against that extracted copy:

```text
python -m unittest -v
```

Result: 5 tests passed; no failures or errors. Test cases:

- `test_cache_refresh_and_deletion`
- `test_codex_mirrors_and_parallel_calls`
- `test_cumulative_delta_reset_and_incomplete_line`
- `test_model_split_and_partial_cost`
- `test_read_only_antigravity`

This validates only the included synthetic fixtures. The live Windows checkout, real provider history, rendered UI, current pricing and undocumented provider mappings were not verified. The coding agent must rerun tests and establish its own baseline in the actual repository.

## Original v1 baseline gaps (resolved in v2)

| Area | Original v1 limitation | V2 resolution |
|---|---|---|
| Export | `dashboard.js` exported displayed table columns; 500-char prompt / 320-char target caps | Canonical `exports.py` with 4 formats, full-text retrieval, redaction preview, 50 MiB bounds |
| Tool evidence | Codex kept preview only; Antigravity loaded prompt payloads only | Codex full args/results/exit codes/durations with lazy fetch; Antigravity unsupported fields explicit |
| Reconciliation | Codex used a single `recorded` flag plus cumulative fallback | Two-pass prefix-matching reconciler handling delayed/multi mirrors, resets, duplicates |
| Accounting | Clamped fresh calculation and defaulted missing fields to zero | `schema.py` `build_validated_usage()` preserves raw/invalid values and null vs zero |
| Projects | Codex used cwd basename; Antigravity project missing | Lexical path normalization, Antigravity metadata/ACP recovery + local session assignment, `project:unknown` kept separate |
| Quotas | Latest slot snapshot only | Timestamped snapshot history, reset-cycle segmentation, staleness & conservative projection |
| Pricing | Array rates and hardcoded tier/date rules | Versioned `Decimal` `PriceCatalog`, local overrides/aliases, step-level calculation traces |
| Refresh | Changed unreadable files retained old rows silently | Explicit `is_stale` / stale last-successful state with version invalidation |
| Search | 500-char preview search | Full-text prompt/reply/tool search with raw tool results opt-in (default off) |
| UI | Single monolithic `dashboard.js` | Retired `dashboard.js`; refactored into `app.js` + `ui/*.js` ES modules with Chrome/Node test coverage |

## Decisions established by the brief

Preserve existing runtime and local architecture; no React/FastAPI/Electron rewrite. Use canonical provider-aware data and one accounting path. Markdown AI-analysis export is the highest product priority after correctness. Unknowns remain unknown; no exact per-tool attribution without source evidence. Prefer deterministic insights. Version legacy prices before changing them. Source logs are immutable. Keep provider-specific capabilities explicit; optional features are conditional on evidence and benefit.

## Next action

Run Phase 8 independent read-only review (`AGENT_PROMPTS.md` §4) to produce `REVIEW.md`, then verify and resolve any confirmed findings in `REVIEW_RESOLUTION.md`.

## Windows preview release

- Release type: `v2.0.0-preview.1`, targeted at Windows x64; executable is self-contained and keeps a console open while serving the loopback dashboard.
- Release build: `.github/workflows/release.yml` builds on `v*` tags and attaches `TokenTracker-windows-x64.exe`.
- Frozen MCP support: the executable can be relaunched with `--mcp-server` for the optional local stdio bridge; the app opens its browser on a no-argument launch.
- Local verification: `python -m unittest -v` passed 44 tests; `node --test tests\test_frontend.mjs` passed 5 tests; PyInstaller 6.22.3 built the one-file executable (10,817,722 bytes); synthetic-root loopback UI/API smoke and frozen MCP initialize smoke passed.
- Published at https://github.com/MavihsLH/TokenTracker/releases/tag/v2.0.0-preview.1. GitHub Actions run 50258735921 succeeded and attached `TokenTracker-windows-x64.exe` (10,754,069 bytes; SHA-256 `b055768e4bce654914735a632696b686aedc46af314d9e39c936d9a9e2dc7c9a`).
- Phase 8 independent review remains pending; this release is intentionally marked preview.

## Work log — append after each session

Use this structure; remove no prior evidence unless correcting it explicitly.

### 2026-12-16 — Phase 0 / Baseline verification and module architecture

- Agent/model (optional): Gemini 4 Carbon (High)
- Completed and verified:
  - Verified live workspace file inventory (19 files; no `.git` directory; Python 3.13.12 and Node v24.15.0 available).
  - Ran `python -m unittest -v`: 5 tests passed in 0.062s (`test_cache_refresh_and_deletion`, `test_codex_mirrors_and_parallel_calls`, `test_cumulative_delta_reset_and_incomplete_line`, `test_model_split_and_partial_cost`, `test_read_only_antigravity`).
  - Launched `ThreadingHTTPServer(('127.0.0.1', 0), Handler)` against isolated temporary synthetic Codex and Antigravity roots (never reading personal `~/.codex` or `~/.gemini` histories); verified `Host` header 403 guard, `X-Tracker: local` 403 guard, CSP headers, asset allowlist (`/pricing.json` -> 404), versioned polling (`?v=`), detail fetch (`?id=`), and provider switch (`/api/codex` and `/api/antigravity`).
  - Mapped baseline limitations and chosen incremental module boundaries: `schema.py`, `pricing.py`, `usage.py`, `antigravity.py`, `store.py`, `exports.py`, `analytics.py`, `app.py`, plus modular ES frontend files under `/ui/` in Phase 4.
- Files modified: `IMPLEMENTATION_PLAN.md`, `IMPLEMENTATION_STATUS.md`
- Decisions and rationale:
  - Keep existing v1 `/api/codex`, `/api/antigravity`, `Index`, and helper functions backward-compatible while layering canonical v2 entities and `/api/v2/*` contracts underneath.
  - Never inspect personal provider logs; all testing and UI verification will use temporary synthetic directories.
  - Keep user settings/annotations in a separate configurable local data directory, never mutating `pricing.json` or provider logs.
- Commands run and actual test results:
  - `python -m unittest -v` -> `Ran 5 tests in 0.062s — OK`
  - Synthetic server smoke test -> `BASELINE_SERVER_VERIFIED_OK`
- Browser/Windows verification (or not performed and why): Programmatic HTTP loopback verification performed in Phase 0; full Chrome browser verification scheduled with UI phases.
- Known limitations, failed tests or blocked features: Workspace is not a Git repo (`git diff` unavailable; file integrity tracked explicitly). Antigravity workspace/quota/tool-result/timing fields lack verified source mappings and will remain explicitly `unsupported` / `not_recorded`.
- Remaining tasks and precise next action: Proceed immediately to Phase 1 (`schema.py`, `pricing.py`, Codex two-pass reconciliation, Antigravity multi-field bounded protobuf decoder, `store.py` aggregation & stale-source tracking, `/api/v2/*` minimal endpoints, and Phase 1 regression tests).

### 2026-12-16 — Phase 1 / Canonical data, parser reconciliation, Decimal pricing, and repository API

- Agent/model (optional): Gemini 4 Carbon (High)
- Completed and verified:
  - Implemented `schema.py`: canonical entities (`TurnRecord`, `ModelStepRecord`, `UsageRecord`, `ToolCallRecord`, `ToolResultRecord`, `ContentRecord`, `ProjectRecord`, `SessionRecord`, `QuotaSnapshotRecord`, `SourceRecord`), deterministic SHA-256 IDs without leaking paths, lexical workspace normalization keeping same-basename workspaces separate and `project:unknown` distinct, tool categorization, and `build_validated_usage()` enforcing relational invariants (`cached <= input`, `reasoning <= output`) without silent clamping or defaulting missing fields to zero.
  - Implemented `pricing.py`: `Decimal`-backed `PriceCatalog` migrating `pricing.json` (`legacy-1.0-migrated`), preserving GPT `> 272000` long-context tier multipliers (`2x/2x/1.5x`), Gemini 3.8 Flash `2027-01-01T00:00:00Z` (`1798761600`) rate doubling, explicit Gemini `-` segment variant resolution without false GPT prefix matching, local user overrides, calculation trace, and `simulate_steps()` workload repricing groundwork.
  - Upgraded `usage.py`: two-pass Codex JSONL event stream & prefix-matching cumulative reconciler handling delayed mirrors, multiple explicit records per snapshot, snapshot-before-explicit ordering, equal-but-distinct usage, conflicting duplicate `response_id` diagnostics, mirrored user prompts, parallel tool calls + out-of-order `call_id` tool result matching, structured exit code/duration extraction, orphan calls/unmatched results, assistant replies, and strict exclusion of hidden `reasoning` summary/encrypted text. Retained 100% backward-compatible `codex()`, `prompt()`, `add_step()`, `summarize()`, and `call_label()`.
  - Upgraded `antigravity.py`: bounded 64-bit `varint` and multi-field `decode_proto` preserving repeated tool calls (`md[4]`) and repeated prompt parts (`payload[19]`), read-only snapshot transaction (`?mode=ro` + `PRAGMA query_only=ON`), schema/column diagnostics (`unsupported_schema`, `locked`), and explicit `not_recorded` (`None`) when `field 9` reasoning is absent on the wire.
  - Implemented `store.py` & `app.py`: unified `Repository`, `SelectionQuery` (`matching_steps` vs `whole_turn`), `aggregate_canonical()`, stale last-successful source retention when files become unreadable, duplicate stem & legacy `.pb` tracking, `LocalStateStore`, `Origin`-guarded POST mutations, and `/api/v2/{summary,turns,turns/<id>,content/<id>,diagnostics,quotas,refresh,index/rebuild}`.
  - Added `test_phase1.py` (8 comprehensive test cases) alongside untouched `test_tracker.py` (5 baseline test cases).
- Files modified: `schema.py` (new), `pricing.py` (new), `usage.py`, `antigravity.py`, `store.py` (new), `app.py`, `test_phase1.py` (new), `IMPLEMENTATION_PLAN.md`, `IMPLEMENTATION_STATUS.md`
- Decisions and rationale:
  - In Codex JSON, missing/null `cached_input_tokens` or `reasoning_output_tokens` stay `None` (`not_recorded`). In Antigravity proto3 `md[9]`, absent `field 9` stays `None` (`not_recorded`) while `field 5` (cached) defaults to proto3 `0` with `derived` provenance only when uncached input (`field 2`/`4`) is recorded on `md[9]`, preserving accurate total input and pricing for uncached Antigravity turns.
  - Legacy `Index` in `app.py` now delegates directly to `Repository` so v1 and v2 share one single accounting and caching implementation.
- Commands run and actual test results:
  - `python -m unittest -v` -> `Ran 13 tests in 0.825s — OK`
- Browser/Windows verification (or not performed and why): Programmatic loopback HTTP verification executed in `test_v2_http_endpoints_and_origin_security`; visual browser testing follows with UI phases.
- Known limitations, failed tests or blocked features: None in Phase 1.
- Remaining tasks and precise next action: Proceed to Phase 2 (`exports.py` universal export engine, redaction & preview, Markdown/JSON/CSV-ZIP/HTML serializers, `/api/v2/export/preview` & `/api/v2/export/download`, and `test_phase2.py`).


### 2026-12-16 — Phases 2 (dialog) through 6 / Analytics, profiler, insights, advanced features, modular UI

- Agent/model (optional): Gemini 4 Carbon (High), checkpoint recorded on resume by Claude Opus 5.5
- Completed and verified:
  - `analytics.py`: linear-interpolation quantiles with sample counts/denominators; tools analytics (categories, original names, exact repeated targets excluding 320-char truncated previews, errors, durations, result sizes, orphans/unmatched); full analytics (projects, sessions, models, efforts, providers, context occupancy buckets/spikes, timing, aborted/subagent rates, active hours, DST-safe local buckets, preceding equivalent period); 9 deterministic insight rules with configurable thresholds, fingerprints, dismissal; `compare_turns` (no winner); `run_cost_simulator` (per-step repricing, cache scenarios, rejects aggregate manual input on tiered models unless `single_request`); `build_periodic_report` via export engine.
  - `app.py`: added `/api/v2/{sessions,steps,tools,analytics,analytics/tools,insights,settings}` GET and `/api/v2/{reports/preview,reports/download,compare,simulate,annotations,settings}` POST (Origin-guarded); allowlisted `app.js` and `ui/*.js`.
  - Frontend rewrite: `index.html` (sidebar shell, global provider/project/date filters, live/refresh, status strip, dialogs), `style.css` (DESIGN.md tokens, light/dark/system, responsive breakpoints, reduced motion), `app.js` (lifecycle, AbortController + sequence race guards, 10 s polling), `ui/state.js`, `ui/format.js` (escaping, null≠0 formatters, glossary + illustrative token flow), `ui/charts.js`, `ui/export_dialog.js`, `ui/views.js` (Overview, Activity + split inspector, 10 Analytics tabs, Insights, Settings).
  - `test_analytics_and_advanced.py` (4 tests) and `test_frontend.mjs` (4 Node tests, incl. rendering every view against a live synthetic server and reconciling summary totals with export preview totals).
- Files modified: `analytics.py` (new), `app.py`, `index.html`, `style.css`, `app.js` (new), `ui/` (new), `test_analytics_and_advanced.py` (new), `test_frontend.mjs` (new), `IMPLEMENTATION_PLAN.md`, `IMPLEMENTATION_STATUS.md`.
- Commands run and actual test results (re-run on resume 2026-12-16 05:58):
  - `python -m unittest` -> `Ran 21 tests — OK`
  - `node --test test_frontend.mjs` -> `pass 4, fail 0`
  - `node --check` on all JS modules -> OK
- Browser/Windows verification: **not performed.** Browser subagent failed: Chrome remote debugging not enabled (`DevToolsActivePort` missing). Visual layout, contrast, keyboard focus and click-through flows remain unverified. Synthetic launcher kept at `<appDataDir>/brain/<conversation>/scratch/run_synthetic_server.py` (port 8791).
- Known limitations: `Token Tracker.cmd` checks for `<title>Token Tracker</title>` — still present in new `index.html`. README not yet updated for v2. No performance benchmark yet. Saved-preset name prompt uses `window.prompt` (functional but basic).
- Remaining tasks and precise next action:
  1. Phase 7: synthetic large-history benchmark (scan/resolve/export timings); security regression tests (path traversal on `/api/v2/content/`, oversized POST 413, bad Origin, asset allowlist); document conditional deferrals (persistent SQLite index, tray/notifications, extra adapters).
  2. Update README for shipped v2 features, limitations, privacy, test commands.
  3. When Chrome remote debugging is available: run the browser checklist (1366×768, 1920×1080, 390px, light/dark, keyboard export flow) and close the Phase 4 gate.
  4. Phase 8 independent review (`AGENT_PROMPTS.md` §4).

### 2026-12-16 - Resume, Phase 4 browser checks and Phase 7 hardening

- Baseline passed 21 Python and 4 Node tests. No Git metadata. Backed up edited sources outside the workspace before changes. Used only synthetic provider fixtures and isolated settings.
- Fixed an HTTP disconnect on deeply nested JSON (now 400). Added loopback, Host, tracker header, Origin, CSP, asset, traversal, oversized and invalid request tests. Traversal was already rejected.
- Chrome reproduced page widths of 1702 at 1366 and 1474 at 390 with decades of monthly buckets. Kept scrolling inside the chart, restored usable bar widths and corrected Monthly labeling. Missing cache counts and accessible bar labels no longer report zero.
- Final checks passed: `python -m unittest -v` (24 in 1.784s), `node --test test_frontend.mjs` (5), `node --check` for app.js and all UI modules, and `python browser_smoke.py` (1). Headless installed Chrome launched through Playwright with a fresh profile. Inspected screenshots at 1366x768 light, 1920x1080 dark and 390x844 light. Checked Overview widths and nonzero bar size in both themes at those sizes and 768x900. Tested an empty date window, selection across refresh, keyboard export, simulated clipboard, downloaded Markdown scope isolation, Escape and focus restoration, step/tool expansion, model filtering and return to Overview. No console or page errors during smoke.
- `python benchmark.py` single Windows run, seconds for first scan / unchanged / resolve / JSON export including selection. 50 turns in one file took 0.006 / 0.001 / <0.001 / 0.003. 5,000 turns in 100 files took 0.272 / 0.003 / 0.028 / 0.284 (20,766,699 output bytes). Short synthetic prompts only. No peak memory measurements. Defer a persistent index given these timings and the privacy cost of another copy. Defer notifications and tray integration to avoid background processes and OS-specific dependencies without established need. No additional provider formats verified.
- Files changed: app.py, style.css, ui/charts.js, ui/views.js, test_frontend.mjs, test_server.py, browser_smoke.py, benchmark.py, README.md, IMPLEMENTATION_PLAN.md, IMPLEMENTATION_STATUS.md.
- Still open: full export generation remains memory-bound despite preview truncation. Complete security and accessibility review, empty provider roots in Chrome, native clipboard and launcher validation. Reviewed the Windows script without opening a personal instance. Phase 8 independent review has not run. Git status, diff and diff --check cannot run normally in this folder.

### 2026-12-16 - Workspace cleanup

- Moved the unused `dashboard.js`, generated `repomix-output.md` and 13 cached Python files out of the project to a temporary recovery folder. Removed the old asset route from `app.py`. Added `.gitignore` for generated files and local settings. Kept the legacy API, tests, development tools and review documents.
- Passed `python -m unittest -v` (24), `python browser_smoke.py` (1) and `node --test test_frontend.mjs` (5) with bytecode writing disabled. No Git metadata, so whitespace checks use the pre-cleanup copies. Phase 7 audit tasks remain as listed above.

### 2026-12-16 - Development file layout

- Moved all five Python test modules and the frontend test into `tests/`. Moved the benchmark and browser smoke check into `tools/`. Added package markers for discovery and module execution, adjusted frontend paths and browser fixture imports, and updated `README.md`. Runtime files and launcher are unchanged.
- Verified from the root with bytecode writing disabled. `python -m unittest -v` passed 24 tests, `node --test tests/test_frontend.mjs` passed 5 and `python -m tools.browser_smoke` passed 1. `python -m tools.benchmark` completed with 50 and 5,000 turns. Ordinary Git checks remain unavailable, so use the pre-move copies for comparison. Phase 7 audit remains next.

### 2026-12-16 — Phase 7 interface revision

- Reproduced clipped Settings text in Chrome. Reworked typography, sidebar, header, Overview metrics, charts, quota and empty states, Activity and inspector, Analytics navigation, grouped Insights, Settings and export preview. Long form selections use a wrapping label with a native picker. Advanced settings and export sections expand on demand. Fixed the hidden dismissed count after reproducing it in a failing test.
- Changed `index.html`, `icon.svg`, `style.css`, `app.js`, `ui/{views,charts,format,state,export_dialog}.js`, `analytics.py`, `tests/test_analytics_and_advanced.py`, `tests/test_frontend.mjs`, `tools/browser_smoke.py`, `README.md` and this log.
- Passed `python -m unittest -v` (24), `node --test tests/test_frontend.mjs` (5), `node --check` on app.js and five UI modules, and `python -m tools.browser_smoke` (2). Chrome exercised selection, refresh, model filtering, prompt/step/tool inspection, keyboard preview, Markdown download and focus return, copying with a simulated clipboard, dismiss/restore, theme and detail switches, expanded settings, and a long project name.
- Inspected synthetic Chrome screenshots in light and dark, including 1366×768, 1366×900, 1920×1080 and 390×844. Checked all five views at 768×900 and 683×384 as well, all ten Analytics sections at 390px, Settings down to 320px, and startup with empty roots. Wide tables and long chart histories scroll internally. The 683px check models the available width at 200% zoom on a 1366px display.
- Next verification includes native browser zoom and clipboard, screen reader and full contrast review, launcher validation and remaining Phase 7 security and resource checks. Phase 8 independent review remains open. No Git metadata in this workspace. Used snapshot comparisons and direct whitespace checks.

### 2026-12-16 — Antigravity project recovery

- Confirmed the conversation ID join and ACP working directory fallback using read-only metadata. Existing and new sessions can use a single recorded local workspace. Missing or ambiguous workspaces remain unknown. Refresh picks up metadata changes independently of conversation changes.
- Added local bulk assignment and restore in Activity → Sessions, an assignment shortcut in Analytics → Projects and a model chart when the filtered set has no known project. Automatic refresh defers while sessions are selected. Filters, drill-down and exports use the effective project.
- Changed `antigravity.py`, `store.py`, `schema.py`, `analytics.py`, `exports.py`, `app.py`, `app.js`, `ui/views.js`, `style.css`, `tests/test_phase2.py`, `tools/browser_smoke.py`, `README.md`, `DATA_SCHEMA.md` and this log.
- Passed `python -m unittest -v` (27), `node --test tests/test_frontend.mjs` (5), `node --check` on both changed JS files and `python -m tools.browser_smoke` (3). Synthetic fixtures covered WAL updates, conflicts, persisted overrides, restore and project exports. Inspected synthetic light and dark Chrome views and checked widths of 390, 768, 1366 and 1920 pixels. Used pre-change snapshots for whitespace checks because the workspace lacks Git metadata.
- Real-data verification covered metadata only. A workspace reflects the recorded conversation context and may need manual correction for work spanning projects. The remaining Phase 7 verification and Phase 8 review above are still open.

### 2026-12-16 — Sidebar and tab logo

- Adapted the runner and brackets from `Design/Logo/logo.svg` in `icon.svg`, sized the sidebar image in `index.html` and added image decoding coverage in `tools/browser_smoke.py`. The original artwork is unchanged.
- Passed 27 Python tests, 5 frontend tests and 3 synthetic Chrome smoke tests. Inspected the sidebar and a 16px preview at 1366×768 under Light, Dark and both System preferences. Git metadata is absent, so `git diff --check` could not run.
- Phase 7 audit and Phase 8 review remain open.


### 2026-12-16 — Phase 7 completion: export bounds, POST 403 drain, concurrency tests, WCAG AA contrast & reduced motion

- Agent/model (optional): Gemini 4 Neon (High)
- Completed and verified:
  - Added `MAX_EXPORT_BYTES` (50 MiB) and pre-serialization `estimate_export_bytes()` in `exports.py` plus post-serialization size guard; wired HTTP `413` handling into `/api/v2/export/{preview,download}` and `/api/v2/reports/{preview,download}` in `app.py` and surfaced `413` messages cleanly in `ui/export_dialog.js`.
  - Added `_drain_small_body(limit=4096)` in `app.py`'s `do_POST()` before returning `403`/`404`, fixing the transient Windows `ConnectionAbortedError: [WinError 10053]` TCP RST race on rejected POST requests without draining oversized payloads.
  - Extended `tests/test_server.py` with pre-serialization 413 export-bound verification (`prepare_export_model` not called when over limit), lazy 260 KiB tool-output retrieval, `Content-Disposition` CRLF/header-injection safety, retired asset `404` checks, 15× repeated rejected-POST stability, and 6-worker concurrent refresh/query tests.
  - Extended `tools/browser_smoke.py` with live Chrome WCAG 2.1 AA text contrast audit (`>= 4.5:1` normal / `>= 3.0:1` large) across Overview, Activity + Prompt Inspector, Insights, and Settings in both Light and Dark themes (0 failures), `prefers-reduced-motion: reduce` verification, empty-provider-roots startup check, provider-switch round-trip, and single-step (`single_step`) + single-tool (`single_tool`) export dialog checks.
  - Verified `python -B app.py --help`, `Token Tracker.cmd` title probe compatibility (`<title>Token Tracker</title>`), zero trailing whitespace across modified files, and updated `README.md`, `IMPLEMENTATION_PLAN.md`, and `IMPLEMENTATION_STATUS.md`.
- Files modified: `exports.py`, `app.py`, `ui/export_dialog.js`, `tests/test_server.py`, `tools/browser_smoke.py`, `README.md`, `IMPLEMENTATION_PLAN.md`, `IMPLEMENTATION_STATUS.md`.
- Commands run and actual test results:
  - `python -B -m unittest -v` -> `Ran 29 tests in 2.333s — OK`
  - `node --test tests/test_frontend.mjs` -> `5 passed, 0 failed`
  - `node --check ui/export_dialog.js` -> `OK`
  - `python -B -m tools.browser_smoke` -> `Ran 4 tests in 9.685s — OK`
  - `python -B app.py --help` -> `OK`; launcher title probe & trailing whitespace check -> `0 issues`
- Browser/Windows verification: Playwright + installed Chrome verified contrast, reduced motion, empty roots, provider switching, step/tool export dialogs, selection preservation, and responsive layouts. Native OS screen reader, real non-simulated system clipboard, and double-clicking `Token Tracker.cmd` against personal logs remain manual user-environment checks (personal logs untouched).
- Remaining tasks and precise next action: Proceed to Phase 8 independent read-only review (`AGENT_PROMPTS.md` §4 -> `REVIEW.md`).


### 2026-12-16 — Phase 7 completion: export bounds, POST 403 drain, concurrency tests, WCAG AA contrast & reduced motion

- Agent/model (optional): Gemini 4 Neon (High)
- Completed and verified:
  - Added `MAX_EXPORT_BYTES` (50 MiB) and pre-serialization `estimate_export_bytes()` in `exports.py` plus post-serialization size guard; wired HTTP `413` handling into `/api/v2/export/{preview,download}` and `/api/v2/reports/{preview,download}` in `app.py` and surfaced `413` messages cleanly in `ui/export_dialog.js`.
  - Added `_drain_small_body(limit=4096)` in `app.py`'s `do_POST()` before returning `403`/`404`, fixing the transient Windows `ConnectionAbortedError: [WinError 10053]` TCP RST race on rejected POST requests without draining oversized payloads.
  - Extended `tests/test_server.py` with pre-serialization 413 export-bound verification (`prepare_export_model` not called when over limit), lazy 260 KiB tool-output retrieval, `Content-Disposition` CRLF/header-injection safety, retired asset `404` checks, 15× repeated rejected-POST stability, and 6-worker concurrent refresh/query tests.
  - Extended `tools/browser_smoke.py` with live Chrome WCAG 2.1 AA text contrast audit (`>= 4.5:1` normal / `>= 3.0:1` large) across Overview, Activity + Prompt Inspector, Insights, and Settings in both Light and Dark themes (0 failures), `prefers-reduced-motion: reduce` verification, empty-provider-roots startup check, provider-switch round-trip, and single-step (`single_step`) + single-tool (`single_tool`) export dialog checks.
  - Verified `python -B app.py --help`, `Token Tracker.cmd` title probe compatibility (`<title>Token Tracker</title>`), zero trailing whitespace across modified files, and updated `README.md`, `IMPLEMENTATION_PLAN.md`, and `IMPLEMENTATION_STATUS.md`.
- Files modified: `exports.py`, `app.py`, `ui/export_dialog.js`, `tests/test_server.py`, `tools/browser_smoke.py`, `README.md`, `IMPLEMENTATION_PLAN.md`, `IMPLEMENTATION_STATUS.md`.
- Commands run and actual test results:
  - `python -B -m unittest -v` -> `Ran 29 tests in 2.333s — OK`
  - `node --test tests/test_frontend.mjs` -> `5 passed, 0 failed`
  - `node --check ui/export_dialog.js` -> `OK`
  - `python -B -m tools.browser_smoke` -> `Ran 4 tests in 9.685s — OK`
  - `python -B app.py --help` -> `OK`; launcher title probe & trailing whitespace check -> `0 issues`
- Browser/Windows verification: Playwright + installed Chrome verified contrast, reduced motion, empty roots, provider switching, step/tool export dialogs, selection preservation, and responsive layouts. Native OS screen reader, real non-simulated system clipboard, and double-clicking `Token Tracker.cmd` against personal logs remain manual user-environment checks (personal logs untouched).
- Remaining tasks and precise next action: Proceed to Phase 8 independent read-only review (`AGENT_PROMPTS.md` §4 -> `REVIEW.md`).

## README refresh (2026-12-16)

- Updated README.md, added Design/Logo/logo-dark.svg and linked the screenshots and WebM recordings in Design/Showcase. Sampled both recordings and inspected light and dark screenshots.
- Working tree passed 29 Python tests, 5 frontend tests and 4 synthetic Chrome smoke tests. These counts include pending local export work. The published README keeps general memory guidance until that change lands.
- Next step is to publish the export limit with its implementation. Independent review remains pending.

### README follow-up

- Added kaomojis and an optional credit link to README.md. Checked the documentation diff. No runtime changes or test rerun for this edit. A standalone license is pending owner selection.

## Provider-switch race and responsiveness follow-up (2026-12-17)

- Reproduced stale Overview totals when a provider-filter summary was in flight as a Live/visibility poll returned `unchanged`. The version token was dataset-wide and did not identify the filter selection, so the poll invalidated the correct response.
- Made the unchanged-summary shortcut selection-aware. Filter changes now show a loading state for the active view and request only that view's data; non-Overview changes no longer also run a full summary/insights calculation. Overview summaries are reused only when their filter key matches.
- Verification: `python -m unittest -v` (29 passed), `node --test tests/test_frontend.mjs` (5 passed), `python -m tools.browser_smoke` (5 passed, including a deterministic delayed-provider/live-poll regression), and `git diff --check` (passed).
- Synthetic-only performance probe: for 5,000 turns, scan 0.311 s, selection 0.042 s, full analytics 0.284 s, insights 0.357 s. This excludes real provider data and browser rendering; no personal logs were opened.
- Files changed for this follow-up: `app.js`, `ui/state.js`, `tests/test_frontend.mjs`, `tools/browser_smoke.py`, and this status log.
- Remaining: verify switching latency against the user's local history and profile any remaining Overview summary/render cost. Phase 8 independent review remains pending.

## Local read-only MCP bridge (2026-12-17)

- Added `mcp_server.py`, a standard-library newline-delimited JSON-RPC MCP server for the running loopback API. It exposes read-only tools for summary, prompt search/details, bounded content retrieval, analytics, insights and diagnostics; it does not parse provider files independently.
- `get_prompt_execution` omits source text by default. `get_content` requires `include_content: true`, and limits each retrieval to 20,000 characters with offset support. API content retrieval remains full-content by default for existing UI callers.
- `TrackerAPI` rejects non-loopback URLs, disables proxy use, applies time/response bounds and reports a clear error if the app is not running. Tool results are bounded and untrusted imported content is identified as evidence.
- Updated README setup guidance and MCP configuration example; no MCP client configuration was added to this checkout.
- Verification: `python -m unittest -v` (34 passed), `node --test tests/test_frontend.mjs` (5 passed), `python -m tools.browser_smoke` (5 passed), `git diff --check` passed. Pylance found no diagnostics in `mcp_server.py` or `tests/test_mcp_server.py`; syntax check passed.
- Files changed for this increment: `mcp_server.py`, `tests/test_mcp_server.py`, `app.py`, `store.py`, `README.md`, `IMPLEMENTATION_PLAN.md`, and this status file.
- Remaining: verify tool discovery and calls using the user's VS Code Copilot MCP setup; it requires the app running and a local stdio server entry pointing to this checkout. Phase 8 independent read-only review remains pending.

## MCP host connection controls (2026-12-17)

- Added **Settings → Agent connections** controls for VS Code Copilot Global and Antigravity IDE/CLI. Connect writes the managed entry with this app's Python executable, MCP script path, and actual loopback port; disconnect removes only that entry.
- Host config editing is bounded and atomic. Existing unrelated fields/servers are preserved; conflicting names, malformed files, oversized files and symlink targets are not overwritten. Settings status returns only each connection state and config path, not other server entries or their credentials.
- Config targets follow the documented user paths: `%COPILOT_HOME%\mcp-config.json` (or `~\.copilot\mcp-config.json`) and `~\.gemini\config\mcp_config.json`. The separate Antigravity App may use a different file selected via its **Copy Config File Path** action; this toggle targets IDE/CLI.
- A configured entry starts on demand and may require the host's MCP reload/restart. The dashboard cannot determine whether an agent host is currently running the server.
- Verification: `python -m unittest -v` (42 passed), `node --test tests/test_frontend.mjs` (5 passed), `python -m tools.browser_smoke` (5 passed, including both connect/disconnect buttons), and `git diff --check` passed. Pylance reported no diagnostics in `mcp_config.py` or `tests/test_mcp_config.py`.
- Files changed for this increment: `mcp_config.py`, `app.py`, `app.js`, `ui/views.js`, `tests/test_mcp_config.py`, `tests/test_server.py`, `tests/test_frontend.mjs`, `tests/test_mcp_server.py`, `tools/browser_smoke.py`, `README.md`, `IMPLEMENTATION_PLAN.md`, and this status file.
- Remaining: verify actual discovery in the user's VS Code Copilot and Antigravity IDE/CLI installations; no external host config was modified during testing. Phase 8 independent review remains pending.
