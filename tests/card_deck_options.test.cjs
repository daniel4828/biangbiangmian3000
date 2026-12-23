// #1912: ⋯ → Deck options on a review card opens the options of the deck the
// card is in (parent of a category leaf), not of the session's deck.
const test = require('node:test');
const assert = require('node:assert');
const vm = require('vm');
const { appSource } = require('./frontend_source.cjs');

function slice(signature) {
  const src = appSource();
  const start = src.indexOf(signature);
  assert.ok(start >= 0, `${signature} not found`);
  const end = src.indexOf('\n}\n', start) + 3;
  return src.slice(start, end);
}

const TREE = [{
  id: 1, parent_id: null, lang: 'zh', children: [{
    id: 2, parent_id: 1, lang: 'fr', category: null, children: [
      { id: 3, parent_id: 2, lang: 'fr', category: 'listening', children: [] },
    ],
  }],
}];

function setup(overrides = {}) {
  const calls = { opened: [], fetched: [], errors: [] };
  const ctx = {
    card: { deck_id: 3 },
    deckId: 1,
    _cachedDecks: TREE,
    _deckLangById: { 1: 'zh', 2: 'fr', 3: 'fr' },
    api: async (method, url) => { calls.fetched.push(`${method} ${url}`); return TREE; },
    openOptions: async (...args) => { calls.opened.push(args); },
    showError: msg => calls.errors.push(msg),
    ...overrides,
  };
  vm.createContext(ctx);
  vm.runInContext(
    slice('function flatten(') + slice('function _findDeckInTree(') +
    slice('async function openCardDeckOptions()'), ctx);
  return { ctx, calls };
}

test('category leaf opens the parent deck', async () => {
  const { ctx, calls } = setup();
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(calls.opened, [[2]]);
  assert.deepStrictEqual(calls.fetched, []);
});

test('deck without category opens itself', async () => {
  const { ctx, calls } = setup({ card: { deck_id: 2 } });
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(calls.opened, [[2]]);
});

test("the card's deck wins over the session deck", async () => {
  const { ctx, calls } = setup({ deckId: 99 });
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(calls.opened, [[2]]);
});

test('empty tables fetch /api/decks once, then open', async () => {
  const { ctx, calls } = setup({ _cachedDecks: null, _deckLangById: {} });
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(calls.fetched, ['GET /api/decks']);
  assert.deepStrictEqual(calls.opened, [[2]]);
  assert.strictEqual(ctx._deckLangById[2], 'fr');
});

test('fetch failure shows an error and does not open', async () => {
  const { ctx, calls } = setup({
    _cachedDecks: null,
    api: async () => { throw new Error('offline'); },
  });
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(calls.errors, ['Could not load options: offline']);
  assert.deepStrictEqual(calls.opened, []);
});

test('no card does nothing', async () => {
  const { ctx, calls } = setup({ card: null });
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(calls.opened, []);
  assert.deepStrictEqual(calls.fetched, []);
});

function optLangQ(globals) {
  const ctx = { _multiLangSession: false, _deckLangById: {}, optDeckId: 2, _langQ: () => 'lang=fr', ...globals };
  vm.createContext(ctx);
  vm.runInContext(slice('function _optLangQ()'), ctx);
  return ctx._optLangQ();
}

test('_optLangQ uses _langQ in a normal session', () => {
  assert.strictEqual(optLangQ({}), '?lang=fr');
});

test("_optLangQ sends the deck's language in a multi session", () => {
  assert.strictEqual(
    optLangQ({ _multiLangSession: true, _langQ: () => 'lang=multi', _deckLangById: { 2: 'es' } }),
    '?lang=es');
});

test('_optLangQ sends nothing for an unknown deck in a multi session', () => {
  assert.strictEqual(optLangQ({ _multiLangSession: true, _langQ: () => 'lang=multi' }), '');
});
