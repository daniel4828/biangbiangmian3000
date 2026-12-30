
// ── Onboarding, first-use and empty states (T62, #1748) ──────────────────────
// Texts: docs/multi-user-release/MOBILE-UX.md 5.1 (the three onboarding steps)
// and 5.2 (empty and edge states). Loaded after account.js, before boot.js.
//
// Server: GET /api/onboarding -> {needed, has_cards, has_reviews[, langs, new_per_day]}
// and POST /api/onboarding {langs, new_per_day} (routes/onboarding.py). The state is
// kept in window.BBM_FIRST_USE and refreshed by loadDecks() and openStats(); render
// functions only read it, so there is no request per render.

const OB_TEXT = {
  next: "Next",
  back: "Back",
  signout: "Sign out",
  step1: { title: "What do you want to learn?" },
  step2: {
    title: "How many new words a day?",
    note: "You can change this later in Me.",
  },
  step3: {
    title: "Add your first words",
    own: "I'll add my own",
    hint: "A word to learn",
    note: "Each word becomes a card for today.",
  },
};
const OB_LANGS = [["zh", "Chinese"], ["es", "Spanish"], ["fr", "French"], ["en", "English"]];
const OB_PER_DAY = [
  [5, "5 new words"],
  [10, "10 new words"],
  [20, "20 new words"],
];
const OB_DEFAULT_PER_DAY = 10;
const OB_STEPS = 3;

let _ob = null;   // state of the running onboarding, null when it is not shown

