// Reload an open page after a deploy, but only at a safe moment (#1984).
// Page contract: window.autoUpdatePage =
//   { whenHidden?: bool, ready(longAway) -> bool, beforeReload?() }
// The version is the <meta name="app-version"> added by static_assets.py.
(() => {
  const page = window.autoUpdatePage;
  const meta = document.querySelector('meta[name="app-version"]');
  if (!page || !meta) return;
  const own = meta.content;

  const CHECK_MS = 5 * 60 * 1000;
  const IDLE_MS = 10 * 1000;
  const TICK_MS = 5 * 1000;
  const LONG_AWAY_MS = 10 * 60 * 1000;
  const WAKE_FRESH_MS = 15 * 1000;
  const TRIED_KEY = 'autoUpdateTried';

  let lastInput = Date.now();
  let lastCheck = Date.now();
  let hiddenAt = null;
  let wakeAt = 0;
  let wakeAway = 0;      // how long the page was hidden before the last wake
  let pending = false;   // a newer version is waiting for a safe moment
  let running = false;

  for (const type of ['pointerdown', 'keydown', 'input', 'wheel', 'touchmove']) {
    document.addEventListener(type, () => { lastInput = Date.now(); }, { capture: true, passive: true });
  }

  // The version the server offers now; null = not usable (offline, login
  // redirect, or a deploy that has not restarted the server yet).
  async function latest() {
    try {
      const res = await fetch(location.pathname, { cache: 'no-cache', credentials: 'same-origin' });
      if (!res.ok || res.redirected || res.headers.get('X-App-Ready') !== '1') return null;
      const m = /<meta name="app-version" content="([0-9a-f]+)">/.exec(await res.text());
      return m ? m[1] : null;
    } catch (e) {
      console.warn('update check failed', e);
      return null;
    }
  }

  function canReload() {
    if (page.whenHidden) return document.hidden && page.ready(false);
    if (document.hidden) return false;
    const now = Date.now();
    const fresh = wakeAt > lastInput;  // woke up and nothing was touched yet
    if (!fresh && now - lastInput < IDLE_MS) return false;
    return page.ready(fresh && wakeAway >= LONG_AWAY_MS && now - wakeAt < WAKE_FRESH_MS);
  }

  function tried() {
    try { return sessionStorage.getItem(TRIED_KEY); } catch (e) { return null; }
  }

  // Always fetches right before reloading: the server might just be restarting.
  async function run() {
    if (running) return;
    running = true;
    lastCheck = Date.now();
    try {
      const v = await latest();
      if (v === null) return;
      pending = v !== own && v !== tried();
      if (!pending || !canReload()) return;
      try {
        sessionStorage.setItem(TRIED_KEY, v);
      } catch (e) {
        console.warn('not reloading: no loop protection without sessionStorage', e);
        return;
      }
      page.beforeReload?.();
      location.reload();
    } finally {
      running = false;
    }
  }

  setInterval(() => {
    if (document.hidden !== !!page.whenHidden) return;
    if (pending ? canReload() : Date.now() - lastCheck >= CHECK_MS) run();
  }, TICK_MS);

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      hiddenAt = Date.now();
      if (page.whenHidden) run();
      return;
    }
    wakeAt = Date.now();
    wakeAway = hiddenAt === null ? 0 : wakeAt - hiddenAt;
    if (!page.whenHidden) run();
  });

  // Called when the user arrives at a natural break (the deck list).
  window.autoUpdateNow = () => {
    if (!pending) return;
    wakeAt = Date.now();
    wakeAway = 0;
    run();
  };
})();
