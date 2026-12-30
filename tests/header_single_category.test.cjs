// Header of a single-category review session: its symbol and numbers only (#1874)
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

const source = require('./frontend_source.cjs').appSource();

function extractFn(name) {
  const start = source.indexOf(`function ${name}(`);
  assert.ok(start >= 0, `${name} not found`);
  return source.slice(start, source.indexOf('\n}\n', start) + 2);
}

function render(cat, single) {
  const attrs = {};
  const el = {
    style: {display: 'none'}, textContent: '', title: '',
    setAttribute: (k, v) => { attrs[k] = v; },
  };
  const context = {document: {getElementById: id => (id === 'cnt-session-cat' ? el : null)}};
  context.uiText = text => text;
  vm.createContext(context);
  vm.runInContext(extractFn('_renderSessionCat'), context);
  context._renderSessionCat(cat, single);
  return {el, attrs};
}

test('single-category session shows the category symbol', () => {
  for (const [cat, zh, en] of [['reading', '读', 'Reading'], ['listening', '听', 'Listening'], ['creating', '创', 'Creating']]) {
    const {el, attrs} = render(cat, true);
    assert.equal(el.style.display, '');
    assert.equal(el.textContent, zh);
    assert.equal(el.title, en);
    assert.equal(attrs['aria-label'], en);
  }
});

test('mixed session hides the symbol', () => {
  assert.equal(render('listening', false).el.style.display, 'none');
});

test('a missing element is not an error', () => {
  const context = {document: {getElementById: () => null}};
  context.uiText = text => text;
  vm.createContext(context);
  vm.runInContext(extractFn('_renderSessionCat'), context);
  context._renderSessionCat('creating', true);
});

test('loadCard shows the per-category tiles only in mixed sessions', () => {
  const body = extractFn('loadCard');
  assert.match(body, /const singleCat = !rootDeckId && !unfinishedMode;/);
  assert.match(body, /_renderSessionCat\(c\?\.category, singleCat\)/);
  assert.match(body, /if \(!singleCat && counts\.by_cat && byCatEl\)/);
  assert.doesNotMatch(body, /counts\.total/);
});
