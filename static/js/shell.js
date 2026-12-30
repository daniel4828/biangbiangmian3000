// Mobile shell (T60, #1748; design: docs/multi-user-release/MOBILE-UX.md).
// Bottom tab bar (< 1000px), the "More" sheet behind ☰, and keyboard handling.
// Tabs call the existing open* functions, so history (navPush), the back button
// and every desktop shortcut keep working. Loaded after misc.js, before boot.js.

const _SHELL_TAB_FOR_VIEW = {
  decks: 'learn', loading: 'learn', done: 'learn',
  browse: 'words', 'word-detail': 'words', 'hanzi-detail': 'words',
  stats: 'progress', archive: 'progress',
  settings: 'me',
  ask: 'ask',
};
const _SHELL_TAB_LABEL = { learn: 'Learn', words: 'Words', dict: 'Dictionary', ask: 'Ask', progress: 'Progress', me: 'Me' };

const _shellNarrowMq = window.matchMedia('(max-width: 999.98px)');
let _shellView = 'decks';
let _shellKeyboardOpen = false;
let _shellBaseH = window.innerHeight;
let _shellBaseW = window.innerWidth;
let _shellSheet = null;      // { scrim, opener }
let _shellLastDue = null;

function _shellIsTextField(el) {
  if (!el) return false;
  if (el.isContentEditable) return true;
  if (el.tagName === 'TEXTAREA') return true;
  if (el.tagName !== 'INPUT') return false;
  return !['checkbox', 'radio', 'button', 'submit', 'range', 'file', 'color', 'image', 'reset'].includes(el.type);
}

// Keyboard open = a text field has focus AND the visible viewport shrank by
// more than a toolbar's worth. Needs visualViewport: iOS does not resize the
// layout viewport for the keyboard.
function _shellDetectKeyboard() {
  const vv = window.visualViewport;
  const h = vv ? vv.height : window.innerHeight;
  if (window.innerWidth !== _shellBaseW) { _shellBaseW = window.innerWidth; _shellBaseH = 0; }
  const focused = _shellIsTextField(document.activeElement);
  if (!focused) _shellBaseH = Math.max(h, window.innerHeight);
  else _shellBaseH = Math.max(_shellBaseH, h);
  return focused && (_shellBaseH - h) > 120;
}

function shellSyncChrome() {
  const body = document.body;
  _shellKeyboardOpen = _shellDetectKeyboard();
  const narrow = _shellNarrowMq.matches;
  const on = narrow && _shellView !== 'review' && !_shellKeyboardOpen && !body.classList.contains('onboarding');
  const wasOn = body.classList.contains('tabbar-on');
  body.classList.toggle('has-tabbar', narrow);
  body.classList.toggle('kb-open', _shellKeyboardOpen);
  body.classList.toggle('tabbar-on', on);
  // The composer's measured height changes when the bar appears or goes.
  if (on !== wasOn && typeof _hsLayout === 'function') _hsLayout();
}

// Current page in the desktop side menu (items carry data-view).
function shellSyncMenu() {
  document.querySelectorAll('#side-menu .nav-btn[data-view]').forEach(b => {
    if (b.dataset.view === _shellView) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  });
}

// Called at the end of showView().
function shellOnViewChange(name) {
  const changed = name !== _shellView;
  _shellView = name;
  // #1869: the open composer covers the tab bar, so it never follows to a new view.
  if (changed && _shellNarrowMq.matches && typeof foldSearchComposer === 'function') foldSearchComposer();
  document.body.classList.toggle('review-open', name === 'review');
  if (name !== 'review') document.body.classList.remove('hs-review-open');  // #1839
  const tab = _SHELL_TAB_FOR_VIEW[name] || null;
  document.querySelectorAll('#tabbar .tab[data-tab]').forEach(b => {
    if (b.dataset.tab === tab) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  });
  _shellSyncIndicator(tab);
  shellSyncMenu();
  shellSyncChrome();
}

// The sliding line above the current tab (#1951). While hidden it has no box,
// so it reappears in place instead of sliding in.
function _shellSyncIndicator(tab) {
  const line = document.querySelector('#tabbar .tab-indicator');
  if (!line) return;
  const i = Array.from(document.querySelectorAll('#tabbar .tab[data-tab]')).findIndex(b => b.dataset.tab === tab);
  if (i >= 0) line.style.setProperty('--i', i);
  line.hidden = i < 0;
}

