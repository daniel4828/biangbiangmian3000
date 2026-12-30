
// ── AI usage page (#1859, admins only) ──────────────────────────────────────
// Endpoints: GET /api/admin/usage?range=…[&account=…] and
// PUT /api/admin/usage-limits/default | /<account id> (owner only).
// settings.js calls _usagePage() / _loadUsagePage() at run time; every panel
// has its own container, so loading never re-renders the settings page.
const _usage = {
  data: null, dataKey: '', err: '', range: 'today', account: null,
  open: new Set(),        // keys of the expanded rows in "Latest actions"
  edit: null,             // null | 'default' | account id (string)
  form: {}, bad: {},      // text in the open limit editor
  editErr: '', saving: false, retried: false,
  seq: 0, timer: null, loading: false, fetchedAt: 0,
};

const _USAGE_RANGES = [['window', '5-hour window'], ['today', 'Today'], ['7d', '7 days'], ['30d', '30 days']];
const _USAGE_FIELDS = [
  { key: 'codex_pct', label: 'Subscription, % of a 5-hour window per day', max: 500, step: 'any' },
  { key: 'api_usd', label: 'Paid API, $ per day', max: 1000, step: 'any' },
  { key: 'tts_chars', label: 'New speech, characters per day', max: 10000000, step: '1', int: true },
];
const _USAGE_WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

// ── Formatting ──
function _usageNum(n) {
  return (Number(n) || 0).toLocaleString('en-US');
}

function _usagePct(value) {
  const n = Number(value) || 0;
  if (n <= 0) return '0 %';
  if (n < 0.01) return '< 0.01 %';
  if (n < 1) return `${n.toFixed(2)} %`;
  if (n < 10) return `${Number(n.toFixed(1))} %`;
  return `${Math.round(n).toLocaleString('en-US')} %`;
}

function _usageUsd(value) {
  const n = Number(value) || 0;
  return '$' + n.toFixed(n >= 1 ? 2 : 4);
}

function _usageHuman(label) {
  const s = String(label || '').replace(/_/g, ' ').trim();
  return s ? s[0].toUpperCase() + s.slice(1) : 'Unknown';
}

// The one small set of cells used everywhere (rows of every panel).
function _usageMetrics(t) {
  const cached = Number(t.cached_input_tokens) || 0;
  const cells = [
    `In ${_usageNum(t.input_tokens)}${cached > 0 ? ` (${_usageNum(cached)} cached)` : ''}`,
    `Out ${_usageNum(t.output_tokens)}`,
    Number(t.codex_pct) > 0 ? _usagePct(t.codex_pct) : '',
    '',
  ];
  const cost = Number(t.cost_usd) || 0;
  const unpriced = Number(t.unpriced_calls) || 0;
  if (cost > 0 || unpriced > 0) {
    cells[3] = [cost > 0 ? _usageUsd(cost) : '', unpriced > 0 ? `+ ${_usageNum(unpriced)} without price` : '']
      .filter(Boolean).join(' ');
  }
  // Empty cells stay in place so the columns line up on wide screens.
  return `<div class="usage-metrics">${cells.map(c => `<span>${_escHtml(c)}</span>`).join('')}</div>`;
}

// Subscription / API are normal states: escaped plain text, no badge.
function _usageRouteText(backend) {
  if (!backend) return '';
  const label = backend === 'subscription' ? 'Subscription' : backend === 'api' ? 'API' : backend;
  return _escHtml(label);
}

function _usageServerNow() {
  const base = _usage.data && Number(_usage.data.now);
  if (!base) return Date.now() / 1000;
  return base + (Date.now() - _usage.fetchedAt) / 1000;
}

// "14:20", with the weekday when it is not today.
function _usageClock(epoch, alwaysDay) {
  const d = new Date(Number(epoch) * 1000);
  const hhmm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  const today = new Date(_usageServerNow() * 1000).toDateString() === d.toDateString();
  return (alwaysDay || !today) ? `${_USAGE_WEEKDAYS[d.getDay()]} ${hhmm}` : hhmm;
}

