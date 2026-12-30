const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// #1864, #1957: "AI assistants" panel on the Account page. Loads the real
// static/js/settings.js into a vm sandbox (same stubs as admin_people.test.cjs).
function load(extra = {}) {
  const els = {};
  const document = {
    addEventListener() {},
    getElementById: id => els[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => ({ querySelectorAll: () => [] }),
  };
  const ctx = vm.createContext({
    uiText: text => text,
    window: { BBM_ACCOUNT: { id: 'a1', username: 'boss', is_owner: true, is_admin: true } },
    document, console,
    api: () => new Promise(() => {}),
    showError() {},
    KEYMAP_SCOPE_GROUPS: [], KEYMAP_ACTIONS: [], KEYMAP_DEFAULTS: {}, _keymap: {},
    _LANG_TAB_LABELS: {},
    _escHtml: t => String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
    ...extra,
  });
  ctx.__els = els;
  const file = path.join(__dirname, '../static/js/settings.js');
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
  return ctx;
}

const URL_ = 'https://x.example/mcp';
const conn = (id, host, name) => ({ id, client_name: name, redirect_host: host,
  created_at: 1700000000, last_used_at: 1700000000 });

function render(connections) {
  const ctx = load();
  ctx.__data = { mcp_url: URL_, connections };
  vm.runInContext('_acctConnections = __data', ctx);
  return vm.runInContext('_acctConnectionsHtml()', ctx);
}

test('panel sits between Devices and limits', () => {
  const html = vm.runInContext('_accountPage().html', load());
  const at = s => html.indexOf(s);
  assert.ok(at('acct-sessions-body') < at('acct-connections-body'));
  assert.ok(at('acct-connections-body') < at('acct-limits-body'));
  assert.ok(html.includes('AI assistants'));
});

test('a fixed token is listed by its name and the form has a visible label', () => {
  const html = render([conn('1', 'token', 'My phone')]);
  assert.ok(html.includes('<div>My phone</div>'));
  assert.ok(html.includes('for="acct-token-name">Token name</label>'));
  assert.ok(html.includes('>Create token<'));
  assert.ok(!html.includes('acct-new-token'));
});

test('a new token is shown once, escaped', () => {
  const ctx = load();
  ctx.__data = { mcp_url: URL_, connections: [] };
  vm.runInContext(`_acctConnections = __data; _acctNewToken = '<b>secret'`, ctx);
  const html = vm.runInContext('_acctConnectionsHtml()', ctx);
  assert.ok(html.includes('New token, shown only once'));
  assert.ok(html.includes('&lt;b&gt;secret</textarea>'));
  assert.ok(!html.includes('<b>secret'));
  assert.ok(html.indexOf('acct-new-token') < html.indexOf('<form'));
  vm.runInContext('_loadAccountPage()', ctx);  // opened again
  assert.equal(vm.runInContext('_acctNewToken', ctx), '');
});

test('createAccountToken posts the trimmed name and shows the token', async () => {
  const calls = [];
  const body = { innerHTML: '' };
  const button = { disabled: false };
  const ctx = load({
    api: async (method, url, data) => {
      calls.push([method, url, data && data.name]);
      return { token: 'bbm_abc', connections: [conn('9', 'token', 'My phone')] };
    },
  });
  ctx.__els['acct-connections-body'] = body;
  ctx.__els['acct-token-name'] = { value: '  My phone ' };
  ctx.__data = { mcp_url: URL_, connections: [] };
  ctx.__ev = { preventDefault() {}, target: { querySelector: () => button } };
  vm.runInContext('_acctConnections = __data', ctx);
  await vm.runInContext('createAccountToken(__ev)', ctx);
  assert.deepEqual(calls.filter(c => c[0] === 'POST'),   // settings.js also loads by itself
    [['POST', '/api/account/connections', 'My phone']]);
  assert.ok(body.innerHTML.includes('bbm_abc'));
  assert.ok(body.innerHTML.includes('<div>My phone</div>'));
});

test('labels: known hosts by product name, others with client name and host', () => {
  const html = render([
    conn('1', 'claude.ai', 'whatever'), conn('2', 'claude.com', 'whatever'),
    conn('3', 'chatgpt.com', 'whatever'), conn('4', 'localhost', 'My Tool'),
  ]);
  assert.equal((html.match(/<div>Claude<\/div>/g) || []).length, 2);
  assert.ok(html.includes('<div>ChatGPT</div>'));
  assert.ok(html.includes('<div>My Tool (localhost)</div>'));
  assert.ok(!html.includes('whatever'));
  assert.equal((html.match(/>Disconnect</g) || []).length, 4);
  assert.ok(html.includes('Connected ') && html.includes('Last used '));
  assert.ok(html.includes(URL_) && html.includes('>Copy<'));
});

test('hostile client name and id are escaped', () => {
  const html = render([conn('a"b', 'evil.example', '<img src=x onerror=alert(1)>')]);
  assert.ok(!html.includes('<img'));
  assert.ok(html.includes('&lt;img src=x onerror=alert(1)&gt;'));
  assert.ok(html.includes('data-id="a&quot;b"'));
});

test('empty state still shows the address', () => {
  const html = render([]);
  assert.ok(html.includes('Nothing connected yet.'));
  assert.ok(html.includes(URL_));
  assert.ok(!html.includes('Disconnect'));
});

test('load error stays in its own panel', async () => {
  const body = { innerHTML: '' };
  const ctx = load({ api: async () => { throw new Error('<boom>'); } });
  ctx.__els['acct-connections-body'] = body;
  await vm.runInContext('_loadAcctConnections()', ctx);
  assert.ok(body.innerHTML.includes('Could not load: &lt;boom&gt;'));
});

test('disconnect calls DELETE and reports a failure', async () => {
  const calls = [];
  const errors = [];
  const ctx = load({
    showError: m => errors.push(m),
    api: async (method, url) => {
      calls.push([method, url]);
      if (method === 'DELETE') throw new Error('nope');
      return { sessions: [], connections: [], mcp_url: URL_ };
    },
  });
  await vm.runInContext(`revokeAccountConnection('a/b')`, ctx);
  assert.ok(calls.some(c => c[0] === 'DELETE' && c[1] === '/api/account/connections/a%2Fb'));
  assert.deepEqual(errors, ['Could not disconnect: nope']);
});
