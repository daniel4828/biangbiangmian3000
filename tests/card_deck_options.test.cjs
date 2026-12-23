// #1912: ⋯ → Deck options on a review card opens the scheduling options of the
// leaf deck the card is in, not of its parent or of the session's deck.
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

function setup(overrides = {}) {
  const opened = [];
  const ctx = {
    card: { deck_id: 3, category: 'listening' },
    deckId: 1,
    openOptions: async (...args) => { opened.push(args); },
    ...overrides,
  };
  vm.createContext(ctx);
  vm.runInContext(slice('async function openCardDeckOptions()'), ctx);
  return { ctx, opened };
}

test('creating card opens its leaf with the creating category', async () => {
  const { ctx, opened } = setup({ card: { deck_id: 4, category: 'creating' } });
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(opened, [[4, 'creating']]);
});

test('listening card opens its leaf with the listening category', async () => {
  const { ctx, opened } = setup();
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(opened, [[3, 'listening']]);
});

test("the card's deck wins over the session deck", async () => {
  const { ctx, opened } = setup({ deckId: 99 });
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(opened, [[3, 'listening']]);
});

test('no card does nothing', async () => {
  const { ctx, opened } = setup({ card: null });
  await ctx.openCardDeckOptions();
  assert.deepStrictEqual(opened, []);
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
