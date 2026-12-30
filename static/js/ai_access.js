
// ── AI access page (#1911, owner only) ──────────────────────────────────────
// Endpoints: GET /api/admin/ai-access, POST …/check, PUT …/keys/{provider},
// POST/GET/DELETE …/codex-login. settings.js calls _aiAccessPage() and
// _loadAiAccessPage() at run time; updates only touch their own containers.
const _aia = {
  data: null,          // GET /api/admin/ai-access
  err: '', loading: false,
  checks: {},          // target ('codex' | provider id) -> {state, detail}
  checking: {}, checkSeq: {},
  form: {},            // provider id -> {value, saving, err}; memory only, never stored
  login: null,         // state of the Codex sign-in
  loginMsg: null,      // {text, error} after a sign-in that just ended
  loginBusy: false, loginErr: '', loginSeq: 0, timer: null,
};

function _aiaActive() {
  const s = _aia.login && _aia.login.state;
  return s === 'starting' || s === 'waiting';
}

function _aiaErr(text) {
  return text ? `<div class="people-err" role="alert">${_escHtml(text)}</div>` : '';
}

function _aiaWaiting(rows) {
  if (!_aia.err) return _settingsSkeleton(rows);
  return `${_aiaErr(_aia.err)}<button type="button" class="acct-btn" onclick="_loadAiAccessPage()">${uiText("Retry")}</button>`;
}

// ── Codex subscription ──
function _aiaCodexHtml() {
  const d = _aia.data;
  if (!d) return _aiaWaiting(2);
  if (!d.codex.installed) return `<div class="keymap-label">${uiText("Codex is not installed on this server.")}</div>`;
  const check = _aia.checks.codex;
  const status = _aia.checking.codex ? 'Checking…'
    : !check ? '' : check.state === 'ok' ? 'Works' : check.detail;
  const msg = !_aia.loginMsg ? ''
    : _aia.loginMsg.error ? _aiaErr(_aia.loginMsg.text)
    : `<div class="keymap-label" role="status">${_escHtml(_aia.loginMsg.text)}</div>`;
  const hint = typeof _gptBackend !== 'undefined' && _gptBackend === 'api'
    ? `<div class="keymap-hint">${uiText("GPT currently runs over the paid API. Switch it above to use the subscription.")}</div>` : '';
  return `<div class="keymap-label" role="status">${_escHtml(status)}</div>
    ${msg}${_aiaErr(_aia.loginErr)}
    ${_aiaActive() ? _aiaLoginHtml() : `<div class="people-actions">
      <button type="button" class="acct-btn" ${_aia.checking.codex ? 'disabled' : ''} onclick="aiaCheck('codex')">${uiText("Check again")}</button>
      <button type="button" class="acct-btn" ${_aia.loginBusy ? 'disabled' : ''} onclick="aiaStartLogin()">${check && check.state === 'missing' ? 'Sign in' : 'Sign in again'}</button>
    </div>`}
    ${hint}`;
}

function _aiaLoginHtml() {
  const l = _aia.login;
  const cancel = `<button type="button" class="acct-btn" ${_aia.loginBusy ? 'disabled' : ''} onclick="aiaCancelLogin()">${uiText("Cancel")}</button>`;
  if (l.state !== 'waiting') {
    return `<div class="keymap-hint">${uiText("Starting the sign-in…")}</div><div class="people-actions">${cancel}</div>`;
  }
  return `<div class="keymap-hint">${uiText("Open the OpenAI page, sign in and enter this code.")}</div>
    <a class="acct-btn aia-open" href="${_escAttr(l.url)}" target="_blank" rel="noopener">${uiText("Open the OpenAI page")}</a>
    <div class="aia-code" id="aia-code">${_escHtml(l.code)}</div>
    <div class="people-actions">
      <button type="button" class="acct-btn" onclick="aiaCopyCode()">${uiText("Copy code")}</button>
      ${cancel}
    </div>
    <div class="keymap-hint">${uiText("Waiting for you to finish. The code is valid for 15 minutes.")}</div>`;
}

function _aiaRenderCodex() {
  const el = document.getElementById('aia-codex-body');
  if (el) el.innerHTML = _aiaCodexHtml();
}

// A new sign-in state from the server; reacts to a sign-in that just ended.
function _aiaSetLogin(login) {
  const wasActive = _aiaActive();
  _aia.login = login;
  if (_aiaActive()) _aia.loginMsg = null;
  else if (wasActive && login.state === 'success') {
    _aia.loginMsg = { text: 'Signed in.', error: false };
    aiaCheck('codex', true);
  } else if (wasActive && login.state === 'failed') {
    _aia.loginMsg = { text: login.detail, error: true };
  }
  _aiaRenderCodex();
  _aiaSchedulePoll();
}

// Poll only while a sign-in runs and the panel is on screen.
function _aiaSchedulePoll() {
  if (_aia.timer || !_aiaActive() || !document.getElementById('aia-codex-body')) return;
  _aia.timer = setTimeout(_aiaPoll, 3000);
}

