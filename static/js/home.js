

// ── Deck list ───────────────────────────────────────────────────────────────
// keepView: refresh the deck data in place without switching to the home view.
// Background work (adding a word during a review, #695) needs the due counts
// updated, but must never yank the user out of whatever they are doing.
// ── Instant home (#1821) ─────────────────────────────────────────────────────
// The deck list used to wait behind a full-screen "Loading decks…" for two
// rounds of requests (/api/langs etc., then /api/decks, which counts every due
// card). Now the last list is kept in localStorage and shown at once, with its
// numbers dimmed and a small spinner until the fresh counts arrive. The cache
// is account state: initAccountState() wipes it when the account changes.
const _HOME_CACHE_KEY = 'homeDecksCache';

function _saveHomeCache(data) {
  try { localStorage.setItem(_HOME_CACHE_KEY, JSON.stringify(data)); }
  catch (e) { console.warn('home cache not saved', e); }   // quota/private mode: next start just loads
}

function _readHomeCache() {
  try {
    const c = JSON.parse(localStorage.getItem(_HOME_CACHE_KEY) || 'null');
    return c && Array.isArray(c.decks) && Array.isArray(c.langs) ? c : null;
  } catch (e) {
    console.warn('home cache unreadable', e);
    return null;
  }
}

// First load without a cache: three deck groups in the real row structure.
function _homeSkeletonHtml() {
  const bar = w => `<span class="sk-line" style="width:${w}px"></span>`;
  const pill = '<span class="cat-pill sk-pill"><span class="sk-line"></span></span>';
  const row = `<div class="home-group"><div class="tree-row tree-parent sk-row">
    <span class="tree-toggle"></span>
    <span class="tree-name-wrap"><span class="tree-name">${bar(96)}</span><span class="deck-regen-btn sk-hidden"></span></span>
    <span class="deck-counts">${bar(56)}</span>
    <div class="cat-pills-row">${pill.repeat(3)}</div>
  </div></div>`;
  return `<div class="home-toolbar"><span class="deck-sort-btn deck-sort-icon sk-hidden">${uiIcon('sort', 16)}</span></div>
    <div class="tree-card filtered-tree-card" aria-busy="true"><span class="shell-sr" role="status">${uiText("Loading decks…")}</span>${row.repeat(3)}</div>`;
}

// Shows the cached list (stale) or, with no cache, the logo and a skeleton where
// the list will be. Returns true when the decks view is on screen.
function showHomeFromCache() {
  const view = document.getElementById('view-decks');
  if (!view) return false;
  const c = _readHomeCache();
  if (c) {
    _availableLangs = c.langs.length ? c.langs : ['zh'];
    _langsInUse = c.langsInUse && c.langsInUse.length ? c.langsInUse : _availableLangs.slice();
    _offlineMode = !!c.offline;
    if (c.catOrder && !_catOrder) _catOrder = c.catOrder;
    _retentionData = c.retention || null;
    _cachedDecks = c.decks;
    _homeDecks = c.decks;
    try {
      renderDecks(c.decks);
    } catch (e) {
      console.warn('cached home could not be drawn', e);
      return false;
    }
  } else {
    view.innerHTML = _homeBrandHtml() + _homeSkeletonHtml();
  }
  view.classList.add('home-stale');
  showView('decks');
  return true;
}

async function loadDecks({ keepView = false } = {}) {
  // Already on the home screen (e.g. back from a review): refresh in place.
  const onHome = document.getElementById('view-decks')?.style.display === 'block';
  if (!keepView && !onHome) {
    if (!showHomeFromCache()) setLoading(uiText('Loading decks…'));
  } else if (!keepView) {
    document.getElementById('view-decks').classList.add('home-stale');
  }
  try {
    const [langs, mode, ls] = await Promise.all([
      api('GET', '/api/langs').catch(() => ['zh']),
      api('GET', '/api/mode').catch(() => ({ offline: false })),
      api('GET', '/api/lang-settings').catch(() => null),
      // T62: first-use facts (no cards / no reviews) for the empty states.
      refreshFirstUseState().catch(e => { console.warn('first-use state unavailable', e); }),
      loadCatOrder(),  // #1765: pill order follows the card priority
    ]);
    _availableLangs = langs && langs.length ? langs : ['zh'];
    _renderHeaderSearchLang();
    _langsInUse = (ls && ls.in_use && ls.in_use.length) ? ls.in_use : _availableLangs.slice();
    _offlineMode = !!(mode && mode.offline);
    _localMode = !!(mode && mode.local);
    const syncBtn = document.getElementById('sync-btn');
    if (syncBtn) syncBtn.style.display = _localMode ? '' : 'none';
    _renderOfflineBanner();
    _startModePolling();
    // Only scope requests to the active tab once there's more than one language
    // in use — keeps a pure-Chinese install byte-identical to pre-#436 behavior.
    // Home is unscoped since #1390: one page, one deck per language.
    const langParam = '';
    const [decks, retention] = await Promise.all([
      api('GET', `/api/decks?unfinished_scope=${_unfinishedScope}${langParam}`),
      api('GET', `/api/retention?days=0${langParam}`).catch(() => null),
    ]);
    _cachedDecks = decks;
    _homeDecks = decks;
    _retentionData = retention;
    _deckLangById = {};
    for (const d of flatten(decks)) {
      if (d.id != null) _deckLangById[d.id] = d.lang || 'zh';
    }
    renderDecks(decks);
    document.getElementById('view-decks').classList.remove('home-stale');
    if (!(window.BBM_FIRST_USE && window.BBM_FIRST_USE.has_cards === false)) {
      _saveHomeCache({ langs: _availableLangs, langsInUse: _langsInUse, offline: _offlineMode,
                       catOrder: _catOrder, decks, retention });
    }
    if (!keepView) showView('decks');
  } catch (e) {
    document.getElementById('view-decks')?.classList.remove('home-stale');
    // A background refresh failing is not worth an error screen — the user
    // never asked for it, and the banner already reports the word's outcome.
    if (keepView) { console.warn('background deck refresh failed', e); return; }
    showError(uiText('Could not load decks:') + ' ' + e.message);
    showView('decks');
  }
}

// Tab bar shown above the deck list — only when more than one language is in
// use (issue #436). Selecting a tab re-scopes the whole home page: deck tree,
// All-deck aggregation, unfinished cards, and the stats charts.
// They live in the header (#816) rather than in the page body, because the
// language is application-wide state — dictionary, add-word and story modes all
// follow it — so it belongs next to the app title, above everything it scopes.
const _LANG_TAB_LABELS = { zh: '中文', fr: 'Français', es: 'Español', en: 'English' };

// Each language gets its own accent colour (#824), carried by body[data-lang] so
// the header's bottom rule is tinted in *every* view — the tab bar itself only
// shows on two of them, but "which language am I in" matters during review too.
// Single-language users get no attribute at all, and so the original grey rule.
function _applyLangTheme() {
  const body = document.body;
  if (!body) return;
  if (_availableLangs.length <= 1 || (_currentView === 'review' && _multiLangSession)) {
    delete body.dataset.lang;
  } else {
    body.dataset.lang = activeLang();
  }
}

function _renderHeaderLangTabs() {
  _applyLangTheme();  // the header language tabs were removed in #1761
}

function flatten(nodes, depth = 0) {
  return nodes.flatMap(n => [{ ...n, _depth: depth }, ...flatten(n.children || [], depth + 1)]);
}

