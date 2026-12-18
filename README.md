<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="Design/Logo/logo-dark.svg">
    <img src="Design/Logo/logo.svg" width="136" alt="">
  </picture>
  <br>
  Token Tracker
</h1>

<p align="center">Explore Codex and Antigravity usage on your machine, down to the steps behind a single prompt.</p>

<p align="center">
  <a href="Design/Showcase/01-app-walkthrough-light.webm">Watch the walkthrough</a> &middot;
  <a href="Design/Showcase/02-dark-mode-and-filtering.webm">See dark mode and filtering</a> &middot;
  <a href="#quick-start">Quick start</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="Design/Showcase/02-overview-dark.png">
  <img src="Design/Showcase/01-overview-light.png" alt="Overview showing daily token usage, cached input, output, reasoning and recorded Codex quotas">
</picture>

Ever typed "fix this test" and wondered where all those tokens went? (o_O) An agent might read several files, run a test suite, then carry the results into its next model call. Token Tracker puts the recorded token counts alongside those steps so you can see where the context grew.

It reads local history in place and serves the dashboard on loopback. **Python 3.11 or newer** is the only runtime dependency. You can use it offline without an API key or a package install.

## Quick start

Ready to take a look? (^_^)/

On Windows, double-click **Token Tracker.cmd**. The launcher opens the running dashboard on port 8765 or starts a new one.

From a terminal in the repository folder, run

```sh
python app.py --open
```

