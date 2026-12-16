# Token Tracker

A local, read-only usage dashboard for Codex and Antigravity. Python 3.11 or newer is the only runtime requirement. No API key, package installation, external scripts or database setup is needed.

## Run

Double-click **Token Tracker.cmd** on Windows. It opens an existing instance on port 8765 or starts one. Leave the server terminal open. Press Ctrl+C there to stop it.

From a terminal in this folder, run `python app.py --open`. The default address is [127.0.0.1:8765](http://127.0.0.1:8765/). Use `--port 8766` if needed. Use `--codex-home PATH` or `--gemini-home PATH` to override the profile directories.

## Explore and export

- **Overview** shows usage, API-equivalent cost and recorded quota observations. Set the date range to **All time** to include older activity. Ranges longer than 60 days use monthly buckets. Scroll within a wide chart to see later dates.
- **Activity** lets you filter prompts by model, inspect steps and expand tool arguments and results. Tools issued together can share a model step. A change in the next input cannot establish the cost of one tool.
- **Analytics** shows usage by project, model, provider and more. On narrow screens, use the section picker above the results.
- **Analytics → Projects** shows a model breakdown when all filtered sessions have an unknown project. Choose **Assign Antigravity sessions** under **Unknown project** to review them. You can also correct a match in **Activity → Sessions**. Select one or more Antigravity sessions, choose an existing project or **New local project**, then choose **Apply to sessions**. This applies to whole sessions, including prompts outside the current filter. **Restore automatic matching** removes the local override.
- **Insights** groups findings by topic. Open a finding to see its sample size, limitations, suggested action and available prompt or step links. **Show dismissed** lets you restore a finding.
- **Settings** opens with appearance, detail level and search privacy. Expand a row for project names, insight thresholds, pricing, diagnostics or local data controls.
- Select a prompt in **Activity**, choose **Export**, then review the scope, **Included sections** and redaction preview. Choose Markdown, JSON, CSV (a ZIP for related tables) or HTML. Regenerate the preview if the dataset changes. Large exports are assembled in memory, even for preview. Narrow the date range or select fewer prompts if memory use is high.
- **Live** controls automatic refresh every ten seconds. Use **Refresh** to check for changes immediately. Check source diagnostics for missing or stale records.

## Sources and limits

Codex uses `$CODEX_HOME` or `~/.codex`, including JSONL files under sessions and archived_sessions. Per-response usage records take precedence over matching token_count snapshots. Older logs use changes in cumulative counts and the last reported usage at counter resets. Quotas are the latest locally recorded Codex readings across sessions, independent of filters. The server never treats elapsed reset time as proof of zero usage.

Antigravity reads SQLite conversations under `~/.gemini/{antigravity,antigravity-ide,antigravity-cli,antigravity-acp}/conversations` in read-only mode. Duplicate filenames use the latest copy. Legacy .pb conversations and remote quota balances are excluded. The protobuf field layout is unofficial and may change. Some prompts, commands or model names may be unavailable. See the [Antigravity parser field notes](https://docs.rs/tokmesh-core/latest/tokmesh_core/sessions/antigravity_cli/index.html).

For existing and new Antigravity conversations, Token Tracker checks the workspace recorded in `conversation_summaries.db` or the matching ACP `.meta` file. Missing or ambiguous matches stay under **Unknown project**. Changes to project assignments are saved only in Token Tracker's local settings. They affect project filters and exports without changing the recorded usage.

## Estimates

The bundled legacy snapshot in `pricing.json` is unverified and may differ from current rates. Prices are USD per million tokens in the order **uncached input, cached input, output**. The snapshot assumes a Gemini 3.8 Flash rate increase on January 1, 2027 UTC. Recognized Gemini variants use the base family rate. For supported long-context GPT families, requests above 272,000 input tokens use twice the input and cache rates and 1.5 times the output rate.

Reasoning counts toward output once. The chart separates response tokens from reasoning. Cached tokens are part of input. Cache savings compare those tokens at the regular input price. Estimates exclude tool fees, storage, priority service, regional pricing, and special cache-write premiums. Unpriced steps keep their tokens and are excluded from cost. Your subscription bill is separate.

## Privacy and tests

The server binds to loopback. Other local processes can access the dashboard. Keep the port private. The history index stays in memory. Settings, presets and annotations can persist in `user_state_v2.json` under `%LOCALAPPDATA%\TokenTracker` on Windows or the XDG data directory under `tokentracker` elsewhere. Set `--data-dir PATH` to use a separate private folder outside provider directories. Browser preferences also use local storage.

Exports and clipboard copies can contain commands, personal details and secrets. Redaction is best effort. The preview can be truncated. Review the full file before sharing it.

If the launcher cannot start, check `python --version` and run `python app.py --port 8766 --open` to see terminal errors or avoid a port conflict.

### Development checks

Run these commands from the project root. Tests live in `tests/` and optional development utilities live in `tools/`.

- `python -m unittest -v` runs synthetic backend and HTTP tests.
- `node --test tests/test_frontend.mjs` runs frontend checks (tested with Node 24).
- `python -m tools.browser_smoke` uses Python Playwright and installed Chrome with a fresh profile, synthetic history and a simulated clipboard.
- `python -m tools.benchmark` measures first and unchanged scans, selection and JSON export for 50 and 5,000 synthetic turns.
