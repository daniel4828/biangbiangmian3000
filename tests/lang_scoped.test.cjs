// A Spanish-only account must send lang=es: the root deck 'All' is 'zh' in the
// database, so without it the story setup offered Chinese voices.
const test = require('node:test');
const assert = require('node:assert');
const vm = require('vm');
const { appSource } = require('./frontend_source.cjs');

function line(start) {
  const src = appSource();
  const i = src.indexOf(start);
  return src.slice(i, src.indexOf('\n}\n', i) + 3);
}

function setupLang(inUse, active) {
  const src = appSource();
  const scoped = src.match(/^function _langScoped\(\).*$/m)[0];
  const ctx = {
    _langsInUse: inUse, activeLang: () => active,
    _multiLangSession: false, _deckLangById: { 1: 'zh' }, deckId: 1,
  };
  vm.createContext(ctx);
  return vm.runInContext(`${scoped}\n${line('function setupLang()')}\nsetupLang();`, ctx);
}

test('one non-Chinese language wins over the zh root deck', () => {
  assert.strictEqual(setupLang(['es'], 'es'), 'es');
  assert.strictEqual(setupLang(['fr'], 'fr'), 'fr');
});

test('Chinese-only and several languages stay as before', () => {
  assert.strictEqual(setupLang(['zh'], 'zh'), 'zh');
  assert.strictEqual(setupLang(['es', 'zh'], 'es'), 'es');
});
