const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// #1943: the stack logic behind "only one dialog visible". Loads the real
// static/js/dialog-steps.js with a stub document (DOMContentLoaded never fires).
function load() {
  const ctx = vm.createContext({ document: { addEventListener() {} }, console });
  const file = path.join(__dirname, '../static/js/dialog-steps.js');
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
  return ctx;
}

// Objects created inside the vm have other prototypes; compare as JSON.
const plain = v => JSON.parse(JSON.stringify(v));

function steps(...openSets) {
  const ctx = load();
  let stack = [];
  for (const open of openSets) stack = ctx.dialogStackSync(stack, open);
  const roles = Object.fromEntries(['A', 'B'].map(id => [id, plain(ctx.dialogStackRole(stack, id))]));
  return { stack: plain(stack), roles };
}

const none = { parent: false, child: false };

test('open A, then B: A is the hidden parent, B the child', () => {
  const r = steps(['A'], ['A', 'B']);
  assert.deepEqual(r.stack, ['A', 'B']);
  assert.deepEqual(r.roles.A, { parent: true, child: false });
  assert.deepEqual(r.roles.B, { parent: false, child: true });
});

test('order follows opening, not the registry', () => {
  assert.deepEqual(steps(['B'], ['A', 'B']).stack, ['B', 'A']);
});

test('closing B makes A visible again', () => {
  const r = steps(['A'], ['A', 'B'], ['A']);
  assert.deepEqual(r.stack, ['A']);
  assert.deepEqual(r.roles.A, none);
  assert.deepEqual(r.roles.B, none);
});

test('closing A while B is open: B is no longer a child', () => {
  const r = steps(['A'], ['A', 'B'], ['B']);
  assert.deepEqual(r.stack, ['B']);
  assert.deepEqual(r.roles.B, none);
  assert.deepEqual(r.roles.A, none);
});

test('simultaneous changes', () => {
  assert.deepEqual(steps(['A', 'B']).stack, ['A', 'B']);
  assert.deepEqual(steps(['A', 'B'], []).stack, []);
  const swap = steps(['A'], ['B']);
  assert.deepEqual(swap.stack, ['B']);
  assert.deepEqual(swap.roles.B, none);
});
