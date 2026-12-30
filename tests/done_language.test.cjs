const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('./frontend_source.cjs').appSource();

function setup() {
  const title = {}, sub = {}, hint = {style: {}};
  const elements = {'done-title': title, 'done-sub': sub, 'done-soon-hint': hint};
  const ctx = vm.createContext({document: {getElementById: id => elements[id]}});
  vm.runInContext(source.slice(source.indexOf('const _DONE_TEXT ='), source.indexOf('function showView(name)')), ctx);
  function render(n, first, last) {
    ctx._lastCounts = {learning_soon: n, learning_soon_first_min: first, learning_soon_last_min: last};
    ctx._renderDoneHint();
    return hint.textContent;
  }
  return {ctx, title, sub, hint, render};
}

test('completion follows the UI language across all decks and mixed sessions', () => {
  const {ctx, title, sub, render} = setup();
  assert.equal(render(1, 0, 0), 'Eine Karte kommt in weniger als einer Minute wieder.');
  for (const word_lang of ['zh', 'es', 'fr', 'en']) {
    ctx.card = {word_lang};
    ctx.activeLang = () => 'zh';
    ctx.uiLanguage = () => 'de';
    assert.equal(render(3, 1, 10), '3 Karten kommen wieder. Die erste ist in etwa einer Minute fällig, die letzte in etwa 10 Minuten.');
    assert.equal(title.textContent, 'Geschafft!');
    assert.match(sub.textContent, /keine Karten/);
    ctx.uiLanguage = () => 'en';
    assert.equal(render(3, 1, 10), '3 cards will return. The first is due in about a minute, the last in about 10 minutes.');
    assert.equal(title.textContent, 'All done!');
    assert.match(sub.textContent, /No cards/);
  }
});

test('same time, missing estimates and empty queues do not leave stale times', () => {
  const {render, hint} = setup();
  assert.equal(render(2, 5, 5), '2 Karten kommen in etwa 5 Minuten wieder.');
  assert.equal(render(1), 'Eine Karte kommt gleich wieder.');
  assert.equal(hint.style.display, '');
  assert.equal(render(0), '');
  assert.equal(hint.style.display, 'none');
});
