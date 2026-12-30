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
    uiText: text => text,
    window: { BBM_ACCOUNT: account }, document, console,
    crypto: require('node:crypto').webcrypto,  // People page suggests a password
    api: () => new Promise(() => {}),  // never answers: loaders stay on their skeletons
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
  // The normal scopes carry no mark, only "This device" does.
  assert.equal(ctx._scopeTag('account'), '');
  assert.equal(ctx._scopeTag('language'), '');
  assert.equal(ctx._scopeTag('deck'), '');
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

test('only device panels carry a scope tag', () => {
  const r = renderedPages(null);
  assert.ok(r.html.includes('Theme <span class="scope-tag scope-device">This device</span>'));
  assert.match(r.html, /Day boundary\s*<\/h2>/);
  assert.ok(!r.html.includes('scope-account'));
  assert.ok(!r.html.includes('Saved in this browser only'));
});

test('account page escapes the display name', () => {
  const r = renderedPages({ id: 'x', username: 'x', display_name: '<img src=x onerror=1>',
    is_owner: false, is_admin: false });
  assert.ok(!r.html.includes('<img src=x'));
  assert.ok(r.html.includes('&lt;img src=x onerror=1&gt;'));
});

test('interface language loads before rendering and reloads only on successful save', async () => {
  const ctx = load(null);
  assert.equal(ctx.uiLanguage(), 'de');
  ctx.document.documentElement = {};
  ctx.api = async () => ({ language: 'en' });
  await ctx.initUiLanguage();
  assert.equal(ctx.document.documentElement.lang, 'en');
  vm.runInContext('renderSettings()', ctx);
  assert.match(vm.runInContext('_settingsPages.appearance.html', ctx), /lang="en" selected>English/);
  let reloads = 0;
  ctx.window.location = { reload() { reloads++; } };
  const select = { value: 'de' };
  ctx.api = async () => { throw new Error('offline'); };
  await ctx.changeUiLanguage(select);
  assert.equal(select.value, 'en');
  assert.equal(select.disabled, false);
  assert.equal(reloads, 0);
  ctx.api = async (method, path, body) => {
    assert.equal(method, 'PUT');
    assert.equal(path, '/api/ui-language');
    assert.equal(body.language, 'de');
  };
  select.value = 'de';
  await ctx.changeUiLanguage(select);
  assert.equal(reloads, 1);
});

test('German settings show the language switch and keep the English option recognizable', () => {
  const ctx = load(null);
  for (const name of ['index-de.js', 'settings-de.js', 'review-de.js', 'ui.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/js', name), 'utf8'), ctx);
  }
  vm.runInContext('renderSettings()', ctx);
  const pages = vm.runInContext('_settingsPages', ctx);
  assert.equal(pages.appearance.title, 'Darstellung');
  assert.match(pages.appearance.html, /App-Sprache/);
  assert.match(pages.appearance.html, /lang="de" selected>Deutsch/);
  assert.match(pages.appearance.html, />English<\/option>/);
  assert.match(pages['lang-es'].html, /Spanisch/);
});
