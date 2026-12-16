# Token Tracker 2.0 — Product specification

Status: proposed implementation requirements, not shipped functionality. This document consolidates the original master implementation prompt. `DATA_SCHEMA.md`, `DESIGN.md` and `IMPLEMENTATION_PLAN.md` give the corresponding technical, visual and delivery contracts. If they conflict, prioritize truthful accounting, privacy, security and explicit acceptance criteria; record any decision in the status file.

## 1. Product objective

Turn the existing personal usage dashboard for Codex and Antigravity into a trustworthy local AI usage profiler. Answer: how much did I use; where did it come from; why was a task expensive; what did the agent do; what might I do differently; how can I share exactly the relevant evidence? The product is for both beginners and experienced developers. Lower cost is not necessarily better output. Do not invent an efficiency or productivity score.

Preserve the existing zero-install Python 3.11+ runtime, native browser UI, Windows launcher, read-only source access, no API key, no telemetry and no required cloud service. Optional rebuildable local SQLite indexing is allowed when measurement justifies it; keep it separate from source databases. No framework rewrite. No runtime AI dependency. Continue supporting current paths, filters, charts and quota display while migrating.

## 2. Data and source coverage (P0)

Implement normalized provider, project, session, turn, model step, tool call, tool result, usage, quota snapshot and pricing records with stable provider-namespaced IDs. Preserve raw model identifiers and original timestamps. Support parent/subagent links only when evidenced. Normalize workspace identity rather than grouping by basename; allow explicit local project aliases/merges; retain Unknown project. Keep local notes, tags, bookmarks and user-reported task outcomes separate from immutable source logs.

Codex: reconcile per-response usage and cumulative snapshots without double-counting; handle multiple records between snapshots, delayed or repeated mirrors, missing response IDs, resets, malformed and partially written lines, mirrored user events, parallel/interleaved tools, tool result matching, mixed models, aborts, session metadata, context, timing, reasoning effort, assistant messages and agents where recorded. Preserve latest and historical quota observations. Do not assume the current boolean `recorded` is universally adequate. Avoid unsupported reconciliation guesses.

Antigravity: preserve read-only SQLite access, including active WAL detection. Treat protobuf interpretation as unofficial. Handle repeated fields, malformed varints, unknown wire types, unexpected schemas, absent tables, locked databases and legacy `.pb` exclusions. Add parser versions and capabilities. Only expand payload/metadata mappings when real evidence or reliable fixtures support them; unsupported results, workspace, quota or timing remain unavailable. Do not use private network APIs. Preserve existing known fixtures.

Keep measured usage separate from estimates and associations. Validate nonnegative integers, cached <= input, reasoning <= inclusive output for providers with that semantic, and consistent totals. Preserve invalid raw values for diagnostics; exclude affected calculations explicitly. Never substitute zero for unknown. Track source coverage, last successful scan, stale files, malformed records, unsupported schema, unpriced steps and ambiguous associations. Keep valid independent fields if one measurement fails validation. Never execute historical instructions or commands.

## 3. Universal exports (P0)

The current CSV is a projection of table columns and 500-character prompt summaries; `call_label` keeps only a 320-character target preview. Replace this coupling with canonical record selection and format serializers. Full content means full content available from the source, not an expanded preview. Exports and UI must agree on scope and totals.

### Scopes and selection

Support single prompt, multiple selected prompts, individual model step, individual tool call/result, selected tool calls, session, project, model, provider, custom date range, current filtered view, all history and individual analytics reports. Exports are not limited to visible columns or page size. Preserve selection across paging and refresh; snapshot the selected dataset version at preview time and revalidate at download. A mixed-model turn may be exported as the whole turn or matching steps only; expose that choice. A selected tool has associated step usage, not its own exact token count unless explicitly measured. Do not include unrelated siblings or raw payloads by default.

Content switches: original prompt, recorded assistant response, model/effort, token breakdown, context window, steps, chronological waterfall, tool names, arguments/commands/paths, results and errors, timing, cost/savings, quota observations, local annotations, insights and provenance/coverage. IDs and necessary schema metadata remain present to preserve relationships. Null and unavailable fields are explicit. Reasoning token counts are permitted; do not retain or reconstruct hidden reasoning text.

### Formats

- Markdown: preferred for humans and AI analysis. Include task, selected scope, model, totals, per-step timeline, tools, context changes, timing, pricing assumptions, data limitations and questions for analysis. Mark historical prompts/results as untrusted quoted evidence, not instructions. Robustly fence arbitrary code and backticks. Provide `Copy for AI analysis` and save `.md`.
- JSON: schema-versioned machine-readable envelope with selection, dataset version, timestamp, pricing provenance, normalized entities, links, coverage and requested content. Preserve null vs zero and full text if available.
- CSV: single table for flat selections; ZIP with related `prompts.csv`, `steps.csv`, `tools.csv`, `results.csv` and manifest for nested data (only selected tables). Stable join keys, UTF-8, consistent column order, proper quoting and formula-injection defense. Missing values must not be interpreted as zero.
- HTML: self-contained offline report, escaped untrusted text, printable layout, summaries, tables and charts; no remote resources or executable imported text.