// Which of the three categories are switched on anywhere (#869). A category
// turned off in every deck's preset must leave no trace in the UI — a "创 0·0·0"
// tile or an empty "Creating" chart tab is noise about something that cannot
// happen. Any deck having it on counts as on; virtual decks (Unfinished) carry
// none of these fields and are skipped.
//
// Before /api/decks has answered we report everything as enabled: showing one
// tile too many for a second beats blanking the UI on missing data.
function _enabledCategories() {
  const all = { reading: true, listening: true, creating: true };
  if (!_cachedDecks) return all;
  const decks = flatten(_cachedDecks).filter(d => d.reading_enabled !== undefined);
  if (!decks.length) return all;
  return {
    reading:   decks.some(d => d.reading_enabled),
    listening: decks.some(d => d.listening_enabled),
    creating:  decks.some(d => d.creating_enabled),
  };
}

// Direct category-leaf children of a deck keyed by category
function getCategoryLeaves(deck) {
  const map = {};
  for (const child of (deck.children || [])) {
    if (child.category && (!child.children || child.children.length === 0)) {
      map[child.category] = child;
    }
  }
  return map;
}

// All category-leaf decks anywhere under this deck (recursive)
function getDeepCategoryLeaves(deck) {
  const result = [];
  for (const child of (deck.children || [])) {
    if (child.category && (!child.children || child.children.length === 0)) {
      result.push(child);
    } else {
      result.push(...getDeepCategoryLeaves(child));
    }
  }
  return result;
}

// ── Retention rate helpers ────────────────────────────────────────────────────

function _formatRR(val) {
  if (val === null) return '—';
  return Math.round(val * 100) + '%';
}

function _mixNewBtn(deckId, override) {
  const icons = { mixed: '⇄', reviews_first: '↓', new_first: '↑' };
  const titles = {
    mixed:        'Override: mixed (click → after reviews)',
    reviews_first:'Override: new after reviews (click → new before reviews)',
    new_first:    'Override: new before reviews (click → no override)',
    null:         'No override — using deck setting (click → mixed)',
  };
  const icon  = icons[override] || '⇄';
  const title = titles[override ?? 'null'] || titles['null'];
  const cls   = override ? 'mix-new-btn mix-on' : 'mix-new-btn';
  return `<button class="${cls}" onclick="event.stopPropagation();toggleMixNew(${deckId})" title="${title}">${icon}</button>`;
}

// Compute RR for a deck (structural or leaf) using cached _retentionData
function _calcDeckRR(deck) {
  if (!_retentionData?.by_deck) return { overall: null, by_category: {} };
  const leaves = deck.category
    ? [deck]
    : getDeepCategoryLeaves(deck);

  let totalC = 0, totalT = 0;
  const byCat = {};

  for (const leaf of leaves) {
    const d = _retentionData.by_deck[leaf.id];
    if (!d) continue;
    totalC += d.correct;
    totalT += d.total;
    const cat = leaf.category;
    if (cat) {
      if (!byCat[cat]) byCat[cat] = { c: 0, t: 0 };
      byCat[cat].c += d.correct;
      byCat[cat].t += d.total;
    }
  }

  const overall = totalT > 0 ? totalC / totalT : null;
  const by_category = {};
  for (const [cat, v] of Object.entries(byCat)) {
    by_category[cat] = v.t > 0 ? v.c / v.t : null;
  }
  return { overall, total: totalT, by_category };
}

// Build tooltip text for a deck's RR
function _rrTooltip(rr) {
  const lines = [`${uiText("Today's retention:")} ${_formatRR(rr.overall)} (${rr.total ?? 0} ${uiText('reviews')})`];
  const LABELS = { reading: 'R', listening: 'L', creating: 'C' };
  for (const [cat, val] of Object.entries(rr.by_category)) {
    lines.push(`${LABELS[cat] ?? cat}: ${_formatRR(val)}`);
  }
  return lines.join(' · ');
}

// Update the RR badge in the review header
function _updateReviewRRBadge(deckOrId) {
  const badge = document.getElementById('review-rr-badge');
  if (!_retentionData) return;
  let rr;
  if (typeof deckOrId === 'object') {
    rr = _calcDeckRR(deckOrId);
  } else {
    const deck = _findDeckInTree(_cachedDecks, deckOrId);
    if (!deck) { if (badge) badge.style.display = 'none'; _clearCatRRSpans(); return; }
    rr = _calcDeckRR(deck);
  }
  // Overall badge
  if (badge) {
    // #1804: two lines like the 创/听 counters: small label, coloured value.
    const tone = rr.overall === null ? '' : rr.overall >= 0.9 ? ' rr-high' : rr.overall >= 0.8 ? ' rr-mid' : ' rr-low';
    badge.innerHTML = `<span class="hs-label">RR</span><span class="hs-val${tone}">${_formatRR(rr.overall)}</span>`;
    badge.className = 'review-rr-badge' + (rr.overall === null ? ' rr-no-data' : '');
    badge.title = rr.overall === null ? uiText('No reviews yet today') : _rrTooltip(rr);
    badge.style.display = '';
  }
  // Per-category spans
  const MAP = { reading: 'r', listening: 'l', creating: 'c' };
  for (const [cat, key] of Object.entries(MAP)) {
    const el = document.getElementById(`cnt-${key}-rr`);
    if (!el) continue;
    const val = rr.by_category[cat] ?? null;
    el.textContent = _formatRR(val);
    el.className = 'cnt-cat-rr';
  }
}

function _clearCatRRSpans() {
  for (const key of ['r', 'l', 'c']) {
    const el = document.getElementById(`cnt-${key}-rr`);
    if (el) { el.textContent = ''; el.className = 'cnt-cat-rr'; }
  }
}

function _findDeckInTree(nodes, id) {
  for (const n of (nodes || [])) {
    if (n.id === id) return n;
    const found = _findDeckInTree(n.children, id);
    if (found) return found;
  }
  return null;
}

// Aggregate counts for one category from all deep leaves
function aggregateCounts(deck, category) {
  // Server-side per-category counts already apply the parent's new/day cap (#1595).
  const sc = deck.cat_counts && deck.cat_counts[category];
  if (sc) return { new: sc.new || 0, learning: sc.learning || 0, review: sc.review || 0, learning_soon: sc.learning_soon || 0 };
  const leaves = getDeepCategoryLeaves(deck).filter(l => l.category === category);
  const agg = { new: 0, learning: 0, review: 0, learning_soon: 0 };
  for (const l of leaves) for (const k of ['new', 'learning', 'review', 'learning_soon']) agg[k] += (l.counts || {})[k] || 0;
  return agg;
}

// Cards you just rated Again sit in the 1m/10m steps and are not due *right
// now*, so the backend keeps them out of `learning` (which several server-side
// checks read as "due this second") and reports them separately as
// `learning_soon`. The 1d/3d steps are deliberately not in it: they are tomorrow.
//
// They used to be summed into the orange learning number (#844: a counter that
// drops to 0 right after pressing Again reads like the card was lost), but that
// number then claims work that isn't available — the deck says 6 and opens
// straight into the "nothing to do, wait" screen (#1032). So they get their own
// small subscript next to it (#1789, was a ⏳/clock badge): still on screen,
// just marked as pending instead of reviewable.
function lrnHtml(c) {
  const soon = (c?.learning_soon || 0);
  // One inline wrapper, so a flex row's gap never lands between the number and
  // its subscript (#1794: they sat apart in the All / language rows).
  return `<span class="n-lrn-wrap"><span class="n-lrn">${c?.learning || 0}</span>`
       + `<sub class="n-soon${soon ? '' : ' n-soon-zero'}" title="${soon} ${uiText('in a learning step, not due yet')}">${soon}</sub></span>`;
}

