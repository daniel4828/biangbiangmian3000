// #1890: the All row only shows when there is more than one language
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

function render(langs) {
  const c = {
    _availableLangs: langs,
    wordsOnlyEnabled: () => false, wordsOnlySession: () => false,
    _retentionData: {all: {total: 10, correct: 9}},
    _HOME_LANG_LABELS: {zh: '中文', es: 'Español'},
    _LANG_TAB_LABELS: {zh: '中文', es: 'Español'},
    _offlineMode: false,
    localStorage: {getItem: () => null},
    _homeLangExpanded: () => new Set(),
    _sumCounts: () => ({new: 1, learning: 0, review: 2}),
    flatten: decks => decks,
    lrnHtml: () => '',
    uiIcon: () => '',
    _formatRR: v => `${Math.round(v * 100)}%`,
    _langPillsHtml: () => '',
    _allMultiCatPills: () => '',
    renderDeckRows: () => '',
  };
  vm.createContext(c);
  const src = require('./frontend_source.cjs').appSource();
  vm.runInContext(src.slice(src.indexOf('function _homeLanguageRows'), src.indexOf('function toggleDeckSort')), c);
  return c._homeLanguageRows({id: 1}, langs.map((lang, i) => ({id: i + 2, lang})));
}

const count = (html, needle) => html.split(needle).length - 1;

test('two languages show All above both language rows', () => {
  const html = render(['zh', 'es']);
  assert.ok(html.includes('home-group-all'));
  assert.ok(html.includes('data-lang="zh"'));
  assert.ok(html.includes('data-lang="es"'));
});

test('one language hides All but keeps the retention badge', () => {
  const html = render(['zh']);
  assert.ok(!html.includes('home-group-all'));
  assert.equal(count(html, 'data-lang='), 1);
  assert.equal(count(html, 'class="deck-rr-badge"'), 1);
});

test('two languages show the retention badge once', () => {
  assert.equal(count(render(['zh', 'es']), 'class="deck-rr-badge"'), 1);
});