// Escape for HTML text and for double-quoted attributes (every attribute here is).
function _obEsc(t) {
  return String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function onboardingInitialState() {
  return { step: 1, langs: [], newPerDay: OB_DEFAULT_PER_DAY, busy: false, error: '' };
}

// What POST /api/onboarding gets: languages in the order of the picker.
function onboardingPayload(st) {
  const langs = OB_LANGS.map(l => l[0]).filter(code => st.langs.includes(code));
  return { langs, new_per_day: st.newPerDay };
}

function onboardingStepHtml(st) {
  let body, primary, disabled = false;
  if (st.step === 1) {
    body =
      `<h1 id="ob-title" tabindex="-1">${_obEsc(uiText(OB_TEXT.step1.title))}</h1>` +
      `<div class="ob-choices" role="group" aria-labelledby="ob-title">` +
      OB_LANGS.map(([code, label]) => {
        const on = st.langs.includes(code);
        return `<button type="button" class="ob-choice" data-lang="${code}" aria-pressed="${on}">` +
          `<span>${_obEsc(uiText(label))}</span></button>`;
      }).join('') + `</div>`;
    primary = OB_TEXT.next;
    disabled = st.langs.length === 0;
  } else if (st.step === 2) {
    body =
      `<h1 id="ob-title" tabindex="-1">${_obEsc(uiText(OB_TEXT.step2.title))}</h1>` +
      `<div class="ob-choices" role="radiogroup" aria-labelledby="ob-title">` +
      OB_PER_DAY.map(([n, label]) => {
        const on = st.newPerDay === n;
        return `<button type="button" class="ob-choice" role="radio" data-per-day="${n}" ` +
          `aria-checked="${on}" tabindex="${on ? 0 : -1}"><span>${_obEsc(uiText(label))}</span></button>`;
      }).join('') + `</div>` +
      `<p class="ob-note">${_obEsc(uiText(OB_TEXT.step2.note))}</p>`;
    primary = OB_TEXT.next;
  } else {
    body =
      `<h1 id="ob-title" tabindex="-1">${_obEsc(uiText(OB_TEXT.step3.title))}</h1>` +
      `<p class="ob-note">${_obEsc(uiText(OB_TEXT.step3.note))}</p>`;
    primary = OB_TEXT.step3.own;
    disabled = st.busy;
  }
  const dots = Array.from({ length: OB_STEPS }, (_, i) =>
    `<span class="ob-dot${i < st.step ? ' ob-dot-on' : ''}"></span>`).join('');
  const back = st.step > 1
    ? `<button type="button" class="ob-back" data-ob-back>${_obEsc(uiText(OB_TEXT.back))}</button>` : '';
  return `<div class="ob-inner">` +
    `<div class="ob-top"><span class="ob-dots" aria-hidden="true">${dots}</span>` +
    `<span class="ob-step">${st.step} ${uiText("of")} ${OB_STEPS}</span></div>` +
    `<div class="ob-body">${body}</div>` +
    `<div class="ob-foot">` +
    `<p class="ob-error" role="alert">${st.error ? _obEsc(st.error) : ''}</p>` +
    `<button type="button" class="ob-primary" data-ob-next${disabled ? ' disabled' : ''}>` +
    `${_obEsc(uiText(primary))}</button>${back}` +
    `<button type="button" class="ob-back ob-signout" data-ob-signout>${_obEsc(uiText(OB_TEXT.signout))}</button>` +
    `</div></div>`;
}

function _obRender(focusSel) {
  const el = document.getElementById('onboarding');
  if (!el || !_ob) return;
  el.innerHTML = onboardingStepHtml(_ob);
  const target = focusSel ? el.querySelector(focusSel) : el.querySelector('#ob-title');
  if (target) target.focus({ preventScroll: true });
}

function _obClick(e) {
  if (!_ob || _ob.busy) return;
  const lang = e.target.closest('[data-lang]');
  if (lang) {
    const code = lang.dataset.lang;
    _ob.langs = _ob.langs.includes(code) ? _ob.langs.filter(c => c !== code) : [..._ob.langs, code];
    _ob.error = '';
    _obRender(`[data-lang="${code}"]`);
    return;
  }
  const per = e.target.closest('[data-per-day]');
  if (per) {
    _ob.newPerDay = Number(per.dataset.perDay);
    _obRender(`[data-per-day="${_ob.newPerDay}"]`);
    return;
  }
  if (e.target.closest('[data-ob-signout]')) { logout(); return; }
  if (e.target.closest('[data-ob-back]')) {
    _ob.step = Math.max(1, _ob.step - 1);
    _ob.error = '';
    _obRender();
    return;
  }
  if (e.target.closest('[data-ob-next]')) {
    if (_ob.step === 1 && _ob.langs.length === 0) return;
    if (_ob.step < OB_STEPS) { _ob.step += 1; _ob.error = ''; _obRender(); return; }
    onboardingSubmit();
  }
}

// Arrow keys inside the radio group move the choice (radiogroup pattern).
function _obKey(e) {
  if (!_ob || _ob.busy || _ob.step !== 2) return;
  if (!['ArrowDown', 'ArrowRight', 'ArrowUp', 'ArrowLeft'].includes(e.key)) return;
  const values = OB_PER_DAY.map(o => o[0]);
  const i = values.indexOf(_ob.newPerDay);
  const dir = (e.key === 'ArrowDown' || e.key === 'ArrowRight') ? 1 : -1;
  _ob.newPerDay = values[(i + dir + values.length) % values.length];
  e.preventDefault();
  _obRender(`[data-per-day="${_ob.newPerDay}"]`);
}

async function onboardingSubmit() {
  if (!_ob || _ob.busy) return;
  _ob.busy = true;
  _ob.error = '';
  _obRender('[data-ob-next]');
  try {
    await api('POST', '/api/onboarding', onboardingPayload(_ob));
  } catch (e) {
    _ob.busy = false;
    _ob.error = (e && e.message) || 'Could not save. Try again.';
    _obRender('[data-ob-next]');
    return;
  }
  await onboardingFinish();
}

// Step 3 -> the existing Add screen, input focused, first chosen language selected.
async function onboardingFinish() {
  const first = onboardingPayload(_ob).langs[0];
  closeOnboarding();
  if (window.BBM_FIRST_USE) window.BBM_FIRST_USE.needed = false;
  await loadDecks();   // refreshes the enabled languages the Add screen offers
  openAddWordModal(first);
  const input = document.getElementById('add-word-input');
  if (input) input.placeholder = uiText(OB_TEXT.step3.hint);
}

function startOnboarding() {
  if (document.getElementById('onboarding')) return;
  _ob = onboardingInitialState();
  const el = document.createElement('div');
  el.id = 'onboarding';
  el.className = 'ob-screen';
  el.addEventListener('click', _obClick);
  el.addEventListener('keydown', _obKey);
  document.body.appendChild(el);
  document.body.classList.add('onboarding');
  if (typeof shellSyncChrome === 'function') shellSyncChrome();
  _obRender();
}

function closeOnboarding() {
  const el = document.getElementById('onboarding');
  if (el) el.remove();
  document.body.classList.remove('onboarding');
  _ob = null;
  if (typeof shellSyncChrome === 'function') shellSyncChrome();
}

// Asks the server and keeps the answer; throws like api() on failure.
async function refreshFirstUseState() {
  const s = await api('GET', '/api/onboarding');
  window.BBM_FIRST_USE = s;
  return s;
}

// Called by boot.js; true when the onboarding replaced the home screen.
async function maybeStartOnboarding() {
  const s = await refreshFirstUseState();
  if (!s || !s.needed) return false;
  startOnboarding();
  return true;
}

// ── Empty and edge states (MOBILE-UX 5.2, exact texts) ───────────────────────
const EMPTY_STATES = {
  learnNoWords: {
    title: "Nothing to study yet",
    body: "Add a few words and they will show up here.",
    actions: [["Add words", "add", true]],
  },
  learnCaughtUp: {
    title: "You're all caught up",
    body: p => typeof uiLanguage === 'function' && uiLanguage() === 'de'
      ? `Morgen geht es weiter. Heute hast du ${p.n || 0} ${p.n === 1 ? 'Karte' : 'Karten'} wiederholt.`
      : `Next cards: tomorrow. ${p.n || 0} reviewed today.`,
    actions: [["Add words", "add", true], ["See progress", "progress", false]],
  },
  wordsEmpty: {
    title: "No words yet",
    body: "Words you add live here, grouped in decks.",
    actions: [["Add words", "add", true]],
  },
  wordsNoMatch: {
    title: p => typeof uiLanguage === 'function' && uiLanguage() === 'de' ? `Kein Treffer für „${p.q}“` : `No match for "${p.q}"`,
    body: "",
    actions: [[p => typeof uiLanguage === 'function' && uiLanguage() === 'de' ? `„${p.q}“ nachschlagen` : `Look up "${p.q}"`, "lookup", true]],
  },
  progressEmpty: {
    title: "Nothing to show yet",
    body: "Your progress appears after your first session.",
    actions: [["Start studying", "study", true]],
  },
};

function _obVal(v, p) { return typeof v === 'function' ? v(p) : uiText(v); }

function emptyStateHtml(kind, p = {}) {
  const def = EMPTY_STATES[kind];
  if (!def) throw new Error(`Unknown empty state: ${kind}`);
  const body = _obVal(def.body, p);
  const buttons = def.actions.map(([label, act, primary]) =>
    `<button type="button" class="empty-btn${primary ? ' empty-btn-primary' : ''}" ` +
    `data-empty-act="${act}" data-q="${_obEsc(p.q || '')}" onclick="emptyStateAct(this)">` +
    `${_obEsc(_obVal(label, p))}</button>`).join('');
  return `<div class="empty-state" role="status"><h2>${_obEsc(_obVal(def.title, p))}</h2>` +
    (body ? `<p>${_obEsc(body)}</p>` : '') +
    `<div class="empty-actions">${buttons}</div></div>`;
}

function emptyStateAct(el) {
  const act = el.dataset.emptyAct;
  if (act === 'add') openAddWordModal();
  else if (act === 'progress') openStats();
  else if (act === 'study') goHome();
  else if (act === 'lookup') {
    if (typeof _offlineMode !== 'undefined' && _offlineMode) return;
    headerSearchLookup(el.dataset.q);
  } else throw new Error(`Unknown empty-state action: ${act}`);
}

// Coach card of the first session (MOBILE-UX 5.1 row 6): a rough 24 s per card.
function coachCardHtml(n) {
  const minutes = Math.max(1, Math.ceil(n * 0.4));
  if (typeof uiLanguage === 'function' && uiLanguage() === 'de') {
    return `<div class="coach-card" role="status"><p>Deine erste Lerneinheit umfasst ${n} ${n === 1 ? 'Karte' : 'Karten'} und dauert etwa ${minutes === 1 ? 'eine Minute' : minutes + ' Minuten'}.</p>` +
      '<button type="button" class="empty-btn empty-btn-primary" onclick="coachStart()">Start</button></div>';
  }
  const cards = n === 1 ? '1 card' : `${n} cards`;
  const mins = minutes === 1 ? '1 minute' : `${minutes} minutes`;
  return `<div class="coach-card" role="status"><p>Your first session: ${cards}, about ${mins}.</p>` +
    `<button type="button" class="empty-btn empty-btn-primary" onclick="coachStart()">${uiText("Start")}</button></div>`;
}

// No story generation: it would spend the new account's AI budget before the first card.
function coachStart() {
  startReviewMixed(_homeAllId, 'All', true);
}

// Top of the Learn tab for a first-use account; '' when the deck list is all there is.
// Reads the cached state only (see the header comment).
function homeFirstUseHtml(allDeck) {
  const fu = window.BBM_FIRST_USE;
  if (!fu || !allDeck || !allDeck.counts) return '';
  const c = allDeck.counts;
  const due = (c.new || 0) + (c.learning || 0) + (c.review || 0);
  if (due > 0) return fu.has_reviews === false ? coachCardHtml(due) : '';
  if ((c.learning_soon || 0) > 0) return '';   // cards waiting in learning steps
  const reviewed = (typeof _retentionData !== 'undefined' && _retentionData && _retentionData.all)
    ? (_retentionData.all.total || 0) : 0;
  return emptyStateHtml('learnCaughtUp', { n: reviewed });
}

// Progress tab: nothing but the empty state while the account has no reviews at all.
function applyProgressEmptyState() {
  const view = document.getElementById('view-stats');
  if (!view) return;
  view.querySelectorAll(':scope > .empty-state').forEach(el => el.remove());
  const fu = window.BBM_FIRST_USE;
  const empty = !!fu && fu.has_reviews === false;
  Array.from(view.children).forEach(ch => { ch.style.display = empty ? 'none' : ''; });
  if (empty) view.insertAdjacentHTML('afterbegin', emptyStateHtml('progressEmpty'));
}

// "Daily limit reached": the AI budget is used up (HTTP 429, code ai_budget_exceeded).
function showLimitReached() {
  if (document.getElementById('limit-reached')) return;
  const scrim = document.createElement('div');
  scrim.id = 'limit-reached';
  scrim.className = 'sheet-scrim';
  scrim.innerHTML =
    '<section class="sheet" role="dialog" aria-modal="true" aria-labelledby="limit-reached-title">' +
    `<div class="sheet-head"><h2 id="limit-reached-title" tabindex="-1">${uiText("Daily limit reached")}</h2></div>` +
    `<div class="sheet-body"><p class="limit-text">${uiText("AI features (adding words, stories) are paused until tomorrow. You can still study.")}</p>` +
    '<button type="button" class="empty-btn empty-btn-primary limit-ok">OK</button></div></section>';
  const close = () => { motionRemove(scrim); document.removeEventListener('keydown', onKey, true); };
  const onKey = e => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
  scrim.addEventListener('click', e => {
    if (e.target === scrim || e.target.closest('.limit-ok')) close();
  });
  document.addEventListener('keydown', onKey, true);
  document.body.appendChild(scrim);
  document.getElementById('limit-reached-title').focus();
}

// ── Codex share used up (T66, HTTP 429 code codex_quota) ─────────────────────
// limits = GET /api/account/limits. -> 'none' | 'can_ask' | 'pending' | 'approved' | 'denied'
function quotaSheetState(limits) {
  const codex = limits && limits.codex;
  if (!codex || !codex.enabled) return 'none';
  const st = codex.request && codex.request.status;
  if (st === 'pending' || st === 'approved' || st === 'denied') return st;
  return 'can_ask';   // no request yet, or an expired one
}

const QUOTA_TEXT = {
  sent: 'Request sent. You can continue when Daniel says yes.',
  yes: 'Daniel said yes: more AI for today.',
  no: 'Daniel said no for today.',
};

// Sheet content for one state (static strings only, nothing from the server).
function quotaSheetHtml(state, error) {
  const askBtn = (disabled) => '<button type="button" class="empty-btn empty-btn-primary quota-ask"' +
    (disabled ? ' disabled' : '') + `>${uiText("Ask Daniel for more")}</button>`;
  let extra = '';
  if (state === 'pending') extra = '<p class="limit-text quota-status" role="status">' + uiText(QUOTA_TEXT.sent) + '</p>';
  else if (state === 'approved') extra = '<p class="limit-text quota-status" role="status">' + uiText(QUOTA_TEXT.yes) + '</p>';
  else if (state === 'denied') extra = '<p class="limit-text quota-status" role="status">' + uiText(QUOTA_TEXT.no) + '</p>';
  const err = error ? '<p class="limit-text quota-error" role="alert">' + String(error)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;') + '</p>' : '';
  const ask = (state === 'can_ask' || state === 'none' || state === 'pending') ? askBtn(state === 'pending') : '';
  return `<div class="sheet-head"><h2 id="limit-reached-title" tabindex="-1">${uiText("Daily AI share used up")}</h2></div>` +
    `<div class="sheet-body"><p class="limit-text">${uiText("You can still study.")}</p>` + extra + err +
    ask + '<button type="button" class="empty-btn limit-ok">OK</button></div>';
}

let _quotaPollTimer = null;

function quotaToast(text) {
  const el = document.createElement('div');
  el.className = 'quota-toast';
  el.setAttribute('role', 'status');
  el.textContent = text;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 6000);
}

