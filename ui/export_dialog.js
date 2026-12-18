// Universal Export Dialog (Phase 2 / DESIGN.md §5): Scope > Preset/Format > Content > Privacy > Preview > Copy/Download.
import { copyTextToClipboard, esc, fmtBytes, fmtInt, fmtMoney, icon, showToast, wrapFormSelects } from './format.js';
import { apiGet, apiPost, appState, buildSelectionParams } from './state.js';

const SECTION_LABELS = [
  ['prompt', 'Original prompt', false],
  ['model_effort', 'Models & effort', false],
  ['token_breakdown', 'Token breakdown', false],
  ['context_window', 'Context window & peak', false],
  ['steps', 'Model steps table', false],
  ['waterfall', 'Context growth waterfall', false],
  ['tool_names', 'Tool names & categories', false],
  ['timing', 'Elapsed & step timing', false],
  ['cost_savings', 'API equivalent & savings', false],
  ['provenance_coverage', 'Provenance & coverage', false],
  ['analysis_questions', 'AI review questions', false],
  ['insights', 'Insights', false],
  ['quota_observations', 'Quota observations', false],
  ['annotations', 'Local tags & notes', false],
  ['assistant_response', 'Assistant replies', true],
  ['tool_arguments', 'Raw tool arguments/paths', true],
  ['tool_results', 'Raw tool outputs/errors', true],
];

let presetsCache = null;

async function ensurePresetsLoaded() {
  if (!presetsCache) {
    presetsCache = await apiGet('/api/v2/export/presets');
  }
  return presetsCache;
}

export async function copyTurnForAiAnalysis(turnId) {
  try {
    const res = await apiPost('/api/v2/export/download', {
      preset: 'ai_analysis',
      format: 'markdown',
      delivery: 'json',
      selection: {
        scope_kind: 'single_turn',
        turn_ids: [turnId],
      },
    });
    if (res && typeof res.text === 'string') {
      await copyTextToClipboard(res.text, 'Copied AI-analysis Markdown report to clipboard');
    }
  } catch (err) {
    showToast(`Export copy failed: ${err.message}`);
  }
}