function _usageDuration(seconds) {
  const mins = Math.max(0, Math.round(seconds / 60));
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  return h < 48 ? `${h} h ${mins % 60} min` : `${Math.round(h / 24)} days`;
}

function _usageWindowName(mins) {
  const m = Number(mins);
  if (!m || m === 300) return '5-hour limit';
  if (m === 10080) return 'weekly limit';
  return `${Math.round(m / 60)}-hour limit`;
}

function _usageName(id) {
  const a = ((_usage.data && _usage.data.accounts) || []).find(x => String(x.id) === String(id));
  return a ? (a.display_name || a.username) : String(id);
}

function _usageKey() {
  return `${_usage.range}|${_usage.account === null ? '' : _usage.account}`;
}

// ── Panels ──
function _usageWaiting() {
  return _usage.err ? `<div class="keymap-label">${uiText("Not loaded.")}</div>` : _settingsSkeleton(3);
}

// Data for the chosen range and person; the old answer is not shown as the new one.
function _usageFiltered() {
  return _usage.data && _usage.dataKey === _usageKey() ? _usage.data : null;
}

function _usageErrorHtml() {
  if (!_usage.err) return '';
  return `<div class="people-err" role="alert">${_escHtml(_usage.err)}</div>
    <button type="button" class="acct-btn" onclick="_loadUsagePage()">${uiText("Retry")}</button>`;
}

// Segments of the stacked bar, in % of the whole limit. Their sum never
// exceeds used_pct: the app part is scaled down if the estimates say more.
function _usageSegments(data) {
  const plan = data.plan;
  const used = Math.min(100, Math.max(0, Number(plan.used_pct) || 0));
  const accounts = data.accounts || [];
  let segs = accounts.map((a, i) => ({
    name: a.display_name || a.username, value: Math.max(0, Number(a.window_pct) || 0), color: i + 1,
  })).filter(s => s.value > 0);
  if (accounts.length > 6) {
    segs.sort((a, b) => b.value - a.value);
    if (segs.length > 6) {
      const rest = segs.slice(5);
      segs = segs.slice(0, 5).concat({ name: 'Others', value: rest.reduce((n, s) => n + s.value, 0) });
    }
    segs.forEach((s, i) => { s.color = i + 1; });
  }
  const sum = segs.reduce((n, s) => n + s.value, 0);
  const app = Math.max(sum, Number(plan.app_pct) || 0);
  const scale = app > used && app > 0 ? used / app : 1;
  segs.forEach(s => { s.width = s.value * scale; });
  const shown = sum * scale;
  const wanted = plan.outside_pct === null || plan.outside_pct === undefined
    ? used - app * scale : Number(plan.outside_pct);
  const outside = Math.max(0, Math.min(wanted, used - shown));
  return { segs, outside, used };
}

