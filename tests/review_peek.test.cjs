// #1940: "Good" shows the previewed card at once, the rating is saved in the background
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

const source = require('./frontend_source.cjs').appSource();
const slice = (from, to) => {
  const a = source.indexOf(from), b = source.indexOf(to);
  assert.ok(a >= 0 && b > a, `slice ${from} not found`);
  return source.slice(a, b);
};

const tick = () => new Promise(r => setImmediate(r));
const ok = body => ({status: 200, ok: true, json: async () => body});

function setup() {
  const posts = [], loaded = [], errors = [], timers = [];
  const els = {
    'conj-rating-row': {style: {display: 'none'}},
    'review-offline-note': {hidden: true},
    'rating-row': {setAttribute() {}, removeAttribute() {}},
    'undo-btn': {disabled: true},
  };
  const c = {
    console: {debug() {}, warn() {}, error() {}},
    document: {getElementById: id => els[id] || null, querySelectorAll: () => []},
    window: {addEventListener() {}},
    sessionStorage: {getItem: () => 'tab-test-0001', setItem() {}},
    location: {},
    setTimeout: fn => { timers.push(fn); return timers.length; },
    clearTimeout() {},
    fetch: (url, opts) => {
      if (url.startsWith('/api/review/peek')) return Promise.resolve({ok: false, status: 500});
      return new Promise((resolve, reject) => posts.push({url, opts, resolve, reject}));
    },
  };
  vm.createContext(c);
  vm.runInContext(`
    var card = {id: 1, word_id: 10, version: 'v1', word_zh: '一'};
    var rootDeckId = null, unfinishedMode = false, _unfinishedScope = 'unfinished', deckId = 5;
    var category = 'reading', sentence = null, story = null, quickMode = false;
    var _conjChoice = null, _timerStart = null, _sessionReviewedCount = 0, _lastCounts = null;
    var _currentView = 'review', _retentionData = null;
    var _langQP = () => '', _derivedConjOk = () => null, currentCardLang = () => 'zh';
    var api = () => Promise.resolve({});
    var _updateReviewRRBadge = () => {}, _renderReviewCounts = () => {}, _flashUndoChip = () => {};
    var showNotice = () => {}, showStateChangeAnim = () => {}, showView = () => {};
  `, c);
  c.showError = msg => errors.push(msg);
  c.loadCard = next => { c.card = next; loaded.push(next.id); };
  vm.runInContext(slice('// ── Review operation identity', '// ── Tap protection'), c);
  vm.runInContext(slice('// ── Retry after a network failure', '// ── Resume after an interruption'), c);
  const run = code => vm.runInContext(code, c);
  const setPeek = next => {
    c.peekData = {next_card: next, counts: {}, transition: {changed: false}};
    run(`_goodPeek = {cardId: card.id, version: card.version, ctx: _reviewCtxQuery(),
                      at: Date.now(), data: peekData}`);
  };
  return {c, run, setPeek, posts, loaded, errors, timers, els};
}

const NEXT = {id: 2, word_id: 20, version: 'v2', word_zh: '二', category: 'reading'};
const answer = next => ok({next_card: next, counts: {}, transition: {changed: false}});

test('usable preview: next card at once, rating sent once', async () => {
  const t = setup();
  t.setPeek(NEXT);
  await t.c.rate(3);
  assert.deepEqual(t.loaded, [2]);
  assert.equal(t.posts.length, 1);
  assert.match(t.posts[0].url, /card_id=1&rating=3/);
  assert.equal(t.posts[0].opts.keepalive, true);
  assert.ok(t.c.window._ratingBarrier);
  t.posts[0].resolve(answer(NEXT));
  await tick();
  assert.equal(t.run('_bgRating'), null);
  assert.equal(t.c.window._ratingBarrier, null);
  assert.equal(t.posts.length, 1);
});

for (const [name, rating, next] of [
  ['Again is never optimistic', 1, NEXT],
  ['a sibling of the same word waits for the server', 3, {...NEXT, word_id: 10}],
  ['the same card waits for the server', 3, {...NEXT, id: 1}],
]) {
  test(name, async () => {
    const t = setup();
    t.setPeek(next);
    const done = t.c.rate(rating);
    assert.deepEqual(t.loaded, []);
    assert.equal(t.run('_bgRating'), null);
    t.posts[0].resolve(answer({...NEXT, id: 3}));
    await done;
    assert.deepEqual(t.loaded, [3]);
  });
}

test('network failure keeps the job and retries the same request', async () => {
  const t = setup();
  t.setPeek(NEXT);
  await t.c.rate(3);
  t.posts[0].reject(new Error('offline'));
  await tick();
  assert.ok(t.run('_bgRating'));
  assert.equal(t.els['review-offline-note'].hidden, false);
  assert.equal(t.timers.length, 1);

  const retry = t.c._retryPendingRating();
  assert.equal(t.posts.length, 2);
  assert.equal(t.posts[1].url, t.posts[0].url);   // same op_id
  t.posts[1].resolve(answer(NEXT));
  await retry;
  assert.equal(t.run('_bgRating'), null);
  assert.equal(t.els['review-offline-note'].hidden, true);
});

test('the next rating waits for the one in flight', async () => {
  const t = setup();
  t.setPeek(NEXT);
  await t.c.rate(3);
  const second = t.c.rate(3);
  await tick();
  assert.equal(t.posts.length, 1);
  t.posts[0].resolve(answer(NEXT));
  await tick();
  assert.equal(t.posts.length, 2);
  assert.match(t.posts[1].url, /card_id=2&/);
  t.posts[1].resolve(answer({...NEXT, id: 3}));
  await second;
  assert.deepEqual(t.loaded, [2, 3]);
});

test('server error in the background is shown and drops the job', async () => {
  const t = setup();
  t.setPeek(NEXT);
  await t.c.rate(3);
  t.posts[0].resolve({status: 500, ok: false, json: async () => ({detail: 'boom'})});
  await tick();
  assert.equal(t.run('_bgRating'), null);
  assert.equal(t.errors.length, 1);
  assert.match(t.errors[0], /一.*boom/);
});
