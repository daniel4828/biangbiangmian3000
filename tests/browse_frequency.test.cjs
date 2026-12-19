const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
test('frequency sort puts unknown words last and preserves input', () => {
  const source = require('./frontend_source.cjs').appSource();
  const ctx = vm.createContext({_browseSort: 'frequency', activeLang: () => 'zh'});
  vm.runInContext(source.slice(source.indexOf('function _sortWords('), source.indexOf('function onBrowseSort(')), ctx);
  const words = [{id:1, frequency_rank:null}, {id:2, frequency_rank:90}, {id:3, frequency_rank:1}];
  assert.deepEqual(Array.from(ctx._sortWords(words), w => w.id), [3,2,1]);
  assert.deepEqual(words.map(w => w.id), [1,2,3]);
});
// #1386/#1717: zh, es and fr carry a frequency rank (see _hasFrequencyRanks in
// static/js/browse.js); a language without a rank list ('de' here) does not.
test('frequency option is scoped to ranked-language saved words and resets on exit', () => {
  const source = require('./frontend_source.cjs').appSource();
  const option = {};
  const ctx = vm.createContext({
    _browseSort: 'frequency', DEFAULT_BROWSE_SORT: 'newest',
    _browseCardStatus: 'saved', _browseMode: 'notes', activeLang: () => 'zh',
    document: {querySelector: () => null, querySelectorAll: selector => selector.includes('frequency') ? [option] : [], getElementById: () => ({})},
  });
  vm.runInContext(source.slice(source.indexOf('function _hasFrequencyRanks('), source.indexOf('function _leafDeckIds(')), ctx);
  ctx._syncSortOptions();
  assert.equal(option.hidden, false);
  for (const lang of ['es', 'fr']) {
    ctx.activeLang = () => lang;
    ctx._syncSortOptions();
    assert.equal(option.hidden, false, lang);
    assert.equal(ctx._browseSort, 'frequency', lang);
  }
  ctx.activeLang = () => 'de';
  ctx._syncSortOptions();
  assert.equal(option.hidden, true);
  assert.equal(ctx._browseSort, 'newest');
});
