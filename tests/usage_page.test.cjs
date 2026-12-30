const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// #1859: admin "AI usage" settings page. Loads the real static/js/settings.js and
// usage.js into one vm sandbox (same stubs as admin_people.test.cjs).
function load(account, extra = {}) {
  const els = {};
  const root = { innerHTML: '' };
  const document = {
    addEventListener() {},
    getElementById: id => (id === 'view-settings-content' ? root : (els[id] || null)),
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => ({ querySelectorAll: () => [] }),
  };
  const ctx = vm.createContext({
    uiText: text => text,
    crypto: require("node:crypto").webcrypto,
    window: { BBM_ACCOUNT: account }, document, console,
    api: () => new Promise(() => {}),
    KEYMAP_SCOPE_GROUPS: [], KEYMAP_ACTIONS: [], KEYMAP_DEFAULTS: {}, _keymap: {},
    _keyLabel: k => String(k), _key: () => null,
    _newsflowLang: 'de', _hintStageOptionsHtml: () => '', _loadSectionDefaults: () => ({}),
    SECTION_SETTING_LABELS: [], homeUnfinishedEnabled: () => false,
    allStartRememberEnabled: () => false, renderMarkdown: s => s, showError() {},
    _LANG_TAB_LABELS: {},
    _escHtml: t => String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
    _fmtCostTime: s => s, _prettyModel: m => m,
    setTimeout: () => 0, clearTimeout() {},
    ...extra,
  });
  ctx.__els = els;
  for (const name of ['settings.js', 'usage.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/js', name), 'utf8'), ctx);
  }
  return ctx;
}

const OWNER = { id: 'a1', username: 'boss', is_owner: true, is_admin: true };
const ADMIN = { id: 'a2', username: 'adm', is_owner: false, is_admin: true };

const T = { calls: 1, input_tokens: 12400, cached_input_tokens: 3000, output_tokens: 860,
  codex_pct: 0.31, cost_usd: 0, unpriced_calls: 0 };

function account(id, extra = {}) {
  return { id, username: id, display_name: '', is_owner: false, is_admin: false, disabled: false,
    error: false, backend: 'subscription', totals: T, window_pct: 10,
    today: { codex_pct: 3.2, codex_allowed_pct: 10, api_usd: 0.1, api_budget_usd: 0.5, tts_chars: 1200, tts_limit_chars: 20000 },
    limits: { codex_pct: null, api_usd: null, tts_chars: null }, ...extra };
}

function data(extra = {}) {
  return {
    range: 'today', since: '2026-12-21 00:00:00', now: 1800000000, refreshing: false,
    plan: { available: true, known: true, used_pct: 37, resets_at: 1800007500, window_mins: 300,
      as_of: 1799999820, app_pct: 20, outside_pct: 17, weekly: null },
    tokens_per_percent: 50000, members_use_subscription: true,
    defaults: { codex_pct: null, api_usd: null, tts_chars: null },
    builtin_defaults: { codex_pct: 10, api_usd: 0.5, tts_chars: 20000 },
    accounts: [account('a1', { is_owner: true, limits: null }), account('u2')],
    totals: T, by_action: [], by_model: [], actions: [], actions_total: 0,
    ...extra,
  };
}

// Puts an answer into the page state as if it had just been loaded.
function withData(ctx, d) {
  ctx.__d = d;
  vm.runInContext('_usage.data = __d; _usage.dataKey = _usageKey(); _usage.fetchedAt = Date.now();', ctx);
}
const run = (ctx, code) => vm.runInContext(code, ctx);

function pageKeys(acc) {
  const ctx = load(acc);
  run(ctx, 'renderSettings()');
  return Object.keys(run(ctx, '_settingsPages'));
}

test('usage page only for admins', () => {
  assert.ok(pageKeys(OWNER).includes('usage'));
  assert.ok(pageKeys(ADMIN).includes('usage'));
  assert.ok(!pageKeys({ id: 'm', username: 'm', is_owner: false, is_admin: false }).includes('usage'));
  assert.ok(!pageKeys(null).includes('usage'));
});

