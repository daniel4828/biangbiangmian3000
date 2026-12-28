// #1987: the start of a sentence must not be lost to sleeping headphones, and a
// tap must not cut off the sentence that is playing.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = name => fs.readFileSync(path.join(__dirname, '../static/js', name), 'utf8');

function setup({ userAgent = 'Android', resumes = true } = {}) {
  let now = 0;
  let timers = [];
  const listeners = {};
  const contexts = [];
  class AudioContext {
    constructor() { this.state = 'suspended'; contexts.push(this); }
    createOscillator() { return { frequency: {}, connect: g => g, start() {} }; }
    createGain() { return { gain: {}, connect() {} }; }
    resume() {
      if (!resumes) return new Promise(() => {});
      this.state = 'running';
      return Promise.resolve();
    }
    suspend() { this.state = 'suspended'; return Promise.resolve(); }
  }
  const document = { hidden: false, addEventListener: (name, fn) => { listeners[name] = fn; } };
  const ctx = vm.createContext({
    window: { AudioContext }, navigator: { userAgent }, document, console,
    _currentView: 'review', Date: { now: () => now },
    setTimeout: (fn, ms) => { const t = { fn, at: now + ms }; timers.push(t); return t; },
    clearTimeout: t => { timers = timers.filter(x => x !== t); },
  });
  vm.runInContext(read('audio-awake.js') + '\nthis.awake = audioAwake;', ctx);
  const flush = () => new Promise(done => setImmediate(done));
  const advance = async ms => {
    const end = now + ms;
    for (;;) {
      await flush();
      const next = timers.filter(t => t.at <= end).sort((a, b) => a.at - b.at)[0];
      if (!next) break;
      timers = timers.filter(t => t !== next);
      now = next.at;
      next.fn();
    }
    now = end;
    await flush();
  };
  return { awake: ctx.awake, contexts, document, listeners, advance };
}

test('a cold start waits for the headphones, afterwards sentences start at once', async () => {
  const s = setup();
  let played = false;
  s.awake.ready().then(() => { played = true; });
  await s.advance(1400);
  assert.equal(played, false);
  await s.advance(200);
  assert.equal(played, true);
  assert.equal(s.awake.ready(), null);
});

test('hiding the page, leaving review and a long pause let the output sleep', async () => {
  const s = setup();
  s.awake.start();
  await s.advance(2000);
  s.document.hidden = true;
  s.listeners.visibilitychange();
  assert.equal(s.contexts[0].state, 'suspended');
  s.document.hidden = false;
  s.listeners.visibilitychange();
  await s.advance(2000);
  assert.equal(s.awake.ready(), null);
  await s.advance(3 * 60 * 1000 + 1);
  assert.equal(s.contexts[0].state, 'suspended');
  assert.notEqual(s.awake.ready(), null);
});

test('a blocked AudioContext delays the sentence only briefly', async () => {
  const s = setup({ resumes: false });
  let played = false;
  s.awake.ready().then(() => { played = true; });
  await s.advance(250);
  assert.equal(played, true);
});

test('iOS is left alone', () => {
  const s = setup({ userAgent: 'iPhone' });
  assert.equal(s.awake.ready(), null);
  assert.equal(s.contexts.length, 0);
});

test('a tap does not replace a sentence that is playing or loading', () => {
  const source = read('story-setup.js');
  const start = source.indexOf('function _unlockAudio(');
  const el = { src: 'sentence', paused: false, play() { return null; }, pause() {} };
  const ctx = vm.createContext({
    _SILENT_WAV: 'silent', _audioLoadingUrl: null, _getAudioEl: () => el,
    document: { removeEventListener() {} },
  });
  vm.runInContext(source.slice(start, source.indexOf('\n}', start) + 2), ctx);
  ctx._unlockAudio();
  assert.equal(el.src, 'sentence');
  el.paused = true;
  ctx._audioLoadingUrl = 'sentence';
  ctx._unlockAudio();
  assert.equal(el.src, 'sentence');
  ctx._audioLoadingUrl = null;
  ctx._unlockAudio();
  assert.equal(el.src, 'silent');
});
