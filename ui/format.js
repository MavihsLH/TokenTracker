// Formatting, strict escaping, SVG icons, clipboard feedback, and educational glossary (DESIGN.md §6).

export const ICON_PATHS = {
  folder: 'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
  storage: 'M3 6a9 3.5 0 1 0 18 0 9 3.5 0 1 0-18 0v12a9 3.5 0 0 0 18 0V6M3 12a9 3.5 0 0 0 18 0',
  price: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M15 8h-4a2 2 0 0 0 0 4h2a2 2 0 0 1 0 4H9m3-10v2m0 8v2',
  overview: 'M3 4h8v7H3zM13 4h8v4h-8zM13 10h8v10h-8zM3 13h8v7H3z',
  activity: 'M2 12h5l3-9 4 18 3-9h5',
  analytics: 'M5 20V11h3v9zM11 20V4h3v16zM17 20v-6h3v6z',
  bulb: 'M9 18h6m-5 3h4M9 16c0-3-4-3-4-8a7 7 0 0 1 14 0c0 5-4 5-4 8',
  settings: 'M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z',
  refresh: 'M20 5v5h-5M4 19v-5h5M20 10a8 8 0 0 0-15-2m-1 6a8 8 0 0 0 15 2',
  info: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 11v5m0-8.5v.4',
  download: 'M12 3v12m-4.5-4.5L12 15l4.5-4.5M4 16v4h16v-4',
  copy: 'M9 9h10v11H9zM5 15H4V4h10v1',
  search: 'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0m-1.8 4.7L20 20',
  filter: 'M3 6h18M6 12h12M10 18h4',
  x: 'M6 6l12 12M6 18 18 6',
  menu: 'M4 7h16M4 12h16M4 17h16',
  down: 'm6 9 6 6 6-6',
  up: 'm6 15 6-6 6 6',
  left: 'm15 6-6 6 6 6',
  right: 'm9 6 6 6-6 6',
  star: 'm12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9z',
  arrow: 'M5 12h14m-5-5 5 5-5 5',
  check: 'm5 12 5 5L20 7',
  clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2',
};

export function icon(name, size = 16) {
  const d = ICON_PATHS[name] || ICON_PATHS.info;
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;
}

export function hydrateIcons(root = document) {
  root.querySelectorAll('[data-icon]').forEach((el) => {
    el.innerHTML = icon(el.dataset.icon, Number(el.dataset.size || 16));
  });
}

export function esc(val) {
  return String(val ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[c]));
}

export function fmtInt(n, unavailable = '—') {
  if (n === null || n === undefined || Number.isNaN(n)) return unavailable;
  return Math.round(Number(n)).toLocaleString('en-US');
}

export function fmtCompact(n, unavailable = '—') {
  if (n === null || n === undefined || Number.isNaN(n)) return unavailable;
  return Number(n).toLocaleString('en-US', { notation: 'compact', maximumFractionDigits: 1 });
}

export function fmtMoney(n, status = 'full', unavailable = '—') {
  if (n === null || n === undefined || Number.isNaN(n)) return unavailable;
  const val = Number(n);
  const partialMark = status === 'partial' ? '*' : '';
  if (val === 0) return '$0.00' + partialMark;
  if (val > 0 && val < 0.001) return '<$0.001' + partialMark;
  const digits = val > 0 && val < 0.1 ? 3 : 2;
  return '$' + val.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }) + partialMark;
}

export function fmtPct(ratio, unavailable = '—') {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) return unavailable;
  return (Number(ratio) * 100).toFixed(1).replace(/\.0$/, '') + '%';
}

