const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// #1935: "Suggested" words and top mistakes on the Words page. Loads the real
// static/js/settings.js (owner gate), browse.js and language-errors.js.
function load(account, extra = {}) {
  const els = {};
  const el = id => (els[id] ||= {
    innerHTML: '', textContent: '', value: '', hidden: false, disabled: false, style: {},
    querySelector: () => null, querySelectorAll: () => [],
  });
  const calls = [];
  const ctx = vm.createContext({
    uiText: text => text,
    window: { BBM_ACCOUNT: account }, console, localStorage: { getItem: () => null, setItem() {} },
    document: {
      addEventListener() {}, getElementById: el,
      querySelector: () => null, querySelectorAll: () => [],
    },
    api: async (method, url, body) => { calls.push([method, url, body]); return answer(); },
    activeLang: () => 'zh', uiIcon: () => '<svg></svg>',
    _escHtml: t => String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;'),
    browseWords: [], _browseSort: 'newest', DEFAULT_BROWSE_SORT: 'newest',
    _browseSelected: new Set(), _browseDecks: [], _currentView: 'browse',
    showError() {}, setTimeout: () => 1, clearTimeout() {},
    ...extra,
  });
  for (const name of ['settings.js', 'browse.js', 'language-errors.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/js', name), 'utf8'), ctx);
  }
  // settings.js may load other things on start; only calls made later count.
  calls.length = 0;
  ctx.__calls = calls;
  ctx.__el = el;
  return ctx;
}
const run = (ctx, code) => vm.runInContext(code, ctx);

const OWNER = { id: 'a1', username: 'boss', is_owner: true, is_admin: true };
const MEMBER = { id: 'm1', username: 'm', is_owner: false, is_admin: false };

function answer(extra = {}) {
  return {
    connected: true, count: 7, last_received_at: null, running: false, last_error: null,
    report: {
      analyzed_at: new Date(Date.now() - 3 * 3600000).toISOString(), errors_analyzed: 7,
      summary: 'Word order.',
      top_errors: [{ title: 'Measure words', explanation: 'Pick the right one.', count: 12,
        examples: [{ wrong: '一个书', correct: '一本书' }] }],
      words: [
        { word: '本', pinyin: 'běn', meaning: 'measure word', reason: 'often missed', word_id: null },
        { word: '猫', pinyin: 'māo', meaning: 'cat', reason: 'often missed', word_id: 5 },
      ],
    },
    ...extra,
  };
}

// Suggested view open with `data` loaded.
function open(data = answer(), account = OWNER, extra = {}) {
  const ctx = load(account, extra);
  ctx.__d = data;
  run(ctx, `_browseCardStatus = 'suggested'; _le.lang = 'zh'; _le.data = __d; _lePaint();`);
  return ctx;
}
const box = ctx => ctx.__el('browse-mistakes').innerHTML;
const list = ctx => ctx.__el('browse-list').innerHTML;

test('the chip is owner-only and comes first', () => {
  for (const account of [OWNER, null]) {
    const ctx = load(account);
    run(ctx, 'renderBrowseChips()');
    const html = ctx.__el('browse-chips').innerHTML;
    assert.ok(html.indexOf('bc-suggested') >= 0);
    assert.ok(html.indexOf('bc-suggested') < html.indexOf('bc-all'));
  }
  const member = load(MEMBER);
  run(member, 'renderBrowseChips()');
  assert.ok(!member.__el('browse-chips').innerHTML.includes('suggested'));
});

test('no request for non-owners', async () => {
  const ctx = load(MEMBER);
  await run(ctx, '_leLoad()');
  assert.equal(ctx.__calls.length, 0);
});

test('one load per language, count shown on the chip', async () => {
  const ctx = load(OWNER);
  assert.ok(run(ctx, '_leChipHtml()').includes('…'));
  await run(ctx, 'Promise.all([_leLoad(), _leLoad()])');
  assert.equal(ctx.__calls.length, 1);
  assert.equal(ctx.__calls[0][1], '/api/language-errors?lang=zh');
  assert.ok(run(ctx, '_leChipHtml()').includes('<span class="bc-count">2</span>'));
});

