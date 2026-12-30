
// ── Server logs viewer (issue #454) ─────────────────────────────────────────
let _logsRawText = '';
let _logsAutoTimer = null;

async function openLogsViewer() {
  document.getElementById('logs-modal-overlay').style.display = 'block';
  document.getElementById('logs-modal').style.display = 'flex';
  await refreshLogs();
}

function closeLogsViewer() {
  document.getElementById('logs-modal-overlay').style.display = 'none';
  document.getElementById('logs-modal').style.display = 'none';
  if (_logsAutoTimer) { clearInterval(_logsAutoTimer); _logsAutoTimer = null; }
}

async function refreshLogs() {
  try {
    const res = await fetch('/api/logs?lines=800');
    _logsRawText = res.ok ? await res.text() : `Failed to load logs (${res.status})`;
  } catch (e) {
    _logsRawText = 'Failed to load logs: ' + e.message;
  }
  _applyLogsFilter();
}

function _applyLogsFilter() {
  const body = document.getElementById('logs-body');
  const q = (document.getElementById('logs-filter')?.value || '').toLowerCase();
  const text = q
    ? _logsRawText.split('\n').filter(line => line.toLowerCase().includes(q)).join('\n')
    : _logsRawText;
  body.textContent = text;
  body.scrollTop = body.scrollHeight;
}

function toggleLogsAuto(checked) {
  if (_logsAutoTimer) { clearInterval(_logsAutoTimer); _logsAutoTimer = null; }
  if (checked) _logsAutoTimer = setInterval(refreshLogs, 2000);
}

async function openCostModal() {
  try {
    const data = await api('GET', '/api/costs');
    renderCostModal(data);
    document.getElementById('cost-modal-overlay').style.display = 'block';
    document.getElementById('cost-modal').style.display = 'flex';
  } catch (e) {
    showError('Failed to load cost data: ' + e.message);
  }
}

function closeCostModal() {
  document.getElementById('cost-modal-overlay').style.display = 'none';
  document.getElementById('cost-modal').style.display = 'none';
}

function _prettyModel(model) {
  return model
    .replace('claude-', '')
    .replace('-20251001', '')
    .replace('gpt-6-luna', 'GPT-6 Luna')
    .replace('gpt-6.2-sol', 'GPT-6.2 Sol')
    .replace('gpt-6.1-sol', 'GPT-6.1 Sol')
    .replace('gpt-6-sol', 'GPT-6 Sol')
    .replace('gpt-6-astra', 'GPT-6 Astra')
    .replace('gpt-5.6-luna', 'GPT-5.6 Luna')
    .replace('gpt-5.6-terra', 'GPT-5.6 Terra')
    .replace('gpt-5.6-sol', 'GPT-5.6 Sol')
    .replace('gpt-5.1', 'GPT-5.1')
    .replace('gpt-5-mini', 'GPT-5 Mini')
    .replace('gpt-4o-mini-transcribe', 'Whisper (audio)')
    .replace('deepseek-v4-flash', 'DeepSeek V4 Flash')
    .replace('deepseek-v4-pro', 'DeepSeek V4 Pro')
    .replace('deepseek-chat', 'DeepSeek V3')
    .replace('deepseek-reasoner', 'DeepSeek R1')
    .replace('glm-4-flash', 'GLM-4-Flash')
    .replace('glm-4-air', 'GLM-4-Air')
    .replace('qwen-turbo', 'Qwen Turbo')
    .replace('qwen-plus', 'Qwen Plus');
}

