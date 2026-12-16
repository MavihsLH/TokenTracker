// Accessible SVG & HTML charts using semantic palette tokens + explicit text legends.
import { esc, fmtCompact, fmtDate, fmtInt, fmtMoney, fmtPct, infoButtonHtml } from './format.js';

export function renderActivityBarChart(points, { asCost = false, byPrompt = false, totalAvailable = 0 } = {}) {
  if (!points || !points.length) {
    return `<div class="empty-state">No matching activity in this window.</div>`;
  }

  const getValue = (p) => {
    if (asCost) return p.cost_usd ?? 0;
    return p.processed_tokens ?? 0;
  };

  const peak = Math.max(asCost ? 0.01 : 1, ...points.map(getValue));
  const rawUnit = Math.pow(10, Math.floor(Math.log10(Math.max(peak / 3, 1e-6))));
  const stride = Math.ceil(peak / (3 * rawUnit)) * rawUnit;
  const maxAxis = stride * 3;

  const gridHtml = [0, 1, 2, 3]
    .map((i) => {
      const val = i * stride;
      const lbl = asCost ? fmtMoney(val) : fmtCompact(val);
      return `<div class="chart-gridline" style="bottom:${(i * 100) / 3}%"><span>${esc(lbl)}</span></div>`;
    })
    .join('');

  const every = Math.max(1, Math.min(6, Math.ceil(points.length / (window.innerWidth < 640 ? 4 : 8))));

  const barsHtml = points
    .map((p, idx) => {
      const val = getValue(p);
      const label = byPrompt ? `#${idx + 1}` : (p.label || '');
      const remaining = points.length - 1 - idx;
      const showAxis = remaining === 0 || (idx % every === 0 && remaining >= every);
      const isUnpriced = asCost && p.cost_usd == null && (p.step_count > 0 || p.processed_tokens > 0);
      let stackHtml = '';
      if (val > 0) {
        const pctHeight = Math.min(100, (val / maxAxis) * 100);
        const segs = asCost
          ? [
              ['var(--chart-cached)', p.cache_cost_usd || 0],
              ['var(--chart-uncached)', p.input_cost_usd || 0],
              ['var(--chart-output)', Math.max(0, (p.cost_usd || 0) - (p.cache_cost_usd || 0) - (p.input_cost_usd || 0))],
            ]
          : [
              ['var(--chart-cached)', p.cached_input_tokens || 0],
              ['var(--chart-uncached)', p.uncached_input_tokens || 0],
              ['var(--chart-output)', p.non_reasoning_output_tokens ?? Math.max(0, (p.output_tokens || 0) - (p.reasoning_tokens || 0))],
              ['var(--chart-reasoning)', p.reasoning_tokens || 0],
            ];
        stackHtml = `<div class="bar-stack" style="height:${pctHeight.toFixed(2)}%">${segs
          .map(([col, sVal]) => `<span style="background:${col};height:${((sVal / val) * 100).toFixed(2)}%"></span>`)
          .join('')}</div>`;
      } else if (isUnpriced) {
        stackHtml = `<span class="bar-unpriced-marker" title="Unpriced steps (excluded from USD bar)"></span>`;
      }

      const tokenLabel = p.processed_tokens == null ? 'Unavailable' : fmtInt(val) + ' tokens';
      const aria = `${label}: ${asCost ? (isUnpriced ? 'Unpriced' : fmtMoney(p.cost_usd, p.pricing_status)) : tokenLabel}`;
      return `
        <button type="button" class="chart-bar-btn" data-bar-idx="${idx}" aria-label="${esc(aria)}">
          ${stackHtml}
          ${showAxis ? `<span class="bar-axis">${esc(label)}</span>` : ''}
        </button>
      `;
    })
    .join('');

  // Pricing charts use 3 categories (cached, uncached, output incl. reasoning) per DESIGN.md §3
  const legendItems = asCost
    ? [
        ['cached', 'Cached input'],
        ['uncached', 'Uncached input'],
        ['output', 'Output (incl. reasoning)'],
      ]
    : [
        ['cached', 'Cached input'],
        ['uncached', 'Uncached input'],
        ['output', 'Non-reasoning output'],
        ['reasoning', 'Reasoning'],
      ];

  const capNote = byPrompt && totalAvailable > points.length
    ? `Showing latest ${points.length} of ${fmtInt(totalAvailable)} matching prompts (oldest → newest)`
    : (byPrompt ? `${points.length} matching prompt(s)` : '');

  return `
    <div class="chart-scroll">
      <div class="chart-plot" style="min-width:${64 + points.length * 16}px">
        ${gridHtml}
        <div class="chart-bars">${barsHtml}</div>
      </div>
    </div>
    <div class="panel-header" style="margin-bottom:0">
      <div class="chart-legend">
        ${legendItems.map(([cls, lbl]) => `<span class="legend-item"><i class="swatch ${cls}"></i>${esc(lbl)}</span>`).join('')}
      </div>
      ${capNote ? `<span class="small muted">${esc(capNote)}</span>` : ''}
    </div>
  `;
}