function _usagePlanHtml() {
  const data = _usage.data;
  if (!data) return _usageWaiting();
  const p = data.plan || {};
  if (!p.available) return `<div class="keymap-label">${uiText("Codex subscription is not connected. GPT models run over the paid API.")}</div>`;
  if (!p.known || p.used_pct === null || p.used_pct === undefined) {
    return `<div class="keymap-label">${uiText("No reading yet. It appears after the next AI request.")}</div>`;
  }
  const now = _usageServerNow();
  const lines = [];
  if (p.resets_at) {
    const left = Number(p.resets_at) - now;
    lines.push(`Resets at ${_usageClock(p.resets_at)}${left > 0 ? ` (in ${_usageDuration(left)})` : ''}`);
  }
  if (p.as_of) lines.push(`Updated ${_usageDuration(now - Number(p.as_of))} ago`);
  const { segs, outside } = _usageSegments(data);
  const bar = segs.filter(s => s.width > 0).map(s =>
    `<div class="usage-seg usage-c${s.color}" style="width:${s.width.toFixed(3)}%"></div>`).join('')
    + (outside > 0 ? `<div class="usage-seg usage-outside" style="width:${outside.toFixed(3)}%"></div>` : '');
  const legend = segs.map(s => ({ cls: `usage-c${s.color}`, name: s.name, value: s.width }))
    .concat({ cls: 'usage-outside', name: 'Outside this app', value: outside })
    .map(l => `<li><span class="usage-dot ${l.cls}"></span><span class="usage-legend-name">${_escHtml(l.name)}</span><span>${_usagePct(l.value)}</span></li>`)
    .join('');
  const w = p.weekly;
  const weekly = w && w.used_pct !== null && w.used_pct !== undefined
    ? `<div class="keymap-label">Weekly limit: ${_usagePct(w.used_pct)} used${w.resets_at ? `, resets ${_usageClock(w.resets_at, true)}` : ''}</div>` : '';
  const factor = Number(data.tokens_per_percent);
  const hint = `${factor > 0 ? `1 % ≈ ${_usageNum(Math.round(factor))} tokens. ` : ''}Shares per person are estimates; cached input counts one tenth.`;
  return `<div><span class="usage-big">${_usagePct(p.used_pct)}</span> <span>of the ${_usageWindowName(p.window_mins)} used</span></div>
    ${lines.length ? `<div class="keymap-label">${lines.join(' · ')}</div>` : ''}
    <div class="usage-bar" role="img" aria-label="${_usagePct(p.used_pct)} of the ${_usageWindowName(p.window_mins)} used">${bar}</div>
    <ul class="usage-legend">${legend}</ul>
    ${weekly}
    <div class="keymap-hint">${hint}</div>`;
}

function _usageRangeHtml() {
  // Some plans report another window than 5 hours: name it as it is.
  const plan = (_usage.data && _usage.data.plan) || {};
  const windowName = _usageWindowName(plan.window_mins).replace('limit', 'window');
  const chips = _USAGE_RANGES.map(([v, label]) =>
    `<button type="button" class="usage-chip" data-range="${v}" aria-pressed="${_usage.range === v}"
      onclick="setUsageRange(this.dataset.range)">${v === 'window' ? windowName[0].toUpperCase() + windowName.slice(1) : label}</button>`).join('');
  const only = _usage.account === null ? ''
    : `<button type="button" class="usage-chip usage-only" onclick="setUsageAccount(null)">Only ${_escHtml(_usageName(_usage.account))} ✕</button>`;
  return `<div class="usage-chips" role="group" aria-label="${uiText("Time range")}">${chips}</div>
    ${only ? `<div class="usage-chips">${only}</div>` : ''}
    <div class="keymap-hint">% = share of one ${windowName}</div>`;
}

function _usageTodayHtml(a) {
  if (a.is_owner) return `<div class="keymap-hint usage-sub">${uiText("No limit")}</div>`;
  const t = a.today || {};
  const allowed = t.codex_allowed_pct === null || t.codex_allowed_pct === undefined ? null : Number(t.codex_allowed_pct);
  const pct = Number(t.codex_pct) || 0;
  let bar = '';
  if (allowed !== null) {
    const fill = allowed > 0 ? Math.min(100, Math.round(pct / allowed * 100)) : 100;
    bar = `<div class="quota-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${fill}"><div class="quota-bar-fill" style="width:${fill}%"></div></div>`;
  }
  const has = v => v !== null && v !== undefined;
  const usd = v => '$' + (Number(v) || 0).toFixed(2);
  const api_ = `API ${usd(t.api_usd)}${has(t.api_budget_usd) ? ` of ${usd(t.api_budget_usd)}` : ''}`;
  const tts = `Speech ${_usageNum(t.tts_chars)}${has(t.tts_limit_chars) ? ` of ${_usageNum(t.tts_limit_chars)}` : ''} characters`;
  return `<div class="usage-today">Today: ${_usagePct(pct)}${allowed !== null ? ` of ${_usagePct(allowed)}` : ''}</div>
    ${bar}<div class="keymap-hint usage-sub">${api_} · ${tts}</div>`;
}

