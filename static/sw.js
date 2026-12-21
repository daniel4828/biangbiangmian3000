// Service worker (#1826): speeds up repeat visits by caching only content that
// can never be wrong.
//   - /static/...?v=<hash>  : the hash is the file's content, so cache-first is exact.
//   - /api/tts-file         : content-addressed mp3 (same text+lang = same audio).
// Everything else (HTML, other /api/*, /login) goes straight to the network, so
// a deploy is picked up at once and the review queue / ratings are never stale.
// Only ok, status-200, non-redirected responses are ever stored: a 401 / 303
// login redirect, 404, 429 or 503 can therefore never be served from the cache.
const STATIC_CACHE = 'bbm-static-v1';
const AUDIO_CACHE = 'bbm-audio-v1';
const AUDIO_MAX = 3000;

self.addEventListener('install', () => { self.skipWaiting(); });

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names
      .filter(n => n.startsWith('bbm-') && n !== STATIC_CACHE && n !== AUDIO_CACHE)
      .map(n => caches.delete(n)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/static/') && url.searchParams.has('v')) {
    event.respondWith(staticCacheFirst(req, url));
  } else if (url.pathname === '/api/tts-file') {
    event.respondWith(audioCacheFirst(event, req, url));
  }
});

function storable(res) {
  return res.ok && res.status === 200 && !res.redirected;
}

async function staticCacheFirst(req, url) {
  const cache = await caches.open(STATIC_CACHE);
  const hit = await cache.match(req.url);
  if (hit) return hit;
  const res = await fetch(req);
  if (storable(res) && res.type === 'basic') {
    await cache.put(req.url, res.clone());
    // Drop older hashes of the same file.
    for (const key of await cache.keys()) {
      const k = new URL(key.url);
      if (k.pathname === url.pathname && key.url !== req.url) await cache.delete(key);
    }
  }
  return res;
}

async function trimAudio(cache) {
  const keys = await cache.keys();   // insertion order: oldest first
  for (let i = 0; i < keys.length - AUDIO_MAX; i++) await cache.delete(keys[i]);
}

// Answers a Range request from a full body (Safari/iOS media elements need 206).
async function rangeResponse(rangeHeader, full) {
  const buf = await full.arrayBuffer();
  const size = buf.byteLength;
  const m = /^bytes=(\d*)-(\d*)$/.exec(rangeHeader.trim());
  let start, end;
  if (m && (m[1] !== '' || m[2] !== '')) {
    if (m[1] === '') {                       // suffix range: last N bytes
      const n = parseInt(m[2], 10);
      start = Math.max(0, size - n);
      end = size - 1;
    } else {
      start = parseInt(m[1], 10);
      end = m[2] === '' ? size - 1 : Math.min(parseInt(m[2], 10), size - 1);
    }
  }
  if (start === undefined || start >= size || start > end) {
    return new Response(null, { status: 416, headers: { 'Content-Range': `bytes */${size}` } });
  }
  const body = buf.slice(start, end + 1);
  return new Response(body, {
    status: 206,
    headers: {
      'Content-Type': 'audio/mpeg',
      'Content-Range': `bytes ${start}-${end}/${size}`,
      'Content-Length': String(body.byteLength),
      'Accept-Ranges': 'bytes',
      'Cache-Control': 'private, max-age=31536000, immutable',
    },
  });
}

async function audioCacheFirst(event, req, url) {
  const range = req.headers.get('Range');
  const cache = await caches.open(AUDIO_CACHE);
  // Key by URL only: the Range header must not split the entry.
  let res = await cache.match(url.href);
  if (!res) {
    // No Range on the fetch: we cache the whole file, then slice it ourselves.
    const net = await fetch(url.href, { credentials: 'same-origin' });
    const isAudio = (net.headers.get('Content-Type') || '').startsWith('audio/');
    if (!(storable(net) && isAudio)) {
      // Not cacheable (404/429/503, redirect, wrong type): pass through as is.
      // A Range request for an error body still gets the plain error response.
      return net;
    }
    await cache.put(url.href, net.clone());
    event.waitUntil(trimAudio(cache));
    res = net;
  }
  if (range) return rangeResponse(range, res);
  return res;
}
