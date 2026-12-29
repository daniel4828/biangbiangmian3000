const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('./frontend_source.cjs').appSource();

function setup() {
  const saved = new Map([['setupMode:zh', 'qa']]);
  const ctx = vm.createContext({
    localStorage: {getItem: k => saved.get(k), setItem: (k,v) => saved.set(k,v)},
    _availableLangs: ['zh', 'fr'], activeLang: () => 'zh',
    _setupIsDeckListRegen: false, _setupIsMixed: true,
    _closeSetupModal() {}, story: {}, navPush() {}, _adoptDeckLang() {},
    _updateAvgTimeBadge() {}, _updateReviewRRBadge() {},
    api: async (_, url) => {
      assert.match(url, /^\/api\/today-mixed\//);
      return {card: {}};
    },
    _langQP: () => '', _withDeckOpenBusy: fn => fn(),
    _doStartReview: () => { ctx.single = true; },
    _doStartReviewMixed: (...args) => { ctx.noStory = args[6]; },
  });
  for (const name of ['wordsOnlyEnabled', 'wordsOnlySession', 'setWordsOnly',
                      'startSetupWordsOnly', 'startReview', 'startReviewMixed']) {
    const start = source.search(new RegExp('(?:async )?function ' + name + '\\('));
    assert.ok(start >= 0);
    vm.runInContext(source.slice(start, source.indexOf('\n}', start) + 2), ctx);
  }
  return {ctx, saved};
}

test('one-off words shortcut bypasses generation and preserves the story preference', () => {
  const {ctx, saved} = setup();
  ctx.startSetupWordsOnly();
  assert.equal(ctx.quickMode, true);
  assert.equal(ctx.noStory, true);
  assert.equal(ctx.story, null);
  assert.deepEqual([...saved], [['setupMode:zh', 'qa']]);
});

test('language preference skips stories in category, deck and All reviews', async () => {
  const {ctx} = setup();
  ctx.setWordsOnly('zh', {checked: true});
  assert.equal(ctx.wordsOnlySession(false, 'fr'), false);
  assert.equal(ctx.wordsOnlySession(true), true);
  await ctx.startReview(1, 'reading', 'Deck');
  assert.equal(ctx.single, true);
  assert.equal(ctx.story, null);
  await ctx.startReviewMixed(1, 'Deck', false, false, true);
  assert.equal(ctx.noStory, true);
  assert.equal(ctx._existingSentencesSession, false);
  ctx.setWordsOnly('zh', {checked: false});
  assert.equal(ctx.wordsOnlySession(true), false);
});
