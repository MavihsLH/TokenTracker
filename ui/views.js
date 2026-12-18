// Main view renderers and interactive controllers: Overview, Activity + Profiler, Analytics (10 tabs), Insights, Settings.
import {
  renderActivityBarChart,
  renderHorizontalDistribution,
  renderQuotaHistorySvg,
  renderTokenDonut,
} from './charts.js';
import { copyTurnForAiAnalysis, openExportDialog } from './export_dialog.js';
import {
  copyTextToClipboard,
  esc,
  fmtBytes,
  fmtCompact,
  fmtCountdown,
  fmtDate,
  fmtDuration,
  fmtInt,
  fmtMoney,
  fmtPct,
  icon,
  infoButtonHtml,
  openGlossaryModal,
  prettyModel,
  prettyProvider,
  showToast,
  wrapFormSelects,
} from './format.js';
import {
  apiGet,
  apiPost,
  applyThemeAndDetail,
  appState,
  buildSelectionParams,
} from './state.js';

function renderQuotaCards(quotas, activeProvider) {
  if (!quotas) return '';
  if (activeProvider === 'antigravity') {
    return `
      <div class="inline-notice" style="margin-bottom:16px">
        <div>
          <strong>Subscription quota unavailable for Antigravity:</strong>
          ${esc(quotas.antigravity?.reason || 'Local SQLite conversation databases do not record account quota snapshots.')}
        </div>
      </div>
    `;
  }

  const codexQ = quotas.codex || {};
  const latest = codexQ.latest || {};
  const slots = [
    ['primary', '5-hour allowance'],
    ['secondary', 'Weekly allowance'],
  ];

  if (!slots.some(([key]) => latest[key])) {
    return `<p class="quota-empty">Codex quota · No observations recorded ${infoButtonHtml('quota')}</p>`;
  }
  return `
    <section class="quota-grid" aria-label="Observed provider quotas">
      <div>
        <strong>Codex quota ${infoButtonHtml('quota')}</strong>
        <p class="small muted">Across all projects and dates</p>
      </div>
      ${slots.map(([key, label]) => {
        const snap = latest[key];
        if (snap?.used_percent == null) return `<p class="muted">${label} · No observation</p>`;
        const percent = Math.min(100, Math.max(0, snap.used_percent));
        const projection = snap.projection;
        return `
          <div>
            <div class="kv-row">
              <span>${label}</span>
              <strong>${fmtPct(snap.used_percent / 100)} used</strong>
            </div>
            <div class="meter-track">
              <span class="meter-fill ${esc(snap.warning_level || '')}" style="width:${percent}%"></span>
            </div>
            <div class="quota-caption small muted">
              <span>${snap.plan ? esc(snap.plan) + ' · ' : ''}Observed ${esc(fmtDate(snap.observed_at))}</span>
              ${snap.is_past_reset ? '<strong>Reset passed</strong>' :
                `<span data-countdown-ts="${esc(snap.resets_at)}">${esc(fmtCountdown(snap.resets_at))}</span>`}
            </div>
            ${projection ? `<p class="small">About ${esc(projection.rate_percent_per_hour)}% per hour · ${projection.exhausts_before_reset ? 'May run out before reset' : 'Within window'}</p>` : ''}
          </div>`;
      }).join('')}
    </section>`;
}

/* ==========================================================================
   1. OVERVIEW VIEW
   ========================================================================== */
export function renderOverview(container, callbacks) {
  const data = appState.summaryData;
  if (!data) {
    container.innerHTML = `<div class="loading-panel">Reading local usage summary…</div>`;
    return;
  }

  const detailed = appState.detailMode === 'detailed';
  const totals = data.totals || {};
  if (totals.distinct_turns === 0 && !totals.total_steps) {
    const hasSources = Object.values(data.diagnostics || {}).some((provider) => provider.parsed_sources);
    container.innerHTML = `
      <section class="panel empty-overview">
        ${icon('activity', 36)}
        <h2 class="section-title">No matching local activity</h2>
        <p class="muted">${hasSources
          ? 'Try a wider date range or check the filters in Activity.'
          : 'Check which local files Token Tracker can read in source diagnostics.'}</p>
        <button class="btn" id="emptyAction">${hasSources ? 'Review filters' : 'View diagnostics'}</button>
      </section>
      ${renderQuotaCards(data.quotas, appState.filters.provider)}`;
    container.querySelector('#emptyAction').onclick = () => {
      if (hasSources) {
        appState.filterDrawerOpen = true;
        callbacks.navigate('activity');
      } else {
        document.getElementById('statusDiagnosticsBtn').click();
      }
    };
    return;
  }
  const cov = totals.coverage || {};
  const pc = data.period_comparison;
  const tokChg = pc?.changes?.processed_tokens_pct;

  const procVal = totals.processed_tokens == null
    ? '—'
    : (detailed ? fmtInt(totals.processed_tokens) : fmtCompact(totals.processed_tokens));

  const costSub = cov.unpriced_steps > 0
    ? `Estimate covers ${fmtInt(cov.priced_steps)} of ${fmtInt(cov.total_steps)} steps · not actual charges`
    : 'At configured API rates · not actual charges';

  const cacheSub = totals.input_tokens
    ? `${fmtCompact(totals.cached_input_tokens)} cached of ${fmtCompact(totals.input_tokens)} input`
    : 'Ratio of cached input to total input';

  const byPrompt = appState.overviewScale === 'prompt';
  const asCost = appState.overviewMetric === 'cost';
  const recent = data.recent_turns || [];
  const chartPoints = byPrompt
    ? [...recent]
        .slice(0, 40)
        .reverse()
        .map((t) => ({
          turn_id: t.id,
          started_at: t.started_at,
          label: fmtDate(t.started_at, { month: 'short', day: 'numeric' }),
          prompt_preview: t.prompt?.preview || '',
          step_count: t.step_count,
          processed_tokens: t.usage?.processed_tokens,
          cached_input_tokens: t.usage?.cached_input_tokens,
          uncached_input_tokens: t.usage?.uncached_input_tokens,
          output_tokens: t.usage?.output_tokens,
          reasoning_tokens: t.usage?.reasoning_tokens,
          non_reasoning_output_tokens: t.usage?.non_reasoning_output_tokens,
          cost_usd: t.cost?.amount_usd,
          input_cost_usd: t.cost?.input_cost_usd,
          cache_cost_usd: t.cost?.cache_cost_usd,
          pricing_status: t.cost?.status,
        }))
    : (data.time_series?.buckets || []);

  const topInsights = data.overview_insights || [];

  container.innerHTML = `
    <section class="metrics-grid usage-summary" aria-label="Primary usage metrics">
      <div class="metric-card">
        <div class="metric-label">
          <span>Processed tokens</span>
          ${infoButtonHtml('processed_tokens')}
        </div>
        <div class="metric-value" title="${totals.processed_tokens != null ? esc(fmtInt(totals.processed_tokens)) + ' tokens' : 'Unavailable'}">${esc(procVal)}</div>
        <div class="metric-sub">
          ${fmtInt(totals.total_steps)} model steps
          ${tokChg != null ? ` · ${tokChg >= 0 ? '+' : ''}${(tokChg * 100).toFixed(0)}% vs prior period` : ''}
        </div>
      </div>

      <div class="metric-card">
        <div class="metric-label">
          <span>Prompts</span>
          ${infoButtonHtml('prompts')}
        </div>
        <div class="metric-value">${esc(fmtInt(totals.distinct_turns))}</div>
        <div class="metric-sub">${fmtInt(totals.distinct_sessions)} sessions · ${fmtInt(totals.tool_calls)} tool calls</div>
      </div>

      <div class="metric-card">
        <div class="metric-label">
          <span>API equivalent</span>
          ${infoButtonHtml('api_equivalent')}
        </div>
        <div class="metric-value">${esc(fmtMoney(totals.cost_usd, totals.pricing_status))}</div>
        <div class="metric-sub">${esc(costSub)}</div>
      </div>

      <div class="metric-card">
        <div class="metric-label">
          <span>Context reuse</span>
          ${infoButtonHtml('context_reuse')}
        </div>
        <div class="metric-value">${esc(fmtPct(totals.cache_hit_ratio))}</div>
        <div class="metric-sub">${esc(cacheSub)}</div>
      </div>
    </section>


    <div class="overview-charts">
      <section class="panel" aria-label="Activity chart">
        <div class="panel-header">
          <div style="display:flex;align-items:center;gap:10px">
            <select id="ovMetricSelect" aria-label="Chart metric" class="chart-heading">
              <option value="tokens" ${!asCost ? 'selected' : ''}>Token activity</option>
              <option value="cost" ${asCost ? 'selected' : ''}>API-equivalent cost</option>
            </select>
          </div>
          <div class="seg" id="ovScaleSeg" role="group" aria-label="Chart grouping">
            <button type="button" data-value="daily" class="${!byPrompt ? 'on' : ''}" aria-pressed="${!byPrompt}">${data.time_series?.granularity === 'month' ? 'Monthly' : 'Daily'}</button>
            <button type="button" data-value="prompt" class="${byPrompt ? 'on' : ''}" aria-pressed="${byPrompt}">By prompt</button>
          </div>
        </div>
        <div id="ovBarChartArea">
          ${renderActivityBarChart(chartPoints, { asCost, byPrompt, totalAvailable: totals.distinct_turns })}
        </div>
      </section>

      <section class="panel" aria-label="Token breakdown">
        <div class="panel-header">
          <h2 class="section-title">Token breakdown</h2>
          <button type="button" class="info-trigger" id="ovTokenFlowBtn" aria-label="How context grows">${icon('info')}</button>
        </div>
        ${renderTokenDonut(totals, { detailed })}
      </section>
    </div>

    ${renderQuotaCards(data.quotas, appState.filters.provider)}

    ${topInsights.length ? `
      <section class="overview-insights" aria-label="Notable findings">
        <div class="panel-header">
          <h2 class="section-title">Insights</h2>
          <button type="button" class="link-btn" id="ovViewAllInsightsBtn">View all (${fmtInt(data.total_active_insights)}) ${icon('right', 14)}</button>
        </div>
        <div class="insight-preview">
          ${topInsights.map((item) => `
            <button type="button" data-show-insight="${esc(item.fingerprint)}">
              ${insightMeasure(item)}
              <span>${esc(item.title)}</span>
              ${icon('right')}
            </button>`).join('')}
        </div>
      </section>
    ` : ''}

    <section class="panel panel-tight" aria-label="Recent prompts">
      <div class="table-toolbar">
        <h2 class="section-title">Recent activity</h2>
        <button type="button" class="link-btn" id="ovOpenActivityBtn">View activity ${icon('right', 14)}</button>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Prompt</th>
              <th>Project / Source</th>
              <th>Model</th>
              <th class="num">Processed</th>
              <th class="num">Steps · Tools</th>
              <th class="num">API equiv.</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${recent.slice(0, 10).map((r) => `
              <tr class="clickable-row" data-open-turn="${esc(r.id)}" tabindex="0">
                <td class="prompt-cell">
                  <span class="prompt-title">${esc(r.prompt?.preview || 'Prompt unavailable')}</span>
                  <span class="prompt-meta">${esc(fmtDate(r.started_at))}${r.origin === 'subagent' ? ' · Subagent' : ''}${r.status === 'aborted' ? ' · Aborted' : ''}${r.is_stale ? ' · Stale' : ''}</span>
                </td>
                <td>
                  <span>${esc(r.project_name)}</span>
                  <span class="prompt-meta">${esc(prettyProvider(r.provider_id))}</span>
                </td>
                <td><span class="model-name">${esc(prettyModel(r.primary_model))}${r.models?.length > 1 ? ` +${r.models.length - 1}` : ''}</span></td>
                <td class="num">${esc(fmtInt(r.usage?.processed_tokens))}</td>
                <td class="num">${fmtInt(r.step_count)} · ${fmtInt(r.tool_call_count)}</td>
                <td class="num"><strong>${esc(fmtMoney(r.cost?.amount_usd, r.cost?.status))}</strong></td>
                <td class="num">
                  <button type="button" class="btn-icon" data-export-turn="${esc(r.id)}" aria-label="Export this prompt" title="Export this prompt">${icon('download')}</button>
                </td>
              </tr>
            `).join('') || `<tr><td colspan="7" class="empty-state">No matching local activity in this date or filter window.</td></tr>`}
          </tbody>
        </table>
      </div>
    </section>
  `;

  container.querySelector('#ovMetricSelect').onchange = (e) => {
    appState.overviewMetric = e.target.value;
    renderOverview(container, callbacks);
  };
  container.querySelector('#ovScaleSeg').onclick = (e) => {
    const b = e.target.closest('button[data-value]');
    if (!b) return;
    appState.overviewScale = b.dataset.value;
    renderOverview(container, callbacks);
  };
  container.querySelector('#ovTokenFlowBtn').onclick = () => openGlossaryModal('processed_tokens');
  if (container.querySelector('#ovViewAllInsightsBtn')) {
    container.querySelectorAll('[data-show-insight]').forEach((button) => {
      button.onclick = () => {
        appState.requestedInsight = button.dataset.showInsight;
        callbacks.navigate('insights');
      };
    });
    container.querySelector('#ovViewAllInsightsBtn').onclick = () => callbacks.navigate('insights');
  }
  container.querySelector('#ovOpenActivityBtn').onclick = () => callbacks.navigate('activity');

  // Bar hover popover & click-through
  const chartArea = container.querySelector('#ovBarChartArea');
  const pop = document.getElementById('popoverRegion');
  const showBarPop = (e) => {
    if (appState.view !== 'overview') return;
    const btn = e.target.closest('[data-bar-idx]');
    if (!btn || !pop) {
      if (pop) pop.hidden = true;
      return;
    }
    const pt = chartPoints[Number(btn.dataset.barIdx)];
    if (!pt) return;
    const rect = btn.getBoundingClientRect();
    pop.innerHTML = `
      <strong>${esc(pt.label || fmtDate(pt.started_at))}</strong>
      ${pt.prompt_preview ? `<div class="small muted" style="margin:3px 0">${esc(pt.prompt_preview.slice(0, 90))}</div>` : ''}
      <div class="small" style="margin-top:4px">
        Processed: <strong>${esc(fmtInt(pt.processed_tokens))}</strong> · Steps: ${fmtInt(pt.step_count)}<br>
        Cached: ${esc(fmtInt(pt.cached_input_tokens))} · Uncached: ${esc(fmtInt(pt.uncached_input_tokens))}<br>
        Output: ${esc(fmtInt(pt.output_tokens))} · API equiv.: <strong>${esc(fmtMoney(pt.cost_usd, pt.pricing_status))}</strong>
      </div>
    `;
    pop.hidden = false;
    pop.style.left = `${Math.max(8, Math.min(window.innerWidth - 310, rect.left - 40))}px`;
    pop.style.top = `${Math.max(8, rect.top - pop.offsetHeight - 8)}px`;
  };
  chartArea.onmouseover = showBarPop;
  chartArea.onfocusin = showBarPop;
  chartArea.onmouseleave = () => { if (pop) pop.hidden = true; };
  chartArea.onfocusout = () => { if (pop) pop.hidden = true; };
  chartArea.onclick = (e) => {
    const btn = e.target.closest('[data-bar-idx]');
    if (!btn) return;
    if (pop) pop.hidden = true;
    const pt = chartPoints[Number(btn.dataset.barIdx)];
    if (pt?.turn_id) {
      callbacks.inspectTurn(pt.turn_id, true);
    } else if (pt?.start_at) {
      const d = new Date(pt.start_at * 1000);
      const ymd = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      appState.filters.range = 'custom';
      appState.filters.customFrom = ymd;
      appState.filters.customTo = ymd;
      callbacks.syncFilterControls();
      callbacks.navigate('activity');
    }
  };

  bindCommonTurnActions(container, callbacks);
}

/* ==========================================================================
   2. ACTIVITY VIEW & EXECUTION PROFILER INSPECTOR
   ========================================================================== */
function sessionAssignmentHtml() {
  const projects = (appState.summaryData?.available_projects || []).filter((p) => !p.is_unknown);
  return `
    <form class="selection-bar assign-sessions" hidden>
      <span class="assignment-count"></span>
      <div class="form-field">
        <select aria-label="Project for selected sessions" required>
          <option value="">Choose project…</option>
          <option value="new">New local project…</option>
          <option value="auto">Restore automatic matching</option>
          ${projects.map((p) => `<option value="${esc(p.id)}">${esc(p.display_name)}</option>`).join('')}
        </select>
      </div>
      <input type="text" maxlength="100" aria-label="New project name" placeholder="Project name" hidden>
      <button class="btn btn-primary">Apply to sessions</button>
    </form>`;
}

