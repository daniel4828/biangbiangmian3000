// #1866: --kb-offset is only set while a text field has focus and is plausible
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

function setup() {
  const props = {};
  const document = {
    activeElement: null,
    documentElement: {style: {setProperty: (n, v) => { props[n] = v; }}},
    getElementById: () => null,
  };
  const window = {innerHeight: 858, visualViewport: {height: 500, offsetTop: 0}};
  const c = {window, document};
  vm.createContext(c);
  const src = require('./frontend_source.cjs').appSource();
  const isTextField = src.slice(src.indexOf('function _shellIsTextField'), src.indexOf('// Keyboard open = a text field'));
  const layout = src.slice(src.indexOf('// #1866: height of the on-screen keyboard'), src.indexOf('function _headerSearchInput'));
  vm.runInContext(isTextField + '\n' + layout, c);
  const run = () => { c._hsLayout(); return props['--kb-offset']; };
  return {document, window, run};
}

const textInput = {tagName: 'INPUT', type: 'text'};

test('no focused field: offset stays 0', () => {
  const {run} = setup();
  assert.equal(run(), '0px');
});

test('focused text input: offset is the keyboard height', () => {
  const {document, run} = setup();
  document.activeElement = textInput;
  assert.equal(run(), '358px');
});

test('bogus viewport height 0 is ignored', () => {
  const {document, window, run} = setup();
  document.activeElement = textInput;
  window.visualViewport.height = 0;
  assert.equal(run(), '0px');
});

test('a range input opens no keyboard', () => {
  const {document, run} = setup();
  document.activeElement = {tagName: 'INPUT', type: 'range'};
  assert.equal(run(), '0px');
});

test('offset returns to 0 once focus is lost', () => {
  const {document, run} = setup();
  document.activeElement = textInput;
  assert.equal(run(), '358px');
  document.activeElement = null;
  assert.equal(run(), '0px');
});
