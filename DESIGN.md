# Token Tracker 2.0 — Interface and interaction design

Status: design target, not implemented. Inspiration: the clarity of Screen Time, the density of Activity Monitor and the investigative flow of Instruments. Do not imitate proprietary branding or recreate macOS window chrome on Windows. Preserve the existing application's lightweight browser delivery.

## 1. Product experience

The product has two rhythms: a quichttp://127.0.0.1:8001/k daily check and a deeper investigation of a particular coding task. The first screen should answer “what happened?” in seconds; the inspector should answer “how?” without losing the user's position. A user unfamiliar with tokens must understand cost, cache and context without leaving the relevant screen. Experts should have exact values, provenance and raw evidence one interaction away.

Design principles: clarity before decoration; hierarchy before cards; measured values before judgment; one primary action per context; stable layout during live updates; progressive disclosure rather than hidden essentials. Never use gradients, hero marketing, glass panels, rainbow palettes, excessive radius or shadow, generic AI slogans, arbitrary productivity scores or decorative badges. Use concise product copy and informative empty states.

## 2. Desktop shell and layout

At 1366×768 and 1920×1080 use a compact left sidebar (~208–232px) with Token Tracker identity and five destinations: Overview, Activity, Analytics, Insights, Settings. Main header contains title, global provider (All providers/Codex/Antigravity), project and date controls, refresh/pause state and an optional contextual primary action. A subtle status line shows last successful refresh, source coverage and stale/partial counts; diagnostics opens details. Quota observations are provider-scoped regardless of activity filters; label that explicitly.

Main content uses flexible columns, generous but economical margins (24px desktop, 16px compact). At wide widths, Activity is list + persistent inspector (roughly 55/45 or resizable, no rigid minimum causing page overflow). Keep list scroll, sort, filters, selection and inspector state on navigation/refresh. At narrower widths, inspector opens as an accessible panel/dialog, sidebar becomes compact or a menu, filters wrap. Test 768px and 390px too; horizontal scroll only in genuinely wide tables, not the entire page. Support browser zoom 200% with usable controls. Avoid layout jump when switching sources or loading detail.

## 3. Visual system

Suggested CSS tokens; refine based on actual contrast testing, reusing existing `style.css` where sensible. Do not hardcode duplicate values in each component.

| Token | Light | Dark |
|---|---|---|
| `--bg` | #F5F5F7 | #111214 |
| `--surface` | #FFFFFF | #1D1E22 |
| `--surface-subtle` | #F1F2F4 | #282A30 |
| `--border` | #DCDDE2 | #373940 |
| `--text` | #17181B | #F3F4F7 |
| `--muted` | #5E616A | #ADB0BA |
| `--accent` | #0066CC | #69AEFF |
| `--focus` | #0066CC | #80B9FF |
| `--success` | #176D42 | #70D9A3 |
| `--warning` | #805400 | #F1C073 |
| `--danger` | #B42318 | #FF9B93 |

Use a separate consistent semantic chart palette: cached input blue, uncached input violet, non-reasoning output teal, reasoning amber. Use matching text legend and pattern or explicit labels for accessibility; colors alone must not convey status. Avoid red for ordinary high usage. Pricing charts use input/cache/output categories, not a fourth reasoning-cost category when included in output.

Type: system UI stack `system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`; `ui-monospace, Consolas, monospace` for command/JSON only. No external fonts. Main title 26–30px/1.2 semibold, section title 17–20px, body 14px/1.5, tables 13–14px, secondary labels 12–13px, big numbers 28–34px. Use tabular numbers and right-alignment in numeric columns; exact number available through an accessible detail, not hover alone. Keep labels sentence case. Spacing 4, 8, 12, 16, 20, 24, 32px; radii 6px controls, 10–12px panels, pill only for segmented controls or concise statuses. Border-first surfaces, subtle shadows only for overlays. Motion 120–180ms for state transitions; reduced-motion disables animation and smooth scroll. Light/dark/system modes with persisted explicit override and contrast check.

## 4. Navigation and page contracts

### Overview

