// Token Tracker 2.0 — Main Frontend Shell & Lifecycle Controller
import { openExportDialog } from './ui/export_dialog.js';
import {
  GLOSSARY_ENTRIES,
  esc,
  fmtCountdown,
  fmtInt,
  hydrateIcons,
  icon,
  openGlossaryModal,
  showToast,
} from './ui/format.js';
import {
  apiGet,
  apiPost,
  applyThemeAndDetail,
  appState,
  buildSelectionParams,
  nextRequestTicket,
  selectionParamsKey,
} from './ui/state.js';
import {
  bindInspectorEvents,
  renderActivity,
  renderAnalytics,
  renderInsights,
  renderInspectorContentHtml,
  renderOverview,
  renderSettings,
} from './ui/views.js';

const VIEW_TITLES = {
  overview: 'Overview',
  activity: 'Activity',
  analytics: 'Analytics',
  insights: 'Insights',
  settings: 'Settings',
};

const viewContainer = document.getElementById('viewContainer');
let summarySelectionKey = null;

const callbacks = {
  navigate(viewName, { filtersChanged = false } = {}) {
    if (!VIEW_TITLES[viewName]) return;
    appState.view = viewName;
    setMenuOpen(false);
    window.scrollTo(0, 0);
    syncNavHighlight();
    if (filtersChanged) {
      syncGlobalFilterDom();
      callbacks.onFiltersChanged();
      return;
    }
    loadActiveView();
  },
  syncFilterControls() {
    syncGlobalFilterDom();
  },
  onFiltersChanged() {
    if (appState.view === 'overview') {
      appState.summaryData = null;
      renderOverview(viewContainer, callbacks);
      loadSummary({ checkUnchanged: false });
    } else if (appState.view === 'activity') {
      appState.activityData = null;
      loadActivityData();
    } else if (appState.view === 'analytics') {
      appState.analyticsData = null;
      appState.toolsAnalyticsData = null;
      loadAnalyticsData();
    } else if (appState.view === 'insights') {
      appState.insightsData = null;
      renderInsights(viewContainer, callbacks);
      loadInsightsData();
    }
  },
  reloadActivity(opts = {}) {
    loadActivityData(opts);
  },
  reloadAnalytics() {
    loadAnalyticsData();
  },
  reloadInsights() {
    loadInsightsData();
  },
  reloadSettings() {
    return loadSettingsData();
  },
  refreshAll(manual = false) {
    performRefresh(manual);
  },
  syncDetailControls: syncDetailSegDom,
  setDetailMode(mode) {
    applyThemeAndDetail(null, mode);
    syncDetailSegDom();
    apiPost('/api/v2/settings', { action: 'update_preferences', preferences: { detail_mode: mode } })
      .catch((err) => showToast(`Detail level saved in this browser only. ${err.message}`));
    if (appState.view === 'settings') {
      document.querySelectorAll('#setDetailSelect input').forEach((input) => {
        input.checked = input.value === mode;
      });
    } else rerenderCurrentView();
    if (appState.inspectedTurnId) rerenderInspectorOnly();
  },
  inspectTurn(turnId, switchToActivity = false, focusStep) {
    openTurnInspector(turnId, switchToActivity, focusStep);
  },
  closeInspector() {
    appState.inspectedTurnId = null;
    appState.inspectedTurnDetail = null;
    const dlg = document.getElementById('inspectorDialog');
    if (dlg?.open) dlg.close();
    if (appState.view === 'activity') {
      renderActivity(viewContainer, callbacks);
    }
  },
  rerenderInspectorOnly() {
    rerenderInspectorOnly();
  },
};

function setMenuOpen(open) {
  const sidebar = document.getElementById('sidebar');
  const trigger = document.getElementById('openMenuBtn');
  const wasOpen = sidebar.classList.contains('open');
  sidebar.classList.toggle('open', open);
  trigger.setAttribute('aria-expanded', String(open));
  document.querySelector('.workspace').inert = open;
  if (open) document.getElementById('closeMenuBtn').focus();
  else if (wasOpen) trigger.focus();
}

function syncNavHighlight() {
  document.getElementById('popoverRegion').hidden = true;
  document.querySelector('.workspace').dataset.currentView = appState.view;
  document.getElementById('viewTitle').textContent = VIEW_TITLES[appState.view] || 'Overview';
  document.querySelectorAll('#primaryNav .nav-item').forEach((btn) => {
    const active = btn.dataset.view === appState.view;
    btn.classList.toggle('active', active);
    if (active) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });
}

