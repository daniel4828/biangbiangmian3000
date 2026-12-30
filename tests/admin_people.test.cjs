const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// T64: admin "People" settings page. Loads the real static/js/settings.js into a
// vm sandbox (same stubs as settings_scope.test.cjs).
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
  const ctx = vm.createContext({
    uiText: text => text,
    window: { BBM_ACCOUNT: account }, document, console,
    crypto: require('node:crypto').webcrypto,
    api: () => new Promise(() => {}),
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
  const file = path.join(__dirname, '../static/js/settings.js');
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
  return ctx;
}

function pageKeys(account) {
  const ctx = load(account);
  vm.runInContext('renderSettings()', ctx);
  return Object.keys(vm.runInContext('_settingsPages', ctx));
}

const ADMIN = { id: 'a1', username: 'boss', is_owner: true, is_admin: true };

test('people page only for admins', () => {
  assert.ok(pageKeys(ADMIN).includes('people'));
  assert.ok(pageKeys({ id: 'a2', username: 'adm', is_owner: false, is_admin: true }).includes('people'));
  assert.ok(!pageKeys({ id: 'm', username: 'm', is_owner: false, is_admin: false }).includes('people'));
  assert.ok(!pageKeys(null).includes('people'));
});

test('rendering escapes note and username; owner row has no actions', () => {
  const ctx = load(ADMIN);
  vm.runInContext(`
    _people.invitations = [{ id: 'i1', note: '<b>x</b>', status: 'pending', created_at: 1700000000 },
                           { id: 'i2', note: 'old', status: 'accepted', created_at: 1700000000 }];
    _people.accounts = [
      { id: 'a1', username: 'boss', display_name: '', is_owner: true, is_admin: true, disabled: false, last_login_at: null },
      { id: 'u2', username: '<img src=x>', display_name: '', is_owner: false, is_admin: false, disabled: false, last_login_at: null },
    ];`, ctx);
  const inv = vm.runInContext('_peopleInvitationsHtml()', ctx);
  assert.ok(!inv.includes('<b>x</b>'));
  assert.ok(inv.includes('&lt;b&gt;x&lt;/b&gt;'));
  assert.equal((inv.match(/Revoke/g) || []).length, 1);  // pending only
  const acc = vm.runInContext('_peopleAccountsHtml()', ctx);
  assert.ok(!acc.includes('<img src=x>'));
  assert.ok(acc.includes('&lt;img src=x&gt;'));
  const rows = acc.split('<div class="people-row">').slice(1);
  assert.equal(rows.length, 2);
  assert.ok(rows[0].includes('Owner'));
  assert.ok(!rows[0].includes('<button'));
  assert.ok(rows[1].includes('Disable') && rows[1].includes('Recovery link'));
  assert.ok(acc.includes('never'));
});

test('invitation link shown after create', async () => {
  const calls = [];
  const ctx = load(ADMIN, {
    api: async (method, url, body) => {
      calls.push([method, url, body]);
      if (method === 'POST') {
        return { invitation: { id: 'i9', expires_at: Math.floor(Date.now() / 1000) + 7 * 86400 },
                 link: 'https://x.example/invite/tok"en' };
      }
      return { invitations: [] };
    },
  });
  const body = { innerHTML: '' };
  ctx.__els['people-invite-body'] = body;
  ctx.__els['people-invite-note'] = { value: ' hi ' };
  await vm.runInContext('createPeopleInvitation()', ctx);
  // settings.js may load other data on start (e.g. the AI backend); look for the POST itself.
  const post = calls.find(c => c[0] === 'POST');
  assert.equal(JSON.stringify(post), JSON.stringify(['POST', '/api/admin/invitations', { note: 'hi' }]));
  assert.ok(body.innerHTML.includes('value="https://x.example/invite/tok&quot;en"'));
  assert.ok(body.innerHTML.includes('Copy'));
  assert.ok(body.innerHTML.includes('expires in 7 days'));
});

test('create account: link shown escaped, fields reset', async () => {
  const calls = [];
  const ctx = load(ADMIN, {
    api: async (method, url, body) => {
      calls.push([method, url, body]);
      if (method === 'POST') {
        return { account: { username: '<b>ben</b>' }, link: 'https://x.example/login#u=ben&p="x&v=1' };
      }
      return { accounts: [] };
    },
  });
  const body = { innerHTML: '' };
  ctx.__els['people-create-body'] = body;
  vm.runInContext(`_people.newName = ' ben '; _people.newPassword = 'long enough pw';`, ctx);
  await vm.runInContext('createPeopleAccount()', ctx);
  const post = calls.find(c => c[0] === 'POST');
  assert.equal(JSON.stringify(post),
    JSON.stringify(['POST', '/api/admin/accounts', { username: 'ben', password: 'long enough pw' }]));
  assert.ok(body.innerHTML.includes('value="https://x.example/login#u=ben&amp;p=&quot;x&amp;v=1"'));
  assert.ok(body.innerHTML.includes('Link for &lt;b&gt;ben&lt;/b&gt;.'));
  assert.equal(vm.runInContext('_people.newName', ctx), '');
  assert.ok(!body.innerHTML.includes('long enough pw'));
  assert.notEqual(vm.runInContext('_people.newPassword', ctx), 'long enough pw');
});

test('create account error keeps typed values and escapes the message', async () => {
  const ctx = load(ADMIN, { api: async () => { throw new Error('<taken>'); } });
  const body = { innerHTML: '' };
  ctx.__els['people-create-body'] = body;
  vm.runInContext(`_people.newName = 'b"en'; _people.newPassword = 'typed password';`, ctx);
  await vm.runInContext('createPeopleAccount()', ctx);
  assert.ok(body.innerHTML.includes('&lt;taken&gt;'));
  assert.ok(body.innerHTML.includes('value="b&quot;en"'));
  assert.ok(body.innerHTML.includes('value="typed password"'));
  assert.ok(!body.innerHTML.includes('people-created-link'));
});

test('suggested password: 12 characters from the alphabet', () => {
  const ctx = load(ADMIN);
  const html = vm.runInContext('_peopleCreateHtml()', ctx);
  const pw = vm.runInContext('_people.newPassword', ctx);
  assert.match(pw, /^[abcdefghjkmnpqrstuvwxyz23456789K]{12}$/);
  assert.ok(html.includes(`value="${pw}"`));
  vm.runInContext(`_people.newPassword = '';`, ctx);
  vm.runInContext('_peopleCreateHtml()', ctx);
  assert.equal(vm.runInContext('_people.newPassword', ctx), '');  // emptied stays empty
});

test('server error detail shown inline, escaped', async () => {
  const ctx = load(ADMIN, { api: async () => { throw new Error('<nope>'); } });
  const body = { innerHTML: '' };
  ctx.__els['people-invite-body'] = body;
  await vm.runInContext('createPeopleInvitation()', ctx);
  assert.ok(body.innerHTML.includes('&lt;nope&gt;'));
});