test('server strings are escaped everywhere', () => {
  const ctx = load(OWNER);
  const bad = '<img src=x>';
  withData(ctx, data({
    accounts: [account('u"2', { display_name: bad, backend: bad }), account('u3')],
    by_action: [{ label: bad, actions: 1, ...T }],
    by_model: [{ backend: bad, model: bad, ...T }],
    actions: [{ account_id: 'u"2', label: bad, started_at: bad, ...T,
      calls: [{ called_at: bad, backend: bad, model: bad, purpose: bad, input_tokens: 1,
        cached_input_tokens: 0, output_tokens: 1, codex_pct: null, cost_usd: null }] }],
    actions_total: 1,
  }));
  run(ctx, `{ const a = _usage.data.actions[0];
    _usage.open.add([a.account_id, a.started_at, a.label, a.input_tokens, a.output_tokens].join('|')); }`);
  for (const fn of ['_usagePlanHtml', '_usagePeopleHtml', '_usageByActionHtml', '_usageByModelHtml', '_usageLatestHtml']) {
    const html = run(ctx, `${fn}()`);
    assert.ok(!html.includes('<img'), fn);
    assert.ok(!html.includes('<Img'), fn);
  }
  assert.ok(run(ctx, '_usagePeopleHtml()').includes('data-id="u&quot;2"'));
  assert.ok(run(ctx, '_usageLatestHtml()').includes('usage-call'));
});

test('percent and dollar formatting', () => {
  const ctx = load(OWNER);
  const pct = n => ctx._usagePct(n);
  assert.equal(pct(0), '0 %');
  assert.equal(pct(0.004), '< 0.01 %');
  assert.equal(pct(0.314), '0.31 %');
  assert.equal(pct(3.24), '3.2 %');
  assert.equal(pct(10), '10 %');
  assert.equal(pct(137.4), '137 %');
  assert.equal(ctx._usageUsd(0.0021), '$0.0021');
  assert.equal(ctx._usageUsd(12.5), '$12.50');
  assert.equal(ctx._usageHuman('dictionary_chat'), 'Dictionary chat');
});

test('metrics: percent only with subscription use, money only with API use', () => {
  const ctx = load(OWNER);
  const sub = ctx._usageMetrics(T);
  assert.ok(sub.includes('In 12,400 (3,000 cached)') && sub.includes('Out 860') && sub.includes('0.31 %'));
  assert.ok(!sub.includes('$'));
  const paid = ctx._usageMetrics({ ...T, codex_pct: 0, cost_usd: 0.0021, unpriced_calls: 2 });
  assert.ok(!paid.includes('%'));
  assert.ok(paid.includes('$0.0021 + 2 without price'));
});

test('bar segments never exceed used_pct', () => {
  const ctx = load(OWNER);
  const sum = d => {
    const r = ctx._usageSegments(d);
    return r.segs.reduce((n, s) => n + s.width, 0) + r.outside;
  };
  const over = data({ accounts: [account('a', { window_pct: 30 }), account('b', { window_pct: 30 })] });
  over.plan = { ...over.plan, used_pct: 20, app_pct: 60, outside_pct: 0 };
  assert.ok(sum(over) <= 20 + 1e-9);
  assert.ok(Math.abs(ctx._usageSegments(over).segs[0].width - 10) < 1e-9);
  assert.ok(sum(data()) <= 37 + 1e-9);

  const many = data({ accounts: Array.from({ length: 9 }, (_, i) => account('p' + i, { window_pct: i + 1 })) });
  many.plan = { ...many.plan, used_pct: 50, app_pct: 45, outside_pct: 5 };
  const r = ctx._usageSegments(many);
  assert.equal(r.segs.length, 6);
  assert.equal(r.segs[5].name, 'Others');
  assert.ok(sum(many) <= 50 + 1e-9);
});

test('subscription panel: not connected, no reading, reading', () => {
  const ctx = load(OWNER);
  withData(ctx, data({ plan: { available: false, known: false } }));
  assert.ok(run(ctx, '_usagePlanHtml()').includes('not connected'));
  withData(ctx, data({ plan: { available: true, known: false, used_pct: null } }));
  assert.ok(run(ctx, '_usagePlanHtml()').includes('No reading yet'));
  withData(ctx, data());
  const html = run(ctx, '_usagePlanHtml()');
  assert.ok(html.includes('37 %') && html.includes('of the 5-hour limit used'));
  assert.ok(html.includes('(in 2 h 5 min)') && html.includes('Updated 3 min ago'));
  assert.ok(html.includes('1 % ≈ 50,000 tokens'));
});