function bindSessionAssignment(container, callbacks) {
  const form = container.querySelector('.assign-sessions');
  const boxes = Array.from(container.querySelectorAll('[data-assign-session]'));
  if (!boxes.length) return;
  wrapFormSelects(form);
  const select = form.querySelector('select');
  const name = form.querySelector('input');
  const submit = form.querySelector('button');
  const all = container.querySelector('#selectSessionPage');
  const selected = () => boxes.filter((box) => box.checked);
  function updateSelection() {
    const count = selected().length;
    form.hidden = !count;
    all.checked = count === boxes.length;
    all.indeterminate = count > 0 && !all.checked;
    form.querySelector('.assignment-count').textContent =
      `${count} whole ${count === 1 ? 'session' : 'sessions'} selected`;
  }
  all.onchange = () => {
    boxes.forEach((box) => { box.checked = all.checked; });
    updateSelection();
  };
  boxes.forEach((box) => { box.onchange = updateSelection; });
  select.onchange = () => {
    name.hidden = select.value !== 'new';
    name.required = !name.hidden;
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    const sessionIds = selected().map((box) => box.dataset.assignSession);
    if (!sessionIds.length || submit.disabled) return;
    submit.disabled = true;
    try {
      await apiPost('/api/v2/settings', {
        action: 'assign_sessions',
        session_ids: sessionIds,
        project_id: select.value,
        name: name.value.trim(),
      });
      showToast('Session projects updated locally');
      appState.page = 0;
      appState.settingsData = null;
      appState.filters.project = '';
      callbacks.refreshAll(true);
    } catch (err) {
      submit.disabled = false;
      showToast(err.message);
    }
  };
}

export function renderActivity(container, callbacks) {
  const act = appState.activityData;
  const entity = appState.activityEntity;
  const detailed = appState.detailMode === 'detailed';
  const f = appState.filters;
  const hasInspector = Boolean(appState.inspectedTurnId) && window.innerWidth > 1180;
  const models = appState.summaryData?.available_models || [];
  const savedFilters = appState.settingsData?.state?.saved_filters || [];

  const selCount = appState.selectedTurnIds.size;
  const searchScope = appState.searchIncludeToolResults
    ? 'Search prompts, replies, models, tags, tools and raw tool results'
    : 'Search prompts, replies, models, tags and tools';

  let tableHtml = '';
  if (!act) {
    tableHtml = `<div class="loading-panel">Loading ${esc(entity)}…</div>`;
  } else if (entity === 'prompts') {
    const turns = act.turns || [];
    const allOnPageSelected = turns.length > 0 && turns.every((t) => appState.selectedTurnIds.has(t.id));
    tableHtml = `
      <div class="table-scroll">
        <table class="data-table" id="activityPromptsTable">
          <thead>
            <tr>
              <th style="width:34px"><input type="checkbox" id="selectPageTurnsCb" aria-label="Select visible page prompts" ${allOnPageSelected ? 'checked' : ''}></th>
              <th>${sortBtnHtml('text', 'Prompt')} · ${sortBtnHtml('at', 'Date')}</th>
              <th>${sortBtnHtml('project', 'Project')}</th>
              <th>${sortBtnHtml('model', 'Model')}</th>
              <th class="num">${sortBtnHtml('tokens', 'Processed')}</th>
              ${detailed ? `
                <th class="num">${sortBtnHtml('fresh', 'Uncached')}</th>
                <th class="num">${sortBtnHtml('cached', 'Cached')}</th>
                <th class="num">${sortBtnHtml('output', 'Output')}</th>
                <th class="num">${sortBtnHtml('reason', 'Reasoning')}</th>
              ` : ''}
              <th class="num">${sortBtnHtml('steps', 'Steps')}</th>
              <th class="num">${sortBtnHtml('cost', 'API equiv.')}</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${turns.map((r, idx) => {
              const isSelected = appState.selectedTurnIds.has(r.id);
              const isInspected = appState.inspectedTurnId === r.id;
              const statusBadge = r.is_stale
                ? `<span class="tag tag-warning">Stale</span>`
                : (r.status === 'aborted'
                    ? `<span class="tag tag-warning">Aborted</span>`
                    : (r.status === 'incomplete' ? `<span class="tag">Incomplete</span>` : `<span class="tag tag-success">Completed</span>`));
              return `
                <tr class="clickable-row ${isSelected || isInspected ? 'selected-row' : ''}" data-row-idx="${idx}" data-turn-row="${esc(r.id)}" tabindex="0">
                  <td data-no-open="1">
                    <input type="checkbox" class="turn-select-cb" data-turn-id="${esc(r.id)}" data-idx="${idx}" aria-label="Select prompt" ${isSelected ? 'checked' : ''}>
                  </td>
                  <td class="prompt-cell">
                    <span class="prompt-title">
                      ${r.annotation?.bookmark ? '★ ' : ''}${esc(r.prompt?.preview || 'Prompt unavailable')}
                    </span>
                    <span class="prompt-meta">
                      ${esc(fmtDate(r.started_at))} · ${esc(prettyProvider(r.provider_id))}
                      ${r.origin === 'subagent' ? ' · Subagent' : ''}
                      ${r.annotation?.tags?.length ? ' · ' + r.annotation.tags.map((tg) => `#${esc(tg)}`).join(' ') : ''}
                    </span>
                  </td>
                  <td class="project-cell">${esc(r.project_name)}</td>
                  <td>
                    <span class="model-name" title="${esc((r.models || []).join(', '))}">
                      ${esc(prettyModel(r.primary_model))}${r.models?.length > 1 ? ` +${r.models.length - 1}` : ''}
                    </span>
                  </td>
                  <td class="num">${esc(fmtInt(r.usage?.processed_tokens))}</td>
                  ${detailed ? `
                    <td class="num">${esc(fmtInt(r.usage?.uncached_input_tokens))}</td>
                    <td class="num">${esc(fmtInt(r.usage?.cached_input_tokens))}</td>
                    <td class="num">${esc(fmtInt(r.usage?.output_tokens))}</td>
                    <td class="num">${esc(fmtInt(r.usage?.reasoning_tokens))}</td>
                  ` : ''}
                  <td class="num">${fmtInt(r.step_count)}${r.tool_call_count ? ` · ${fmtInt(r.tool_call_count)}t` : ''}</td>
                  <td class="num"><strong>${esc(fmtMoney(r.cost?.amount_usd, r.cost?.status))}</strong></td>
                  <td>${statusBadge}</td>
                  <td class="num" data-no-open="1">
                    <button type="button" class="btn-icon" data-export-turn="${esc(r.id)}" aria-label="Export this prompt" title="Export this prompt">${icon('download')}</button>
                  </td>
                </tr>
              `;
            }).join('') || `<tr><td colspan="${detailed ? 13 : 9}" class="empty-state">No matching prompts found. Adjust search or filters above.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
  } else if (entity === 'sessions') {
    const sessions = act.sessions || [];
    const canAssign = sessions.some((session) => session.provider_id === 'antigravity');
    tableHtml = `
      ${canAssign ? sessionAssignmentHtml() : ''}
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              ${canAssign ? '<th><input type="checkbox" id="selectSessionPage" aria-label="Select all Antigravity sessions on this page"></th>' : ''}
              <th>Session</th>
              <th>Project / Source</th>
              <th>Origin</th>
              <th class="num">${sortBtnHtml('turns', 'Prompts')}</th>
              <th class="num">${sortBtnHtml('steps', 'Steps')}</th>
              <th class="num">${sortBtnHtml('tokens', 'Processed')}</th>
              <th class="num">${sortBtnHtml('cost', 'API equiv.')}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${sessions.map((s) => `
              <tr class="clickable-row" data-drill-session="${esc(s.session_id)}" tabindex="0">
                ${canAssign ? `<td data-no-open="1">
                  ${s.provider_id === 'antigravity' ? `<input type="checkbox" data-assign-session="${esc(s.session_id)}" aria-label="Assign project to ${esc(s.title)}">` : ''}
                </td>` : ''}
                <td class="prompt-cell">
                  <span class="prompt-title">${esc(s.title)}</span>
                  <span class="prompt-meta">${esc(fmtDate(s.last_activity_at))} · <code class="small">${esc(s.session_id)}</code></span>
                </td>
                <td class="project-cell">${esc(s.project_name)}<span class="prompt-meta">${esc(prettyProvider(s.provider_id))}${s.project_assigned_locally ? ' · Assigned locally' : ''}</span></td>
                <td><span class="tag">${esc(s.origin)}${s.parent_session_id ? ' (linked)' : ''}</span></td>
                <td class="num">${fmtInt(s.totals?.distinct_turns)}</td>
                <td class="num">${fmtInt(s.totals?.total_steps)}</td>
                <td class="num">${esc(fmtInt(s.totals?.processed_tokens))}</td>
                <td class="num"><strong>${esc(fmtMoney(s.totals?.cost_usd, s.totals?.pricing_status))}</strong></td>
                <td class="num" data-no-open="1">
                  <button type="button" class="btn btn-sm" data-export-session="${esc(s.session_id)}">Export</button>
                </td>
              </tr>
            `).join('') || `<tr><td colspan="8" class="empty-state">No matching sessions.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
  } else if (entity === 'steps') {
    const steps = act.steps || [];
    tableHtml = `
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Step &amp; prompt</th>
              <th>Model</th>
              <th class="num">${sortBtnHtml('input', 'Input')}</th>
              <th class="num">Cached</th>
              <th class="num">${sortBtnHtml('output', 'Output')}</th>
              <th class="num">Reasoning</th>
              <th class="num">Tools</th>
              <th class="num">${sortBtnHtml('cost', 'Est. cost')}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${steps.map((s) => `
              <tr class="clickable-row" data-open-turn="${esc(s.turn_id)}" data-focus-step="${esc(s.id)}" tabindex="0">
                <td class="prompt-cell">
                  <span class="prompt-title">Step #${s.order} — ${esc(s.prompt_preview || 'Prompt')}</span>
                  <span class="prompt-meta">${esc(fmtDate(s.timestamp))} · ${esc(prettyProvider(s.provider_id))} · ${esc(s.project_name)}</span>
                </td>
                <td><span class="tag">${esc(prettyModel(s.model))}</span></td>
                <td class="num">${esc(fmtInt(s.input_tokens))}</td>
                <td class="num">${esc(fmtInt(s.cached_input_tokens))}</td>
                <td class="num">${esc(fmtInt(s.output_tokens))}</td>
                <td class="num">${esc(fmtInt(s.reasoning_tokens))}</td>
                <td class="num">${fmtInt(s.tool_call_count)}</td>
                <td class="num"><strong>${esc(fmtMoney(s.cost_usd, s.cost_status === 'priced' ? 'full' : 'unpriced'))}</strong></td>
                <td class="num" data-no-open="1">
                  <button type="button" class="btn btn-sm" data-export-step="${esc(s.id)}">Export step</button>
                </td>
              </tr>
            `).join('') || `<tr><td colspan="9" class="empty-state">No matching model steps.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
  } else {
    const tools = act.tool_calls || [];
    tableHtml = `
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>${sortBtnHtml('name', 'Tool')}</th>
              <th>${sortBtnHtml('category', 'Category')}</th>
              <th>Target preview</th>
              <th>Association</th>
              <th class="num">${sortBtnHtml('duration', 'Duration')}</th>
              <th class="num">${sortBtnHtml('size', 'Result size')}</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${tools.map((tc) => `
              <tr class="clickable-row" data-open-turn="${esc(tc.turn_id)}" data-focus-step="${esc(tc.step_id || '')}" tabindex="0">
                <td>
                  <strong>${esc(tc.original_name)}</strong>
                  <span class="prompt-meta">${esc(fmtDate(tc.timestamp))} · ${esc(prettyProvider(tc.provider_id))}</span>
                </td>
                <td><span class="tag">${esc(tc.category)}</span></td>
                <td class="prompt-cell"><code class="small">${esc(tc.target_preview || '—')}</code></td>
                <td><span class="small muted">${esc(tc.association_kind)}</span></td>
                <td class="num">${esc(fmtDuration(tc.duration_ms))}</td>
                <td class="num">${esc(fmtBytes(tc.result_bytes))}</td>
                <td>
                  ${tc.status === 'error'
                    ? `<span class="tag tag-danger">Error${tc.exit_code != null ? ` (${tc.exit_code})` : ''}</span>`
                    : (tc.status === 'completed' ? `<span class="tag tag-success">OK</span>` : `<span class="tag">Not recorded</span>`)}
                </td>
                <td class="num" data-no-open="1">
                  <button type="button" class="btn btn-sm" data-export-tool="${esc(tc.id)}">Export tool</button>
                </td>
              </tr>
            `).join('') || `<tr><td colspan="8" class="empty-state">No matching tool calls.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
  }

  const totalCount = act?.total_count ?? 0;
  const curPage = act?.page ?? 0;
  const perP = act?.per_page ?? appState.perPage;
  const lastPage = Math.max(0, Math.ceil(totalCount / perP) - 1);
  const startIdx = totalCount ? curPage * perP + 1 : 0;
  const endIdx = Math.min(totalCount, (curPage + 1) * perP);

  container.innerHTML = `
    <div class="activity-split ${hasInspector ? 'has-inspector' : ''}">
      <section class="panel panel-tight" aria-label="Activity history">
        <div class="table-toolbar">
          <div class="seg" id="actEntitySeg" role="group" aria-label="Activity record type">
            <button type="button" data-value="prompts" class="${entity === 'prompts' ? 'on' : ''}" aria-pressed="${entity === 'prompts'}">Prompts</button>
            <button type="button" data-value="sessions" class="${entity === 'sessions' ? 'on' : ''}" aria-pressed="${entity === 'sessions'}">Sessions</button>
            <button type="button" data-value="steps" class="${entity === 'steps' ? 'on' : ''}" aria-pressed="${entity === 'steps'}">Steps</button>
            <button type="button" data-value="tools" class="${entity === 'tools' ? 'on' : ''}" aria-pressed="${entity === 'tools'}">Tools</button>
          </div>

          <div class="activity-actions">
            <input type="search" id="actSearchInput" value="${esc(f.search)}" placeholder="Search activity"
              aria-label="Search activity" aria-description="${searchScope}" title="${searchScope}">
            <button type="button" class="btn ${appState.filterDrawerOpen ? 'btn-subtle' : ''}" id="actToggleFiltersBtn">
              ${icon('filter', 14)}<span>Filters</span>
            </button>
            <button type="button" class="btn" id="actExportViewBtn">
              ${icon('download', 14)}<span>Export view</span>
            </button>
          </div>
        </div>

        ${appState.filterDrawerOpen ? `
          <div class="filter-drawer" id="actFilterDrawer">
            <p class="small muted search-scope">${searchScope}</p>
            <select id="fltModel" aria-label="Filter by model">
              <option value="">All models</option>
              ${models.map((m) => `<option value="${esc(m)}" ${f.model === m ? 'selected' : ''}>${esc(prettyModel(m))}</option>`).join('')}
            </select>

            ${f.model ? `
              <select id="fltModelScope" aria-label="Mixed-model turn scope" title="Choose whether mixed-model turns report only matching steps or whole turn">
                <option value="matching_steps" ${f.modelScope === 'matching_steps' ? 'selected' : ''}>Matching steps only</option>
                <option value="whole_turn" ${f.modelScope === 'whole_turn' ? 'selected' : ''}>Whole turn</option>
              </select>
            ` : ''}

            <select id="fltOrigin" aria-label="Filter by origin">
              <option value="">All origins</option>
              <option value="user" ${f.origin === 'user' ? 'selected' : ''}>User prompts</option>
              <option value="subagent" ${f.origin === 'subagent' ? 'selected' : ''}>Subagents</option>
            </select>

            <select id="fltStatus" aria-label="Filter by status">
              <option value="">All statuses</option>
              <option value="completed" ${f.status === 'completed' ? 'selected' : ''}>Completed</option>
              <option value="aborted" ${f.status === 'aborted' ? 'selected' : ''}>Aborted</option>
              <option value="incomplete" ${f.status === 'incomplete' ? 'selected' : ''}>Incomplete</option>
            </select>

            <select id="fltToolCat" aria-label="Filter by tool category">
              <option value="">All tool categories</option>
              ${['file_read', 'search', 'list', 'edit', 'patch', 'shell', 'web', 'browser', 'delegation', 'mcp', 'other']
                .map((c) => `<option value="${c}" ${f.toolCategory === c ? 'selected' : ''}>Tool: ${c}</option>`)
                .join('')}
            </select>

            <label class="check-row" style="align-items:center">
              <input type="checkbox" id="fltBookmarks" ${f.bookmarksOnly ? 'checked' : ''}>
              <span>Bookmarked</span>
            </label>

            ${savedFilters.length ? `
              <select id="fltSavedSelect" aria-label="Apply saved filter">
                <option value="">Saved filters…</option>
                ${savedFilters.map((sf) => `<option value="${esc(sf.name)}">${esc(sf.name)}</option>`).join('')}
              </select>
            ` : ''}

            <button type="button" class="btn btn-sm" id="fltSaveCurrentBtn">Save filter</button>
            <button type="button" class="link-btn small" id="fltResetAllBtn">Reset filters</button>
          </div>
        ` : ''}

        ${selCount > 0 && entity === 'prompts' ? `
          <div class="selection-bar" role="region" aria-label="Selected prompts toolbar">
            <span>
              <strong>${fmtInt(selCount)} prompt(s) selected</strong> across pages
              ${entity === 'prompts' && totalCount > selCount ? ` · <button type="button" class="link-btn" id="selectAllFilteredTurnsBtn">Select all ${fmtInt(totalCount)} matching</button>` : ''}
            </span>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn btn-sm" id="compareSelectedTurnsBtn" ${selCount < 2 ? 'disabled title="Select at least 2 prompts to compare"' : ''}>
                Compare (${fmtInt(selCount)})
              </button>
              <button type="button" class="btn btn-sm btn-primary" id="exportSelectedTurnsBtn">
                ${icon('download', 13)}<span>Export selected</span>
              </button>
              <button type="button" class="btn btn-sm" id="clearSelectedTurnsBtn">Clear</button>
            </div>
          </div>
        ` : ''}

        ${tableHtml}

        <div class="table-footer">
          <span>Showing ${fmtInt(startIdx)}–${fmtInt(endIdx)} of ${fmtInt(totalCount)} ${esc(entity)}${f.model ? ` (model scope: ${esc(f.modelScope)})` : ''}</span>
          <div style="display:flex;align-items:center;gap:8px">
            <button type="button" class="btn btn-sm" id="actPrevPageBtn" ${curPage <= 0 ? 'disabled' : ''}>${icon('left', 14)}<span>Prev</span></button>
            <span>Page ${curPage + 1} / ${lastPage + 1}</span>
            <button type="button" class="btn btn-sm" id="actNextPageBtn" ${curPage >= lastPage ? 'disabled' : ''}><span>Next</span>${icon('right', 14)}</button>
          </div>
        </div>
      </section>

      ${hasInspector ? `
        <aside class="inspector-pane" id="inlineInspectorPane" aria-label="Prompt execution inspector">
          ${renderInspectorContentHtml()}
        </aside>
      ` : ''}
    </div>
  `;

  if (entity === 'sessions') bindSessionAssignment(container, callbacks);

  // Entity tab switch
  container.querySelector('#actEntitySeg').onclick = (e) => {
    const b = e.target.closest('button[data-value]');
    if (!b || b.dataset.value === appState.activityEntity) return;
    appState.activityEntity = b.dataset.value;
    appState.page = 0;
    appState.sort = 'at';
    appState.dir = -1;
    callbacks.reloadActivity();
  };

  // Debounced full-text search preserving focus and cursor position
  let searchTimer = null;
  const searchInput = container.querySelector('#actSearchInput');
  searchInput.oninput = () => {
    appState.filters.search = searchInput.value;
    appState.page = 0;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      callbacks.reloadActivity({ preserveSearchFocus: true });
    }, 220);
  };

  container.querySelector('#actToggleFiltersBtn').setAttribute('aria-expanded', String(appState.filterDrawerOpen));
  container.querySelector('#actToggleFiltersBtn').onclick = () => {
    appState.filterDrawerOpen = !appState.filterDrawerOpen;
    renderActivity(container, callbacks);
  };

  container.querySelector('#actExportViewBtn').onclick = () => {
    openExportDialog({ scope_kind: 'filtered_view' });
  };

  if (appState.filterDrawerOpen) {
    container.querySelector('#fltModel').onchange = (e) => {
      appState.filters.model = e.target.value;
      appState.page = 0;
      callbacks.onFiltersChanged();
    };
    if (container.querySelector('#fltModelScope')) {
      container.querySelector('#fltModelScope').onchange = (e) => {
        appState.filters.modelScope = e.target.value;
        appState.page = 0;
        callbacks.onFiltersChanged();
      };
    }
    container.querySelector('#fltOrigin').onchange = (e) => {
      appState.filters.origin = e.target.value;
      appState.page = 0;
      callbacks.onFiltersChanged();
    };
    container.querySelector('#fltStatus').onchange = (e) => {
      appState.filters.status = e.target.value;
      appState.page = 0;
      callbacks.onFiltersChanged();
    };
    container.querySelector('#fltToolCat').onchange = (e) => {
      appState.filters.toolCategory = e.target.value;
      appState.page = 0;
      callbacks.onFiltersChanged();
    };
    container.querySelector('#fltBookmarks').onchange = (e) => {
      appState.filters.bookmarksOnly = e.target.checked;
      appState.page = 0;
      callbacks.onFiltersChanged();
    };
    if (container.querySelector('#fltSavedSelect')) {
      container.querySelector('#fltSavedSelect').onchange = (e) => {
        const chosen = savedFilters.find((sf) => sf.name === e.target.value);
        if (chosen?.filter) {
          Object.assign(appState.filters, chosen.filter);
          appState.page = 0;
          callbacks.syncFilterControls();
          callbacks.onFiltersChanged();
        }
      };
    }
    container.querySelector('#fltSaveCurrentBtn').onclick = async () => {
      const name = window.prompt('Save current filter configuration as:');
      if (!name || !name.trim()) return;
      try {
        await apiPost('/api/v2/settings', { action: 'save_filter', name: name.trim(), filter: { ...appState.filters } });
        appState.settingsData = await apiGet('/api/v2/settings');
        showToast(`Saved filter "${name.trim()}"`);
        renderActivity(container, callbacks);
      } catch (err) {
        showToast(`Failed to save filter: ${err.message}`);
      }
    };
    container.querySelector('#fltResetAllBtn').onclick = () => {
      Object.assign(appState.filters, {
        model: '',
        modelScope: 'matching_steps',
        origin: '',
        status: '',
        effort: '',
        toolCategory: '',
        toolName: '',
        bookmarksOnly: false,
        tag: '',
        manualOutcome: '',
        search: '',
      });
      appState.page = 0;
      callbacks.onFiltersChanged();
    };
  }

  // Sorting buttons
  container.querySelectorAll('[data-sort-col]').forEach((btn) => {
    btn.onclick = () => {
      const col = btn.dataset.sortCol;
      if (appState.sort === col) {
        appState.dir = -appState.dir;
      } else {
        appState.sort = col;
        appState.dir = ['text', 'model', 'project', 'name', 'category'].includes(col) ? 1 : -1;
      }
      appState.page = 0;
      callbacks.reloadActivity();
    };
  });

  // Pagination
  container.querySelector('#actPrevPageBtn').onclick = () => {
    if (appState.page > 0) {
      appState.page -= 1;
      callbacks.reloadActivity();
    }
  };
  container.querySelector('#actNextPageBtn').onclick = () => {
    appState.page += 1;
    callbacks.reloadActivity();
  };

  // Multi-select checkboxes & Shift-range selection
  const pageCb = container.querySelector('#selectPageTurnsCb');
  if (pageCb) {
    pageCb.onchange = () => {
      const turns = act?.turns || [];
      turns.forEach((t) => {
        if (pageCb.checked) appState.selectedTurnIds.add(t.id);
        else appState.selectedTurnIds.delete(t.id);
      });
      renderActivity(container, callbacks);
    };
  }

  container.querySelectorAll('.turn-select-cb').forEach((cb) => {
    cb.onclick = (e) => {
      e.stopPropagation();
      const tid = cb.dataset.turnId;
      const idx = Number(cb.dataset.idx);
      const turns = act?.turns || [];
      if (e.shiftKey && appState.lastClickedTurnIndex !== null) {
        const lo = Math.min(idx, appState.lastClickedTurnIndex);
        const hi = Math.max(idx, appState.lastClickedTurnIndex);
        for (let i = lo; i <= hi; i += 1) {
          if (turns[i]) {
            if (cb.checked) appState.selectedTurnIds.add(turns[i].id);
            else appState.selectedTurnIds.delete(turns[i].id);
          }
        }
      } else if (cb.checked) {
        appState.selectedTurnIds.add(tid);
      } else {
        appState.selectedTurnIds.delete(tid);
      }
      appState.lastClickedTurnIndex = idx;
      renderActivity(container, callbacks);
    };
  });

  if (container.querySelector('#selectAllFilteredTurnsBtn')) {
    container.querySelector('#selectAllFilteredTurnsBtn').onclick = async () => {
      if (totalCount > 100 && !window.confirm(`Select all ${fmtInt(totalCount)} matching prompts across pages?`)) return;
      try {
        const allRes = await apiGet('/api/v2/turns', buildSelectionParams({ per_page: 200, page: 0, refresh: 0 }));
        (allRes.turns || []).forEach((t) => appState.selectedTurnIds.add(t.id));
        renderActivity(container, callbacks);
      } catch (err) {
        showToast(err.message);
      }
    };
  }
  if (container.querySelector('#clearSelectedTurnsBtn')) {
    container.querySelector('#clearSelectedTurnsBtn').onclick = () => {
      appState.selectedTurnIds.clear();
      renderActivity(container, callbacks);
    };
  }
  if (container.querySelector('#exportSelectedTurnsBtn')) {
    container.querySelector('#exportSelectedTurnsBtn').onclick = () => {
      const ids = Array.from(appState.selectedTurnIds);
      openExportDialog({ scope_kind: ids.length === 1 ? 'single_turn' : 'multi_turn', turn_ids: ids });
    };
  }
  if (container.querySelector('#compareSelectedTurnsBtn')) {
    container.querySelector('#compareSelectedTurnsBtn').onclick = () => {
      appState.analyticsTab = 'compare';
      callbacks.navigate('analytics');
    };
  }

  // Row clicks & keyboard Enter
  container.querySelectorAll('[data-turn-row]').forEach((row) => {
    row.onclick = (e) => {
      if (e.target.closest('[data-no-open]')) return;
      callbacks.inspectTurn(row.dataset.turnRow, false);
    };
    row.onkeydown = (e) => {
      if (e.key === 'Enter' && !e.target.closest('button,input')) {
        callbacks.inspectTurn(row.dataset.turnRow, false);
      }
    };
  });

  container.querySelectorAll('[data-drill-session]').forEach((row) => {
    const openSess = (e) => {
      if (e.target.closest('[data-no-open]')) return;
      appState.activityEntity = 'prompts';
      appState.filters.search = row.dataset.drillSession.split(':').pop() || '';
      appState.page = 0;
      callbacks.reloadActivity();
    };
    row.onclick = openSess;
    row.onkeydown = (e) => { if (e.key === 'Enter') openSess(e); };
  });

  bindCommonTurnActions(container, callbacks);
  if (hasInspector) {
    bindInspectorEvents(container.querySelector('#inlineInspectorPane'), callbacks);
  }
}

