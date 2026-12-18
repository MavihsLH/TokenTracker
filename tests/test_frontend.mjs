// Automated Frontend ES Module & Live Full-Stack Contract Tests (Node built-in `node:test`, zero npm dependencies).
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const projectRoot = fileURLToPath(new URL('../', import.meta.url));

// Minimal browser globals shim before importing ES UI modules
const storageMap = new Map();
globalThis.localStorage = {
  getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
  setItem: (k, v) => storageMap.set(k, String(v)),
  removeItem: (k) => storageMap.delete(k),
};
globalThis.window = {
  innerWidth: 1366,
  innerHeight: 768,
  location: { origin: 'http://127.0.0.1:8765' },
  scrollY: 0,
  scrollTo: () => {},
  confirm: () => true,
  prompt: () => 'TestPreset',
};

function makeFakeElement(tag = 'div') {
  return {
    tagName: tag.toUpperCase(),
    innerHTML: '',
    textContent: '',
    value: '',
    checked: false,
    hidden: false,
    disabled: false,
    dataset: {},
    style: {},
    classList: {
      toggle: () => {},
      add: () => {},
      remove: () => {},
      contains: () => false,
    },
    setAttribute: () => {},
    removeAttribute: () => {},
    querySelector: () => makeFakeElement(),
    querySelectorAll: () => [],
    closest: () => null,
    getBoundingClientRect: () => ({ left: 100, top: 100, bottom: 120, right: 200 }),
    showModal: function () { this.open = true; },
    close: function () { this.open = false; },
    focus: () => {},
    replaceChildren: () => {},
    scrollIntoView: () => {},
  };
}

globalThis.document = {
  hidden: false,
  activeElement: makeFakeElement('button'),
  documentElement: { dataset: { theme: 'system', detail: 'simple' } },
  body: { appendChild: () => {}, removeChild: () => {} },
  getElementById: () => makeFakeElement(),
  querySelector: () => makeFakeElement(),
  querySelectorAll: () => [],
  addEventListener: () => {},
  createElement: (t) => makeFakeElement(t),
};

const formatMod = await import('../ui/format.js');
const stateMod = await import('../ui/state.js');
const chartsMod = await import('../ui/charts.js');
const viewsMod = await import('../ui/views.js');

test('format.js escaping, null-vs-zero formatting, and model labels', () => {
  assert.equal(formatMod.esc('<script>alert("x")</script>'), '&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;');
  assert.equal(formatMod.fmtInt(null), '—');
  assert.equal(formatMod.fmtInt(0), '0');
  assert.equal(formatMod.fmtInt(44100), '44,100');
  assert.equal(formatMod.fmtMoney(null), '—');
  assert.equal(formatMod.fmtMoney(0), '$0.00');
  assert.equal(formatMod.fmtMoney(0.0004), '<$0.001');
  assert.equal(formatMod.fmtMoney(1.25, 'partial'), '$1.25*');
  assert.equal(formatMod.fmtPct(null), '—');
  assert.equal(formatMod.fmtPct(0.6732), '67.3%');
  assert.equal(formatMod.fmtDuration(1500, 'derived'), '1.5s (interval)');
  assert.equal(formatMod.prettyModel('gpt-6.2-sol'), 'GPT-6.2 Sol');
  assert.equal(formatMod.prettyModel('gemini-4-neon'), 'Gemini 4 Neon');
});

