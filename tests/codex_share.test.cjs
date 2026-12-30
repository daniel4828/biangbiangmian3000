const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// T66: Codex share UI. onboarding.js (limit sheet) and settings.js (account limits, People panel).
const STATIC = path.join(__dirname, '../static');

function loadOnboarding() {
  const ctx = vm.createContext({
    uiText: text => text,
    window: {}, console: { error() {}, warn() {}, log() {} },
    api: async () => ({}),
  });
  vm.runInContext(fs.readFileSync(path.join(STATIC, 'js/onboarding.js'), 'utf8'), ctx);
  return ctx;
}

function loadSettings(account, extra = {}) {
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
  vm.runInContext(fs.readFileSync(path.join(STATIC, 'js/settings.js'), 'utf8'), ctx);
  return ctx;
}

const lim = (request, enabled = true) => ({ codex: { enabled, share_pct: 10, allowed_pct: 10, request } });

test('quotaSheetState covers every state', () => {
  const ctx = loadOnboarding();
  assert.equal(ctx.quotaSheetState(null), 'none');
  assert.equal(ctx.quotaSheetState({}), 'none');
  assert.equal(ctx.quotaSheetState(lim(null, false)), 'none');
  assert.equal(ctx.quotaSheetState(lim(null)), 'can_ask');
  assert.equal(ctx.quotaSheetState(lim({ id: 'r', status: 'expired' })), 'can_ask');
  assert.equal(ctx.quotaSheetState(lim({ id: 'r', status: 'pending' })), 'pending');
  assert.equal(ctx.quotaSheetState(lim({ id: 'r', status: 'approved' })), 'approved');
  assert.equal(ctx.quotaSheetState(lim({ id: 'r', status: 'denied' })), 'denied');
});

