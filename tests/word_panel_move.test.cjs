// #1923: the tap panel of a word that already has an entry offers T / T+1,
// which move that entry by id.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('./frontend_source.cjs').appSource();

test('a word with word_id gets both day buttons; clicking moves it by id', () => {
  const buttons = new Map();
  const calls = [];
  let box;
  const document = {
    addEventListener() {}, removeEventListener() {},
    getElementById: () => null,
    createElement: () => ({
      querySelector(sel) {
        if (!buttons.has(sel)) buttons.set(sel, { setAttribute() {}, classList: { toggle() {} }, isConnected: true });
        return buttons.get(sel);
      },
    }),
    body: { appendChild(node) { box = node; } },
  };
  const word = { word: '促销', word_id: 42 };
  const ctx = vm.createContext({
    uiText: text => text,
    _wordTableLang: 'zh',
    _playReviewAudio: (url, count) => calls.push([url, count]),
    document, _glossWordIndex: new Map([['促销', word]]),
    _escHtml: s => s, _placeWordActions() {}, setTimeout() {},
    motionRemove: el => el?.remove(),
    moveWordToDay: (id, day) => calls.push([id, day]),
    _addWordFromDict: () => assert.fail('must not add by headword'),
  });
  for (const name of ['_ttsUrl', '_bindPronunciation', '_wordGrammarHtml', '_tapDayButtonsHtml', '_bindTapDayButtons',
    '_setWordBtns', '_openKnownWordActions', '_wordActionsOutside', '_wordActionsEscape', 'closeWordActions']) {
    const start = source.indexOf(`function ${name}(`);
    const end = source.indexOf('\n}', start) + 2;
    vm.runInContext(source.slice(start, end), ctx);
  }
  ctx._openKnownWordActions('促销', {textContent: '促销'});
  buttons.get('.pronounce').onclick({stopPropagation() {}});
  assert.deepEqual(calls.splice(0), [['/api/tts-file?text=' + encodeURIComponent('促销') + '&lang=zh', false]]);
  assert.match(box.innerHTML, /id="word-actions-detail"/);
  assert.match(box.innerHTML, /id="word-actions-today"/);
  assert.match(box.innerHTML, /id="word-actions-tomorrow"/);
  buttons.get('#word-actions-today').onclick();
  buttons.get('#word-actions-tomorrow').onclick();
  assert.deepEqual(calls, [[42, 'today'], [42, 'tomorrow']]);
});

test('sentence taps show the gloss and save in the sentence language, independent of the card', () => {
  const calls = [];
  const buttons = new Map();
  const box = {
    querySelector(selector) {
      if (!buttons.has(selector)) buttons.set(selector, { classList: { toggle() {} } });
      return buttons.get(selector);
    },
  };
  const ctx = vm.createContext({
    uiText: text => text,
    _wordTableLang: 'zh', _TAP_ADD_LABELS: { list: 'List' },
    document: { createElement: () => box, body: { appendChild() {} }, addEventListener() {} },
    closeWordActions() {}, _escHtml: s => s, _placeWordActions() {}, setTimeout() {},
    _bindPronunciation() {}, _wordActionsEscape() {},
    addWordViaAi: (word, day, callback, lang) => calls.push([word, day, lang]),
  });
  for (const name of ['_wordGrammarHtml', '_tapDayButtonsHtml', '_bindTapDayButtons',
    '_setWordBtns', '_addWordFromDict', '_openKnownWordActions']) {
    const start = source.indexOf(`function ${name}(`);
    vm.runInContext(source.slice(start, source.indexOf('\n}', start) + 2), ctx);
  }
  for (const [word, lemma, gloss, lookupLang] of [
    ['y', 'y', 'und', 'es'], ['j', 'je', 'ich', 'fr'], ['我', '我', 'ich', 'zh'],
  ]) {
    const lookupEntry = { word, lemma, definition_de: gloss, lookupLang };
    ctx._openKnownWordActions(word, { textContent: word, lookupEntry });
    assert.ok(box.innerHTML.includes('>' + gloss + '<'));
    buttons.get('#word-actions-add').onclick();
    assert.deepEqual(calls.pop(), [lemma, 'list', lookupLang]);
  }
});
