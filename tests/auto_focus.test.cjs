const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// On touch screens the page must not focus inputs by itself (the keyboard would
// cover the card); on desktop it still does.
const STATIC = path.join(__dirname, '../static');
const read = f => fs.readFileSync(path.join(STATIC, f), 'utf8');

function extractFn(src, name) {
  const start = src.indexOf(`function ${name}(`);
  assert.ok(start >= 0, `${name} not found`);
  const end = src.indexOf('\n}\n', start);
  return src.slice(start, end + 2);
}

const matchMedia = coarse => q => ({ matches: coarse && q === '(pointer: coarse)' });

function fakeInput() {
  return { value: '', focused: 0, focus() { this.focused++; } };
}

test('autoFocus: skips touch screens, focuses on desktop', () => {
  for (const [coarse, want] of [[true, 0], [false, 1]]) {
    const ctx = vm.createContext({ window: { matchMedia: matchMedia(coarse) } });
    vm.runInContext(extractFn(read('app.js'), 'autoFocus'), ctx);
    const el = fakeInput();
    ctx.autoFocus(el);
    assert.equal(el.focused, want, `coarse=${coarse}`);
  }
});

test('word bank tiles fill the input without opening the keyboard on touch', () => {
  for (const coarse of [true, false]) {
    const inp = fakeInput();
    const ctx = vm.createContext({
      window: { matchMedia: matchMedia(coarse) },
      document: { getElementById: () => inp },
      updateWordBankPreview: () => {},
    });
    vm.runInContext(extractFn(read('app.js'), 'autoFocus'), ctx);
    vm.runInContext(extractFn(read('js/review.js'), 'wordBankAddToken'), ctx);
    ctx.wordBankAddToken(3);
    assert.equal(inp.value, '3');
    ctx.wordBankAddToken(1);
    assert.equal(inp.value, '3 1');
    assert.equal(inp.focused, coarse ? 0 : 2);
  }
});