async function _aiaPoll() {
  _aia.timer = null;
  if (!_aiaActive() || !document.getElementById('aia-codex-body')) return;
  const seq = _aia.loginSeq;
  let login;
  try {
    login = await api('GET', '/api/admin/ai-access/codex-login');
  } catch (e) {
    if (seq !== _aia.loginSeq) return;
    _aia.loginErr = 'Could not read the sign-in state: ' + e.message;
    _aiaRenderCodex();
    _aiaSchedulePoll();
    return;
  }
  if (seq !== _aia.loginSeq) return;  // started or cancelled meanwhile
  _aia.loginErr = '';
  _aiaSetLogin(login);
}

async function _aiaLoginRequest(method, body, failText) {
  if (_aia.loginBusy) return;
  _aia.loginBusy = true;
  _aia.loginErr = '';
  _aia.loginSeq++;
  _aiaRenderCodex();
  let login;
  try {
    login = await api(method, '/api/admin/ai-access/codex-login', body);
  } catch (e) {
    _aia.loginBusy = false;
    _aia.loginErr = failText + e.message;
    _aiaRenderCodex();
    _aiaSchedulePoll();
    return;
  }
  _aia.loginBusy = false;
  _aiaSetLogin(login);
}

function aiaStartLogin() {
  _aia.loginMsg = null;
  return _aiaLoginRequest('POST', { start: true }, 'Could not start the sign-in: ');
}

function aiaCancelLogin() {
  return _aiaLoginRequest('DELETE', undefined, 'Could not cancel: ');
}

async function aiaCopyCode() {
  const el = document.getElementById('aia-code');
  if (!el) return;
  try {
    if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error('no clipboard');
    await navigator.clipboard.writeText(el.textContent);
  } catch (e) {
    window.getSelection().selectAllChildren(el);  // fallback: copy by hand
  }
}

// ── Checks ──
// force = ask again even while a check runs (its older answer is then dropped).
async function aiaCheck(target, force) {
  if (_aia.checking[target] && !force) return;
  const seq = (_aia.checkSeq[target] || 0) + 1;
  _aia.checkSeq[target] = seq;
  _aia.checking[target] = true;
  _aiaRenderCheck(target);
  let result;
  try {
    result = await api('POST', '/api/admin/ai-access/check', { target });
  } catch (e) {
    result = { state: 'unclear', detail: e.message };
  }
  if (_aia.checkSeq[target] !== seq) return;
  _aia.checking[target] = false;
  _aia.checks[target] = result;
  _aiaRenderCheck(target);
}

// A check only replaces the status text, so an open key form keeps its focus.
function _aiaRenderCheck(target) {
  if (target === 'codex') { _aiaRenderCodex(); return; }
  const k = _aiaKey(target);
  const el = document.getElementById(`aia-key-status-${target}`);
  if (k && el) el.innerHTML = _aiaKeyStatusHtml(k);
  const btn = document.getElementById(`aia-key-check-${target}`);
  if (btn) btn.disabled = !!_aia.checking[target];
}

// ── API keys ──
function _aiaKey(id) {
  return ((_aia.data && _aia.data.keys) || []).find(k => k.id === id);
}

function _aiaKeyStatusHtml(k) {
  const have = !k.configured ? 'No key' : k.last4 ? `ends in ${k.last4}` : 'Key set';
  const check = _aia.checks[k.id];
  let result = '';
  if (_aia.checking[k.id]) result = 'Checking…';
  else if (check && k.configured) {
    result = check.state === 'ok' ? 'Accepted' : check.state === 'rejected' ? 'Rejected' : check.detail;
  }
  return _escHtml(result ? `${have} · ${result}` : have);
}

function _aiaKeyFormHtml(k) {
  const f = _aia.form[k.id];
  if (!f) return '';
  const dis = f.saving ? 'disabled' : '';
  return `<form class="aia-form" onsubmit="aiaSaveKey(event, '${_escAttr(k.id)}')">
    <input type="password" id="aia-key-input-${_escAttr(k.id)}" class="people-note" autocomplete="off"
      autocapitalize="none" spellcheck="false" aria-label="${_escAttr(k.label)} API key"
      value="${_escAttr(f.value)}" oninput="_aiaKeyInput('${_escAttr(k.id)}', this.value)">
    <div class="people-actions">
      <button type="submit" class="acct-btn" ${dis}>${uiText("Save")}</button>
      <button type="button" class="acct-btn" ${dis} onclick="aiaCloseKey('${_escAttr(k.id)}')">${uiText("Cancel")}</button>
    </div>
    <a class="aia-link" href="${_escAttr(k.console_url)}" target="_blank" rel="noopener">Create a key at ${_escHtml(k.label)}</a>
    ${_aiaErr(f.err)}
  </form>`;
}