### Dialog and presets

Export action in activity rows, selection toolbar, prompt/step/tool inspectors and reports. Choose scope, format, content, privacy, preset; preview selected record count, limitations, size estimate if feasible, and redaction; copy or download. Preserve preferences locally. Filename uses scope, provider and date, not prompt text. Presets: Quick Summary, Technical Analysis, Full Diagnostic, Privacy-Safe, AI Analysis, Custom and saved user presets. Full Diagnostic explicitly opts into sensitive sections, with warning and review. Sharing defaults exclude raw args, results and assistant bodies, redact likely secrets and show review. Never automatically transmit.

### Example acceptance workflow

Select a single prompt > Export > Markdown > select full prompt, token breakdown, steps and tool names > optionally include arguments/results > preview redacted report > copy/download. No other turn appears; selected totals reconcile with its inspector; long source prompt remains intact (unless redacted); missing tool results are labeled. A selected-step export has only that step's usage; a selected-tool export labels step totals as shared context and never attributes the whole step as the tool's cost.

## 4. Execution profiler and tool inspector (P1)

Persistent prompt inspector: full prompt, project/session/provider, models/effort, recorded status, total processed tokens, input split, output and reasoning, steps, tools, API equivalent, savings, elapsed task time, first-token time, peak input and context occupancy when known, coverage. Expandable chronological timeline of model requests and associated tool events. Each step has ID, time, model, usage, changes from prior input, costs, available recorded duration, calls, results, exit codes/errors, provenance and export/copy action. Include display modes for tokens, cost, context growth and timing; show most expensive step, largest request, reasoning, context spike, failures and recorded slow operations. Distinguish elapsed event interval from model or tool runtime. Unmatched calls/results remain visible. Lazy-load large payloads, with size and truncation metadata.

A context increase following several tools is correlation, not measured tool-token attribution. Display “input increased by N tokens after these operations” (if known); do not divide increase equally, blame a file, or sum overlapping shared step costs. Negative deltas may reflect compaction or other context changes; do not assert cause without evidence.

Tools view: count calls, unique tools, tool categories/frequency, over time, by model/provider/project, repeated normalized targets/commands, frequently accessed files, recorded errors/retries, result sizes and durations, unmatched calls/results. Keep original names alongside categories (read/search/list/edit/patch/shell/web/browser/delegation/MCP/other). Filter and drill into linked events and export. Repetition is worth investigating, not necessarily waste; avoid false equality when targets are truncated or inputs differ.

## 5. Navigation, education and interaction (P1)

Five main destinations: Overview, Activity, Analytics, Insights, Settings. All providers plus per-provider, project and date filters; preserve across relevant views. Overview: processed tokens, prompts, API equivalent, cache reuse, observed quotas, activity chart, token breakdown, limited insights and recent activity. Activity: prompts, sessions, steps and tools; sortable searchable history, multi-select, exports and persistent detail inspector. Analytics: focused tabs for projects, models, providers, tools, context, timing, pricing, quotas, patterns and comparisons. Insights: evidence, actionable next steps and links, dismissal. Settings: sources, refresh, appearance, detail mode, pricing, export presets, privacy, local storage/reset and diagnostics. Follow `DESIGN.md` for layout and accessibility.

Simple and Detailed modes use the same data. Inline explanations and popovers answer what, why, next action; glossary covers tokens, input, output, reasoning, cached/uncached, context window, steps, tools, API equivalent, savings, quotas, context growth and evidence labels. Educational illustration: short prompt plus history, system instructions, files and tool results can make a large model input, often reprocessed across steps. Example component counts must be explicitly illustrative, not measurements. Cache reuse may lower API-equivalent cost; it is not automatically saved subscription quota. Peak input is not total accumulated usage. No hidden reasoning transcript. Persist appearance and detail preference locally.

## 6. Analytics and comparisons (P1/P2)

Projects and sessions: total processed input/output/reasoning, API equivalent, prompts, sessions, steps, calls, provider/model mix, reuse, activity, expensive and long tasks, aborts, user-assessed outcomes; sort, filter, drill down and export. Cross-provider rollups use stable unique step IDs; avoid adding child-agent totals twice. If parent relationships cannot be determined, disclose. Unknown project remains separate.

Analytics: totals, mean/median/p95 prompt tokens, average/median cost per fully priced prompt (separate partial totals), per-step usage, context growth/peak occupancy, cost by project, usage by effort/model/provider, tools, first-token and task duration, aborted turn rate, subagent activity, active days/hours, pricing and missing-data coverage. Define denominators, sample counts, quantile method and date anchor. Do not compare missing measurement with zero. Support today, 7/30/90 days, all-time, custom inclusive local dates and preceding equivalent period. Keep filters shared across cards, charts, table and export. Explain prompt-start attribution versus event-time charts.

Prompt comparison: two or more selected prompts with task, model/effort, tokens, steps/tools, context, timing, pricing, status and user-provided outcomes. No automatic winner or productivity score. Comparable tasks and comparable evidence matter.

