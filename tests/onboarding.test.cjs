const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// T62: onboarding steps and empty states. Loads static/js/onboarding.js into a bare
// context: at load time it only declares functions and constants.
const STATIC = path.join(__dirname, '../static');

function load() {
  const calls = [];
  const ctx = vm.createContext({
    window: {},
    console: { error() {}, warn() {}, log() {} },
    api: async (method, url, body) => { calls.push([method, url, body]); return {}; },
  });
  vm.runInContext(fs.readFileSync(path.join(STATIC, 'js/onboarding.js'), 'utf8'), ctx);
  return { ctx, calls };
}

const state = (patch = {}) => ({ step: 1, langs: [], newPerDay: 10, busy: false, error: '', ...patch });

test('step 1: texts verbatim, Next disabled until a language is chosen', () => {
  const { ctx } = load();
  const html = ctx.onboardingStepHtml(state());
  for (const t of ['What do you want to learn?', 'Chinese', 'Spanish', 'French', 'Next', '1 of 3']) {
    assert.ok(html.includes(t), t);
  }
  assert.match(html, /<button type="button" class="ob-primary" data-ob-next disabled>/);
  assert.equal((html.match(/aria-pressed="false"/g) || []).length, 3);
  assert.ok(!html.includes('data-ob-back'), 'no Back on the first step');

  const chosen = ctx.onboardingStepHtml(state({ langs: ['es'] }));
  assert.doesNotMatch(chosen, /data-ob-next disabled/);
  assert.equal((chosen.match(/aria-pressed="true"/g) || []).length, 1);
  assert.match(chosen, /data-lang="es" aria-pressed="true"/);
});

test('step 2: radio group, 10 new words a day is the default', () => {
  const { ctx } = load();
  assert.equal(ctx.onboardingInitialState().newPerDay, 10);
  const html = ctx.onboardingStepHtml(state({ step: 2, langs: ['zh'] }));
  for (const t of ['How much time do you have each day?', 'A little - 5 new words a day',
    'Regular - 10 new words a day', 'A lot - 20 new words a day',
    'You can change this later in Me.', '2 of 3', 'Back']) {
    assert.ok(html.includes(t), t);
  }
  assert.ok(html.includes('role="radiogroup"'));
  assert.equal((html.match(/aria-checked="true"/g) || []).length, 1);
  assert.match(html, /data-per-day="10" aria-checked="true"/);
  const twenty = ctx.onboardingStepHtml(state({ step: 2, newPerDay: 20 }));
  assert.match(twenty, /data-per-day="20" aria-checked="true"/);
});

