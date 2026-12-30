const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// Mobile review fixes (#1748): pure helpers pulled out of the big scripts by name,
// so the scripts need no DOM to be tested.
const STATIC = path.join(__dirname, '../static');
const read = f => fs.readFileSync(path.join(STATIC, f), 'utf8');

function extractFn(src, name) {
  const start = src.indexOf(`function ${name}(`);
  assert.ok(start >= 0, `${name} not found`);
  const end = src.indexOf('\n}\n', start);
  return src.slice(start, end + 2);
}

function loadFn(file, name) {
  const ctx = vm.createContext({_settingsText: text => text});
  vm.runInContext(extractFn(read(file), name), ctx);
  return ctx[name];
}

test('_uaLabel: browser and OS from common user agents', () => {
  const uaLabel = loadFn('js/settings.js', '_uaLabel');
  const cases = [
    ['Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36', 'Chrome on Android'],
    ['Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0', 'Firefox on Windows'],
    ['Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1', 'Safari on iOS'],
    ['Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1', 'Safari on iPadOS'],
    ['Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0', 'Edge on Windows'],
    ['Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/25.0 Chrome/121.0.0.0 Mobile Safari/537.36', 'Samsung Internet on Android'],
    ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15', 'Safari on macOS'],
    ['Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36', 'Chrome on Linux'],
    ['curl/8.0', 'Other browser on other OS'],
  ];
  for (const [ua, want] of cases) assert.equal(uaLabel(ua), want, ua);
  assert.equal(uaLabel(''), 'Unknown device');
  assert.equal(uaLabel(null), 'Unknown device');
});

test('_creatingInputLabel names the card language', () => {
  const label = loadFn('js/review.js', '_creatingInputLabel');
  assert.equal(label(false, 'zh'), 'Write the word in Chinese');
  assert.equal(label(true, 'es'), 'Your translation in Spanish');
  assert.equal(label(false, 'fr'), 'Write the word in French');
  assert.equal(label(true, 'xx'), 'Your translation in the target language');
  assert.equal(label(false, undefined), 'Write the word in the target language');
});

test('Words tab opens Browse on "all"; other callers keep the default', () => {
  assert.match(read('js/shell.js'), /tab === 'words'\) openBrowse\(\{ status: 'all' \}\)/);
  assert.match(read('js/browse.js'), /async function openBrowse\(\{ status = 'saved' \} = \{\}\)/);
});

test('settings sub-pages use the navigation history', () => {
  assert.match(extractFn(read('js/settings.js'), 'openSettingsPage'), /navPush\(/);
});

test('deck-tree pill rows wrap on narrow screens', () => {
  assert.match(read('mobile.css'), /@media \(max-width: 768px\) \{\s*\.cat-pills-row \{ flex-wrap: wrap;/);
});

// Removing the last selector of a list (#1799) glued the rest of the list onto
// the next rule, so on phones the hidden top bar (☰ ← logo title) came back on
// top of the deck list. Pin the rules that hide it.
function ruleFor(css, selector) {
  const i = css.indexOf(selector);
  assert.ok(i >= 0, `${selector} not found`);
  return css.slice(i, css.indexOf('}', i) + 1);
}

test('phones: top bar items stay hidden outside review', () => {
  const css = read('mobile.css');
  const rule = ruleFor(css, 'body.has-tabbar:not(.review-open) header .header-left,');
  assert.match(rule, /display:\s*none\s*!important/);
  assert.doesNotMatch(rule, /\.header-right/);
});

test('phones: review header badges are compact two-line labels (#1804)', () => {
  const css = read('mobile.css');
  // No longer hidden, and never glued onto the 44px tap-size rule again.
  assert.doesNotMatch(css, /body\.review-open #review-rr-badge,/);
  assert.match(css, /body\.review-open \.review-rr-badge \{ padding: 2px; \}/);
});

test('phones: review counters spread out, highlights same height (#1812)', () => {
  const css = read('mobile.css');
  assert.match(css, /body\.review-open \.counts-row \{\s*flex-wrap: nowrap; justify-content: space-between; align-items: stretch;/);
  assert.match(css, /body\.review-open #cnt-by-cat:not\(\[style\*="none"\]\) \{ display: contents !important; \}/);
});

test('phones: Undo and Play again float above the dock, dock is full width (#1815)', () => {
  const css = read('mobile.css');
  assert.match(css, /body\.review-open #view-review \.rating-row \{ grid-template-columns: repeat\(4, 1fr\); \}/);
  assert.match(css, /body\.review-open #undo-btn,\s*body\.review-open #view-review \.dock-play-btn \{\s*position: fixed;/);
  // Undo sits outside side-front/side-back so it shows on both sides.
  const html = read('index.html');
  assert.ok(html.indexOf('id="undo-btn"') < html.indexOf('id="side-front"'));
});

test('home-screen app: no opaque bar, a real top-edge element switches off the iOS blur (#1894)', () => {
  const html = read('index.html');
  const edge = html.indexOf('<div id="top-edge"');
  assert.ok(edge >= 0, 'top-edge element not found');
  assert.ok(edge < html.indexOf('<header>'));
  const css = read('mobile.css');
  assert.doesNotMatch(css, /html::after/);
  assert.ok(!css.includes('+ 48px); }\n  html'));
  assert.doesNotMatch(css, /:root \{ --safe-top: calc/);
  const rule = ruleFor(css, '#top-edge {\n    display: block;');
  assert.match(rule, /position: fixed/);
  assert.match(rule, /\+ 11px/);
  assert.match(rule, /background-clip: text/);
  assert.match(rule, /background-color: var\(--bg\)/);
  assert.match(css, /body\.has-tabbar\[data-view="settings"\] main \{ padding-top: 8px; \}/);
});