function _usagePeopleHtml() {
  const data = _usageFiltered();
  if (!data) return _usageWaiting();
  const accounts = data.accounts || [];
  if (!accounts.length) return `<div class="keymap-label">${uiText("No accounts.")}</div>`;
  const isOwner = !!(window.BBM_ACCOUNT && window.BBM_ACCOUNT.is_owner);
  return accounts.map(a => {
    const id = String(a.id);
    const badges = a.disabled ? `<span class="people-badge">${uiText("Disabled")}</span>` : '';
    const sub = [a.is_owner ? 'Owner' : '', _usageRouteText(a.backend)].filter(Boolean).join(' · ');
    const active = _usage.account === id;
    const limits = isOwner && !a.is_owner
      ? `<button type="button" class="acct-btn" data-id="${_escAttr(id)}" aria-expanded="${_usage.edit === id}"
          onclick="editUsageLimits(this.dataset.id)">Limits</button>` : '';
    const body = a.error
      ? `<div class="people-err" role="alert">${uiText("Could not read this account's data")}</div>`
      : _usageMetrics(a.totals || {}) + _usageTodayHtml(a);
    return `<div class="usage-person">
      <div class="usage-name">${_escHtml(a.display_name || a.username)}${badges}</div>
      ${sub ? `<div class="keymap-hint usage-sub">${sub}</div>` : ''}
      ${body}
      <div class="usage-actions">
        <button type="button" class="acct-btn" data-id="${_escAttr(id)}" aria-pressed="${active}"
          onclick="setUsageAccount(this.dataset.id)">Details</button>${limits}
      </div>
      ${limits && _usage.edit === id ? _usageEditorHtml() : ''}
    </div>`;
  }).join('');
}

// ── Limits ──
// The value that applies when a field of this editor stays empty.
function _usageEffective(key, target) {
  const d = _usage.data || {};
  const own = (d.defaults || {})[key];
  if (target !== 'default' && own !== null && own !== undefined) return own;
  const builtin = (d.builtin_defaults || {})[key];
  return builtin === undefined ? null : builtin;
}

function _usageParseField(field) {
  const f = _USAGE_FIELDS.find(x => x.key === field);
  const raw = String(_usage.form[field] === undefined ? '' : _usage.form[field]).trim();
  if (_usage.bad[field]) return { error: `${f.label}: enter a number.` };
  if (raw === '') return { value: null };
  const n = Number(raw);
  if (!Number.isFinite(n) || n < 0) return { error: `${f.label}: enter a number, 0 or more.` };
  if (n > f.max) return { error: `${f.label}: at most ${_usageNum(f.max)}.` };
  if (f.int && !Number.isInteger(n)) return { error: `${f.label}: whole numbers only.` };
  return { value: n };
}

function _usageTokensText() {
  const factor = Number(_usage.data && _usage.data.tokens_per_percent);
  const r = _usageParseField('codex_pct');
  if (!(factor > 0) || r.error) return '';
  const value = r.value === null ? _usageEffective('codex_pct', _usage.edit) : r.value;
  return value === null ? '' : `≈ ${_usageNum(Math.round(Number(value) * factor))} tokens per day`;
}