export async function openExportDialog(initialContext = {}) {
  const dlg = document.getElementById('exportDialog');
  const shell = document.getElementById('exportDialogContent');
  if (!dlg || !shell) return;

  const originEl = document.activeElement;
  shell.innerHTML = `<div class="modal-body"><div class="loading-panel">Loading export options…</div></div>`;
  if (!dlg.open) dlg.showModal();

  let presetInfo;
  try {
    presetInfo = await ensurePresetsLoaded();
  } catch (err) {
    shell.innerHTML = `<div class="modal-body"><p>Could not load export presets: ${esc(err.message)}</p></div>`;
    return;
  }

  const savedPrefPreset = localStorage.getItem('tt_export_preset') || 'ai_analysis';
  const savedPrefFormat = localStorage.getItem('tt_export_format') || 'markdown';

  const selectedTurnIds = Array.from(appState.selectedTurnIds);
  let defaultScope = initialContext.scope_kind;
  if (!defaultScope) {
    if (initialContext.tool_call_ids?.length) defaultScope = 'single_tool';
    else if (initialContext.step_ids?.length) defaultScope = 'single_step';
    else if (initialContext.turn_ids?.length === 1) defaultScope = 'single_turn';
    else if (selectedTurnIds.length > 0) defaultScope = selectedTurnIds.length === 1 ? 'single_turn' : 'multi_turn';
    else defaultScope = 'filtered_view';
  }

  const initPresetId = initialContext.preset || savedPrefPreset;
  const builtin = presetInfo.builtin_presets || {};
  const activePresetObj = builtin[initPresetId] || builtin.ai_analysis;

  const dialogState = {
    scopeKind: defaultScope,
    turnIds: initialContext.turn_ids || (selectedTurnIds.length ? selectedTurnIds : (appState.inspectedTurnId ? [appState.inspectedTurnId] : [])),
    stepIds: initialContext.step_ids || [],
    toolCallIds: initialContext.tool_call_ids || [],
    sessionId: initialContext.session_id || appState.inspectedTurnDetail?.session_id || '',
    projectId: initialContext.project_id || appState.filters.project || appState.inspectedTurnDetail?.project_id || '',
    modelScope: appState.filters.modelScope || 'matching_steps',
    reportPeriod: initialContext.report_period || '', // 'weekly' | 'monthly'
    preset: initPresetId,
    format: initialContext.format || activePresetObj?.default_format || savedPrefFormat,
    sections: new Set(activePresetObj?.sections || SECTION_LABELS.slice(0, 11).map((x) => x[0])),
    privacy: {
      redact_secrets: activePresetObj?.privacy?.redact_secrets ?? true,
      redact_paths: activePresetObj?.privacy?.redact_paths ?? true,
      redact_pii: activePresetObj?.privacy?.redact_pii ?? true,
      strip_tool_targets: activePresetObj?.privacy?.strip_tool_targets ?? false,
    },
    previewData: null,
    conflictError: null,
    busy: false,
  };

  function buildExportSelectionPayload() {
    const sk = dialogState.scopeKind;
    if (sk === 'single_turn' || sk === 'multi_turn') {
      return {
        scope_kind: sk,
        turn_ids: dialogState.turnIds,
        models: appState.filters.model ? [appState.filters.model] : undefined,
        model_scope: dialogState.modelScope,
      };
    }
    if (sk === 'single_step') {
      return { scope_kind: 'single_step', step_ids: dialogState.stepIds };
    }
    if (sk === 'single_tool') {
      return { scope_kind: 'single_tool', tool_call_ids: dialogState.toolCallIds };
    }
    if (sk === 'session') {
      return { scope_kind: 'session', session_ids: dialogState.sessionId ? [dialogState.sessionId] : [] };
    }
    if (sk === 'project') {
      return { scope_kind: 'project', project_ids: dialogState.projectId ? [dialogState.projectId] : [] };
    }
    if (sk === 'all_history') {
      return { scope_kind: 'all_history' };
    }
    if (sk === 'weekly_report' || sk === 'monthly_report') {
      return {
        ...buildSelectionParams(),
        scope_kind: sk,
        days: sk === 'monthly_report' ? 30 : 7,
      };
    }
    return {
      ...buildSelectionParams({ model_scope: dialogState.modelScope }),
      scope_kind: 'filtered_view',
    };
  }

  function buildRequestBody(includeExpectedVersion = false) {
    const isPeriodic = dialogState.scopeKind === 'weekly_report' || dialogState.scopeKind === 'monthly_report';
    const body = {
      preset: dialogState.preset,
      format: dialogState.format,
      sections: Array.from(dialogState.sections),
      privacy: { ...dialogState.privacy },
      selection: buildExportSelectionPayload(),
    };
    if (isPeriodic) {
      body.period = dialogState.scopeKind === 'monthly_report' ? 'monthly' : 'weekly';
    }
    if (includeExpectedVersion && dialogState.previewData?.dataset_version) {
      body.expected_dataset_version = dialogState.previewData.dataset_version;
    }
    return body;
  }

  let previewRevision = 0;
  async function refreshPreview() {
    const revision = ++previewRevision;
    dialogState.previewData = null;
    dialogState.busy = true;
    dialogState.conflictError = null;
    renderDialog();
    try {
      const isPeriodic = dialogState.scopeKind === 'weekly_report' || dialogState.scopeKind === 'monthly_report';
      const endpoint = isPeriodic ? '/api/v2/reports/preview' : '/api/v2/export/preview';
      const preview = await apiPost(endpoint, buildRequestBody(false));
      if (revision === previewRevision) dialogState.previewData = preview;
    } catch (err) {
      if (revision === previewRevision) dialogState.conflictError = err.message;
    } finally {
      if (revision === previewRevision) {
        dialogState.busy = false;
        renderDialog();
      }
    }
  }

  function applyPreset(presetId) {
    dialogState.preset = presetId;
    localStorage.setItem('tt_export_preset', presetId);
    let p = presetInfo.builtin_presets?.[presetId];
    if (!p && presetInfo.saved_presets) {
      const found = presetInfo.saved_presets.find((sp) => sp.name === presetId);
      if (found) p = found.preset;
    }
    if (p) {
      if (p.default_format) {
        dialogState.format = p.default_format;
        localStorage.setItem('tt_export_format', dialogState.format);
      }
      if (Array.isArray(p.sections)) {
        dialogState.sections = new Set(p.sections);
      }
      if (p.privacy) {
        dialogState.privacy = {
          redact_secrets: p.privacy.redact_secrets ?? true,
          redact_paths: p.privacy.redact_paths ?? true,
          redact_pii: p.privacy.redact_pii ?? true,
          strip_tool_targets: p.privacy.strip_tool_targets ?? false,
        };
      }
    }
  }

  async function handleCopy() {
    if (!dialogState.previewData) await refreshPreview();
    try {
      const isPeriodic = dialogState.scopeKind === 'weekly_report' || dialogState.scopeKind === 'monthly_report';
      const endpoint = isPeriodic ? '/api/v2/reports/download' : '/api/v2/export/download';
      const res = await apiPost(endpoint, { ...buildRequestBody(true), delivery: 'json' });
      if (res && typeof res.text === 'string') {
        await copyTextToClipboard(res.text, `Copied ${res.filename} to clipboard`);
      }
    } catch (err) {
      if (err.status === 409 || err.status === 413) {
        dialogState.conflictError = err.payload?.message || 'Export could not be generated. Adjust options and retry.';
        renderDialog();
      } else {
        showToast(`Copy failed: ${err.message}`);
      }
    }
  }

  async function handleDownload() {
    if (!dialogState.previewData) await refreshPreview();
    try {
      const isPeriodic = dialogState.scopeKind === 'weekly_report' || dialogState.scopeKind === 'monthly_report';
      const endpoint = isPeriodic ? '/api/v2/reports/download' : '/api/v2/export/download';
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'X-Tracker': 'local', 'Content-Type': 'application/json' },
        body: JSON.stringify(buildRequestBody(true)),
      });
      if (res.status === 409 || res.status === 413) {
        const errJson = await res.json();
        dialogState.conflictError = errJson.message || 'Export could not be generated. Adjust options and retry.';
        renderDialog();
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const filename = dialogState.previewData?.filename || 'tokentracker-export.txt';
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      showToast(`Downloaded ${filename}`);
    } catch (err) {
      showToast(`Download failed: ${err.message}`);
    }
  }

  async function handleSavePreset() {
    const name = window.prompt('Save current export switches as local preset name:');
    if (!name || !name.trim()) return;
    try {
      const resp = await apiPost('/api/v2/export/presets', {
        action: 'save',
        name: name.trim(),
        preset: {
          default_format: dialogState.format,
          sections: Array.from(dialogState.sections),
          privacy: { ...dialogState.privacy },
        },
      });
      presetInfo.saved_presets = resp.saved_presets || [];
      dialogState.preset = name.trim();
      showToast(`Saved export preset "${name.trim()}"`);
      renderDialog();
    } catch (err) {
      showToast(`Could not save preset: ${err.message}`);
    }
  }

  function closeDialog() {
    dlg.close();
    if (originEl && typeof originEl.focus === 'function') {
      originEl.focus();
    }
  }

  function renderDialog() {
    const scrollTop = shell.querySelector('.modal-body')?.scrollTop || 0;
    const expanded = shell.querySelector('.export-sections')?.open;
    const active = shell.contains(document.activeElement) ? document.activeElement : null;
    const prev = dialogState.conflictError ? null : dialogState.previewData;
    const counts = prev?.selected_counts || {};
    const totals = prev?.totals || {};
    const hasSensitive = ['assistant_response', 'tool_arguments', 'tool_results'].some((s) => dialogState.sections.has(s)) || !dialogState.privacy.redact_secrets;

    const scopeOptions = [];
    if (dialogState.turnIds.length === 1) scopeOptions.push(['single_turn', 'Selected prompt']);
    if (dialogState.turnIds.length > 1) scopeOptions.push(['multi_turn', `Selected prompts (${dialogState.turnIds.length})`]);
    if (dialogState.stepIds.length) scopeOptions.push(['single_step', 'Selected model step only']);
    if (dialogState.toolCallIds.length) scopeOptions.push(['single_tool', 'Selected tool and step context']);
    if (dialogState.sessionId) scopeOptions.push(['session', 'Current session']);
    if (dialogState.projectId) scopeOptions.push(['project', 'Current project']);
    scopeOptions.push(['filtered_view', 'Filtered view · all pages']);
    scopeOptions.push(['weekly_report', 'Weekly activity report (last 7 days)']);
    scopeOptions.push(['monthly_report', 'Monthly activity report (last 30 days)']);
    scopeOptions.push(['all_history', 'All local history']);

    const showModelScopeChoice = Boolean(appState.filters.model) || Boolean(appState.inspectedTurnDetail?.is_mixed_model);

    const presetOptions = [
      ...Object.values(presetInfo.builtin_presets || {}).map((p) => [p.id, p.label]),
      ...(presetInfo.saved_presets || []).map((sp) => [sp.name, `Saved: ${sp.name}`]),
    ];

    shell.innerHTML = `
      <div class="modal-header">
        <h2 id="exportDialogTitle">Export activity</h2>
        <button type="button" class="btn-icon" id="closeExportModalBtn" aria-label="Close export dialog">${icon('x', 16)}</button>
      </div>
      <div class="modal-body">
        ${dialogState.conflictError ? `
          <div class="inline-notice warning">
            <div><strong>Dataset updated:</strong> ${esc(dialogState.conflictError)}</div>
            <button type="button" class="btn btn-sm" id="regenConflictBtn">Regenerate preview</button>
          </div>
        ` : ''}

        <!-- 1. Scope & 2. Preset/Format -->
        <div class="form-grid">
          <div class="form-field">
            <label for="expScopeSelect">Scope</label>
            <select id="expScopeSelect" style="max-width:100%">
              ${scopeOptions.map(([val, lbl]) => `<option value="${esc(val)}" ${dialogState.scopeKind === val ? 'selected' : ''}>${esc(lbl)}</option>`).join('')}
            </select>
          </div>

          <div class="form-field">
            <label for="expPresetSelect">Preset</label>
            <div style="display:flex;gap:6px;align-items:center">
              <select id="expPresetSelect" style="flex:1;max-width:100%">
                ${presetOptions.map(([val, lbl]) => `<option value="${esc(val)}" ${dialogState.preset === val ? 'selected' : ''}>${esc(lbl)}</option>`).join('')}
              </select>
              <button type="button" class="btn btn-sm" id="expSavePresetBtn" title="Save current switches as local preset">Save</button>
            </div>
          </div>

          <div class="form-field">
            <label for="expFormatSelect">File format</label>
            <select id="expFormatSelect" style="max-width:100%">
              <option value="markdown" ${dialogState.format === 'markdown' ? 'selected' : ''}>Markdown</option>
              <option value="json" ${dialogState.format === 'json' ? 'selected' : ''}>JSON</option>
              <option value="csv" ${dialogState.format === 'csv' ? 'selected' : ''}>CSV or CSV bundle</option>
              <option value="html" ${dialogState.format === 'html' ? 'selected' : ''}>Offline HTML</option>
            </select>
          </div>
        </div>

        ${showModelScopeChoice ? `
          <div class="form-field">
            <label for="expModelScopeSelect">Mixed-model turn handling</label>
            <select id="expModelScopeSelect" style="max-width:360px">
              <option value="matching_steps" ${dialogState.modelScope === 'matching_steps' ? 'selected' : ''}>Matching model steps only</option>
              <option value="whole_turn" ${dialogState.modelScope === 'whole_turn' ? 'selected' : ''}>Whole conversation turn (all models in turn)</option>
            </select>
          </div>
        ` : ''}

        <details class="export-sections" ${expanded ? 'open' : ''}>
          <summary>Included sections · ${dialogState.sections.size} selected</summary>
          <div class="export-checks-grid">
            ${SECTION_LABELS.map(([secKey, lbl, isSens]) => `
              <label class="check-row">
                <input type="checkbox" data-exp-sec="${esc(secKey)}" ${dialogState.sections.has(secKey) ? 'checked' : ''}>
                <span>${esc(lbl)}${isSens ? ' <span class="tag tag-warning">Sensitive</span>' : ''}</span>
              </label>
            `).join('')}
          </div>
        </details>

        <!-- 4. Privacy & Redaction -->
        <div class="panel" style="padding:12px 14px;background:var(--surface-subtle)">
          <strong style="font-size:13px;display:block;margin-bottom:6px">Privacy and redaction</strong>
          <div class="export-checks-grid">
            <label class="check-row">
              <input type="checkbox" id="expRedSecrets" ${dialogState.privacy.redact_secrets ? 'checked' : ''}>
              <span>Redact likely API keys, auth headers &amp; secret env vars</span>
            </label>
            <label class="check-row">
              <input type="checkbox" id="expRedPaths" ${dialogState.privacy.redact_paths ? 'checked' : ''}>
              <span>Redact workspace, username &amp; home paths</span>
            </label>
            <label class="check-row">
              <input type="checkbox" id="expRedPii" ${dialogState.privacy.redact_pii ? 'checked' : ''}>
              <span>Redact email addresses &amp; credentialed URLs</span>
            </label>
          </div>
          <p class="small muted" style="margin-top:8px">
            ${prev?.privacy ? `<strong>${fmtInt(prev.privacy.total_redactions)} redactions in preview.</strong> ` : ''}
            ${esc(presetInfo.redaction_disclaimer || '')}
          </p>
        </div>

        ${hasSensitive ? `
          <div class="inline-notice warning">
            <div><strong>Sensitive content enabled:</strong> Raw tool arguments, outputs, assistant replies, or unredacted secrets are active. Inspect the preview carefully before sharing externally.</div>
          </div>
        ` : ''}

        <!-- 5. Exact Transformed Preview -->
        <div>
          <div class="panel-header" style="margin-bottom:6px">
            <strong style="font-size:13px">Preview (${esc(prev?.filename || 'generating…')})</strong>
            <span class="small muted">
              ${prev ? `${fmtInt(counts.tool_calls)} tool calls · Est. ${fmtMoney(totals.cost_usd, totals.pricing_status)} · ${fmtBytes(prev.byte_size)}` : ''}
            </span>
          </div>
          ${prev?.limitations?.length ? `
            <ul class="small muted" style="margin:0 0 8px 18px;padding:0">
              ${prev.limitations.map((l) => `<li>${esc(l)}</li>`).join('')}
            </ul>
          ` : ''}
          <pre class="export-preview-pre" tabindex="0">${dialogState.busy ? 'Generating exact transformed preview…' : esc(prev?.preview_text || 'No preview available.')}</pre>
        </div>
      </div>

      <div class="modal-footer">
        <span class="small muted">
          ${prev ? `Local export · ${fmtInt(counts.turns)} ${counts.turns === 1 ? 'prompt' : 'prompts'} · ${fmtInt(counts.steps)} ${counts.steps === 1 ? 'step' : 'steps'}` : 'Preparing snapshot…'}
        </span>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn" id="cancelExportBtn">Cancel</button>
          <button type="button" class="btn" id="refreshPreviewBtn" ${dialogState.busy ? 'disabled' : ''}>Preview</button>
          ${(!prev || prev.can_copy_clipboard) ? `
            <button type="button" class="btn" id="copyExportBtn" ${dialogState.busy || !prev ? 'disabled' : ''}>
              ${icon('copy', 14)}<span>Copy</span>
            </button>
          ` : ''}
          <button type="button" class="btn btn-primary" id="downloadExportBtn" ${dialogState.busy || !prev ? 'disabled' : ''}>
            ${icon('download', 14)}<span>Download</span>
          </button>
        </div>
      </div>
    `;

    wrapFormSelects(shell);
    shell.querySelector('.modal-body').scrollTop = scrollTop;
    if (active) {
      const target = active.dataset.expSec
        ? shell.querySelector(`[data-exp-sec="${active.dataset.expSec}"]`)
        : document.getElementById(active.id);
      target?.focus({ preventScroll: true });
    }

    shell.querySelector('#closeExportModalBtn').onclick = closeDialog;
    shell.querySelector('#cancelExportBtn').onclick = closeDialog;
    shell.querySelector('#refreshPreviewBtn').onclick = async () => {
      await refreshPreview();
      shell.querySelector('.export-preview-pre')?.focus();
    };
    if (shell.querySelector('#regenConflictBtn')) {
      shell.querySelector('#regenConflictBtn').onclick = refreshPreview;
    }
    if (shell.querySelector('#copyExportBtn')) {
      shell.querySelector('#copyExportBtn').onclick = handleCopy;
    }
    shell.querySelector('#downloadExportBtn').onclick = handleDownload;
    shell.querySelector('#expSavePresetBtn').onclick = handleSavePreset;

    shell.querySelector('#expScopeSelect').onchange = (e) => {
      dialogState.scopeKind = e.target.value;
      refreshPreview();
    };
    shell.querySelector('#expPresetSelect').onchange = (e) => {
      applyPreset(e.target.value);
      refreshPreview();
    };
    shell.querySelector('#expFormatSelect').onchange = (e) => {
      dialogState.format = e.target.value;
      localStorage.setItem('tt_export_format', dialogState.format);
      refreshPreview();
    };
    if (shell.querySelector('#expModelScopeSelect')) {
      shell.querySelector('#expModelScopeSelect').onchange = (e) => {
        dialogState.modelScope = e.target.value;
        refreshPreview();
      };
    }

    shell.querySelectorAll('[data-exp-sec]').forEach((cb) => {
      cb.onchange = () => {
        const key = cb.dataset.expSec;
        if (cb.checked) dialogState.sections.add(key);
        else dialogState.sections.delete(key);
        refreshPreview();
      };
    });

    shell.querySelector('#expRedSecrets').onchange = (e) => {
      dialogState.privacy.redact_secrets = e.target.checked;
      refreshPreview();
    };
    shell.querySelector('#expRedPaths').onchange = (e) => {
      dialogState.privacy.redact_paths = e.target.checked;
      refreshPreview();
    };
    shell.querySelector('#expRedPii').onchange = (e) => {
      dialogState.privacy.redact_pii = e.target.checked;
      refreshPreview();
    };
  }

  dlg.onclick = (e) => {
    if (e.target === dlg) closeDialog();
  };

  await refreshPreview();
}
