// #1907: sessions over the All deck are titled 'All', and the home rows show the
// server totals (the mixed review header's numbers), not sums of the decks.
const {test} = require('node:test');
const assert = require('node:assert/strict');

const src = require('./frontend_source.cjs').appSource();
const body = name => {
  const start = src.indexOf(`function ${name}(`);
  assert.ok(start >= 0, name);
  return src.slice(start, src.indexOf('\n}', start));
};

test('All sessions are titled All', () => {
  assert.match(body('startReviewMulti'), /startReviewMixed\(id, uiText\('All'\)\)/);
  assert.match(body('startReviewMultiCat'), /startReview\(id, cat, uiText\('All'\),/);
  assert.match(body('confirmAllStart'), /startReviewMixed\(a\.id, uiText\('All'\),/);
});

test('home rows use the server totals', () => {
  const rows = body('_homeLanguageRows');
  assert.ok(rows.includes('allDeck.counts ||'));
  assert.ok(rows.includes('allDeck.lang_counts?.[g.lang]'));
});
