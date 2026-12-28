// #1809: listening audio loading bar
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

function setup() {
  const classes = new Set();
  const el = {classList: {toggle: (n, on) => { if (on) classes.add(n); else classes.delete(n); }}};
  const audio = {src: '', plays: 0, pause() {}, play() { this.plays++; return Promise.resolve(); }};
  const c = {document: {getElementById: id => id === 'review-card' ? el : null}, audio};
  vm.createContext(c);
  vm.runInContext(`
    var _sharedAudio = audio, _playSeq = 0, _listenCount = 0, _reviewTtsRate = 1;
    var _sentenceAudioUrl = () => '/tts/u';
    var _updateListenCounters = () => {};
    var _getAudioEl = () => _sharedAudio;
    var audioAwake = { ready: () => null };
  `, c);
  const src = require('./frontend_source.cjs').appSource();
  const stop = src.slice(src.indexOf('function _stopSharedPlayback'), src.indexOf('// Unlock the shared element'));
  const play = src.slice(src.indexOf('// #1809: 听力音频还没开始播放时'), src.indexOf('// ── Regenerate story'))
    .replace('let _audioLoadingUrl', 'var _audioLoadingUrl');
  vm.runInContext(stop + '\n' + play, c);
  return {c, classes, audio};
}

test('_setAudioLoading toggles the card class', () => {
  const {c, classes} = setup();
  c._setAudioLoading(true, 'u');
  assert.ok(classes.has('audio-loading'));
  c._setAudioLoading(false);
  assert.ok(!classes.has('audio-loading'));
});

test('second tap while loading does not restart; onplaying clears', () => {
  const {c, classes, audio} = setup();
  c.playSentence();
  assert.ok(classes.has('audio-loading'));
  assert.equal(audio.plays, 1);
  assert.equal(vm.runInContext('_listenCount', c), 1);
  c.playSentence();
  assert.equal(audio.plays, 1);
  assert.equal(vm.runInContext('_listenCount', c), 1);
  audio.onplaying();
  assert.ok(!classes.has('audio-loading'));
});