export function fmtBytes(bytes, unavailable = '—') {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return unavailable;
  const b = Number(bytes);
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KiB`;
  return `${(b / (1024 * 1024)).toFixed(2)} MiB`;
}

export function fmtDuration(ms, provenance = null, unavailable = '—') {
  if (ms === null || ms === undefined || Number.isNaN(ms)) return unavailable;
  const v = Number(ms);
  let out;
  if (v < 1000) out = `${Math.round(v)}ms`;
  else if (v < 60000) out = `${(v / 1000).toFixed(v < 10000 ? 1 : 0)}s`;
  else out = `${Math.floor(v / 60000)}m ${Math.floor((v % 60000) / 1000)}s`;
  return provenance === 'derived' ? `${out} (interval)` : out;
}

export function fmtDate(unixSec, opts = { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) {
  if (!unixSec) return '—';
  return new Date(Number(unixSec) * 1000).toLocaleString('en-US', opts);
}

export function fmtCountdown(unixSec) {
  if (!unixSec) return 'Reset time unavailable';
  const rem = Math.ceil(Number(unixSec) - Date.now() / 1000);
  if (rem <= 0) return 'Reset passed · awaiting new observation';
  const d = Math.floor(rem / 86400);
  const h = Math.floor((rem % 86400) / 3600);
  const m = Math.floor((rem % 3600) / 60);
  if (d > 0) return `Resets in ${d}d ${h}h`;
  if (h > 0) return `Resets in ${h}h ${m}m`;
  return `Resets in ${m}m ${rem % 60}s`;
}

export function prettyModel(m) {
  if (!m) return 'Unknown';
  const s = String(m);
  if (s.startsWith('gpt-')) {
    return s.replace(/^gpt-/, 'GPT-').replace(/-(\w+)$/, (_, w) => ' ' + w[0].toUpperCase() + w.slice(1));
  }
  if (s.startsWith('gemini-')) {
    return s.replace(/^gemini-/, 'Gemini ').replaceAll('-', ' ').replace(/\b[a-z]/g, (c) => c.toUpperCase());
  }
  return s;
}

export function prettyProvider(p) {
  if (p === 'codex') return 'Codex';
  if (p === 'antigravity') return 'Antigravity';
  if (!p || p === 'all') return 'All providers';
  return p;
}

let toastTimer = null;
export function showToast(message) {
  const el = document.getElementById('toastRegion');
  if (!el) return;
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.hidden = true;
  }, 3400);
}

export async function copyTextToClipboard(text, successMsg = 'Copied to clipboard') {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      showToast(successMsg);
      return true;
    }
  } catch (_) {
    // Fallback below
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    if (ok) {
      showToast(successMsg);
      return true;
    }
  } catch (_) {
    // Ignore
  }
  showToast('Clipboard access unavailable in this browser context. Use Download instead.');
  return false;
}

export const GLOSSARY_ENTRIES = {
  processed_tokens: {
    title: 'Processed tokens',
    what: 'Total text-like units processed across every model request in the selection (input + output including reasoning).',
    why: 'Multi-step agent tasks re-send earlier conversation context and tool outputs on each step, so processed tokens grow faster than prompt length.',
    action: 'Open a prompt in Activity to see which step increased input context most.',
  },
  prompts: {
    title: 'Prompts (distinct turns)',
    what: 'Individual user prompts or autonomous agent turns recorded locally.',
    why: 'One prompt can trigger 1 or 30+ internal model steps depending on tool calls and iterations.',
    action: 'Compare prompt counts against step counts to spot deep multi-step loops.',
  },
  api_equivalent: {
    title: 'API equivalent',
    what: 'Estimated USD value if the recorded tokens were billed at configured standard per-token API rates.',
    why: 'Useful for comparing relative workload size across models and tasks. It is NOT your ChatGPT/Codex or Antigravity subscription bill.',
    action: 'Review Settings > Pricing to see configured rates, >272K long-context tiers, and unpriced steps.',
  },
  context_reuse: {
    title: 'Context reuse (cache hit rate)',
    what: 'Share of total input tokens served from prefix cache (cached input ÷ total input).',
    why: 'Keeping related edits in one session lets providers reuse prior context at lower API-equivalent rates, though it does not automatically save subscription quota.',
    action: 'Group related follow-ups together; start a fresh chat when changing topics or nearing context capacity.',
  },
  peak_context: {
    title: 'Peak input context & occupancy',
    what: 'Largest single-request input token count, compared against that request’s recorded context window when known.',
    why: 'Peak input measures how full the context window got on one request — distinct from cumulative processed tokens summed across steps.',
    action: 'If occupancy passes ~75%, consider summarizing progress into a fresh session before starting another task.',
  },
  reasoning: {
    title: 'Reasoning tokens',
    what: 'Tokens spent on internal model reasoning. Both Codex and Gemini include reasoning inside total output tokens.',
    why: 'Reasoning is billed once as part of output. Token Tracker never stores or reconstructs hidden reasoning text.',
    action: 'Use high reasoning for complex debugging and lower effort tiers for routine mechanical edits.',
  },
  tool_attribution: {
    title: 'Tool calls & context correlation',
    what: 'Operations like reading files, searching code, or running shell commands.',
    why: 'Providers record token usage per model step, not per individual tool call. When input grows on the step after tool calls, that delta is chronological correlation, not an exact isolated tool bill.',
    action: 'Check the step waterfall and large tool outputs to see what entered context before an input jump.',
  },
  quota: {
    title: 'Observed subscription quota',
    what: 'Latest subscription usage percentage recorded directly in local Codex logs, independent of date/project filters.',
    why: 'Quota formulas are controlled by the provider and cannot be derived from token or dollar totals. After a reset time passes, the last reading stays labeled stale until a new log entry arrives.',
    action: 'Check Analytics > Quotas for timestamped observations and reset windows.',
  },
};

export function infoButtonHtml(topicKey) {
  const entry = GLOSSARY_ENTRIES[topicKey];
  const label = entry ? `About ${entry.title}` : 'Explanation';
  return `<button type="button" class="info-trigger" data-glossary-pop="${esc(topicKey)}" aria-label="${esc(label)}">${icon('info', 14)}</button>`;
}

export function openGlossaryModal(focusKey = null) {
  const dlg = document.getElementById('infoDialog');
  const container = document.getElementById('infoDialogContent');
  if (!dlg || !container) return;

  const entriesHtml = Object.entries(GLOSSARY_ENTRIES)
    .map(([key, item]) => `
      <div class="panel" id="glossary-${esc(key)}" style="padding:12px 14px;${focusKey === key ? 'border-color:var(--accent)' : ''}">
        <h3 style="font-size:14.5px;margin-bottom:4px">${esc(item.title)}</h3>
        <p class="small" style="margin-bottom:4px"><strong>What it measures:</strong> ${esc(item.what)}</p>
        <p class="small" style="margin-bottom:4px"><strong>Why it matters:</strong> ${esc(item.why)}</p>
        <p class="small muted"><strong>Next action:</strong> ${esc(item.action)}</p>
      </div>
    `)
    .join('');

  container.innerHTML = `
    <div class="modal-header">
      <h2 id="infoDialogTitle">How tokens, context, and API-equivalent estimates work</h2>
      <button type="button" class="btn-icon" id="closeInfoDialogBtn" aria-label="Close guide">${icon('x', 16)}</button>
    </div>
    <div class="modal-body">
      <div class="panel" style="background:var(--surface-subtle)">
        <div class="panel-header" style="margin-bottom:6px">
          <h3 style="font-size:15px">Illustrative single-request token flow</h3>
          <span class="tag tag-warning">Illustrative example only · not your measured data</span>
        </div>
        <p class="small muted" style="margin-bottom:10px">
          Even a 100-token user prompt can trigger a 44,100-token model request because system instructions, conversation history, and prior tool outputs travel with the request — and get re-sent on each follow-up step:
        </p>
        <div class="step-bar-track" style="height:14px;margin-bottom:8px" role="img" aria-label="Illustrative example request breakdown">
          <span style="width:42%;background:var(--chart-cached)" title="Illustrative cached history & system"></span>
          <span style="width:51%;background:var(--chart-uncached)" title="Illustrative files, tool results & new prompt"></span>
          <span style="width:2%;background:var(--chart-output)" title="Illustrative visible reply"></span>
          <span style="width:5%;background:var(--chart-reasoning)" title="Illustrative reasoning subset"></span>
        </div>
        <div class="small" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:6px">
          <div><strong>Example Input (44,100):</strong> System 2,000 + History 18,000 + Files/tool outputs 24,000 + New prompt 100</div>
          <div><strong>Example Output (3,000):</strong> Includes 2,400 internal reasoning + 600 reply/tool-call tokens (47,100 total processed)</div>
        </div>
        <p class="small muted" style="margin-top:8px">
          Local provider logs record total input, cached input, output, and (where supported) reasoning counts per step; they do not split input into separate system vs file sub-counters.
        </p>
      </div>

      <div style="display:flex;flex-direction:column;gap:10px">
        ${entriesHtml}
      </div>
    </div>
    <div class="modal-footer">
      <span class="small muted">All data stays local on this machine · Provider logs are opened strictly read-only.</span>
      <button type="button" class="btn btn-primary" id="doneInfoDialogBtn">Done</button>
    </div>
  `;

  const close = () => dlg.close();
  container.querySelector('#closeInfoDialogBtn').onclick = close;
  container.querySelector('#doneInfoDialogBtn').onclick = close;
  dlg.onclick = (e) => {
    if (e.target === dlg) close();
  };
  if (!dlg.open) dlg.showModal();
  if (focusKey) {
    const target = container.querySelector(`#glossary-${focusKey}`);
    if (target) target.scrollIntoView({ block: 'nearest' });
  }
}

// Keep the native picker and keyboard behavior while letting the selected label wrap.
export function wrapFormSelects(root) {
  root.querySelectorAll('.form-field select').forEach((select) => {
    const wrapper = document.createElement('div');
    wrapper.className = 'wrapping-select';
    select.before(wrapper);
    const label = document.createElement('span');
    label.setAttribute('aria-hidden', 'true');
    wrapper.append(label, select);
    const updateLabel = () => { label.textContent = select.selectedOptions[0]?.text || ''; };
    select.addEventListener('change', updateLabel);
    updateLabel();
  });
}