function syncDetailSegDom() {
  document.querySelectorAll('#detailModeSeg button').forEach((b) => {
    const on = b.dataset.value === appState.detailMode;
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', String(on));
  });
}

function syncGlobalFilterDom() {
  const f = appState.filters;
  document.querySelectorAll('#providerSeg button').forEach((b) => {
    const on = b.dataset.value === f.provider;
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', String(on));
  });
  const rangeSel = document.getElementById('globalRangeSelect');
  if (rangeSel && rangeSel.value !== f.range) rangeSel.value = f.range;
  const customBar = document.getElementById('customDatesBar');
  if (customBar) customBar.hidden = f.range !== 'custom';
  const fromIn = document.getElementById('customDateFrom');
  const toIn = document.getElementById('customDateTo');
  if (fromIn && fromIn.value !== f.customFrom) fromIn.value = f.customFrom;
  if (toIn && toIn.value !== f.customTo) toIn.value = f.customTo;

  const projSel = document.getElementById('globalProjectSelect');
  if (projSel && appState.summaryData?.available_projects) {
    const projs = appState.summaryData.available_projects;
    const sig = JSON.stringify(projs.map((p) => [p.id, p.display_name]));
    if (projSel.dataset.sig !== sig) {
      projSel.dataset.sig = sig;
      projSel.replaceChildren(
        new Option('All projects', ''),
        ...projs.map((p) => new Option(p.display_name, p.id)),
      );
    }
    projSel.value = f.project || '';
    document.getElementById('projectLabel').textContent = projSel.selectedOptions[0]?.text || 'All projects';
  }
}

function updateStatusStrip() {
  const s = appState.summaryData;
  const textEl = document.getElementById('statusSummaryText');
  const badgeEl = document.getElementById('navInsightCount');
  if (!s || !textEl) return;

  if (badgeEl) {
    const n = s.total_active_insights || 0;
    badgeEl.hidden = n <= 0;
    badgeEl.textContent = String(n);
  }

  const dCodex = s.diagnostics?.codex || {};
  const dAg = s.diagnostics?.antigravity || {};
  const bits = [];
  bits.push(`Codex ${fmtInt(dCodex.parsed_sources || 0)} ${dCodex.parsed_sources === 1 ? 'file' : 'files'}`);
  bits.push(`Antigravity ${fmtInt(dAg.parsed_sources || 0)} ${dAg.parsed_sources === 1 ? 'database' : 'databases'}`);

  const staleCount = (dCodex.stale_sources || 0) + (dAg.stale_sources || 0);
  const unreadCount = (dCodex.unreadable_sources || 0) + (dAg.unreadable_sources || 0);
  const unpricedSteps = s.totals?.coverage?.unpriced_steps || 0;

  if (staleCount > 0) bits.push(`${staleCount} stale source(s) showing last successful scan`);
  if (unreadCount > 0) bits.push(`${unreadCount} unreadable source(s)`);
  if (unpricedSteps > 0) bits.push(`${fmtInt(unpricedSteps)} unpriced ${unpricedSteps === 1 ? 'step' : 'steps'}`);
  if (appState.lastSyncedAt) bits.push(`Updated ${appState.lastSyncedAt.toLocaleTimeString()}`);

  textEl.textContent = bits.join('  ·  ');
}

async function loadSummary({ checkUnchanged = false } = {}) {
  const ticket = nextRequestTicket('summary', !checkUnchanged);
  const refreshBtn = document.getElementById('refreshNowBtn');
  refreshBtn?.classList.add('busy');
  try {
    const selectionParams = buildSelectionParams();
    const selectionKey = selectionParamsKey(selectionParams);
    const canCheckUnchanged = checkUnchanged
      && appState.datasetVersion
      && summarySelectionKey === selectionKey;
    const params = canCheckUnchanged
      ? { ...selectionParams, v: appState.datasetVersion }
      : selectionParams;
    const res = await apiGet('/api/v2/summary', params, ticket.signal);
    if (!ticket.isCurrent()) return false;
    appState.lastSyncedAt = new Date();
    if (res.unchanged) {
      updateStatusStrip();
      return false;
    }
    appState.datasetVersion = res.dataset_version;
    summarySelectionKey = selectionKey;
    appState.summaryData = res;
    if (res.preferences) {
      appState.searchIncludeToolResults = Boolean(res.preferences.search_include_tool_results);
    }
    syncGlobalFilterDom();
    updateStatusStrip();
    if (appState.view === 'overview') {
      renderOverview(viewContainer, callbacks);
    }
    return true;
  } catch (err) {
    if (err.name === 'AbortError') return false;
    const textEl = document.getElementById('statusSummaryText');
    if (textEl) textEl.textContent = `Refresh error: ${err.message}. Check that Token Tracker is running.`;
    return false;
  } finally {
    refreshBtn?.classList.remove('busy');
  }
}

