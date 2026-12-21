// Busy indicator while a deck's cards load before the story-setup modal (#1690)
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

const source = require('./frontend_source.cjs').appSource();
const start = source.indexOf('let _deckOpenBusyCount');
const end = source.indexOf('async function startReview(');
assert.ok(start > 0 && end > start);

function makeContext() {
  const classes = new Set();
  const el = {
    style: {display: 'none'},
    classList: {add: c => classes.add(c), remove: c => classes.delete(c), has: c => classes.has(c)},
  };
  const timers = [];
  const context = {
    document: {getElementById: id => (id === 'deck-open-busy' ? el : null)},
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
    clearTimeout: () => {},
  };
  vm.createContext(context);
  vm.runInContext(source.slice(start, end), context);
  return {context, el, timers};
}

test('shown while loading, hidden afterwards', async () => {
  const {context, el, timers} = makeContext();
  let release;
  const p = context._withDeckOpenBusy(() => new Promise(r => { release = r; }));
  assert.equal(el.style.display, 'block');
  timers.forEach(f => f());
  assert.ok(el.classList.has('visible'));
  release(42);
  assert.equal(await p, 42);
  assert.equal(el.style.display, 'none');
  assert.ok(!el.classList.has('visible'));
});

test('hidden even when the request fails', async () => {
  const {context, el} = makeContext();
  await assert.rejects(context._withDeckOpenBusy(async () => { throw new Error('x'); }));
  assert.equal(el.style.display, 'none');
});

test('used by both deck entry points', () => {
  const s = source.slice(source.indexOf('async function startReview('), source.indexOf('async function _doStartReviewMixed'));
  assert.ok((s.match(/_withDeckOpenBusy\(/g) || []).length >= 2);
});

test('a language deck shows the overlay once, not twice in a row', () => {
  // Two busy calls back to back made the overlay go away for a moment and
  // come back ("loads, blinks, loads again").
  const s = source.slice(source.indexOf('async function startReviewMixed('), source.indexOf('async function _doStartReviewExisting'));
  assert.equal((s.match(/_withDeckOpenBusy\(/g) || []).length, 1);
  assert.match(s, /unified\/count/);
});
