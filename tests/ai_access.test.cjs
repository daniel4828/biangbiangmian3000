const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// #1911: "AI access" settings page. Loads the real settings.js and ai_access.js
// into one vm sandbox (same stubs as admin_people.test.cjs).
function load(account, extra = {}) {
  const els = {};
  const root = { innerHTML: '' };
  const document = {
    addEventListener() {},
    getElementById: id => (id === 'view-settings-content' ? root : (els[id] || null)),
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => ({ querySelectorAll: () => [] }),
  };
  const timers = [];
  const ctx = vm.createContext({
    uiText: text => text,
    window: { BBM_ACCOUNT: account }, document, console,
    crypto: require('node:crypto').webcrypto,
    api: () => new Promise(() => {}),
    setTimeout: fn => { timers.push(fn); return timers.length; },
    KEYMAP_SCOPE_GROUPS: [], KEYMAP_ACTIONS: [], KEYMAP_DEFAULTS: {}, _keymap: {},
    _keyLabel: k => String(k), _key: () => null,
    _newsflowLang: 'de', _hintStageOptionsHtml: () => '', _loadSectionDefaults: () => ({}),
    SECTION_SETTING_LABELS: [], homeUnfinishedEnabled: () => false,
    allStartRememberEnabled: () => false, renderMarkdown: s => s, showError() {},
    _LANG_TAB_LABELS: {},
    _escHtml: t => String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
    ...extra,
  });
  ctx.__els = els;
  ctx.__timers = timers;
  for (const name of ['settings.js', 'ai_access.js']) {
    const file = path.join(__dirname, '../static/js', name);
    vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
  }
  return ctx;
}

const OWNER = { id: 'o', username: 'o', is_owner: true, is_admin: true };
const KEY = { id: 'openai', label: 'OpenAI', console_url: 'https://x.example/keys', configured: true, last4: '1a2b' };
const idle = { state: 'idle', url: '', code: '', expires_at: 0, detail: '' };
const overview = () => ({ keys: [{ ...KEY }], codex: { installed: true, login: idle } });

function pageKeys(account) {
  const ctx = load(account);
  vm.runInContext('renderSettings()', ctx);
  return Object.keys(vm.runInContext('_settingsPages', ctx));
}

test('AI access page is for the owner only', () => {
  assert.ok(pageKeys(OWNER).includes('aiaccess'));
  assert.ok(pageKeys(null).includes('aiaccess'));
  assert.ok(!pageKeys({ id: 'a', username: 'a', is_owner: false, is_admin: true }).includes('aiaccess'));
});

test('GPT models moved from Stories to AI access', () => {
  const ctx = load(OWNER);
  vm.runInContext('renderSettings()', ctx);
  const pages = vm.runInContext('_settingsPages', ctx);
  assert.ok(!pages.stories.html.includes('GPT models'));
  assert.ok(pages.aiaccess.html.includes('GPT models'));
  assert.ok(pages.aiaccess.html.includes('API keys'));
});

test('opening the page checks Codex and every configured key', async () => {
  const calls = [];
  const ctx = load(OWNER, {
    api: async (method, url, body) => {
      calls.push([method, url, body && body.target]);
      if (url === '/api/admin/ai-access') return overview();
      return { state: 'ok', detail: 'Accepted.' };
    },
  });
  await vm.runInContext('_loadAiAccessPage()', ctx);
  const targets = calls.filter(c => c[1] === '/api/admin/ai-access/check').map(c => c[2]).sort();
  assert.equal(JSON.stringify(targets), JSON.stringify(['codex', 'openai']));
  assert.ok(vm.runInContext('_aiaKeysHtml()', ctx).includes('ends in 1a2b · Accepted'));
  assert.ok(vm.runInContext('_aiaCodexHtml()', ctx).includes('Works'));
});

test('server text is escaped', () => {
  const ctx = load(OWNER);
  vm.runInContext(`_aia.data = { keys: [{ id: 'openai', label: '<b>x</b>', console_url: '"><img>', configured: true, last4: '' }],
    codex: { installed: true } };
    _aia.form.openai = { value: '"><i>', saving: false, err: '<e>' };
    _aia.login = { state: 'waiting', url: 'https://auth.openai.com/"x', code: '<c>' };`, ctx);
  const html = vm.runInContext('_aiaKeysHtml() + _aiaCodexHtml()', ctx);
  for (const bad of ['<b>x</b>', '<img>', '<i>', '<e>', '<c>', 'openai.com/"x']) {
    assert.ok(!html.includes(bad), bad);
  }
  assert.ok(html.includes('rel="noopener"'));
});

test('saving a key clears the typed value; a double tap sends once', async () => {
  const calls = [];
  let release;
  const ctx = load(OWNER, {
    api: (method, url, body) => {
      calls.push([method, url, body]);
      return new Promise(resolve => { release = resolve; });
    },
  });
  vm.runInContext(`_aia.data = ${JSON.stringify(overview())};
    _aia.form.openai = { value: 'sk-new-secret-value-9999', saving: false, err: '' };`, ctx);
  const first = vm.runInContext(`aiaSaveKey(null, 'openai')`, ctx);
  await vm.runInContext(`aiaSaveKey(null, 'openai')`, ctx);
  assert.equal(calls.filter(c => c[0] === 'PUT').length, 1);
  release({ keys: [{ ...KEY, last4: '9999' }], check: { state: 'ok', detail: 'Accepted.' } });
  await first;
  const html = vm.runInContext('_aiaKeysHtml()', ctx);
  assert.ok(html.includes('ends in 9999 · Accepted'));
  assert.ok(!html.includes('sk-new-secret-value-9999'));
  assert.equal(vm.runInContext('_aia.form.openai', ctx), undefined);
});

test('a refused key keeps the form and shows the message', async () => {
  const ctx = load(OWNER, { api: async () => { throw new Error('<no>'); } });
  vm.runInContext(`_aia.data = ${JSON.stringify(overview())};
    _aia.form.openai = { value: 'typed-key', saving: false, err: '' };`, ctx);
  await vm.runInContext(`aiaSaveKey(null, 'openai')`, ctx);
  const html = vm.runInContext('_aiaKeysHtml()', ctx);
  assert.ok(html.includes('&lt;no&gt;'));
  assert.ok(html.includes('value="typed-key"'));
  assert.ok(html.includes('role="alert"'));
});

test('polling runs only while a sign-in is active and the panel is shown', async () => {
  const ctx = load(OWNER, {
    api: async (method, url) => (url.endsWith('codex-login')
      ? { ...idle, state: 'success' } : { state: 'ok', detail: 'Works.' }),
  });
  vm.runInContext(`_aia.data = ${JSON.stringify(overview())};`, ctx);
  const waiting = JSON.stringify({ ...idle, state: 'waiting', url: 'https://auth.openai.com/d', code: 'ABCD-12345' });
  vm.runInContext(`_aiaSetLogin(${waiting})`, ctx);
  assert.equal(ctx.__timers.length, 0);  // panel not in the DOM
  ctx.__els['aia-codex-body'] = { innerHTML: '' };
  vm.runInContext('_aiaSchedulePoll()', ctx);
  assert.equal(ctx.__timers.length, 1);
  await ctx.__timers[0]();
  assert.ok(ctx.__els['aia-codex-body'].innerHTML.includes('Signed in.'));
  assert.equal(ctx.__timers.length, 1);  // no further poll
});
