const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('./frontend_source.cjs').appSource();

function setup({saved, lang = 'zh', back = 'flex'} = {}) {
  const classes = new Set();
  const row = {dataset: {}, innerHTML: '', classList: {
    contains: k => classes.has(k),
    toggle(k, on = !classes.has(k)) {on ? classes.add(k) : classes.delete(k);},
  }};
  row.answer = {textContent: '你好', chars: []};
  const storage = saved === undefined ? {} : {alwaysPinyin: saved};
  const ctx = {
    NodeFilter: {SHOW_TEXT: 4},
    document: {
      createTreeWalker(root) {
        const node = {nodeValue: root.textContent, replaceWith(frag) { root.chars = frag; }};
        return {nextNode() { return !this.currentNode && (this.currentNode = node); }};
      },
      createDocumentFragment() { return Object.assign([], {append(ch) { this.push(ch); }}); },
      createElement() { return {dataset: {}}; },
      getElementById: id => id === 'pinyin-row' ? row : {style: {display: back}}},
    localStorage: {getItem: k => storage[k], setItem: (k, v) => storage[k] = v},
    api: async () => ({syllables: ['nǐ', 'hǎo']}),
    currentCardLang: () => lang,
    _syncCardToggleBar() {},
    card: {word_zh: '你好'},
    sentence: null,
  };
  vm.createContext(ctx);
  vm.runInContext(source.slice(source.indexOf('// ── Pinyin toggle'),
    source.indexOf('// ── Back-side tap toggle bar')), ctx);
  return {ctx, row, storage};
}

test('the pinyin choice is remembered in both directions', async () => {
  const {ctx, row, storage} = setup();
  await ctx.togglePinyin();
  assert.equal(storage.alwaysPinyin, '1');
  assert.equal(row.classList.contains('pinyin-revealed'), true);
  assert.deepEqual(row.answer.chars.map(c => [c.textContent, c.dataset.py]),
    [['你', 'nǐ'], ['好', 'hǎo']]);
  await ctx.togglePinyin();
  assert.equal(storage.alwaysPinyin, '0');
  assert.equal(row.classList.contains('pinyin-revealed'), false);
});

test('pressing p on the front or on a non-Chinese card changes nothing', async () => {
  for (const opts of [{back: 'none'}, {lang: 'es'}]) {
    const {ctx, storage} = setup(opts);
    await ctx.togglePinyin();
    assert.equal(storage.alwaysPinyin, undefined);
  }
});

test('a late answer does not fill the row of the next card', async () => {
  const {ctx, row} = setup();
  let answer;
  ctx.api = () => new Promise(resolve => answer = resolve);
  const loading = ctx._loadPinyinRow('你好');
  ctx.card = {word_zh: '再见'};
  answer({syllables: ['nǐ', 'hǎo']});
  await loading;
  assert.equal(row.answer.chars.length, 0);
});

test('settings reveal pinyin and fall back when answer markup changes', async () => {
  const {ctx, row, storage} = setup();
  row.answer.textContent = '你好!';
  await ctx.setPinyinPreference(true);
  assert.equal(row.textContent, 'nǐ hǎo');
  assert.equal(storage.alwaysPinyin, '1');
  await ctx.setPinyinPreference(false);
  assert.equal(row.classList.contains('pinyin-revealed'), false);
});

test('front button annotates visible tiles in sentence order and skips the target', async () => {
  const {ctx} = setup();
  const tile = textContent => ({textContent, querySelector: () => null});
  const slots = [tile('我'), tile('mögen'), tile('＿')];
  const tiles = [tile('中文')];
  const bank = {classList: {toggle(k, on) { bank.visible = on; }}};
  ctx.document.getElementById = id => id === 'word-bank-wrap' ? bank : {children: slots};
  ctx.document.querySelectorAll = () => tiles;
  Object.assign(ctx, {
    category: 'creating', quickMode: false, sentence: {sentence_zh: '我喜欢中文'},
    wordBankOrder: [{type: 'pre', char: '我'}, {type: 'target', word: '喜欢'},
                    {type: 'char', char: '中文', num: 1}],
    api: async () => ({syllables: ['wǒ', 'xǐ', 'huān', 'zhōng', 'wén']}),
    _syncCardToggleBarFront() {},
  });
  vm.runInContext(source.slice(source.indexOf('// Front hints are independent'),
    source.indexOf('function _syncCardToggleBarFront()')), ctx);
  await ctx.toggleBankPinyin();
  assert.equal(bank.visible, true);
  assert.equal(slots[0].chars[0].dataset.bankPy, 'wǒ');
  assert.equal(slots[1].chars, undefined);
  assert.deepEqual(tiles[0].chars.map(ch => ch.dataset.bankPy), ['zhōng', 'wén']);
  await ctx.toggleBankPinyin();
  assert.equal(bank.visible, false);
});
