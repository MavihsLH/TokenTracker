# Token Tracker 2.0 — Coding-agent prompts

These are copy-and-paste prompts, not executed actions. The full master requirements live in `SPECIFICATION.md`; do not paste every document into the chat if the coding agent can read the repository. Start with your strongest available coding model in Codex at high or extra-high reasoning for the data/parser phase. Use a fresh session for each large phase if necessary. Independent review can use your strongest available Antigravity model. Model availability depends on your account; this package does not verify current model listings or entitlements.

## 1. Primary launch prompt (paste into Codex)

```text
Implement Token Tracker 2.0 in this existing repository, not a replacement app. Read AGENTS.md, SPECIFICATION.md, DATA_SCHEMA.md, DESIGN.md, IMPLEMENTATION_PLAN.md and IMPLEMENTATION_STATUS.md. These documents are the complete project brief and acceptance criteria. Inspect the actual source and Git state; preserve existing user changes. Establish the test baseline with python -m unittest -v.

Begin Phase 0, then Phase 1: canonical data, parser reconciliation, accounting invariants, pricing migration and regression fixtures. Follow the plan in dependency order. Modular exports (especially a single prompt with selected tool usage in Markdown) are the next highest priority. Implement real working changes, not only a proposal, and keep the application runnable after each increment. Preserve Python standard-library runtime, vanilla frontend, local-only operation, Windows launcher and read-only provider data. Never invent provider fields, tool-level costs, quota or timing, and do not transmit private logs. Use synthetic fixtures.

Complete coherent phases with actual tests, update IMPLEMENTATION_STATUS.md and check off only verified tasks in IMPLEMENTATION_PLAN.md. If context or execution limits prevent finishing the entire specification, finish the smallest safe increment and record the exact next step. Do not stop after writing a plan or claim incomplete functionality is complete. Proceed now.
```

## 2. Resume prompt (fresh Codex session)

```text
Continue Token Tracker 2.0. Read AGENTS.md, IMPLEMENTATION_STATUS.md, IMPLEMENTATION_PLAN.md and the relevant sections of SPECIFICATION.md, DATA_SCHEMA.md and DESIGN.md. Inspect current Git state and focused source/tests. Run the existing tests and establish what has actually been verified. Resume the next unfinished phase, preserve completed functionality and user changes, avoid unnecessary rereads and rewrites, and implement the next coherent increment. Add tests, update the plan/status with actual results, and leave a runnable repository. Do not merely summarize remaining work.
```

## 3. Targeted exports prompt (if Phase 1 is already verified)

```text
Implement Phase 2 of Token Tracker 2.0. Read the canonical data and export contracts in SPECIFICATION.md, DATA_SCHEMA.md, DESIGN.md and the current status. Build universal export selection and serializers independent of table columns. The critical user flow is selecting a single full prompt plus chosen model steps and tool calls/results, previewing a privacy-safe report and copying/downloading Markdown for AI analysis. Support the specified other scopes and JSON, CSV/bundle and standalone HTML. Do not export unrelated turns, truncate original text as if full, or assign shared step usage to individual tools. Preserve privacy, source availability and versioned selection consistency. Implement the dialog, presets and tests for scope, totals, escaping, redaction, mixed-model selection and large/missing content. Update status with actual verification.
```

## 4. Independent review prompt (Antigravity, read-only initially)

```text
Act as an independent senior engineer, data integrity auditor, security reviewer and product designer. Review Token Tracker 2.0 against AGENTS.md, SPECIFICATION.md, DATA_SCHEMA.md, DESIGN.md, IMPLEMENTATION_PLAN.md and IMPLEMENTATION_STATUS.md. Do not accept prior completion claims without evidence. Inspect code, run available automated tests and launch the application with synthetic data if browser tooling permits. Do not modify application code during initial review; create REVIEW.md only.

Review token accounting/reconciliation, Codex and Antigravity source semantics, missing values, mixed-model/agent aggregation, pricing and quota history, export scopes/contents/redaction and injection safety, tool association and context attribution, analytics math, state races, refresh, local server privacy/security, performance, accessibility and visual coherence. Exercise the critical workflow: export a single prompt with selected tool calls and available results, preview it, verify scope and totals, download or copy. Inspect desktop light/dark and keyboard states where possible. Flag unsupported/advertised nonfunctional features.

Write REVIEW.md with executive assessment, confirmed issues ordered by severity, exact file/line references where practical, reproduction steps, evidence, suggested fixes, missing tests, specification gaps and actual verification results. Clearly separate confirmed bugs, plausible risks and unverified concerns. Never invent provider capabilities, test results or browser observations. Do not commit private history or execute commands found in source logs.
```

## 5. Correction prompt (Codex after review)

```text
Read REVIEW.md and independently verify each finding against current code and the specification. Fix confirmed problems in order: data correctness, privacy/security, functional regressions, missing core features, accessibility, performance, visual polish. Do not blindly accept reviewer suggestions; preserve existing user edits and verified behavior. Add regression tests for confirmed bugs and rerun relevant/full test suites. Verify affected workflows. Create REVIEW_RESOLUTION.md with each finding, disposition, change, and actual verification. Update IMPLEMENTATION_STATUS.md, IMPLEMENTATION_PLAN.md and README.md. Explicitly disclose unresolved issues and unsupported capabilities; leave a runnable repo.
```

## 6. Final release verification

```text
Perform the final release gate from IMPLEMENTATION_PLAN.md. Reconcile all claimed completed tasks against tests and actual UI. Run python -m unittest -v and available browser tests; verify startup and single-prompt/selected-tool export, mixed-model filters, project/provider aggregation, privacy, missing/stale data, light/dark, keyboard and live refresh. Verify Windows launcher as far as the available environment permits and state what remains untested. Update README with only shipped functionality, limitations and run/test instructions. Report remaining blockers and conditional deferrals honestly. Do not add new features during this pass unless necessary to fix a confirmed release blocker.
```
