const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
function boot({ saved, dark = false, blocked = false } = {}) {
  const writes = [];
  const root = { dataset: {}, style: {} };
  const media = { matches: dark, addEventListener: (_, fn) => { media.change = fn; } };
  // theme.js also keeps <meta name="theme-color"> in sync: it looks the tag up
  // and, when the page has none, creates one and appends it to <head>.
  const metas = [];
  const document = {
    documentElement: root,
    head: { appendChild(node) { metas.push(node); } },
    createElement(tag) { return { tagName: tag }; },
    querySelector(selector) {
      return selector.startsWith('meta[name="theme-color"]') ? (metas[0] ?? null) : null;
    },
  };
  const window = { matchMedia: () => media };
  const context = { document, window, localStorage: {
    getItem() { if (blocked) throw new Error('blocked'); return saved ?? null; },
    setItem(key, value) { if (blocked) throw new Error('blocked'); writes.push([key, value]); }
  } };
  const file = path.join(__dirname, '../static/theme.js');
  vm.runInNewContext(fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : '', context);
  return { root, writes, window, metas,
    system(value) { media.matches = value; media.change?.(); } };
}
test('system theme applies immediately', () => {
  const app = boot({ dark: true });
  assert.equal(app.root.dataset.theme, 'dark');
  assert.equal(app.root.style.colorScheme, 'dark');
  assert.equal(app.window.getThemeChoice(), 'system');
  assert.equal(app.metas.length, 1);
  assert.equal(app.metas[0].name, 'theme-color');
  assert.equal(app.metas[0].content, '#141b24');
});
test('saved manual light wins over OS dark', () => {
  const app = boot({ saved: 'light', dark: true });
  assert.equal(app.root.dataset.theme, 'light');
  assert.equal(app.window.getThemeChoice(), 'light');
  app.system(true); assert.equal(app.root.dataset.theme, 'light');
  assert.equal(app.metas.length, 1);
  assert.equal(app.metas[0].content, '#f1f5f9');
});
test('setThemeChoice persists and system choice resumes OS tracking', () => {
  const app = boot(); app.window.setThemeChoice('dark');
  assert.equal(app.root.dataset.theme, 'dark');
  assert.deepEqual(app.writes.at(-1), ['theme', 'dark']);
  app.window.setThemeChoice('system'); assert.equal(app.root.dataset.theme, 'light');
  app.system(true); assert.equal(app.root.dataset.theme, 'dark');
  assert.equal(app.window.getThemeChoice(), 'system');
  // The same meta tag is reused (found by querySelector), not duplicated.
  assert.equal(app.metas.length, 1);
  assert.equal(app.metas[0].content, '#141b24');
});
test('invalid saved value uses system', () => {
  const app = boot({ saved: 'invalid', dark: true });
  assert.equal(app.root.dataset.theme, 'dark'); assert.equal(app.window.getThemeChoice(), 'system');
});
test('storage failures allow immediate and manual theme changes', () => {
  const app = boot({ blocked: true, dark: true });
  assert.equal(app.root.dataset.theme, 'dark');
  assert.doesNotThrow(() => app.window.setThemeChoice('light'));
  assert.equal(app.root.dataset.theme, 'light');
});
test('invalid value to setThemeChoice falls back to system', () => {
  const app = boot({ saved: 'light', dark: true });
  app.window.setThemeChoice('bogus');
  assert.equal(app.window.getThemeChoice(), 'system');
  assert.equal(app.root.dataset.theme, 'dark');
});
test('HTML loads theme before stylesheet; selector lives in settings (app.js)', () => {
  const html = fs.readFileSync(path.join(__dirname, '../static/index.html'), 'utf8');
  assert.ok(html.indexOf('/static/theme.js') > 0);
  assert.ok(html.indexOf('/static/theme.js') < html.indexOf('/static/style.css'));
  assert.ok(!html.includes('id="theme-select"'));
  const js = require('./frontend_source.cjs').appSource();
  assert.match(js, /id="theme-select"[^>]*aria-label="[^"]+"/);
  assert.ok(js.includes('setThemeChoice('));
});