async function loadActivityData({ preserveSearchFocus = false, quiet = false } = {}) {
  const ticket = nextRequestTicket('activity', true);
  if (!quiet && !appState.activityData && appState.view === 'activity') {
    renderActivity(viewContainer, callbacks);
  }
  const entity = appState.activityEntity;
  const endpointMap = {
    prompts: '/api/v2/turns',
    sessions: '/api/v2/sessions',
    steps: '/api/v2/steps',
    tools: '/api/v2/tools',
  };
  const endpoint = endpointMap[entity] || '/api/v2/turns';
  try {
    if (!appState.settingsData) {
      apiGet('/api/v2/settings').then((sd) => { appState.settingsData = sd; }).catch(() => {});
    }
    const params = buildSelectionParams({
      page: appState.page,
      per_page: appState.perPage,
      sort: appState.sort,
      dir: appState.dir,
      refresh: 0,
    });
    const res = await apiGet(endpoint, params, ticket.signal);
    if (!ticket.isCurrent()) return;
    appState.activityData = res;
    if (appState.view === 'activity') {
      const selStart = document.getElementById('actSearchInput')?.selectionStart ?? null;
      const winScroll = window.scrollY;
      renderActivity(viewContainer, callbacks);
      window.scrollTo(0, winScroll);
      if (preserveSearchFocus) {
        const input = document.getElementById('actSearchInput');
        if (input) {
          input.focus();
          if (selStart !== null) input.setSelectionRange(selStart, selStart);
        }
      }
    }
  } catch (err) {
    if (err.name === 'AbortError') return;
    if (appState.view === 'activity') {
      viewContainer.innerHTML = `<div class="inline-notice warning">Could not load activity: ${esc(err.message)}</div>`;
    }
  }
}

async function openTurnInspector(turnId, switchToActivity = false, focusStep) {
  appState.inspectedTurnId = turnId;
  appState.inspectedTurnDetail = null;
  appState.promptExpanded = false;
  appState.expandedStepIds.clear();
  if (focusStep) {
    appState.inspectorTab = 'execution';
    appState.expandedStepIds.add(focusStep);
  }

  if (switchToActivity && appState.view !== 'activity') {
    appState.view = 'activity';
    window.scrollTo(0, 0);
    syncNavHighlight();
    await loadActivityData({ quiet: true });
  }

  rerenderInspectorContainer();
  const ticket = nextRequestTicket('inspector', true);
  try {
    const res = await apiGet(`/api/v2/turns/${encodeURIComponent(turnId)}`, {}, ticket.signal);
    if (!ticket.isCurrent()) return;
    appState.inspectedTurnDetail = res.turn;
    // Auto-expand the context spike step if present for immediate investigation!
    const spikeId = res.turn?.highlights?.largest_context_spike_step_id;
    if (spikeId) appState.expandedStepIds.add(spikeId);
    else if (res.turn?.steps?.length === 1) appState.expandedStepIds.add(res.turn.steps[0].id);
    rerenderInspectorOnly();
  } catch (err) {
    if (err.name === 'AbortError') return;
    appState.inspectedTurnDetail = null;
  }
}

function rerenderInspectorContainer() {
  const isWide = window.innerWidth > 1180 && appState.view === 'activity';
  const dlg = document.getElementById('inspectorDialog');
  if (isWide) {
    if (dlg?.open) dlg.close();
    renderActivity(viewContainer, callbacks);
  } else if (appState.inspectedTurnId) {
    const shell = document.getElementById('inspectorDialogContent');
    if (shell && dlg) {
      shell.innerHTML = renderInspectorContentHtml();
      bindInspectorEvents(shell, callbacks);
      dlg.onclick = (e) => { if (e.target === dlg) callbacks.closeInspector(); };
      if (!dlg.open) dlg.showModal();
    }
  }
}

