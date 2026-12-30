// #1700: review TTS speed default is stored per language
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
function setup(saved = {}) {
  const c = {localStorage: {getItem: k => saved[k] ?? null, setItem: (k, v) => saved[k] = String(v)},
    currentCardLang: () => 'zh', document: {getElementById: () => null},
    _sharedAudio: null};
  c.uiText = text => text;
  vm.createContext(c);
  vm.runInContext('var RATE_MIN = 0.5, RATE_MAX = 2;', c);
  const src = require('./frontend_source.cjs').appSource();
  const body = src.slice(src.indexOf('let _reviewTtsRate = '), src.indexOf('function _updateListenCounters'))
    .replace('let _reviewTtsRate', 'var _reviewTtsRate').replace('const REVIEW_RATE_STEP', 'var REVIEW_RATE_STEP');
  vm.runInContext(body + '\nvar __reset = ' + src.slice(src.indexOf('function _resetReviewTtsRate'), src.indexOf('// TTS URL for')), c);
  return c;
}
test('saving writes only the card language key', () => {
  const saved = {}; const c = setup(saved);
  c.setReviewTtsRate(0.8); c.saveReviewTtsRateDefault();
  assert.equal(saved['reviewTtsRate:zh'], '0.8');
  assert.equal(saved['reviewTtsRate'], undefined);
  c.currentCardLang = () => 'es';
  assert.equal(c._reviewTtsRateDefault(), 1);
  c.__reset(); assert.equal(c._reviewTtsRate, 1);
  c.currentCardLang = () => 'zh';
  c.__reset(); assert.equal(c._reviewTtsRate, 0.8);
});
test('legacy shared key is the fallback', () => {
  const c = setup({reviewTtsRate: '1.2', 'reviewTtsRate:es': '1.5'});
  assert.equal(c._reviewTtsRateDefault('zh'), 1.2);
  assert.equal(c._reviewTtsRateDefault('es'), 1.5);
});
test('floating speed follows playback and restores the pinned value on the next card', () => {
  const c = setup();
  const elements = {
    'dock-rate-slider': {}, 'dock-rate-value': {},
    'dock-rate-pin': {classList: {toggle() {}}, setAttribute() {}},
  };
  c.document.getElementById = id => elements[id];
  c.uiIcon = name => name;
  c._sharedAudio = {};
  c.onReviewRateSlider('0.5');
  assert.equal(c._sharedAudio.playbackRate, 0.5);
  c.saveReviewTtsRateDefault();
  c.onReviewRateSlider('2');
  assert.equal(elements['dock-rate-value'].textContent, '2×');
  c.__reset();
  assert.equal(elements['dock-rate-slider'].value, 0.5);
  assert.equal(elements['dock-rate-pin'].innerHTML, 'pin-fill');
});
