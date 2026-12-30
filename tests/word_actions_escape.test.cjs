const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = require('./frontend_source.cjs').appSource();

function setup() {
  const listeners = [];
  const nodes = new Map();
  const document = {
    addEventListener(type, fn, capture = false) { listeners.push({type, fn, capture}); },
    removeEventListener(type, fn, capture = false) {
      const i = listeners.findIndex(l => l.type === type && l.fn === fn && l.capture === capture);
      if (i >= 0) listeners.splice(i, 1);
    },
    getElementById: id => nodes.get(id),
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement() { return { querySelector: () => ({}), remove() { nodes.delete(this.id); } }; },
    body: { appendChild(node) { nodes.set(node.id, node); } },
  };
  const word = {word: '促销', definition_de: 'Werbung'};
  const ctx = vm.createContext({uiText: text => text, document, _pageOpen: true, _wordTableLang: 'zh', _bindPronunciation() {},
    _wordTableWords: [word], _glossWordIndex: new Map([['word', word]]),
    _escHtml: s => s, _placeWordActions() {}, setTimeout() {},
    motionRemove: el => el?.remove(),
  });
  // _wordGrammarHtml, _tapDayButtonsHtml and _bindTapDayButtons are helpers the
  // two openers call while building the panel; load the real ones.
  for (const name of ['_wordGrammarHtml', '_tapDayButtonsHtml', '_bindTapDayButtons',
    '_openWordActions', '_openKnownWordActions', '_wordActionsOutside', '_wordActionsEscape', 'closeWordActions']) {
    const start = source.indexOf(`function ${name}(`);
    const end = source.indexOf('\n}', start) + 2;
    vm.runInContext(source.slice(start, end), ctx);
  }
  // Stand-in for a page-level bubble Escape handler (a screen that closes on
  // Escape): the popup must consume the first Escape before it runs.
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && ctx._pageOpen) { ctx._pageOpen = false; e.preventDefault(); }
  });
  function press(key) {
    const event = {key, target: {}, stopped: false, defaultPrevented: false,
      preventDefault() { this.defaultPrevented = true; },
      stopImmediatePropagation() { this.stopped = true; }};
    // DOM capture listeners run before bubble listeners, regardless of registration order.
    for (const capture of [true, false]) {
      for (const l of [...listeners]) {
        if (!event.stopped && l.type === 'keydown' && l.capture === capture) l.fn(event);
      }
    }
    return event;
  }
  return {ctx, nodes, press};
}

for (const opener of ['_openWordActions', '_openKnownWordActions']) {
  test(`${opener}: Escape closes popup before the page, and removes its listener`, () => {
    const {ctx, nodes, press} = setup();
    ctx[opener](opener === '_openWordActions' ? 0 : 'word', {textContent: '促销'});
    const event = press('Escape');
    assert.equal(nodes.has('word-actions'), false);
    assert.equal(ctx._pageOpen, true);
    assert.equal(event.defaultPrevented, true);
    press('Escape');
    assert.equal(ctx._pageOpen, false);
  });
}

test('non-Escape leaves popup open; closing and reopening keeps Escape working', () => {
  const {ctx, nodes, press} = setup();
  ctx._openWordActions(0, {textContent: '促销'});
  ctx._key = () => '';
  press('x');
  assert.equal(nodes.has('word-actions'), true);
  ctx.closeWordActions();
  ctx._openKnownWordActions('word', {textContent: '促销'});
  press('Escape');
  assert.equal(nodes.has('word-actions'), false);
  assert.equal(ctx._pageOpen, true);
  press('Escape');
  assert.equal(ctx._pageOpen, false);
});
