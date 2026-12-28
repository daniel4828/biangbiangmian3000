const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// An open page reloads itself after a deploy, only at a safe moment.
const STATIC = path.join(__dirname, '../static');
const read = f => fs.readFileSync(path.join(STATIC, f), 'utf8');
const MIN = 60 * 1000;
const flush = () => new Promise(setImmediate);

function load({ whenHidden = false } = {}) {
  const env = {
    now: 1000000, version: 'bbbb', appReady: '1', redirected: false, ready: true,
    reloads: 0, saved: 0, longAway: [], fetches: 0,
  };
  const listeners = {};
  const store = new Map();
  let tick;
  env.document = {
    hidden: false,
    querySelector: () => ({ content: 'aaaa' }),
    addEventListener: (type, fn) => { (listeners[type] ||= []).push(fn); },
  };
  env.window = {
    autoUpdatePage: {
      whenHidden,
      ready: longAway => { env.longAway.push(longAway); return env.ready; },
      beforeReload: () => { env.saved++; },
    },
  };
  const ctx = vm.createContext({
    window: env.window,
    document: env.document,
    console,
    Date: { now: () => env.now },
    location: { pathname: '/', reload: () => { env.reloads++; } },
    sessionStorage: {
      getItem: k => store.get(k) ?? null,
      setItem: (k, v) => store.set(k, v),
    },
    setInterval: fn => { tick = fn; },
    fetch: async () => {
      env.fetches++;
      return {
        ok: true,
        redirected: env.redirected,
        headers: { get: () => env.appReady },
        text: async () => `<head><meta name="app-version" content="${env.version}"></head>`,
      };
    },
  });
  vm.runInContext(read('auto-update.js'), ctx);
  const emit = type => (listeners[type] || []).forEach(fn => fn());
  env.input = () => emit('pointerdown');
  env.hide = async () => { env.document.hidden = true; emit('visibilitychange'); await flush(); };
  env.wake = async (away = MIN) => {
    env.document.hidden = true;
    emit('visibilitychange');
    env.now += away;
    env.document.hidden = false;
    emit('visibilitychange');
    await flush();
  };
  env.tick = async ms => { env.now += ms; tick(); await flush(); };
  return env;
}

test('reloads on wake when there is a new version', async () => {
  const env = load();
  await env.wake();
  assert.equal(env.reloads, 1);
  assert.equal(env.saved, 1);
});

test('no reload when it is not safe or not usable', async () => {
  for (const change of [{ version: 'aaaa' }, { appReady: '0' }, { redirected: true }, { ready: false }]) {
    const env = load();
    Object.assign(env, change);
    await env.wake();
    assert.equal(env.reloads, 0, JSON.stringify(change));
  }
});

test('input after waking means waiting until idle again', async () => {
  const env = load();
  env.ready = false;
  await env.wake();
  env.ready = true;
  env.now += 1000;
  env.input();
  await env.tick(5000);
  assert.equal(env.reloads, 0);
  await env.tick(5000);
  assert.equal(env.reloads, 1);
});

test('checks periodically and only reloads an idle page', async () => {
  const env = load();
  await env.tick(5 * MIN - 1000);
  assert.equal(env.fetches, 0);
  env.input();
  await env.tick(1000);
  assert.equal(env.fetches, 1);
  assert.equal(env.reloads, 0);
  await env.tick(10000);
  assert.equal(env.reloads, 1);
});

test('a pending update is loaded by autoUpdateNow', async () => {
  const env = load();
  env.ready = false;
  await env.wake();
  env.input();
  env.ready = true;
  env.now += 100;
  env.window.autoUpdateNow();
  await flush();
  assert.equal(env.reloads, 1);
});

test('does not reload twice for the same version', async () => {
  const env = load();
  await env.wake();
  await env.wake();
  assert.equal(env.reloads, 1);
});

test('a whenHidden page reloads only while hidden', async () => {
  const env = load({ whenHidden: true });
  await env.tick(6 * MIN);  // visible: not even a check
  assert.equal(env.fetches, 0);
  await env.hide();
  assert.equal(env.reloads, 1);
  env.document.hidden = false;
  env.version = 'cccc';
  await env.tick(6 * MIN);  // visible
  assert.equal(env.reloads, 1);
  await env.hide();
  assert.equal(env.reloads, 2);
});

test('longAway only after 10 minutes away', async () => {
  for (const [away, want] of [[10 * MIN - 1, false], [10 * MIN, true]]) {
    const env = load();
    await env.wake(away);
    assert.deepEqual(env.longAway, [want]);
  }
});

function readyContext(overrides = {}) {
  const src = read('js/boot.js');
  const start = src.indexOf('function _autoUpdateReady(');
  assert.ok(start >= 0, '_autoUpdateReady not found');
  const fn = src.slice(start, src.indexOf('\n}\n', start) + 2);
  const page = { fields: [], hit: null };
  const ctx = vm.createContext({
    _pendingOp: null, _bgRating: null, _rateInFlight: null, _tasksCount: 0,
    _sharedAudio: null, _currentView: 'decks',
    window: { innerWidth: 400, innerHeight: 800 },
    document: {
      body: {}, documentElement: {},
      querySelectorAll: () => page.fields,
      elementFromPoint: () => page.hit,
    },
    ...overrides,
  });
  vm.runInContext(fn, ctx);
  return { ctx, page };
}

test('_autoUpdateReady: deck list yes, review only after a long break, else no', () => {
  for (const [view, longAway, want] of [
    ['decks', false, true], ['review', false, false], ['review', true, true], ['browse', true, false],
  ]) {
    const { ctx } = readyContext({ _currentView: view });
    assert.equal(ctx._autoUpdateReady(longAway), want, `${view} ${longAway}`);
  }
});

test('_autoUpdateReady: unsaved rating, typed text or an overlay block the reload', () => {
  for (const busy of [{ _pendingOp: {} }, { _rateInFlight: 0 }, { _tasksCount: 1 }, { _sharedAudio: { paused: false } }]) {
    assert.equal(readyContext(busy).ctx._autoUpdateReady(false), false, JSON.stringify(busy));
  }
  const typed = readyContext();
  typed.page.fields = [{ tagName: 'TEXTAREA', offsetParent: {}, value: 'abc', defaultValue: '' }];
  assert.equal(typed.ctx._autoUpdateReady(false), false);
  const covered = readyContext();
  covered.page.hit = { closest: () => null };
  assert.equal(covered.ctx._autoUpdateReady(false), false);
  covered.page.hit = { closest: () => ({}) };
  assert.equal(covered.ctx._autoUpdateReady(false), true);
});