function _usageEditorHtml() {
  const inputs = _USAGE_FIELDS.map(f => {
    const eff = _usageEffective(f.key, _usage.edit);
    return `<label class="usage-field"><span>${f.label}</span>
      <input type="number" min="0" max="${f.max}" step="${f.step}" inputmode="decimal" data-field="${f.key}"
        value="${_escAttr(_usage.form[f.key] || '')}" placeholder="${eff === null ? '' : _escAttr(eff)}"
        oninput="setUsageLimitField(this.dataset.field, this.value, this.validity && this.validity.badInput)"></label>
      ${f.key === 'codex_pct' ? `<div class="keymap-hint usage-sub" id="usage-limit-tokens">${_usageTokensText()}</div>` : ''}`;
  }).join('');
  const dis = _usage.saving ? 'disabled' : '';
  return `<div class="usage-editor">${inputs}
    <div class="keymap-hint usage-sub">${uiText("Empty = default (the grey number).")}</div>
    ${_usage.editErr ? `<div class="people-err" role="alert">${_escHtml(_usage.editErr)}</div>` : ''}
    <div class="usage-actions">
      <button type="button" class="acct-btn" ${dis} onclick="saveUsageLimits()">${uiText("Save")}</button>
      <button type="button" class="acct-btn" ${dis} onclick="cancelUsageLimits()">${uiText("Cancel")}</button>
    </div></div>`;
}

function _usageDefaultHtml() {
  const data = _usage.data;
  if (!data) return _usageWaiting();
  if (_usage.edit === 'default') return _usageEditorHtml();
  const rows = _USAGE_FIELDS.map(f => {
    const set = (data.defaults || {})[f.key];
    const isSet = set !== null && set !== undefined;
    const value = isSet ? set : _usageEffective(f.key, 'default');
    return `<div class="usage-default-row"><span>${f.label}</span><b>${value === null ? '–' : _usageNum(value)}${isSet ? '' : ' (built-in)'}</b></div>`;
  }).join('');
  const change = window.BBM_ACCOUNT && window.BBM_ACCOUNT.is_owner
    ? `<button type="button" class="acct-btn" data-id="default" onclick="editUsageLimits(this.dataset.id)">${uiText("Change")}</button>`
    : `<div class="keymap-hint usage-sub">${uiText("Only the owner can change limits.")}</div>`;
  return rows + change;
}

function editUsageLimits(target) {
  const id = String(target);
  if (_usage.edit === id) { cancelUsageLimits(); return; }
  let limits = null;
  if (id === 'default') limits = _usage.data && _usage.data.defaults;
  else {
    const a = ((_usage.data && _usage.data.accounts) || []).find(x => String(x.id) === id);
    limits = a && a.limits;
  }
  _usage.edit = id;
  _usage.form = {};
  _usage.bad = {};
  _usage.editErr = '';
  _usage.saving = false;
  for (const f of _USAGE_FIELDS) {
    const v = limits ? limits[f.key] : null;
    _usage.form[f.key] = v === null || v === undefined ? '' : String(v);
  }
  _renderUsage(['people', 'default']);
}

function cancelUsageLimits() {
  _usage.edit = null;
  _usage.editErr = '';
  _usage.saving = false;
  _renderUsage(['people', 'default']);
}

function setUsageLimitField(field, value, bad) {
  _usage.form[field] = value;
  _usage.bad[field] = !!bad;
  if (field !== 'codex_pct') return;
  const el = document.getElementById('usage-limit-tokens');
  if (el) el.textContent = _usageTokensText();
}

async function saveUsageLimits() {
  const target = _usage.edit;
  if (target === null || _usage.saving) return;
  const body = {};
  for (const f of _USAGE_FIELDS) {
    const r = _usageParseField(f.key);
    if (r.error) {
      _usage.editErr = r.error;
      _renderUsage(['people', 'default']);
      return;
    }
    body[f.key] = r.value;
  }
  _usage.saving = true;
  _usage.editErr = '';
  _renderUsage(['people', 'default']);
  try {
    await api('PUT', `/api/admin/usage-limits/${encodeURIComponent(target)}`, body);
  } catch (e) {
    if (_usage.edit !== target) { showError('Could not save the limits: ' + e.message); return; }
    _usage.saving = false;
    _usage.editErr = e.message;
    _renderUsage(['people', 'default']);
    return;
  }
  if (_usage.edit === target) _usage.edit = null;
  _usage.saving = false;
  _renderUsage(['people', 'default']);
  await _loadUsagePage();
}