function rerenderInspectorOnly() {
  if (!appState.inspectedTurnId || appState.view !== 'activity') return;
  const inlinePane = document.getElementById('inlineInspectorPane');
  const dlg = document.getElementById('inspectorDialog');
  if (inlinePane && window.innerWidth > 1180 && appState.view === 'activity') {
    const scrollEl = inlinePane.querySelector('.inspector-body');
    const prevTop = scrollEl ? scrollEl.scrollTop : 0;
    inlinePane.innerHTML = renderInspectorContentHtml();
    bindInspectorEvents(inlinePane, callbacks);
    const nextScroll = inlinePane.querySelector('.inspector-body');
    if (nextScroll) nextScroll.scrollTop = prevTop;
  } else if (dlg) {
    const shell = document.getElementById('inspectorDialogContent');
    const scrollEl = shell?.querySelector('.inspector-body');
    const prevTop = scrollEl ? scrollEl.scrollTop : 0;
    shell.innerHTML = renderInspectorContentHtml();
    bindInspectorEvents(shell, callbacks);
    if (!dlg.open) dlg.showModal();
    const nextScroll = shell.querySelector('.inspector-body');
    if (nextScroll) nextScroll.scrollTop = prevTop;
  }
}

async function loadAnalyticsData() {
  const ticket = nextRequestTicket('analytics', true);
  if (!appState.analyticsData && appState.view === 'analytics') {
    renderAnalytics(viewContainer, callbacks);
  }
  try {
    const params = buildSelectionParams({ refresh: 0 });
    const promises = [apiGet('/api/v2/analytics', params, ticket.signal)];
    if (appState.analyticsTab === 'tools') {
      promises.push(apiGet('/api/v2/analytics/tools', params, ticket.signal));
    }
    if (appState.analyticsTab === 'pricing' && !appState.settingsData) {
      promises.push(apiGet('/api/v2/settings', {}, ticket.signal));
    }
    const results = await Promise.all(promises);
    if (!ticket.isCurrent()) return;
    appState.analyticsData = results[0];
    if (appState.analyticsTab === 'tools' && results[1]) {
      appState.toolsAnalyticsData = results[1];
    } else if (appState.analyticsTab === 'pricing' && results[1]) {
      appState.settingsData = results[1];
    }
    if (appState.view === 'analytics') {
      renderAnalytics(viewContainer, callbacks);
    }
  } catch (err) {
    if (err.name === 'AbortError') return;
    if (appState.view === 'analytics') {
      viewContainer.innerHTML = `<div class="inline-notice warning">Analytics error: ${esc(err.message)}</div>`;
    }
  }
}

function showViewError(view, error) {
  if (error.name === 'AbortError' || appState.view !== view) return;
  viewContainer.innerHTML = `
    <div class="inline-notice warning" role="alert">
      <span>Could not load ${VIEW_TITLES[view]}. ${esc(error.message)}</span>
      <button class="btn">Retry</button>
    </div>`;
  viewContainer.querySelector('button').onclick = loadActiveView;
}

async function loadInsightsData() {
  const ticket = nextRequestTicket('insights', true);
  if (!appState.insightsData && appState.view === 'insights') {
    renderInsights(viewContainer, callbacks);
  }
  try {
    const params = buildSelectionParams({
      include_dismissed: appState.showDismissedInsights ? '1' : '0',
      refresh: 0,
    });
    const res = await apiGet('/api/v2/insights', params, ticket.signal);
    if (!ticket.isCurrent()) return;
    appState.insightsData = res;
    if (appState.view === 'insights') {
      renderInsights(viewContainer, callbacks);
    }
  } catch (err) {
    showViewError('insights', err);
  }
}

async function loadSettingsData() {
  const ticket = nextRequestTicket('settings', true);
  try {
    const [sRes, dRes] = await Promise.all([
      apiGet('/api/v2/settings', {}, ticket.signal),
      apiGet('/api/v2/diagnostics', {}, ticket.signal),
    ]);
    if (!ticket.isCurrent()) return;
    appState.settingsData = sRes;
    appState.diagnosticsData = dRes;
    if (appState.view === 'settings') {
      renderSettings(viewContainer, callbacks);
    }
  } catch (err) {
    showViewError('settings', err);
  }
}

