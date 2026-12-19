const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
function boot({ saved, style, dark = false, blocked = false } = {}) {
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
    getItem(key) {
      if (blocked) throw new Error('blocked');
      return (key === 'uiStyle' ? style : saved) ?? null;
    },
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
  assert.equal(app.metas[0].content, '#1c1814');
});
test('saved manual light wins over OS dark', () => {
  const app = boot({ saved: 'light', dark: true });
  assert.equal(app.root.dataset.theme, 'light');
  assert.equal(app.window.getThemeChoice(), 'light');
  app.system(true); assert.equal(app.root.dataset.theme, 'light');
  assert.equal(app.metas.length, 1);
  assert.equal(app.metas[0].content, '#f6f1e7');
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
  assert.equal(app.metas[0].content, '#1c1814');
});
test('default style is paper', () => {
  assert.equal(boot().root.dataset.style, 'paper');
  assert.equal(boot().window.getStyleChoice(), 'paper');
});
test('saved style jade is respected', () => {
  assert.equal(boot({ style: 'jade' }).root.dataset.style, 'jade');
});
test('invalid saved style falls back to paper', () => {
  assert.equal(boot({ style: 'neon' }).root.dataset.style, 'paper');
});
test('blocked storage: style is paper and setStyleChoice does not throw', () => {
  const app = boot({ blocked: true });
  assert.equal(app.root.dataset.style, 'paper');
  assert.doesNotThrow(() => app.window.setStyleChoice('jade'));
  assert.equal(app.root.dataset.style, 'jade');
});
test('setStyleChoice persists and updates meta colour for current mode', () => {
  const app = boot({ saved: 'dark' });
  app.window.setStyleChoice('bold');
  assert.equal(app.root.dataset.style, 'bold');
  assert.deepEqual(app.writes.at(-1), ['uiStyle', 'bold']);
  assert.equal(app.metas[0].content, '#16122b');
  app.window.setThemeChoice('light');
  assert.equal(app.metas[0].content, '#f3f0ff');
});
test('classic style keeps the original meta colours', () => {
  assert.equal(boot({ style: 'classic', saved: 'dark' }).metas[0].content, '#141b24');
  assert.equal(boot({ style: 'classic', saved: 'light' }).metas[0].content, '#f1f5f9');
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