Header “Overview”, contextual date and filters. Four compact primary metrics: processed tokens, prompts (distinct turns), API equivalent, context reuse. Relevant provider quota meters below or alongside (not duplicated into a generic combined quota). Activity chart (tokens/cost; prompts/day/month; clear current scope and chart cap), token breakdown, recent activity list, one or two evidence-driven insights. No extra card for every statistic. Under cost display “At configured API rates · not actual charges.” Under cache show numerator/denominator meaning. Data warning adjacent to affected metric. Chart legend and click-through to filtered activity. Unknown costs visually marked rather than zero bars.

### Activity

Toolbar: view selector (Prompts / Sessions / Steps / Tools), search, filter button, sort, selection, Export. Table defaults: prompt preview and timestamp, project/provider, model, processed tokens, steps/tools, cost and status. Detailed mode adds cached/uncached/output/reasoning columns as needed; allow sensible column toggles without affecting exports. Numeric sort stable with unknowns last. Search clearly states searchable fields; full-text where available. Keyboard row navigation and explicit open action; selectable rows with separate checkbox; shift range and select-all filtered (confirm large scopes). Selection toolbar shows count across pages, clear and export. Current view export includes all matching records, not just visible page. Mixed-model scope label prevents accidental whole-turn export.

Inspector header: prompt title/date, provider/project/session, status, Copy for AI analysis, Export, close/back. Full original prompt expandable with copy and source availability. Summary row: token total, cost, steps, calls, elapsed, cache, peak input occupancy. Tabs or sections: Execution, Context, Details. Timeline rows expandable into model, usage, input delta, cost, timing, linked tool calls and results. Use compact horizontal bars aligned to shared scale, labels at right, switch tokens/cost/context/timing. Context increase highlighted once with preceding associated events; unavailable data uses dash + explanation. Tool call drawer: name, target, raw args on demand, results, exit/status/timing, provenance, export/copy. Large content paginated or expandable, explicit truncation, no auto-fetching full raw output on every refresh. Render imported text literally; never execute HTML/commands.

### Analytics

Subnavigation Projects, Models, Providers, Tools, Context, Timing, Pricing, Quotas, Patterns, Compare. Each view has a clear question, one primary visualization, supporting table and drilldown. Projects: overall distribution, usage/time trend, compare model/provider and expensive prompts. Tools: count and categories, repeated targets, failure/size/time coverage, clickable linked events. Context: distribution and per-turn trace; cumulative processed vs largest request clearly distinct. Timing: duration distribution with sample size and first-token metrics only if recorded. Compare: selected prompts side-by-side; no winner badge; show absent fields. Pricing simulator: original and alternative cost, scenario controls, per-step tier calculation, fixed-workload assumptions. Quotas: latest observations, actual snapshot chart with gaps/reset boundaries, estimate only if sufficient comparable samples. Patterns: time and active days, period comparison; label date anchor. All analytics exportable with scope and coverage.

### Insights

Evidence-driven list grouped by “Worth reviewing”, “Context and caching”, “Data coverage” as useful. Each finding has plain-language title, exact evidence + sample count, explanation, suggested next action, View prompt/step, Copy instruction, limitations, dismiss. Avoid a parade of identical cards; combine duplicates and show when nothing notable is supported. No automatic external setting changes. Copy button reports actual clipboard success or fallback.

### Settings

Grouped form sections rather than dashboard cards: data sources and coverage; appearance/system preference and simple/detailed mode; local privacy and index; pricing and version/source; export presets; refresh and warnings; diagnostics and troubleshooting. Explain changes before destructive actions. Clear cache/index and delete annotations are separate; confirm user-data deletion; no delete-provider-log control. Settings persist locally. Show import locations privately; redacted previews in share reports.

## 5. Export dialog (primary workflow)