function loadActiveView() {
  if (appState.view === 'overview') {
    const selectionKey = selectionParamsKey(buildSelectionParams());
    if (appState.summaryData && summarySelectionKey === selectionKey) {
      renderOverview(viewContainer, callbacks);
    }
    else loadSummary();
  } else if (appState.view === 'activity') {
    loadActivityData();
  } else if (appState.view === 'analytics') {
    loadAnalyticsData();
  } else if (appState.view === 'insights') {
    loadInsightsData();
  } else if (appState.view === 'settings') {
    loadSettingsData();
  }
}

function rerenderCurrentView() {
  if (appState.view === 'overview') renderOverview(viewContainer, callbacks);
  else if (appState.view === 'activity') renderActivity(viewContainer, callbacks);
  else if (appState.view === 'analytics') renderAnalytics(viewContainer, callbacks);
  else if (appState.view === 'insights') renderInsights(viewContainer, callbacks);
  else if (appState.view === 'settings') renderSettings(viewContainer, callbacks);
}

async function performRefresh(manual = false) {
  // Keep the selection and in-progress project name intact while the user edits.
  if (!manual && document.querySelector('[data-assign-session]:checked')) return;
  const changed = await loadSummary({ checkUnchanged: !manual });
  if (changed || manual) {
    if (appState.view !== 'overview' && (manual || appState.view !== 'settings')) loadActiveView();
    if (appState.inspectedTurnId) {
      const ticket = nextRequestTicket('inspector', false);
      apiGet(`/api/v2/turns/${encodeURIComponent(appState.inspectedTurnId)}`, {}, ticket.signal)
        .then((res) => {
          if (ticket.isCurrent()) {
            appState.inspectedTurnDetail = res.turn;
            rerenderInspectorOnly();
          }
        })
        .catch(() => {});
    }
  }
}

