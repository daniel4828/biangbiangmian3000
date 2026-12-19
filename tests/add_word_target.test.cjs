// T63: default target of the Add sheet. Member -> "Study today", owner and
// single-user -> "★ List", a stored valid choice wins, junk is ignored.
const test = require('node:test');
const assert = require('node:assert');
const vm = require('vm');
const { appSource } = require('./frontend_source.cjs');

function fn() {
  const src = appSource();
  const start = src.indexOf('function _defaultAddWordTarget(');
  assert.ok(start >= 0, '_defaultAddWordTarget not found');
  const end = src.indexOf('\n}\n', start) + 3;
  return src.slice(start, end);
}

function run(account, stored) {
  const ctx = { account, stored };
  vm.createContext(ctx);
  vm.runInContext(`${fn()}; this.out = _defaultAddWordTarget(this.account, this.stored);`, ctx);
  return ctx.out;
}

test('member defaults to today', () => {
  assert.strictEqual(run({ is_owner: false }, null), 'today');
});

test('owner defaults to the list', () => {
  assert.strictEqual(run({ is_owner: true }, null), 'list');
});

test('single-user mode (no account) defaults to the list', () => {
  assert.strictEqual(run(null, null), 'list');
});

test('a stored valid choice wins', () => {
  assert.strictEqual(run({ is_owner: false }, 'list'), 'list');
  assert.strictEqual(run({ is_owner: true }, 'today'), 'today');
  assert.strictEqual(run(null, 'today'), 'today');
});

test('an unknown stored value is ignored', () => {
  assert.strictEqual(run({ is_owner: false }, 'tomorrow'), 'today');
  assert.strictEqual(run({ is_owner: true }, 'x'), 'list');
  assert.strictEqual(run(null, ''), 'list');
});