function _aiaKeyRowHtml(k) {
  const id = _escAttr(k.id);
  return `<div class="people-text">
      <div>${_escHtml(k.label)}</div>
      <div class="keymap-hint aia-status" id="aia-key-status-${id}" role="status">${_aiaKeyStatusHtml(k)}</div>
    </div>
    <div class="people-actions">
      ${k.configured ? `<button type="button" class="acct-btn" id="aia-key-check-${id}" ${_aia.checking[k.id] ? 'disabled' : ''}
        onclick="aiaCheck('${id}')">${uiText("Check")}</button>` : ''}
      <button type="button" class="acct-btn" onclick="aiaOpenKey('${id}')">${k.configured ? 'Replace' : 'Add'}</button>
    </div>
    ${_aiaKeyFormHtml(k)}`;
}

function _aiaKeysHtml() {
  if (!_aia.data) return _aiaWaiting(5);
  return _aia.data.keys.map(k =>
    `<div class="people-row" id="aia-key-row-${_escAttr(k.id)}">${_aiaKeyRowHtml(k)}</div>`).join('');
}

function _aiaRenderRow(id) {
  const k = _aiaKey(id);
  const el = document.getElementById(`aia-key-row-${id}`);
  if (k && el) el.innerHTML = _aiaKeyRowHtml(k);
}

function aiaOpenKey(id) {
  if (!_aia.form[id]) _aia.form[id] = { value: '', saving: false, err: '' };
  _aiaRenderRow(id);
  const input = document.getElementById(`aia-key-input-${id}`);
  if (input) input.focus();
}

function aiaCloseKey(id) {
  delete _aia.form[id];
  _aiaRenderRow(id);
}

function _aiaKeyInput(id, value) {
  if (_aia.form[id]) _aia.form[id].value = value;
}

async function aiaSaveKey(ev, id) {
  if (ev) ev.preventDefault();
  const f = _aia.form[id];
  if (!f || f.saving) return;
  f.saving = true;
  f.err = '';
  _aiaRenderRow(id);
  let r;
  try {
    r = await api('PUT', `/api/admin/ai-access/keys/${encodeURIComponent(id)}`, { key: f.value });
  } catch (e) {
    f.saving = false;
    f.err = e.message;
    _aiaRenderRow(id);
    return;
  }
  delete _aia.form[id];
  _aia.data.keys = r.keys;
  _aia.checkSeq[id] = (_aia.checkSeq[id] || 0) + 1;  // drop a check of the old key
  _aia.checking[id] = false;
  _aia.checks[id] = r.check;
  _aiaRenderRow(id);
}

// ── Page ──
function _aiaRender() {
  _aiaRenderCodex();
  const el = document.getElementById('aia-keys-body');
  if (el) el.innerHTML = _aiaKeysHtml();
}

function _aiAccessPage() {
  return { title: 'AI access', icon: '', desc: 'Codex sign-in and API keys', html: `
    ${_canSeeGptModels() ? `<div class="keymap-panel">
      <h2 class="keymap-heading">GPT models ${_scopeTag('account')}</h2>
      <p class="keymap-hint">${uiText("API: paid per token. Codex subscription: your ChatGPT plan, falls back to the API if it fails.")}</p>
      <div id="ai-backend-body">${_settingsSkeleton(1)}</div>
    </div>` : ''}
    <div class="keymap-panel">
      <h2 class="keymap-heading">Codex subscription ${_scopeTag('account')}</h2>
      <div id="aia-codex-body">${_aiaCodexHtml()}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">API keys ${_scopeTag('account')}</h2>
      <p class="keymap-hint">${uiText("Keys are tested before they are saved. Only the last four characters are shown.")}</p>
      <div id="aia-keys-body">${_aiaKeysHtml()}</div>
    </div>` };
}

// withChecks = false: settings search only fills the panels.
async function _loadAiAccessPage(withChecks = true) {
  if (_aia.loading) return;
  _aia.loading = true;
  _aia.err = '';
  _aiaRender();
  let data;
  try {
    data = await api('GET', '/api/admin/ai-access');
  } catch (e) {
    _aia.loading = false;
    _aia.err = 'Could not load: ' + e.message;
    _aiaRender();
    return;
  }
  _aia.loading = false;
  _aia.data = data;
  _aiaSetLogin(data.codex.login);
  _aiaRender();
  if (!withChecks) return;
  const targets = data.keys.filter(k => k.configured).map(k => k.id);
  if (data.codex.installed) targets.push('codex');
  await Promise.all(targets.map(t => aiaCheck(t)));
}

// renderSettings() rebuilt the page: load what is missing, resume polling.
function _aiaAfterRender() {
  if (!_aia.data && !_aia.err) _loadAiAccessPage();
  _aiaSchedulePoll();
}

function _showAiAccessInSearch() {
  _aiaRender();
  if (!_aia.data) _loadAiAccessPage(false);
}
