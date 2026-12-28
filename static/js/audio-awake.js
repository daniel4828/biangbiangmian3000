// ── Keep the audio output awake during review ────────────────────────────────
// A few seconds after the last sound the system puts the audio output to sleep.
// Bluetooth headphones then need a second or more to wake up and swallow the
// start of the next sentence. While reviewing, an inaudible tone keeps the
// output running; the first sentence after a cold start waits for it.
const AUDIO_WAKE_MS = 1500;               // time headphones get to wake up
const AUDIO_IDLE_MS = 3 * 60 * 1000;      // no sentence for this long: let it sleep
const AUDIO_RESUME_TIMEOUT_MS = 200;      // autoplay-blocked contexts never resume

const audioAwake = (() => {
  // iOS: a running AudioContext would keep other apps' music paused (see
  // _setAudioSessionType), so it is left alone there. iPads report "MacIntel".
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent)
    || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const Ctx = ios ? null : (window.AudioContext || window.webkitAudioContext);
  let ctx = null;
  let awakeSince = null;   // null = the output may be asleep
  let starting = null;
  let run = 0;             // bumped by stop() so a late resume() is ignored
  let idleTimer = 0;

  function open() {
    ctx = new Ctx();
    const tone = ctx.createOscillator();
    const gain = ctx.createGain();
    // Not exactly zero: Chromium stops the output when it only gets zeros.
    tone.frequency.value = 20;
    gain.gain.value = 0.0001;
    tone.connect(gain).connect(ctx.destination);
    tone.start();
  }

  function start() {
    if (!Ctx) return Promise.resolve();
    clearTimeout(idleTimer);
    idleTimer = setTimeout(stop, AUDIO_IDLE_MS);
    if (awakeSince !== null && ctx.state === 'running') return Promise.resolve();
    if (starting) return starting;
    awakeSince = null;
    const mine = run;
    try {
      if (!ctx) open();
      const resumed = ctx.resume().then(() => {
        if (mine === run && awakeSince === null) awakeSince = Date.now();
      });
      const giveUp = new Promise(done => setTimeout(done, AUDIO_RESUME_TIMEOUT_MS));
      starting = Promise.race([resumed, giveUp])
        .catch(e => console.debug('audio output not kept awake', e))
        .then(() => { if (mine === run) starting = null; });
      return starting;
    } catch (e) {
      console.debug('audio output not kept awake', e);
      return Promise.resolve();
    }
  }

  function stop() {
    clearTimeout(idleTimer);
    run++;
    starting = null;
    awakeSince = null;
    if (ctx) ctx.suspend().catch(e => console.debug('audio output not released', e));
  }

  const remaining = () =>
    awakeSince === null ? 0 : Math.max(0, awakeSince + AUDIO_WAKE_MS - Date.now());

  // null = play right away (keeps the user gesture); otherwise a promise that
  // resolves when the headphones have had time to wake up.
  function ready() {
    if (!Ctx) return null;
    const started = start();
    if (awakeSince !== null && remaining() === 0) return null;
    return started.then(() => new Promise(done => setTimeout(done, remaining())));
  }

  return { start, stop, ready };
})();

document.addEventListener('visibilitychange', () => {
  if (document.hidden) audioAwake.stop();
  else if (_currentView === 'review') audioAwake.start();
});