test('sheet html: can_ask has an enabled ask button, pending a disabled one with the sent text', () => {
  const ctx = loadOnboarding();
  const ask = ctx.quotaSheetHtml('can_ask');
  assert.ok(ask.includes('Daily AI share used up'));
  assert.ok(ask.includes('You can still study.'));
  assert.match(ask, /<button type="button" class="empty-btn empty-btn-primary quota-ask">Ask Daniel for more<\/button>/);
  assert.ok(!ask.includes('Request sent'));
  const pend = ctx.quotaSheetHtml('pending');
  assert.match(pend, /quota-ask" disabled>/);
  assert.ok(pend.includes('Request sent. You can continue when Daniel says yes.'));
  assert.ok(ctx.quotaSheetHtml('denied').includes('Daniel said no for today.'));
  assert.ok(!ctx.quotaSheetHtml('denied').includes('quota-ask'));
  assert.ok(ctx.quotaSheetHtml('approved').includes('Daniel said yes: more AI for today.'));
  assert.ok(ctx.quotaSheetHtml('can_ask', '<b>x</b>').includes('&lt;b&gt;x&lt;/b&gt;'));
});

test('account page: share bar, pending line, ask button only when used up and no request', () => {
  const ctx = loadSettings({ id: 'm', username: 'm', is_owner: false, is_admin: false });
  assert.equal(ctx._acctCodexHtml(undefined), '');
  assert.equal(ctx._acctCodexHtml({ enabled: false }), '');
  const used = ctx._acctCodexHtml({ enabled: true, share_pct: 10.04, allowed_pct: 10, request: null });
  assert.ok(used.includes('AI share: 10.0 % of 10.0 %'));
  assert.ok(used.includes('Ask Daniel for more'));
  const low = ctx._acctCodexHtml({ enabled: true, share_pct: 2, allowed_pct: 10, request: null });
  assert.ok(low.includes('AI share: 2.0 % of 10.0 %'));
  assert.ok(!low.includes('Ask Daniel for more'));
  const pend = ctx._acctCodexHtml({ enabled: true, share_pct: 10, allowed_pct: 10, request: { id: 'r', status: 'pending' } });
  assert.ok(pend.includes('Request sent. You can continue when Daniel says yes.'));
  assert.ok(!pend.includes('Ask Daniel for more'));
});

test('People panel: pending request has Approve/Deny, strings escaped, empty state', () => {
  const ctx = loadSettings({ id: 'a1', username: 'boss', is_owner: true, is_admin: true });
  vm.runInContext(`_people.quota = { members_use_subscription: true, members: [
    { account_id: 'u2', username: 'bob', display_name: '<img src=x>', share_pct: 4.25, allowed_pct: 10,
      request: { id: 'r"1', status: 'pending', share_at_request: 4 } },
    { account_id: 'u3', username: 'eve', display_name: '', share_pct: 1, allowed_pct: 10, request: null } ] };`, ctx);
  const html = vm.runInContext('_peopleQuotaHtml()', ctx);
  assert.ok(!html.includes('<img src=x>'));
  assert.ok(html.includes('&lt;img src=x&gt;'));
  assert.equal((html.match(/>Approve</g) || []).length, 1);
  assert.equal((html.match(/>Deny</g) || []).length, 1);
  assert.ok(html.includes('data-id="r&quot;1"'));
  assert.ok(html.includes('Members use my Codex subscription'));
  assert.match(html, /type="checkbox" checked/);
  assert.ok(html.includes('4.3 % of 10.0 %') || html.includes('4.2 % of 10.0 %'));
  vm.runInContext(`_people.quota = { members_use_subscription: false, members: [] };`, ctx);
  const empty = vm.runInContext('_peopleQuotaHtml()', ctx);
  assert.ok(empty.includes('No members yet.'));
  assert.doesNotMatch(empty, /type="checkbox" checked/);
});

test('owner switch and decisions call the API', async () => {
  const calls = [];
  const ctx = loadSettings({ id: 'a1', username: 'boss', is_owner: true, is_admin: true }, {
    api: async (method, url, body) => {
      calls.push([method, url, body]);
      return { members_use_subscription: true, members: [] };
    },
  });
  await vm.runInContext('setMembersUseSubscription(false)', ctx);
  assert.equal(JSON.stringify(calls.find(c => c[0] === 'PUT')),
    JSON.stringify(['PUT', '/api/admin/settings/members-use-subscription', { enabled: false }]));
  await vm.runInContext("decidePeopleQuota('r1', 'approve')", ctx);
  await vm.runInContext("decidePeopleQuota('r2', 'deny')", ctx);
  const posts = calls.filter(c => c[0] === 'POST').map(c => c[1]);
  assert.deepEqual(posts, ['/api/admin/quota-requests/r1/approve', '/api/admin/quota-requests/r2/deny']);
});

test('non-owner admin sees no Approve/Deny buttons, owner does; factor label shown', () => {
  const quota = `_people.quota = { members_use_subscription: true, tokens_per_percent: 42500, members: [
    { account_id: 'u2', username: 'bob', display_name: 'Bob', share_pct: 4, allowed_pct: 10,
      request: { id: 'r1', status: 'pending' } } ] };`;
  const admin = loadSettings({ id: 'a2', username: 'adm', is_owner: false, is_admin: true });
  vm.runInContext(quota, admin);
  const adminHtml = vm.runInContext('_peopleQuotaHtml()', admin);
  assert.ok(!adminHtml.includes('>Approve<') && !adminHtml.includes('>Deny<'));
  assert.ok(adminHtml.includes('Asking'));
  const owner = loadSettings({ id: 'a1', username: 'boss', is_owner: true, is_admin: true });
  vm.runInContext(quota, owner);
  const ownerHtml = vm.runInContext('_peopleQuotaHtml()', owner);
  assert.ok(ownerHtml.includes('>Approve<') && ownerHtml.includes('>Deny<'));
  assert.ok(ownerHtml.includes('1 % ≈ 42,500 tokens'));
});

test('non-owner admin sees the switch disabled', () => {
  const ctx = loadSettings({ id: 'a2', username: 'adm', is_owner: false, is_admin: true });
  vm.runInContext(`_people.quota = { members_use_subscription: true, members: [] };`, ctx);
  assert.match(vm.runInContext('_peopleQuotaHtml()', ctx), /disabled/);
});
