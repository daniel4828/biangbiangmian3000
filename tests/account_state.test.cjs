const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// T42: browser state per account. Loads static/js/account.js into a context with
// fake storages and a stubbed api().
function makeStorage(initial = {}, { failOn = null } = {}) {
  const m = new Map(Object.entries(initial));
  return {
    m,
    get length() { return m.size; },
    key(i) { return [...m.keys()][i] ?? null; },
    getItem(k) { return m.has(k) ? m.get(k) : null; },
    setItem(k, v) { m.set(k, String(v)); },
    removeItem(k) {
      if (k === failOn) throw new Error('storage blocked for ' + k);
      m.delete(k);
    },
    clear() { m.clear(); },
  };
}

function load({ local = {}, session = {}, me, failOn = null } = {}) {
  const errors = [];
  const localStorage = makeStorage(local, { failOn });
  const sessionStorage = makeStorage(session);
  const ctx = vm.createContext({
    localStorage, sessionStorage, window: {},
    console: { error: (...a) => errors.push(a), warn() {}, log() {} },
    api: async () => me,
  });
  const file = path.join(__dirname, '../static/js/account.js');
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
  return { ctx, localStorage, sessionStorage, errors };
}

const keys = s => [...s.m.keys()].sort();

test('switching accounts removes account data, keeps device keys', async () => {
  const app = load({
    local: { theme: 'dark', reviewKeymap: '{}', deckSortMode: 'due', 'setupMode:5': 'x',
      unfinishedScope: 'all', 'bbm.accountId': '1' },
    session: { client_session: 'abc', reviewPointer: '3' },
    me: { multi_user: true, id: 2, username: 'ben', display_name: 'Ben' },
  });
  await app.ctx.initAccountState();
  assert.deepEqual(keys(app.localStorage), ['bbm.accountId', 'reviewKeymap', 'theme']);
  assert.equal(app.localStorage.getItem('bbm.accountId'), '2');
  assert.equal(app.sessionStorage.length, 0);
  assert.equal(app.ctx.window.BBM_ACCOUNT.username, 'ben');
});

test('same account id removes nothing', async () => {
  const local = { theme: 'dark', deckSortMode: 'due', 'setupMode:5': 'x', 'bbm.accountId': '1' };
  const app = load({ local, session: { client_session: 'abc' },
    me: { multi_user: true, id: 1, username: 'alice' } });
  await app.ctx.initAccountState();
  assert.deepEqual(keys(app.localStorage), Object.keys(local).sort());
  assert.equal(app.sessionStorage.length, 1);
});

test('unknown previous owner of existing account keys: cleared', async () => {
  const app = load({ local: { theme: 'light', deckSortMode: 'due' },
    me: { multi_user: true, id: 'a1', username: 'alice' } });
  await app.ctx.initAccountState();
  assert.deepEqual(keys(app.localStorage), ['bbm.accountId', 'theme']);
});

test('only device keys and no stored id: nothing removed, id stored', async () => {
  const app = load({ local: { theme: 'light' }, me: { multi_user: true, id: 7, username: 'x' } });
  await app.ctx.initAccountState();
  assert.deepEqual(keys(app.localStorage), ['bbm.accountId', 'theme']);
});

test('single-user mode: account stays null, storage untouched', async () => {
  const app = load({ local: { deckSortMode: 'due' }, me: { multi_user: false } });
  await app.ctx.initAccountState();
  assert.equal(app.ctx.window.BBM_ACCOUNT, null);
  assert.deepEqual(keys(app.localStorage), ['deckSortMode']);
});

test('a throwing removeItem does not stop the other removals', async () => {
  const app = load({
    local: { a: '1', deckSortMode: 'due', b: '2', theme: 'dark', c: '3' },
    failOn: 'deckSortMode', me: { multi_user: true, id: 1, username: 'x' },
  });
  const failed = await app.ctx.clearAccountBrowserState();
  assert.deepEqual(keys(app.localStorage), ['deckSortMode', 'theme']);
  assert.ok(failed.includes('deckSortMode'));
  assert.equal(app.errors.length, 1);
});
