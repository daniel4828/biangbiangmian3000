const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = require('./frontend_source.cjs').appSource();

test('Chinese leech list defaults to frequency and permits timestamp sort', () => {
  const option = {};
  const c = vm.createContext({uiText: text => text, _browseSort:'newest', DEFAULT_BROWSE_SORT:'newest',
    _browseCardStatus:'leech', _browseMode:'notes', activeLang:()=> 'zh',
    document:{querySelector:()=>null,querySelectorAll:s=>s.includes('frequency')?[option]:[],getElementById:()=>({})}});
  vm.runInContext(source.slice(source.indexOf('function _hasFrequencyRanks('),source.indexOf('function _leafDeckIds(')),c);
  c._syncSortOptions();
  assert.equal(option.hidden,false);
  assert.equal(c._browseSort,'frequency');
  c._browseSort='leeched-asc'; c._syncSortOptions();
  assert.equal(c._browseSort,'leeched-asc');
});

function settings(api) {
  const c=vm.createContext({_settingsText: text => text, api, renderSettings(){}, showError(){}});
  vm.runInContext(source.slice(source.indexOf('// ── Daily card target'),source.indexOf('// ── Languages on/off')),c);
  return c;
}
test('settings failure is visible and leaves target switch disabled', async () => {
  const c=settings(async()=>{throw Error('offline');});
  await c._loadDailyTarget();
  assert.match(c._dailyTargetRowHtml("zh"), /Could not load/);
  assert.match(c._dailyTargetRowHtml("zh"), /disabled/);
});
test('failed save restores prior target value', async () => {
  let calls=0;
  // One GET per language (zh, es, fr, en) loads first; only the PUT save fails.
  const c=settings(async(method)=> { calls++; if (method==='GET') return {enabled:true,target:50}; throw Error('offline'); });
  await c._loadDailyTarget();
  await c.setDailyTargetEnabled('zh',false);
  assert.equal(calls,5);
  const html=c._dailyTargetRowHtml("zh");
  assert.match(html,/checked/);
  assert.doesNotMatch(html,/<input[^>]*disabled/);
});

test('leech row keeps Unleech and adds restart with frequency rank', () => {
  const c=vm.createContext({uiText: text => text, _browseSelected:new Set(), _browseCardStatus:'leech',
    activeLang:()=> 'zh', _wordStatus:()=> 'leech', uiIcon:()=> ''});
  vm.runInContext(source.slice(source.indexOf('function _hasFrequencyRanks('),source.indexOf('function _syncSortOptions(')),c);
  vm.runInContext(source.slice(source.indexOf('function _wordRow('),source.indexOf('// Clear the leech flag')),c);
  const html=c._wordRow({id:7,word_zh:'的',frequency_rank:1,cards:[{is_leech:1}]});
  assert.match(html,/Unleech/);
  assert.match(html,/Set as new/);
  assert.match(html,/Rank #1/);
});

test('restart calls the leech-only endpoint and refreshes browse and counts', async () => {
  const calls=[];
  const c=vm.createContext({uiText: text => text, api:async(method,path,body)=>{
    calls.push([method,path,body]); return [];
  },_langQP:()=>'', _browseReload:async()=>calls.push('browse'),
  _flattenDecks:d=>d,_renderBrowseDeckSelect(){},renderDecks:()=>calls.push('decks'),
  showQuickAddBanner(){},showError:message=>assert.fail(message)});
  vm.runInContext(source.slice(source.indexOf('async function browseLeechNewWord('),source.indexOf('// Generate AI content for a saved word')),c);
  await c.browseLeechNewWord(7,{textContent:'Set as new'});
  assert.equal(calls[0][1],'/api/cards/bulk-leech-new');
  assert.deepEqual(Array.from(calls[0][2].word_ids),[7]);
  assert.ok(calls.includes('browse'));
  assert.ok(calls.includes('decks'));
});

test('leech frequency default does not overwrite later general sorts', () => {
  const c = vm.createContext({uiText: text => text, _browseSort:'newest', DEFAULT_BROWSE_SORT:'newest',
    _browseCardStatus:'leech', _browseMode:'notes', activeLang:()=> 'zh',
    document:{querySelector:()=>null,querySelectorAll:()=>[],getElementById:()=>({})}});
  vm.runInContext(source.slice(source.indexOf('function _hasFrequencyRanks('),source.indexOf('function _leafDeckIds(')),c);
  c._syncSortOptions();
  assert.equal(c._browseSort,'frequency');
  c._browseSort='pinyin-asc'; c._syncSortOptions();
  assert.equal(c._browseSort,'pinyin-asc');
  c._browseCardStatus='all'; c._syncSortOptions();
  c._browseCardStatus='leech'; c._syncSortOptions();
  assert.equal(c._browseSort,'frequency');
  // A language without a rank list ('de'; zh/es/fr have one, #1717) falls back
  // to the leeched-timestamp sort.
  c.activeLang=()=> 'de'; c._syncSortOptions();
  assert.equal(c._browseSort,'leeched-desc');
  c._browseCardStatus='all'; c._syncSortOptions();
  assert.equal(c._browseSort,'newest');
});

test('non-Chinese browse sorts by the word itself instead of pinyin/hanzi', () => {
  const options = {pinyin:{}, alpha:{}};
  const c = vm.createContext({uiText: text => text, _browseSort:'hanzi-desc', DEFAULT_BROWSE_SORT:'newest',
    _browseCardStatus:'all', _browseMode:'notes', activeLang:()=> 'es',
    document:{querySelector:()=>null,getElementById:()=>({}),
      querySelectorAll:s=>s.includes('pinyin')?[options.pinyin]:s.includes('alpha')?[options.alpha]:[]}});
  vm.runInContext(source.slice(source.indexOf('function _sortWords('),source.indexOf('function onBrowseSort(')),c);
  vm.runInContext(source.slice(source.indexOf('function _hasFrequencyRanks('),source.indexOf('function _leafDeckIds(')),c);
  c._syncSortOptions();
  assert.equal(c._browseSort,'alpha-desc');
  assert.equal(options.pinyin.hidden,true);
  assert.equal(options.alpha.hidden,false);
  c._browseSort='alpha-asc';
  const words=[{word_zh:'zorro'},{word_zh:'árbol'},{word_zh:'Casa'}];
  assert.deepEqual(Array.from(c._sortWords(words),w=>w.word_zh),['árbol','Casa','zorro']);
  c.activeLang=()=> 'zh'; c._syncSortOptions();
  assert.equal(c._browseSort,'pinyin-asc');
  assert.equal(options.pinyin.hidden,false);
  assert.equal(options.alpha.hidden,true);
});