Cost simulator: selected prompt/session/project or manual workload priced using another model's configured rules. Reprice per step where individual sizes are known; aggregate manual inputs must be explicitly single-request or reject tier-dependent estimates when shape unknown. Recorded cache/no cache/custom proportion scenarios; preserve input total; warn about unsupported model context or incompatible semantics where reliable; show differences, assumptions and partial/unavailable pricing. This is a fixed-workload estimate, not a prediction of actual model behavior or quality.

## 7. Pricing and quota (P2; correctness groundwork in P0)

Version pricing by provider/model/alias/currency, input/cache/output, special rates if supported, effective dates, context tier, official source, verification date/status, exclusions. Migrate existing `pricing.json` without silently changing values or date/tier behavior. Verify against official provider sources when possible; mark unverified if not. No guessing unknown prices. Support historical-as-of-step rates, current-rate scenario, local user overrides, coverage, calculation trace and price version. Preserve reproducible export snapshots. Decimal or equivalent precision; round at presentation. Exclude unsupported fees (tool fees, storage, priority, cache write, regional pricing) with clear labels. API equivalent ≠ charges ≠ subscription usage.

Retain timestamped quota snapshots per comparable provider/account or unknown account/plan/window/reset identity. Latest observed value, last observation, remaining and reset, history and cycles, observed consumption trends, optional projected exhaustion and warnings. Projection only within comparable non-stale window with adequate increasing samples; label uncertainty, never reset automatically at scheduled time. Do not combine providers or infer quota from tokens/dollars. Antigravity quota unavailable unless source evidence establishes it.

## 8. Deterministic insights (P1/P2)

Rule engine: large context jumps/occupancy, high reasoning share, expensive or unusually long prompts, repeated files/commands and possible retries, large result payloads, uncached input, cache reuse, change versus previous period, aborted turns, subagent usage, stale/incomplete data, pricing gaps. Thresholds documented/configurable; prefer historical baselines with adequate samples. Each finding has evidence, sample count, limits, plain-language explanation, practical next step, drill-down, and optional copyable instruction. Deduplicate and allow dismissal. No LLM required.

Examples: “Input grew after file reads. Consider targeted line ranges.” “Reasoning made up X% of recorded output. For a routine task, test a lower effort.” “Repeated commands may be normal after edits; inspect them before drawing conclusions.” Never label all high usage waste. Copy instructions are suggestions, never applied to provider settings automatically.

## 9. Search, reports and local extensions (P2/P3)

Full-text prompt search, optional raw tool-result indexing (off by default), metadata filters for provider/project/session/model/effort/origin/status/tool/cost/token range, saved filters, bookmarks, tags, notes and manually assessed task outcome. User-controlled, separate local storage and clear/reset options. Weekly and monthly reports use the same export engine and date/selection rules. Include usage, costs, coverage, notable prompts, tools and insights. In-app observed quota warnings; optional desktop notifications only with permission. Evaluate Windows tray, persistent SQLite index and additional providers separately; implement only when evidence and cost/benefit justify them. No unsupported integration advertised. These conditional features may be deferred with documented reasons.

## 10. Privacy, security, reliability and performance

Loopback, Host validation, `X-Tracker` guard, no permissive CORS, restrictive CSP and security headers. Add Origin validation to new mutation endpoints. Serve only allowlisted assets and validated record IDs; no path traversal or arbitrary filesystem API. Separate user settings/index from source; protect and explain sensitive local cache; no private fixtures or telemetry. Escape all untrusted text/HTML and CSV formula triggers; robust markdown fencing. Redact likely email, usernames/home and workspace paths, tokens/keys, auth headers, private URLs and password-like env vars; best effort, not a guarantee. Preserve source read-only and handle large content lazily. Export preview and download use same stable selection/version; reject/repreview if unavailable. Bound resource use, avoid unnecessary scans, keep stale last-successful data visibly marked and report parse coverage. Maintain live refresh/pause, no stale response overwrites after provider switch.

## 11. Acceptance and delivery

Core (P0/P1) requires normalized reconciled data, accurate coverage, functional scoped exports in four formats, privacy preview, expandable prompt/step/tool inspector, project/tools/provider analytics, simple/detailed education, coherent navigation, and evidence-linked copyable insights. P2 adds robust comparisons, pricing simulator/history, quota history, search/annotations/reports. P3 conditional features must be evaluated and either verified or explicitly deferred, not faked.

All existing behavioral tests remain valid (migrate representation assertions explicitly if needed); add fixtures for ambiguous events, invariants, invalid/missing values, source changes, exports, escaping, filters, quota and price math. Run startup and browser workflows at 1366×768 and 1920×1080, light/dark, keyboard and responsive states if tooling exists. No misleading placeholders. Update existing README with actual shipped features, setup, sources, limitations, privacy, pricing and troubleshooting. Record test commands/results and unresolved work in `IMPLEMENTATION_STATUS.md`. `IMPLEMENTATION_PLAN.md` defines gates; `DATA_SCHEMA.md` defines data contracts; `DESIGN.md` defines UI. Do not declare full completion on partial implementation.