// Bootstrap static chrome & event listeners
function initApp() {
  hydrateIcons(document);
  syncNavHighlight();
  new ResizeObserver(([entry]) => {
    document.documentElement.style.setProperty('--header-height', entry.target.offsetHeight + 'px');
  }).observe(document.querySelector('.topbar'));
  applyThemeAndDetail(appState.theme, appState.detailMode);
  syncDetailSegDom();

  document.getElementById('closeMenuBtn').innerHTML = icon('x', 16);
  document.getElementById('openMenuBtn').onclick = () => setMenuOpen(true);
  document.getElementById('closeMenuBtn').onclick = () => setMenuOpen(false);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !document.querySelector('dialog[open]')) setMenuOpen(false);
  });
  document.addEventListener('click', (event) => {
    if (document.querySelector('.sidebar.open') && !event.target.closest('#sidebar, #openMenuBtn, dialog')) {
      setMenuOpen(false);
    }
  });
  matchMedia('(min-width: 960px)').addEventListener('change', () => setMenuOpen(false));

  document.getElementById('primaryNav').onclick = (e) => {
    const btn = e.target.closest('[data-view]');
    if (btn) callbacks.navigate(btn.dataset.view);
  };

  document.getElementById('detailModeSeg').onclick = (e) => {
    const btn = e.target.closest('button[data-value]');
    if (btn) callbacks.setDetailMode(btn.dataset.value);
  };

  document.getElementById('openGlossaryBtn').onclick = () => openGlossaryModal();
  document.getElementById('statusDiagnosticsBtn').onclick = () => {
    appState.openDiagnostics = true;
    callbacks.navigate('settings');
  };

  // Global provider, project, date filters
  document.getElementById('providerSeg').onclick = (e) => {
    const btn = e.target.closest('button[data-value]');
    if (!btn || btn.dataset.value === appState.filters.provider) return;
    appState.filters.provider = btn.dataset.value;
    appState.page = 0;
    syncGlobalFilterDom();
    callbacks.onFiltersChanged();
  };

  document.getElementById('globalProjectSelect').onchange = (e) => {
    appState.filters.project = e.target.value;
    syncGlobalFilterDom();
    appState.page = 0;
    callbacks.onFiltersChanged();
  };

  document.getElementById('globalRangeSelect').onchange = (e) => {
    appState.filters.range = e.target.value;
    appState.page = 0;
    syncGlobalFilterDom();
    if (e.target.value !== 'custom' || appState.filters.customFrom || appState.filters.customTo) {
      callbacks.onFiltersChanged();
    }
  };

  document.getElementById('customDateFrom').onchange = (e) => {
    appState.filters.customFrom = e.target.value;
    appState.page = 0;
    callbacks.onFiltersChanged();
  };
  document.getElementById('customDateTo').onchange = (e) => {
    appState.filters.customTo = e.target.value;
    appState.page = 0;
    callbacks.onFiltersChanged();
  };

  // Live refresh & Manual refresh
  const liveBtn = document.getElementById('liveToggleBtn');
  liveBtn.onclick = () => {
    appState.liveRefresh = !appState.liveRefresh;
    liveBtn.setAttribute('aria-pressed', String(appState.liveRefresh));
    liveBtn.classList.toggle('paused', !appState.liveRefresh);
    document.getElementById('liveLabel').textContent = appState.liveRefresh ? 'Live' : 'Paused';
    liveBtn.title = appState.liveRefresh ? 'Pause automatic 10-second refresh' : 'Resume automatic 10-second refresh';
    if (appState.liveRefresh) performRefresh(false);
  };

  document.getElementById('refreshNowBtn').onclick = () => performRefresh(true);

  document.getElementById('headerExportBtn').onclick = () => {
    const sel = Array.from(appState.selectedTurnIds);
    if (sel.length > 0) {
      openExportDialog({ scope_kind: sel.length === 1 ? 'single_turn' : 'multi_turn', turn_ids: sel });
    } else if (appState.inspectedTurnId && appState.view === 'activity') {
      openExportDialog({ scope_kind: 'single_turn', turn_ids: [appState.inspectedTurnId] });
    } else {
      openExportDialog({ scope_kind: 'filtered_view' });
    }
  };

  // Delegated inline `?` glossary popover / click-to-open-guide
  const pop = document.getElementById('popoverRegion');
  document.addEventListener('click', (e) => {
    const trigger = e.target.closest('[data-glossary-pop]');
    if (trigger) {
      e.stopPropagation();
      const key = trigger.dataset.glossaryPop;
      const entry = GLOSSARY_ENTRIES[key];
      if (!entry || !pop) return;
      if (!pop.hidden && pop.dataset.activeKey === key) {
        pop.hidden = true;
        return;
      }
      pop.dataset.activeKey = key;
      pop.innerHTML = `
        <strong>${esc(entry.title)}</strong>
        <p class="small" style="margin:4px 0"><strong>What:</strong> ${esc(entry.what)}</p>
        <p class="small" style="margin:4px 0"><strong>Why:</strong> ${esc(entry.why)}</p>
        <p class="small muted" style="margin:4px 0"><strong>Action:</strong> ${esc(entry.action)}</p>
        <button type="button" class="link-btn small" id="popOpenFullGuideBtn" style="margin-top:4px">Open full guide →</button>
      `;
      pop.hidden = false;
      const rect = trigger.getBoundingClientRect();
      pop.style.left = `${Math.max(8, Math.min(window.innerWidth - 312, rect.left - 120))}px`;
      pop.style.top = `${Math.min(window.innerHeight - pop.offsetHeight - 10, rect.bottom + 6)}px`;
      pop.querySelector('#popOpenFullGuideBtn').onclick = () => {
        pop.hidden = true;
        openGlossaryModal(key);
      };
      return;
    }
    if (pop && !pop.hidden && !e.target.closest('#popoverRegion,[data-bar-idx]')) {
      pop.hidden = true;
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && pop && !pop.hidden) {
      pop.hidden = true;
    }
  });

  // Live 1-second quota countdown ticker & 10-second dataset version polling
  setInterval(() => {
    document.querySelectorAll('[data-countdown-ts]').forEach((el) => {
      const ts = Number(el.dataset.countdownTs);
      if (ts) el.textContent = fmtCountdown(ts);
    });
  }, 1000);

  setInterval(() => {
    if (appState.liveRefresh && !document.hidden) {
      performRefresh(false);
    }
  }, 10000);

  document.addEventListener('visibilitychange', () => {
    if (appState.liveRefresh && !document.hidden) {
      performRefresh(false);
    }
  });

  const inspectorDialog = document.getElementById('inspectorDialog');
  inspectorDialog.oncancel = (event) => {
    event.preventDefault();
    callbacks.closeInspector();
  };
  matchMedia('(min-width: 1181px)').addEventListener('change', () => {
    if (appState.view === 'activity' && appState.inspectedTurnId) {
      if (window.innerWidth <= 1180) renderActivity(viewContainer, callbacks);
      rerenderInspectorContainer();
    }
  });

  // Initial load
  loadSummary({ checkUnchanged: false });
}

initApp();
