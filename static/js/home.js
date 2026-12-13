

// ── Deck list ───────────────────────────────────────────────────────────────
// keepView: refresh the deck data in place without switching to the home view.
// Background work (adding a word during a review, #695) needs the due counts
// updated, but must never yank the user out of whatever they are doing.
async function loadDecks({ keepView = false } = {}) {
  if (!keepView) setLoading('Loading decks…');
  try {
    const [langs, mode, ls] = await Promise.all([
      api('GET', '/api/langs').catch(() => ['zh']),
      api('GET', '/api/mode').catch(() => ({ offline: false })),
      api('GET', '/api/lang-settings').catch(() => null),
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
    if (!keepView) showView('decks');
  } catch (e) {
    // A background refresh failing is not worth an error screen — the user
    // never asked for it, and the banner already reports the word's outcome.
    if (keepView) { console.warn('background deck refresh failed', e); return; }
    showError('Could not load decks: ' + e.message);
    showView('decks');
  }
}

// Tab bar shown above the deck list — only when more than one language is in
// use (issue #436). Selecting a tab re-scopes the whole home page: deck tree,
// All-deck aggregation, unfinished cards, and the stats charts.
// They live in the header (#816) rather than in the page body, because the
// language is application-wide state — dictionary, add-word and story modes all
// follow it — so it belongs next to the app title, above everything it scopes.
const _LANG_TAB_LABELS = { zh: '中文', fr: 'Français', es: 'Español' };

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
  _applyLangTheme();
  const box = document.getElementById('header-lang-tabs');
  if (!box) return;
  // Home uses language decks (#1390); review identifies the card by its breadcrumb (#1424).
  if (_availableLangs.length <= 1 || _currentView === 'decks' || _currentView === 'review') {
    box.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  const cur = activeLang();
  box.innerHTML = _availableLangs.map(l => {
        const label = _LANG_TAB_LABELS[l] || l;
        const active = l === cur ? ' lang-tab-active' : '';
        return `<button class="lang-tab${active}" onclick="setActiveLang('${l}')">${label}</button>`;
      }).join('');
  box.style.display = 'flex';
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
  const lines = [`Today's retention: ${_formatRR(rr.overall)} (${rr.total ?? 0} reviews)`];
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
    badge.textContent = 'RR ' + _formatRR(rr.overall);
    badge.className = 'review-rr-badge' + (rr.overall === null ? ' rr-no-data' : '');
    badge.title = rr.overall === null ? 'No reviews yet today' : _rrTooltip(rr);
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
// ⏳ badge: still on screen, just marked as pending instead of reviewable.
function lrnHtml(c) {
  const soon = (c?.learning_soon || 0);
  return `<span class="n-lrn">${c?.learning || 0}</span>`
       + (soon > 0 ? `<span class="n-soon" title="${soon} in a learning step, not due yet">⏳${soon}</span>` : '');
}

// Same split for the review-screen counters (fixed elements, so the ⏳ badge is
// its own sibling span rather than markup): the orange number is what's
// reviewable now, the ⏳ is what's still waiting in a learning step.
function setLrnCounter(numId, soonId, c) {
  const num = document.getElementById(numId);
  const soonEl = document.getElementById(soonId);
  if (num) num.textContent = c?.learning || 0;
  if (soonEl) {
    const soon = c?.learning_soon || 0;
    soonEl.textContent = soon > 0 ? `⏳${soon}` : '';
    soonEl.title = soon > 0 ? `${soon} in a learning step, not due yet` : '';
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

// One category pill: suspend-badge + pill (review) + quick (speed mode) + gear
// (options) + regen (issue #857 — regenerate just this category's story). Shared
// by both branches of buildCategoryButtons below — they used to carry two
// almost-identical copies of this template (one keyed on a leaf id, one on the
// aggregating deck's id), which meant every future addition (like this ↺
// button) had to be pasted in twice.
function _catPillGroup(id, cat, label, safeName, c, allSusp, noStory, rr) {
  const badgeIcon = allSusp ? '▶' : '⏸';
  const badgeClass = allSusp ? 'cat-susp-badge cat-badge-suspended' : 'cat-susp-badge cat-badge-active';
  const pillClass = allSusp ? 'cat-pill cat-pill-dimmed' : 'cat-pill';
  const title = allSusp ? `Unsuspend all ${label} cards` : `Suspend all ${label} cards`;
  // Hidden for no_story categories (nothing to regenerate) and offline (the
  // regeneration is an AI call, so it can only fail — same reasoning as the
  // deck-level ↺ and the review header's ↺, #612).
  const regenBtn = (!noStory && !_offlineMode)
    ? `<button class="cat-pill-regen" onclick="event.stopPropagation();regenerateStoryFromList(${id},'${cat}')" title="Regenerate ${label} story">↺</button>`
    : '';
  return `<span class="cat-pill-group"><button class="${badgeClass}" onclick="event.stopPropagation();toggleCategorySuspension(${id},'${cat}')" title="${title}">${badgeIcon}</button><span class="cat-pill-wrap"><button class="${pillClass}" onclick="event.stopPropagation();startReview(${id},'${cat}','${safeName}',${!!noStory})"><span class="cat-pill-label">${label}</span><span class="cat-pill-counts">${countHtml(c)}</span>${_catRRSpan(rr)}</button><button class="cat-pill-quick" onclick="event.stopPropagation();startReview(${id},'${cat}','${safeName}',${!!noStory},true)" title="Speed mode — words only, no sentences">⚡</button><button class="cat-pill-gear" onclick="event.stopPropagation();openOptions(${id},'${cat}')" title="Options">⚙</button>${regenBtn}</span></span>`;
}

// Build 3 inline pills (L/R/C) for any deck. Uses direct cat leaves if present, else aggregates.
function buildCategoryButtons(deck) {
  const DEFAULT_ORDER = ['listening', 'reading', 'creating'];
  const orderStr = deck.category_order || 'listening,reading,creating';
  const ordered = orderStr.split(',').map(s => s.trim()).filter(s => DEFAULT_ORDER.includes(s));
  // Ensure all 3 categories present (in case of corrupt/partial value),
  // then drop any category the deck's preset disables
  const CATS = [...ordered, ...DEFAULT_ORDER.filter(c => !ordered.includes(c))]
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
      return _catPillGroup(leaf.id, cat, label, safeName, c, allSusp, leaf.no_story, rr);
    }
    const c = aggregateCounts(deck, cat);
    const hasCards = getDeepCategoryLeaves(deck).some(l => l.category === cat);
    if (!hasCards) return `<button class="cat-pill" disabled><span class="cat-pill-label">${label}</span><span class="cat-pill-counts"><span class="n-zero">—</span></span></button>`;
    const leaves = getDeepCategoryLeaves(deck).filter(l => l.category === cat);
    const allSusp = leaves.length > 0 && leaves.every(l => !!l.all_suspended);
    const rr = _leavesRR(leaves);
    return _catPillGroup(deck.id, cat, label, safeName, c, allSusp, deck.no_story, rr);
  }).join('');
}

// Side menu (#1393): the navigation tiles moved off the home page into a
// left menu — always visible on wide screens, a drawer on phones (☰ or swipe
// from the left edge to the right; swipe left or tap outside to close).
const _SIDE_MENU_ITEMS = `
<button class="nav-btn" onclick="openAddWordModal()" title="Add a new word (⌘A)">＋ Add Word</button>
      <a class="nav-btn" href="/dict" title="Dictionary lookup">📖 Dictionary</a>
      <button class="nav-btn" onclick="openRandomWords()" title="10 random words for today">🎲 Random</button>
      <button class="nav-btn" onclick="openBrowse()" title="Shortcut: B">Browse Cards</button>
      <button class="nav-btn" onclick="openStats()">Stats</button>
      <button class="nav-btn" onclick="openArchive()" title="Every generated story and every study session">📜 Archive</button>
      <button class="nav-btn" onclick="openKnowledge()">🧠 Knowledge</button>
      <button class="nav-btn" onclick="openBooks()" title="Read an uploaded book">📚 Books</button>
      <button class="nav-btn" onclick="openListeningShelf()" title="Everything you can listen to">🎧 Listening</button>
      <button class="nav-btn" onclick="openSettings()" title="Customize shortcuts">⚙ Settings</button>
      <button class="nav-btn" onclick="openCostModal()">API Costs</button>
      <button class="nav-btn" onclick="openImportModal()" title="Shortcut: Command+I">Import</button>
      <button class="nav-btn" onclick="openQuickAddCard()" title="Shortcut: A">Add Card</button>
      <button class="nav-btn" onclick="createDeck()">New Deck</button>
      <button class="nav-btn" onclick="openTrash()">Trash</button>`;

function _ensureSideMenu() {
  if (document.getElementById('side-menu')) return;
  const nav = document.createElement('nav');
  nav.id = 'side-menu';
  nav.setAttribute('aria-label', 'Menu');
  nav.innerHTML = '<div class="side-menu-items">' + _SIDE_MENU_ITEMS + '</div>';
  nav.addEventListener('click', e => { if (e.target.closest('.nav-btn')) closeSideMenu(); });
  const backdrop = document.createElement('div');
  backdrop.id = 'side-menu-backdrop';
  backdrop.onclick = closeSideMenu;
  document.body.append(nav, backdrop);
  document.body.classList.add('has-side-menu');
  try {
    if (localStorage.getItem('sideMenuCollapsed') === '1') document.body.classList.add('side-menu-collapsed');
  } catch {}
  let sx = null, sy = 0, fromEdge = false, fromRight = false;
  document.addEventListener('touchstart', e => {
    const t = e.touches[0];
    sx = t.clientX; sy = t.clientY;
    fromEdge = sx < 28;
    fromRight = _isRightEdgeTouch(t);
  }, { passive: true });
  document.addEventListener('touchend', e => {
    if (sx === null) return;
    const t = e.changedTouches[0];
    const dx = t.clientX - sx, dy = Math.abs(t.clientY - sy);
    const open = document.body.classList.contains('side-menu-open');
    if (!open && fromEdge && dx > 60 && dx > dy * 1.5) openSideMenu();
    else if (open && dx < -60 && -dx > dy * 1.5) closeSideMenu();
    // Phone: a swipe from the right edge to the left shows / hides the AI
    // search composer (it covers part of the review card).
    else if (!open && fromRight && dx < -60 && -dx > dy * 1.5) toggleSearchComposer();
    sx = null;
  }, { passive: true });
  _initSearchComposerToggle();
}

// The floating search composer can be tucked away to the right at every width
// via the › button; a small tab on the right edge brings it back. The swipe
// gesture stays phone-only (< 1000px). State per browser in
// localStorage.searchComposerHidden.
// A touch starting in the right-edge strip belongs to the search-composer
// swipe on phones; the other left-swipes (gloss mode, knowledge rows) skip it.
function _isRightEdgeTouch(t) {
  return _isNarrow() && t.clientX > window.innerWidth - 28;
}
function _isNarrow() { return !window.matchMedia('(min-width: 1000px)').matches; }
function _initSearchComposerToggle() {
  if (document.getElementById('hs-edge-tab')) return;
  const tab = document.createElement('button');
  tab.id = 'hs-edge-tab';
  tab.type = 'button';
  tab.setAttribute('aria-label', 'Show search');
  tab.title = 'Show search';
  tab.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>';
  tab.onclick = () => setSearchComposerHidden(false);
  document.body.appendChild(tab);
  let hidden = false;
  try { hidden = localStorage.getItem('searchComposerHidden') === '1'; } catch {}
  if (hidden) document.body.classList.add('hs-hidden');
}
function setSearchComposerHidden(hidden) {
  document.body.classList.toggle('hs-hidden', hidden);
  try { localStorage.setItem('searchComposerHidden', hidden ? '1' : '0'); } catch {}
  if (hidden) {
    const inp = _headerSearchInput();
    if (inp && document.activeElement === inp) inp.blur();
  }
}
function toggleSearchComposer() {
  setSearchComposerHidden(!document.body.classList.contains('hs-hidden'));
}
function openSideMenu() { _ensureSideMenu(); document.body.classList.add('side-menu-open'); }
function closeSideMenu() { document.body.classList.remove('side-menu-open'); }
function toggleSideMenu() {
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

// Home suggestions (podcast + knowledge picks) are off unless switched on (#1393).
function homeDiscoveryEnabled() {
  try { return localStorage.getItem('homeDiscovery') === '1'; } catch { return false; }
}
function setHomeDiscoveryEnabled(on) {
  try { localStorage.setItem('homeDiscovery', on ? '1' : '0'); } catch {}
}
// "Unfinished Cards" row on the home page: off unless switched on.
function homeUnfinishedEnabled() {
  try { return localStorage.getItem('homeUnfinished') === '1'; } catch { return false; }
}
function setHomeUnfinishedEnabled(on) {
  try { localStorage.setItem('homeUnfinished', on ? '1' : '0'); } catch {}
  if (_homeDecks) renderDecks(_homeDecks);
}

function renderDecks(decks) {
  _ensureSideMenu();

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
        <div class="filtered-row unfinished-entry" onclick="openUnfinishedModal()">
          <span class="filtered-name">${vd.name}</span>
          <span class="filtered-count">${total}</span>
        </div>`;
    }
  }

  if (allDeck) {
    _homeAllId = allDeck.id;
    filteredHtml += _homeLanguageRows(allDeck, regularDecks);
  }
  const deckSortMode = localStorage.getItem('deckSortMode') || 'name';
  const sortLabel = deckSortMode === 'due' ? 'Sort: Due ↓' : deckSortMode === 'name-desc' ? 'Sort: Z→A' : 'Sort: A→Z';
  let filteredSection = '';
  if (filteredHtml) {
    filteredSection = `<div class="section-label section-label-row">Decks<button class="deck-sort-btn" onclick="toggleDeckSort()">${sortLabel}</button></div><div class="tree-card filtered-tree-card">${filteredHtml}</div>`;
  }

  // ── Regular Decks section ─────────────────────────────────────────────────
  // Everything lives inside a language deck now (#1390); only decks that
  // are not attached to the All root (none in practice) are listed here.
  const regularHtml = allDeck ? '' : renderDeckRows(regularDecks, 0, deckSortMode);
  let regularSection = '';
  if (regularHtml.trim()) {
    regularSection = `<div class="section-label section-label-row">Decks<button class="deck-sort-btn" onclick="toggleDeckSort()">${sortLabel}</button></div><div class="tree-card">${regularHtml}</div>`;
  }

  document.getElementById('view-decks').innerHTML =
    (homeDiscoveryEnabled() ? '<section id="home-discovery" aria-label="Today’s listening and reading"></section>' : '') + filteredSection +
    '<div id="home-calendar" class="hcal-card"></div>' +
    '<div id="home-evolution" class="hcal-card"></div>' + regularSection;
  _renderHeaderLangTabs();
  if (typeof initHomeDiscovery === 'function') initHomeDiscovery();
  if (typeof initHomeCalendar === 'function') initHomeCalendar();
  if (typeof initHomeEvolution === 'function') initHomeEvolution();
}


// ── Home: All + one deck per language (#1390) ────────────────────────────────
const _HOME_LANG_LABELS = { zh: '🇨🇳 中文', es: '🇪🇸 Español', fr: '🇫🇷 Français' };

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
  renderDecks(_homeDecks || _cachedDecks);
  if (scrollEl) scrollEl.scrollTop = y;
}

// Language deck = what the 'All' row used to be under that language's tab.
function startReviewLang(lang) {
  _multiLangSession = false;
  _setLangQuiet(lang);
  return startReviewMixed(_homeAllId, _LANG_TAB_LABELS[lang] || lang);
}

// L/R/C pills of one language group, acting on the All root scoped to that
// language (what the All row under the language's tab did before #1390).
// Shared by the language rows and the single-language All row (#1728).
function _langPillsHtml(allDeck, g, label) {
  const langCats = (allDeck.lang_cat_counts || {})[g.lang] || null;
  const enabled = {};
  for (const cat of ['reading', 'listening', 'creating'])
    enabled[`${cat}_enabled`] = flatten(g.decks).some(d => d[`${cat}_enabled`]) ? 1 : 0;
  const pseudo = { ...allDeck, ...enabled, name: label.replace(/^\S+\s/, ''), children: g.decks,
                   cat_counts: langCats };
  return buildCategoryButtons(pseudo)
    .replaceAll('event.stopPropagation();', `event.stopPropagation();_setLangQuiet('${g.lang}');`);
}

// L/R/C pills on the All row with several languages (#1728): one category
// across all languages (🌐 session). No suspend/gear/regen: those would act
// on every language at once.
function _allMultiCatPills(allDeck, groups) {
  const LABELS = { listening: 'L', reading: 'R', creating: 'C' };
  const perLang = allDeck.lang_cat_counts || {};
  return ['listening', 'reading', 'creating'].map(cat => {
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
    return `<span class="cat-pill-group"><span class="cat-pill-wrap"><button class="cat-pill" onclick="event.stopPropagation();startReviewMultiCat(${allDeck.id},'${cat}')"><span class="cat-pill-label">${LABELS[cat]}</span><span class="cat-pill-counts">${countHtml(c)}</span></button><button class="cat-pill-quick" onclick="event.stopPropagation();startReviewMultiCat(${allDeck.id},'${cat}',true)" title="Speed mode — words only, no sentences">⚡</button></span></span>`;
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
  const allCounts = _sumCounts(groups.flatMap(g => g.decks));
  const allBuryMode  = allDeck.bury_mode || 'all';
  const allBuryIcon  = allBuryMode === 'all' ? '⛓' : allBuryMode === 'none' ? '⊘' : '≡';
  const allBuryTitle = allBuryMode === 'all'  ? 'Bury siblings: All (click for None)'
                     : allBuryMode === 'none' ? 'Bury siblings: None (click for Custom)'
                     :                          'Bury siblings: Custom (click for All)';
  const allRRData = _retentionData?.all;
  const allRRVal = allRRData?.total > 0 ? allRRData.correct / allRRData.total : null;
  const allRRBadge = allRRVal !== null
    ? `<span class="deck-rr-badge" title="Today's retention: ${_formatRR(allRRVal)} (${allRRData.total} reviews)">${_formatRR(allRRVal)}</span>`
    : '';
  // #1723: All asks first — new story, or reuse already generated sentences.
  const allClick = `openAllStartChoice(${multi}, ${allDeck.id}, '${groups[0]?.lang || 'zh'}')`;
  let html = `
      <div class="tree-row tree-parent">
        <span class="tree-toggle"></span>
        <span class="tree-name-wrap">
          <span class="tree-name" onclick="${allClick}" style="cursor:pointer" title="Every due card of every language, one story">All</span>
          ${!_offlineMode ? `<button class="deck-regen-btn" onclick="event.stopPropagation();${multi ? `regenerateStoryMulti(${allDeck.id})` : `regenerateStoryLang('${groups[0]?.lang || 'zh'}')`}" title="Regenerate story">↺</button>` : ''}
        </span>
        <span class="deck-counts"><span class="n-new">${allCounts.new}</span>${lrnHtml(allCounts)}<span class="n-rev">${allCounts.review}</span></span>
        ${allRRBadge}
        <button class="bury-btn bury-${allBuryMode}" onclick="event.stopPropagation();toggleBury(${allDeck.id})" title="${allBuryTitle}">${allBuryIcon}</button>
        <div class="cat-pills-row">${multi
          ? _allMultiCatPills(allDeck, groups)
          : (groups[0] ? _langPillsHtml(allDeck, groups[0], _HOME_LANG_LABELS[groups[0].lang] || _LANG_TAB_LABELS[groups[0].lang] || groups[0].lang) : '')}</div>
      </div>`;

  // ── One deck per language, expandable to that language's decks ──
  for (const g of groups) {
    // Server numbers for this language with the new/day caps applied (#1599).
    const langCats = (allDeck.lang_cat_counts || {})[g.lang] || null;
    const c = _sumCounts(g.decks);
    if (langCats) {
      for (const k of ['new', 'learning', 'review', 'learning_future', 'learning_soon'])
        c[k] = Object.values(langCats).reduce((s, cc) => s + (cc[k] || 0), 0);
    }
    const open = expanded.has(g.lang);
    const label = _HOME_LANG_LABELS[g.lang] || _LANG_TAB_LABELS[g.lang] || g.lang;
    html += `
      <div class="tree-row tree-parent home-lang-row" data-lang="${g.lang}">
        <span class="tree-toggle" onclick="toggleHomeLang('${g.lang}')">${open ? '▼' : '▶'}</span>
        <span class="tree-name-wrap">
          <span class="tree-name" onclick="startReviewLang('${g.lang}')" style="cursor:pointer;font-weight:600">${label}</span>
          ${!_offlineMode ? `<button class="deck-regen-btn" onclick="event.stopPropagation();regenerateStoryLang('${g.lang}')" title="Regenerate ${label} story">↺</button>` : ''}
        </span>
        <span class="deck-counts"><span class="n-new">${c.new}</span>${lrnHtml(c)}<span class="n-rev">${c.review}</span></span>
        <button class="gear-btn" onclick="event.stopPropagation();openLangQueueMix('${g.lang}')" title="Categories & queue mix">⚙</button>
        <div class="cat-pills-row">${_langPillsHtml(allDeck, g, label)}</div>
      </div>`;
    if (open) html += renderDeckRows(g.decks, 1, deckSortMode);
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

    const toggleIcon = hasStructChildren ? (isCollapsed ? '▶' : '▼') : '';
    const safeName  = deck.name.replace(/'/g, "\\'");
    const c = deck.counts || { new: 0, learning: 0, review: 0 };
    const deckCounts = `<span class="deck-counts">${_mixNewBtn(deck.id, deck.new_review_order_override)}<span class="n-new">${c.new}</span>${lrnHtml(c)}<span class="n-rev">${c.review}</span></span>`;

    // Future-dated daily decks are locked until their date: greyed, not reviewable.
    if (deck.locked) {
      const lockRow = `
        <div class="tree-row tree-parent deck-locked" style="padding-left:${16 + indent}px">
          <span class="tree-toggle"></span>
          <span class="tree-name-wrap">
            <span class="tree-name">${deck.name}</span>
            <span class="deck-lock-badge" title="Locked until ${deck.unlock_date}">🔒 unlocks ${deck.unlock_date}</span>
          </span>
        </div>`;
      const lockedChildRows = hasStructChildren && !isCollapsed
        ? renderDeckRows(structChildren, depth + 1, mode)
        : '';
      return lockRow + lockedChildRows;
    }

    const buryMode   = deck.bury_mode || 'all';
    const buryIcon   = buryMode === 'all' ? '⛓' : buryMode === 'none' ? '⊘' : '≡';
    const buryClass  = `bury-btn bury-${buryMode}`;
    const buryTitle  = buryMode === 'all'    ? 'Bury siblings: All (click for None)'
                     : buryMode === 'none'   ? 'Bury siblings: None (click for Custom)'
                     :                         'Bury siblings: Custom (click for All)';
    const rrData = _calcDeckRR(deck);
    const rrBadge = rrData.overall !== null
      ? `<span class="deck-rr-badge" title="${_rrTooltip(rrData)}">${_formatRR(rrData.overall)}</span>`
      : '';
    const row = `
      <div class="tree-row tree-parent" style="padding-left:${16 + indent}px">
        <span class="tree-toggle" onclick="toggleDeck(${deck.id})">${toggleIcon}</span>
        <span class="tree-name-wrap">
          <span class="tree-name" onclick="startReviewMixedSingle(${deck.id},'${safeName}',${!!deck.no_story})" style="cursor:pointer">${deck.name}</span>
          ${deck.lang === 'fr' ? `<span class="deck-lang-chip" title="French deck">FR</span>` : ''}
          ${!deck.no_story && !_offlineMode ? `<button class="deck-regen-btn" onclick="event.stopPropagation();regenerateStoryFromList(${deck.id})" title="Regenerate story">↺</button>` : ''}
        </span>
        ${deckCounts}
        ${rrBadge}
        <button class="${buryClass}" onclick="event.stopPropagation();toggleBury(${deck.id})" title="${buryTitle}">${buryIcon}</button>
        <div class="deck-menu-wrap">
          <button class="gear-btn" onclick="event.stopPropagation();toggleDeckMenu(event,${deck.id},'${safeName}',${!!deck.filtered},${!!deck.deck_all_suspended})" title="Deck options">⚙</button>
        </div>
        <div class="cat-pills-row">${buildCategoryButtons(deck)}</div>
      </div>`;

    const childRows = hasStructChildren && !isCollapsed
      ? renderDeckRows(structChildren, depth + 1, mode)
      : '';

    return row + childRows;
  }).join('');
}

async function toggleCategorySuspension(deckId, category) {
  _adoptDeckLang(deckId);
  try {
    // Scope the toggle to the active tab: 'All' descends into every language
    // tree, so an unscoped pause under 中文 suspends the French cards too (#918).
    await api('POST', `/api/decks/${deckId}/categories/${category}/toggle-suspension${_optLangQ()}`);
    // Scope the refresh to the active tab like loadDecks() does — an unfiltered
    // reload repaints the tree with every language's decks in it (#915).
    await loadDecks({ keepView: true });
  } catch (e) {
    showError('Could not toggle suspension: ' + e.message);
  }
}

async function toggleDeckAllSuspension(deckId) {
  _adoptDeckLang(deckId);
  try {
    await api('POST', `/api/decks/${deckId}/toggle-all-suspension${_optLangQ()}`);
    await loadDecks({ keepView: true });
  } catch (e) {
    showError('Could not toggle suspension: ' + e.message);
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

async function toggleBury(deckId) {
  try {
    const { bury_mode } = await api('POST', `/api/decks/${deckId}/preset/toggle-bury`);
    // Optimistic update in cached tree
    if (_cachedDecks) {
      const flat = [];
      const walk = nodes => nodes.forEach(n => { flat.push(n); walk(n.children || []); });
      walk(_cachedDecks);
      const deck = flat.find(d => d.id === deckId);
      if (deck) deck.bury_mode = bury_mode;
      const scrollEl = document.querySelector('main');
      const scrollY = scrollEl ? scrollEl.scrollTop : 0;
      renderDecks(_homeDecks || _cachedDecks);
      if (scrollEl) scrollEl.scrollTop = scrollY;
    }
  } catch (e) {
    showError('Failed to toggle burying: ' + e.message);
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
    showError('Failed to toggle mix setting: ' + e.message);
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
      <button onclick="closeDeckMenu();openBrowseForDeck(${id})">Browse</button>
      <button onclick="closeDeckMenu();openOptions(${id})">Options</button>
      <button onclick="closeDeckMenu();clearDeckCards(${id},'${safeName}')">Clear all cards</button>
    `;
  } else {
    menu.innerHTML = `
      <button onclick="closeDeckMenu();openBrowseForDeck(${id})">Browse</button>
      <button onclick="closeDeckMenu();renameDeck(${id},'${safeName}')">Rename</button>
      <button onclick="closeDeckMenu();openOptions(${id})">Options</button>
      <button onclick="closeDeckMenu();toggleDeckAllSuspension(${id})">${allSuspended ? 'Unsuspend all cards' : 'Suspend all cards'}</button>
      <button onclick="closeDeckMenu();deleteDeck(${id},'${safeName}')">Delete</button>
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
  setTimeout(() => document.addEventListener('click', closeDeckMenu, { once: true }), 0);
}
function closeDeckMenu() {
  document.getElementById('deck-menu')?.remove();
}

async function deleteDeck(id, name) {
  const confirmed = await showConfirm(`Delete deck "${name}" and all its cards? This cannot be undone.`);
  if (!confirmed) return;
  try {
    await api('DELETE', `/api/decks/${id}`);
    loadDecks();
  } catch (e) {
    showError('Delete failed: ' + e.message);
  }
}

async function clearDeckCards(id, name) {
  const confirmed = await showConfirm(`Delete all notes in "${name}"? This cannot be undone.`);
  if (!confirmed) return;
  try {
    await api('DELETE', `/api/decks/${id}/cards`);
    loadDecks();
  } catch (e) {
    showError('Clear failed: ' + e.message);
  }
}

async function renameDeck(id, currentName) {
  const name = await showPrompt('Rename deck', currentName);
  if (!name || name === currentName) return;
  try {
    await api('PUT', `/api/decks/${id}`, { name });
    loadDecks();
  } catch (e) {
    showError('Rename failed: ' + e.message);
  }
}

async function createDeck() {
  const path = await showPrompt('New deck path (use :: to nest, e.g. Daily::03-19)');
  if (!path || !path.trim()) return;
  let lang = await showPrompt('Language: zh (Chinese), es (Spanish) or fr (French)', activeLang());
  if (lang === null) return; // user cancelled
  lang = lang.trim().toLowerCase() || 'zh';
  if (!['zh', 'es', 'fr'].includes(lang)) {
    showError(`Unknown language "${lang}" — expected zh, es or fr`);
    return;
  }
  try {
    await api('POST', `/api/decks?name=${encodeURIComponent(path.trim())}&lang=${encodeURIComponent(lang)}`);
    loadDecks();
  } catch (e) {
    showError('Create deck failed: ' + e.message);
  }
}

async function openQuickAddCard() {
  const defaultDeck = (document.getElementById('import-deck-path')?.value || '').trim();
  const deckPath = await showPrompt('Deck path for new card (use :: to nest)', defaultDeck);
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

  openYamlEdit('Add card', yamlTemplate, deckPath.trim(), -1);
}