function sortBtnHtml(colKey, label) {
  const active = appState.sort === colKey;
  const arrow = active ? icon(appState.dir < 0 ? 'down' : 'up', 13) : '';
  return `<button type="button" class="sort-btn" data-sort-col="${esc(colKey)}">${esc(label)}${arrow}</button>`;
}

export function renderInspectorContentHtml() {
  const detail = appState.inspectedTurnDetail;
  if (!detail) {
    return `
      <div class="inspector-header">
        <div class="inspector-header-top">
          <strong>Loading prompt profiler…</strong>
          <button type="button" class="btn-icon" data-close-inspector="1" aria-label="Close inspector">${icon('x', 15)}</button>
        </div>
      </div>
      <div class="inspector-body"><div class="loading-panel">Reading steps and tool events…</div></div>
    `;
  }

  const detailed = appState.detailMode === 'detailed';
  const u = detail.usage || {};
  const c = detail.cost || {};
  const steps = detail.steps || [];
  const hl = detail.highlights || {};
  const ann = detail.annotation || {};
  const fullPromptText = (detail.prompt?.content_id && appState.lazyLoadedContent.get(detail.prompt.content_id))
    || detail.prompt?.text
    || detail.prompt?.preview
    || '';

  const tab = appState.inspectorTab;
  const mode = appState.timelineMode;

  let tabBodyHtml = '';
  if (tab === 'execution') {
    const spikeStep = steps.find((s) => s.id === hl.largest_context_spike_step_id);
    const maxModeVal = Math.max(
      1e-6,
      ...steps.map((s) => {
        if (mode === 'cost') return s.cost?.amount_usd || 0;
        if (mode === 'context') return s.usage?.input_tokens || 0;
        if (mode === 'timing') return s.recorded_duration_ms ?? s.observed_event_interval_ms ?? 0;
        return s.usage?.processed_tokens || 0;
      }),
    );

    tabBodyHtml = `
      ${spikeStep && hl.largest_context_spike_tokens > 0 ? `
        <div class="inline-notice accent">
          <div>
            <strong>Largest input jump (+${fmtInt(hl.largest_context_spike_tokens)} tokens on Step ${spikeStep.order + 1}):</strong>
            ${esc(spikeStep.context_correlation_note || '')}
          </div>
        </div>
      ` : ''}

      <div class="panel-header" style="margin-bottom:4px">
        <span class="small muted">Chronological steps &amp; associated tools ${infoButtonHtml('tool_attribution')}</span>
        <div class="seg" id="inspModeSeg" role="group" aria-label="Timeline bar metric">
          <button type="button" data-value="tokens" class="${mode === 'tokens' ? 'on' : ''}" aria-pressed="${mode === 'tokens'}">Tokens</button>
          <button type="button" data-value="cost" class="${mode === 'cost' ? 'on' : ''}" aria-pressed="${mode === 'cost'}">Cost</button>
          <button type="button" data-value="context" class="${mode === 'context' ? 'on' : ''}" aria-pressed="${mode === 'context'}">Context</button>
          <button type="button" data-value="timing" class="${mode === 'timing' ? 'on' : ''}" aria-pressed="${mode === 'timing'}">Timing</button>
        </div>
      </div>

      <div class="timeline-list">
        ${steps.map((st, idx) => {
          const su = st.usage || {};
          const sc = st.cost || {};
          const isExp = appState.expandedStepIds.has(st.id);
          const isSpike = st.id === hl.largest_context_spike_step_id && hl.largest_context_spike_tokens > 0;
          const isMostExp = st.id === hl.most_expensive_step_id && steps.length > 1 && sc.amount_usd > 0;
          const toolCalls = st.tool_calls || [];
          const toolLabel = toolCalls.length
            ? toolCalls.map((tc) => tc.display_name).join(' + ')
            : 'Model response';

          let rightMetric = '';
          let barInner = '';
          if (mode === 'cost') {
            const v = sc.amount_usd || 0;
            rightMetric = fmtMoney(sc.amount_usd, sc.status === 'priced' ? 'full' : 'unpriced');
            const w = Math.min(100, (v / maxModeVal) * 100);
            barInner = `<span style="width:${w.toFixed(1)}%;background:var(--chart-output)"></span>`;
          } else if (mode === 'context') {
            const inp = su.input_tokens || 0;
            const delta = st.input_delta_tokens;
            const dStr = delta == null ? '' : ` (${delta >= 0 ? '+' : ''}${fmtCompact(delta)})`;
            rightMetric = `${fmtInt(su.input_tokens)} in${dStr}`;
            const w = Math.min(100, (inp / maxModeVal) * 100);
            const cShare = inp > 0 && su.cached_input_tokens ? (su.cached_input_tokens / inp) * w : 0;
            barInner = `
              <span style="width:${cShare.toFixed(1)}%;background:var(--chart-cached)"></span>
              <span style="width:${Math.max(0, w - cShare).toFixed(1)}%;background:var(--chart-uncached)"></span>
            `;
          } else if (mode === 'timing') {
            const tVal = st.recorded_duration_ms ?? st.observed_event_interval_ms;
            const prov = st.recorded_duration_ms != null ? 'recorded' : 'derived';
            rightMetric = fmtDuration(tVal, prov);
            const w = tVal ? Math.min(100, (tVal / maxModeVal) * 100) : 0;
            barInner = `<span style="width:${w.toFixed(1)}%;background:var(--chart-reasoning)"></span>`;
          } else {
            const proc = su.processed_tokens || 0;
            rightMetric = `${fmtInt(su.processed_tokens)} tok`;
            const scale = proc > 0 ? (proc / maxModeVal) * 100 : 0;
            const cW = proc > 0 ? ((su.cached_input_tokens || 0) / proc) * scale : 0;
            const uW = proc > 0 ? ((su.uncached_input_tokens || 0) / proc) * scale : 0;
            const rW = proc > 0 ? ((su.reasoning_tokens || 0) / proc) * scale : 0;
            const oW = Math.max(0, scale - cW - uW - rW);
            barInner = `
              <span style="width:${cW.toFixed(1)}%;background:var(--chart-cached)"></span>
              <span style="width:${uW.toFixed(1)}%;background:var(--chart-uncached)"></span>
              <span style="width:${oW.toFixed(1)}%;background:var(--chart-output)"></span>
              <span style="width:${rW.toFixed(1)}%;background:var(--chart-reasoning)"></span>
            `;
          }

          return `
            <div class="step-card ${isSpike ? 'highlight-spike' : ''}">
              <div class="step-summary" data-toggle-step="${esc(st.id)}" tabindex="0" role="button" aria-expanded="${isExp}">
                <div class="step-row-top">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                    <strong>#${idx + 1} ${esc(toolLabel)}</strong>
                    <span class="tag">${esc(prettyModel(st.raw_model))}</span>
                    ${isSpike ? `<span class="tag tag-accent">Largest jump</span>` : ''}
                    ${isMostExp ? `<span class="tag">Highest cost</span>` : ''}
                  </div>
                  <strong>${esc(rightMetric)}</strong>
                </div>
                <div class="step-bar-track">${barInner}</div>
                <div class="small muted" style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px">
                  <span>In: ${fmtInt(su.input_tokens)} (${fmtInt(su.cached_input_tokens)} cached) · Out: ${fmtInt(su.output_tokens)}${su.reasoning_tokens != null ? ` (${fmtInt(su.reasoning_tokens)} reason)` : ''}</span>
                  <span>${fmtMoney(sc.amount_usd, sc.status === 'priced' ? 'full' : 'unpriced')} · ${isExp ? 'Hide details ▲' : 'Inspect ▼'}</span>
                </div>
              </div>

              ${isExp ? `
                <div class="step-details">
                  <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px">
                    <span class="small muted">Step ID: <code>${esc(st.id)}</code> · Reconciliation: <code>${esc(su.reconciliation_status)}</code></span>
                    <button type="button" class="btn btn-sm" data-export-step="${esc(st.id)}">Export step</button>
                  </div>

                  ${st.context_correlation_note ? `<p class="small">${esc(st.context_correlation_note)}</p>` : ''}

                  ${detailed && sc.trace ? `
                    <div class="small muted">
                      Pricing trace: <code>${esc(sc.trace.price_record_id || sc.status)}</code> · Tier: <code>${esc(sc.trace.tier_applied || 'n/a')}</code>
                      ${sc.trace.rates_per_million ? ` · Rates/1M: $${esc(sc.trace.rates_per_million.input)} in / $${esc(sc.trace.rates_per_million.cached)} cache / $${esc(sc.trace.rates_per_million.output)} out` : ''}
                    </div>
                  ` : ''}

                  ${st.assistant_message?.availability === 'present' ? `
                    <div>
                      <strong class="small">Recorded assistant reply:</strong>
                      <pre class="code-block">${esc(
                        (st.assistant_message.content_id && appState.lazyLoadedContent.get(st.assistant_message.content_id))
                        || st.assistant_message.inline_content
                        || st.assistant_message.preview
                        || ''
                      )}</pre>
                      ${st.assistant_message.inline_truncated && !appState.lazyLoadedContent.has(st.assistant_message.content_id) ? `
                        <button type="button" class="btn btn-sm" style="margin-top:4px" data-load-content="${esc(st.assistant_message.content_id)}">Load full reply (${fmtInt(st.assistant_message.char_length)} chars)</button>
                      ` : ''}
                    </div>
                  ` : ''}

                  ${toolCalls.length ? `
                    <div style="display:flex;flex-direction:column;gap:8px">
                      <strong class="small">Associated tool calls (${toolCalls.length}) — shared step token record:</strong>
                      ${toolCalls.map((tc) => renderToolCallDrawerHtml(tc)).join('')}
                    </div>
                  ` : `<p class="small muted">No tool calls attached to this step.</p>`}
                </div>
              ` : ''}
            </div>
          `;
        }).join('') || `<div class="empty-state">No recorded model steps for this prompt.</div>`}
      </div>

      ${detail.orphan_tool_calls?.length ? `
        <div class="panel" style="padding:10px 12px">
          <strong class="small">Unmatched / orphan tool calls (${detail.orphan_tool_calls.length} — no step usage record followed):</strong>
          <div style="display:flex;flex-direction:column;gap:8px;margin-top:6px">
            ${detail.orphan_tool_calls.map((tc) => renderToolCallDrawerHtml(tc)).join('')}
          </div>
        </div>
      ` : ''}

      ${detail.unmatched_tool_results?.length ? `
        <div class="panel" style="padding:10px 12px">
          <strong class="small">Unmatched tool results (${detail.unmatched_tool_results.length}):</strong>
          ${detail.unmatched_tool_results.map((r) => `
            <div class="small muted" style="margin-top:4px"><code>${esc(r.id)}</code> (${esc(r.association_kind)}) · ${fmtBytes(r.byte_length)} · ${esc(r.preview)}</div>
          `).join('')}
        </div>
      ` : ''}
    `;
  } else if (tab === 'context') {
    const win = detail.context_window;
    const peakIn = u.peak_input_tokens;
    const maxStIn = Math.max(1, win || 0, ...steps.map((s) => s.usage?.input_tokens || 0));

    tabBodyHtml = `
      <div class="inline-notice">
        <div>
          <strong>Single-request peak vs cumulative processed:</strong>
          Peak single-request input was <strong>${fmtInt(peakIn)} tokens</strong>${u.peak_occupancy_ratio != null ? ` (${fmtPct(u.peak_occupancy_ratio)} of ${fmtInt(win)} window)` : ' (context window capacity not recorded by source)'},
          while cumulative processed tokens across all ${steps.length} step(s) totaled <strong>${fmtInt(u.processed_tokens)} tokens</strong>.
        </div>
      </div>

      <div style="display:flex;flex-direction:column;gap:8px">
        ${steps.map((st, idx) => {
          const inp = st.usage?.input_tokens;
          const cached = st.usage?.cached_input_tokens || 0;
          const totalW = inp != null ? Math.min(100, (inp / maxStIn) * 100) : 0;
          const cachedW = inp && inp > 0 ? (cached / inp) * totalW : 0;
          const occStr = st.occupancy_ratio != null ? ` (${fmtPct(st.occupancy_ratio)} window)` : '';
          return `
            <div>
              <div class="small" style="display:flex;justify-content:space-between">
                <span>Step #${idx + 1} · ${esc(prettyModel(st.raw_model))}</span>
                <span><strong>${fmtInt(inp)}</strong> input${esc(occStr)}</span>
              </div>
              <div class="step-bar-track" style="height:8px;margin-top:3px">
                <span style="width:${cachedW.toFixed(1)}%;background:var(--chart-cached)"></span>
                <span style="width:${Math.max(0, totalW - cachedW).toFixed(1)}%;background:var(--chart-uncached)"></span>
              </div>
            </div>
          `;
        }).join('')}
      </div>
    `;
  } else {
    // Details, Provenance & Local User Annotations
    tabBodyHtml = `
      <form id="inspAnnotationForm" class="panel" style="padding:12px 14px;background:var(--surface-subtle);display:flex;flex-direction:column;gap:10px">
        <strong style="font-size:14px">Task assessment and local notes</strong>
        <div class="form-grid">
          <div class="form-field">
            <label for="annOutcomeSelect">User-assessed task outcome</label>
            <select id="annOutcomeSelect" style="max-width:100%">
              ${[
                ['not_assessed', 'Not assessed'],
                ['succeeded', 'Succeeded'],
                ['partial', 'Partially succeeded'],
                ['failed', 'Failed / wrong result'],
                ['aborted', 'Stopped intentionally'],
              ].map(([val, lbl]) => `<option value="${val}" ${ann.manual_outcome === val ? 'selected' : ''}>${lbl}</option>`).join('')}
            </select>
          </div>
          <div class="form-field">
            <label for="annTagsInput">Tags (comma-separated)</label>
            <input type="text" id="annTagsInput" value="${esc((ann.tags || []).join(', '))}" placeholder="refactor, investigation, bugfix">
          </div>
        </div>
        <div class="form-field">
          <label for="annNotesInput">Private local notes</label>
          <textarea id="annNotesInput" rows="3" placeholder="What made this task expensive or effective?">${esc(ann.notes || '')}</textarea>
        </div>
        <div style="display:flex;justify-content:flex-end">
          <button type="button" class="btn btn-primary btn-sm" id="saveAnnotationBtn">Save annotation</button>
        </div>
      </form>

      <div class="panel" style="padding:12px 14px">
        <strong style="font-size:14px;display:block;margin-bottom:6px">Provenance &amp; source capabilities</strong>
        <div class="small muted" style="display:flex;flex-direction:column;gap:4px">
          <div>Canonical Turn ID: <code>${esc(detail.id)}</code></div>
          <div>Session ID: <code>${esc(detail.session_id)}</code> · Origin: <code>${esc(detail.origin)}</code></div>
          <div>Elapsed provenance: <code>${esc(detail.elapsed_provenance)}</code> · First-token provenance: <code>${esc(detail.first_token_provenance)}</code></div>
          <div>Pricing coverage: ${fmtInt(c.priced_steps)} of ${fmtInt(c.total_steps)} steps (${esc(c.status)})</div>
          ${detail.diagnostics?.length ? `<div>Diagnostics: <code>${esc(detail.diagnostics.join(', '))}</code></div>` : ''}
        </div>
      </div>
    `;
  }

  return `
    <div class="inspector-header">
      <div class="inspector-header-top">
        <div style="min-width:0">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:3px">
            <span class="tag">${esc(prettyProvider(detail.provider_id))}</span>
            <span class="tag">${esc(detail.project_name)}</span>
            ${detail.effort ? `<span class="tag">Effort: ${esc(detail.effort)}</span>` : ''}
            ${detail.is_stale ? `<span class="tag tag-warning">Stale last-good scan</span>` : ''}
          </div>
          <span class="small muted">${esc(fmtDate(detail.started_at))} · ${esc((detail.models || []).map(prettyModel).join(', '))}</span>
        </div>

        <div style="display:flex;align-items:center;gap:6px;flex-shrink:0">
          <button type="button" class="btn-icon" id="inspBookmarkBtn" title="${ann.bookmark ? 'Remove bookmark' : 'Bookmark prompt'}" aria-pressed="${Boolean(ann.bookmark)}" style="${ann.bookmark ? 'color:var(--warning)' : ''}">
            ${icon('star', 15)}
          </button>
          <button type="button" class="btn btn-sm" id="inspCopyAiBtn" title="Copy redacted Markdown report for AI analysis">
            ${icon('copy', 13)}<span>Copy for AI</span>
          </button>
          <button type="button" class="btn btn-sm btn-primary" id="inspExportBtn">
            ${icon('download', 13)}<span>Export</span>
          </button>
          <button type="button" class="btn-icon" data-close-inspector="1" aria-label="Close inspector">${icon('x', 15)}</button>
        </div>
      </div>
    </div>

    <div class="inspector-body">
      <div class="prompt-box">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
          <span class="small muted">Original prompt (${esc(detail.prompt?.availability || 'present')}${detail.prompt?.char_length ? ` · ${fmtInt(detail.prompt.char_length)} chars` : ''})</span>
          <div style="display:flex;gap:6px">
            ${detail.prompt?.inline_truncated && !appState.lazyLoadedContent.has(detail.prompt.content_id) ? `
              <button type="button" class="link-btn small" data-load-content="${esc(detail.prompt.content_id)}">Load full (${fmtBytes(detail.prompt.byte_length)})</button>
            ` : ''}
            <button type="button" class="link-btn small" id="inspExpandPromptBtn">${appState.promptExpanded ? 'Collapse' : 'Expand'}</button>
            <button type="button" class="link-btn small" id="inspCopyPromptBtn">Copy text</button>
          </div>
        </div>
        <pre class="prompt-pre ${appState.promptExpanded ? 'expanded' : ''}">${esc(fullPromptText)}</pre>
      </div>

      <div class="inspector-stats">
        <div class="mini-stat"><small>Processed</small><b>${esc(fmtCompact(u.processed_tokens))}</b></div>
        <div class="mini-stat"><small>API equiv.</small><b>${esc(fmtMoney(c.amount_usd, c.status))}</b></div>
        <div class="mini-stat"><small>Steps · Tools</small><b>${fmtInt(detail.step_count)} · ${fmtInt(detail.tool_call_count)}</b></div>
        <div class="mini-stat"><small>Cache reuse</small><b>${esc(fmtPct(u.cache_hit_ratio))}</b></div>
        <div class="mini-stat"><small>Peak input</small><b>${esc(fmtCompact(u.peak_input_tokens))}${u.peak_occupancy_ratio != null ? ` (${fmtPct(u.peak_occupancy_ratio)})` : ''}</b></div>
        <div class="mini-stat"><small>Duration</small><b>${esc(fmtDuration(detail.elapsed_ms, detail.elapsed_provenance))}</b></div>
      </div>

      <div class="seg" id="inspTabSeg" role="group" aria-label="Inspector section">
        <button type="button" data-value="execution" class="${tab === 'execution' ? 'on' : ''}" aria-pressed="${tab === 'execution'}">Execution</button>
        <button type="button" data-value="context" class="${tab === 'context' ? 'on' : ''}" aria-pressed="${tab === 'context'}">Context</button>
        <button type="button" data-value="details" class="${tab === 'details' ? 'on' : ''}" aria-pressed="${tab === 'details'}">Details &amp; notes</button>
      </div>

      ${tabBodyHtml}
    </div>
  `;
}

