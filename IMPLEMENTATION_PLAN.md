# Token Tracker 2.0 — Delivery plan

Status: Phases 0–7 implemented and verified; Phase 8 independent review pending. Read `SPECIFICATION.md`, `DATA_SCHEMA.md` and `DESIGN.md` for acceptance contracts. Priorities: P0 correctness/privacy/exports; P1 profiler, approachable UI, core analytics and insights; P2 advanced analytics/settings/reports; P3 conditional enhancements. Deliver independently runnable increments. Use one primary editing agent; independent review is read-only initially.

## Phase 0 — Establish baseline

- [x] Inspect current Git state and actual file versions; preserve local edits.
- [x] Run `python -m unittest -v`; record command, runtime, counts, failures. The supplied Repomix snapshot passed five tests outside the user's repo; rerun locally.
- [x] Launch with synthetic test roots (not personal logs), verify loopback, API header guard, refresh, prompt details, current CSV and provider switch. Capture baseline behavior, not private data.
- [x] Map current APIs, accounting, filters, pricing, parser capability and open risks. Note provider capabilities that cannot be verified.
- [x] Choose smallest incremental module boundaries and update plan/status. Do not stop here.

Gate: reproducible baseline, no untracked private fixtures, current startup and tests documented.

## Phase 1 — Canonical data, parsing and pricing groundwork (P0)

- [x] Implement canonical records, stable provider IDs, project identity, provenance, availability and normalized usage; keep compatibility adapter for existing frontend as needed.
- [x] Reconcile Codex explicit usage/snapshots, duplicate users/responses, ambiguous reset/order/missing IDs and parallel tool calls. Match call/results by IDs where evidenced; retain orphan events; support full content and lazy payloads. Add fixture tests before modifying fragile cases.
- [x] Improve Antigravity decoder bounds, repeated fields, capability/schema diagnostics and read-only snapshot behavior. Extend metadata/payload parsing only with verified mappings; preserve existing test fixture.
- [x] Validate token invariants, missing and partial data. Do not default missing reason/cached counters to zero without provider evidence. Track rejected fields and ambiguous associations.
- [x] Centralize aggregation/selection, price engine, versioned legacy migration, and quota snapshot retention. Preserve legacy price behavior in migration fixtures pending independent verification. Use step-level pricing and provenance.
- [x] Distinguish stale last-successful source data from current; handle partial records and file changes, source generations, duplicate paths and WAL.
- [x] Add minimal query/version API and synthetic coverage fixtures. Keep old dashboard functional.

Gate: original tests pass or migrated assertions retain identical behavior; new reconciliation and invariants tests pass; per-step totals reconcile across model/session/project/provider; sources untouched. Unsupported data shown explicitly. Versioned contracts documented.

## Phase 2 — Universal exports (P0)

- [x] Canonical scope/selection resolver: prompt, multi-prompt, step, tool/result, session, project, model, provider, filtered view, dates, all history, reports. Explicit whole-turn vs matching-steps scope. Snapshot consistency across preview and download.
- [x] Content selection and privacy transformation independent of visible table columns; full content retrieval; redaction preview, warnings, omit sensitive raw details by default.
- [x] Markdown/AI Analysis, JSON envelope, CSV/related CSV ZIP, offline HTML serializers; stable IDs, manifest, UTF-8, safe escaping and formula protections.
- [x] Export dialog and presets, selected counts, size where practical, copy and download; export from prompt/step/tool inspector and tables; preserve selections and choices across refresh.
- [x] Test exact totals/content of every format/scope, long prompt, mixed-model scope, missing results, redaction, Unicode, injection, empty/large selection, changed dataset.

Gate: open a single prompt and export that full prompt with selected tool usage, without unrelated history. Preview and downloaded records agree. Per-tool export never assigns shared step cost as exact tool cost. No remote transfer. Existing CSV use case retained.

## Phase 3 — Execution profiler and Tools (P1)

- [x] Prompt inspector with complete available prompt, usage, cost, timing, context and coverage. Chronological model-step and tool timeline with tokens/cost/context/time modes.
- [x] Expandable tool inspector, arguments/results/errors/exit codes where recorded, availability and lazy retrieval; copy/export all relevant levels.
- [x] Context growth/peak, spike and most expensive step, reasoning and observed durations; correlated preceding operations explicitly distinguished from exact attribution.
- [x] Tools analytics: categories, counts, time series, targets, repeated commands, available errors/result sizes/durations and unmatched events, drill-down/filter/export.

Gate: synthetic multi-step/parallel fixture is inspectable; tool associations labeled; large payload not fetched on every overview refresh; unsupported Antigravity fields not invented.

## Phase 4 — App shell, state and education (P1)

- [x] Refactor `dashboard.js` into focused ES modules; update asset routing allowlist and CSP safely. Shared state, canonical filters, version guards, consistent components and formatters.
- [x] Navigation Overview/Activity/Analytics/Insights/Settings; global provider/project/date filters and All providers; persistent split-view inspector, search, multi-select and export entry points.
- [x] Light/dark/system design tokens and responsive layout; preserve existing useful charts and quotas; improve missing/partial/stale states. *(Implemented; Chrome light/dark WCAG AA contrast and responsive checks passed.)*
- [x] Simple/Detailed modes, inline what/why/action help, glossary and explicitly illustrative token-flow explanation.
- [x] Verify keyboard interactions and focus, reduced motion, charts, narrow widths, refresh/provider switching, no race between stale requests and selected detail.

Gate: desktop browser flows, 1366×768 and 1920×1080, light/dark and narrow layout verified when tools permit. No blank destinations or fake controls: expose only functioning views until later phases arrive. UI totals reconcile with exports.

