// #1817: every deck asks "use today's sentences / new story" when some exist
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

function setup() {
  const els = {};
  const listeners = [];
  const c = {
    document: {
      getElementById: id => (els[id] ??= {style: {}, textContent: ''}),
      addEventListener: (t, f) => listeners.push(f),
      removeEventListener: (t, f) => { const i = listeners.indexOf(f); if (i >= 0) listeners.splice(i, 1); },
    },
  };
  vm.createContext(c);
  const src = require('./frontend_source.cjs').appSource();
  const start = src.indexOf('var _storyChoiceResolve');
  const end = src.indexOf('// ── All row: choose new story');
  assert.ok(start > 0 && end > start);
  vm.runInContext(src.slice(start, end), c);
  return {c, els, listeners};
}

test('existing button resolves "existing" and hides the modal', async () => {
  const {c, els, listeners} = setup();
  const p = c._askStoryChoice('Deck', 2, 5);
  assert.equal(els['story-choice-modal'].style.display, 'flex');
  assert.match(els['story-choice-info'].textContent, /2 of 5 cards/);
  assert.equal(listeners.length, 1);
  els['story-choice-existing'].onclick();
  assert.equal(await p, 'existing');
  assert.equal(els['story-choice-modal'].style.display, 'none');
  assert.equal(listeners.length, 0);
});

test('new button resolves "new"', async () => {
  const {c, els} = setup();
  const p = c._askStoryChoice('Deck', 1, 3);
  els['story-choice-new'].onclick();
  assert.equal(await p, 'new');
});

test('cancel and Escape resolve null', async () => {
  const {c, listeners} = setup();
  const p1 = c._askStoryChoice('Deck', 1, 3);
  c._storyChoiceCancel();
  assert.equal(await p1, null);
  const p2 = c._askStoryChoice('Deck', 1, 3);
  listeners[0]({key: 'Escape', stopPropagation() {}, preventDefault() {}});
  assert.equal(await p2, null);
});