function renderToolCallDrawerHtml(tc) {
  const argsLoaded = tc.args_content_id ? appState.lazyLoadedContent.get(tc.args_content_id) : null;
  const argsText = argsLoaded ?? tc.inline_arguments;
  const results = tc.results || [];

  return `
    <div class="tool-call-item">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <strong><code>${esc(tc.original_name)}</code></strong>
          <span class="tag">${esc(tc.category)}</span>
          <span class="small muted">(${esc(tc.association_kind)})</span>
          ${tc.duration_ms != null ? `<span class="small muted">· ${esc(fmtDuration(tc.duration_ms))}</span>` : ''}
          ${tc.status === 'error' ? `<span class="tag tag-danger">Error</span>` : ''}
        </div>
        <button type="button" class="btn btn-sm" data-export-tool="${esc(tc.id)}">Export tool</button>
      </div>

      ${tc.target_preview ? `<div class="small" style="margin-top:4px">Target: <code>${esc(tc.target_preview)}</code></div>` : ''}

      <details style="margin-top:6px">
        <summary class="small link-btn" style="cursor:pointer">
          Arguments &amp; results (${esc(tc.results_availability)}${results[0]?.byte_length != null ? ` · ${fmtBytes(results[0].byte_length)}` : ''})
        </summary>
        <div style="margin-top:6px;display:flex;flex-direction:column;gap:6px">
          ${argsText ? `
            <div>
              <span class="small muted">Arguments:</span>
              <pre class="code-block">${esc(argsText)}</pre>
            </div>
          ` : ''}
          ${tc.arguments_inline_truncated && !argsLoaded && tc.args_content_id ? `
            <button type="button" class="btn btn-sm" data-load-content="${esc(tc.args_content_id)}">Load full arguments (${fmtBytes(tc.arguments_byte_length)})</button>
          ` : ''}

          ${results.length ? results.map((r) => {
            const rLoaded = r.content_id ? appState.lazyLoadedContent.get(r.content_id) : null;
            const rBody = rLoaded ?? r.inline_content ?? r.preview;
            return `
              <div>
                <span class="small muted">Result <code>${esc(r.id)}</code> · Exit code: ${r.exit_code != null ? esc(r.exit_code) : 'not recorded'} · Size: ${fmtBytes(r.byte_length)}</span>
                <pre class="code-block">${esc(rBody || '')}</pre>
                ${r.inline_truncated && !rLoaded && r.content_id ? `
                  <button type="button" class="btn btn-sm" style="margin-top:4px" data-load-content="${esc(r.content_id)}">Load full output (${fmtBytes(r.byte_length)})</button>
                ` : ''}
              </div>
            `;
          }).join('') : `<p class="small muted">Tool output: ${esc(tc.results_availability)}.</p>`}
        </div>
      </details>
    </div>
  `;
}