test('step 3: only "I\'ll add my own" (no starter words in this release)', () => {
  const { ctx } = load();
  const html = ctx.onboardingStepHtml(state({ step: 3 }));
  for (const t of ['Add your first words', "I'll add my own", '3 of 3', 'Back', 'Sign out', 'Start with a few words. Each one becomes a card for today.']) {
    assert.ok(html.includes(t), t);
  }
  assert.ok(!html.includes('Pick your first words'));
  assert.match(html, /data-ob-signout>Sign out</);
  assert.ok(!html.includes('Use the starter words'));
  assert.match(html, /data-ob-next>I'll add my own</);
  const busy = ctx.onboardingStepHtml(state({ step: 3, busy: true }));
  assert.match(busy, /data-ob-next disabled/);
});

test('POST payload shape: languages in picker order, new_per_day as a number', () => {
  const { ctx } = load();
  const payload = ctx.onboardingPayload(state({ langs: ['fr', 'zh'], newPerDay: 20 }));
  assert.deepEqual(JSON.parse(JSON.stringify(payload)), { langs: ['zh', 'fr'], new_per_day: 20 });
  assert.equal(typeof payload.new_per_day, 'number');
  const dflt = ctx.onboardingPayload(state({ langs: ['es'] }));
  assert.equal(dflt.new_per_day, 10);
});

test('an error from the server is shown in a role=alert paragraph', () => {
  const { ctx } = load();
  const html = ctx.onboardingStepHtml(state({ step: 3, error: 'Choose <b>at least</b> one language.' }));
  assert.match(html, /<p class="ob-error" role="alert">Choose &lt;b&gt;at least&lt;\/b&gt; one language\.<\/p>/);
  const none = ctx.onboardingStepHtml(state({ step: 3 }));
  assert.match(none, /<p class="ob-error" role="alert"><\/p>/);
});

test('empty states: texts and escaping of the search text', () => {
  const { ctx } = load();
  const noWords = ctx.emptyStateHtml('learnNoWords');
  assert.ok(noWords.includes('Nothing to study yet'));
  assert.ok(noWords.includes('Add a few words and they will show up here.'));
  assert.ok(noWords.includes('Add words'));

  const caught = ctx.emptyStateHtml('learnCaughtUp', { n: 7 });
  assert.ok(caught.includes("You're all caught up"));
  assert.ok(caught.includes('Next cards: tomorrow. 7 reviewed today.'));
  assert.ok(caught.includes('See progress'));

  const noMatch = ctx.emptyStateHtml('wordsNoMatch', { q: '<img src=x onerror=1>"' });
  assert.ok(!noMatch.includes('<img'), 'search text must be escaped');
  assert.ok(noMatch.includes('&lt;img src=x onerror=1&gt;&quot;'));
  assert.ok(noMatch.includes('No match for'));
  assert.ok(noMatch.includes('Look up'));

  assert.throws(() => ctx.emptyStateHtml('nope'), /Unknown empty state/);
});

test('coach card: first session text', () => {
  const { ctx } = load();
  assert.ok(ctx.coachCardHtml(5).includes('Your first session: 5 cards, about 2 minutes.'));
  assert.ok(ctx.coachCardHtml(1).includes('Your first session: 1 card, about 1 minute.'));
  assert.ok(ctx.coachCardHtml(5).includes('Start'));
});

test('homeFirstUseHtml: coach card only without reviews, caught-up only without due cards', () => {
  const { ctx } = load();
  const deck = c => ({ counts: c });
  ctx.window.BBM_FIRST_USE = { needed: false, has_cards: true, has_reviews: false };
  assert.ok(ctx.homeFirstUseHtml(deck({ new: 5, learning: 0, review: 0 })).includes('Your first session'));
  ctx.window.BBM_FIRST_USE = { needed: false, has_cards: true, has_reviews: true };
  assert.equal(ctx.homeFirstUseHtml(deck({ new: 5, learning: 0, review: 0 })), '');
  assert.ok(ctx.homeFirstUseHtml(deck({ new: 0, learning: 0, review: 0 })).includes("You're all caught up"));
  assert.equal(ctx.homeFirstUseHtml(deck({ new: 0, learning: 0, review: 0, learning_soon: 2 })), '');
  ctx.window.BBM_FIRST_USE = null;
  assert.equal(ctx.homeFirstUseHtml(deck({ new: 5 })), '');
});

test('every implemented 5.2 text appears in the static files', () => {
  const files = ['js/onboarding.js', 'js/home.js', 'js/browse.js', 'shared.js', 'js/boot.js']
    .map(f => fs.readFileSync(path.join(STATIC, f), 'utf8')).join('\n');
  const texts = [
    'Nothing to study yet', 'Add a few words and they will show up here.', 'Add words',
    "You're all caught up", 'Next cards: tomorrow.', 'reviewed today.', 'See progress',
    'No words yet', 'Words you add live here, grouped in decks.',
    'No match for "', 'Look up "',
    'Nothing to show yet', 'Your progress appears after your first session.', 'Start studying',
    'Daily limit reached', 'AI features (adding words, stories) are paused until tomorrow. You can still study.',
    'Your first session:',
  ];
  for (const t of texts) assert.ok(files.includes(t) || files.replace(/'\s*\+\s*\n\s*'/g, '').includes(t), t);
  // wired: the 429 code of the AI budget opens the limit sheet
  assert.ok(files.includes("ai_budget_exceeded"));
  assert.ok(files.includes('showLimitReached'));
});
