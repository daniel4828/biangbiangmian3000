const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

// T66 M4: an SSE error event with code codex_quota opens the share sheet.
function load(extra = {}) {
  const context = { document: {}, window: {}, localStorage: { getItem() { return null; } },
                    location: {}, console, TextDecoder, ...extra };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/shared.js'), 'utf8'), context);
  return context;
}

function sseFetch(events) {
  const body = events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('');
  return async () => ({
    ok: true, status: 200,
    body: { getReader() {
      let sent = false;
      return { async read() {
        if (sent) return { done: true };
        sent = true;
        return { done: false, value: new TextEncoder().encode(body) };
      } };
    } },
  });
}

test('codex_quota error event calls showCodexQuotaSheet and throws the plain text', async () => {
  let opened = 0;
  const ctx = load({
    fetch: sseFetch([{ type: 'error', detail: 'server text', code: 'codex_quota' }]),
    showCodexQuotaSheet: () => { opened += 1; },
  });
  await assert.rejects(vm.runInContext("dictLookupStream({ query: 'x' }, () => {})", ctx),
    /Today's AI share is used up\./);
  assert.equal(opened, 1);
});

test('codex_quota without the sheet function still shows the plain text', async () => {
  const ctx = load({ fetch: sseFetch([{ type: 'error', detail: 'x', code: 'codex_quota' }]) });
  await assert.rejects(vm.runInContext("dictLookupStream({ query: 'x' }, () => {})", ctx),
    /Today's AI share is used up\./);
});

test('other error events keep their detail and do not open the sheet', async () => {
  let opened = 0;
  const ctx = load({
    fetch: sseFetch([{ type: 'error', detail: 'boom', code: null }]),
    showCodexQuotaSheet: () => { opened += 1; },
  });
  await assert.rejects(vm.runInContext("dictLookupStream({ query: 'x' }, () => {})", ctx), /boom/);
  assert.equal(opened, 0);
});