export function renderTokenDonut(totals, { detailed = false } = {}) {
  const proc = totals?.processed_tokens ?? 0;
  const cached = totals?.cached_input_tokens;
  const uncached = totals?.uncached_input_tokens;
  const reason = totals?.reasoning_tokens;
  const nonReason = totals?.non_reasoning_output_tokens;
  const out = totals?.output_tokens;

  const visOut = nonReason != null ? nonReason : (out != null ? Math.max(0, out - (reason || 0)) : null);
  const parts = [
    { cls: 'cached', color: 'var(--chart-cached)', label: 'Cached input', val: cached },
    { cls: 'uncached', color: 'var(--chart-uncached)', label: 'Uncached input', val: uncached },
    { cls: 'output', color: 'var(--chart-output)', label: nonReason != null ? 'Non-reasoning output' : 'Output (reasoning unsplit)', val: visOut },
    { cls: 'reasoning', color: 'var(--chart-reasoning)', label: 'Reasoning', val: reason },
  ];

  const sumKnown = parts.reduce((acc, p) => acc + (p.val || 0), 0);
  let offset = 0;
  const arcs = sumKnown > 0
    ? parts
        .map((p) => {
          const v = p.val || 0;
          if (v <= 0) return '';
          const size = (v / sumKnown) * 100;
          const dash = Math.max(0.2, size - (size < 100 ? 0.5 : 0));
          const circle = `<circle cx="60" cy="60" r="49" fill="none" stroke="${p.color}" stroke-width="13" pathLength="100" stroke-dasharray="${dash.toFixed(2)} 100" stroke-dashoffset="-${offset.toFixed(2)}"></circle>`;
          offset += size;
          return circle;
        })
        .join('')
    : '';

  const total = fmtCompact(totals?.processed_tokens);
  const cov = totals?.coverage || {};

  return `
    <div class="mix-layout">
      <div class="donut-wrap" role="img" aria-label="${esc(fmtInt(totals?.processed_tokens))} processed tokens. Context reuse ${esc(fmtPct(totals?.cache_hit_ratio))}">
        <svg viewBox="0 0 120 120">
          <circle cx="60" cy="60" r="49" fill="none" stroke="var(--surface-subtle)" stroke-width="13"></circle>
          ${arcs}
        </svg>
        <div class="donut-center">
          <b>${esc(total)}</b>
          <span class="small muted">Tokens</span>
        </div>
      </div>

      <div class="kv-list">
        ${parts
          .map((p) => {
            const share = proc > 0 && p.val != null ? fmtPct(p.val / proc) : '—';
            const displayVal = p.val == null ? 'Not recorded' : (detailed ? fmtInt(p.val) : fmtCompact(p.val));
            return `
              <div class="kv-row">
                <span class="legend-item"><i class="swatch ${p.cls}"></i>${esc(p.label)}</span>
                <span>
                  <strong title="${p.val != null ? esc(fmtInt(p.val)) + ' tokens' : 'Not recorded'}">${esc(displayVal)}</strong>
                  <span class="small muted" style="display:inline-block;width:46px;text-align:right">${esc(share)}</span>
                </span>
              </div>
            `;
          })
          .join('')}
      </div>

      ${cov.reasoning_known_steps < cov.total_steps && cov.total_steps > 0
        ? `<p class="small muted">Reasoning split recorded on ${fmtInt(cov.reasoning_known_steps)} of ${fmtInt(cov.total_steps)} steps.</p>`
        : ''}
    </div>
  `;
}

