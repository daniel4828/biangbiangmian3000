// #1728: the All row remembers New story / Existing sentences for the Anki day
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

function setup(saved = {}) {
  const shown = [];
  const confirmed = [];
  const el = () => ({style: {set display(v) { shown.push(v); }}});
  const c = {
    wordsOnlySession: () => false,
    localStorage: {getItem: k => saved[k] ?? null, setItem: (k, v) => saved[k] = String(v),
                   removeItem: k => { delete saved[k]; }},
    document: {getElementById: el, addEventListener() {}, removeEventListener() {}},
    confirmAllStart: e => confirmed.push(e),
    _allStartEsc() {},
  };
  vm.createContext(c);
  const src = require('./frontend_source.cjs').appSource();
  const body = src.slice(src.indexOf('let _allStartArgs'), src.indexOf('function _allStartEsc'))
    .replace('let _allStartArgs', 'var _allStartArgs');
  vm.runInContext(body, c);
  return {c, shown, confirmed};
}

test('anki day key rolls over at 04:00 local time', () => {
  const {c} = setup();
  assert.equal(c._ankiDayKey(new Date(2026, 11, 13, 3, 0)), '2026-12-12');
  assert.equal(c._ankiDayKey(new Date(2026, 11, 13, 5, 0)), '2026-12-13');
});

test('stored choice for today skips the modal', () => {
  const {c, shown, confirmed} = setup();
  c.localStorage.setItem('allStartChoice', JSON.stringify({day: c._ankiDayKey(), existing: true}));
  c.openAllStartChoice(false, 1, 'zh');
  assert.deepEqual(confirmed, [true]);
  assert.equal(shown.length, 0);
});

test('choice from another day shows the modal', () => {
  const {c, shown, confirmed} = setup();
  c.localStorage.setItem('allStartChoice', JSON.stringify({day: '2000-01-01', existing: true}));
  c.openAllStartChoice(false, 1, 'zh');
  assert.equal(confirmed.length, 0);
  assert.ok(shown.includes('block'));
});

test('remember switched off shows the modal', () => {
  const {c, shown, confirmed} = setup({allStartRemember: '0'});
  c.localStorage.setItem('allStartChoice', JSON.stringify({day: c._ankiDayKey(), existing: true}));
  c.openAllStartChoice(true, 1, 'zh');
  assert.equal(confirmed.length, 0);
  assert.ok(shown.includes('block'));
});

test('turning remember off clears the stored choice', () => {
  const saved = {allStartChoice: '{}'};
  const {c} = setup(saved);
  c.setAllStartRememberEnabled(false);
  assert.equal(saved.allStartChoice, undefined);
  assert.equal(c.allStartRememberEnabled(), false);
});