// called_at is stored as UTC "YYYY-MM-DD HH:MM:SS" (SQLite datetime('now'),
// no timezone marker) — append 'Z' so Date parses it as UTC, then format in
// the viewer's local time. Today's calls show just HH:MM; older ones get the
// date prefixed.
function _fmtCostTime(calledAt) {
  const d = new Date(calledAt.replace(' ', 'T') + 'Z');
  const now = new Date();
  const pad = n => String(n).padStart(2, '0');
  const hhmm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const sameDay = d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  if (sameDay) return hhmm;
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hhmm}`;
}

function renderCostModal(data) {
  const fmt = n => '$' + n.toFixed(2);
  const fmtCost = n => (n === null || n === undefined) ? '?' : '$' + n.toFixed(4);

  let html = `<div class="cost-total">
    <span>${uiText("Total spent")} <b>${fmt(data.total_cost)}</b></span>
    <span>${uiText("Last 30 days")} <b>${fmt(data.total_cost_30d)}</b></span>
  </div>`;

  for (const b of data.balances || []) {
    let value;
    if (b.unsupported) {
      // The console URL is the only thing to do about a provider with no
      // balance API, so make it clickable instead of something to retype.
      let text = _escHtml(b.note || 'no balance API');
      if (b.console_url) {
        text += ` — <a href="${_escHtml(b.console_url)}" target="_blank" rel="noopener noreferrer">` +
          `${_escHtml(b.console_label || b.console_url)}</a>`;
      }
      value = `<span style="color:var(--muted)">${text}</span>`;
    } else if (b.balance == null) {
      value = `<span style="color:var(--muted)">${uiText("unavailable")}</span>`;
    } else {
      const symbol = b.currency === 'CNY' ? '¥' : (b.currency === 'USD' ? '$' : (b.currency + ' '));
      value = `${symbol}${b.balance}`;
    }
    html += `<div class="cost-balance">${_escHtml(b.provider)} balance: ${value}</div>`;
  }

  if (data.unknown_calls > 0) {
    html += `<div class="cost-warning">${data.unknown_calls} call(s) could not be priced ` +
      `(unknown models: ${data.unknown_models.join(', ')})</div>`;
  }

  if (!data.actions.length) {
    html += `<div class="cost-empty">${uiText("No API calls logged yet.")}</div>`;
  } else {
    html += '<table class="cost-table cost-actions-table"><tbody>';
    data.actions.forEach((a, idx) => {
      const callWord = a.call_count === 1 ? 'call' : 'calls';
      // Legacy actions (#537) are reconstructed from time-adjacency, not a real
      // action_id — flag them so the grouping reads as approximate, not exact.
      const approxTag = a.approx
        ? ` <span class="cost-approx-tag" title="${uiText("Grouped by timing — these calls predate per-action tracking, so the grouping is approximate.")}">${uiText("≈ grouped")}</span>`
        : '';
      html += `<tr class="cost-action-row" onclick="toggleCostAction(${idx})">
        <td class="cost-action-arrow" id="cost-action-arrow-${idx}">&#9656;</td>
        <td class="cost-action-time">${_fmtCostTime(a.started_at)}</td>
        <td class="cost-action-label">${_escHtml(a.label)}${approxTag}</td>
        <td class="cost-num" style="color:var(--muted)">${a.call_count} ${callWord}</td>
        <td class="cost-num cost-value">${fmtCost(a.total_cost)}</td>
      </tr>`;
      html += `<tr class="cost-action-detail" id="cost-action-${idx}" style="display:none">
        <td colspan="5">
          <table class="cost-table cost-calls-table">
            <thead><tr>
              <th>${uiText("Time")}</th><th>${uiText("Model")}</th><th>${uiText("Purpose")}</th><th>${uiText("Tokens in / out")}</th>
              <th style="text-align:right">${uiText("Cost")}</th><th></th>
            </tr></thead>
            <tbody>`;
      for (const c of a.calls) {
        const model = _prettyModel(c.model);
        const cachedTitle = c.cached_input_tokens > 0
          ? ` title="(${c.cached_input_tokens.toLocaleString()} cached)"` : '';
        const promptBtn = (c.has_prompt
          ? `<button class="cost-prompt-btn" onclick="event.stopPropagation(); showCostPrompt(${c.id}, 'prompt')">Prompt</button>`
          : '') + (c.has_response
          ? ` <button class="cost-prompt-btn" onclick="event.stopPropagation(); showCostPrompt(${c.id}, 'response')">${uiText("Response")}</button>`
          : '');
        html += `<tr>
          <td>${_fmtCostTime(c.called_at)}</td>
          <td><span class="cost-model">${model}</span></td>
          <td style="color:var(--muted)">${_escHtml(c.purpose)}</td>
          <td class="cost-num" style="color:var(--muted)"${cachedTitle}>${c.input_tokens.toLocaleString()} / ${c.output_tokens.toLocaleString()}</td>
          <td class="cost-num cost-value">${fmtCost(c.cost)}</td>
          <td>${promptBtn}</td>
        </tr>`;
      }
      html += '</tbody></table></td></tr>';
    });
    html += '</tbody></table>';
  }

  html += `<div class="cost-footnote">Prices as of ${data.pricing_as_of}</div>`;

  document.getElementById('cost-modal-body').innerHTML = html;
}

function toggleCostAction(idx) {
  const row = document.getElementById('cost-action-' + idx);
  const arrow = document.getElementById('cost-action-arrow-' + idx);
  if (!row) return;
  const open = row.style.display !== 'none';
  row.style.display = open ? 'none' : 'table-row';
  arrow.innerHTML = open ? '&#9656;' : '&#9662;';
}

// Shared monospace text overlay: the cost page's prompt/response viewer and the
// starred-sentence prompt link (#697) show the same kind of thing, so they use
// the same box rather than each growing their own.
function _openPromptOverlay(title) {
  let overlay = document.getElementById('cost-prompt-overlay');
  if (!overlay) {
    overlay = document.createElement('div');
    overlay.id = 'cost-prompt-overlay';
    overlay.className = 'cost-prompt-overlay';
    overlay.innerHTML = `
      <div class="cost-prompt-box">
        <div class="cost-prompt-header">
          <span id="cost-prompt-title">Prompt</span>
          <button class="cost-prompt-close" onclick="closeCostPrompt()">&times;</button>
        </div>
        <pre class="cost-prompt-body" id="cost-prompt-body">${uiText("Loading…")}</pre>
      </div>`;
    overlay.addEventListener('click', e => { if (e.target === overlay) closeCostPrompt(); });
    document.body.appendChild(overlay);
  }
  overlay.style.display = 'flex';
  document.getElementById('cost-prompt-title').textContent = title;
  const body = document.getElementById('cost-prompt-body');
  body.textContent = uiText('Loading…');
  return body;
}

async function showCostPrompt(callId, kind = 'prompt') {
  const body = _openPromptOverlay(kind === 'response' ? 'Response' : 'Prompt');
  try {
    const data = await api('GET', `/api/costs/call/${callId}`);
    body.textContent = data[kind] || `(no ${kind} stored)`;
  } catch (e) {
    body.textContent = `Failed to load ${kind}: ` + e.message;
  }
}

// The prompt that generated a starred sentence (#697) — the reason for starring
// it in the first place is being able to come back and read this.
async function showStoryPrompt(storyId) {
  const body = _openPromptOverlay('Prompt');
  try {
    const d = await api('GET', `/api/story-prompt/${storyId}`);
    document.getElementById('cost-prompt-title').textContent =
      `Prompt — ${d.mode}${d.model ? ` · ${d.model}` : ''} · ${d.date}`;
    // An empty prompt is a normal state (legacy story, or the offline snapshot
    // strips prompt_text) — say which, don't show an empty box.
    body.textContent = d.prompt ||
      '(no prompt stored for this story — either it predates prompt logging, ' +
      'or this database is an offline snapshot, which clears prompt_text to save space)';
  } catch (e) {
    body.textContent = 'Failed to load prompt: ' + e.message;
  }
}

function closeCostPrompt() {
  const overlay = document.getElementById('cost-prompt-overlay');
  if (overlay) overlay.style.display = 'none';
}

// ── Prompt template editor (issue #581, versioned presets since #610) ───────
// Edit the full prompt of the currently selected story mode; dynamic content
// ({words}, {topic}, …) stays as placeholders so the word list never clutters
// the editor. Each mode can hold several named versions (prompt_presets
// table); at most one is "active" and applies everywhere the mode
// generates — full stories and Again single-sentence regens alike. No
// active version = built-in default.
let _promptEditorMode = null;
let _promptEditorData = null;  // last GET /api/prompt-template/{mode} response

async function openPromptEditor() {
  const mode = document.getElementById('setup-mode').value;
  let overlay = document.getElementById('prompt-editor-overlay');
  if (!overlay) {
    overlay = document.createElement('div');
    overlay.id = 'prompt-editor-overlay';
    overlay.className = 'cost-prompt-overlay';
    overlay.innerHTML = `
      <div class="prompt-editor-box">
        <div class="prompt-editor-header">
          <div class="prompt-editor-header-titles">
            <span id="prompt-editor-title">${uiText("Prompt template")}</span>
            <span id="prompt-editor-subtitle"></span>
          </div>
          <button class="prompt-editor-close" onclick="closePromptEditor()">&times;</button>
        </div>
        <div class="prompt-editor-body">
          <div class="prompt-editor-toolbar">
            <div class="prompt-editor-field">
              <label class="prompt-editor-label">Version</label>
              <select id="prompt-preset-select" class="edit-input" onchange="onPromptPresetChange()"></select>
            </div>
            <div class="prompt-editor-field">
              <label class="prompt-editor-label">${uiText("New version name")}</label>
              <input id="prompt-preset-name" class="edit-input" placeholder="${uiText("Name for new version")}">
            </div>
          </div>
          <div id="prompt-editor-vars" class="prompt-editor-vars"></div>
          <textarea id="prompt-editor-text" class="prompt-editor-text" spellcheck="false"></textarea>
          <div id="prompt-editor-error" class="prompt-editor-error" style="display:none"></div>
        </div>
        <div class="prompt-editor-footer">
          <button class="prompt-editor-ghost" onclick="resetPromptTemplate()">${uiText("Reset to default")}</button>
          <button class="prompt-editor-ghost prompt-editor-danger" onclick="deletePromptPreset()">${uiText("Delete")}</button>
          <span style="flex:1"></span>
          <button class="prompt-editor-secondary" onclick="savePromptPresetAsNew()">${uiText("Save as new")}</button>
          <button class="edit-save-btn" title="${uiText("Save (⌘S)")}" onclick="savePromptTemplate()">${uiText("Save")}</button>
        </div>
      </div>`;
    overlay.addEventListener('click', e => { if (e.target === overlay) closePromptEditor(); });
    overlay.addEventListener('keydown', e => {
      if (overlay.style.display === 'none') return;
      if ((e.metaKey || e.ctrlKey) && e.key === 's') {
        e.preventDefault();
        e.stopPropagation();
        savePromptTemplate();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        closePromptEditor();
      }
    });
    document.body.appendChild(overlay);
  }
  overlay.style.display = 'flex';
  overlay.tabIndex = -1;
  overlay.focus();
  _promptEditorMode = mode;
  await loadPromptEditor();
}

// #1218: the editor is a full-screen overlay (z-index above #error-banner),
// so showError() messages are invisible while it's open — show errors inline.
function _promptEditorError(msg) {
  const box = document.getElementById('prompt-editor-error');
  if (!box) return;
  box.textContent = msg || '';
  box.style.display = msg ? 'block' : 'none';
}

// Inserts a placeholder chip's text at the textarea's current cursor
// position and refocuses it there (click target for #prompt-editor-vars chips).
function _insertPromptPlaceholder(text) {
  const ta = document.getElementById('prompt-editor-text');
  if (!ta) return;
  const start = ta.selectionStart ?? ta.value.length;
  const end = ta.selectionEnd ?? ta.value.length;
  ta.value = ta.value.slice(0, start) + text + ta.value.slice(end);
  ta.focus();
  ta.selectionStart = ta.selectionEnd = start + text.length;
}

// Rebuilds the title bar: "Prompt template" + a mode badge, and a subtitle
// naming the currently active version (or "built-in default").
function _setPromptEditorHeader(mode, activeName) {
  const title = document.getElementById('prompt-editor-title');
  const subtitle = document.getElementById('prompt-editor-subtitle');
  title.textContent = uiText('Prompt template');
  const badge = document.createElement('span');
  badge.className = 'prompt-editor-mode';
  badge.textContent = mode;
  title.appendChild(badge);
  subtitle.textContent = 'Active: ' + (activeName || 'built-in default');
}

// (Re)loads the mode's template metadata + presets from the server and
// refreshes the title, placeholder hint, preset dropdown and textarea.
async function loadPromptEditor() {
  const mode = _promptEditorMode;
  const title = document.getElementById('prompt-editor-title');
  const subtitle = document.getElementById('prompt-editor-subtitle');
  const ta = document.getElementById('prompt-editor-text');
  const select = document.getElementById('prompt-preset-select');
  document.getElementById('prompt-preset-name').value = '';
  _promptEditorError('');
  title.textContent = uiText('Loading…');
  subtitle.textContent = '';
  ta.value = '';
  try {
    const data = await api('GET', `/api/prompt-template/${mode}`);
    _promptEditorData = data;

    // Build the placeholder chips via the DOM, not an HTML string —
    // clicking a chip inserts it into the textarea at the cursor.
    const varsBox = document.getElementById('prompt-editor-vars');
    varsBox.innerHTML = '';
    const label = document.createElement('span');
    label.textContent = uiText('Placeholders:');
    varsBox.appendChild(label);
    data.variables.forEach(v => {
      const chip = document.createElement('code');
      chip.className = 'prompt-editor-chip';
      chip.textContent = `{${v}}`;
      chip.title = 'Click to insert';
      chip.onclick = () => _insertPromptPlaceholder(`{${v}}`);
      varsBox.appendChild(chip);
    });
    ta.value = data.template;

    // Build options via the DOM, not an HTML string — preset names are free
    // text and would break the markup on a quote or angle bracket.
    select.innerHTML = '';
    const defaultOpt = new Option('Built-in default', '');
    select.appendChild(defaultOpt);
    data.presets.forEach(p => select.appendChild(new Option(p.name, String(p.id))));
    select.value = data.active_id != null ? String(data.active_id) : '';

    const active = data.presets.find(p => p.is_active);
    _setPromptEditorHeader(mode, active ? active.name : null);
  } catch (e) {
    title.textContent = uiText('Failed to load template');
    ta.value = e.message;
  }
}

// Switching the dropdown activates the chosen preset (or deactivates all
// presets for "Built-in default") and reloads the editor with its content.
async function onPromptPresetChange() {
  const select = document.getElementById('prompt-preset-select');
  const value = select.value;
  try {
    if (value) {
      await api('POST', `/api/prompt-presets/${value}/activate`);
    } else {
      await api('DELETE', `/api/prompt-template/${_promptEditorMode}`);
    }
    await loadPromptEditor();
  } catch (e) {
    _promptEditorError('Failed to switch version: ' + e.message);
  }
}

// Picks a name that doesn't collide with an existing preset for this mode,
// e.g. "Custom", "Custom 2", "Custom 3" — used when the name field is empty
// and there's no active preset to overwrite (#1218).
function _uniquePromptPresetName() {
  const existing = new Set((_promptEditorData && _promptEditorData.presets || []).map(p => p.name));
  if (!existing.has('Custom')) return 'Custom';
  let i = 2;
  while (existing.has(`Custom ${i}`)) i++;
  return `Custom ${i}`;
}

async function savePromptTemplate() {
  if (!_promptEditorMode) return;
  const template = document.getElementById('prompt-editor-text').value;
  const activeId = _promptEditorData && _promptEditorData.active_id;
  try {
    if (activeId != null) {
      await api('PUT', `/api/prompt-presets/${activeId}`, { template });
    } else {
      const name = document.getElementById('prompt-preset-name').value.trim() || _uniquePromptPresetName();
      await api('POST', `/api/prompt-presets/${_promptEditorMode}`, { name, template });
    }
    await loadPromptEditor();
    closePromptEditor();
  } catch (e) {
    _promptEditorError('Save failed: ' + e.message);
  }
}

async function savePromptPresetAsNew() {
  if (!_promptEditorMode) return;
  const name = document.getElementById('prompt-preset-name').value.trim();
  if (!name) {
    _promptEditorError('Enter a name for the new version.');
    return;
  }
  const template = document.getElementById('prompt-editor-text').value;
  try {
    await api('POST', `/api/prompt-presets/${_promptEditorMode}`, { name, template });
    await loadPromptEditor();
  } catch (e) {
    _promptEditorError('Save failed: ' + e.message);
  }
}

async function deletePromptPreset() {
  const activeId = _promptEditorData && _promptEditorData.active_id;
  if (activeId == null) {
    _promptEditorError('Select a saved version to delete.');
    return;
  }
  if (!await showConfirm('Delete this prompt version? This cannot be undone.')) return;
  try {
    await api('DELETE', `/api/prompt-presets/${activeId}`);
    await loadPromptEditor();
  } catch (e) {
    _promptEditorError('Delete failed: ' + e.message);
  }
}

async function resetPromptTemplate() {
  if (!_promptEditorMode) return;
  try {
    await api('DELETE', `/api/prompt-template/${_promptEditorMode}`);
    await loadPromptEditor();
  } catch (e) {
    _promptEditorError('Reset failed: ' + e.message);
  }
}

function closePromptEditor() {
  const overlay = document.getElementById('prompt-editor-overlay');
  if (overlay) overlay.style.display = 'none';
}

function renderStats(data) {
  // Big numbers
  document.getElementById('stat-grid').innerHTML = [
    { num: data.streak_days,    label: 'Day streak' },
    { num: data.total_words,    label: 'Total words' },
    { num: data.reviews_today,  label: 'Reviews today' },
    { num: data.new_today,      label: 'New today' },
  ].map(s => `
    <div class="stat-card">
      <div class="stat-num">${s.num}</div>
      <div class="stat-label">${s.label}</div>
    </div>`).join('');

  // Bar chart
  const days = data.reviews_by_day || [];
  const maxCount = Math.max(...days.map(d => d.count), 1);
  document.getElementById('bar-chart').innerHTML = days.map(d => {
    const pct = Math.round((d.count / maxCount) * 100);
    const label = d.date.slice(5); // MM-DD
    return `
      <div class="bar-col" title="${d.date}: ${d.count}">
        <div class="bar-fill" style="height:${pct}%"></div>
        <div class="bar-day">${label}</div>
      </div>`;
  }).join('');

  // State pills
  const sc = data.state_counts || {};
  const STATES = ['new','learning','review','relearn','suspended'];
  document.getElementById('state-row').innerHTML = STATES.map(s => `
    <div class="state-pill">
      <div class="state-pill-num">${sc[s] || 0}</div>
      <div class="state-pill-label">${s}</div>
    </div>`).join('');
}

// ── Options modal ─────────────────────────────────────────────────────────────
let allPresets = [];

const CAT_LABELS = { listening: 'L – Listening', reading: 'R – Reading', creating: 'C – Creating' };

function _setCategoryOrderUI(order) {
  const list = document.getElementById('opt-cat-order-list');
  if (!list) return;
  list.innerHTML = '';
  order.forEach((cat, i) => {
    const li = document.createElement('li');
    li.dataset.cat = cat;
    li.innerHTML = `<span class="cat-order-label">${CAT_LABELS[cat] || cat}</span>
      <span class="cat-order-btns">
        <button type="button" aria-label="${uiText("Move up")}" onclick="_moveCatOrder(this,-1)" ${i === 0 ? 'disabled' : ''}>${uiIcon('chevron-up', 18)}</button>
        <button type="button" aria-label="${uiText("Move down")}" onclick="_moveCatOrder(this,1)"  ${i === order.length - 1 ? 'disabled' : ''}>${uiIcon('chevron-down', 18)}</button>
      </span>`;
    list.appendChild(li);
  });
}

function _moveCatOrder(btn, dir) {
  const li = btn.closest('li');
  const list = li.parentElement;
  const items = [...list.children];
  const idx = items.indexOf(li);
  const swapIdx = idx + dir;
  if (swapIdx < 0 || swapIdx >= items.length) return;
  if (dir === -1) list.insertBefore(li, items[swapIdx]);
  else list.insertBefore(items[swapIdx], li);
  const newOrder = [...list.children].map(el => el.dataset.cat);
  _setCategoryOrderUI(newOrder);
  _scheduleOptionsSave(0);  // programmatic change: no change/input event fires (#1761)
}

function _getCategoryOrderUI() {
  const list = document.getElementById('opt-cat-order-list');
  if (!list) return 'listening,reading,creating';
  return [...list.children].map(el => el.dataset.cat).join(',');
}

let currentPresetId = null;

// Show only the fields relevant to the chosen scheduler.
// FSRS on  → hide .sched-sm2 (graduating/easy interval)
// FSRS off → hide .sched-fsrs (desired retention, maximum interval)
function applySchedulerVisibility() {
  const fsrs = document.getElementById('opt-enable-fsrs').checked;
  document.querySelectorAll('.sched-sm2').forEach(el => { el.style.display = fsrs ? 'none' : ''; });
  document.querySelectorAll('.sched-fsrs').forEach(el => { el.style.display = fsrs ? '' : 'none'; });
}

// Learning-leech off → hide the threshold input (it only matters when on).
function applyLearningLeechVisibility() {
  const on = document.getElementById('opt-enable-learning-leech').checked;
  document.querySelectorAll('.learning-leech-row').forEach(el => { el.style.display = on ? '' : 'none'; });
}

// Hard & Good while learning: each setting only shows while the one it
// depends on is active.
//   Hard = fixed days off → Hard delay and everything Good-related are moot.
//   Good between Hard and Easy only fires when Hard shows exactly "1d", i.e. a
//   Hard delay of 1 ≤ days < 2 (srs._learning_good_compromise / _fmt_min);
//   otherwise a one-line hint says why the Good rows are gone.
//   Good position only matters while Good between Hard and Easy is on.
function applyHardGoodVisibility() {
  const show = (sel, on) => document.querySelectorAll(sel).forEach(el => { el.style.display = on ? '' : 'none'; });
  const hard = document.getElementById('opt-hard-1d').checked;
  const days = parseFloat(document.getElementById('opt-hard-days').value);
  const oneDay = isNaN(days) || (days >= 1 && days < 2);  // blank saves as 1
  const good = document.getElementById('opt-good-compromise').checked;
  show('.hard-1d-row', hard);
  show('.good-compromise-row', hard && oneDay);
  show('.good-compromise-pct-row', hard && oneDay && good);
  show('.good-compromise-off-hint', hard && !oneDay);
}

// Clickable ⓘ explanations for scheduling fields.
const INFO_TEXT = {
  enable_fsrs: ['Enable FSRS',
    'FSRS is a modern scheduler that models each card with Stability and Difficulty to predict the best review time. Turn it off to fall back to the legacy SM-2 (ease-factor) algorithm. Switching hides the fields that don\'t apply to the chosen scheduler.'],
  hard_1d: ['Hard = fixed days',
    'While a card is still in learning or relearning, pressing Hard sends it forward by a fixed number of days (set below) instead of repeating in a few minutes. Applies to both schedulers. Not part of classic Anki; turn it off for standard behaviour. Classic Anki repeats the card within minutes.'],
  good_compromise: ['Good between Hard and Easy',
    'When Hard and Good would both show 1 day during learning, Good jumps to a point between Hard and Easy (the percentage below) so the buttons differ. Not part of classic Anki. It is only shown while \'Hard = fixed days\' is on with a Hard delay of 1 day, because only then do Hard and Good collide.'],
  leech_threshold: ['Leech threshold',
    'A review card that you forget this many times is marked a leech and suspended. Classic Anki uses 8.'],
  learning_leech_threshold: ['Learning leech threshold',
    'A card still in learning that gets this many Again presses is marked a leech and suspended. Not part of classic Anki.'],
  sibling_separation: ['Sibling separation',
    'Cards of the same word (reading, listening, creating) are kept at least this many days apart, or 20 % of the new interval if larger, so one does not remind you of the other. Classic Anki only buries them for the rest of the day.'],
  hard_days: ['Hard delay (days)',
    'How many days Hard pushes a learning/relearning card forward. Fractional values allowed (e.g. 0.5 = half a day).'],
  learning_steps: ['Learning steps',
    'The sub-day intervals (in minutes) a new card steps through before it graduates to review. Example: "10m" means one 10-minute step. Used by both schedulers.'],
  graduating_interval: ['Graduating interval (SM-2 only)',
    'The interval (in days) a card gets the first time it leaves learning with Good. Only used by SM-2 — under FSRS the first interval is computed from the card\'s initial stability instead.'],
  easy_interval: ['Easy interval (SM-2 only)',
    'The interval (in days) a learning card jumps to when rated Easy. Only used by SM-2 — under FSRS this is computed from stability.'],
  learned_interval: ['Learned interval',
    'The interval (in days) a card must reach before it counts as "learned/mature". Reviews of cards below this interval — plus all relearning cards — are treated as "still learning" in the retention stats and the deck badge counts. Default 4.'],
  desired_retention: ['Desired retention (FSRS only)',
    'The probability you want of still recalling a card when it comes due, e.g. 90%. Higher retention = shorter intervals and more reviews; lower = longer intervals, fewer reviews but more lapses. This is the main FSRS knob.'],
  maximum_interval: ['Maximum interval (FSRS only)',
    'An upper cap (in days) on how far into the future a review can be scheduled. Default 36500 (~100 years) effectively means no cap.'],
};

function showInfoPop(target, key) {
  const info = INFO_TEXT[key];
  if (!info) return;
  const pop = document.getElementById('info-pop');
  document.getElementById('info-pop-title').textContent = info[0];
  document.getElementById('info-pop-body').textContent  = info[1];
  pop.style.display = 'block';
  // Position below the icon, kept inside the viewport.
  const r = target.getBoundingClientRect();
  pop.style.visibility = 'hidden';
  const pw = pop.offsetWidth, ph = pop.offsetHeight;
  let left = r.left;
  if (left + pw > window.innerWidth - 8) left = window.innerWidth - pw - 8;
  let top = r.bottom + 6;
  if (top + ph > window.innerHeight - 8) top = r.top - ph - 6;
  pop.style.left = Math.max(8, left) + 'px';
  pop.style.top  = Math.max(8, top) + 'px';
  pop.style.visibility = 'visible';
  motionOrigin(pop, target);
}
function hideInfoPop() { document.getElementById('info-pop').style.display = 'none'; }

document.addEventListener('click', (e) => {
  const icon = e.target.closest('.info-i');
  if (icon) {
    e.preventDefault();  // inside a <label> row: don't toggle its checkbox
    e.stopPropagation();
    const pop = document.getElementById('info-pop');
    const same = pop.style.display === 'block' && pop.dataset.key === icon.dataset.info;
    if (same) { hideInfoPop(); return; }
    pop.dataset.key = icon.dataset.info;
    showInfoPop(icon, icon.dataset.info);
    return;
  }
  if (!e.target.closest('#info-pop')) hideInfoPop();
});

// ── Custom queue mix (#1694) ────────────────────────────────────────────────
const _MIX_GROUPS = ['learning', 'review', 'new'];
let _queueMixBound = false;

function _mixInput(group, edge) {
  return document.getElementById(`opt-mix-${group}-${edge}`);
}

// Read the six inputs → {learning:[s,e], ...}; clamps to 0..100 and swaps if start > end.
function _readQueueMix() {
  const mix = {};
  for (const g of _MIX_GROUPS) {
    let s = parseFloat(_mixInput(g, 'start').value);
    let e = parseFloat(_mixInput(g, 'end').value);
    s = Number.isNaN(s) ? 0 : Math.min(100, Math.max(0, s));
    e = Number.isNaN(e) ? 100 : Math.min(100, Math.max(0, e));
    mix[g] = s <= e ? [s, e] : [e, s];
  }
  return mix;
}

function _setMixInputs(mix) {
  for (const g of _MIX_GROUPS) {
    _mixInput(g, 'start').value = mix[g][0];
    _mixInput(g, 'end').value = mix[g][1];
  }
}

function _renderQueueMixPreview() {
  const box = document.getElementById('opt-mix-preview');
  box.replaceChildren();
  const mix = _readQueueMix();
  for (const g of _MIX_GROUPS) {
    const bar = document.createElement('div');
    bar.className = 'queue-mix-bar';
    bar.title = `${g}: ${mix[g][0]}–${mix[g][1]}`;
    const seg = document.createElement('div');
    seg.className = 'queue-mix-seg ' + g;
    seg.style.left = mix[g][0] + '%';
    seg.style.width = (mix[g][1] - mix[g][0]) + '%';
    bar.appendChild(seg);
    box.appendChild(bar);
  }
}

function _applyQueueMixEnabled() {
  const on = document.getElementById('opt-queue-mix-enabled').checked;
  document.getElementById('opt-queue-mix-box').style.display = on ? '' : 'none';
  document.getElementById('opt-new-review-order').disabled = on;
  document.getElementById('opt-interday-learning-order').disabled = on;
  if (on) _renderQueueMixPreview();
}

// Per-category override (#1698): inherit | off | custom, category mode only.
let _optCatMixInherited = null;  // language preset mix (raw JSON/obj/null), for the hint
let _optCatMixLoaded = false;    // false = GET failed, so save must not PUT

function _mixSummaryText(raw) {
  let mix = null;
  try { mix = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e) { mix = null; }
  if (!mix || !_MIX_GROUPS.every(g => Array.isArray(mix[g]) && mix[g].length === 2)) {
    return 'Language setting: off';
  }
  const names = {learning: 'Learning', review: 'Review', new: 'New'};
  return 'Language setting: ' + _MIX_GROUPS.map(g => `${names[g]} ${mix[g][0]}–${mix[g][1]}`).join(' · ');
}

function _applyCatMixMode() {
  const mode = document.getElementById('opt-queue-mix-cat-mode').value;
  document.getElementById('opt-queue-mix-box').style.display = mode === 'custom' ? '' : 'none';
  const hint = document.getElementById('opt-queue-mix-cat-hint');
  if (mode === 'inherit') {
    hint.textContent = _mixSummaryText(_optCatMixInherited);
    hint.style.display = 'block';
  } else {
    hint.style.display = 'none';
  }
  if (mode === 'custom') _renderQueueMixPreview();
}

// #1713: new card order of one (language, category)
let _optNewOrderLoaded = false;
async function _loadCategoryNewOrder(lang, cat) {
  const sel = document.getElementById('opt-new-order-cat');
  _optNewOrderLoaded = false;
  sel.value = 'inherit';
  try {
    const r = await api('GET', `/api/category-new-order?lang=${encodeURIComponent(lang)}&category=${encodeURIComponent(cat)}`);
    sel.value = r.order;
    _optNewOrderLoaded = true;
  } catch (e) {
    showError('Could not load new card order: ' + e.message);
  }
}

async function _loadCategoryQueueMix(lang, cat) {
  const sel = document.getElementById('opt-queue-mix-cat-mode');
  _optCatMixLoaded = false;
  _optCatMixInherited = null;
  sel.value = 'inherit';
  try {
    const r = await api('GET', `/api/category-queue-mix?lang=${encodeURIComponent(lang)}&category=${encodeURIComponent(cat)}`);
    _optCatMixInherited = r.inherited;
    sel.value = r.mode;
    _loadQueueMix(r.queue_mix || r.inherited);
    _optCatMixLoaded = true;
  } catch (e) {
    showError('Could not load category queue mix: ' + e.message);
  }
  _applyCatMixMode();
}

function _bindQueueMix() {
  if (_queueMixBound) return;
  _queueMixBound = true;
  document.getElementById('opt-queue-mix-enabled').addEventListener('change', _applyQueueMixEnabled);
  document.getElementById('opt-queue-mix-cat-mode').addEventListener('change', _applyCatMixMode);
  for (const g of _MIX_GROUPS) {
    for (const edge of ['start', 'end']) {
      _mixInput(g, edge).addEventListener('input', _renderQueueMixPreview);
    }
  }
  document.getElementById('opt-mix-even-btn').addEventListener('click', () => {
    _setMixInputs({learning: [0, 100], review: [0, 100], new: [0, 100]});
    _renderQueueMixPreview();
    _scheduleOptionsSave(0);  // programmatic change: no change/input event fires (#1761)
  });
}

function _loadQueueMix(raw) {
  _bindQueueMix();
  let mix = null;
  if (raw) {
    try {
      const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
      if (parsed && _MIX_GROUPS.every(g => Array.isArray(parsed[g]) && parsed[g].length === 2
          && parsed[g].every(Number.isFinite))) {
        mix = parsed;
      }
    } catch (e) {
      mix = null;  // bad stored data = off
    }
  }
  _setMixInputs(mix || {learning: [0, 100], review: [0, 100], new: [0, 100]});
  document.getElementById('opt-queue-mix-enabled').checked = !!mix;
  _applyQueueMixEnabled();
}

function loadPresetFields(preset) {
  currentPresetId = preset.id;
  _optLoadedPreset = preset;
  document.getElementById('opt-new-per-day').value     = preset.new_per_day;
  document.getElementById('opt-reviews-per-day').value = preset.reviews_per_day;
  document.getElementById('opt-learn-steps').value     = preset.learning_steps;
  document.getElementById('opt-grad-int').value        = preset.graduating_interval;
  document.getElementById('opt-easy-int').value        = preset.easy_interval;
  document.getElementById('opt-learned-int').value     = preset.learned_interval ?? 4;
  document.getElementById('opt-relearn-steps').value   = preset.relearning_steps;
  document.getElementById('opt-leech').value           = preset.leech_threshold;
  document.getElementById('opt-learning-leech').value  = preset.learning_leech_threshold;
  document.getElementById('opt-enable-learning-leech').checked = preset.enable_learning_leech == null ? true : !!preset.enable_learning_leech;
  document.getElementById('opt-new-gather-order').value        = preset.new_gather_order                || 'ascending_position';
  document.getElementById('opt-new-sort-order').value          = preset.new_sort_order                  || 'card_type_gathered';
  document.getElementById('opt-new-review-order').value        = preset.new_review_order                || 'mixed';
  document.getElementById('opt-interday-learning-order').value = preset.interday_learning_review_order  || 'mixed';
  document.getElementById('opt-review-sort-order').value       = preset.review_sort_order               || 'due_random';
  _loadQueueMix(preset.queue_mix);
  document.getElementById('opt-bury-new').checked      = !!preset.bury_new_siblings;
  document.getElementById('opt-bury-review').checked   = !!preset.bury_review_siblings;
  document.getElementById('opt-bury-interday').checked = !!preset.bury_interday_siblings;
  document.getElementById('opt-sibling-sep').value     = preset.sibling_separation ?? 3;
  document.getElementById('opt-sibling-factor').value  = preset.sibling_factor ?? 0.2;
  document.getElementById('opt-enable-fsrs').checked   = preset.enable_fsrs == null ? true : !!preset.enable_fsrs;
  document.getElementById('opt-hard-1d').checked       = preset.learning_hard_1d == null ? true : !!preset.learning_hard_1d;
  document.getElementById('opt-hard-days').value       = preset.learning_hard_days == null ? 1 : preset.learning_hard_days;
  document.getElementById('opt-good-compromise').checked = preset.learning_good_compromise == null ? true : !!preset.learning_good_compromise;
  document.getElementById('opt-good-compromise-pct').value = preset.learning_good_compromise_pct == null ? 35 : preset.learning_good_compromise_pct;
  document.getElementById('opt-desired-retention').value = Math.round((preset.desired_retention ?? 0.9) * 100);
  document.getElementById('opt-max-int').value         = preset.maximum_interval ?? 36500;
  document.getElementById('opt-reading-enabled').checked = !!preset.reading_enabled;
  document.getElementById('opt-listening-enabled').checked = preset.listening_enabled == null ? true : !!preset.listening_enabled;
  document.getElementById('opt-creating-enabled').checked  = preset.creating_enabled  == null ? true : !!preset.creating_enabled;
  applySchedulerVisibility();
  applyLearningLeechVisibility();
  applyHardGoodVisibility();

  // Category order
  const order = (preset.category_order || 'listening,reading,creating').split(',').map(s => s.trim());
  _setCategoryOrderUI(order);
  const btnDef = document.getElementById('btn-set-default');
  btnDef.textContent = preset.is_default ? 'Default preset' : 'Set as default';
  btnDef.disabled = !!preset.is_default;

  // Category overrides
  _loadCategoryOverrides(preset.category_overrides || {});
}

const _CAT_OVERRIDE_FIELDS = [
  'new_per_day', 'reviews_per_day', 'learning_steps',
  'graduating_interval', 'easy_interval', 'relearning_steps',
];

function _loadCategoryOverrides(overrides) {
  for (const details of document.querySelectorAll('.cat-override-details')) {
    const cat = details.dataset.cat;
    const catOverrides = overrides[cat] || {};
    let hasAny = false;
    for (const input of details.querySelectorAll('input[data-field]')) {
      const val = catOverrides[input.dataset.field];
      input.value = val != null ? val : '';
      if (val != null) hasAny = true;
    }
    if (hasAny) {
      details.setAttribute('data-has-overrides', '');
      details.open = true;
    } else {
      details.removeAttribute('data-has-overrides');
      details.open = false;
    }
  }
}

// The three category switches of an aggregating deck shown under several
// language tabs (the root 'All') belong to the *active language's* preset, not
// to the deck's own — otherwise turning Creating on under Français turns it on
// under 中文 too (#898). The backend does the routing; it just needs to know
// which tab we are on. In a 🌐 session _langQ() is 'lang=multi', which names no
// language (wrong preset), so send the opened deck's own language instead.
function _optLangQ() {
  if (_multiLangSession) return _deckLangById[optDeckId] ? `?lang=${_deckLangById[optDeckId]}` : '';
  return _langQ() ? `?${_langQ()}` : '';
}


// ── Settings preset section (category mode, #1372/#1885) ────────────────────
// null = "Language default" (no binding). The preset whose values are shown is
// always currentPresetId.
let _optSelectedPresetId = null;
// Bumped whenever the dialog opens or closes, so an action that waited on a
// prompt or a request can tell that its dialog is gone.
let _optGeneration = 0;

function _catTitle(cat) { return cat.charAt(0).toUpperCase() + cat.slice(1); }
function _presetLangLabel(lang) { return _LANG_TAB_LABELS[lang] || lang; }
function _bindingLabel(b) { return `${_catTitle(b.category)} ${_presetLangLabel(b.lang)}`; }

// Languages whose default this preset is; is_default is the Chinese one.
function _languagesServed(p) {
  const langs = [...(p.lang_defaults || [])];
  if (p.is_default && !langs.includes('zh')) langs.push('zh');
  return langs;
}

// Who reads this preset: language defaults, decks (decks.preset_id) and category bindings.
function _presetUsage(p) {
  const parts = _languagesServed(p).map(l => `Default for ${_presetLangLabel(l)}`);
  const n = Number(p.deck_count) || 0;
  if (n) parts.push(n === 1 ? '1 deck' : `${n} decks`);
  for (const b of (p.bindings || [])) parts.push(_bindingLabel(b));
  return parts.length ? parts.join(' · ') : 'Not used yet';
}

// Bindings other than the one this dialog edits.
function _otherBindings(p) {
  return (p.bindings || []).filter(b => !(b.lang === optLang && b.category === optCategory));
}

// What "Language default" resolves to (mirrors database.get_lang_preset).
function _languageDefaultPreset() {
  return allPresets.find(p => (p.lang_defaults || []).includes(optLang))
    || allPresets.find(p => p.is_default);
}

function _deleteBlockReason() {
  return allPresets.length <= 1 ? 'The last preset cannot be deleted.' : '';
}

function _presetRowHtml(value, name, usage, selected, isDefault, handler = 'choosePreset') {
  return `<button type="button" role="option" class="preset-option" aria-selected="${selected}" onclick="${handler}(${value})">
    <span class="preset-text">
      <span class="preset-name">${_escHtml(name)}</span>
      <span class="preset-usage">${_escHtml(usage)}</span>
    </span>
    ${isDefault ? `<span class="preset-tag">${uiText("Default")}</span>` : ''}
    <span class="preset-check">${selected ? uiIcon('check', 18) : ''}</span>
  </button>`;
}

function _setPresetListOpen(open) {
  document.getElementById('preset-list').hidden = !open;
  document.getElementById('preset-current').setAttribute('aria-expanded', String(open));
}

function togglePresetList() {
  _setPresetListOpen(document.getElementById('preset-list').hidden);
}

// ── Delete and replace (#1900) ──────────────────────────────────────────────
// {id, replacementId} while the panel is open, else null.
let _presetDelete = null;

function _closeDeletePanel() {
  _presetDelete = null;
  document.getElementById('preset-delete-panel').hidden = true;
}

function _joinNames(names) {
  if (names.length < 2) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

// The server drops category bindings instead of moving them to the replacement.
function _bindingsAfterDelete(p) {
  const bindings = p.bindings || [];
  if (!bindings.length) return '';
  return ` ${_joinNames(bindings.map(_bindingLabel))} ${bindings.length === 1 ? 'goes' : 'go'} back to the language default.`;
}

function _renderDeletePanel() {
  const cur = allPresets.find(p => p.id === _presetDelete.id);
  const repl = allPresets.find(p => p.id === _presetDelete.replacementId);
  document.getElementById('preset-delete-text').textContent =
    `Delete “${cur.name}”? In use: ${_presetUsage(cur)}.${_bindingsAfterDelete(cur)} Choose what replaces it:`;
  const list = document.getElementById('preset-delete-list');
  const scroll = list.scrollTop;
  list.innerHTML = allPresets.filter(p => p.id !== cur.id)
    .map(p => _presetRowHtml(Number(p.id), p.name, _presetUsage(p),
      p.id === repl.id, !!p.is_default, 'chooseReplacement')).join('');
  list.scrollTop = scroll;

  const gone = _languagesServed(cur);
  const added = _languagesServed(repl).filter(l => !gone.includes(l));
  const warning = document.getElementById('preset-delete-warning');
  warning.hidden = !(gone.length && added.length);
  if (!warning.hidden) {
    const langs = [...gone, ...added].map(_presetLangLabel);
    warning.textContent = `${_joinNames(langs)} will then share “${repl.name}”: changes, `
      + `including switching categories on or off, apply to ${langs.length === 2 ? 'both' : 'all of them'}.`;
  }
}

function _openDeletePanel(cur) {
  const others = allPresets.filter(p => p.id !== cur.id);
  _presetDelete = { id: cur.id, replacementId: (others.find(p => p.is_default) || others[0]).id };
  _setPresetListOpen(false);
  _renderDeletePanel();
  const panel = document.getElementById('preset-delete-panel');
  panel.hidden = false;
  panel.scrollIntoView({ block: 'nearest' });
}

function chooseReplacement(id) {
  if (!_presetDelete) return;
  _presetDelete.replacementId = id;
  _renderDeletePanel();
  // The rows were rebuilt: keep the keyboard focus on the chosen one.
  document.querySelector('#preset-delete-list [aria-selected="true"]')?.focus({ preventScroll: true });
}

// Call after loadPresetFields (it sets currentPresetId).
function _renderPresetSection() {
  _closeDeletePanel();
  const cur = allPresets.find(p => p.id === currentPresetId);
  if (!cur) {
    showError('Could not show the preset: it is missing from the preset list');
    return;
  }
  const inherited = _optSelectedPresetId == null;
  document.getElementById('preset-current-name').textContent = inherited ? 'Language default' : cur.name;
  document.getElementById('preset-current-usage').textContent =
    inherited ? `Currently “${cur.name}” · ${_presetUsage(cur)}` : _presetUsage(cur);
  document.getElementById('preset-current-chevron').innerHTML = uiIcon('chevron-down', 18);

  const fallback = _languageDefaultPreset();
  document.getElementById('preset-list').innerHTML =
    _presetRowHtml('null', 'Language default', fallback ? fallback.name : '', inherited, false) +
    allPresets.map(p => _presetRowHtml(Number(p.id), p.name, _presetUsage(p),
      p.id === _optSelectedPresetId, !!p.is_default)).join('');
  _setPresetListOpen(false);

  const hint = document.getElementById('preset-hint');
  const shared = inherited || Number(cur.deck_count) > 0 || _otherBindings(cur).length > 0
    || _languagesServed(cur).some(l => l !== optLang);
  const hints = [];
  if (shared) hints.push(`Changes here affect everything that uses this preset. Duplicate it to change only ${_catTitle(optCategory)} · ${_presetLangLabel(optLang)}.`);
  // Touch users never see a button's title: say here why Delete is off.
  const reason = _deleteBlockReason();
  hints.push(reason);
  hint.textContent = hints.filter(Boolean).join(' ');
  hint.hidden = !hint.textContent;

  const btn = document.getElementById('btn-delete-preset');
  btn.disabled = !!reason;
  btn.title = reason;

  _applyOthersOff = null;  // names or the list may have changed (#1924)
  _renderApplyOthers();
}

// Category mode shows only the one category's override block (#1372).
// Category dialog (#1597): one field per setting. The preset fields at the
// top show the value that actually applies to this category (preset value
// with this category's override on top) and the override block is hidden.
// Before, both were on screen and the lower "Category Overrides → New / day"
// silently beat the upper one: Daniel set 50 at the top and still got 150+.
// On save, a value that differs from the preset's own goes into this
// category's override, so other categories sharing the preset are untouched.
const _CAT_TOP_INPUTS = {
  new_per_day: 'opt-new-per-day',
  reviews_per_day: 'opt-reviews-per-day',
  learning_steps: 'opt-learn-steps',
  graduating_interval: 'opt-grad-int',
  easy_interval: 'opt-easy-int',
  relearning_steps: 'opt-relearn-steps',
};
let _optLoadedPreset = null;
let _optCatBase = null;

function _showOnlyCategoryOverride(cat) {
  _optCatBase = null;
  for (const details of document.querySelectorAll('.cat-override-details')) {
    const show = !cat || details.dataset.cat === cat;
    details.style.display = (show && !cat) ? '' : 'none';
  }
  const group = document.getElementById('cat-overrides-container')?.closest('.opt-group');
  if (group) group.style.display = cat ? 'none' : '';
  if (!cat || !_optLoadedPreset) return;
  const ov = (_optLoadedPreset.category_overrides || {})[cat] || {};
  _optCatBase = {};
  for (const [field, id] of Object.entries(_CAT_TOP_INPUTS)) {
    const el = document.getElementById(id);
    if (!el) continue;
    _optCatBase[field] = _optLoadedPreset[field];
    if (ov[field] != null) el.value = ov[field];
  }
}

// Split the top fields into preset values (unchanged) + this category's override.
function _splitCategoryFields(schedFields) {
  const override = {};
  if (!_optCatBase) return override;
  for (const field of Object.keys(_CAT_TOP_INPUTS)) {
    if (!(field in schedFields)) continue;
    const val = schedFields[field];
    const base = _optCatBase[field];
    // null clears the field: the override endpoint merges, it does not replace.
    override[field] = String(val ?? '').trim() !== String(base ?? '').trim() ? val : null;
    schedFields[field] = base;
  }
  return override;
}

// #1765: the Reading / Listening / Creating tiles follow the language's card priority.
function _orderOptionTiles(lang) {
  const box = document.querySelector('#modal-overlay .cat-tiles');
  orderCatElements(box, lang || activeLang(),
    cat => document.getElementById(`opt-${cat}-enabled`)?.closest('.cat-tile'));
}

// ── New cards per day (#1942) ───────────────────────────────────────────────
// Rows = categories, columns = scopes: All decks (the preset), This deck, Today
// only. The right-most number that is set applies. Saved per cell, on `change`.
const _NEW_LIMIT_SCOPES = ['preset', 'deck', 'today'];
let _newLimits = null;  // { target: {deck_id}|{lang}, rows } while the table is shown

function _newLimitsUrl(target) {
  const [key, value] = Object.entries(target)[0];
  return `/api/new-limits?${key}=${encodeURIComponent(value)}`;
}

function _newLimitActive(row) {
  return row.today != null ? 'today' : row.deck != null ? 'deck' : 'preset';
}

// Number, null (cleared) or undefined (not usable).
function _parseNewLimit(text, scope, badInput = false) {
  const t = String(text).trim();
  if (badInput) return undefined;
  if (!t) return scope === 'preset' ? undefined : null;
  const n = Number(t);
  return Number.isInteger(n) && n >= 0 && n <= 9999 ? n : undefined;
}

function _hideNewLimits() {
  _newLimits = null;
  document.getElementById('new-limits-group').hidden = true;
  document.getElementById('new-limit-override-hint').hidden = true;
}

function _showNewLimits(target, data) {
  _newLimits = { target, rows: data.rows };
  const own = target.lang ? _presetLangLabel(target.lang) : 'This deck';
  document.getElementById('new-limits-own-head').textContent = own;
  const heads = { preset: 'All decks', deck: own, today: 'Today only' };
  document.getElementById('new-limits-body').innerHTML = data.rows.map(row => `<tr>
      <th scope="row">${_catTitle(row.category)}</th>
      ${_NEW_LIMIT_SCOPES.map(scope => `<td><input type="number" min="0" max="9999" step="1" inputmode="numeric" placeholder="–"
        data-cat="${row.category}" data-scope="${scope}" aria-label="${_catTitle(row.category)}, ${_escHtml(heads[scope])}"
        onchange="saveNewLimit(this)"></td>`).join('')}
    </tr>`).join('');
  const names = [...new Set(data.rows.map(r => `“${r.preset_name}”`))].join(', ');
  document.getElementById('new-limits-hint').textContent =
    'The number furthest to the right counts. Today only ends with the day. '
    + `All decks changes every deck that uses the preset ${names}. `
    + 'A deck never gets more new cards than the decks inside it give.';
  document.getElementById('new-limits-group').hidden = !data.rows.length;
  _fillNewLimits();
}

// Values and highlight only: a cell being typed in keeps its text and focus.
function _fillNewLimits() {
  for (const input of document.querySelectorAll('#new-limits-body input')) {
    const row = _newLimits.rows.find(r => r.category === input.dataset.cat);
    if (!row) continue;
    if (input !== document.activeElement) input.value = row[input.dataset.scope] ?? '';
    input.classList.toggle('is-active', _newLimitActive(row) === input.dataset.scope);
  }
}

function saveNewLimit(input) {
  if (!_newLimits) return _optSaveChain;
  const shown = _newLimits;  // the dialog may show another deck when the answer comes
  const { cat, scope } = input.dataset;
  const saved = () => shown.rows.find(r => r.category === cat)[scope];
  const value = _parseNewLimit(input.value, scope, input.validity?.badInput);
  if (value === undefined) {
    input.value = saved() ?? '';
    _setOptSaveStatus('Not saved: enter a whole number');
    return _optSaveChain;
  }
  _setOptSaveStatus('Saving…');
  _optSaveChain = _optSaveChain.then(async () => {
    try {
      const data = await api('PUT', '/api/new-limits',
        { ...shown.target, category: cat, scope, value });
      _optSavedSomething = true;
      shown.rows = data.rows;
      _setOptSaveStatus('Saved');
    } catch (e) {
      showError('Save failed: ' + e.message);
      _setOptSaveStatus('Not saved');
      if (_newLimits === shown) input.value = saved() ?? '';
    }
    if (_newLimits === shown) _fillNewLimits();
  });
  return _optSaveChain;
}

// Category gear: say so when the language row's own number beats the "New / day"
// field there, or editing that field would seem to do nothing (cf. #1597).
async function _loadNewLimitHint(lang, cat) {
  const { rows } = await api('GET', _newLimitsUrl({ lang }));
  const row = rows.find(r => r.category === cat);
  const active = row ? _newLimitActive(row) : 'preset';
  const hint = document.getElementById('new-limit-override-hint');
  hint.hidden = active === 'preset';
  const label = _presetLangLabel(lang);
  hint.textContent = hint.hidden ? '' : `${label} has its own number${active === 'today' ? ' today' : ''}: `
    + `${row.effective}. Change it with the gear next to ${label}.`;
}

// Third mode (#1696): only the queue mix, for every preset of one language.
let optQueueMixLang = null;

function _applyOptionsMode() {
  const box = document.querySelector('#modal-overlay .modal-box');
  box.dataset.optMode = optQueueMixLang ? 'queuemix' : (optCategory ? 'category' : 'deck');
  // "Set as default" would change the default (Chinese) preset from a per-category dialog
  document.getElementById('btn-set-default').style.display = (optCategory || optQueueMixLang) ? 'none' : '';
  if (!optQueueMixLang) document.getElementById('opt-queue-mix-lang-hint').style.display = 'none';
  if (!optCategory) document.getElementById('opt-queue-mix-cat-hint').style.display = 'none';
}

async function openLangQueueMix(lang) {
  optDeckId = null;
  optCategory = null;
  optLang = null;
  _optGeneration++;
  _closeDeletePanel();
  _optBaseline = null;
  _optBaselineText = null;
  _renderApplyOthers();
  _hideNewLimits();
  _optLoading = true;
  try {
    const [resp, limits] = await Promise.all([
      api('GET', `/api/lang-queue-mix?lang=${encodeURIComponent(lang)}`),
      api('GET', _newLimitsUrl({ lang })),
    ]);
    optQueueMixLang = lang;
    _showNewLimits({ lang }, limits);
    _setOptHeader(_presetLangLabel(lang), 'New cards, categories and queue mix');
    _applyOptionsMode();
    _orderOptionTiles(lang);
    const hint = document.getElementById('opt-queue-mix-lang-hint');
    hint.textContent = 'Applies to preset(s): ' + resp.presets.map(p => p.name).join(', ');
    hint.style.display = '';
    _loadQueueMix(resp.queue_mix);
    const sw = resp.switches || {};
    for (const cat of ['reading', 'listening', 'creating'])
      document.getElementById(`opt-${cat}-enabled`).checked = sw[`${cat}_enabled`] !== 0;
    document.getElementById('modal-overlay').classList.add('open');
  } catch (e) {
    optQueueMixLang = null;
    showError('Could not load queue mix: ' + e.message);
  } finally {
    _optLoading = false;
  }
}

// textContent only: deck and preset names are user text.
function _setOptHeader(title, subtitle) {
  document.getElementById('modal-title').textContent = title;
  document.getElementById('modal-subtitle').textContent = subtitle;
}

async function openOptions(deckId, cat = null) {
  optQueueMixLang = null;
  // Opening options must not switch the active language of a 🌐 session.
  if (!_multiLangSession) _adoptDeckLang(deckId);
  optDeckId = deckId;
  optCategory = cat;
  optLang = null;
  _optGeneration++;
  _closeDeletePanel();
  _optBaseline = null;
  _optBaselineText = null;
  _renderApplyOthers();
  _hideNewLimits();
  _optLoading = true;
  try {
    if (cat) {
      const [resp, presets] = await Promise.all([
        api('GET', `/api/category-preset?category=${cat}&deck_id=${deckId}${_optLangQ().replace('?', '&')}`),
        api('GET', '/api/presets'),
      ]);
      allPresets = presets;
      optLang = resp.lang;
      const langLabel = _presetLangLabel(resp.lang);
      _setOptHeader(`${_catTitle(cat)} · ${langLabel}`, `Applies to every ${langLabel} deck`);
      _applyOptionsMode();
      _orderOptionTiles(resp.lang);
      _optSelectedPresetId = resp.bound ? resp.id : null;
      loadPresetFields(resp);
      _renderPresetSection();
      _showOnlyCategoryOverride(cat);
      await Promise.all([
        _loadCategoryQueueMix(resp.lang, cat),
        _loadCategoryNewOrder(resp.lang, cat),
        _loadNewLimitHint(resp.lang, cat),
      ]);
    } else {
      const [preset, presets, limits] = await Promise.all([
        api('GET', `/api/decks/${deckId}/preset${_optLangQ()}`),
        api('GET', '/api/presets'),
        api('GET', _newLimitsUrl({ deck_id: deckId })),
      ]);
      _showNewLimits({ deck_id: deckId }, limits);
      allPresets = presets;
      const shared = Number(presets.find(p => p.id === preset.id)?.deck_count) || 0;
      _setOptHeader(
        _findDeckInTree(_cachedDecks, deckId)?.name || 'Deck options',
        `Saved in preset “${preset.name}”` + (shared > 1 ? `, shared by ${shared} decks` : ''));
      _applyOptionsMode();
      _orderOptionTiles(_deckLangById[optDeckId]);
      loadPresetFields(preset);
      _showOnlyCategoryOverride(null);
    }
    _resetApplyBaseline();
    document.getElementById('modal-overlay').classList.add('open');
  } catch (e) {
    optCategory = null;
    optLang = null;
    showError('Could not load options: ' + e.message);
  } finally {
    _optLoading = false;
  }
}

// Fill the dialog from a /api/category-preset response. The fields and the
// section change first (edits must target the new preset), then the preset
// list is re-read for the usage lines.
async function _showCategoryPreset(resp) {
  const gen = _optGeneration;
  const lang = optLang, cat = optCategory;
  _optSelectedPresetId = resp.bound ? resp.id : null;
  _optBaseline = null;  // the old preset's values must not count as changes (#1924)
  _optBaselineText = null;
  loadPresetFields(resp);
  _renderPresetSection();
  _showOnlyCategoryOverride(cat);
  await _loadCategoryQueueMix(lang, cat);  // loadPresetFields reset the mix inputs
  if (gen === _optGeneration) _resetApplyBaseline();
  const presets = await api('GET', '/api/presets');
  if (gen !== _optGeneration) return;
  allPresets = presets;
  _renderPresetSection();
}

function choosePreset(id) {
  _setPresetListOpen(false);
  _closeDeletePanel();
  if (id === _optSelectedPresetId) return;
  switchPreset(id);
}

// Bind this (language, category) to a preset; null = language default.
// Returns true when the dialog now shows the new choice.
async function switchPreset(id) {
  const gen = _optGeneration;
  // Edits made so far belong to the preset they were typed for: let them land first.
  await _flushOptionsSave();
  if (gen !== _optGeneration) return false;
  _optLoading = true;
  try {
    const resp = await api('PUT', '/api/category-preset',
      { lang: optLang, category: optCategory, preset_id: id });
    _optSavedSomething = true;  // counts on the home page may change: refresh on close
    if (gen !== _optGeneration) return false;
    await _showCategoryPreset(resp);
    return true;
  } catch (e) {
    showError('Failed to switch preset: ' + e.message);
    return false;
  } finally {
    _optLoading = false;
  }
}

function _copyName(name) {
  const taken = new Set(allPresets.map(p => p.name.toLowerCase()));
  let candidate = `${name} copy`;
  for (let i = 2; taken.has(candidate.toLowerCase()); i++) candidate = `${name} copy ${i}`;
  return candidate;
}

async function duplicatePreset() {
  const gen = _optGeneration;
  const srcId = currentPresetId;
  await _flushOptionsSave();
  if (gen !== _optGeneration) return;
  const src = allPresets.find(p => p.id === srcId);
  if (!src) return;
  const name = (await showPrompt('Name for the copy', _copyName(src.name), 'Duplicate'))?.trim();
  if (!name || gen !== _optGeneration) return;
  let copy;
  try {
    copy = await api('POST', `/api/presets?name=${encodeURIComponent(name)}&clone_from_id=${srcId}`);
    const presets = await api('GET', '/api/presets');
    if (gen !== _optGeneration) return;
    allPresets = presets;
    _renderPresetSection();
  } catch (e) {
    showError((copy ? 'Copy created, but the list could not be reloaded: ' : 'Failed to create preset: ') + e.message);
    return;
  }
  if (await switchPreset(copy.id)) _setOptSaveStatus('Now using the copy');
}

async function renamePreset() {
  const gen = _optGeneration;
  const id = currentPresetId;
  const current = allPresets.find(p => p.id === id);
  if (!current) return;
  await _flushOptionsSave();
  if (gen !== _optGeneration) return;
  const name = (await showPrompt('Rename preset', current.name, 'Rename'))?.trim();
  if (!name || name === current.name || gen !== _optGeneration) return;
  try {
    await api('PUT', `/api/presets/${id}`, { name });
    const presets = await api('GET', '/api/presets');
    if (gen !== _optGeneration) return;
    allPresets = presets;
    _renderPresetSection();
  } catch (e) {
    showError('Failed to rename: ' + e.message);
  }
}

// A preset in use opens the replacement panel; an unused one only asks.
async function deletePreset() {
  const gen = _optGeneration;
  const id = currentPresetId;
  const current = allPresets.find(p => p.id === id);
  if (!current || _deleteBlockReason()) return;
  if (Number(current.deck_count) > 0 || _languagesServed(current).length) {
    _openDeletePanel(current);
    return;
  }
  const ok = await showConfirm(`Delete preset “${current.name}”?${_bindingsAfterDelete(current)}`);
  if (!ok || gen !== _optGeneration) return;
  await _deletePresetNow(id, null);
}

async function confirmDeletePreset() {
  if (!_presetDelete) return;
  const { id, replacementId } = _presetDelete;
  _closeDeletePanel();
  await _deletePresetNow(id, replacementId);
}

// The server drops the category bindings and moves everything else to the replacement.
async function _deletePresetNow(id, replacementId) {
  const gen = _optGeneration;
  const lang = optLang, cat = optCategory;
  // A pending save must not fire after the preset is gone.
  await _flushOptionsSave();
  if (gen !== _optGeneration) return;
  _optLoading = true;
  try {
    let deleted = false;
    try {
      const query = replacementId == null ? '' : `?replacement_id=${replacementId}`;
      await api('DELETE', `/api/presets/${id}${query}`);
      deleted = true;
      _optSavedSomething = true;
    } catch (e) {
      showError('Delete failed: ' + e.message);
    }
    // Reload either way: a failure may mean the list on screen is out of date.
    try {
      const presets = await api('GET', '/api/presets');
      const resp = await api('GET',
        `/api/category-preset?category=${encodeURIComponent(cat)}&lang=${encodeURIComponent(lang)}`);
      if (gen !== _optGeneration) return;
      allPresets = presets;
      await _showCategoryPreset(resp);
      if (deleted && gen === _optGeneration) _setOptSaveStatus('Deleted');
    } catch (e) {
      showError('Could not reload options: ' + e.message);
    }
  } finally {
    _optLoading = false;
  }
}

// ── Change other decks too (#1924) ──────────────────────────────────────────
// Writes only the settings changed since the dialog loaded into other presets.
let _optBaseline = null;     // values when the dialog finished loading
let _applyOthersOff = null;  // unticked preset ids while the panel is open, else null
let _optBaselineText = null; // the baseline values as shown, for "old → new" (#1931)
let _applyOthersScroll = 0;  // the dialog's scroll position behind the panel

// Per-category queue mix and new card order live outside presets: not included.
const _APPLY_FIELD_INPUTS = {
  new_per_day: 'opt-new-per-day',
  reviews_per_day: 'opt-reviews-per-day',
  learning_steps: 'opt-learn-steps',
  graduating_interval: 'opt-grad-int',
  easy_interval: 'opt-easy-int',
  learned_interval: 'opt-learned-int',
  relearning_steps: 'opt-relearn-steps',
  leech_threshold: 'opt-leech',
  learning_leech_threshold: 'opt-learning-leech',
  enable_learning_leech: 'opt-enable-learning-leech',
  enable_fsrs: 'opt-enable-fsrs',
  learning_hard_1d: 'opt-hard-1d',
  learning_hard_days: 'opt-hard-days',
  learning_good_compromise: 'opt-good-compromise',
  learning_good_compromise_pct: 'opt-good-compromise-pct',
  desired_retention: 'opt-desired-retention',
  maximum_interval: 'opt-max-int',
  new_gather_order: 'opt-new-gather-order',
  new_sort_order: 'opt-new-sort-order',
  new_review_order: 'opt-new-review-order',
  interday_learning_review_order: 'opt-interday-learning-order',
  review_sort_order: 'opt-review-sort-order',
  bury_new_siblings: 'opt-bury-new',
  bury_review_siblings: 'opt-bury-review',
  bury_interday_siblings: 'opt-bury-interday',
  sibling_separation: 'opt-sibling-sep',
  sibling_factor: 'opt-sibling-factor',
  reading_enabled: 'opt-reading-enabled',
  listening_enabled: 'opt-listening-enabled',
  creating_enabled: 'opt-creating-enabled',
};

// The effective values on screen, or null when there is nothing to compare.
function _optCurrentValues() {
  const job = _collectOptionsJob();
  if (!job || job.mixLang || job.invalid) return null;
  if (!job.cat) return job.deckFields;
  const values = { ...job.schedFields };
  for (const [field, val] of Object.entries(job.catOverride)) {
    if (val != null) values[field] = val;
  }
  return values;
}

function _optChangedFields() {
  const current = _optBaseline && _optCurrentValues();
  if (!current) return {};
  return Object.fromEntries(Object.entries(current).filter(
    ([field, val]) => JSON.stringify(val) !== JSON.stringify(_optBaseline[field])));
}

function _resetApplyBaseline() {
  _applyOthersOff = null;
  _optBaseline = _optCurrentValues();
  _optBaselineText = _optBaseline && _applyFieldTexts(_optBaseline);
  _renderApplyOthers();
}

function _applyFieldTexts(fields) {
  return Object.fromEntries(Object.entries(fields).map(
    ([field, value]) => [field, _applyFieldValue(field, value)]));
}

function _applyOthersTargets(changed) {
  const row = (p, usage) => ({ id: p.id, name: p.name, usage, isDefault: !!p.is_default });
  const targets = allPresets.filter(p => p.id !== currentPresetId)
    .map(p => row(p, _presetUsage(p)));
  const cur = allPresets.find(p => p.id === currentPresetId);
  if (!cur) return targets;
  const fields = Object.keys(changed);
  if (optCategory) {
    // Top fields were saved as this category's override only.
    const shared = Number(cur.deck_count) > 0 || _languagesServed(cur).length > 0
      || (cur.bindings || []).some(b => b.category !== optCategory);
    if (shared && fields.some(f => f in _CAT_TOP_INPUTS)) {
      targets.unshift(row(cur, 'This preset, for its other categories'));
    }
  } else if (fields.some(f => ['reading_enabled', 'listening_enabled', 'creating_enabled'].includes(f))) {
    // The switches were saved to the language's own preset, not to this one.
    const lang = new URLSearchParams(_optLangQ()).get('lang');
    const own = lang && lang !== 'zh' && allPresets.find(p => (p.lang_defaults || []).includes(lang));
    if (own && own.id !== currentPresetId) targets.unshift(row(cur, _presetUsage(cur)));
  }
  return targets;
}

function _applyFieldLabel(field) {
  if (field === 'queue_mix') return 'Queue mix';
  if (field === 'category_order') return 'Category order';
  const el = document.getElementById(_APPLY_FIELD_INPUTS[field]);
  const tile = el.closest('.cat-tile');
  const label = tile
    ? tile.querySelector('.cat-tile-name').textContent.trim()
    : el.closest('.opt-row').querySelector('.opt-label').firstChild.textContent.trim();
  // Input-format notes belong to the field, not to a summary.
  return label.replace(/\s*\((minutes, space-separated|minutes)\)$/, '');
}

function _applyFieldValue(field, value) {
  if (field === 'queue_mix') {
    if (!value) return 'off';
    return _MIX_GROUPS.map(g => `${_catTitle(g)} ${value[g][0]}–${value[g][1]}`).join(', ');
  }
  if (field === 'category_order') return value.split(',').map(_catTitle).join(', ');
  const el = document.getElementById(_APPLY_FIELD_INPUTS[field]);
  if (el.type === 'checkbox') return el.checked ? 'On' : 'Off';
  if (el.tagName === 'SELECT') return el.selectedOptions[0]?.textContent.trim() || 'empty';
  return el.value.trim() || 'empty';
}

function _renderApplyOthers() {
  const button = document.getElementById('btn-apply-others');
  const panel = document.getElementById('apply-others');
  const box = panel.closest('.modal-box');
  const changed = _optChangedFields();
  const fields = Object.entries(changed);
  const targets = fields.length ? _applyOthersTargets(changed) : [];
  if (!targets.length) _applyOthersOff = null;
  const open = _applyOthersOff !== null;
  const wasOpen = box.classList.contains('applying-others');
  button.hidden = !targets.length || open;
  panel.hidden = !open;
  box.classList.toggle('applying-others', open);
  if (wasOpen && !open) box.scrollTop = _applyOthersScroll;

  document.getElementById('apply-others-open-icon').innerHTML = uiIcon('copy', 18);
  document.getElementById('apply-others-open-chevron').innerHTML = uiIcon('chevron-right', 18);
  document.getElementById('apply-others-open-count').textContent =
    fields.length === 1 ? '1 change' : `${fields.length} changes`;
  if (!open) return;

  document.getElementById('apply-others-changes').innerHTML = fields.map(([field, value]) =>
    `<div class="apply-others-change">
      <span class="apply-others-change-label">${_escHtml(_applyFieldLabel(field))}</span>
      <span class="apply-others-change-values">
        <span class="apply-others-old">${_escHtml(_optBaselineText[field])}</span>
        <span class="apply-others-arrow">${uiIcon('chevron-right', 14)}</span>
        <span class="apply-others-new">${_escHtml(_applyFieldValue(field, value))}</span>
      </span>
    </div>`).join('');
  document.getElementById('apply-others-list').innerHTML = targets.map(t => `<label class="apply-others-row">
    <input type="checkbox" data-id="${Number(t.id)}" ${_applyOthersOff.has(t.id) ? '' : 'checked'} onchange="toggleApplyOther(${Number(t.id)}, this.checked)">
    <span class="preset-text">
      <span class="preset-name">${_escHtml(t.name)}</span>
      <span class="preset-usage">${_escHtml(t.usage)}</span>
    </span>
    ${t.isDefault ? `<span class="preset-tag">${uiText("Default")}</span>` : ''}
    <span class="apply-others-check">${uiIcon('check', 14)}</span>
  </label>`).join('');
  _updateApplyOthersCount();
}

// Count line, select-all button and confirm button follow the ticked rows.
function _updateApplyOthersCount() {
  const boxes = [...document.querySelectorAll('#apply-others-list input[data-id]')];
  const n = boxes.filter(b => b.checked).length;
  document.getElementById('apply-others-count').textContent = `Presets · ${n} of ${boxes.length}`;
  document.getElementById('apply-others-all').textContent =
    n === boxes.length ? 'Deselect all' : 'Select all';
  const confirmBtn = document.getElementById('btn-apply-others-confirm');
  confirmBtn.textContent = n === 1 ? 'Change 1 preset' : `Change ${n} presets`;
  confirmBtn.disabled = n === 0;
}

function openApplyOthers() {
  const box = document.getElementById('apply-others').closest('.modal-box');
  _applyOthersScroll = box.scrollTop;
  _applyOthersOff = new Set();
  _renderApplyOthers();
  box.scrollTop = 0;
}

function closeApplyOthers() {
  _applyOthersOff = null;
  _renderApplyOthers();
}

function toggleAllApplyOthers() {
  if (!_applyOthersOff) return;
  const boxes = [...document.querySelectorAll('#apply-others-list input[data-id]')];
  const checked = !boxes.every(b => b.checked);
  for (const box of boxes) {
    box.checked = checked;
    if (checked) _applyOthersOff.delete(Number(box.dataset.id));
    else _applyOthersOff.add(Number(box.dataset.id));
  }
  _updateApplyOthersCount();
}

function toggleApplyOther(id, checked) {
  if (!_applyOthersOff) return;
  if (checked) _applyOthersOff.delete(id);
  else _applyOthersOff.add(id);
  _updateApplyOthersCount();
}

function confirmApplyOthers() {
  if (!_applyOthersOff) return _optSaveChain;
  const gen = _optGeneration;
  const fields = _optChangedFields();
  const ids = _applyOthersTargets(fields).filter(t => !_applyOthersOff.has(t.id)).map(t => t.id);
  if (!Object.keys(fields).length || !ids.length) return _optSaveChain;
  const includesCurrent = ids.includes(currentPresetId);
  const texts = _applyFieldTexts(fields);  // the fields may be edited again while saving
  closeApplyOthers();
  _flushOptionsSave();  // snapshots pending edits with the old base values
  // Later autosaves send the base values to this preset: they must be the new ones.
  const base = includesCurrent ? _optCatBase : null;
  const oldBase = {};
  if (base) {
    for (const [field, value] of Object.entries(fields)) {
      if (!(field in base)) continue;
      oldBase[field] = base[field];
      base[field] = value;
    }
  }
  _optSaveChain = _optSaveChain.then(async () => {
    try {
      _setOptSaveStatus('Saving…');
      await api('POST', '/api/presets/apply', { preset_ids: ids, fields });
      _optSavedSomething = true;
      if (gen !== _optGeneration) return;
      if (_optBaseline) Object.assign(_optBaseline, fields);
      if (_optBaselineText) Object.assign(_optBaselineText, texts);
      const noun = `${includesCurrent ? '' : 'other '}${ids.length === 1 ? 'preset' : 'presets'}`;
      _setOptSaveStatus(`Changed in ${ids.length} ${noun}`);
      _renderApplyOthers();
    } catch (e) {
      showError('Could not change the other presets: ' + e.message);
      _setOptSaveStatus('Not saved');
      if (gen !== _optGeneration) return;
      if (base) Object.assign(base, oldBase);
      _renderApplyOthers();
    }
  });
  return _optSaveChain;
}

// ── Deck options save themselves (#1761) ────────────────────────────────────
// No Save button: every change in the dialog is collected into a job (a
// snapshot, because closeModal() nulls the opt* globals while a save may still
// run) and sent in order. Edits to fields are debounced, selects/checkboxes
// save at once, closing the dialog flushes what is pending.
let _optSaveTimer = null;
let _optSaveChain = Promise.resolve();
let _optSavedSomething = false;
let _optDirty = false;     // an edit is waiting to be sent
let _optLoading = false;   // true while the dialog fills its fields: those writes are not edits

function _setOptSaveStatus(text) {
  const el = document.getElementById('opt-save-status');
  if (el) el.textContent = text;
}

// Snapshot of everything one save needs, or null when no dialog is open.
// Numeric fields that are not a number yet (field cleared mid-typing) set
// `invalid`: the job is then not sent, and the status says so.
function _collectOptionsJob() {
  if (!optQueueMixLang && !optDeckId) return null;
  const job = {
    mixLang: optQueueMixLang, deckId: optDeckId, cat: optCategory, lang: optLang,
    presetId: currentPresetId, langQ: _optLangQ(), invalid: false,
  };
  if (optQueueMixLang) {
    const switches = {};
    for (const cat of ['reading', 'listening', 'creating'])
      switches[`${cat}_enabled`] = document.getElementById(`opt-${cat}-enabled`).checked ? 1 : 0;
    job.mix = document.getElementById('opt-queue-mix-enabled').checked ? _readQueueMix() : null;
    job.switches = switches;
    return job;
  }
  // Scheduling fields (saved on the preset bound to the category) vs deck-level
  // fields (display order, burying, category switches), #1372.
  const schedFields = {
    new_per_day:         parseInt(document.getElementById('opt-new-per-day').value),
    reviews_per_day:     parseInt(document.getElementById('opt-reviews-per-day').value),
    learning_steps:      document.getElementById('opt-learn-steps').value.trim(),
    graduating_interval: parseInt(document.getElementById('opt-grad-int').value),
    easy_interval:       parseInt(document.getElementById('opt-easy-int').value),
    learned_interval:    parseInt(document.getElementById('opt-learned-int').value),
    relearning_steps:    document.getElementById('opt-relearn-steps').value.trim(),
    leech_threshold:     parseInt(document.getElementById('opt-leech').value),
    learning_leech_threshold: parseInt(document.getElementById('opt-learning-leech').value),
    enable_learning_leech:    document.getElementById('opt-enable-learning-leech').checked ? 1 : 0,
    enable_fsrs:            document.getElementById('opt-enable-fsrs').checked ? 1 : 0,
    learning_hard_1d:       document.getElementById('opt-hard-1d').checked ? 1 : 0,
    learning_hard_days:     Math.max(0.1, parseFloat(document.getElementById('opt-hard-days').value) || 1),
    learning_good_compromise: document.getElementById('opt-good-compromise').checked ? 1 : 0,
    learning_good_compromise_pct: (() => {
      const v = parseFloat(document.getElementById('opt-good-compromise-pct').value);
      return Number.isNaN(v) ? 35 : Math.min(100, Math.max(0, v));
    })(),
    desired_retention:      Math.min(0.99, Math.max(0.70, (parseInt(document.getElementById('opt-desired-retention').value) || 90) / 100)),
    maximum_interval:       Math.max(1, parseInt(document.getElementById('opt-max-int').value) || 36500),
  };
  const deckFields = {
    new_gather_order:              document.getElementById('opt-new-gather-order').value,
    new_sort_order:                 document.getElementById('opt-new-sort-order').value,
    new_review_order:               document.getElementById('opt-new-review-order').value,
    interday_learning_review_order: document.getElementById('opt-interday-learning-order').value,
    review_sort_order:              document.getElementById('opt-review-sort-order').value,
    queue_mix: document.getElementById('opt-queue-mix-enabled').checked ? _readQueueMix() : null,
    bury_new_siblings:      document.getElementById('opt-bury-new').checked      ? 1 : 0,
    bury_review_siblings:   document.getElementById('opt-bury-review').checked   ? 1 : 0,
    bury_interday_siblings: document.getElementById('opt-bury-interday').checked ? 1 : 0,
    sibling_separation:     parseInt(document.getElementById('opt-sibling-sep').value) || 3,
    sibling_factor:         parseFloat(document.getElementById('opt-sibling-factor').value) || 0.2,
    category_order: _getCategoryOrderUI(),
    reading_enabled:        document.getElementById('opt-reading-enabled').checked ? 1 : 0,
    listening_enabled:      document.getElementById('opt-listening-enabled').checked ? 1 : 0,
    creating_enabled:       document.getElementById('opt-creating-enabled').checked ? 1 : 0,
  };
  const numeric = ['new_per_day', 'reviews_per_day', 'graduating_interval', 'easy_interval',
    'learned_interval', 'leech_threshold', 'learning_leech_threshold'];
  if (numeric.some(k => Number.isNaN(schedFields[k]))) job.invalid = true;
  if (optCategory) {
    job.schedFields = schedFields;
    job.catOverride = _splitCategoryFields(schedFields);  // also resets schedFields to the base values
    if (_optCatMixLoaded) {
      const catMode = document.getElementById('opt-queue-mix-cat-mode').value;
      job.catMix = { mode: catMode, queue_mix: catMode === 'custom' ? _readQueueMix() : null };
    }
    if (_optNewOrderLoaded) {
      job.newOrder = { order: document.getElementById('opt-new-order-cat').value };
    }
  } else {
    job.deckFields = deckFields;
  }
  return job;
}

// Sends one snapshot. Reads only `job`, never the opt* globals. Catches its
// own errors (shown to the user), so the save chain never rejects.
async function _sendOptionsJob(job) {
  if (job.invalid) {
    _setOptSaveStatus('Not saved: enter a number');
    return;
  }
  try {
    if (job.mixLang) {
      await api('PUT', `/api/lang-queue-mix?lang=${encodeURIComponent(job.mixLang)}`,
        { queue_mix: job.mix, switches: job.switches });
    } else if (job.cat) {
      await api('PUT', `/api/presets/${job.presetId}`, job.schedFields);
      if (Object.values(job.catOverride).some(v => v != null)) {
        await api('PUT', `/api/presets/${job.presetId}/categories/${job.cat}`, job.catOverride);
      } else {
        await api('DELETE', `/api/presets/${job.presetId}/categories/${job.cat}`);
      }
      if (job.catMix) {
        await api('PUT',
          `/api/category-queue-mix?lang=${encodeURIComponent(job.lang)}&category=${encodeURIComponent(job.cat)}`,
          job.catMix);
      }
      if (job.newOrder) {
        await api('PUT',
          `/api/category-new-order?lang=${encodeURIComponent(job.lang)}&category=${encodeURIComponent(job.cat)}`,
          job.newOrder);
      }
    } else {
      await api('PUT', `/api/decks/${job.deckId}/preset${job.langQ}`, job.deckFields);
    }
    _optSavedSomething = true;
    _setOptSaveStatus('Saved');
  } catch (e) {
    showError('Save failed: ' + e.message);
    _setOptSaveStatus('Not saved');
  }
}

// Snapshots the dialog now and queues the save behind earlier ones.
function _flushOptionsSave() {
  clearTimeout(_optSaveTimer);
  _optSaveTimer = null;
  if (!_optDirty) return _optSaveChain;  // nothing edited: closing the dialog must not write
  _optDirty = false;
  const job = _collectOptionsJob();
  if (!job) return _optSaveChain;
  _setOptSaveStatus('Saving…');
  _optSaveChain = _optSaveChain.then(() => _sendOptionsJob(job));
  return _optSaveChain;
}

function _scheduleOptionsSave(delay) {
  if (_optLoading) return;
  _renderApplyOthers();  // #1924
  _optDirty = true;
  clearTimeout(_optSaveTimer);
  _optSaveTimer = setTimeout(_flushOptionsSave, delay);
}

// Any edit of an `opt-` field saves. The preset section uses buttons only (no
// `opt-` ids): saving there would write the old fields into the new preset.
(function _wireOptionsAutosave() {
  const overlay = document.getElementById('modal-overlay');
  const box = overlay && overlay.querySelector('.modal-box');
  if (!box) return;
  const relevant = ev => ev.target && ev.target.id && ev.target.id.startsWith('opt-');
  box.addEventListener('change', ev => { if (relevant(ev)) _scheduleOptionsSave(0); });
  box.addEventListener('input', ev => { if (relevant(ev)) _scheduleOptionsSave(600); });
})();

function closeModal() {
  // Escape or a tap on the backdrop: leave a cell first, so its `change` saves it (#1942)
  if (document.activeElement?.closest?.('#new-limits-body')) document.activeElement.blur();
  const pending = _flushOptionsSave();  // snapshot before the globals are nulled
  _optGeneration++;
  // State only (#1951): the dialog is still visible while it fades out. The next
  // open resets its panels (_closeDeletePanel, _renderApplyOthers, _hideNewLimits).
  _presetDelete = null;
  _optBaseline = null;
  _optBaselineText = null;
  _applyOthersOff = null;
  document.getElementById('modal-overlay').classList.remove('open');
  optDeckId = null;
  optCategory = null;
  optLang = null;
  optQueueMixLang = null;
  _newLimits = null;
  pending.then(() => {
    _setOptSaveStatus('');
    if (_optSavedSomething) {
      _optSavedSomething = false;
      // Options can be opened mid-review (the `o` shortcut), and loadDecks()
      // would otherwise showView('decks') and throw the session away. Refresh
      // the deck tree in the background instead — the backend already
      // invalidated the queue, so the rebuilt one picks up the new settings.
      loadDecks({ keepView: _currentView !== 'decks' });
    }
  });
}

async function setDefaultPreset() {
  if (!optDeckId) return;
  await _flushOptionsSave();
  try {
    await api('POST', `/api/decks/${optDeckId}/preset/set-default`);
    allPresets = await api('GET', '/api/presets');
    const btn = document.getElementById('btn-set-default');
    btn.textContent = uiText('Default preset');
    btn.disabled = true;
  } catch (e) {
    showError('Failed: ' + e.message);
  }
}

// Jump straight into the "All" deck's review for a given category.
// Used by the home-view keyboard shortcuts (L → listening, C → creating).
function _startAllDeckCategory(cat) {
  const allDeck = (_cachedDecks || []).find(d => d.virtual && d.name === 'All');
  if (!allDeck) return;
  startReview(allDeck.id, cat, 'All', !!allDeck.no_story);
}
