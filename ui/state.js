// Shared application state, local API client with race/abort guards, and canonical filter parameters.

export const appState = {
  view: 'overview', // 'overview' | 'activity' | 'analytics' | 'insights' | 'settings'
  analyticsTab: 'projects', // 'projects' | 'models' | 'providers' | 'tools' | 'context' | 'timing' | 'pricing' | 'quotas' | 'patterns' | 'compare'
  activityEntity: 'prompts', // 'prompts' | 'sessions' | 'steps' | 'tools'

  // Global & Activity filters (single canonical SelectionQuery mapping)
  filters: {
    provider: 'all', // 'all' | 'codex' | 'antigravity'
    project: '',
    range: '30', // '1' | '7' | '30' | '90' | '0' | 'custom'
    customFrom: '', // YYYY-MM-DD
    customTo: '',   // YYYY-MM-DD
    dateAnchor: 'turn_start', // 'turn_start' | 'step_time'
    model: '',
    modelScope: 'matching_steps', // 'matching_steps' | 'whole_turn'
    origin: '',
    status: '',
    effort: '',
    toolCategory: '',
    toolName: '',
    bookmarksOnly: false,
    tag: '',
    manualOutcome: '',
    search: '',
  },

  // Pagination & Sorting
  page: 0,
  perPage: 25,
  sort: 'at',
  dir: -1,
  filterDrawerOpen: false,

  // Multi-select across pages (preserved across refresh!)
  selectedTurnIds: new Set(),
  lastClickedTurnIndex: null,

  // Overview chart controls
  overviewMetric: 'tokens', // 'tokens' | 'cost'
  overviewScale: 'daily',   // 'daily' | 'prompt'

  // Execution Profiler Inspector state
  inspectedTurnId: null,
  inspectedTurnDetail: null,
  inspectorTab: 'execution', // 'execution' | 'context' | 'details'
  timelineMode: 'tokens',    // 'tokens' | 'cost' | 'context' | 'timing'
  expandedStepIds: new Set(),
  promptExpanded: false,
  lazyLoadedContent: new Map(), // contentId -> string

  // Cached latest responses & dataset version
  datasetVersion: null,
  summaryData: null,
  activityData: null,
  analyticsData: null,
  toolsAnalyticsData: null,
  insightsData: null,
  settingsData: null,
  openDiagnostics: false,
  requestedInsight: null,
  diagnosticsData: null,
  showDismissedInsights: false,

  // Preferences
  theme: localStorage.getItem('tt_theme') || 'system',
  detailMode: localStorage.getItem('tt_detail_mode') || 'simple',
  searchIncludeToolResults: false,
  liveRefresh: true,
  lastSyncedAt: null,
};

// Monotonic request sequence tokens & AbortControllers to prevent stale responses overwriting newer state
const seqCounters = {
  summary: 0,
  activity: 0,
  inspector: 0,
  analytics: 0,
  insights: 0,
  settings: 0,
};

const activeControllers = new Map();

export function nextRequestTicket(channel, abortPrevious = true) {
  if (abortPrevious && activeControllers.has(channel)) {
    try {
      activeControllers.get(channel).abort();
    } catch (_) {
      // Ignore abort error
    }
  }
  const controller = new AbortController();
  activeControllers.set(channel, controller);
  seqCounters[channel] = (seqCounters[channel] || 0) + 1;
  const seq = seqCounters[channel];
  return {
    signal: controller.signal,
    isCurrent: () => seqCounters[channel] === seq,
  };
}

export async function apiGet(path, params = {}, signal = undefined) {
  const url = new URL(path, window.location.origin);
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '' && v !== false) {
      url.searchParams.set(k, String(v));
    }
  });
  const res = await fetch(url.pathname + url.search, {
    method: 'GET',
    headers: { 'X-Tracker': 'local' },
    signal,
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const errJson = await res.json();
      if (errJson?.error?.message) msg = errJson.error.message;
    } catch (_) {
      // Ignore
    }
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

export async function apiPost(path, body = {}, signal = undefined) {
  const res = await fetch(path, {
    method: 'POST',
    headers: {
      'X-Tracker': 'local',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok) {
    let payload = null;
    try {
      payload = await res.json();
    } catch (_) {
      // Ignore
    }
    const err = new Error(payload?.error?.message || payload?.message || `HTTP ${res.status}`);
    err.status = res.status;
    err.payload = payload;
    throw err;
  }
  return res.json();
}

export function parseLocalDateBounds(fromStr, toStr) {
  let dateFrom = null;
  let dateTo = null;
  if (fromStr) {
    const [y, m, d] = fromStr.split('-').map(Number);
    if (y && m && d) dateFrom = new Date(y, m - 1, d, 0, 0, 0, 0).getTime() / 1000;
  }
  if (toStr) {
    const [y, m, d] = toStr.split('-').map(Number);
    if (y && m && d) {
      // Inclusive local end date -> exclusive next local midnight `[start, end)`
      dateTo = new Date(y, m - 1, d + 1, 0, 0, 0, 0).getTime() / 1000;
    }
  }
  return { dateFrom, dateTo };
}

export function buildSelectionParams(overrides = {}) {
  const f = appState.filters;
  const params = {};
  if (f.provider && f.provider !== 'all') params.providers = f.provider;
  if (f.project) params.project_ids = f.project;

  if (f.range === 'custom') {
    const { dateFrom, dateTo } = parseLocalDateBounds(f.customFrom, f.customTo);
    if (dateFrom !== null) params.date_from = dateFrom;
    if (dateTo !== null) params.date_to = dateTo;
  } else {
    const days = Number(f.range);
    if (days > 0) params.days = days;
  }

  if (f.dateAnchor && f.dateAnchor !== 'turn_start') params.date_anchor = f.dateAnchor;
  if (f.model) {
    params.models = f.model;
    params.model_scope = f.modelScope || 'matching_steps';
  }
  if (f.origin) params.origins = f.origin;
  if (f.status) params.statuses = f.status;
  if (f.effort) params.efforts = f.effort;
  if (f.toolCategory) params.tool_categories = f.toolCategory;
  if (f.toolName) params.tool_names = f.toolName;
  if (f.bookmarksOnly) params.bookmarks_only = '1';
  if (f.tag) params.tag = f.tag;
  if (f.manualOutcome) params.manual_outcome = f.manualOutcome;
  if (f.search && f.search.trim()) {
    params.search = f.search.trim();
    if (appState.searchIncludeToolResults) params.search_include_tool_results = '1';
  }

  return { ...params, ...overrides };
}

export function selectionParamsKey(params) {
  return JSON.stringify(Object.keys(params).sort().map((key) => [key, params[key]]));
}

export function applyThemeAndDetail(theme, detailMode) {
  if (theme) {
    appState.theme = theme;
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('tt_theme', theme);
  }
  if (detailMode) {
    appState.detailMode = detailMode;
    document.documentElement.dataset.detail = detailMode;
    localStorage.setItem('tt_detail_mode', detailMode);
  }
}