Desktop dialog approximately 640–760px with header “Export activity”; compact viewport becomes full-width panel. Order: scope > preset/format > content selection > privacy > preview. Footer pinned with selected record count, Back/Cancel, Preview, Copy/Download (only supported actions). When initiated in inspector default to that exact prompt/step/call; when initiated in table selection default to selected records. Format choices Markdown (human/AI), JSON (structured), CSV (spreadsheet/bundle), HTML (offline report). Include switches with short explanations. Show unavailable sections as disabled with reason or omit with explicit coverage. Redaction on for sharing presets; raw tool arguments/results and assistant text opt-in. Full Diagnostic has explicit review. Preview exact transformed text/summary, count, price basis, missing data and best-effort warning. Warn if source changed after preview; offer regenerate. No modal stacking; focus returns to origin. Persistent preferences never override explicit scope. Filenames use safe scope/date/provider, never prompt body.

## 6. Language and education

| Technical label | Inline explanation / suggested action |
|---|---|
| Processed tokens | How much text-like information the AI processed across requests; the same context can be counted again. |
| Cached input / context reuse | Previously processed input reused at the configured cached rate; keep related tasks together when helpful, not forever. |
| Uncached input | Input processed at the ordinary configured rate. |
| Output | Generated tokens, including reasoning when the provider counts it that way; not necessarily only visible reply text. |
| Reasoning | Recorded tokens spent on internal reasoning, not an accessible thought transcript. |
| Peak input context | Largest recorded individual input request; may be compared to that request's known context window. |
| Model step | One recorded model response/request cycle; a turn may include many steps. |
| Tool call | An operation such as reading a file or running tests; calls do not inherently have separate token bills. |
| API equivalent | Estimated cost at configured API rates, not your subscription bill. |
| Cache savings | Estimated difference versus pricing the same cached input as uncached. |
| Quota | Latest recorded subscription allowance use; not derived from token totals. |

Simple mode displays plain-language copy plus essential measures. Detailed adds exact counters, technical names, schema/coverage, pricing trace and evidence. Both use identical underlying data and filters. Glossary accessible from info controls, not required reading. Example diagram for a single request: system 2,000 + history 18,000 + files/results 24,000 + new prompt 100 = 44,100 input; example output 3,000 incl. reasoning 2,400; total 47,100. Mark example only. Actual logs may not expose these subcategories; never use illustrative counts as user metrics.

Microcopy: “Input grew by 24,000 tokens after three tool calls” not “these tools cost 24,000 tokens”; “Not recorded by this source”, “Estimate covers 8 of 10 steps”, “Last observed at …”, “No matching activity”, “This source is temporarily unreadable; showing last successful scan”. Avoid “AI wasted money”, “efficiency score”, or “you saved subscription quota”.

## 7. Components and states

Reusable semantic button, segmented control, select, popover, input, checkbox, table, metric, chart legend, empty state, inline notice, detail panel and dialog. Use existing SVG icon style or a small local icon set; accessible names on icon-only buttons. Main actions visible; destructive/rare options in menus. Loading keeps stable shell and previous valid data with timestamp; first scan uses concise status, not blank screen. Missing/partial/unpriced/stale/unsupported shown distinctly; use textual states, not red alone. Error message offers retry if possible. Large payload loading can be cancelled or retried. Live refresh should not reset scroll, search, focus, selection, export settings, dialog or inspector; data version changes update availability and highlight stale data.

Accessibility: native semantic landmarks, headings, forms, associated labels, `aria-pressed`/`aria-selected` as appropriate, visible focus ring, focus trap/restoration for modal, Escape close, keyboard-operable chart/table and text equivalents, 4.5:1 normal text contrast, 3:1 large text/UI state contrast, minimum practical pointer targets, reduced-motion and zoom. Do not rely on tooltips for essential information; hover and focus both reveal supplementary detail. Test keyboard-only export flow and narrow viewport.

## 8. Design validation

Before marking UI phase done, launch with synthetic rich and empty datasets. Inspect 1366×768 and 1920×1080, narrow layout and light/dark/system. Verify no browser console errors, accidental horizontal overflow, unreadable legend, hidden controls or misleading missing values. Test selecting one prompt, opening step/tool, exporting Markdown with selected content, switching model filter, preserving selection on refresh, copying instructions, and navigation back. Record actual browser/tool availability and test evidence in `IMPLEMENTATION_STATUS.md`; never claim screenshot review that did not occur.