test('state.js race protection tickets and canonical filter query generation', () => {
  const t1 = stateMod.nextRequestTicket('summary', true);
  assert.equal(t1.isCurrent(), true);
  assert.equal(t1.signal.aborted, false);

  const t2 = stateMod.nextRequestTicket('summary', true);
  assert.equal(t1.isCurrent(), false);
  assert.equal(t1.signal.aborted, true);
  assert.equal(t2.isCurrent(), true);

  stateMod.appState.filters.provider = 'codex';
  stateMod.appState.filters.model = 'gpt-6.2-sol';
  stateMod.appState.filters.modelScope = 'matching_steps';
  stateMod.appState.filters.range = 'custom';
  stateMod.appState.filters.customFrom = '2026-12-01';
  stateMod.appState.filters.customTo = '2026-12-16';
  stateMod.appState.filters.search = 'planner';
  stateMod.appState.searchIncludeToolResults = false;

  const p1 = stateMod.buildSelectionParams();
  assert.equal(p1.providers, 'codex');
  assert.equal(p1.models, 'gpt-6.2-sol');
  assert.equal(p1.model_scope, 'matching_steps');
  assert.equal(p1.search, 'planner');
  assert.equal(p1.search_include_tool_results, undefined);
  assert.ok(p1.date_to > p1.date_from);

  stateMod.appState.searchIncludeToolResults = true;
  const p2 = stateMod.buildSelectionParams();
  assert.equal(p2.search_include_tool_results, '1');

  assert.notEqual(
    stateMod.selectionParamsKey({ providers: 'codex' }),
    stateMod.selectionParamsKey({ providers: 'antigravity' }),
  );
  assert.equal(
    stateMod.selectionParamsKey({ providers: 'codex', days: 30 }),
    stateMod.selectionParamsKey({ days: 30, providers: 'codex' }),
  );

  // Reset filters
  stateMod.appState.filters.provider = 'all';
  stateMod.appState.filters.model = '';
  stateMod.appState.filters.range = '0';
  stateMod.appState.filters.search = '';
  stateMod.appState.searchIncludeToolResults = false;
});

test('Overview distinguishes missing counts from recorded zeros', () => {
  const old = stateMod.appState.summaryData;
  try {
    const container = makeFakeElement();
    for (const value of [null, 0]) {
      stateMod.appState.summaryData = { totals: { input_tokens: 100, cached_input_tokens: value } };
      viewsMod.renderOverview(container, {});
      assert.ok(container.innerHTML.includes(value === null ? '— cached of 100' : '0 cached of 100'));
      const chart = chartsMod.renderActivityBarChart([{label: 'Test', processed_tokens: value}]);
      assert.ok(chart.includes(value === null ? 'Test: Unavailable' : 'Test: 0 tokens'));
    }
  } finally {
    stateMod.appState.summaryData = old;
  }
});

test('charts.js semantic legends, unpriced markers, and quota reset segmentation', () => {
  const costChart = chartsMod.renderActivityBarChart(
    [
      { label: 'Dec 15', step_count: 1, processed_tokens: 1000, cost_usd: null },
      { label: 'Dec 16', step_count: 2, processed_tokens: 2000, cost_usd: 0.05, cache_cost_usd: 0.01, input_cost_usd: 0.02 },
    ],
    { asCost: true, byPrompt: false },
  );
  // Pricing chart must use 3 categories (Output incl. reasoning), and mark unpriced step distinctly
  assert.ok(costChart.includes('Output (incl. reasoning)'));
  assert.ok(!costChart.includes('<i class="swatch reasoning"></i>Reasoning'));
  assert.ok(costChart.includes('bar-unpriced-marker'));

  const donutHtml = chartsMod.renderTokenDonut({
    processed_tokens: 500,
    cached_input_tokens: 100,
    uncached_input_tokens: 300,
    output_tokens: 100,
    reasoning_tokens: null,
    non_reasoning_output_tokens: null,
    cache_hit_ratio: 0.25,
    coverage: { reasoning_known_steps: 0, total_steps: 1 },
  });
  assert.ok(donutHtml.includes('Not recorded'));
  assert.ok(donutHtml.includes('25%'));

  // Quota history splits polyline across distinct reset cycles
  const quotaSvg = chartsMod.renderQuotaHistorySvg([
    { observed_at: 100, used_percent: 20, resets_at: 500 },
    { observed_at: 200, used_percent: 45, resets_at: 500 },
    { observed_at: 600, used_percent: 10, resets_at: 1100 },
    { observed_at: 700, used_percent: 25, resets_at: 1100 },
  ]);
  const polylineMatches = quotaSvg.match(/<polyline /g) || [];
  assert.equal(polylineMatches.length, 2);
});