// Poll the limits every 60 s while a request is pending (only while the page is visible).
function startQuotaPolling() {
  if (_quotaPollTimer) return;
  _quotaPollTimer = setInterval(async () => {
    if (document.visibilityState !== 'visible') return;
    let limits;
    try { limits = await api('GET', '/api/account/limits'); } catch (e) { console.warn('quota poll failed', e); return; }
    const st = quotaSheetState(limits);
    if (st === 'pending') return;
    clearInterval(_quotaPollTimer);
    _quotaPollTimer = null;
    if (st === 'approved') quotaToast(uiText(QUOTA_TEXT.yes));
    else if (st === 'denied') quotaToast(uiText(QUOTA_TEXT.no));
    const scrim = document.getElementById('limit-reached');
    if (scrim) {
      if (st === 'approved') scrim.querySelector('.limit-ok').click();
      else scrim.querySelector('.sheet').innerHTML = quotaSheetHtml(st);
    }
    if (typeof _loadAccountPage === 'function' && document.getElementById('acct-limits-body')) _loadAccountPage();
  }, 60000);
}

function showCodexQuotaSheet() {
  if (document.getElementById('limit-reached')) return;
  const scrim = document.createElement('div');
  scrim.id = 'limit-reached';
  scrim.className = 'sheet-scrim';
  const draw = (state, error) => {
    scrim.innerHTML = '<section class="sheet" role="dialog" aria-modal="true" aria-labelledby="limit-reached-title">' +
      quotaSheetHtml(state, error) + '</section>';
  };
  draw('can_ask');
  const close = () => { motionRemove(scrim); document.removeEventListener('keydown', onKey, true); };
  const onKey = e => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
  scrim.addEventListener('click', async e => {
    if (e.target === scrim || e.target.closest('.limit-ok')) { close(); return; }
    const btn = e.target.closest('.quota-ask');
    if (!btn || btn.disabled) return;
    btn.disabled = true;
    try {
      const r = await api('POST', '/api/account/quota-request');
      draw(quotaSheetState({ codex: { enabled: true, request: r.request } }));
      startQuotaPolling();
    } catch (err) {
      draw('can_ask', err.message);
    }
  });
  document.addEventListener('keydown', onKey, true);
  document.body.appendChild(scrim);
  const title = document.getElementById('limit-reached-title');
  if (title) title.focus();
  // A request may already exist today: show its state right away.
  api('GET', '/api/account/limits').then(limits => {
    const st = quotaSheetState(limits);
    if (st !== 'can_ask' && st !== 'none' && scrim.isConnected) {
      draw(st);
      if (st === 'pending') startQuotaPolling();
    }
  }).catch(err => { if (scrim.isConnected) draw('can_ask', err.message); });
}
