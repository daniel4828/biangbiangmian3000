const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// #1951: the shared motion helpers. Loads the real static/js/motion.js with a
// tiny fake DOM; timers run by hand.
class El {
  constructor(text = '') {
    this.kids = text ? [text] : [];
    this.className = '';
    this.style = {};
    this.attrs = {};
    this.isConnected = true;
    this.removed = 0;
    const el = this;
    this.classList = {
      contains: c => el.className.split(' ').includes(c),
      add: c => { if (!el.classList.contains(c)) el.className = `${el.className} ${c}`.trim(); },
    };
  }
  get id() { return this.attrs.id || ''; }
  get textContent() { return this.kids.map(k => (typeof k === 'string' ? k : k.textContent)).join(''); }
  set textContent(v) { this.kids = v === '' ? [] : [String(v)]; }
  appendChild(k) { this.kids.push(k); return k; }
  setAttribute(k, v) { this.attrs[k] = v; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener() {}
  getClientRects() { return [{}]; }
  querySelectorAll() { return this.kids.filter(k => typeof k !== 'string' && k.id); }
  animate() { return {}; }
  remove() { this.removed++; this.isConnected = false; }
}

function load({ reduced = false } = {}) {
  const timers = [];
  const document = { createElement: () => new El(), createTextNode: t => t, activeElement: null };
  const ctx = vm.createContext({
    document, console, setTimeout: fn => { timers.push(fn); },
    getComputedStyle: el => ({ display: el.computed || 'block' }),
  });
  ctx.window = { matchMedia: () => ({ matches: reduced }) };
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/js/motion.js'), 'utf8'), ctx);
  return { ctx, runTimers: () => timers.splice(0).forEach(f => f()) };
}

const rolls = el => el.kids.filter(k => typeof k !== 'string');

test('rollNumber wraps only the digits that change and keeps the text correct', () => {
  const { ctx, runTimers } = load();
  const el = new El('142');
  ctx.rollNumber(el, 141);
  assert.equal(el.textContent, '141');
  assert.equal(rolls(el).length, 1);
  assert.match(rolls(el)[0].className, /roll-down/);
  assert.equal(rolls(el)[0].kids[0].attrs['data-old'], '2');
  runTimers();
  assert.deepEqual(el.kids, ['141']);
});

test('rollNumber rolls up when growing, aligned from the right', () => {
  const { ctx } = load();
  const el = new El('9');
  ctx.rollNumber(el, 10);
  assert.equal(el.textContent, '10');
  assert.deepEqual(rolls(el).map(r => r.kids[0].attrs['data-old']), ['', '9']);
  assert.match(rolls(el)[0].className, /roll-up/);
});

test('an outdated roll does not overwrite a newer one', () => {
  const { ctx, runTimers } = load();
  const el = new El('5');
  ctx.rollNumber(el, 4);
  ctx.rollNumber(el, 3);
  runTimers();
  assert.deepEqual(el.kids, ['3']);
});

test('rollNumber writes directly with reduced motion, without animate, or for text', () => {
  const direct = (ctx, el, v, a) => { ctx.rollNumber(el, v, a); assert.deepEqual(el.kids, [String(v)]); };
  direct(load({ reduced: true }).ctx, new El('5'), 4);
  direct(load().ctx, new El('5'), 4, false);
  direct(load().ctx, new El('98'), '99+');
  const plain = new El('5');
  plain.animate = undefined;
  direct(load().ctx, plain, 4);
});

test('motionRemove drops ids at once and removes only once', () => {
  const { ctx, runTimers } = load();
  const el = new El();
  const child = new El('x');
  el.attrs.id = 'deck-menu';
  child.attrs.id = 'inner';
  el.appendChild(child);
  ctx.motionRemove(el);
  ctx.motionRemove(el);
  assert.equal(el.id + child.id, '');
  assert.equal(el.removed, 0);
  assert.equal(el.inert, true);
  runTimers();
  assert.equal(el.removed, 1);
});

test('motionRemove is immediate with reduced motion', () => {
  const el = new El();
  load({ reduced: true }).ctx.motionRemove(el);
  assert.equal(el.removed, 1);
});

test('dialogIsOpen: a dialog that is fading out counts as closed', () => {
  const { ctx } = load();
  const el = new El();
  assert.equal(ctx.dialogIsOpen(null), false);
  assert.equal(ctx.dialogIsOpen(el), true);
  el.style.display = 'none';
  assert.equal(ctx.dialogIsOpen(el), false);
  const modal = new El();
  modal.attrs.id = 'modal-overlay';
  assert.equal(ctx.dialogIsOpen(modal), false);
  modal.classList.add('open');
  assert.equal(ctx.dialogIsOpen(modal), true);
  modal.classList.add('is-leaving');
  assert.equal(ctx.dialogIsOpen(modal), false);
});

test('collapseRow resolves at once with reduced motion or without a row', async () => {
  const { ctx } = load({ reduced: true });
  await ctx.collapseRow(null);
  const el = new El();
  await ctx.collapseRow(el);
  assert.equal(el.inert, undefined);
});