## Phase 5 — Projects, analytics and actionable insights (P1)

- [x] Project/session/provider/model analytics, distinct prompt and step rollups, manual project aliases, supported parent/agent relationship handling.
- [x] Core analytics: usage, cost, cache, reasoning, context, tool and timing distributions, medians/p95, coverage, activity periods, comparison with preceding period; custom local dates.
- [x] Deterministic evidence-based insights, configurable thresholds, adequate sample size, links, copy instructions, dismissal and deduplication. Distinguish repeated operations from waste, low cost from success.
- [x] Analytics export and consistent filters/drilldowns; beginner-readable labels and technical coverage.

Gate: mixed-provider, mixed-model, subagent and missing-field fixtures reconcile; insight evidence corresponds to actual records and controls work. No automatic productivity scoring.

## Phase 6 — Advanced capabilities (P2)

- [x] Prompt comparison and fixed-workload model simulator with per-step tiers, historical/current prices, cache scenarios and coverage assumptions.
- [x] Pricing settings/overrides, source/effective dates, calculation trace, verified status; historical rates reproducible.
- [x] Quota history/latest observations/reset cycles, optional defensible projection and in-app warnings; stale/reset states. No inferred Antigravity quota.
- [x] Full-text search, optional raw-result scope (default off), saved filters, local annotations/bookmarks/tags/user outcome, user controls for local data.
- [x] Weekly/monthly deterministic reports through universal export engine; export presets and settings finalized.

Gate: scenario math, date boundaries, snapshot history, annotation persistence, comparisons and reports verified; absent provider fields do not produce invented numbers.

## Phase 7 — Conditional enhancements and quality hardening (P3)

- [x] Measure index/scan/query/export performance with synthetic small and large histories. Consider persistent rebuildable SQLite index only if useful, benchmark before/after and document storage/privacy. Separate settings and annotations from rebuildable cache.
- [x] Evaluate optional desktop notifications and tray integration; retain simple launcher and zero-install core. Do not introduce large dependencies just to meet a checkbox.
- [x] Evaluate additional adapters only with reliable source format evidence/fixtures. Defer unsupported integrations explicitly.
- [x] Security audit: loopback, Host/Origin, headers/CSP, traversal, arbitrary file access, CSRF/local requests, XSS/HTML/CSV/Markdown escaping, data exposure, export size bounds, untrusted source handling.
- [x] Accessibility, UI/performance regression, Windows path/launcher review, docs and diagnostics. Update existing README only after verified features.
- [x] Add a standard-library, read-only stdio MCP bridge to the running loopback API; keep source content opt-in and bounded.
- [x] Add Settings controls to manage the named MCP entry in VS Code Copilot Global and Antigravity user configurations without overwriting unrelated entries.

Gate: all feasible tests pass; performance limits, unsupported provider features and conditional deferrals documented. No advertised nonfunctional features. MCP verification uses synthetic data and does not replace a real Copilot client setup check.

## Phase 8 — Independent review and correction

- [ ] Independent reviewer reads specs and code, executes tests and browser workflows, creates `REVIEW.md` without editing app code. Use instructions in `AGENT_PROMPTS.md`.
- [ ] Primary agent verifies findings independently, fixes in severity order, adds regression tests and writes `REVIEW_RESOLUTION.md`.
- [ ] Final verification, actual results, limitations and startup instructions in status and README. Mark complete only when gates satisfied.

## Test matrix (minimum coverage)

| Area | Required representative cases |
|---|---|
| Codex | mirrored user and usage events, delayed and repeated snapshots, multiple explicit records, missing IDs, reset, equal-but-distinct usage, mixed models, agents, abort, orphan call/results, parallel calls, malformed/partial JSONL, archived duplicates |
| Antigravity | existing SQLite fixture, read-only before/after, repeated fields, malformed varints and lengths, unknown schema, missing table, lock/WAL, legacy files, unavailable field |
| Accounting | exact valid sums, invalid raw counters, null vs zero, reasoning subset, mixed-model projection, distinct prompts, agent union, unknown project, cache ratio, per-request peak, partial price |
| Pricing | legacy exact boundary, Jan 2027 effective date, unknown model, alias, rate versions, partial estimates, Decimal precision, scenario/cache math |
| Selection | all scopes, pagination, mixed-model whole/matching, filter parity, empty, stale selection, local date boundaries/DST, period comparison, search beyond 500 chars |
| Export | four formats, CSV bundle relations, long content, optional sections, null, Unicode/multiline, formula triggers, XSS/HTML escaping, markdown fences, redaction preview, exact totals, no unrelated records |
| Tools | ID association, ambiguous/orphan event, repeated target, missing error/duration, negative context change, shared step not exact per-tool cost |
| Insights/analytics | no data, low sample, median/p95, denominators, historical baseline, missing fields, drilldown consistency, quota reset/staleness |
| Local server | Host/header checks, same-origin mutations, allowlisted assets, invalid ID/path, bounded requests, no external network dependency, stale cache and version invalidation |
| UI | startup, provider switch, filters, sorting, paging, multiselect, inspector, export/copy/download, keyboard/focus, light/dark, responsive, live refresh/races, empty/error states |

## Handoff protocol

After each phase record completed tasks with evidence, open tasks/blockers, new or modified files, architectural decisions, test commands and actual output, UI verification, and exact next step. Avoid rereading the entire repo on restart: use status + relevant plan/spec sections, `git diff`, targeted code inspection and test baseline. If a gate fails, do not mark it done; leave a reproducible failure and resume point. Do not introduce unrelated changes while fixing review findings. Use optional fresh sessions for each phase; do not run two editing agents against the same working tree simultaneously.