export function renderHorizontalDistribution(rows, { labelKey, valueKey, secondaryFn, formatFn = fmtInt, color = 'var(--chart-cached)', clickAttr = '' } = {}) {
  if (!rows || !rows.length) {
    return `<div class="empty-state">No records available for this breakdown.</div>`;
  }
  const maxVal = Math.max(1, ...rows.map((r) => Number(r[valueKey] || 0)));
  return `
    <div style="display:flex;flex-direction:column;gap:10px">
      ${rows
        .slice(0, 12)
        .map((r) => {
          const val = Number(r[valueKey] || 0);
          const w = (val / maxVal) * 100;
          const attr = clickAttr ? `${clickAttr}="${esc(r.clickId ?? r[labelKey])}"` : '';
          return `
            <div style="display:flex;flex-direction:column;gap:4px">
              <div style="display:flex;justify-content:space-between;gap:8px;font-size:13px">
                ${clickAttr
                  ? `<button type="button" class="link-btn" ${attr} style="text-align:left;text-decoration:none;font-weight:550">${esc(r[labelKey])}</button>`
                  : `<span style="font-weight:550">${esc(r[labelKey])}</span>`}
                <span>
                  <strong>${esc(formatFn(r[valueKey]))}</strong>
                  ${secondaryFn ? `<span class="small muted"> · ${esc(secondaryFn(r))}</span>` : ''}
                </span>
              </div>
              <div class="step-bar-track" style="height:6px">
                <span style="width:${w.toFixed(1)}%;background:${color}"></span>
              </div>
            </div>
          `;
        })
        .join('')}
    </div>
  `;
}

export function renderQuotaHistorySvg(points) {
  if (!points || !points.length) {
    return `<div class="empty-state">No timestamped quota observations recorded yet.</div>`;
  }
  const ordered = [...points].sort((a, b) => a.observed_at - b.observed_at);
  const w = 620;
  const h = 150;
  const padL = 40;
  const padR = 16;
  const padT = 12;
  const padB = 26;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  const tMin = ordered[0].observed_at;
  const tMax = Math.max(tMin + 60, ordered[ordered.length - 1].observed_at);
  const xOf = (t) => padL + ((t - tMin) / (tMax - tMin)) * plotW;
  const yOf = (pct) => padT + (1 - Math.min(100, Math.max(0, pct)) / 100) * plotH;

  // Split polyline segments across reset boundaries so we never draw false continuous lines across a quota reset!
  const segments = [];
  let currentSeg = [];
  let prevReset = null;
  for (const pt of ordered) {
    if (currentSeg.length && prevReset && pt.resets_at && pt.resets_at !== prevReset) {
      segments.push(currentSeg);
      currentSeg = [];
    }
    currentSeg.push(pt);
    prevReset = pt.resets_at;
  }
  if (currentSeg.length) segments.push(currentSeg);

  const linesSvg = segments
    .map((seg) => {
      if (seg.length < 2) return '';
      const pts = seg.map((p) => `${xOf(p.observed_at).toFixed(1)},${yOf(p.used_percent).toFixed(1)}`).join(' ');
      return `<polyline fill="none" stroke="var(--chart-cached)" stroke-width="2" points="${pts}"/>`;
    })
    .join('');

  const dotsSvg = ordered
    .map((p) => `<circle cx="${xOf(p.observed_at).toFixed(1)}" cy="${yOf(p.used_percent).toFixed(1)}" r="3.5" fill="var(--chart-cached)"><title>${esc(fmtDate(p.observed_at))}: ${esc(p.used_percent)}% used</title></circle>`)
    .join('');

  const gridY = [0, 50, 100]
    .map((pct) => {
      const y = yOf(pct).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="3 3"/><text x="${padL - 6}" y="${Number(y) + 4}" text-anchor="end" font-size="10" fill="var(--muted)">${pct}%</text>`;
    })
    .join('');

  return `
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:170px" role="img" aria-label="Observed quota percentage history">
      ${gridY}
      ${linesSvg}
      ${dotsSvg}
      <text x="${padL}" y="${h - 6}" font-size="10" fill="var(--muted)">${esc(fmtDate(ordered[0].observed_at))}</text>
      <text x="${w - padR}" y="${h - 6}" text-anchor="end" font-size="10" fill="var(--muted)">${esc(fmtDate(ordered[ordered.length - 1].observed_at))}</text>
    </svg>
  `;
}