// Same split for the review-screen counters (fixed elements, so the ⏳ badge is
// its own sibling span rather than markup): the orange number is what's
// reviewable now, the ⏳ is what's still waiting in a learning step.
function setLrnCounter(numId, soonId, c, animate = false) {
  const num = document.getElementById(numId);
  const soonEl = document.getElementById(soonId);
  if (num) rollNumber(num, c?.learning || 0, animate);
  if (soonEl) {
    const soon = c?.learning_soon || 0;
    // Always shown, 0 included, so the layout never jumps (#1789).
    rollNumber(soonEl, soon, animate);
    soonEl.classList.toggle('n-soon-zero', !soon);
    soonEl.title = `${soon} ${uiText('in a learning step, not due yet')}`;
  }
}

function countHtml(c) {
  return `<span class="n-new">${c.new}</span> ${lrnHtml(c)} <span class="n-rev">${c.review}</span>`;
}


// Compute RR for a list of leaf deck objects (using cached _retentionData)
function _leavesRR(leaves) {
  if (!_retentionData?.by_deck) return null;
  let c = 0, t = 0;
  for (const l of leaves) {
    const d = _retentionData.by_deck[l.id];
    if (d) { c += d.correct; t += d.total; }
  }
  return t > 0 ? c / t : null;
}

function _catRRSpan(val) {
  const cls = val === null ? 'rr-none' : '';
  const txt = val === null ? '—' : _formatRR(val);
  return `<span class="cat-pill-rr ${cls}">${txt}</span>`;
}

// One category pill: pill (review) + gear (the ⚡ speed button was removed, #1756)
// (options) + regen (issue #857 — regenerate just this category's story). Shared
// by both branches of buildCategoryButtons below — they used to carry two
// almost-identical copies of this template (one keyed on a leaf id, one on the
// aggregating deck's id), which meant every future addition (like this ↺
// button) had to be pasted in twice.
function _catPillGroup(id, cat, label, safeName, c, allSusp, noStory, rr) {
  const pillClass = allSusp ? 'cat-pill cat-pill-dimmed' : 'cat-pill';
  // Hidden for no_story categories (nothing to regenerate) and offline (the
  // regeneration is an AI call, so it can only fail — same reasoning as the
  // deck-level ↺ and the review header's ↺, #612).
  const regenBtn = (!noStory && !_offlineMode)
    ? `<button class="cat-pill-regen" onclick="event.stopPropagation();regenerateStoryFromList(${id},'${cat}')" title="Regenerate ${label} story" aria-label="Regenerate ${label} story">${uiIcon('rotate-ccw', 13)}</button>`
    : '';
  return `<span class="cat-pill-wrap"><button class="${pillClass}" onclick="event.stopPropagation();startReview(${id},'${cat}','${safeName}',${!!noStory})"><span class="cat-pill-label">${label}</span><span class="cat-pill-counts">${countHtml(c)}</span>${_catRRSpan(rr)}</button><button class="cat-pill-gear" onclick="event.stopPropagation();openOptions(${id},'${cat}')" title="${uiText("Options")}" aria-label="${uiText("Options")}">${uiIcon('gear', 15)}</button>${regenBtn}</span>`;
}

