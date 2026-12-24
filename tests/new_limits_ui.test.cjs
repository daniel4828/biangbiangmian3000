// #1942: the "New cards per day" table (All decks / This deck / Today only).
const test = require('node:test');
const assert = require('node:assert');
const vm = require('vm');
const { appSource } = require('./frontend_source.cjs');

function slice(signature) {
  const src = appSource();
  const start = src.indexOf(signature);
  assert.ok(start >= 0, `${signature} not found`);
  return src.slice(start, src.indexOf('\n}\n', start) + 3);
}

function setup(api, target = { deck_id: 5 }) {
  const ctx = {
    api, status: [], errors: [], _optSaveChain: Promise.resolve(), _optSavedSomething: false,
    _setOptSaveStatus: t => ctx.status.push(t), showError: t => ctx.errors.push(t),
    _fillNewLimits: () => {},
    _newLimits: { target, rows: [{ category: 'creating', preset: 20, deck: null, today: 10 }] },
  };
  vm.createContext(ctx);
  for (const s of ['function _newLimitActive(', 'function _parseNewLimit(', 'function saveNewLimit('])
    vm.runInContext(slice(s), ctx);
  return ctx;
}
const cell = (scope, value) => ({ value, dataset: { cat: 'creating', scope }, validity: {} });

test('today beats this deck beats the preset', () => {
  const { _newLimitActive: active } = setup();
  assert.equal(active({ preset: 20, deck: null, today: null }), 'preset');
  assert.equal(active({ preset: 20, deck: 0, today: null }), 'deck');
  assert.equal(active({ preset: 20, deck: 5, today: 0 }), 'today');
});

test('saves one cell for a deck or a language', async () => {
  for (const target of [{ deck_id: 5 }, { lang: 'zh' }]) {
    const sent = [];
    const ctx = setup(async (...a) => { sent.push(a); return { rows: [] }; }, target);
    await ctx.saveNewLimit(cell('deck', '7'));
    await ctx.saveNewLimit(cell('today', ''));
    assert.deepEqual(JSON.parse(JSON.stringify(sent.map(a => a[2]))), [
      { ...target, category: 'creating', scope: 'deck', value: 7 },
      { ...target, category: 'creating', scope: 'today', value: null }]);
    assert.ok(ctx._optSavedSomething);
  }
});

test('unusable input sends nothing and restores the saved number', async () => {
  const ctx = setup(() => assert.fail('must not send'));
  for (const [scope, text, back] of [['today', '1.5', 10], ['today', '-1', 10], ['today', '10000', 10], ['preset', '', 20]]) {
    const input = cell(scope, text);
    await ctx.saveNewLimit(input);
    assert.equal(input.value, back);
  }
});

test('a failed save restores the saved number and says so', async () => {
  const ctx = setup(async () => { throw new Error('offline'); });
  const input = cell('today', '3');
  await ctx.saveNewLimit(input);
  assert.equal(input.value, 10);
  assert.equal(ctx.errors.length, 1);
  assert.equal(ctx.status.at(-1), 'Not saved');
});
