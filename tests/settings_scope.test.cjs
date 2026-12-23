const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// T44: scope tags and role-based visibility. Loads the real static/js/settings.js
// into a context that stubs everything defined in other scripts.
function load(account) {
  const root = { innerHTML: '' };
  const document = {
    addEventListener() {},
    getElementById: id => (id === 'view-settings-content' ? root : null),
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => ({ querySelectorAll: () => [] }),
  };
  const ctx = vm.createContext({
    window: { BBM_ACCOUNT: account }, document, console,
    crypto: require('node:crypto').webcrypto,  // People page suggests a password
    api: () => new Promise(() => {}),  // never answers: loaders stay "Loading…"
    KEYMAP_SCOPE_GROUPS: [], KEYMAP_ACTIONS: [], KEYMAP_DEFAULTS: {}, _keymap: {},
    _keyLabel: k => String(k), _key: () => null,
    _newsflowLang: 'de', _hintStageOptionsHtml: () => '', _loadSectionDefaults: () => ({}),
    SECTION_SETTING_LABELS: [], homeUnfinishedEnabled: () => false,
    allStartRememberEnabled: () => false, renderMarkdown: s => s, showError() {},
    _LANG_TAB_LABELS: {},
    _escHtml: t => String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
  });
  // ai_access.js holds the "AI access" page with the GPT models panel (#1911).
  for (const name of ['settings.js', 'ai_access.js']) {
    const file = path.join(__dirname, '../static/js', name);
    vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
  }
  return ctx;
}

function renderedPages(account) {
  const ctx = load(account);
  vm.runInContext('renderSettings()', ctx);
  const pages = vm.runInContext('_settingsPages', ctx);
  const html = Object.values(pages).map(p => p.html).join('\n');
  return { keys: Object.keys(pages), html };
}

test('_scopeTag markup for every kind', () => {
  const ctx = load(null);
  assert.equal(ctx._scopeTag('device'), '<span class="scope-tag scope-device">This device</span>');
  assert.equal(ctx._scopeTag('account'), '<span class="scope-tag scope-account">Your account</span>');
  assert.equal(ctx._scopeTag('language'), '<span class="scope-tag scope-language">Per language</span>');
  assert.equal(ctx._scopeTag('deck'), '<span class="scope-tag scope-deck">Per deck</span>');
  assert.throws(() => ctx._scopeTag('bogus'));
});

test('member sees neither GPT models nor Server logs', () => {
  const r = renderedPages({ id: 'm', username: 'm', is_owner: false, is_admin: false });
  assert.ok(!r.html.includes('GPT models'));
  assert.ok(!r.html.includes('Server logs'));
  assert.ok(!r.keys.includes('advanced'));
  assert.ok(r.keys.includes('account'));
});

test('owner sees GPT models and Server logs', () => {
  const r = renderedPages({ id: 'o', username: 'o', is_owner: true, is_admin: true });
  assert.ok(r.html.includes('GPT models'));
  assert.ok(r.html.includes('Server logs'));
  assert.ok(r.keys.includes('advanced'));
});

test('admin who is not the owner: logs yes, GPT models no', () => {
  const r = renderedPages({ id: 'a', username: 'a', is_owner: false, is_admin: true });
  assert.ok(!r.html.includes('GPT models'));
  assert.ok(r.html.includes('Server logs'));
});

test('single-user mode: everything visible, no account page', () => {
  const r = renderedPages(null);
  assert.ok(r.html.includes('GPT models'));
  assert.ok(r.html.includes('Server logs'));
  assert.ok(!r.keys.includes('account'));
});

test('panel headings carry a scope tag', () => {
  const r = renderedPages(null);
  assert.ok(r.html.includes('Theme <span class="scope-tag scope-device">This device</span>'));
  assert.ok(r.html.includes('Day boundary <span class="scope-tag scope-account">Your account</span>'));
  assert.ok(!r.html.includes('Saved in this browser only'));
});

test('account page escapes the display name', () => {
  const r = renderedPages({ id: 'x', username: 'x', display_name: '<img src=x onerror=1>',
    is_owner: false, is_admin: false });
  assert.ok(!r.html.includes('<img src=x'));
  assert.ok(r.html.includes('&lt;img src=x onerror=1&gt;'));
});