export function bindInspectorEvents(root, callbacks) {
  if (!root) return;
  const detail = appState.inspectedTurnDetail;

  root.querySelectorAll('[data-close-inspector]').forEach((btn) => {
    btn.onclick = () => callbacks.closeInspector();
  });

  if (!detail) return;

  root.querySelector('#inspCopyAiBtn').onclick = () => copyTurnForAiAnalysis(detail.id);
  root.querySelector('#inspExportBtn').onclick = () => openExportDialog({ scope_kind: 'single_turn', turn_ids: [detail.id] });
  root.querySelector('#inspExpandPromptBtn').onclick = () => {
    appState.promptExpanded = !appState.promptExpanded;
    callbacks.rerenderInspectorOnly();
  };
  root.querySelector('#inspCopyPromptBtn').onclick = () => {
    const txt = (detail.prompt?.content_id && appState.lazyLoadedContent.get(detail.prompt.content_id))
      || detail.prompt?.text
      || detail.prompt?.preview
      || '';
    copyTextToClipboard(txt, 'Copied prompt text');
  };

  root.querySelector('#inspBookmarkBtn').onclick = async () => {
    const nextBm = !detail.annotation?.bookmark;
    try {
      const resp = await apiPost('/api/v2/annotations', { turn_id: detail.id, bookmark: nextBm });
      detail.annotation = resp.annotation;
      showToast(nextBm ? 'Bookmarked prompt' : 'Removed bookmark');
      callbacks.rerenderInspectorOnly();
      if (appState.view === 'activity') callbacks.reloadActivity({ quiet: true });
    } catch (err) {
      showToast(err.message);
    }
  };

  root.querySelector('#inspTabSeg').onclick = (e) => {
    const b = e.target.closest('button[data-value]');
    if (!b) return;
    appState.inspectorTab = b.dataset.value;
    callbacks.rerenderInspectorOnly();
  };

  if (root.querySelector('#inspModeSeg')) {
    root.querySelector('#inspModeSeg').onclick = (e) => {
      const b = e.target.closest('button[data-value]');
      if (!b) return;
      appState.timelineMode = b.dataset.value;
      callbacks.rerenderInspectorOnly();
    };
  }

  root.querySelectorAll('[data-toggle-step]').forEach((el) => {
    const toggle = () => {
      const sid = el.dataset.toggleStep;
      if (appState.expandedStepIds.has(sid)) appState.expandedStepIds.delete(sid);
      else appState.expandedStepIds.add(sid);
      callbacks.rerenderInspectorOnly();
    };
    el.onclick = toggle;
    el.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        toggle();
      }
    };
  });

  root.querySelectorAll('[data-load-content]').forEach((btn) => {
    btn.onclick = async () => {
      const cid = btn.dataset.loadContent;
      btn.disabled = true;
      btn.textContent = 'Loading…';
      try {
        const res = await apiGet(`/api/v2/content/${encodeURIComponent(cid)}`);
        if (res?.content?.content != null) {
          appState.lazyLoadedContent.set(cid, res.content.content);
          callbacks.rerenderInspectorOnly();
        }
      } catch (err) {
        showToast(`Could not load content: ${err.message}`);
        btn.disabled = false;
      }
    };
  });

  if (root.querySelector('#saveAnnotationBtn')) {
    root.querySelector('#saveAnnotationBtn').onclick = async () => {
      const outcome = root.querySelector('#annOutcomeSelect').value;
      const tags = root.querySelector('#annTagsInput').value.split(',').map((s) => s.trim()).filter(Boolean);
      const notes = root.querySelector('#annNotesInput').value;
      try {
        const resp = await apiPost('/api/v2/annotations', {
          turn_id: detail.id,
          manual_outcome: outcome,
          tags,
          notes,
        });
        detail.annotation = resp.annotation;
        showToast('Saved local annotation');
        callbacks.rerenderInspectorOnly();
        if (appState.view === 'activity') callbacks.reloadActivity({ quiet: true });
      } catch (err) {
        showToast(`Failed to save annotation: ${err.message}`);
      }
    };
  }

  bindCommonTurnActions(root, callbacks);
}

/* ==========================================================================
   3. ANALYTICS VIEW (10 FOCUSED SUB-TABS)
   ========================================================================== */
