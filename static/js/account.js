
// ── Browser state per account (T42, #1748) ──────────────────────────────────
// Device keys stay when the account changes; every other localStorage key and
// all of sessionStorage / Cache Storage belongs to the account that wrote it.
// Loaded before boot.js, which awaits initAccountState() first.
const DEVICE_KEYS = new Set(['theme', 'uiStyle', 'sideMenuCollapsed', 'reviewKeymap',
  'reviewKeymapConjER', 'sectionPeekMobile', 'searchComposerHidden']);
const ACCOUNT_ID_KEY = 'bbm.accountId';

// Removes everything that is not a device key. One failing key must not stop
// the rest (Safari private mode, blocked storage): failures are logged and
// returned, the loop always runs to the end.
async function clearAccountBrowserState() {
  const failed = [];
  let keys = [];
  try {
    for (let i = localStorage.length - 1; i >= 0; i--) keys.push(localStorage.key(i));
  } catch (e) {
    console.error('clearAccountBrowserState: cannot list localStorage', e);
    failed.push('(localStorage)');
  }
  for (const key of keys) {
    if (key === null || DEVICE_KEYS.has(key)) continue;
    try {
      localStorage.removeItem(key);
    } catch (e) {
      console.error('clearAccountBrowserState: cannot remove', key, e);
      failed.push(key);
    }
  }
  try {
    sessionStorage.clear();
  } catch (e) {
    console.error('clearAccountBrowserState: cannot clear sessionStorage', e);
    failed.push('(sessionStorage)');
  }
  if (window.caches) {
    try {
      const names = await window.caches.keys();
      for (const name of names) {
        try {
          await window.caches.delete(name);
        } catch (e) {
          console.error('clearAccountBrowserState: cannot delete cache', name, e);
          failed.push('(cache ' + name + ')');
        }
      }
    } catch (e) {
      console.error('clearAccountBrowserState: cannot list caches', e);
      failed.push('(caches)');
    }
  }
  // #1826: the IndexedDB cache (Words list) belongs to the account too.
  if (typeof localCacheClear === 'function') {
    if (!(await localCacheClear())) failed.push('(indexedDB)');
  }
  return failed;
}

// True if localStorage holds a key that is not a device key (and not the id).
function _hasAccountKeys() {
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key !== null && key !== ACCOUNT_ID_KEY && !DEVICE_KEYS.has(key)) return true;
    }
  } catch (e) {
    console.error('initAccountState: cannot read localStorage', e);
  }
  return false;
}

// Asks the server who is signed in. Single-user mode: nothing to do. A
// different (or unknown) account than the one that wrote the stored state
// wipes it. Several scripts read localStorage while loading, before this
// runs, so after a wipe the page reloads once with clean storage.
async function initAccountState() {
  let me;
  try {
    me = await api('GET', '/api/account');
  } catch (e) {
    // Network failure: boot without account features rather than not at all.
    console.error('initAccountState: /api/account failed', e);
    window.BBM_ACCOUNT = null;
    return;
  }
  if (!me || !me.multi_user) { window.BBM_ACCOUNT = null; return; }
  window.BBM_ACCOUNT = me;
  let stored = null;
  try { stored = localStorage.getItem(ACCOUNT_ID_KEY); } catch (e) {
    console.error('initAccountState: cannot read stored account id', e);
  }
  const id = String(me.id);
  if (stored === id) return;
  const mustClear = stored !== null || _hasAccountKeys();
  if (mustClear) await clearAccountBrowserState();
  try { localStorage.setItem(ACCOUNT_ID_KEY, id); } catch (e) {
    console.error('initAccountState: cannot store account id', e);
    return;
  }
  // Reload only if the id really stuck, otherwise it would loop.
  if (mustClear && localStorage.getItem(ACCOUNT_ID_KEY) === id && typeof location !== 'undefined'
      && typeof location.reload === 'function') {
    location.reload();
    await new Promise(() => {}); // never boot on the stale page
  }
}

async function logout() {
  await clearAccountBrowserState();
  try { localStorage.removeItem(ACCOUNT_ID_KEY); } catch (e) {
    console.error('logout: cannot remove stored account id', e);
  }
  // A real same-origin form POST: passes the CSRF origin check and follows
  // the 303 to /login.
  const form = document.createElement('form');
  form.method = 'post';
  form.action = '/logout';
  document.body.appendChild(form);
  form.submit();
}