// Called from renderDecks(): number of cards due now on the Learn tab.
function shellUpdateDueBadge(decks) {
  const badge = document.getElementById('tab-learn-badge');
  const btn = document.getElementById('tab-learn');
  if (!badge || !btn) return;
  const all = (decks || []).find(d => d.virtual && d.name === 'All');
  const c = all && all.counts;
  const n = c ? (c.new || 0) + (c.learning || 0) + (c.review || 0) : 0;
  _shellLastDue = n;
  const roll = !badge.hidden && n > 0;   // only from a number already on screen
  badge.hidden = n <= 0;
  rollNumber(badge, n > 99 ? '99+' : String(n), roll);
  btn.setAttribute('aria-label', n > 0 ? (uiLanguage() === 'de' ? `Lernen, ${n} ${n === 1 ? 'Karte' : 'Karten'} fällig` : `Learn, ${n} cards due`) : uiText('Learn'));
}

function _shellAnnounce(text) {
  const el = document.getElementById('shell-live');
  if (!el) return;
  el.textContent = '';
  setTimeout(() => { el.textContent = text; }, 30);
}

function shellOpenTab(tab) {
  closeMoreSheet();
  if (tab === 'learn') {
    if (_shellView === 'decks') {
      window.scrollTo(0, 0);
      document.querySelector('main').scrollTo(0, 0);
    } else goHome();
  } else if (tab === 'words') openBrowse({ status: 'all' });
  else if (tab === 'dict') location.href = '/dict';
  else if (tab === 'ask') openAsk();  // every tap starts a new chat (#1763)
  else if (tab === 'progress') openStats();
  else if (tab === 'me') openSettings();
  else throw new Error(`Unknown tab: ${tab}`);
  _shellAnnounce(uiText(_SHELL_TAB_LABEL[tab]));
}

// ── More sheet ───────────────────────────────────────────────────────────────
// Everything that is not one of the five tabs. Same entries as the desktop
// side menu (_sideMenuItems() in home.js, plus Account / Sign out in multi-user
// mode), so nothing is lost on a phone.
function openMoreSheet(opener) {
  if (_shellSheet) return;
  const scrim = document.createElement('div');
  scrim.className = 'sheet-scrim';
  scrim.innerHTML =
    '<section class="sheet" role="dialog" aria-modal="true" aria-labelledby="more-sheet-title">' +
    `<div class="sheet-head"><h2 id="more-sheet-title" tabindex="-1">${uiText("More")}</h2>` +
    `<button type="button" class="sheet-close">${uiText("Close")}</button></div>` +
    '<div class="sheet-body"><div class="sheet-list">' + _sideMenuItems() + '</div></div></section>';
  scrim.addEventListener('click', e => {
    if (e.target === scrim || e.target.closest('.sheet-close') || e.target.closest('.nav-btn')) closeMoreSheet();
  });
  document.body.appendChild(scrim);
  ['main', 'header', '#tabbar'].forEach(sel => {
    const el = document.querySelector(sel);
    if (el) el.inert = true;
  });
  _shellSheet = { scrim, opener: opener || document.activeElement };
  document.getElementById('more-sheet-title').focus();
}

function closeMoreSheet() {
  if (!_shellSheet) return;
  const { scrim, opener } = _shellSheet;
  _shellSheet = null;
  motionRemove(scrim);
  ['main', 'header', '#tabbar'].forEach(sel => {
    const el = document.querySelector(sel);
    if (el) el.inert = false;
  });
  // Don't pull focus back if the chosen entry opened a dialog of its own.
  const a = document.activeElement;
  if ((!a || a === document.body) && opener && opener.isConnected) opener.focus();
}

document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && _shellSheet) {
    e.preventDefault();
    e.stopImmediatePropagation();
    closeMoreSheet();
  }
}, true);

// ── Wiring ───────────────────────────────────────────────────────────────────
document.querySelectorAll('#tabbar .tab[data-tab]').forEach(b => {
  b.addEventListener('click', () => shellOpenTab(b.dataset.tab));
});
['focusin', 'focusout'].forEach(t => document.addEventListener(t, () => setTimeout(shellSyncChrome, 0)));
window.addEventListener('resize', shellSyncChrome);
window.addEventListener('orientationchange', () => { _shellBaseH = 0; setTimeout(shellSyncChrome, 150); });
if (window.visualViewport) {
  visualViewport.addEventListener('resize', shellSyncChrome);
}
if (_shellNarrowMq.addEventListener) _shellNarrowMq.addEventListener('change', shellSyncChrome);
shellSyncChrome();