export function renderAnalytics(container, callbacks) {
  const an = appState.analyticsData;
  const toolsAn = appState.toolsAnalyticsData;
  const tab = appState.analyticsTab;

  const tabs = [
    ['projects', 'Projects'],
    ['models', 'Models'],
    ['providers', 'Providers'],
    ['tools', 'Tools'],
    ['context', 'Context'],
    ['timing', 'Timing'],
    ['pricing', 'Pricing simulator'],
    ['quotas', 'Quotas'],
    ['patterns', 'Patterns'],
    ['compare', 'Compare'],
  ];

  let bodyHtml = '';
  if (!an) {
    bodyHtml = `<div class="loading-panel">Loading analytics…</div>`;
  } else if (tab === 'projects') {
    const projs = an.projects || [];
    const unassigned = projs.find((p) => p.is_unknown);
    const byModel = projs.length === 1 && Boolean(unassigned);
    const canAssign = unassigned?.provider_ids.includes('antigravity');
    const barRows = (byModel ? an.models || [] : projs).map((item) => ({
      label: byModel ? prettyModel(item.raw_model) : item.display_name,
      tokens: item.totals?.processed_tokens,
      cost: item.totals?.cost_usd,
      pricing: item.totals?.pricing_status,
      count: byModel ? item.totals?.total_steps : item.totals?.distinct_turns,
      clickId: byModel ? item.raw_model : item.project_id,
    }));
    bodyHtml = `
      <div class="panel-header">
        <div>
          <h2 class="section-title">${byModel ? 'Token usage by model' : 'Which projects use the most tokens?'}</h2>
          <p class="small muted">${byModel
            ? 'No single workspace could be identified for these sessions. Select a model to see its prompts.'
            : 'Processed tokens by workspace. Select a project to see its prompts.'}</p>
        </div>
        <div style="display:flex;gap:8px">
          <button type="button" class="btn btn-sm" id="anWeeklyReportBtn">Weekly report</button>
          <button type="button" class="btn btn-sm" id="anMonthlyReportBtn">Monthly report</button>
        </div>
      </div>

      <div class="panel" style="margin-bottom:16px">
        ${renderHorizontalDistribution(barRows, {
          labelKey: 'label',
          valueKey: 'tokens',
          secondaryFn: (r) => `${fmtInt(r.count)} ${byModel ? 'steps' : 'prompts'} · ${fmtMoney(r.cost, r.pricing)}`,
          clickAttr: byModel ? 'data-drill-model' : 'data-drill-project',
        })}
      </div>

      <div class="panel panel-tight">
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Project</th>
                <th>Providers</th>
                <th class="num">Prompts</th>
                <th class="num">Steps</th>
                <th class="num">Tool calls</th>
                <th class="num">Processed tokens</th>
                <th class="num">Cache reuse</th>
                <th class="num">API equiv.</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              ${projs.map((p) => `
                <tr>
                  <td>
                    <button type="button" class="link-btn" data-drill-project="${esc(p.project_id)}" style="font-weight:600;text-decoration:none">${esc(p.display_name)}</button>
                    ${p.is_unknown ? `<span class="prompt-meta">Workspace unavailable or ambiguous</span>
                      ${canAssign ? '<button class="link-btn small" id="assignUnknown">Assign Antigravity sessions</button>' : ''}` : ''}
                  </td>
                  <td>${esc(p.provider_ids.map(prettyProvider).join(', '))}</td>
                  <td class="num">${fmtInt(p.totals.distinct_turns)}</td>
                  <td class="num">${fmtInt(p.totals.total_steps)}</td>
                  <td class="num">${fmtInt(p.totals.tool_calls)}</td>
                  <td class="num">${fmtInt(p.totals.processed_tokens)}</td>
                  <td class="num">${fmtPct(p.totals.cache_hit_ratio)}</td>
                  <td class="num"><strong>${fmtMoney(p.totals.cost_usd, p.totals.pricing_status)}</strong></td>
                  <td class="num">
                    <button type="button" class="btn btn-sm" data-export-project="${esc(p.project_id)}">Export</button>
                  </td>
                </tr>
              `).join('') || `<tr><td colspan="9" class="empty-state">No project activity in selection.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
      ${an.totals?.coverage?.unpriced_steps > 0 ? `
        <p class="small muted pricing-footnote">* API estimates exclude ${fmtInt(an.totals.coverage.unpriced_steps)} unpriced steps.</p>` : ''}
    `;
  } else if (tab === 'models') {
    const models = an.models || [];
    const barRows = models.map((m) => ({
      label: prettyModel(m.raw_model),
      tokens: m.totals?.processed_tokens,
      pricing: m.totals?.pricing_status,
      cost: m.totals?.cost_usd,
      steps: m.totals?.total_steps || 0,
      clickId: m.raw_model,
    }));
    bodyHtml = `
      <div style="margin-bottom:12px">
        <h2 class="section-title">How do models and reasoning effort compare?</h2>
        <p class="small muted">Mixed-model turns split step counts and token usage accurately by response step; distinct prompt memberships are shown separately.</p>
      </div>
      <div class="panel" style="margin-bottom:16px">
        ${renderHorizontalDistribution(barRows, {
          labelKey: 'label',
          valueKey: 'tokens',
          secondaryFn: (r) => `${fmtInt(r.steps)} steps · ${fmtMoney(r.cost, r.pricing)}`,
          color: 'var(--chart-uncached)',
          clickAttr: 'data-drill-model',
        })}
      </div>
      <div class="panel panel-tight">
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Model</th>
                <th>Providers</th>
                <th class="num">Prompts touched</th>
                <th class="num">Steps</th>
                <th class="num">Input</th>
                <th class="num">Output (incl. reason)</th>
                <th class="num">Reasoning</th>
                <th class="num">Cache reuse</th>
                <th class="num">API equiv.</th>
              </tr>
            </thead>
            <tbody>
              ${models.map((m) => `
                <tr>
                  <td><button type="button" class="link-btn" data-drill-model="${esc(m.raw_model)}" style="font-weight:600;text-decoration:none">${esc(prettyModel(m.raw_model))}</button></td>
                  <td>${esc(m.providers.map(prettyProvider).join(', '))}</td>
                  <td class="num">${fmtInt(m.turn_memberships)}</td>
                  <td class="num">${fmtInt(m.totals.total_steps)}</td>
                  <td class="num">${fmtInt(m.totals.input_tokens)}</td>
                  <td class="num">${fmtInt(m.totals.output_tokens)}</td>
                  <td class="num">${fmtInt(m.totals.reasoning_tokens)}</td>
                  <td class="num">${fmtPct(m.totals.cache_hit_ratio)}</td>
                  <td class="num"><strong>${fmtMoney(m.totals.cost_usd, m.totals.pricing_status)}</strong></td>
                </tr>
              `).join('') || `<tr><td colspan="9" class="empty-state">No model records in selection.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;
  } else if (tab === 'providers') {
    const provs = an.providers || [];
    bodyHtml = `
      <div style="margin-bottom:12px">
        <h2 class="section-title">How does usage vary by provider?</h2>
        <p class="small muted">${esc(an.subagent_disclosure?.rollup_rule || '')}</p>
      </div>
      <div class="compare-grid" style="margin-bottom:16px">
        ${provs.map((p) => `
          <div class="panel">
            <div class="panel-header">
              <h3 style="font-size:16px">${esc(p.display_name)}</h3>
              <button type="button" class="btn btn-sm" data-drill-provider="${esc(p.provider_id)}">Filter Activity</button>
            </div>
            <div class="kv-list">
              <div class="kv-row"><span>Prompts</span><strong>${fmtInt(p.totals.distinct_turns)}</strong></div>
              <div class="kv-row"><span>Model steps</span><strong>${fmtInt(p.totals.total_steps)}</strong></div>
              <div class="kv-row"><span>Tool calls</span><strong>${fmtInt(p.totals.tool_calls)}</strong></div>
              <div class="kv-row"><span>Processed tokens</span><strong>${fmtInt(p.totals.processed_tokens)}</strong></div>
              <div class="kv-row"><span>Cache reuse</span><strong>${fmtPct(p.totals.cache_hit_ratio)}</strong></div>
              <div class="kv-row"><span>API equivalent</span><strong>${fmtMoney(p.totals.cost_usd, p.totals.pricing_status)}</strong></div>
            </div>
            <hr style="border:none;border-top:1px solid var(--border);margin:12px 0">
            <div class="small muted">
              <strong>Recorded source capabilities:</strong>
              ${Object.entries(p.capabilities || {}).map(([k, v]) => `<div>${esc(k)}: <code>${esc(v)}</code></div>`).join('')}
            </div>
          </div>
        `).join('')}
      </div>
    `;
  } else if (tab === 'tools') {
    if (!toolsAn) {
      bodyHtml = `<div class="loading-panel">Loading tool profiler analytics…</div>`;
    } else {
      const ts = toolsAn.summary;
      const catRows = (toolsAn.by_category || []).map((c) => ({
        label: c.key,
        calls: c.call_count,
        errs: c.error_count,
        clickId: c.key,
      }));
      bodyHtml = `
        <div style="margin-bottom:12px">
          <h2 class="section-title">What operations did the agents run?</h2>
          <p class="small muted">${esc(toolsAn.attribution_notice)}</p>
        </div>

        <div class="metrics-grid">
          <div class="metric-card"><div class="metric-label">Tool calls</div><div class="metric-value">${fmtInt(ts.total_calls)}</div><div class="metric-sub">${fmtInt(ts.unique_tool_names)} unique tools · ${fmtInt(ts.unique_categories)} categories</div></div>
          <div class="metric-card"><div class="metric-label">Recorded results</div><div class="metric-value">${fmtInt(ts.total_results)}</div><div class="metric-sub">Median size: ${fmtBytes(ts.result_size_distribution_bytes?.median)} (n=${fmtInt(ts.result_size_distribution_bytes?.sample_count)})</div></div>
          <div class="metric-card"><div class="metric-label">Recorded errors</div><div class="metric-value">${fmtInt(ts.recorded_error_count)}</div><div class="metric-sub">Orphan calls: ${fmtInt(ts.orphan_call_count)} · Unmatched results: ${fmtInt(ts.unmatched_result_count)}</div></div>
          <div class="metric-card"><div class="metric-label">Tool runtime</div><div class="metric-value">${fmtDuration(ts.duration_distribution_ms?.median)}</div><div class="metric-sub">Median (p95: ${fmtDuration(ts.duration_distribution_ms?.p95)}, n=${fmtInt(ts.duration_distribution_ms?.sample_count)})</div></div>
        </div>

        <div class="overview-charts">
          <div class="panel">
            <h3 class="section-title" style="margin-bottom:10px">Calls by category</h3>
            ${renderHorizontalDistribution(catRows, {
              labelKey: 'label',
              valueKey: 'calls',
              secondaryFn: (r) => (r.errs ? `${r.errs} error(s)` : '0 recorded errors'),
              color: 'var(--chart-output)',
              clickAttr: 'data-drill-toolcat',
            })}
          </div>

          <div class="panel">
            <h3 class="section-title" style="margin-bottom:10px">Repeated exact targets &amp; commands</h3>
            ${toolsAn.repeated_targets?.length ? `
              <div class="kv-list">
                ${toolsAn.repeated_targets.slice(0, 8).map((rt) => `
                  <div class="kv-row" style="align-items:flex-start">
                    <div style="min-width:0;flex:1">
                      <code class="small" style="word-break:break-all">${esc(rt.target_preview)}</code>
                      <div class="small muted">${esc(rt.tool_names.join(', '))} · ${rt.distinct_turns} turn(s)</div>
                    </div>
                    <div style="display:flex;align-items:center;gap:6px;flex-shrink:0">
                      <strong>${fmtInt(rt.count)}×</strong>
                      ${rt.turn_ids?.[0] ? `<button type="button" class="btn btn-sm" data-open-turn="${esc(rt.turn_ids[0])}">Inspect</button>` : ''}
                    </div>
                  </div>
                `).join('')}
              </div>
            ` : `<div class="empty-state">No repeated targets in this selection.</div>`}
          </div>
        </div>

        <div class="panel panel-tight">
          <div class="table-toolbar"><h3 class="section-title">Original tool names</h3></div>
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Original tool name</th>
                  <th>Category</th>
                  <th class="num">Calls</th>
                  <th class="num">Prompts</th>
                  <th class="num">Errors</th>
                  <th class="num">Median duration</th>
                  <th class="num">Median result size</th>
                </tr>
              </thead>
              <tbody>
                ${(toolsAn.by_tool || []).map((t) => `
                  <tr>
                    <td><code>${esc(t.original_name)}</code></td>
                    <td><span class="tag">${esc(t.category)}</span></td>
                    <td class="num">${fmtInt(t.call_count)}</td>
                    <td class="num">${fmtInt(t.distinct_turns)}</td>
                    <td class="num">${fmtInt(t.error_count)}</td>
                    <td class="num">${fmtDuration(t.median_duration_ms)}</td>
                    <td class="num">${fmtBytes(t.median_result_bytes)}</td>
                  </tr>
                `).join('') || `<tr><td colspan="7" class="empty-state">No tool calls recorded.</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      `;
    }
  } else if (tab === 'context') {
    const ctx = an.context || {};
    const stepDist = an.distributions?.step_input_tokens || {};
    const occBuckets = ctx.occupancy_buckets || {};
    const occRows = [
      { label: 'Under 25% of window', count: occBuckets.lt_25 || 0 },
      { label: '25% – 50% of window', count: occBuckets['25_to_50'] || 0 },
      { label: '50% – 75% of window', count: occBuckets['50_to_75'] || 0 },
      { label: '75% – 90% of window', count: occBuckets['75_to_90'] || 0 },
      { label: '90%+ of window', count: occBuckets.gte_90 || 0 },
      { label: 'Context window not recorded', count: occBuckets.window_unknown || 0 },
    ];
    bodyHtml = `
      <div style="margin-bottom:12px">
        <h2 class="section-title">Which requests used the most context?</h2>
        <p class="small muted">${esc(ctx.distinction_note || '')}</p>
      </div>
      <div class="metrics-grid">
        <div class="metric-card"><div class="metric-label">Peak single-request input ${infoButtonHtml('peak_context')}</div><div class="metric-value">${fmtCompact(ctx.peak_single_request_input_tokens)}</div><div class="metric-sub">Exact: ${fmtInt(ctx.peak_single_request_input_tokens)} tokens</div></div>
        <div class="metric-card"><div class="metric-label">Median step input</div><div class="metric-value">${fmtCompact(stepDist.median)}</div><div class="metric-sub">p95: ${fmtCompact(stepDist.p95)} (n=${fmtInt(stepDist.sample_count)} steps)</div></div>
        <div class="metric-card"><div class="metric-label">Peak occupancy</div><div class="metric-value">${fmtPct(an.totals?.peak_occupancy_ratio)}</div><div class="metric-sub">${fmtInt(an.totals?.coverage?.occupancy_known_steps)} steps with known window</div></div>
        <div class="metric-card"><div class="metric-label">Cumulative processed</div><div class="metric-value">${fmtCompact(ctx.cumulative_processed_tokens)}</div><div class="metric-sub">Sum across all re-sent steps</div></div>
      </div>
      <div class="panel" style="margin-bottom:16px">
        <h3 class="section-title" style="margin-bottom:10px">Step input occupancy distribution</h3>
        ${renderHorizontalDistribution(occRows, { labelKey: 'label', valueKey: 'count', secondaryFn: () => 'steps' })}
      </div>
      <div class="panel panel-tight">
        <div class="table-toolbar"><h3 class="section-title">Largest step-to-step input increases (correlation)</h3></div>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>Prompt</th><th>Step</th><th>Model</th><th class="num">Input delta</th><th class="num">Resulting input</th><th>Preceding operations</th><th></th></tr></thead>
            <tbody>
              ${(ctx.largest_spikes || []).map((sp) => `
                <tr>
                  <td class="prompt-cell"><span class="prompt-title">${esc(sp.prompt_preview)}</span></td>
                  <td>#${sp.step_order}</td>
                  <td>${esc(prettyModel(sp.model))}</td>
                  <td class="num"><strong>+${fmtInt(sp.delta_tokens)}</strong></td>
                  <td class="num">${fmtInt(sp.input_tokens)}</td>
                  <td><code class="small">${esc(sp.preceding_operations.join(', ') || '—')}</code></td>
                  <td class="num"><button type="button" class="btn btn-sm" data-open-turn="${esc(sp.turn_id)}">Inspect</button></td>
                </tr>
              `).join('') || `<tr><td colspan="7" class="empty-state">No multi-step input jumps in selection.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;
  } else if (tab === 'timing') {
    const dur = an.distributions?.turn_duration_ms || {};
    const ttft = an.distributions?.first_token_latency_ms || {};
    const rates = an.rates || {};
    bodyHtml = `
      <div style="margin-bottom:12px">
        <h2 class="section-title">How long did tasks take?</h2>
        <p class="small muted">Recorded provider durations are distinguished from derived turn start-to-end event intervals. Missing timing is never treated as zero.</p>
      </div>
      <div class="metrics-grid">
        <div class="metric-card"><div class="metric-label">Median turn duration</div><div class="metric-value">${fmtDuration(dur.median)}</div><div class="metric-sub">p95: ${fmtDuration(dur.p95)} (n=${fmtInt(dur.sample_count)}: ${fmtInt(dur.recorded_duration_count)} recorded, ${fmtInt(dur.derived_interval_count)} interval)</div></div>
        <div class="metric-card"><div class="metric-label">First-token latency</div><div class="metric-value">${fmtDuration(ttft.median)}</div><div class="metric-sub">Median (p95: ${fmtDuration(ttft.p95)}, n=${fmtInt(ttft.sample_count)} recorded)</div></div>
        <div class="metric-card"><div class="metric-label">Aborted turn rate</div><div class="metric-value">${fmtPct(rates.aborted_turn_rate)}</div><div class="metric-sub">${fmtInt(rates.aborted_turns)} of ${fmtInt(rates.known_status_turns)} turns with known status</div></div>
        <div class="metric-card"><div class="metric-label">Subagent share</div><div class="metric-value">${fmtPct(rates.subagent_turn_share)}</div><div class="metric-sub">${fmtInt(rates.subagent_turns)} of ${fmtInt(rates.total_turns)} turns</div></div>
      </div>
    `;
  } else if (tab === 'pricing') {
    const catalogModels = (appState.settingsData?.pricing_catalog?.records || []).map((r) => r.model_id);
    const uniqueCatalogModels = [...new Set(catalogModels)].sort();
    bodyHtml = `
      <div style="margin-bottom:12px">
        <h2 class="section-title">What would this usage cost on another model?</h2>
        <p class="small muted">Uses the same token counts and applies long-context rates per step. Actual model usage can differ.</p>
      </div>
      <div class="panel" style="margin-bottom:16px">
        <div class="form-grid">
          <div class="form-field">
            <label for="simWorkloadMode">Workload source</label>
            <select id="simWorkloadMode" style="max-width:100%">
              <option value="filtered">Current filtered selection (${fmtInt(an.totals?.total_steps)} steps)</option>
              ${appState.inspectedTurnId ? `<option value="inspected">Currently inspected prompt</option>` : ''}
              <option value="manual">Manual single-request tokens</option>
            </select>
          </div>
          <div class="form-field">
            <label for="simTargetModel">Target model</label>
            <select id="simTargetModel" style="max-width:100%">
              ${uniqueCatalogModels.map((m) => `<option value="${esc(m)}">${esc(prettyModel(m))} (${esc(m)})</option>`).join('')}
            </select>
          </div>
          <div class="form-field">
            <label for="simCacheMode">Cache scenario</label>
            <select id="simCacheMode" style="max-width:100%">
              <option value="recorded">Recorded per-step cache split</option>
              <option value="no_cache">Cold cache (0% cached)</option>
              <option value="custom">Custom cached input %</option>
            </select>
          </div>
          <div class="form-field">
            <label for="simScenario">Rate schedule</label>
            <select id="simScenario" style="max-width:100%">
              <option value="current">Current configured rates</option>
              <option value="historical">Historical as-of-step timestamps</option>
            </select>
          </div>
        </div>

        <div id="simCustomCacheRow" class="form-field" style="margin-top:10px;max-width:220px" hidden>
          <label for="simCustomCachePct">Custom cache hit % (0–100)</label>
          <input type="number" id="simCustomCachePct" min="0" max="100" value="50">
        </div>

        <div id="simManualRow" class="form-grid" style="margin-top:10px" hidden>
          <div class="form-field"><label for="simManIn">Single-request total input</label><input type="number" id="simManIn" min="0" value="50000"></div>
          <div class="form-field"><label for="simManCached">Single-request cached input</label><input type="number" id="simManCached" min="0" value="30000"></div>
          <div class="form-field"><label for="simManOut">Single-request output (incl. reason)</label><input type="number" id="simManOut" min="0" value="2000"></div>
        </div>

        <div style="margin-top:12px">
          <button type="button" class="btn btn-primary" id="runSimulatorBtn">Calculate fixed-workload estimate</button>
        </div>

        <div id="simResultRegion" style="margin-top:14px"></div>
      </div>
    `;
  } else if (tab === 'quotas') {
    const q = appState.summaryData?.quotas || {};
    const codexHist = q.codex?.history || {};
    bodyHtml = `
      <div style="margin-bottom:12px">
        <h2 class="section-title">Quota history and resets</h2>
        <p class="small muted">Provider-scoped readings from local Codex logs. Never inferred from token counts or combined across providers.</p>
      </div>
      ${renderQuotaCards(q, 'all')}
      <div class="overview-charts">
        <div class="panel">
          <h3 class="section-title" style="margin-bottom:8px">Codex 5-hour window history (${fmtInt((codexHist.primary || []).length)} snapshots)</h3>
          ${renderQuotaHistorySvg(codexHist.primary || [])}
        </div>
        <div class="panel">
          <h3 class="section-title" style="margin-bottom:8px">Codex weekly window history (${fmtInt((codexHist.secondary || []).length)} snapshots)</h3>
          ${renderQuotaHistorySvg(codexHist.secondary || [])}
        </div>
      </div>
      <div class="inline-notice">
        <div><strong>Antigravity quota coverage:</strong> ${esc(q.antigravity?.reason || 'Not recorded locally.')}</div>
      </div>
    `;
  } else if (tab === 'patterns') {
    const ts = an.time_series || {};
    const pat = an.patterns || {};
    const pc = an.period_comparison;
    const hoursRows = (pat.turns_by_local_hour || []).map((cnt, hr) => ({
      label: `${String(hr).padStart(2, '0')}:00`,
      count: cnt,
    })).filter((r) => r.count > 0);

    bodyHtml = `
      <div class="panel-header">
        <div>
          <h2 class="section-title">When did usage change?</h2>
          <p class="small muted">${esc(ts.anchor_explanation || '')} · Active days in window: <strong>${fmtInt(pat.active_days_count)}</strong>.</p>
        </div>
        <div class="seg" id="patAnchorSeg" role="group" aria-label="Date attribution anchor">
          <button type="button" data-value="turn_start" class="${appState.filters.dateAnchor === 'turn_start' ? 'on' : ''}">Prompt-start date</button>
          <button type="button" data-value="step_time" class="${appState.filters.dateAnchor === 'step_time' ? 'on' : ''}">Step event time</button>
        </div>
      </div>

      ${pc ? `
        <div class="metrics-grid">
          <div class="metric-card"><div class="metric-label">Current window tokens</div><div class="metric-value">${fmtCompact(an.totals?.processed_tokens)}</div><div class="metric-sub">${pc.includes_partial_current_day ? 'Includes partial today' : 'Bounded interval'}</div></div>
          <div class="metric-card"><div class="metric-label">Preceding equivalent window</div><div class="metric-value">${fmtCompact(pc.preceding_totals?.processed_tokens)}</div><div class="metric-sub">${fmtInt(pc.preceding_totals?.distinct_turns)} prompts</div></div>
          <div class="metric-card"><div class="metric-label">Token volume change</div><div class="metric-value">${pc.changes?.processed_tokens_pct != null ? `${pc.changes.processed_tokens_pct >= 0 ? '+' : ''}${(pc.changes.processed_tokens_pct * 100).toFixed(1)}%` : '—'}</div><div class="metric-sub">Equal calendar duration</div></div>
          <div class="metric-card"><div class="metric-label">API equiv. change</div><div class="metric-value">${pc.changes?.cost_usd_pct != null ? `${pc.changes.cost_usd_pct >= 0 ? '+' : ''}${(pc.changes.cost_usd_pct * 100).toFixed(1)}%` : '—'}</div><div class="metric-sub">Prev: ${fmtMoney(pc.preceding_totals?.cost_usd, pc.preceding_totals?.pricing_status)}</div></div>
        </div>
      ` : ''}

      <div class="panel" style="margin-bottom:16px">
        <h3 class="section-title" style="margin-bottom:8px">Processed tokens over time (${esc(ts.granularity || 'day')})</h3>
        ${renderActivityBarChart(ts.buckets || [], { asCost: false, byPrompt: false })}
      </div>

      <div class="panel">
        <h3 class="section-title" style="margin-bottom:10px">Prompts by local hour of day</h3>
        ${renderHorizontalDistribution(hoursRows, { labelKey: 'label', valueKey: 'count', secondaryFn: () => 'prompts' })}
      </div>
    `;
  } else if (tab === 'compare') {
    const selIds = Array.from(appState.selectedTurnIds);
    const recent = appState.summaryData?.recent_turns || [];
    bodyHtml = `
      <div style="margin-bottom:12px">
        <h2 class="section-title">Side-by-side prompt comparison</h2>
        <p class="small muted">Factual comparison of recorded tokens, context, tools, timing, and user-assessed outcomes. No automatic winner or efficiency score is assigned.</p>
      </div>
      <div class="panel" style="margin-bottom:16px">
        <div class="panel-header" style="margin-bottom:8px">
          <strong class="small">Selected prompts (${selIds.length}) — pick 2 to 6 prompts to compare:</strong>
          ${selIds.length > 0 ? `<button type="button" class="link-btn small" id="cmpClearSelBtn">Clear selection</button>` : ''}
        </div>
        <div style="display:flex;flex-direction:column;gap:6px;max-height:170px;overflow-y:auto">
          ${recent.slice(0, 15).map((r) => `
            <label class="check-row" style="align-items:center">
              <input type="checkbox" class="cmp-pick-cb" value="${esc(r.id)}" ${appState.selectedTurnIds.has(r.id) ? 'checked' : ''}>
              <span class="small"><strong>${esc(prettyModel(r.primary_model))}</strong> · ${esc(fmtInt(r.usage?.processed_tokens))} tok · ${esc(fmtMoney(r.cost?.amount_usd, r.cost?.status))} — ${esc((r.prompt?.preview || '').slice(0, 95))}</span>
            </label>
          `).join('')}
        </div>
      </div>
      <div id="compareResultArea">
        ${selIds.length < 2 ? `<div class="empty-state">Check at least two prompts above (or in Activity) to view side-by-side comparison.</div>` : `<div class="loading-panel">Loading comparison…</div>`}
      </div>
    `;
  }

  container.innerHTML = `
    <select id="analyticsSelector" aria-label="Analytics section">
      ${tabs.map(([key, label]) => `<option value="${key}" ${key === tab ? 'selected' : ''}>${label}</option>`).join('')}
    </select>
    <nav class="subnav" id="analyticsSubnav" aria-label="Analytics sections">
      ${tabs.map(([k, lbl]) => `<button type="button" data-an-tab="${k}" aria-pressed="${tab === k}" class="${tab === k ? 'active' : ''}">${esc(lbl)}</button>`).join('')}
    </nav>
    <div>${bodyHtml}</div>
  `;

  wrapFormSelects(container);
  container.querySelector('#analyticsSelector').onchange = (event) => {
    appState.analyticsTab = event.target.value;
    callbacks.reloadAnalytics();
  };
  container.querySelector('#analyticsSubnav').onclick = (e) => {
    const b = e.target.closest('[data-an-tab]');
    if (!b) return;
    appState.analyticsTab = b.dataset.anTab;
    callbacks.reloadAnalytics();
  };

  if (container.querySelector('#anWeeklyReportBtn')) {
    container.querySelector('#anWeeklyReportBtn').onclick = () => openExportDialog({ scope_kind: 'weekly_report' });
    container.querySelector('#anMonthlyReportBtn').onclick = () => openExportDialog({ scope_kind: 'monthly_report' });
  }

  const assignUnknown = container.querySelector('#assignUnknown');
  if (assignUnknown) {
    assignUnknown.onclick = () => {
      appState.filters.provider = 'antigravity';
      appState.filters.project = an.projects.find((p) => p.is_unknown).project_id;
      appState.activityEntity = 'sessions';
      appState.page = 0;
      callbacks.navigate('activity', { filtersChanged: true });
    };
  }

  container.querySelectorAll('[data-drill-project]').forEach((btn) => {
    btn.onclick = () => {
      appState.filters.project = btn.dataset.drillProject;
      appState.activityEntity = 'prompts';
      appState.page = 0;
      callbacks.navigate('activity', { filtersChanged: true });
    };
  });
  container.querySelectorAll('[data-drill-model]').forEach((btn) => {
    btn.onclick = () => {
      appState.filters.model = btn.dataset.drillModel;
      appState.activityEntity = 'prompts';
      appState.page = 0;
      appState.filterDrawerOpen = true;
      callbacks.navigate('activity', { filtersChanged: true });
    };
  });
  container.querySelectorAll('[data-drill-provider]').forEach((btn) => {
    btn.onclick = () => {
      appState.filters.provider = btn.dataset.drillProvider;
      callbacks.syncFilterControls();
      callbacks.navigate('activity');
    };
  });
  container.querySelectorAll('[data-drill-toolcat]').forEach((btn) => {
    btn.onclick = () => {
      appState.filters.toolCategory = btn.dataset.drillToolcat;
      appState.activityEntity = 'tools';
      appState.filterDrawerOpen = true;
      callbacks.navigate('activity');
    };
  });

  if (container.querySelector('#patAnchorSeg')) {
    container.querySelector('#patAnchorSeg').onclick = (e) => {
      const b = e.target.closest('button[data-value]');
      if (!b) return;
      appState.filters.dateAnchor = b.dataset.value;
      callbacks.reloadAnalytics();
    };
  }

  // Simulator controls
  if (tab === 'pricing' && container.querySelector('#runSimulatorBtn')) {
    const modeSel = container.querySelector('#simWorkloadMode');
    const cacheSel = container.querySelector('#simCacheMode');
    const customRow = container.querySelector('#simCustomCacheRow');
    const manualRow = container.querySelector('#simManualRow');

    modeSel.onchange = () => { manualRow.hidden = modeSel.value !== 'manual'; };
    cacheSel.onchange = () => { customRow.hidden = cacheSel.value !== 'custom'; };

    const execSim = async () => {
      const resArea = container.querySelector('#simResultRegion');
      resArea.innerHTML = `<div class="muted small">Calculating per-step simulation…</div>`;
      try {
        const wMode = modeSel.value;
        const payload = {
          target_model: container.querySelector('#simTargetModel').value,
          cache_mode: cacheSel.value,
          scenario: container.querySelector('#simScenario').value,
        };
        if (cacheSel.value === 'custom') {
          payload.custom_cache_ratio = Number(container.querySelector('#simCustomCachePct').value) / 100;
        }
        if (wMode === 'manual') {
          payload.mode = 'manual';
          payload.request_shape = 'single_request';
          payload.input_tokens = Number(container.querySelector('#simManIn').value);
          payload.cached_input_tokens = Number(container.querySelector('#simManCached').value);
          payload.output_tokens = Number(container.querySelector('#simManOut').value);
        } else if (wMode === 'inspected' && appState.inspectedTurnId) {
          payload.mode = 'selection';
          payload.selection = { scope_kind: 'single_turn', turn_ids: [appState.inspectedTurnId] };
        } else {
          payload.mode = 'selection';
          payload.selection = buildSelectionParams();
        }
        const sim = await apiPost('/api/v2/simulate', payload);
        resArea.innerHTML = `
          <div class="panel" style="background:var(--surface-subtle)">
            <div class="metrics-grid" style="margin-bottom:10px">
              <div class="metric-card"><div class="metric-label">Simulated API equiv.</div><div class="metric-value">${fmtMoney(sim.estimated_cost_usd, sim.status === 'partial' ? 'partial' : 'full')}</div><div class="metric-sub">${fmtInt(sim.priced_steps)} of ${fmtInt(sim.total_steps)} steps priced</div></div>
              <div class="metric-card"><div class="metric-label">Recorded original</div><div class="metric-value">${fmtMoney(sim.original_cost_usd, sim.original_pricing_status || 'full')}</div><div class="metric-sub">Catalog: ${esc(sim.catalog_version)}</div></div>
              <div class="metric-card"><div class="metric-label">Difference</div><div class="metric-value">${sim.delta_cost_usd != null ? `${sim.delta_cost_usd >= 0 ? '+' : '-'}${fmtMoney(Math.abs(sim.delta_cost_usd))}` : '—'}</div><div class="metric-sub">${sim.tier_triggered_steps || 0} step(s) >272K tier</div></div>
              <div class="metric-card"><div class="metric-label">Simulated cache diff</div><div class="metric-value">${fmtMoney(sim.estimated_saved_usd)}</div><div class="metric-sub">Cache mode: ${esc(sim.cache_mode)}</div></div>
            </div>
            <ul class="small muted" style="margin:0 0 0 18px;padding:0">
              ${(sim.assumptions || []).map((a) => `<li>${esc(a)}</li>`).join('')}
              ${(sim.warnings || []).map((w) => `<li><strong>Note:</strong> ${esc(w)}</li>`).join('')}
            </ul>
          </div>
        `;
      } catch (err) {
        resArea.innerHTML = `<div class="inline-notice warning">${esc(err.message)}</div>`;
      }
    };
    container.querySelector('#runSimulatorBtn').onclick = execSim;
    execSim();
  }

  // Compare tab loader
  if (tab === 'compare') {
    container.querySelectorAll('.cmp-pick-cb').forEach((cb) => {
      cb.onchange = () => {
        if (cb.checked) appState.selectedTurnIds.add(cb.value);
        else appState.selectedTurnIds.delete(cb.value);
        renderAnalytics(container, callbacks);
      };
    });
    if (container.querySelector('#cmpClearSelBtn')) {
      container.querySelector('#cmpClearSelBtn').onclick = () => {
        appState.selectedTurnIds.clear();
        renderAnalytics(container, callbacks);
      };
    }
    const selIds = Array.from(appState.selectedTurnIds);
    if (selIds.length >= 2) {
      apiPost('/api/v2/compare', { turn_ids: selIds.slice(0, 6) })
        .then((cmp) => {
          const area = container.querySelector('#compareResultArea');
          if (!area) return;
          area.innerHTML = `
            <p class="small muted" style="margin-bottom:10px">${esc(cmp.comparison_note)}</p>
            <div class="compare-grid">
              ${(cmp.turns || []).map((t) => `
                <div class="panel">
                  <div style="display:flex;justify-content:space-between;gap:8px;margin-bottom:6px">
                    <span class="tag">${esc(prettyProvider(t.provider_id))} · ${esc(t.project_name)}</span>
                    <button type="button" class="btn btn-sm" data-open-turn="${esc(t.id)}">Inspect</button>
                  </div>
                  <p style="font-weight:600;font-size:14px;margin-bottom:8px">${esc((t.prompt_preview || '').slice(0, 140))}</p>
                  <div class="kv-list">
                    <div class="kv-row"><span>Model / effort</span><strong>${esc(prettyModel(t.primary_model))}${t.effort ? ` (${esc(t.effort)})` : ''}</strong></div>
                    <div class="kv-row"><span>Processed tokens</span><strong>${fmtInt(t.usage?.processed_tokens)}</strong></div>
                    <div class="kv-row"><span>Input (cached %)</span><strong>${fmtInt(t.usage?.input_tokens)} (${fmtPct(t.usage?.cache_hit_ratio)})</strong></div>
                    <div class="kv-row"><span>Output (reasoning)</span><strong>${fmtInt(t.usage?.output_tokens)} (${fmtInt(t.usage?.reasoning_tokens)})</strong></div>
                    <div class="kv-row"><span>Peak input</span><strong>${fmtInt(t.usage?.peak_input_tokens)}${t.usage?.peak_occupancy_ratio != null ? ` (${fmtPct(t.usage.peak_occupancy_ratio)})` : ''}</strong></div>
                    <div class="kv-row"><span>Steps · Tools</span><strong>${fmtInt(t.step_count)} · ${fmtInt(t.tool_call_count)}</strong></div>
                    <div class="kv-row"><span>Duration</span><strong>${fmtDuration(t.elapsed_ms, t.elapsed_provenance)}</strong></div>
                    <div class="kv-row"><span>API equivalent</span><strong>${fmtMoney(t.cost?.amount_usd, t.cost?.status)}</strong></div>
                    <div class="kv-row"><span>Status / user outcome</span><strong>${esc(t.status)} / ${esc(t.annotation?.manual_outcome || 'not_assessed')}</strong></div>
                  </div>
                </div>
              `).join('')}
            </div>
          `;
          bindCommonTurnActions(area, callbacks);
        })
        .catch((err) => {
          const area = container.querySelector('#compareResultArea');
          if (area) area.innerHTML = `<div class="inline-notice warning">${esc(err.message)}</div>`;
        });
    }
  }

  bindCommonTurnActions(container, callbacks);
}

/* ==========================================================================
   4. INSIGHTS VIEW
   ========================================================================== */
function insightMeasure(item) {
  const values = item.measured_values || {};
  let value;
  let label;
  switch (item.rule_id) {
    case 'high_context_occupancy':
      value = fmtPct(values.peak_occupancy_ratio);
      label = 'Peak input';
      break;
    case 'large_context_jump':
      value = '+' + fmtCompact(values.largest_delta_tokens);
      label = 'Token increase';
      break;
    case 'high_reasoning_share':
      value = fmtPct(values.top_reasoning_share);
      label = 'Peak share';
      break;
    case 'expensive_prompt_outliers':
      value = fmtMoney(values.highest_cost_usd);
      label = 'Highest estimate';
      break;
    case 'repeated_tool_operations':
      value = fmtInt(values.max_repeats_in_turn) + '×';
      label = 'Most repeats';
      break;
    case 'large_tool_result_payloads':
      value = fmtBytes(values.largest_bytes);
      label = 'Largest result';
      break;
    case 'low_cache_reuse':
    case 'healthy_cache_reuse':
      value = fmtPct(values.cache_hit_ratio);
      label = 'Input reused';
      break;
    case 'period_over_period_change':
      value = fmtPct(values.processed_tokens_pct_change);
      label = 'Token change';
      break;
    default:
      return `<span class="insight-measure">${icon('info', 24)}</span>`;
  }
  return `<span class="insight-measure"><strong>${esc(value)}</strong>${label}</span>`;
}

function insightRow(item, open) {
  const turn = item.evidence_turn_ids?.[0];
  const step = item.evidence_step_ids?.[0];
  const units = {
    expensive_prompt_outliers: 'prompts',
    repeated_tool_operations: 'tool calls',
    large_tool_result_payloads: 'tool results',
    period_over_period_change: 'prompts across both periods',
  };
  return `
    <details class="finding" data-fingerprint="${esc(item.fingerprint)}" ${open ? 'open' : ''}>
      <summary>
        ${insightMeasure(item)}
        <span class="finding-heading">
          <strong>${item.dismissed ? 'Dismissed · ' : ''}${esc(item.title)}</strong>
          <span>${esc(item.evidence_summary)}</span>
        </span>
        ${icon('right')}
      </summary>
      <div class="finding-body">
        <p>${esc(item.explanation)}</p>
        <p class="suggestion">${esc(item.recommendation)}</p>
        <p class="small muted">Sample · ${fmtInt(item.sample_count)} ${units[item.rule_id] || 'steps'}. ${esc(item.limitations)}</p>
        <div class="insight-actions">
          ${turn ? `<button class="btn btn-primary" data-open-turn="${esc(turn)}" data-focus-step="${esc(step)}">${step ? 'View step' : 'View prompt'}</button>` : ''}
          ${item.copy_instruction ? `<button class="btn" data-copy-inst="${esc(item.copy_instruction)}">${icon('copy', 15)}Copy instruction</button>` : ''}
          <button class="link-btn" data-dismiss-fp="${esc(item.fingerprint)}" data-dismiss-val="${item.dismissed ? '0' : '1'}">
            ${item.dismissed ? 'Restore' : 'Dismiss'}
          </button>
        </div>
      </div>
    </details>`;
}

export function renderInsights(container, callbacks) {
  const data = appState.insightsData;
  if (!data) {
    container.innerHTML = '<div class="loading-panel">Looking for patterns…</div>';
    return;
  }
  const groups = [
    ['worth_reviewing', 'Worth reviewing'],
    ['context_and_caching', 'Context and caching'],
    ['data_coverage', 'Data and pricing coverage'],
  ];
  const items = data.insights || [];
  const rows = Array.from(container.querySelectorAll('.finding'));
  const expanded = new Set(rows.filter((row) => row.open).map((row) => row.dataset.fingerprint));
  const requested = appState.requestedInsight;
  appState.requestedInsight = null;
  if (requested) expanded.add(requested);
  else if (!rows.length && items.length) {
    const first = groups.map(([key]) => items.find((item) => item.group === key)).find(Boolean);
    if (first) expanded.add(first.fingerprint);
  }
  container.innerHTML = `
    <div class="insights-page">
      <div class="insights-toolbar">
        <label class="check-row">
          <input type="checkbox" id="toggleDismissedInsightsCb" ${appState.showDismissedInsights ? 'checked' : ''}>
          Show dismissed (${fmtInt(data.total_dismissed_in_scope)})
        </label>
      </div>
      ${items.length ? groups.map(([key, title]) => {
        const group = items.filter((item) => item.group === key);
        if (!group.length) return '';
        return `<section>
          <h2 class="section-title">${title}</h2>
          <div class="grouped-list">
            ${group.map((item) => insightRow(item, expanded.has(item.fingerprint))).join('')}
          </div>
        </section>`;
      }).join('') : `<div class="empty-state">
        <h2 class="section-title">No findings for this selection</h2>
        <p>Try a longer date range or review the thresholds in Settings.</p>
      </div>`}
    </div>`;
  if (requested) {
    const target = Array.from(container.querySelectorAll('.finding')).find((row) => row.dataset.fingerprint === requested);
    target?.querySelector('summary').focus();
    target?.scrollIntoView({ block: 'nearest' });
  }

  container.querySelector('#toggleDismissedInsightsCb').onchange = (e) => {
    appState.showDismissedInsights = e.target.checked;
    callbacks.reloadInsights();
  };

  container.querySelectorAll('[data-dismiss-fp]').forEach((btn) => {
    btn.onclick = async () => {
      try {
        await apiPost('/api/v2/settings', {
          action: 'dismiss_insight',
          fingerprint: btn.dataset.dismissFp,
          dismissed: btn.dataset.dismissVal === '1',
        });
        callbacks.refreshAll(true);
      } catch (err) {
        showToast(err.message);
      }
    };
  });

  bindCommonTurnActions(container, callbacks);
}

/* ==========================================================================
   5. SETTINGS & DIAGNOSTICS VIEW
   ========================================================================== */
function preferenceChoices(id, label, choices, selected) {
  return `<div class="preference-choices" role="group" aria-label="${label}" id="${id}">
    ${choices.map(([value, name]) => `
      <label>
        <input type="radio" name="${id}" value="${value}" ${selected === value ? 'checked' : ''}>
        ${id === 'setThemeSelect' ? `<span aria-hidden="true" class="theme-sample ${value}"></span>` : ''}
        <span>${name}</span>
      </label>`).join('')}
  </div>`;
}

function settingsGroup(id, glyph, title, content) {
  return `<details class="settings-group" id="${id}">
    <summary>${icon(glyph, 19)}${title}${icon('right')}</summary>
    <div class="settings-content">${content}</div>
  </details>`;
}

function mcpConnectionRow(host, title, connection) {
  const status = connection?.status || 'unknown';
  const canChange = ['configured', 'disconnected', 'outdated'].includes(status);
  const action = status === 'configured' ? 'mcp_disconnect' : 'mcp_connect';
  const statusLabel = status === 'configured'
    ? 'Configured — starts when the agent host uses it.'
    : status === 'outdated'
      ? 'Configuration needs an update.'
    : status === 'disconnected'
      ? 'Not configured.'
      : status === 'conflict'
        ? 'A different server uses the managed name. No changes were made.'
        : status === 'error'
          ? 'Configuration could not be checked.'
          : 'Status unavailable.';
  return `<div class="setting-row">
    <div>
      <strong>${esc(title)}</strong>
      <span>${statusLabel}</span>
      ${connection?.config_path ? `<code class="small">${esc(connection.config_path)}</code>` : ''}
      ${connection?.message ? `<span class="small">${esc(connection.message)}</span>` : ''}
    </div>
    <button type="button" class="btn ${action === 'mcp_connect' ? 'btn-primary' : ''}"
      data-mcp-action="${action}" data-mcp-host="${host}" ${canChange ? '' : 'disabled'}>
      ${status === 'outdated' ? 'Update' : action === 'mcp_connect' ? 'Connect' : 'Disconnect'}
    </button>
  </div>`;
}

export function renderSettings(container, callbacks) {
  const sData = appState.settingsData;
  const diag = appState.diagnosticsData;
  if (!sData || !diag) {
    container.innerHTML = `<div class="loading-panel">Loading local settings and source diagnostics…</div>`;
    return;
  }

  const prefs = sData.state?.preferences || {};
  const thresholds = prefs.insight_thresholds || {};
  const overrides = sData.state?.price_overrides || {};
  const modelAliases = sData.state?.model_aliases || {};
  const catalogRecs = sData.pricing_catalog?.records || [];
  const projects = (sData.projects || []).filter((p) => !p.is_unknown);
  const mcpConnections = sData.mcp_connections || {};

  const expanded = Array.from(container.querySelectorAll('.settings-group[open]'), (group) => group.id);

  container.innerHTML = `
    <div class="settings-stack">
      <h2 class="section-title">General</h2>
      <div class="grouped-list">
        <div class="setting-row">
          <div>
            <strong>Appearance</strong>
            <p>System follows your device theme.</p>
          </div>
          ${preferenceChoices('setThemeSelect', 'Appearance',
            [['system', 'System'], ['light', 'Light'], ['dark', 'Dark']], appState.theme)}
        </div>
        <div class="setting-row">
          <div>
            <strong>Detail level</strong>
            <p>Detailed adds exact counts and pricing calculations.</p>
          </div>
          ${preferenceChoices('setDetailSelect', 'Detail level',
            [['simple', 'Simple'], ['detailed', 'Detailed']], appState.detailMode)}
        </div>
        <label class="setting-row">
          <span>
            <strong>Search tool arguments and results</strong>
            <span>Local search may include sensitive commands and files.</span>
          </span>
          <input type="checkbox" role="switch" id="setSearchToolResCb" ${appState.searchIncludeToolResults ? 'checked' : ''}>
        </label>
      </div>

      <h2 class="section-title">Agent connections</h2>
      <div class="grouped-list">
        ${mcpConnectionRow('vscode', 'VS Code Copilot', mcpConnections.vscode)}
        ${mcpConnectionRow('antigravity', 'Antigravity IDE / CLI', mcpConnections.antigravity)}
        <p class="small muted">Connect writes the Token Tracker server entry to that app's user-level MCP config. The agent host starts it on demand; reload its MCP servers or restart the host if needed. Disconnect removes only the managed Token Tracker entry and does not change other servers.</p>
      </div>

      <h2 class="section-title">Activity and estimates</h2>
      <div class="grouped-list">
        ${settingsGroup('projectSettings', 'folder', 'Project names and merges', `
          <p class="small muted" style="margin-bottom:12px">Rename a workspace or group its activity with another project.</p>
          ${projects.length ? `
            <div class="form-grid" style="align-items:end">
              <div class="form-field">
                <label for="projAliasSource">Workspace project</label>
                <select id="projAliasSource" style="max-width:100%">
                  ${projects.map((p) => `<option value="${esc(p.id)}">${esc(p.display_name)} (${esc(p.id.slice(-8))})</option>`).join('')}
                </select>
              </div>
              <div class="form-field">
                <label for="projAliasName">Display name</label>
                <input type="text" id="projAliasName" placeholder="e.g. Token Tracker v2">
              </div>
              <div class="form-field">
                <label for="projMergeTarget">Merge into</label>
                <select id="projMergeTarget" style="max-width:100%">
                  <option value="">Do not merge</option>
                  ${projects.map((p) => `<option value="${esc(p.id)}">${esc(p.display_name)}</option>`).join('')}
                </select>
              </div>
              <div><button type="button" class="btn btn-primary" id="saveProjAliasBtn">Save project</button></div>
            </div>
          ` : `<p class="small muted">No named workspace paths detected yet.</p>`}
        `)}
        ${settingsGroup('insightSettings', 'bulb', 'Insight thresholds', `
          <div class="form-grid" style="align-items:end">
            <div class="form-field"><label for="thOcc">Context occupancy (0.1–1.0)</label><input type="number" id="thOcc" step="0.05" min="0.1" max="1" value="${esc(thresholds.high_occupancy_ratio ?? 0.7)}"></div>
            <div class="form-field"><label for="thJump">Input growth (tokens)</label><input type="number" id="thJump" step="1000" min="1000" value="${esc(thresholds.large_context_jump_tokens ?? 20000)}"></div>
            <div class="form-field"><label for="thReason">Reasoning share (0.1–1.0)</label><input type="number" id="thReason" step="0.05" min="0.1" max="1" value="${esc(thresholds.high_reasoning_share ?? 0.6)}"></div>
            <div class="form-field"><label for="thRepeat">Repeated calls to a target</label><input type="number" id="thRepeat" step="1" min="2" value="${esc(thresholds.repeated_target_min_count ?? 3)}"></div>
            <div><button type="button" class="btn" id="saveThresholdsBtn">Update thresholds</button></div>
          </div>
        `)}
        ${settingsGroup('pricingSettings', 'price', 'Pricing and model aliases', `
          <p class="small muted">USD per million tokens · Catalog ${esc(sData.pricing_catalog?.version)}. Legacy rates are unverified. Overrides apply locally.</p>
          <div class="form-grid rate-form rate-override">
            <div class="form-field"><label for="ovModelId">Model ID</label><input type="text" id="ovModelId" placeholder="e.g. custom-model-1"></div>
            <div class="form-field"><label for="ovInRate">Uncached $/1M</label><input type="number" id="ovInRate" step="0.001" min="0" placeholder="2.00"></div>
            <div class="form-field"><label for="ovCacheRate">Cached $/1M</label><input type="number" id="ovCacheRate" step="0.001" min="0" placeholder="0.20"></div>
            <div class="form-field"><label for="ovOutRate">Output $/1M</label><input type="number" id="ovOutRate" step="0.001" min="0" placeholder="10.00"></div>
            <div><button type="button" class="btn btn-primary" id="savePriceOverrideBtn">Save rate override</button></div>
          </div>

          <div class="form-grid rate-form">
            <div class="form-field"><label for="alRawModel">Unrecognized raw model</label><input type="text" id="alRawModel" placeholder="e.g. gpt-6.2-sol-preview"></div>
            <div class="form-field"><label for="alTargetModel">Map to priced model</label><input type="text" id="alTargetModel" placeholder="e.g. gpt-6.2-sol"></div>
            <div><button type="button" class="btn" id="saveModelAliasBtn">Save model alias</button></div>
          </div>

          ${Object.keys(modelAliases).length ? `
            <p class="small muted" style="margin-bottom:10px">Active custom aliases: ${Object.entries(modelAliases).map(([k, v]) => `<code>${esc(k)} → ${esc(v)}</code>`).join(', ')}</p>
          ` : ''}

          <div class="table-scroll" style="max-height:260px">
            <table class="data-table">
              <thead><tr><th>Model</th><th class="num">Uncached $/1M</th><th class="num">Cached $/1M</th><th class="num">Output $/1M</th><th>Rules and dates</th><th>Verification</th><th></th></tr></thead>
              <tbody>
                ${catalogRecs.map((r) => `
                  <tr>
                    <td>${esc(r.model_id)}</td>
                    <td class="num">$${esc(r.rates_per_million.input)}</td>
                    <td class="num">$${esc(r.rates_per_million.cached)}</td>
                    <td class="num">$${esc(r.rates_per_million.output)}</td>
                    <td class="small muted">
                      ${r.long_context_threshold ? `>${fmtInt(r.long_context_threshold)} in: 2×/2×/1.5×` : ''}
                      ${r.valid_from ? ` From ${fmtDate(r.valid_from, { year: 'numeric', month: 'short', day: 'numeric' })}` : ''}
                      ${r.valid_until ? ` Until ${fmtDate(r.valid_until, { year: 'numeric', month: 'short', day: 'numeric' })}` : ''}
                    </td>
                    <td><span class="tag ${r.verification_status === 'user_override' ? 'tag-accent' : ''}">${esc(r.verification_status?.replaceAll('_', ' '))}</span></td>
                    <td class="num">
                      ${overrides[r.model_id] ? `<button type="button" class="link-btn small" data-remove-override="${esc(r.model_id)}">Revert</button>` : ''}
                    </td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        `)}
      </div>
      <h2 class="section-title">Local data</h2>
      <div class="grouped-list">
        ${settingsGroup('settingsDiagnosticsSection', 'activity', 'Data sources and diagnostics', `
          <div class="panel-header">
            <p class="small muted">Token Tracker reads local files. Rebuild the index to scan them again.</p>
            <button type="button" class="btn btn-sm" id="rebuildIndexBtn">Rebuild index</button>
          </div>
          <div class="compare-grid">
            ${Object.values(diag.providers || {}).map((p) => `
              <div class="source-details">
                <strong>${esc(p.display_name)} (parser v${esc(p.parser_version)})</strong>
                <div class="kv-list" style="margin-top:8px">
                  <div class="kv-row"><span>Parsed sources</span><strong>${fmtInt(p.parsed_sources)}</strong></div>
                  <div class="kv-row"><span>Stale sources</span><strong>${fmtInt(p.stale_sources)}</strong></div>
                  <div class="kv-row"><span>Unreadable / locked sources</span><strong>${fmtInt(p.unreadable_sources)} (${fmtInt(p.locked_sources)} locked)</strong></div>
                  <div class="kv-row"><span>Invalid / partial records</span><strong>${fmtInt(p.invalid_records)} / ${fmtInt(p.pending_partial_lines)} partial</strong></div>
                  <div class="kv-row"><span>Ambiguous / duplicate</span><strong>${fmtInt(p.ambiguous_events)} / ${fmtInt(p.duplicate_sources_skipped)}</strong></div>
                  ${p.id === 'antigravity' ? `<div class="kv-row"><span>Legacy .pb files excluded</span><strong>${fmtInt(p.legacy_pb_excluded)}</strong></div>` : ''}
                </div>
              </div>
            `).join('')}
          </div>
        `)}
        ${settingsGroup('storageSettings', 'storage', 'Reset or delete local data', `
          <p class="small muted" style="margin-bottom:12px">Reset your preferences and pricing, or delete bookmarks, tags and notes. Provider files stay on disk.</p>
          <div style="display:flex;gap:10px;flex-wrap:wrap">
            <button type="button" class="btn" id="resetPrefsBtn">Reset preferences &amp; price overrides</button>
            <button type="button" class="btn btn-danger" id="clearAllAnnotationsBtn">Delete all local annotations (${fmtInt(diag.local_storage?.annotation_count || 0)})</button>
          </div>
        `)}
      </div>
    </div>
  `;

  wrapFormSelects(container);
  for (const id of expanded) document.getElementById(id).open = true;
  if (appState.openDiagnostics) {
    appState.openDiagnostics = false;
    const diagnostics = container.querySelector('#settingsDiagnosticsSection');
    diagnostics.open = true;
    diagnostics.querySelector('summary').focus();
    diagnostics.scrollIntoView({ block: 'start' });
  }

  container.querySelectorAll('[data-mcp-action]').forEach((button) => {
    button.onclick = async () => {
      const action = button.dataset.mcpAction;
      const host = button.dataset.mcpHost;
      const title = host === 'vscode' ? 'VS Code Copilot' : 'Antigravity IDE / CLI';
      button.disabled = true;
      try {
        const result = await apiPost('/api/v2/settings', { action, host });
        await callbacks.reloadSettings();
        const connected = result.connection?.status === 'configured';
        showToast(connected
          ? `${title} MCP configured. Reload the host's MCP servers if it does not appear yet.`
          : `${title} MCP configuration removed. Reload the host to apply.`);
      } catch (err) {
        showToast(err.message);
        button.disabled = false;
      }
    };
  });

  container.querySelector('#rebuildIndexBtn').onclick = async () => {
    try {
      await apiPost('/api/v2/index/rebuild', {});
      showToast('Rebuilt in-memory index from read-only sources (annotations preserved)');
      callbacks.refreshAll(true);
    } catch (err) {
      showToast(err.message);
    }
  };

  container.querySelector('#setThemeSelect').onchange = async (e) => {
    applyThemeAndDetail(e.target.value, null);
    try {
      await apiPost('/api/v2/settings', { action: 'update_preferences', preferences: { theme: e.target.value } });
    } catch (err) {
      showToast(`Theme saved in this browser only. ${err.message}`);
    }
  };

  container.querySelector('#setDetailSelect').onchange = async (e) => {
    callbacks.setDetailMode(e.target.value);
  };

  container.querySelector('#setSearchToolResCb').onchange = async (e) => {
    const control = e.target;
    control.disabled = true;
    try {
      await apiPost('/api/v2/settings', {
        action: 'update_preferences',
        preferences: { search_include_tool_results: control.checked },
      });
      appState.searchIncludeToolResults = control.checked;
      showToast(control.checked ? 'Tool results included in search' : 'Tool results excluded from search');
    } catch (err) {
      control.checked = appState.searchIncludeToolResults;
      showToast(err.message);
    } finally {
      control.disabled = false;
    }
  };

  if (container.querySelector('#saveProjAliasBtn')) {
    container.querySelector('#saveProjAliasBtn').onclick = async () => {
      const pid = container.querySelector('#projAliasSource').value;
      const dname = container.querySelector('#projAliasName').value;
      const mergeTo = container.querySelector('#projMergeTarget').value;
      try {
        await apiPost('/api/v2/settings', {
          action: 'set_project_alias',
          project_id: pid,
          display_name: dname,
          merged_into: mergeTo,
        });
        showToast('Updated project alias');
        callbacks.refreshAll(true);
      } catch (err) {
        showToast(err.message);
      }
    };
  }

  container.querySelector('#savePriceOverrideBtn').onclick = async () => {
    const mid = container.querySelector('#ovModelId').value.trim();
    const inp = container.querySelector('#ovInRate').value;
    const cached = container.querySelector('#ovCacheRate').value;
    const out = container.querySelector('#ovOutRate').value;
    if (!mid || inp === '' || cached === '' || out === '') {
      showToast('Enter model slug and all three USD/1M token rates');
      return;
    }
    try {
      await apiPost('/api/v2/settings', {
        action: 'set_price_override',
        model_id: mid,
        rates: { input: inp, cached, output: out },
      });
      showToast(`Saved local price override for ${mid}`);
      callbacks.refreshAll(true);
    } catch (err) {
      showToast(err.message);
    }
  };

  container.querySelectorAll('[data-remove-override]').forEach((btn) => {
    btn.onclick = async () => {
      try {
        await apiPost('/api/v2/settings', {
          action: 'set_price_override',
          model_id: btn.dataset.removeOverride,
          rates: null,
        });
        showToast(`Reverted ${btn.dataset.removeOverride} to catalog rate`);
        callbacks.refreshAll(true);
      } catch (err) {
        showToast(err.message);
      }
    };
  });

  container.querySelector('#saveModelAliasBtn').onclick = async () => {
    const rm = container.querySelector('#alRawModel').value.trim();
    const tm = container.querySelector('#alTargetModel').value.trim();
    if (!rm) return;
    try {
      await apiPost('/api/v2/settings', { action: 'set_model_alias', raw_model: rm, target_model: tm || null });
      showToast(tm ? `Mapped ${rm} → ${tm}` : `Removed alias for ${rm}`);
      callbacks.refreshAll(true);
    } catch (err) {
      showToast(err.message);
    }
  };

  container.querySelector('#saveThresholdsBtn').onclick = async () => {
    try {
      await apiPost('/api/v2/settings', {
        action: 'update_preferences',
        preferences: {
          insight_thresholds: {
            high_occupancy_ratio: Number(container.querySelector('#thOcc').value),
            large_context_jump_tokens: Number(container.querySelector('#thJump').value),
            high_reasoning_share: Number(container.querySelector('#thReason').value),
            repeated_target_min_count: Number(container.querySelector('#thRepeat').value),
          },
        },
      });
      showToast('Updated insight thresholds');
      callbacks.reloadSettings();
    } catch (err) {
      showToast(err.message);
    }
  };

  container.querySelector('#resetPrefsBtn').onclick = async () => {
    if (!window.confirm('Reset appearance, detail, search and insight preferences? This also clears dismissed insights, model aliases and price overrides.')) return;
    try {
      await apiPost('/api/v2/settings', { action: 'reset_preferences' });
      applyThemeAndDetail('system', 'simple');
      appState.searchIncludeToolResults = false;
      callbacks.syncDetailControls();
      showToast('Reset preferences and overrides');
      callbacks.refreshAll(true);
    } catch (err) {
      showToast(err.message);
    }
  };

  container.querySelector('#clearAllAnnotationsBtn').onclick = async () => {
    if (!window.confirm('Permanently delete all local bookmarks, tags, task outcomes, and notes stored in Token Tracker? Provider logs are never touched.')) return;
    try {
      await apiPost('/api/v2/annotations', { action: 'clear_all' });
      showToast('Deleted local annotations');
      callbacks.refreshAll(true);
    } catch (err) {
      showToast(err.message);
    }
  };
}