test('Limits button only for the owner, never on the owner row', () => {
  const owner = load(OWNER);
  withData(owner, data());
  const rows = run(owner, '_usagePeopleHtml()').split('<div class="usage-person">').slice(1);
  assert.equal(rows.length, 2);
  assert.ok(rows[0].includes('No limit') && !rows[0].includes('>Limits<'));
  assert.ok(rows[1].includes('>Limits<') && rows[1].includes('Today: 3.2 % of 10 %'));
  assert.ok(run(owner, '_usageDefaultHtml()').includes('>Change<'));

  const admin = load(ADMIN);
  withData(admin, data());
  assert.ok(!run(admin, '_usagePeopleHtml()').includes('>Limits<'));
  assert.ok(!run(admin, '_usageDefaultHtml()').includes('<button'));
});

test('limit editor: bad values are blocked, PUT gets numbers and null for empty', async () => {
  const calls = [];
  const ctx = load(OWNER, {
    api: async (method, url, body) => {
      // settings.js loads other data on start; only the usage calls count here.
      if (url.startsWith('/api/admin/usage')) calls.push([method, url, body]);
      return method === 'PUT' ? { limits: body } : data();
    },
  });
  withData(ctx, data());
  run(ctx, `editUsageLimits('u2')`);
  assert.ok(run(ctx, '_usagePeopleHtml()').includes('placeholder="10"'));
  assert.ok(run(ctx, '_usagePeopleHtml()').includes('≈ 500,000 tokens per day'));

  for (const [field, value, bad] of [['codex_pct', '501', false], ['api_usd', '-1', false],
    ['tts_chars', '1.5', false], ['api_usd', '', true]]) {
    run(ctx, `editUsageLimits('default'); editUsageLimits('u2');`);
    run(ctx, `setUsageLimitField('${field}', '${value}', ${bad})`);
    await run(ctx, 'saveUsageLimits()');
    assert.ok(run(ctx, '_usage.editErr'), `${field}=${value}`);
  }
  assert.equal(calls.length, 0);

  run(ctx, `editUsageLimits('default'); editUsageLimits('u2');`);
  run(ctx, `setUsageLimitField('codex_pct', '25'); setUsageLimitField('tts_chars', '0');`);
  await run(ctx, 'saveUsageLimits()');
  assert.equal(JSON.stringify(calls[0]),
    JSON.stringify(['PUT', '/api/admin/usage-limits/u2', { codex_pct: 25, api_usd: null, tts_chars: 0 }]));
  assert.equal(run(ctx, '_usage.edit'), null);
  assert.equal(calls[1][0], 'GET');  // reloaded after saving
});

test('server error on save stays in the editor, escaped', async () => {
  const ctx = load(OWNER, { api: async () => { throw new Error('<nope>'); } });
  withData(ctx, data());
  run(ctx, `editUsageLimits('default')`);
  await run(ctx, 'saveUsageLimits()');
  assert.ok(run(ctx, '_usageDefaultHtml()').includes('&lt;nope&gt;'));
});

test('an older answer is ignored; a failed load offers Retry', async () => {
  const waiting = [];
  const ctx = load(OWNER, {
    api: (method, url) => new Promise((resolve, reject) => {
      if (url.startsWith('/api/admin/usage')) waiting.push({ resolve, reject });
    }),
  });
  const first = run(ctx, '_loadUsagePage()');
  const second = run(ctx, '_loadUsagePage()');
  waiting[1].resolve(data({ actions_total: 2 }));
  waiting[0].resolve(data({ actions_total: 1 }));
  await Promise.all([first, second]);
  assert.equal(run(ctx, '_usage.data.actions_total'), 2);
  const third = run(ctx, '_loadUsagePage()');
  waiting[2].reject(new Error('boom'));
  await third;
  assert.ok(run(ctx, '_usageErrorHtml()').includes('boom'));
  assert.ok(run(ctx, '_usageErrorHtml()').includes('Retry'));
});