// Build 3 inline pills (L/R/C) for any deck. Uses direct cat leaves if present, else aggregates.
function buildCategoryButtons(deck) {
  // #1765: left to right = the language's card priority (Settings), then drop
  // any category the deck's preset disables.
  const CATS = catDisplayOrder(deck.lang || activeLang())
    .filter(c => deck[`${c}_enabled`] !== 0);
  const LABELS = { listening: 'L', reading: 'R', creating: 'C' };
  const catLeaves = getCategoryLeaves(deck);
  const safeName  = deck.name.replace(/'/g, "\\'");
  return CATS.map(cat => {
    const label = LABELS[cat];
    const leaf = catLeaves[cat];
    if (leaf) {
      const c = leaf.counts || { new: 0, learning: 0, review: 0 };
      const allSusp = !!leaf.all_suspended;
      const rr = _leavesRR([leaf]);
      return _catPillGroup(leaf.id, cat, label, safeName, c, allSusp, leaf.no_story || wordsOnlyEnabled(deck.lang), rr);
    }
    const c = aggregateCounts(deck, cat);
    const hasCards = getDeepCategoryLeaves(deck).some(l => l.category === cat);
    if (!hasCards) return `<button class="cat-pill" disabled><span class="cat-pill-label">${label}</span><span class="cat-pill-counts"><span class="n-zero">—</span></span></button>`;
    const leaves = getDeepCategoryLeaves(deck).filter(l => l.category === cat);
    const allSusp = leaves.length > 0 && leaves.every(l => !!l.all_suspended);
    const rr = _leavesRR(leaves);
    return _catPillGroup(deck.id, cat, label, safeName, c, allSusp, deck.no_story || wordsOnlyEnabled(deck.lang), rr);
  }).join('');
}

// Side menu (#1393): the navigation tiles moved off the home page into a
// left menu — always visible on wide screens, a drawer on phones (☰ or swipe
// from the left edge to the right; swipe left or tap outside to close).
const _SIDE_MENU_ITEMS = `
<a class="nav-btn" href="/dict">${uiText("Dictionary")}</a>
      <button class="nav-btn" data-view="ask" onclick="openAsk()">${uiText("Ask")}</button>
      <button class="nav-btn" onclick="openRandomWords()">${uiText("Random words")}</button>
      <button class="nav-btn" data-view="browse" onclick="openBrowse()" title="${uiText("Shortcut: B")}">${uiText("Browse cards")}</button>
      <button class="nav-btn" data-view="stats" onclick="openStats()">${uiText("Stats")}</button>
      <button class="nav-btn" data-view="archive" onclick="openArchive()">${uiText("Archive")}</button>
      <button class="nav-btn" data-view="settings" onclick="openSettings()">${uiText("Settings")}</button>
      <button class="nav-btn" onclick="openCostModal()">${uiText("API costs")}</button>
      <button class="nav-btn" onclick="openImportModal()" title="Shortcut: ⌘I">${uiText("Import")}</button>
      <button class="nav-btn" onclick="openQuickAddCard()" title="${uiText("Shortcut: A")}">${uiText("Add card")}</button>
      <button class="nav-btn" onclick="createDeck()">${uiText("New deck")}</button>
      <button class="nav-btn" onclick="openTrash()">${uiText("Trash")}</button>`;

// T42: Account and Sign out exist in multi-user mode only. window.BBM_ACCOUNT
// is set at boot (account.js) before the menu is built.
function _sideMenuItems() {
  if (!window.BBM_ACCOUNT) return _SIDE_MENU_ITEMS;
  const usage = window.BBM_ACCOUNT.is_admin ? `
      <button class="nav-btn" onclick="openSettings(); openSettingsPage('usage')">${uiText("AI usage")}</button>` : '';
  return _SIDE_MENU_ITEMS + usage + `
      <button class="nav-btn" onclick="openSettings(); openSettingsPage('account')">${uiText("Account")}</button>
      <button class="nav-btn" onclick="logout()">${uiText("Sign out")}</button>`;
}

function _ensureSideMenu() {
  if (document.getElementById('side-menu')) return;
  const nav = document.createElement('nav');
  nav.id = 'side-menu';
  nav.setAttribute('aria-label', uiText('Menu'));
  nav.innerHTML = '<div class="side-menu-items">' + _sideMenuItems() + '</div>';
  nav.addEventListener('click', e => { if (e.target.closest('.nav-btn')) closeSideMenu(); });
  const backdrop = document.createElement('div');
  backdrop.id = 'side-menu-backdrop';
  backdrop.onclick = closeSideMenu;
  document.body.append(nav, backdrop);
  document.body.classList.add('has-side-menu');
  if (typeof shellSyncMenu === 'function') shellSyncMenu();
  try {
    if (localStorage.getItem('sideMenuCollapsed') === '1') document.body.classList.add('side-menu-collapsed');
  } catch {}
  // T60: the edge swipes (open the menu, toggle the composer) are gone. They
  // fought the OS back gesture; the tab bar and the "More" sheet replace the
  // drawer, and the composer has its › button and edge tab.
  _initSearchComposerToggle();
}

// The floating search composer can be tucked away to the right at every width
// via the › button; a small tab on the right edge brings it back. #1763 had
// replaced it on phones with the Ask tab; #1834 brought it back (quicker than
// a full page). #1869: the open composer floats at the very bottom, in front of
// the tab bar, and morphs out of / back into the edge tab. Because it covers the
// navigation it starts folded on phones (every load and view change); only wide
// screens remember the state in localStorage.searchComposerHidden.

let _hsMorph = null;  // { anims, icon } while the composer is morphing

function _endComposerMorph() {
  if (_hsMorph) {
    _hsMorph.anims.forEach(a => a.cancel());
    _hsMorph.icon?.remove();
    _hsMorph = null;
  }
  document.body.classList.remove('hs-morphing');
  document.getElementById('header-search-wrap')?.style.removeProperty('--hs-morph-w');
  if (typeof _hsLayout === 'function') _hsLayout();
}

// Animates the composer between the edge tab and its resting box. `apply` is
// the synchronous class switch that opens or closes it.
function _composerMorph(open, apply) {
  const wrap = document.getElementById('header-search-wrap');
  const tab = document.getElementById('hs-edge-tab');
  if (!wrap || !tab || wrap.closest('#ra-fs-search-slot') || !wrap.animate
      || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    if (_hsMorph) _endComposerMorph();
    apply();
    return;
  }
  // Start where the composer is right now if a morph is being reversed.
  let from, fromRadius;
  if (_hsMorph) {
    from = wrap.getBoundingClientRect();
    fromRadius = getComputedStyle(wrap).borderRadius;
    _endComposerMorph();
  } else {
    from = (open ? tab : wrap).getBoundingClientRect();
  }
  apply();
  document.body.classList.add('hs-morphing');
  const rest = wrap.getBoundingClientRect();
  const cs = getComputedStyle(wrap);
  const to = open ? rest : tab.getBoundingClientRect();
  if ([from, to, rest].some(r => !r.width || !r.height)) { _endComposerMorph(); return; }
  const csLeft = parseFloat(cs.left), csRight = parseFloat(cs.right), csBottom = parseFloat(cs.bottom);
  // Keyboard offset stays a live variable: in review the box opens focused, so
  // the keyboard can come up mid-animation (#1875).
  const kb = parseFloat(document.documentElement.style.getPropertyValue('--kb-offset')) || 0;
  // Offsets relative to the resting box, not window.innerHeight: in an iOS
  // home-screen app innerHeight and the fixed-position viewport can differ.
  const box = r => ({
    left: `${csLeft + (r.left - rest.left)}px`,
    right: `${csRight + (rest.right - r.right)}px`,
    bottom: `calc(var(--kb-offset, 0px) + ${csBottom - kb + (rest.bottom - r.bottom)}px)`,
    height: `${r.height}px`,
  });
  // Inner rows keep their final width while the box grows, so nothing rewraps.
  const inner = rest.width - ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth']
    .reduce((sum, p) => sum + parseFloat(cs[p]), 0);
  wrap.style.setProperty('--hs-morph-w', `${inner}px`);

  const a = box(from), b = box(to);
  const tabRadius = '14px 0px 0px 14px', cardRadius = '26px 26px 26px 26px';
  const anims = [];
  const run = (el, frames, duration, easing = 'linear') => {
    if (el) anims.push(el.animate(frames, { duration, easing, fill: 'both' }));
  };
  run(wrap, [{ left: a.left, right: a.right }, { left: b.left, right: b.right }],
    open ? 380 : 340, open ? 'cubic-bezier(.2,.9,.25,1)' : 'cubic-bezier(.5,0,.2,1)');
  // Opening overshoots a little as it lands at the bottom.
  run(wrap, [{ bottom: a.bottom, height: a.height }, { bottom: b.bottom, height: b.height }],
    open ? 460 : 300, open ? 'cubic-bezier(.3,1.3,.45,1)' : 'cubic-bezier(.4,0,.2,1)');
  run(wrap, [{ borderRadius: fromRadius || (open ? tabRadius : cardRadius) },
    { borderRadius: open ? cardRadius : tabRadius }], open ? 380 : 340);
  wrap.querySelectorAll('.hs-input-row, .hs-toolbar').forEach(row => {
    if (open) run(row, [{ opacity: 0, offset: 0 }, { opacity: 0, offset: .3 }, { opacity: 1, offset: 1 }], 380);
    else run(row, [{ opacity: 1 }, { opacity: 0 }], 160);
  });
  // A copy of the tab's magnifier rides along, so the tab seems to become the box.
  let icon = null;
  const svg = tab.querySelector('svg');
  if (svg) {
    icon = document.createElement('span');
    icon.className = 'hs-morph-icon';
    icon.setAttribute('aria-hidden', 'true');
    icon.appendChild(svg.cloneNode(true));
    wrap.appendChild(icon);
    if (open) run(icon, [{ opacity: 1 }, { opacity: 0 }], 160);
    else run(icon, [{ opacity: 0, offset: 0 }, { opacity: 0, offset: .55 }, { opacity: 1, offset: 1 }], 340);
  }
  const morph = { anims, icon };
  _hsMorph = morph;
  // A rejected `finished` means the animation was cancelled because a newer
  // morph (or a fold) replaced this one, which has already cleaned up.
  Promise.all(anims.map(x => x.finished)).then(() => {
    if (_hsMorph === morph) _endComposerMorph();
  }, () => {});
}

// Back to the default folded state, without animation. An open composer covers
// the tab bar on phones, so it must not stay open across loads or view changes:
// there would be no navigation. Must not depend on the edge tab existing yet.
function foldSearchComposer() {
  if (_hsMorph) _endComposerMorph();
  if (_isNarrow()) {
    document.body.classList.add('hs-hidden');
    closeHeaderSearchPanel();
    return;
  }
  let hidden = false;
  try { hidden = localStorage.getItem('searchComposerHidden') === '1'; } catch {}
  document.body.classList.toggle('hs-hidden', hidden);
}

function _isNarrow() { return !window.matchMedia('(min-width: 1000px)').matches; }
function _initSearchComposerToggle() {
  if (document.getElementById('hs-edge-tab')) return;
  const tab = document.createElement('button');
  tab.id = 'hs-edge-tab';
  tab.type = 'button';
  tab.setAttribute('aria-label', uiText('Show search'));
  tab.title = uiText('Show search');
  tab.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>';
  tab.onclick = () => {
    // #1839: in review on touch screens the composer is folded away on its own
    // (it would cover the card); the tab opens it for this review only.
    if (_hsReviewFolds()) { _setReviewComposerOpen(true); return; }
    setSearchComposerHidden(false);
  };
  document.body.appendChild(tab);
  foldSearchComposer();
  // Crossing the wide breakpoint switches between the two default states.
  const wide = window.matchMedia('(min-width: 1000px)');
  if (wide.addEventListener) wide.addEventListener('change', foldSearchComposer);
}
function _hsReviewFolds() {
  return document.body.classList.contains('review-open') && window.matchMedia('(pointer: coarse)').matches;
}
function _setReviewComposerOpen(open) {
  if (document.body.classList.contains('hs-review-open') !== open) {
    _composerMorph(open, () => document.body.classList.toggle('hs-review-open', open));
  }
  const inp = _headerSearchInput();
  if (!inp) return;
  // Stays synchronous: iOS only opens the keyboard inside the tap gesture.
  if (open) inp.focus();
  else if (document.activeElement === inp) inp.blur();
}
function setSearchComposerHidden(hidden) {
  if (hidden) closeHeaderSearchPanel();
  if (document.body.classList.contains('hs-hidden') !== hidden) {
    _composerMorph(!hidden, () => document.body.classList.toggle('hs-hidden', hidden));
  }
  if (!_isNarrow()) {
    try { localStorage.setItem('searchComposerHidden', hidden ? '1' : '0'); } catch {}
  }
  if (hidden) {
    const inp = _headerSearchInput();
    if (inp && document.activeElement === inp) inp.blur();
  }
}
function toggleSearchComposer() {
  setSearchComposerHidden(!document.body.classList.contains('hs-hidden'));
}
// Below 1000px there is no drawer any more: the same entries live in the
// "More" sheet (shell.js).
function openSideMenu() {
  _ensureSideMenu();
  if (_isNarrow()) { openMoreSheet(document.getElementById('side-menu-btn')); return; }
  document.body.classList.add('side-menu-open');
}
function closeSideMenu() { document.body.classList.remove('side-menu-open'); }
function toggleSideMenu() {
  if (_isNarrow() && typeof _shellSheet !== 'undefined' && _shellSheet) { closeMoreSheet(); return; }
  document.body.classList.contains('side-menu-open') ? closeSideMenu() : openSideMenu();
}
// ⌘B: on wide screens the menu is docked, so fold it away / bring it back
// (remembered per browser); on phones it is a drawer, so open/close that.
function toggleSideMenuCollapsed() {
  _ensureSideMenu();
  if (!window.matchMedia('(min-width: 1000px)').matches) { toggleSideMenu(); return; }
  const collapsed = document.body.classList.toggle('side-menu-collapsed');
  try { localStorage.setItem('sideMenuCollapsed', collapsed ? '1' : '0'); } catch {}
}

// "Unfinished Cards" row on the home page: off unless switched on.
function homeUnfinishedEnabled() {
  try { return localStorage.getItem('homeUnfinished') === '1'; } catch { return false; }
}
function setHomeUnfinishedEnabled(on) {
  try { localStorage.setItem('homeUnfinished', on ? '1' : '0'); } catch {}
  if (_homeDecks) renderDecks(_homeDecks);
}

function _homeBrandHtml() {
  return `<div class="home-brand" aria-hidden="true"><img src="/static/logo.svg" alt="" width="72" height="72"><span>biangbiangmian3000</span></div>`;
}

// Click on a deck row does what its name does; the row's own controls don't.
function _rowClick(event, fn) {
  if (event.target.closest('button, a, input, .tree-toggle, .cat-pills-row, .deck-menu-wrap')) return;
  if (document.getElementById('deck-menu')) return;  // this click only closes the open menu
  fn();
}

function renderDecks(decks) {
  _ensureSideMenu();
  if (typeof shellUpdateDueBadge === 'function') shellUpdateDueBadge(decks);

  const virtualDecks = decks.filter(d => d.virtual);
  const allDeck = virtualDecks.find(d => d.name === 'All');
  // Real decks live as children of the "All" virtual deck
  const allChildren = allDeck ? (allDeck.children || []) : decks.filter(d => !d.virtual);
  const regularDecks = allChildren.filter(d => d.name !== 'Default');

  // ── Filtered Decks section ────────────────────────────────────────────────
  let filteredHtml = '';

  for (const vd of virtualDecks) {
    if (vd.id === 'unfinished' && homeUnfinishedEnabled()) {
      const c = vd.counts;
      const total = (c.new || 0) + (c.learning || 0) + (c.review || 0);
      filteredHtml += `
        <div class="home-group">
        <div class="filtered-row unfinished-entry" data-row role="button" tabindex="0" onclick="openUnfinishedModal()">
          <span class="filtered-name">${uiText(vd.name)}</span>
          <span class="filtered-count">${total}</span>
        </div>
        </div>`;
    }
  }

  if (allDeck) {
    _homeAllId = allDeck.id;
    filteredHtml += _homeLanguageRows(allDeck, regularDecks);
  }
  const deckSortMode = localStorage.getItem('deckSortMode') || 'name';
  const sortLabel = deckSortMode === 'due' ? uiText('Sort: Due ↓') : deckSortMode === 'name-desc' ? uiText('Sort: Z→A') : uiText('Sort: A→Z');
  const sortToolbar = `<div class="home-toolbar"><button class="deck-sort-btn deck-sort-icon" onclick="toggleDeckSort()" title="${sortLabel}" aria-label="${sortLabel}">${uiIcon('sort', 16)}</button></div>`;
  let filteredSection = '';
  if (filteredHtml) {
    filteredSection = `${sortToolbar}<div class="tree-card filtered-tree-card">${filteredHtml}</div>`;
  }

  // ── Regular Decks section ─────────────────────────────────────────────────
  // Everything lives inside a language deck now (#1390); only decks that
  // are not attached to the All root (none in practice) are listed here.
  const regularHtml = allDeck ? '' : renderDeckRows(regularDecks, 0, deckSortMode);
  let regularSection = '';
  if (regularHtml.trim()) {
    regularSection = `${sortToolbar}<div class="tree-card">${regularHtml}</div>`;
  }

  // T62: first-use states. An account with no cards gets the empty state instead of
  // the deck list. The calendar heatmap and the evolution chart no longer live
  // here: they moved to the Progress page (#1764, see openStats), so the home
  // page is purely the learning page.
  const firstUse = window.BBM_FIRST_USE || null;
  if (firstUse && firstUse.has_cards === false) {
    document.getElementById('view-decks').innerHTML = emptyStateHtml('learnNoWords');
    _renderHeaderLangTabs();
    return;
  }
  // #1819: on phones the list sits at the bottom; the logo fills the space above.
  const brand = _homeBrandHtml();
  document.getElementById('view-decks').innerHTML =
    brand +
    homeFirstUseHtml(allDeck) +
    filteredSection +
    regularSection;
  _renderHeaderLangTabs();
}


// ── Home: All + one deck per language (#1390) ────────────────────────────────
const _HOME_LANG_LABELS = { zh: '🇨🇳 中文', es: '🇪🇸 Español', fr: '🇫🇷 Français', en: '🇬🇧 English' };

function _sumCounts(decks) {
  const out = { new: 0, learning: 0, review: 0, learning_future: 0, learning_soon: 0,
                learning_soon_first_min: null, learning_soon_last_min: null };
  for (const d of decks) {
    const c = d.counts || {};
    for (const k of ['new', 'learning', 'review', 'learning_future', 'learning_soon']) out[k] += c[k] || 0;
    if (c.learning_soon_first_min != null)
      out.learning_soon_first_min = out.learning_soon_first_min == null ? c.learning_soon_first_min : Math.min(out.learning_soon_first_min, c.learning_soon_first_min);
    if (c.learning_soon_last_min != null)
      out.learning_soon_last_min = Math.max(out.learning_soon_last_min || 0, c.learning_soon_last_min);
  }
  return out;
}

function _homeLangExpanded() {
  try { return new Set(JSON.parse(localStorage.getItem('homeLangExpanded') || '[]')); }
  catch { return new Set(); }
}
function toggleHomeLang(lang) {
  const s = _homeLangExpanded();
  s.has(lang) ? s.delete(lang) : s.add(lang);
  localStorage.setItem('homeLangExpanded', JSON.stringify([...s]));
  const scrollEl = document.querySelector('main');
  const y = scrollEl ? scrollEl.scrollTop : 0;
  const hadFocus = document.activeElement?.classList?.contains('tree-toggle');
  renderDecks(_homeDecks || _cachedDecks);
  if (scrollEl) scrollEl.scrollTop = y;
  // The re-render replaced the toggle: keep keyboard focus on it.
  if (hadFocus) document.querySelector(`.home-lang-row[data-lang="${lang}"] .tree-toggle`)?.focus({ preventScroll: true });
}

// Language deck = what the 'All' row used to be under that language's tab.
function startReviewLang(lang) {
  _multiLangSession = false;
  _setLangQuiet(lang);
  return startReviewMixed(_homeAllId, _LANG_TAB_LABELS[lang] || lang);
}

// L/R/C pills of one language group, acting on the All root scoped to that
// language (what the All row under the language's tab did before #1390).
// Used by the language rows.
function _langPillsHtml(allDeck, g, label) {
  const langCats = (allDeck.lang_cat_counts || {})[g.lang] || null;
  const enabled = {};
  for (const cat of ['reading', 'listening', 'creating'])
    enabled[`${cat}_enabled`] = flatten(g.decks).some(d => d[`${cat}_enabled`]) ? 1 : 0;
  const pseudo = { ...allDeck, ...enabled, lang: g.lang, name: label.replace(/^\S+\s/, ''), children: g.decks,
                   cat_counts: langCats };
  return buildCategoryButtons(pseudo)
    .replaceAll('event.stopPropagation();', `event.stopPropagation();_setLangQuiet('${g.lang}');`);
}

// L/R/C pills on the All row with several languages (#1728): one category
// across all languages (🌐 session). No gear/regen: those would act
// on every language at once.
function _allMultiCatPills(allDeck, groups) {
  const LABELS = { listening: 'L', reading: 'R', creating: 'C' };
  const perLang = allDeck.lang_cat_counts || {};
  // Several languages: their own priorities may differ; the first language's wins.
  return catDisplayOrder(groups[0]?.lang || activeLang()).map(cat => {
    const enabled = groups.some(g => flatten(g.decks).some(d => d[`${cat}_enabled`]));
    if (!enabled) return '';
    const hasLeaf = groups.some(g => getDeepCategoryLeaves({ children: g.decks }).some(l => l.category === cat));
    if (!hasLeaf) return '';
    const c = { new: 0, learning: 0, review: 0, learning_soon: 0 };
    for (const g of groups) {
      const lc = perLang[g.lang];
      const src = lc ? (lc[cat] || {}) : aggregateCounts({ children: g.decks }, cat);
      for (const k of ['new', 'learning', 'review', 'learning_soon']) c[k] += src[k] || 0;
    }
    return `<span class="cat-pill-wrap"><button class="cat-pill" onclick="event.stopPropagation();startReviewMultiCat(${allDeck.id},'${cat}')"><span class="cat-pill-label">${LABELS[cat]}</span><span class="cat-pill-counts">${countHtml(c)}</span></button></span>`;
  }).join('');
}

function _homeLanguageRows(allDeck, regularDecks) {
  // Only enabled languages (#1252): a switched-off language leaves no deck.
  const langs = ['zh', ..._availableLangs.filter(l => l !== 'zh')].filter(l => _availableLangs.includes(l));
  const groups = langs.map(lang => ({ lang, decks: regularDecks.filter(d => (d.lang || 'zh') === lang) }))
    .filter(g => g.decks.length);
  const deckSortMode = localStorage.getItem('deckSortMode') || 'name';
  const expanded = _homeLangExpanded();

  // ── All: every due card of every enabled language, one story ──
  const multi = groups.length > 1;
  // Server totals use the mixed review header's algorithm (#1907); summing the
  // decks is only the fallback for data without them.
  const allCounts = allDeck.counts || _sumCounts(groups.flatMap(g => g.decks));
  const allRRData = _retentionData?.all;
  const allRRVal = allRRData?.total > 0 ? allRRData.correct / allRRData.total : null;
  const allRRBadge = allRRVal !== null
    ? `<span class="deck-rr-badge" title="${uiText("Today's retention:")} ${_formatRR(allRRVal)} (${allRRData.total} ${uiText('reviews')})">${_formatRR(allRRVal)}</span>`
    : '';
  // #1723: All asks first — new story, or reuse already generated sentences.
  const allClick = `openAllStartChoice(${multi}, ${allDeck.id}, '${groups[0]?.lang || 'zh'}')`;
  let html = '';
  // #1890: with one language, All would just duplicate that language's row.
  if (groups.length !== 1) {
    html += `
      <div class="home-group home-group-all">
      <div class="tree-row tree-parent" data-row tabindex="0" aria-label="${uiText("All")}" onclick="_rowClick(event, () => ${allClick})">
        <span class="tree-name-wrap">
          <span class="tree-name" title="${uiText("Every due card of every language, one story")}">${uiText("All")}</span>
          ${!_offlineMode && !wordsOnlySession(multi, groups[0]?.lang) ? `<button class="deck-regen-btn" onclick="event.stopPropagation();${multi ? `regenerateStoryMulti(${allDeck.id})` : `regenerateStoryLang('${groups[0]?.lang || 'zh'}')`}" title="${uiText("Regenerate story")}" aria-label="${uiText("Regenerate story")}">${uiIcon('rotate-ccw', 16)}</button>` : ''}
        </span>
        <span class="deck-counts"><span class="n-new">${allCounts.new}</span>${lrnHtml(allCounts)}<span class="n-rev">${allCounts.review}</span></span>
        ${allRRBadge}
        <div class="cat-pills-row">${multi ? _allMultiCatPills(allDeck, groups) : ''}</div>
      </div>
      </div>`;
  }

  // ── One deck per language, expandable to that language's decks ──
  for (const g of groups) {
    // Server total for this language, same as its mixed review header (#1907).
    // Fallback: the per-category numbers with the new/day caps applied (#1599).
    let c = allDeck.lang_counts?.[g.lang];
    if (!c) {
      c = _sumCounts(g.decks);
      const langCats = (allDeck.lang_cat_counts || {})[g.lang] || null;
      if (langCats) {
        for (const k of ['new', 'learning', 'review', 'learning_future', 'learning_soon'])
          c[k] = Object.values(langCats).reduce((s, cc) => s + (cc[k] || 0), 0);
      }
    }
    const open = expanded.has(g.lang);
    const label = _HOME_LANG_LABELS[g.lang] || _LANG_TAB_LABELS[g.lang] || g.lang;
    let groupHtml = `
      <div class="tree-row tree-parent home-lang-row" data-lang="${g.lang}" data-row tabindex="0" aria-label="${label}" onclick="_rowClick(event, () => startReviewLang('${g.lang}'))">
        <span class="tree-toggle" data-row role="button" tabindex="0" aria-expanded="${open}" aria-label="${uiText("Decks")}" onclick="toggleHomeLang('${g.lang}')">${uiIcon(open ? 'chevron-down' : 'chevron-right', 14)}</span>
        <span class="tree-name-wrap">
          <span class="tree-name" style="font-weight:600">${label}</span>
          ${!_offlineMode && !wordsOnlyEnabled(g.lang) ? `<button class="deck-regen-btn" onclick="event.stopPropagation();regenerateStoryLang('${g.lang}')" title="Regenerate ${label} story" aria-label="Regenerate ${label} story">${uiIcon('rotate-ccw', 16)}</button>` : ''}
        </span>
        <span class="deck-counts"><span class="n-new">${c.new}</span>${lrnHtml(c)}<span class="n-rev">${c.review}</span></span>
        ${groups.length === 1 ? allRRBadge : ''}
        <button class="gear-btn" onclick="event.stopPropagation();openLangQueueMix('${g.lang}')" title="Categories & queue mix" aria-label="Categories & queue mix">${uiIcon('gear', 18)}</button>
        <div class="cat-pills-row">${_langPillsHtml(allDeck, g, label)}</div>
      </div>`;
    if (open) {
      // The language row already represents a same-named root (#2031).
      // Keep the original tree for counts, review and category actions.
      const rows = g.decks.flatMap(deck =>
        deck.name && deck.name === _LANG_TAB_LABELS[g.lang] ? (deck.children || []) : [deck]);
      groupHtml += renderDeckRows(rows, 1, deckSortMode);
    }
    html += `<div class="home-group">${groupHtml}</div>`;
  }
  return html;
}

function toggleDeckSort() {
  const cur = localStorage.getItem('deckSortMode') || 'name';
  const next = cur === 'name' ? 'name-desc' : cur === 'name-desc' ? 'due' : 'name';
  localStorage.setItem('deckSortMode', next);
  renderDecks(_homeDecks || _cachedDecks);
}

function renderDeckRows(decks, depth, sortMode) {
  const mode = sortMode || 'name';
  const sorted = [...decks].sort((a, b) => {
    if (mode === 'due') {
      const dueA = (a.counts?.new || 0) + (a.counts?.learning || 0) + (a.counts?.review || 0);
      const dueB = (b.counts?.new || 0) + (b.counts?.learning || 0) + (b.counts?.review || 0);
      return dueB - dueA || a.name.localeCompare(b.name);
    }
    if (mode === 'name-desc') return b.name.localeCompare(a.name);
    return a.name.localeCompare(b.name);
  });
  return sorted.map(deck => {
    // Category leaf decks are consumed as pills — not rendered as rows
    if (deck.category && (!deck.children || deck.children.length === 0)) return '';

    const structChildren = (deck.children || [])
      .filter(c => !(c.category && (!c.children || c.children.length === 0)));
    const hasStructChildren = structChildren.length > 0;
    const isCollapsed = collapsed.has(deck.id);
    const indent = depth * 18;

    const toggleIcon = hasStructChildren ? uiIcon(isCollapsed ? 'chevron-right' : 'chevron-down', 14) : '';
    const safeName  = deck.name.replace(/'/g, "\\'");
    const c = deck.counts || { new: 0, learning: 0, review: 0 };
    const deckCounts = `<span class="deck-counts">${_mixNewBtn(deck.id, deck.new_review_order_override)}<span class="n-new">${c.new}</span>${lrnHtml(c)}<span class="n-rev">${c.review}</span></span>`;

    // Future-dated daily decks are locked until their date: greyed, not reviewable.
    if (deck.locked) {
      const lockRow = `
        <div class="tree-row tree-parent deck-locked" data-deck-id="${deck.id}" style="padding-left:${16 + indent}px">
          <span class="tree-toggle"></span>
          <span class="tree-name-wrap">
            <span class="tree-name">${deck.name}</span>
            <span class="deck-lock-badge" title="Locked until ${deck.unlock_date}">${uiIcon('lock', 12)} unlocks ${deck.unlock_date}</span>
          </span>
        </div>`;
      const lockedChildRows = hasStructChildren && !isCollapsed
        ? renderDeckRows(structChildren, depth + 1, mode)
        : '';
      return lockRow + lockedChildRows;
    }

    const rrData = _calcDeckRR(deck);
    const rrBadge = rrData.overall !== null
      ? `<span class="deck-rr-badge" title="${_rrTooltip(rrData)}">${_formatRR(rrData.overall)}</span>`
      : '';
    const row = `
      <div class="tree-row tree-parent" data-deck-id="${deck.id}" style="padding-left:${16 + indent}px" data-row tabindex="0" aria-label="${String(deck.name).replace(/"/g, '&quot;')}" onclick="_rowClick(event, () => startReviewMixedSingle(${deck.id},'${safeName}',${!!deck.no_story}))">
        <span class="tree-toggle"${toggleIcon ? ` data-row role="button" tabindex="0" aria-label="${uiText("Show or hide decks")}"` : ''} onclick="toggleDeck(${deck.id})">${toggleIcon}</span>
        <span class="tree-name-wrap">
          <span class="tree-name">${deck.name}</span>
          ${deck.lang === 'fr' ? `<span class="deck-lang-chip" title="${uiText("French deck")}">FR</span>` : ''}
          ${deck.lang === 'en' ? `<span class="deck-lang-chip" title="${uiText("English deck")}">EN</span>` : ''}
          ${!deck.no_story && !wordsOnlyEnabled(deck.lang) && !_offlineMode ? `<button class="deck-regen-btn" onclick="event.stopPropagation();regenerateStoryFromList(${deck.id})" title="${uiText("Regenerate story")}" aria-label="${uiText("Regenerate story")}">${uiIcon('rotate-ccw', 16)}</button>` : ''}
        </span>
        ${deckCounts}
        ${rrBadge}
        <div class="deck-menu-wrap">
          <button class="gear-btn" onclick="event.stopPropagation();toggleDeckMenu(event,${deck.id},'${safeName}',${!!deck.filtered},${!!deck.deck_all_suspended})" title="${uiText("Deck options")}" aria-label="${uiText("Deck options")}">${uiIcon('gear', 18)}</button>
        </div>
        <div class="cat-pills-row">${buildCategoryButtons(deck)}</div>
      </div>`;

    const childRows = hasStructChildren && !isCollapsed
      ? renderDeckRows(structChildren, depth + 1, mode)
      : '';

    return row + childRows;
  }).join('');
}

async function toggleDeckAllSuspension(deckId) {
  _adoptDeckLang(deckId);
  try {
    // Scope the toggle to the active tab: 'All' descends into every language
    // tree, so an unscoped pause under 中文 suspends the French cards too (#918).
    await api('POST', `/api/decks/${deckId}/toggle-all-suspension${_optLangQ()}`);
    // Scope the refresh to the active tab like loadDecks() does — an unfiltered
    // reload repaints the tree with every language's decks in it (#915).
    await loadDecks({ keepView: true });
  } catch (e) {
    showError(uiText('Could not toggle suspension:') + ' ' + e.message);
  }
}

function toggleDeck(deckId) {
  if (collapsed.has(deckId)) {
    collapsed.delete(deckId);
  } else {
    collapsed.add(deckId);
  }
  localStorage.setItem('collapsedDecks', JSON.stringify([...collapsed]));
  if (_cachedDecks) {
    const scrollEl = document.querySelector('main');
    const scrollY = scrollEl ? scrollEl.scrollTop : 0;
    renderDecks(_homeDecks || _cachedDecks);
    if (scrollEl) scrollEl.scrollTop = scrollY;
  } else {
    loadDecks();
  }
}

async function toggleMixNew(deckId) {
  try {
    const { new_review_order_override } = await api('POST', `/api/decks/${deckId}/preset/toggle-mix`);
    if (_cachedDecks) {
      const flat = [];
      const walk = nodes => nodes.forEach(n => { flat.push(n); walk(n.children || []); });
      walk(_cachedDecks);
      const deck = flat.find(d => d.id === deckId);
      if (deck) deck.new_review_order_override = new_review_order_override;
      const scrollEl = document.querySelector('main');
      const scrollY = scrollEl ? scrollEl.scrollTop : 0;
      renderDecks(_homeDecks || _cachedDecks);
      if (scrollEl) scrollEl.scrollTop = scrollY;
    }
  } catch (e) {
    showError(uiText('Failed to toggle mix setting:') + ' ' + e.message);
  }
}

// ── Deck context menu ────────────────────────────────────────────────────────
function toggleDeckMenu(e, id, safeName, filtered = false, allSuspended = false) {
  closeDeckMenu();
  const btn = e.currentTarget;
  const menu = document.createElement('div');
  menu.id = 'deck-menu';
  menu.className = 'deck-dropdown';
  if (filtered) {
    menu.innerHTML = `
      <button onclick="closeDeckMenu();openBrowseForDeck(${id})">${uiText("Browse")}</button>
      <button onclick="closeDeckMenu();openOptions(${id})">${uiText("Options")}</button>
      <button onclick="closeDeckMenu();clearDeckCards(${id},'${safeName}')">${uiText("Clear all cards")}</button>
    `;
  } else {
    menu.innerHTML = `
      <button onclick="closeDeckMenu();openBrowseForDeck(${id})">${uiText("Browse")}</button>
      <button onclick="closeDeckMenu();renameDeck(${id},'${safeName}')">${uiText("Rename")}</button>
      <button onclick="closeDeckMenu();openOptions(${id})">${uiText("Options")}</button>
      <button onclick="closeDeckMenu();toggleDeckAllSuspension(${id})">${allSuspended ? uiText('Unsuspend all cards') : uiText('Suspend all cards')}</button>
      <button onclick="closeDeckMenu();deleteDeck(${id},'${safeName}')">${uiText("Delete")}</button>
    `;
  }
  document.body.appendChild(menu);
  const r = btn.getBoundingClientRect();
  const menuH = menu.offsetHeight;
  const spaceBelow = window.innerHeight - r.bottom;
  const top = spaceBelow >= menuH + 4
    ? r.bottom + window.scrollY + 4
    : r.top  + window.scrollY - menuH - 4;
  menu.style.top  = top + 'px';
  menu.style.left = (r.left + window.scrollX - menu.offsetWidth + btn.offsetWidth) + 'px';
  motionOrigin(menu, btn);
  setTimeout(() => document.addEventListener('click', closeDeckMenu, { once: true }), 0);
}
function closeDeckMenu() {
  motionRemove(document.getElementById('deck-menu'));
}

async function deleteDeck(id, name) {
  const confirmed = await showConfirm((typeof uiLanguage === 'function' && uiLanguage() === 'de'
      ? `Stapel „${name}“ und alle zugehörigen Karten löschen? Das lässt sich nicht rückgängig machen.`
      : `Delete deck "${name}" and all its cards? This cannot be undone.`));
  if (!confirmed) return;
  try {
    await api('DELETE', `/api/decks/${id}`);
    await _collapseDeckRows(id);
    loadDecks();
  } catch (e) {
    showError(uiText('Delete failed:') + ' ' + e.message);
  }
}

// The rows of a deck and of its child decks (siblings in the flat tree).
function _collapseDeckRows(id) {
  const ids = [id];
  const walk = d => (d?.children || []).forEach(c => { ids.push(c.id); walk(c); });
  walk(_findDeckInTree(_cachedDecks, id));
  return Promise.all(ids.flatMap(i => Array.from(
    document.querySelectorAll(`#view-decks [data-deck-id="${i}"]`))).map(row => collapseRow(row)));
}

async function clearDeckCards(id, name) {
  const confirmed = await showConfirm((typeof uiLanguage === 'function' && uiLanguage() === 'de'
      ? `Alle Notizen in „${name}“ löschen? Das lässt sich nicht rückgängig machen.`
      : `Delete all notes in "${name}"? This cannot be undone.`));
  if (!confirmed) return;
  try {
    await api('DELETE', `/api/decks/${id}/cards`);
    loadDecks();
  } catch (e) {
    showError(uiText('Clear failed:') + ' ' + e.message);
  }
}

async function renameDeck(id, currentName) {
  const name = await showPrompt(uiText('Rename deck'), currentName);
  if (!name || name === currentName) return;
  try {
    await api('PUT', `/api/decks/${id}`, { name });
    loadDecks();
  } catch (e) {
    showError(uiText('Rename failed:') + ' ' + e.message);
  }
}

async function createDeck() {
  const path = await showPrompt(uiText('New deck (use :: to nest)'), '', uiText('Continue'));
  if (!path || !path.trim()) return;
  let lang = await showPrompt(uiText('Language: zh (Chinese), es (Spanish), fr (French) or en (English)'), activeLang(), uiText('Create deck'));
  if (lang === null) return; // user cancelled
  lang = lang.trim().toLowerCase() || 'zh';
  if (!['zh', 'es', 'fr', 'en'].includes(lang)) {
    showError(`Unknown language "${lang}" — expected zh, es, fr or en`);
    return;
  }
  try {
    await api('POST', `/api/decks?name=${encodeURIComponent(path.trim())}&lang=${encodeURIComponent(lang)}`);
    loadDecks();
  } catch (e) {
    showError(uiText('Create deck failed:') + ' ' + e.message);
  }
}

async function openQuickAddCard() {
  const defaultDeck = (document.getElementById('import-deck-path')?.value || '').trim();
  const deckPath = await showPrompt(uiText('Deck path for new card (use :: to nest)'), defaultDeck, uiText('Continue'));
  if (!deckPath || !deckPath.trim()) return;

  const yamlTemplate = [
    'type: word',
    'simplified: ',
    'traditional: ',
    'pinyin: ',
    'hsk: 1',
    'translations:',
    '  en: ',
    '  zh-CN: ',
  ].join('\n');

  openYamlEdit(uiText('Add card'), yamlTemplate, deckPath.trim(), -1);
}