/* ==========================================================================
   COMMON DELEGATED ACTIONS (Inspect, Export, Copy Tip, Glossary Popover)
   ========================================================================== */
function bindCommonTurnActions(root, callbacks) {
  root.querySelectorAll('[data-open-turn]').forEach((el) => {
    const handler = (e) => {
      if (e.target.closest('[data-export-turn],[data-export-step],[data-export-tool],input')) return;
      e.stopPropagation();
      const tid = el.dataset.openTurn;
      const focusStep = el.dataset.focusStep;
      callbacks.inspectTurn(tid, appState.view !== 'activity', focusStep);
    };
    el.onclick = handler;
    if (el.tagName === 'TR') {
      el.onkeydown = (e) => { if (e.key === 'Enter') handler(e); };
    }
  });

  root.querySelectorAll('[data-export-turn]').forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      openExportDialog({ scope_kind: 'single_turn', turn_ids: [btn.dataset.exportTurn] });
    };
  });

  root.querySelectorAll('[data-export-step]').forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      openExportDialog({ scope_kind: 'single_step', step_ids: [btn.dataset.exportStep] });
    };
  });

  root.querySelectorAll('[data-export-tool]').forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      openExportDialog({ scope_kind: 'single_tool', tool_call_ids: [btn.dataset.exportTool] });
    };
  });

  root.querySelectorAll('[data-export-session]').forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      openExportDialog({ scope_kind: 'session', session_id: btn.dataset.exportSession });
    };
  });

  root.querySelectorAll('[data-export-project]').forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      openExportDialog({ scope_kind: 'project', project_id: btn.dataset.exportProject });
    };
  });

  root.querySelectorAll('[data-copy-inst]').forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      copyTextToClipboard(btn.dataset.copyInst, 'Copied suggested instruction');
    };
  });
}
