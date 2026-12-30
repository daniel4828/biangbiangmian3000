const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('a failed sentence lookup can retry and successful results are reused', async () => {
  let calls = 0;
  const ctx = vm.createContext({ api: async () => {
    if (++calls === 1) throw Error('offline');
    return { words: [{ word: 'más' }] };
  } });
  vm.runInContext(fs.readFileSync('static/js/word-tools.js', 'utf8'), ctx);
  const lookup = () => ctx._fetchAllWords('más', 'es');
  assert.equal((await lookup()).length, 0);
  assert.equal((await lookup())[0].word, 'más');
  await lookup();
  assert.equal(calls, 2);
});

test('a tap on the last letter resolves the accented word and leaves selections alone', () => {
  const node = { nodeType: 3, data: '¿Árbol?' };
  const selection = { isCollapsed: true };
  const ctx = vm.createContext({
    Node: { TEXT_NODE: 3 },
    window: { getSelection: () => selection },
    document: {
      caretPositionFromPoint: () => ({ offsetNode: node, offset: 6 }),
      createRange: () => ({ setStart() {}, setEnd() {},
        getClientRects: () => [{ left: 1, right: 6, top: 0, bottom: 1 }] }),
    },
  });
  vm.runInContext(fs.readFileSync('static/shared.js', 'utf8'), ctx);
  const words = [];
  ctx.showWordTranslation = word => words.push(word);
  let tap;
  ctx.bindWordTranslation({ contains: n => n === node,
    addEventListener: (_, fn) => { tap = fn; } }, () => 'es');
  const event = { clientX: 5.9, clientY: 1, target: { closest: () => null }, stopPropagation() {} };
  tap(event);
  tap({ ...event, clientX: 7 });
  selection.isCollapsed = false;
  tap(event);
  assert.deepEqual(words, ['Árbol']);
});
