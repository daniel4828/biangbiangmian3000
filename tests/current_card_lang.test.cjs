// #1688: currentCardLang() must use the card's own word_lang, not only the
// deck → lang table (empty until the home deck tree loads).
const test = require('node:test');
const assert = require('node:assert');
const vm = require('vm');
const { appSource } = require('./frontend_source.cjs');

function fn() {
  const src = appSource();
  const start = src.indexOf('function currentCardLang()');
  const end = src.indexOf('\n}\n', start) + 3;
  return src.slice(start, end);
}

function run(card, deckLangs, deckId = null) {
  const ctx = { card, _deckLangById: deckLangs, deckId };
  vm.createContext(ctx);
  vm.runInContext(`var card = this.card; var deckId = this.deckId; ${fn()}; this.out = currentCardLang();`, ctx);
  return ctx.out;
}

test('word_lang wins when the deck table is empty', () => {
  assert.strictEqual(run({ deck_id: 7, word_lang: 'es' }, {}), 'es');
});

test('word_lang wins over a wrong deck lang', () => {
  assert.strictEqual(run({ deck_id: 7, word_lang: 'es' }, { 7: 'zh' }), 'es');
});

test('falls back to the deck table without word_lang', () => {
  assert.strictEqual(run({ deck_id: 7 }, { 7: 'fr' }), 'fr');
  assert.strictEqual(run(null, {}, 3), 'zh');
});
