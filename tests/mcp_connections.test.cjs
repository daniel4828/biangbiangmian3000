const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// #1864: "Claude & ChatGPT" panel on the Account page. Loads the real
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