test('top mistakes and word rows', () => {
  const ctx = open();
  for (const part of ['Your most frequent mistakes', 'Word order.', 'Measure words', '12×',
    '<s class="le-wrong">一个书</s> → <span class="le-right">一本书</span>', 'Updated 3 h ago',
    'based on 7 mistakes', 'Update now', 'Reconnect Mac']) {
    assert.ok(box(ctx).includes(part), part);
  }
  const rows = list(ctx).split('<div class="le-row">').slice(1);
  assert.equal(rows.length, 2);
  assert.ok(rows[0].includes('>List<') && !rows[0].includes('In your collection'));
  assert.ok(!rows[1].includes('>List<') && rows[1].includes('In your collection'));
});

test('server text is escaped and never reaches onclick', () => {
  const bad = `<img src=x>');alert(1)//`;
  const ctx = open(answer({
    last_error: bad,
    report: { analyzed_at: bad, errors_analyzed: 1, summary: bad,
      top_errors: [{ title: bad, explanation: bad, count: 1, examples: [{ wrong: bad, correct: bad }] }],
      words: [{ word: bad, pinyin: bad, meaning: bad, reason: bad, word_id: null }] },
  }));
  const html = box(ctx) + list(ctx);
  assert.ok(!html.includes('<img'));
  for (const attr of html.match(/onclick="[^"]*"/g)) assert.ok(!attr.includes('alert'), attr);
});

test('empty states', () => {
  assert.ok(box(open(answer({ connected: false, report: null })))
    .includes('Connect your Mac to collect your mistakes.'));
  assert.ok(box(open(answer({ count: 0, report: null })))
    .includes('No mistakes collected in this language yet.'));
  const waiting = box(open(answer({ report: null })));
  assert.ok(waiting.includes('7 mistakes collected. The first analysis runs automatically.'));
  assert.ok(waiting.includes('Analyse now'));
  const busy = box(open(answer({ report: null, running: true })));
  assert.ok(busy.includes('Analysing…') && !busy.includes('Analyse now'));
  const d = answer();
  d.report.words = [];
  assert.ok(list(open(d)).includes('No suggestions right now.'));
});

test('"I know it" removes the row and lowers the count', async () => {
  const known = [];
  const ctx = open(answer(), OWNER, { markWordKnown: async (w, lang) => known.push([w, lang]) });
  await run(ctx, '_leKnown(0)');
  assert.deepEqual(known, [['本', 'zh']]);
  assert.equal(list(ctx).split('<div class="le-row">').length - 1, 1);
  assert.equal(run(ctx, '_leCountText()'), '1');
});

test('adding: success text, other buttons disabled; a late answer stays in its language', async () => {
  let finish;
  let lang = 'zh';
  const ctx = open(answer(), OWNER, {
    activeLang: () => lang,
    addWordViaAi: async (word, day, onUpdate) => { finish = () => onUpdate('done', '✓ Daily'); },
  });
  await run(ctx, `_leAdd(0, 'today')`);
  lang = 'fr';
  ctx.__el('browse-list').innerHTML = 'French list';
  finish();
  assert.equal(list(ctx), 'French list');
  lang = 'zh';
  run(ctx, '_lePaint()');
  const row = list(ctx).split('<div class="le-row">')[1];
  assert.ok(row.includes('>✓ Daily<'));
  assert.equal(row.match(/ disabled/g).length, 4);
});

test('leaving the view hides the box', () => {
  const ctx = open();
  run(ctx, '_leaveSentenceView()');
  assert.equal(run(ctx, '_browseCardStatus'), 'all');
  assert.equal(ctx.__el('browse-mistakes').hidden, true);
});
