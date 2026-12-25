// Shared motion helpers (#1951). Classic script, loaded right after app.js;
// tokens and keyframes live in ../motion.css. Every helper lands directly in the
// final state when animation is unavailable (no el.animate) or reduced.

function motionReduced() {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

const _MOTION_FALLBACK = {
  '--dur-exit': 160, '--dur-pop': 180, '--dur-tab': 220, '--dur-layout': 280,
};
const _motionMsCache = {};

// Duration token from :root in milliseconds.
function motionMs(name) {
  if (name in _motionMsCache) return _motionMsCache[name];
  let ms = NaN;
  if (typeof document !== 'undefined' && document.documentElement && typeof getComputedStyle === 'function') {
    const raw = String(getComputedStyle(document.documentElement).getPropertyValue?.(name) || '').trim();
    ms = parseFloat(raw) * (raw.endsWith('ms') ? 1 : 1000);
  }
  if (!Number.isFinite(ms)) return _MOTION_FALLBACK[name] ?? 200;
  _motionMsCache[name] = ms;
  return ms;
}

function _motionEasing(name, fallback) {
  if (typeof getComputedStyle !== 'function' || typeof document === 'undefined' || !document.documentElement) return fallback;
  return String(getComputedStyle(document.documentElement).getPropertyValue?.(name) || '').trim() || fallback;
}

// ── Rolling numbers ──────────────────────────────────────────────────────────
// textContent equals the new value at once; the old digits are CSS-only
// (data-old on ::after). Only digits that change are wrapped.
function rollNumber(el, value, animate = true) {
  if (!el) return;
  const next = String(value);
  const prev = el.textContent;
  if (next === prev) return;
  const id = el._rollId = (el._rollId || 0) + 1;
  if (!animate || !el.animate || motionReduced() || !/^\d+$/.test(prev) || !/^\d+$/.test(next)
      || !el.getClientRects?.().length) {
    el.textContent = next;
    return;
  }
  const dir = Number(next) > Number(prev) ? 'roll-up' : 'roll-down';
  const offset = next.length - prev.length;   // digits are compared right-aligned
  el.textContent = '';
  let plain = '';
  let last = null;
  const flush = () => {
    if (plain) el.appendChild(document.createTextNode(plain));
    plain = '';
  };
  for (let i = 0; i < next.length; i++) {
    const old = i >= offset ? (prev[i - offset] ?? '') : '';
    if (old === next[i]) { plain += next[i]; continue; }
    flush();
    const wrap = document.createElement('span');
    wrap.className = `roll ${dir}`;
    last = document.createElement('span');
    last.className = 'roll-new';
    last.setAttribute('data-old', old);
    last.textContent = next[i];
    wrap.appendChild(last);
    el.appendChild(wrap);
  }
  flush();
  // Back to plain text, unless a newer roll or another writer took over.
  const done = () => { if (el._rollId === id && el.textContent === next) el.textContent = next; };
  last?.addEventListener('animationend', done);
  setTimeout(done, 400);
}

// ── Leaving floating layers ──────────────────────────────────────────────────
// Fades a runtime-created layer out and removes it. Ids are dropped first, so
// the same layer can be opened again right away.
function motionRemove(el) {
  if (!el) return;
  if (!el.animate || motionReduced() || !el.isConnected) { el.remove(); return; }
  if (el.classList.contains('is-leaving')) return;
  const active = typeof document !== 'undefined' ? document.activeElement : null;
  if (active && el.contains?.(active)) active.blur?.();
  el.classList.add('is-leaving');
  el.inert = true;
  el.removeAttribute('id');
  el.querySelectorAll('[id]').forEach(n => n.removeAttribute('id'));
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    el.remove();
  };
  el.addEventListener('animationend', e => { if (e.target === el) finish(); });
  setTimeout(finish, motionMs('--dur-exit') + 80);
}

// transform-origin of a menu = the centre of what opened it (element, {x, y} or
// a mouse event), clamped to the menu's box.
function motionOrigin(menu, anchor) {
  if (!menu?.getBoundingClientRect || !anchor) return;
  menu.style.transformOrigin = '50% 50%';   // the centre stays put whatever the scale
  const r = menu.getBoundingClientRect();
  const w = menu.offsetWidth, h = menu.offsetHeight;
  const a = anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : null;
  const ax = a ? a.left + a.width / 2 : (anchor.x ?? anchor.clientX);
  const ay = a ? a.top + a.height / 2 : (anchor.y ?? anchor.clientY);
  const x = Math.max(0, Math.min(w, ax - (r.left + r.width / 2 - w / 2)));
  const y = Math.max(0, Math.min(h, ay - (r.top + r.height / 2 - h / 2)));
  if (Number.isFinite(x) && Number.isFinite(y)) menu.style.transformOrigin = `${x}px ${y}px`;
}