// ── By action / by model / latest ──
function _usageByActionHtml() {
  const data = _usageFiltered();
  if (!data) return _usageWaiting();
  const rows = data.by_action || [];
  if (!rows.length) return `<div class="keymap-label">${uiText("No AI use in this period.")}</div>`;
  const field = rows.some(r => Number(r.codex_pct) > 0) ? 'codex_pct' : 'cost_usd';
  const max = Math.max(0, ...rows.map(r => Number(r[field]) || 0));
  return rows.map(r => {
    const width = max > 0 ? (Number(r[field]) || 0) / max * 100 : 0;
    return `<div class="usage-row">
      <div class="usage-name">${_escHtml(_usageHuman(r.label))} <span class="usage-count">${_usageNum(r.actions)}×</span></div>
      ${_usageMetrics(r)}
      <div class="usage-thin"><div style="width:${width.toFixed(1)}%"></div></div>
    </div>`;
  }).join('');
}

function _usageByModelHtml() {
  const data = _usageFiltered();
  if (!data) return _usageWaiting();
  const rows = data.by_model || [];
  if (!rows.length) return `<div class="keymap-label">${uiText("No AI use in this period.")}</div>`;
  return rows.map(r => `<div class="usage-row">
      <div class="usage-name">${_escHtml(_prettyModel(String(r.model || 'unknown')))} <span class="usage-count">${_usageRouteText(r.backend)}</span></div>
      ${_usageMetrics(r)}
    </div>`).join('');
}

function _usageCallHtml(c) {
  const cached = Number(c.cached_input_tokens) || 0;
  const has = v => v !== null && v !== undefined;
  const parts = [
    `In ${_usageNum(c.input_tokens)}${cached > 0 ? ` (${_usageNum(cached)} cached)` : ''} / Out ${_usageNum(c.output_tokens)}`,
    has(c.codex_pct) ? _usagePct(c.codex_pct) : '',
    has(c.cost_usd) ? _usageUsd(c.cost_usd) : (c.backend === 'api' ? 'no price' : ''),
  ].filter(Boolean);
  return `<div class="usage-call">
    <div>${[_escHtml(_fmtCostTime(String(c.called_at || ''))), _usageRouteText(c.backend),
      _escHtml(_prettyModel(String(c.model || 'unknown'))), _escHtml(_usageHuman(c.purpose))].filter(Boolean).join(' · ')}</div>
    <div class="usage-metrics">${parts.map(p => `<span>${_escHtml(p)}</span>`).join('')}</div>
  </div>`;
}

function _usageLatestHtml() {
  const data = _usageFiltered();
  if (!data) return _usageWaiting();
  const list = data.actions || [];
  if (!list.length) return `<div class="keymap-label">${uiText("No AI use in this period.")}</div>`;
  const showName = _usage.account === null && (data.accounts || []).length > 1;
  const rows = list.map(a => {
    const key = `${a.account_id}|${a.started_at}|${a.label}|${a.input_tokens}|${a.output_tokens}`;
    const open = _usage.open.has(key);
    return `<div class="usage-action">
      <button type="button" class="usage-action-btn" data-key="${_escAttr(key)}" aria-expanded="${open}"
        onclick="toggleUsageAction(this.dataset.key)">
        <span class="usage-name">${_escHtml(_fmtCostTime(String(a.started_at || '')))} · ${_escHtml(_usageHuman(a.label))}${showName ? ` · ${_escHtml(_usageName(a.account_id))}` : ''}</span>
        ${_usageMetrics(a)}
      </button>
      ${open ? `<div class="usage-calls">${(a.calls || []).map(_usageCallHtml).join('')}</div>` : ''}
    </div>`;
  }).join('');
  const total = Number(data.actions_total) || 0;
  const more = total > list.length
    ? `<div class="keymap-hint usage-sub">Showing the latest ${_usageNum(list.length)} of ${_usageNum(total)}.</div>` : '';
  return rows + more;
}