test('index.html contains all required shell IDs and views render live backend responses cleanly', async () => {
  const indexHtml = fs.readFileSync(path.join(projectRoot, 'index.html'), 'utf8');
  const requiredIds = [
    'sidebar', 'primaryNav', 'navInsightCount', 'detailModeSeg', 'openGlossaryBtn',
    'openMenuBtn', 'closeMenuBtn', 'viewTitle', 'providerSeg', 'globalProjectSelect',
    'globalRangeSelect', 'customDatesBar', 'customDateFrom', 'customDateTo',
    'liveToggleBtn', 'liveDot', 'liveLabel', 'refreshNowBtn', 'headerExportBtn',
    'statusStrip', 'statusSummaryText', 'statusDiagnosticsBtn', 'mainContent',
    'viewContainer', 'exportDialog', 'exportDialogContent', 'infoDialog',
    'infoDialogContent', 'inspectorDialog', 'inspectorDialogContent',
    'toastRegion', 'popoverRegion',
  ];
  for (const id of requiredIds) {
    assert.ok(indexHtml.includes(`id="${id}"`), `Missing id="${id}" in index.html`);
  }

  // Launch live Python server against synthetic temp fixtures on an ephemeral port
  const pyScript = `
import json, sqlite3, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, ${JSON.stringify(projectRoot)})
from app import create_server
from mcp_config import MCPConfigManager

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    cdir = root / 'codex' / 'sessions'
    adir = root / 'gemini' / 'antigravity' / 'conversations'
    cdir.mkdir(parents=True); adir.mkdir(parents=True)
    now = time.time()
    (cdir / 's1.jsonl').write_text('\\n'.join([
        json.dumps({'type': 'session_meta', 'timestamp': now - 100, 'payload': {'id': 's1', 'cwd': '/work/demo'}}),
        json.dumps({'type': 'event_msg', 'timestamp': now - 95, 'payload': {'type': 'user_message', 'message': 'Test <script>bad()</script> prompt'}}),
        json.dumps({'type': 'response_item', 'timestamp': now - 90, 'payload': {'type': 'function_call', 'call_id': 'k1', 'name': 'read_file', 'arguments': '{"path":"x.py"}'}}),
        json.dumps({'type': 'token_usage_record', 'timestamp': now - 85, 'payload': {'response_id': 'r1', 'model': 'gpt-6.2-sol', 'usage': {'input_tokens': 1200, 'cached_input_tokens': 800, 'output_tokens': 150, 'reasoning_output_tokens': 50}}}),
        json.dumps({'type': 'event_msg', 'timestamp': now - 80, 'payload': {'type': 'task_complete', 'duration_ms': 2500}}),
    ]) + '\\n', encoding='utf-8')
    mcp_manager = MCPConfigManager(config_paths={
        'vscode': root/'copilot'/'mcp-config.json',
        'antigravity': root/'antigravity-mcp'/'mcp_config.json',
    })
    srv = create_server(port=0, codex_home=root/'codex', gemini_home=root/'gemini',
                        in_memory_state=True, mcp_config_manager=mcp_manager)
    print('PORT=' + str(srv.server_port), flush=True)
    srv.serve_forever()
`;
  const proc = spawn('python', ['-c', pyScript], { stdio: ['ignore', 'pipe', 'pipe'] });
  try {
    const port = await new Promise((resolve, reject) => {
      let buf = '';
      proc.stdout.on('data', (chunk) => {
        buf += chunk.toString();
        const m = buf.match(/PORT=(\d+)/);
        if (m) resolve(Number(m[1]));
      });
      proc.on('error', reject);
      setTimeout(() => reject(new Error('Timed out waiting for Python server')), 6000);
    });

    const base = `http://127.0.0.1:${port}`;
    const getJson = async (p) => {
      const r = await fetch(base + p, { headers: { 'X-Tracker': 'local' } });
      assert.equal(r.status, 200);
      return r.json();
    };
    const postJson = async (p, body) => {
      const r = await fetch(base + p, {
        method: 'POST',
        headers: { 'X-Tracker': 'local', Origin: base, 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      assert.equal(r.status, 200);
      return r.json();
    };

    const summary = await getJson('/api/v2/summary');
    const turns = await getJson('/api/v2/turns');
    const turnId = turns.turns[0].id;
    const turnDetail = await getJson(`/api/v2/turns/${encodeURIComponent(turnId)}`);
    const analytics = await getJson('/api/v2/analytics');
    const toolsAn = await getJson('/api/v2/analytics/tools');
    const insights = await getJson('/api/v2/insights');
    const settings = await getJson('/api/v2/settings');
    const diagnostics = await getJson('/api/v2/diagnostics');
    const expPreview = await postJson('/api/v2/export/preview', {
      preset: 'ai_analysis',
      format: 'markdown',
      selection: { scope_kind: 'filtered_view' },
    });

    // Reconcile UI summary totals against export totals 1-to-1!
    assert.equal(summary.totals.processed_tokens, expPreview.totals.processed_tokens);
    assert.equal(summary.totals.cost_usd, expPreview.totals.cost_usd);

    stateMod.appState.summaryData = summary;
    stateMod.appState.activityData = turns;
    stateMod.appState.inspectedTurnId = turnId;
    stateMod.appState.inspectedTurnDetail = turnDetail.turn;
    stateMod.appState.analyticsData = analytics;
    stateMod.appState.toolsAnalyticsData = toolsAn;
    stateMod.appState.insightsData = insights;
    stateMod.appState.settingsData = settings;
    stateMod.appState.diagnosticsData = diagnostics;

    const noopCallbacks = {
      navigate: () => {},
      syncFilterControls: () => {},
      onFiltersChanged: () => {},
      reloadActivity: () => {},
      reloadAnalytics: () => {},
      reloadInsights: () => {},
      reloadSettings: () => {},
      refreshAll: () => {},
      setDetailMode: () => {},
      inspectTurn: () => {},
      closeInspector: () => {},
      rerenderInspectorOnly: () => {},
    };

    const container = makeFakeElement('div');

    // 1. Render Overview and check XSS escaping
    viewsMod.renderOverview(container, noopCallbacks);
    assert.ok(container.innerHTML.includes('Processed tokens'));
    assert.ok(!container.innerHTML.includes('<script>bad()</script>'));
    assert.ok(container.innerHTML.includes('&lt;script&gt;bad()&lt;/script&gt;'));

    // 2. Render Activity + Persistent Split Inspector across execution/context/details tabs
    viewsMod.renderActivity(container, noopCallbacks);
    assert.ok(container.innerHTML.includes('inlineInspectorPane'));
    for (const inspTab of ['execution', 'context', 'details']) {
      stateMod.appState.inspectorTab = inspTab;
      const inspHtml = viewsMod.renderInspectorContentHtml();
      assert.ok(inspHtml.length > 200);
      assert.ok(!inspHtml.includes('<script>bad()</script>'));
    }

    // 3. Render all 10 Analytics tabs without errors
    for (const tab of ['projects', 'models', 'providers', 'tools', 'context', 'timing', 'pricing', 'quotas', 'patterns', 'compare']) {
      stateMod.appState.analyticsTab = tab;
      viewsMod.renderAnalytics(container, noopCallbacks);
      assert.ok(container.innerHTML.includes('analyticsSubnav'));
    }

    // 4. Render Insights & Settings
    viewsMod.renderInsights(container, noopCallbacks);
    viewsMod.renderSettings(container, noopCallbacks);
    assert.ok(container.innerHTML.includes('Data sources and diagnostics'));
    assert.ok(container.innerHTML.includes('Agent connections'));
    assert.ok(container.innerHTML.includes('data-mcp-host="vscode"'));
    assert.ok(container.innerHTML.includes('data-mcp-host="antigravity"'));
  } finally {
    proc.kill();
  }
});