// Whether a dialog counts as open. A closing one still has a computed display
// (CSS keeps it for the exit transition), so the inline state decides first.
function dialogIsOpen(el) {
  if (!el || el.style.display === 'none' || el.classList.contains('is-leaving')) return false;
  if (el.id === 'modal-overlay' && !el.classList.contains('open')) return false;
  return getComputedStyle(el).display !== 'none';
}

// ── Sliding thumb of segmented controls ──────────────────────────────────────
// The controls are redrawn on every switch, so the last position lives here.
const _tabThumbs = new Map();   // key -> { rect, from, anim, index }

function motionTabs(container, key) {
  if (!container?.querySelector) return;
  const btn = container.querySelector('.hcal-seg-btn.active, .arch-tab-on');
  if (!btn) return;
  container.querySelector('.tab-thumb')?.remove();
  container.classList.add('has-thumb');   // before measuring: makes it the offsetParent
  if (!btn.offsetWidth) { container.classList.remove('has-thumb'); return; }
  const rect = { left: btn.offsetLeft, top: btn.offsetTop, width: btn.offsetWidth, height: btn.offsetHeight };
  const thumb = document.createElement('span');
  thumb.className = 'tab-thumb';
  thumb.setAttribute('aria-hidden', 'true');
  thumb.style.left = `${rect.left / container.clientWidth * 100}%`;
  thumb.style.width = `${rect.width / container.clientWidth * 100}%`;
  thumb.style.top = `${rect.top}px`;
  thumb.style.height = `${rect.height}px`;
  thumb.style.transformOrigin = '0 0';
  container.insertBefore(thumb, container.firstChild);

  const buttons = Array.from(container.querySelectorAll('.hcal-seg-btn, .arch-tab'));
  const prev = _tabThumbs.get(key);
  const state = { rect, from: rect, anim: null, index: buttons.indexOf(btn) };
  _tabThumbs.set(key, state);
  if (!prev || !thumb.animate || motionReduced()) return;

  // Start where the thumb is visible now, even if the last slide was cut short.
  let from = prev.rect;
  const p = prev.anim?.effect?.getComputedTiming().progress;
  if (p != null) {
    from = {};
    for (const k of ['left', 'top', 'width', 'height']) from[k] = prev.from[k] + (prev.rect[k] - prev.from[k]) * p;
  }
  if (['left', 'top', 'width', 'height'].every(k => Math.abs(from[k] - rect[k]) < .5)) return;
  const timing = { duration: motionMs('--dur-tab'), easing: _motionEasing('--ease-in-out', 'ease-in-out') };
  state.from = from;
  state.anim = thumb.animate([
    { transform: `translate(${from.left - rect.left}px, ${from.top - rect.top}px) scale(${from.width / rect.width}, ${from.height / rect.height})` },
    { transform: 'none' },
  ], timing);
  // The redrawn buttons are new elements: fade their text colours by hand.
  const old = buttons[prev.index];
  if (old && old !== btn) {
    const on = getComputedStyle(btn).color, off = getComputedStyle(old).color;
    btn.animate([{ color: off }, { color: on }], timing);
    old.animate([{ color: on }, { color: off }], timing);
  }
}

// ── Collapsing a deleted row ─────────────────────────────────────────────────
// Resolves when the row has gone; the caller then removes or redraws it.
function collapseRow(el) {
  if (!el || !el.animate || motionReduced()) return Promise.resolve();
  el.inert = true;
  const exit = motionMs('--dur-exit'), layout = motionMs('--dur-layout'), delay = 80;
  const cs = getComputedStyle(el);
  const fade = el.animate(
    [{ opacity: cs.opacity, translate: '0px' }, { opacity: 0, translate: '-12px' }],
    { duration: exit, easing: _motionEasing('--ease-in', 'ease-in'), fill: 'forwards' });
  let anim = fade, limit = exit;
  if (el.tagName !== 'TR') {   // table rows ignore height: fade only
    const parent = el.parentElement;
    const ps = parent ? getComputedStyle(parent) : null;
    const gap = ps && /flex|grid/.test(ps.display) ? parseFloat(ps.rowGap) || 0 : 0;
    const height = el.getBoundingClientRect().height;
    el.style.boxSizing = 'border-box';
    el.style.minHeight = '0';
    el.style.overflow = 'hidden';
    anim = el.animate([
      { height: `${height}px`, paddingTop: cs.paddingTop, paddingBottom: cs.paddingBottom,
        marginTop: cs.marginTop, marginBottom: cs.marginBottom,
        borderTopWidth: cs.borderTopWidth, borderBottomWidth: cs.borderBottomWidth },
      { height: '0px', paddingTop: '0px', paddingBottom: '0px', marginTop: '0px',
        marginBottom: gap ? `-${gap}px` : '0px', borderTopWidth: '0px', borderBottomWidth: '0px' },
    ], { duration: layout, delay, easing: _motionEasing('--ease-in-out', 'ease-in-out'), fill: 'forwards' });
    limit = delay + layout;
  }
  return new Promise(resolve => {
    setTimeout(resolve, limit + 100);   // background tabs may never finish
    anim.finished?.then(() => resolve(), () => resolve());
  });
}