function toggleUsageAction(key) {
  if (_usage.open.has(key)) _usage.open.delete(key);
  else _usage.open.add(key);
  _renderUsage(['latest']);
  // The list was rebuilt: give keyboard users their row back.
  const el = document.getElementById('usage-latest-body');
  if (el && el.querySelectorAll) {
    const btn = [...el.querySelectorAll('.usage-action-btn')].find(b => b.dataset.key === key);
    if (btn) btn.focus({ preventScroll: true });
  }
}

// ── Page ──
const _USAGE_PARTS = {
  error: ['usage-error', _usageErrorHtml],
  plan: ['usage-plan-body', _usagePlanHtml],
  range: ['usage-range-body', _usageRangeHtml],
  people: ['usage-people-body', _usagePeopleHtml],
  default: ['usage-default-body', _usageDefaultHtml],
  action: ['usage-action-body', _usageByActionHtml],
  model: ['usage-model-body', _usageByModelHtml],
  latest: ['usage-latest-body', _usageLatestHtml],
};

function _renderUsage(which) {
  for (const k of (which || Object.keys(_USAGE_PARTS))) {
    const [id, html] = _USAGE_PARTS[k];
    const el = document.getElementById(id);
    if (el) el.innerHTML = html();
  }
}

function _usagePage() {
  const box = k => `<div id="${_USAGE_PARTS[k][0]}">${_USAGE_PARTS[k][1]()}</div>`;
  const panel = (title, k) => `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${title}</h2>
      ${box(k)}
    </div>`;
  return { title: 'AI usage', icon: '', desc: 'Tokens, 5-hour limit, limits per person', html:
    box('error')
    + panel('Subscription now', 'plan')
    + box('range')
    + panel('People', 'people')
    + panel('Limits for everyone', 'default')
    + panel('By action', 'action')
    + panel('By model', 'model')
    + panel('Latest actions', 'latest') };
}

async function _loadUsagePage(isRetry) {
  const seq = ++_usage.seq;
  clearTimeout(_usage.timer);
  if (!isRetry) _usage.retried = false;
  const key = _usageKey();
  const account = _usage.account === null ? '' : `&account=${encodeURIComponent(_usage.account)}`;
  _usage.loading = true;
  _usage.err = '';
  _renderUsage();
  let data;
  try {
    data = await api('GET', `/api/admin/usage?range=${_usage.range}${account}`);
  } catch (e) {
    if (seq !== _usage.seq) return;
    _usage.loading = false;
    _usage.err = 'Could not load: ' + e.message;
    _renderUsage();
    return;
  }
  if (seq !== _usage.seq) return;  // a newer request is on its way
  _usage.loading = false;
  _usage.data = data;
  _usage.dataKey = key;
  _usage.fetchedAt = Date.now();
  _renderUsage();
  if (data.refreshing && !_usage.retried) {
    _usage.retried = true;
    _usage.timer = setTimeout(() => {
      if (document.getElementById('usage-plan-body') && _usage.edit === null) _loadUsagePage(true);
    }, 5000);
  }
}

// Settings search shows copies of these panels: fill them without a fetch per keystroke.
function _showUsageInSearch() {
  _renderUsage();
  if (!_usage.data && !_usage.loading) _loadUsagePage();
}

function setUsageRange(range) {
  _usage.range = range;
  _loadUsagePage();
}

// "Details" on the person that is already chosen switches the filter off.
function setUsageAccount(id) {
  _usage.account = id === null || _usage.account === String(id) ? null : String(id);
  _loadUsagePage();
}
