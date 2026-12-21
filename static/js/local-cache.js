
// ── IndexedDB key/value cache (#1826) ───────────────────────────────────────
// For payloads too big for localStorage (Words list). Every function is async
// and never throws: on any failure it warns and resolves null / false, so a
// broken or unavailable IndexedDB only costs speed, never correctness.
const _LC_DB = 'bbm-cache';
const _LC_STORE = 'kv';
let _lcDbPromise = null;

function _lcOpen() {
  if (_lcDbPromise) return _lcDbPromise;
  _lcDbPromise = new Promise((resolve, reject) => {
    if (typeof indexedDB === 'undefined' || !indexedDB) { reject(new Error('indexedDB unavailable')); return; }
    const req = indexedDB.open(_LC_DB, 1);
    req.onupgradeneeded = () => {
      if (!req.result.objectStoreNames.contains(_LC_STORE)) req.result.createObjectStore(_LC_STORE);
    };
    req.onsuccess = () => {
      const db = req.result;
      // Another tab upgrades/deletes the database: let go of our connection.
      db.onversionchange = () => { db.close(); _lcDbPromise = null; };
      resolve(db);
    };
    req.onerror = () => reject(req.error || new Error('indexedDB open failed'));
    req.onblocked = () => reject(new Error('indexedDB open blocked'));
  }).catch(e => { _lcDbPromise = null; throw e; });
  return _lcDbPromise;
}

async function localCacheGet(key) {
  try {
    const db = await _lcOpen();
    return await new Promise((resolve, reject) => {
      const req = db.transaction(_LC_STORE, 'readonly').objectStore(_LC_STORE).get(key);
      req.onsuccess = () => resolve(req.result === undefined ? null : req.result);
      req.onerror = () => reject(req.error);
    });
  } catch (e) {
    console.warn('localCacheGet failed', key, e);
    return null;
  }
}

async function localCacheSet(key, value) {
  try {
    const db = await _lcOpen();
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(_LC_STORE, 'readwrite');
      tx.objectStore(_LC_STORE).put(value, key);
      tx.oncomplete = () => resolve(true);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error || new Error('transaction aborted'));
    });
  } catch (e) {
    console.warn('localCacheSet failed', key, e);
    return false;
  }
}

// Deletes the whole database (account change / logout). Resolves true when it
// is gone (or never existed), false on error or when another connection blocks.
async function localCacheClear() {
  try {
    if (typeof indexedDB === 'undefined' || !indexedDB) return true;   // nothing stored
    if (_lcDbPromise) {
      const pending = _lcDbPromise;
      _lcDbPromise = null;
      try { (await pending).close(); } catch (e) { /* open had failed: nothing to close */ }
    }
    return await new Promise(resolve => {
      const req = indexedDB.deleteDatabase(_LC_DB);
      req.onsuccess = () => resolve(true);
      req.onerror = () => { console.warn('localCacheClear failed', req.error); resolve(false); };
      req.onblocked = () => { console.warn('localCacheClear blocked by another tab'); resolve(false); };
    });
  } catch (e) {
    console.warn('localCacheClear failed', e);
    return false;
  }
}
