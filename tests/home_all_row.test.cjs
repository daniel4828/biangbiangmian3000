// #1890: the All row only shows when there is more than one language
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

function render(langs, decks) {
  const c = {
    _availableLangs: langs,
    wordsOnlyEnabled: () => false, wordsOnlySession: () => false,
    _retentionData: {all: {total: 10, correct: 9}},
    _HOME_LANG_LABELS: {zh: '中文', es: 'Español'},
    _LANG_TAB_LABELS: {zh: '中文', es: 'Español', en: 'English', fr: 'Français'},
    _offlineMode: false,
    localStorage: {getItem: () => null},
    _homeLangExpanded: () => new Set(decks ? langs : []),
    _sumCounts: () => ({new: 1, learning: 0, review: 2}),
    flatten: decks => decks,
    lrnHtml: () => '',
    uiIcon: () => '',
    _formatRR: v => `${Math.round(v * 100)}%`,
    _langPillsHtml: () => '',
    _allMultiCatPills: () => '',
    renderDeckRows: (rows, depth) => rows.map(d => `[${depth}:${d.name}]`).join(''),
  };
  c.uiText = text => text;
  vm.createContext(c);
  const src = require('./frontend_source.cjs').appSource();
  vm.runInContext(src.slice(src.indexOf('function _homeLanguageRows'), src.indexOf('function toggleDeckSort')), c);
  return c._homeLanguageRows({id: 1}, decks || langs.map((lang, i) => ({id: i + 2, lang})));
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

test('expanded languages skip only matching roots and keep siblings and Daily', () => {
  for (const [lang, name] of Object.entries({es: 'Español', fr: 'Français', en: 'English', zh: '中文'})) {
    const decks = [
      {lang, name, children: [{name: '2026-12-30'}, {name: 'Saved'}]},
      {lang, name: 'Daily'},
    ];
    const html = render([lang], decks);
    assert.ok(html.includes('[1:2026-12-30][1:Saved][1:Daily]'));
    assert.ok(!html.includes(`[1:${name}]`));
    assert.equal(decks[0].children.length, 2);
  }
});

test('Spanish and empty English appear without Chinese', () => {
  const html = render(['es', 'en'], [{lang: 'es', name: 'Español'}]);
  assert.match(html, /data-lang="es"/);
  assert.match(html, /data-lang="en"/);
  assert.doesNotMatch(html, /data-lang="zh"/);
});