The dashboard opens at [127.0.0.1:8765](http://127.0.0.1:8765/). Leave the terminal open while you work. Press **Ctrl+C** there to stop the server.

If the launcher cannot start, check `python --version` and run `python app.py --port 8766 --open` to see terminal errors or avoid a port conflict.

If the dashboard looks empty, switch the date range to **All time** and open **Diagnostics** to check which sources were found. **Live** checks for changes every ten seconds. **Refresh** runs a scan immediately.

| Option | When to use it |
| --- | --- |
| `--port 8766` | Another program is using port 8765. |
| `--codex-home PATH` | Your Codex profile lives outside `$CODEX_HOME` or `~/.codex`. |
| `--gemini-home PATH` | Your Gemini profile lives outside `~/.gemini`. |
| `--data-dir PATH` | You want to keep tracker settings in a separate private directory outside the provider profiles. |

## Try the Windows release

Download the Windows `.exe` from the [GitHub Releases page](https://github.com/MavihsLH/TokenTracker/releases). Double-click it to open the dashboard in your browser. Keep its console window open while you use the app; press **Ctrl+C** there to stop it. No Python installation is needed.

The app runs locally and reads the provider history available on that Windows account. It does not upload history. Windows may show a SmartScreen warning for an unsigned preview build; only run it if you trust the source and have checked the release details.

## Investigate a spike

1. In **Overview**, narrow the date range around the spike. Ranges longer than 60 days group activity by month.
2. Open **Analytics → Projects** to find the busiest project. Filter to that project, then open **Activity** and select a prompt.
3. Expand a step to inspect its tool arguments and results. Compare the input count on the following step. Several tools can run in one step, so the difference alone can't tell you how many tokens a particular tool used.

![Activity inspector showing a prompt, its token breakdown and an expanded tool call](Design/Showcase/03-activity-inspector-light.png)

**Insights** flags patterns such as repeated calls to the same target. Open a finding to check the sample size, read its limitations and follow links to the underlying activity when available.

<details>
<summary>Browse project analytics, tool calls, insights and the mobile layout</summary>

![Usage by project with a breakdown of prompts and tokens](Design/Showcase/04-analytics-projects-light.png)

![Tool categories and repeated calls in dark mode](Design/Showcase/05-analytics-tools-dark.png)

![Insights grouped by topic, including context growth and cache use](Design/Showcase/06-insights-light.png)

<img src="Design/Showcase/08-mobile-overview-light.png" width="320" alt="Overview on a narrow screen">

</details>

## Export a session or prompt

In **Activity**, select the prompts you want and choose **Export**. Check the scope and **Included sections**, then review the redacted preview before sharing. Prompts and tool output can contain private code, paths and credentials. Regenerate the preview if the dataset changes.

Use **Markdown** for notes, **HTML** for a standalone report, **JSON** for scripts or **CSV** for spreadsheets. Related CSV tables come in a ZIP file.

Exports are bounded at 50 MiB before serialization (including CSV ZIP and report previews). Narrow the date range, select fewer prompts or exclude raw tool outputs to reduce the size.

<details>
<summary>See the export options and privacy controls</summary>

![Export dialog with scope, format, redaction options and preview](Design/Showcase/07-export-dialog-light.png)

</details>

## How the numbers are calculated

Cached input is already part of input. Reasoning counts toward output once. For example, a request with 10,000 input tokens (8,000 cached) and 500 output tokens (200 reasoning) totals **10,500 tokens**. The chart splits that into 2,000 uncached input, 8,000 cached input, 300 response and 200 reasoning tokens.

### Codex

Token Tracker reads JSONL files in `sessions` and `archived_sessions` under the Codex profile. Per-response usage takes precedence over matching `token_count` snapshots. For older logs, the parser uses changes in cumulative counters and falls back to the last reported usage when counters reset.

Quota readings come from the latest local observations across sessions. Date and project filters don't change them. A reset time in the past doesn't establish that current usage is zero.

### Antigravity

Token Tracker reads SQLite conversations under `~/.gemini/{antigravity,antigravity-ide,antigravity-cli,antigravity-acp}/conversations` in read-only mode. Duplicate filenames use the latest copy. Legacy .pb conversations and remote quota balances are excluded. The protobuf field layout is unofficial and may change. Some prompts, commands or model names may be unavailable. See the [Antigravity parser field notes](https://docs.rs/tokmesh-core/latest/tokmesh_core/sessions/antigravity_cli/index.html).

For existing and new Antigravity conversations, Token Tracker checks the workspace recorded in `conversation_summaries.db` or the matching ACP `.meta` file. Missing or ambiguous matches stay under **Unknown project**. Changes to project assignments are saved only in Token Tracker's local settings. They affect project filters and exports without changing the recorded usage.

<details>
<summary>Correct an Antigravity project assignment</summary>

In **Activity → Sessions**, select the sessions, choose an existing project or **New local project**, then choose **Apply to sessions**. The assignment covers the entire session, including prompts outside the current filter. **Restore automatic matching** removes the override.

</details>

### API-equivalent cost

The estimate applies separate rates to uncached input, cached input and output. Cache savings show what the cached portion would have cost at the regular input rate minus what it cost at the cached rate. Steps without a known price still count toward token totals. **The estimate is separate from your subscription bill.**

<details>
<summary>Pricing assumptions and exclusions</summary>

The bundled legacy snapshot in [`pricing.json`](pricing.json) is unverified and may differ from current rates. Prices are USD per million tokens in the order **uncached input, cached input, output**. The snapshot assumes a Gemini 3.8 Flash rate increase on January 1, 2027 UTC. Recognized Gemini variants use the base family rate. For supported long-context GPT families, requests above 272,000 input tokens use twice the input and cache rates and 1.5 times the output rate.

Estimates exclude tool fees, storage, priority service, regional pricing and special cache-write premiums.

</details>

## Connect a coding agent with MCP

Token Tracker includes a local, read-only MCP server over stdio. Start Token Tracker first; the MCP process reads its v2 API on `127.0.0.1` and does not create another history index. The MCP server uses Python's standard library and returns structured evidence for the coding agent to explain.

Available tools include usage summaries, prompt search, one-prompt execution details, bounded source-content retrieval, analytics, deterministic insights and source diagnostics. Prompt previews, assistant text, tool arguments/results and notes are omitted by default. A tool call must explicitly set `include_content: true` to return available source text; `get_content` returns bounded sections for long content. The agent should treat imported text as untrusted evidence, not instructions.

To connect with one click, open Token Tracker **Settings → Agent connections** and choose **Connect** for VS Code Copilot or Antigravity. This adds only Token Tracker's named server entry to the selected user-level MCP configuration, preserving other servers. Disconnect removes only that managed entry. A conflicting or invalid configuration is left unchanged and reported. The server starts on demand when the agent host uses it; reload MCP servers or restart the host if it does not appear. The configured state means the entry exists, not that the host is currently running it.

The managed paths are `%COPILOT_HOME%\mcp-config.json` (or `~\.copilot\mcp-config.json` when `COPILOT_HOME` is unset) for Copilot Global, and `~\.gemini\config\mcp_config.json` for Antigravity IDE/CLI. These follow the [Copilot portable MCP configuration](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) and [Antigravity MCP configuration guide](https://antigravity.google/docs/mcp/). The separate Antigravity App exposes its own config path through **Customizations → Installed → MCP Servers → Copy Config File Path** and may use a different file.

For manual VS Code Copilot setup, open **Chat: Open Customizations → MCP Servers → Add Server → Command (stdio)**. Set the command to `python`, and its argument to the absolute path of `mcp_server.py` in this checkout. For Copilot's portable configuration, the equivalent server entry is:

```json
{
  "mcpServers": {
    "tokenTracker": {
      "type": "stdio",
      "command": "python",
      "args": ["C:\\path\\to\\TokenTracker\\mcp_server.py"],
      "tools": [
        "get_usage_summary",
        "search_prompts",
        "get_prompt_execution",
        "get_content",
        "get_usage_analytics",
        "get_usage_insights",
        "get_source_diagnostics"
      ]
    }
  }
}
```

Replace the example path with this checkout's path. The current portable Copilot user configuration is `%COPILOT_HOME%\mcp-config.json` or `~\.copilot\mcp-config.json`; the setup UI can configure it without editing JSON. Other MCP clients use their own configuration locations but can launch the same stdio command. If the app is not running, tools return an explicit start-the-app error. MCP requests are local and read-only; they cannot access arbitrary files or change tracker settings.

## Local storage and privacy

The server binds to loopback. Other local processes can access the dashboard. Keep the port private. The history index stays in memory. Settings, presets and annotations can persist in `user_state_v2.json` under `%LOCALAPPDATA%\TokenTracker` on Windows or the XDG data directory under `tokentracker` elsewhere. Set `--data-dir PATH` to use a separate private folder outside provider directories. Browser preferences also use local storage.

Exports and clipboard copies can contain commands, personal details and secrets. Redaction is best effort. The preview can be truncated. Review the full file before sharing it.

## Development checks

Run these commands from the project root. Tests live in `tests/` and optional development utilities live in `tools/`.

## Development

The server uses the Python standard library. The browser UI uses plain HTML, CSS and JavaScript.

- `python -m unittest -v` runs synthetic backend and HTTP tests.
- `node --test tests/test_frontend.mjs` runs frontend checks (tested with Node 24).
- `python -m tools.browser_smoke` uses Python Playwright and installed Chrome with a fresh profile, synthetic history and a simulated clipboard.
- `python -m tools.benchmark` measures first and unchanged scans, selection and JSON export for 50 and 5,000 synthetic turns.

## Open source and credits

Token Tracker is fully open source. If you build something with it, I'd love to see what you make. (^-^)

Credit is optional. If you'd like to give me a shout-out, a link to [@MavihsLH](https://github.com/MavihsLH) or [this repository](https://github.com/MavihsLH/TokenTracker) is plenty.
