const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const STATIC = path.join(__dirname, '../static');
const read = f => fs.readFileSync(path.join(STATIC, f), 'utf8');

test('variant css has light and dark selectors for each style', () => {
  const css = read('style-variants.css');
  for (const s of ['paper', 'jade', 'bold']) {
    assert.ok(css.includes(`:root[data-style="${s}"]:not([data-theme="dark"])`), `${s} light`);
    assert.ok(css.includes(`:root[data-style="${s}"][data-theme="dark"]`), `${s} dark`);
  }
});

test('variant css has no classic rules and no external references', () => {
  const css = read('style-variants.css');
  assert.ok(!css.includes('data-style="classic"'));
  assert.ok(!css.includes('url('));
  assert.ok(!css.includes('@import'));
  assert.ok(!css.includes('http'));
});

test('index.html loads variants after mobile.css', () => {
  const html = read('index.html');
  const a = html.indexOf('/static/mobile.css');
  const b = html.indexOf('/static/style-variants.css');
  assert.ok(a > 0 && b > a);
});

test('uiStyle is a device key', () => {
  const js = read('js/account.js');
  const m = js.match(/DEVICE_KEYS = new Set\(\[([^\]]*)\]/);
  assert.ok(m && m[1].includes("'uiStyle'"));
});

test('settings page offers the four styles', () => {
  const js = read('js/settings.js');
  assert.ok(js.includes('setStyleChoice('));
  for (const v of ['paper', 'classic', 'jade', 'bold']) assert.ok(js.includes(`['${v}',`), v);
});
