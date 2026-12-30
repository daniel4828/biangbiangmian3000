
// ── Browse ───────────────────────────────────────────────────────────────────
let _browseSearchTimer = null;
let _browseMode       = 'notes';   // 'notes' | 'hanzi'
let _browseFilter     = 'all';     // note_type or 'all'; for hanzi mode: 'all'
let _browseCardStatus = 'all';     // one of BROWSE_STATUSES, or 'suggested' (#1935, language-errors.js)
let _browseDeckId     = null;      // deck filter (notes mode only)
let _allHanzi         = [];        // cache (filled lazily, see _showHanziList)
let _browseCacheLang  = null;      // _langQ() value the browseWords cache belongs to (#1775)
let _browseLoadGen    = 0;         // bumped per load; a newer one aborts the older loop
let _browseLoading    = false;     // more word pages are still arriving
let _browseRetryStatus = 'saved';  // status chip to reopen with on Retry

// ── Word status model (#1015) ────────────────────────────────────────────────
// Daniel's own vocabulary is one chest with five compartments, and "which one
// is this word in" must have exactly ONE answer: the chip counts are only
// trustworthy — and only add up to the total — while every word lands in
// precisely one bucket. So this is a priority chain, not a set of overlapping
// predicates, and it is the single place that decides a word's status.
//
// 'mature' = learned well enough that it barely comes back: every card still in
// rotation is in review state with an interval of at least three weeks (the
// Anki convention). It is deliberately not "suspended": a mature word is still
// scheduled, it just sits far out in the future.
const BROWSE_MATURE_DAYS = 21;

function _wordStatus(w) {
  const cards = w.cards || [];
  if (!cards.length) return 'reference';
  if (cards.some(c => c.is_leech)) return 'leech';
  if (cards.some(c => c.deck_name === 'Saved')) return 'saved';
  const live = cards.filter(c => c.state !== 'suspended');
  if (!live.length) return 'suspended';
  if (live.every(c => c.state === 'review' && (c.interval || 0) >= BROWSE_MATURE_DAYS)) return 'mature';
  return 'active';
}

// Order here is the order of the chips. `word` = counted from the word list;
// the two sentence views at the end are a different kind of entity and carry
// no count (they are fetched separately, #692/#854).
// `title` only where the label alone doesn't say what the bucket holds.
const BROWSE_STATUSES = [
  { key: 'all',       label: 'All',        word: true },
  { key: 'active',    label: 'Active',     word: true,
    title: 'In rotation right now — these are the words the stories are built from' },
  { key: 'mature',    label: 'Learned',    word: true,
    title: 'Every card in review with an interval of ' + BROWSE_MATURE_DAYS + '+ days — learned, so it barely comes up' },
  { key: 'saved',     label: 'Star List',  word: true,
    title: 'Parked in the Saved deck, not scheduled yet' },
  { key: 'suspended', label: 'Suspended',  word: true,
    title: 'All cards suspended — taken out of the rotation by hand' },
  { key: 'leech',     label: 'Leeches',    word: true,
    title: 'Forgotten too often — flagged as a leech and suspended' },
  { key: 'reference', label: 'Reference',  word: true,
    title: 'Entry without any cards — looked up, never scheduled' },
  { key: 'starred',   label: 'Starred sentences', word: false, sep: true,
    title: 'Sentences you starred while reviewing — good examples for prompt tuning' },
  { key: 'flagged',   label: 'Flagged sentences', word: false,
    title: 'Sentences you flagged while reviewing — bad examples for prompt tuning' },
];

function _sortWords(words) {
  const sorted = [...words];
  const locale = { sensitivity: 'base' };
  switch (_browseSort) {
    case 'frequency':
      sorted.sort((a, b) => (a.frequency_rank ?? Infinity) - (b.frequency_rank ?? Infinity) || b.id - a.id);
      break;
    case 'pinyin-asc':  sorted.sort((a, b) => (a.pinyin || '').localeCompare(b.pinyin || '', 'en', locale)); break;
    case 'pinyin-desc': sorted.sort((a, b) => (b.pinyin || '').localeCompare(a.pinyin || '', 'en', locale)); break;
    case 'hanzi-asc':   sorted.sort((a, b) => (a.word_zh || '').localeCompare(b.word_zh || '', 'zh')); break;
    case 'hanzi-desc':  sorted.sort((a, b) => (b.word_zh || '').localeCompare(a.word_zh || '', 'zh')); break;
    case 'alpha-asc':   sorted.sort((a, b) => (a.word_zh || '').localeCompare(b.word_zh || '', activeLang(), locale)); break;
    case 'alpha-desc':  sorted.sort((a, b) => (b.word_zh || '').localeCompare(a.word_zh || '', activeLang(), locale)); break;
    case 'newest':      sorted.sort((a, b) => b.id - a.id); break;
    case 'leeched-desc': case 'leeched-asc': {
      // Sort key = the latest leeched_at across a word's cards (a word has up
      // to three cards, only some of which may be leeches). Words with no
      // leeched_at at all sort last regardless of direction — they don't
      // belong on this axis, so burying them mid-list would look broken (#773).
      const asc = _browseSort === 'leeched-asc';
      const key = w => (w.cards || []).reduce((max, c) => c.leeched_at && c.leeched_at > max ? c.leeched_at : max, '');
      sorted.sort((a, b) => {
        const ka = key(a), kb = key(b);
        if (!ka && !kb) return 0;
        if (!ka) return 1;   // no leeched_at → always last
        if (!kb) return -1;
        if (ka === kb) return 0;
        return (ka < kb) === asc ? -1 : 1;
      });
      break;
    }
  }
  return sorted;
}

function onBrowseSort(val) {
  _browseSort = val;
  // Picking a starred-*/flagged-* option re-sorts the sentence list in place —
  // it must NOT leave that sentence view, unlike every other sort option (#773,
  // generalized to flagged in #854).
  if (val.startsWith('starred-') && _browseCardStatus === 'starred') { renderStarredSentences(); return; }
  if (val.startsWith('flagged-') && _browseCardStatus === 'flagged') { renderFlaggedSentences(); return; }
  _leaveSentenceView();  // the sort options are word fields (pinyin/hanzi), #692
  const q = document.getElementById('browse-search').value.trim();
  if (_browseMode === 'hanzi') _showHanziList(q);
  else if (q) onBrowseSearch(q); else renderBrowseWords(_filteredBrowseWords());
}

// The Leeched, ⭐ Sentences and ⚑ Sentences views sort by a timestamp the other
// views don't have (leeched_at / starred_at / flagged_at), so their options only
// appear while that view is active, and switching away falls back to the default
// word sort (#773, generalized to flagged in #854). Must run BEFORE the list is
// (re)rendered so _browseSort is already correct.
// Languages whose words carry a frequency rank (zh SUBTLEX-CH, es/fr lexicon lemma rank; #1386, #1717).
function _hasFrequencyRanks(lang) { return lang === 'zh' || lang === 'es' || lang === 'fr'; }

function _syncSortOptions() {
  const showFrequency = ['saved', 'leech'].includes(_browseCardStatus) && _hasFrequencyRanks(activeLang()) && _browseMode !== 'hanzi';
  document.querySelectorAll('#browse-sort option[value="frequency"]').forEach(o => o.hidden = !showFrequency);
  if (!showFrequency && _browseSort === 'frequency') _browseSort = DEFAULT_BROWSE_SORT;
  // Pinyin/Hanzi only make sense for Chinese; every other language sorts by
  // the word itself. A chosen direction survives the language switch.
  const zh = activeLang() === 'zh';
  document.querySelectorAll('#browse-sort option[value^="pinyin-"], #browse-sort option[value^="hanzi-"]').forEach(o => o.hidden = !zh);
  document.querySelectorAll('#browse-sort option[value^="alpha-"]').forEach(o => o.hidden = zh);
  if (!zh) _browseSort = _browseSort.replace(/^(pinyin|hanzi)-/, 'alpha-');
  else _browseSort = _browseSort.replace(/^alpha-/, 'pinyin-');
  const showLeeched = _browseCardStatus === 'leech';
  const showStarred = _browseCardStatus === 'starred';
  const showFlagged = _browseCardStatus === 'flagged';
  document.querySelectorAll('#browse-sort option[value^="leeched-"]').forEach(o => o.hidden = !showLeeched);
  document.querySelectorAll('#browse-sort option[value^="starred-"]').forEach(o => o.hidden = !showStarred);
  document.querySelectorAll('#browse-sort option[value^="flagged-"]').forEach(o => o.hidden = !showFlagged);
  // Set a default only when entering a view; re-rendering must preserve the
  // user's chosen pinyin/hanzi/date order within that view.
  const scope = `${activeLang()}:${_browseMode}:${_browseCardStatus}`;
  const entering = _syncSortOptions._scope !== scope;
  _syncSortOptions._scope = scope;
  if (showLeeched && entering) _browseSort = showFrequency ? 'frequency' : 'leeched-desc';
  else if (_browseCardStatus === 'saved' && showFrequency && entering) _browseSort = 'frequency';
  else if (showStarred && !_browseSort.startsWith('starred-')) _browseSort = 'starred-desc';
  else if (showFlagged && !_browseSort.startsWith('flagged-')) _browseSort = 'flagged-desc';
  else if (!showLeeched && !showStarred && !showFlagged &&
           (_browseSort.startsWith('leeched-') || _browseSort.startsWith('starred-') || _browseSort.startsWith('flagged-'))) {
    _browseSort = DEFAULT_BROWSE_SORT;
  }
  const sel = document.getElementById('browse-sort');
  if (sel) sel.value = _browseSort;
}

function _leafDeckIds(deckId) {
  const deck = _browseDecks.find(d => d.id === deckId);
  if (!deck) return new Set([deckId]);
  const ids = new Set();
  function collect(nodes) {
    for (const n of nodes) {
      if (!n.children?.length) ids.add(n.id);
      else collect(n.children);
    }
  }
  if (deck.children?.length) collect(deck.children);
  else ids.add(deckId);
  return ids;
}

// Type + deck only. The status chips count against THIS set, so their numbers
// answer "within what I'm looking at", not "in the whole database" — a count
// that ignores the active deck would send him to an empty list (#1015).
function _baseBrowseWords() {
  let words = browseWords;
  if (_browseFilter !== 'all') words = words.filter(w => w.note_type === _browseFilter);
  if (_browseDeckId !== null) {
    const leafIds = _leafDeckIds(_browseDeckId);
    words = words.filter(w => w.cards.some(c => leafIds.has(c.deck_id)));
  }
  return words;
}

function _filteredBrowseWords() {
  const words = _baseBrowseWords();
  if (_browseCardStatus === 'all') return words;
  return words.filter(w => _wordStatus(w) === _browseCardStatus);
}

// Chips carry live counts — without them "Leeches" is a button you have to
// press to find out it is empty.
function renderBrowseChips() {
  const box = document.getElementById('browse-chips');
  if (!box) return;
  const base = _baseBrowseWords();
  const counts = {};
  for (const w of base) {
    const st = _wordStatus(w);
    counts[st] = (counts[st] || 0) + 1;
  }
  counts.all = base.length;
  const inHanzi = _browseMode === 'hanzi';
  // First load: the chips are already there (same height), the counts are not.
  const pending = _browseLoading && !browseWords.length;
  _leSyncBox();   // the mistakes box belongs to the "Suggested" chip only (#1935)
  box.innerHTML = _leChipHtml() + BROWSE_STATUSES.map(st => {
    const on = (!inHanzi && _browseCardStatus === st.key) ? ' bc-on' : '';
    const sep = st.sep ? ' bc-sep' : '';
    const count = st.word
      ? `<span class="bc-count">${pending ? '…' : counts[st.key] || 0}</span>`
      : '';
    const empty = st.word && !pending && !(counts[st.key] || 0) ? ' bc-empty' : '';
    const title = st.title ? ` title="${_escHtml(st.title)}"` : '';
    return `<button class="browse-chip bc-${st.key}${on}${sep}${empty}"${title}
      onclick="setBrowseStatusFilter('${st.key}')"
      ><span class="bc-label">${st.label}</span>${count}</button>`;
  }).join('');
  // Hanzi last, behind the same separator as the sentence views: it is the third
  // kind of thing in the chest (characters, not words or sentences) and the one
  // piece of the old sidebar worth keeping (#1023). Chinese-only (#815).
  if (activeLang() === 'zh') {
    box.innerHTML += `<button class="browse-chip bc-hanzi bc-sep${inHanzi ? ' bc-on' : ''}"
      title="${uiText("Every character in the database, grouped by pinyin")}"
      onclick="setBrowseHanzi()"><span class="bc-label">Hanzi</span>` +
      `<span class="bc-count">${_hanziLoaded ? _allHanzi.length : '…'}</span></button>`;
  }
  // Keep the active filter visible when the chip row scrolls sideways.
  const activeChip = box.querySelector('.browse-chip.bc-on');
  if (activeChip && activeChip.scrollIntoView) {
    activeChip.scrollIntoView({ inline: 'nearest', block: 'nearest' });
  }
  const sub = document.getElementById('wortschatz-sub');
  if (sub) {
    const NOUN = { all: 'entries', vocabulary: 'words', sentence: 'sentences', chengyu: 'chengyu' };
    if (inHanzi) { sub.textContent = _hanziLoaded ? `${_allHanzi.length} characters` : 'Loading characters…'; return; }
    let text = `${base.length} ${NOUN[_browseFilter] || 'entries'}`;
    if (_browseDeckId !== null) {
      const deck = _browseDecks.find(d => d.id === _browseDeckId);
      if (deck) text += ` in ${deck.name}`;
    }
    if (_browseLoading) text += ' · loading…';   // more pages are still arriving (#1775)
    sub.textContent = text;
  }
}

function setBrowseFilter(mode, filter) {
  _browseMode   = mode;
  _browseFilter = filter;
  _browseDeckId = null;
  _leaveSentenceView();
  _syncSortOptions();
  _syncBrowseSelects();
  document.getElementById('browse-search').value = '';
  _browseSelected.clear();
  _updateBrowseActionBar();
  renderBrowseChips();
  if (mode === 'hanzi') _showHanziList();
  else renderBrowseWords(_filteredBrowseWords());
}

// The Hanzi chip (#1023) is the one sidebar entry worth keeping, so it sits in
// the chip row like everything else — but it lists characters, not words, so
// entering it leaves every word-level filter behind.
function setBrowseHanzi() { setBrowseFilter('hanzi', 'all'); }

// Type and deck are two independent narrowing axes now that both are dropdowns
// (#1023): setting one must not silently reset the other, which is what the
// sidebar's setBrowseFilter() did (there, picking a type meant leaving the deck).
function onBrowseTypeSelect(val) {
  const deckId = _browseDeckId;
  setBrowseFilter('notes', val);
  if (deckId !== null) setBrowseDeckFilter(deckId);
}

function setBrowseStatusFilter(status) {
  // Chips are word-level; clicking one from the hanzi list means "back to words".
  _browseMode = 'notes';
  if (status === 'suggested' && !_isOwnerAccount()) status = 'all';
  _browseCardStatus = status;
  _syncSortOptions();
  _syncBrowseSelects();
  document.getElementById('browse-search').value = '';
  _browseSelected.clear();
  _updateBrowseActionBar();
  renderBrowseChips();
  // 'starred'/'flagged' list sentences, not words, so they can't go through the
  // word filter chain in _filteredBrowseWords() — they're their own rendering
  // branch (#692, generalized to flagged in #854).
  if (status === 'starred') { renderStarredSentences(); return; }
  if (status === 'flagged') { renderFlaggedSentences(); return; }
  if (status === 'suggested') { clearTimeout(_browseSearchTimer); renderSuggested(); return; }
  renderBrowseWords(_filteredBrowseWords());
}

// Any word-level filter action leaves the current sentence view (starred or
// flagged) or the suggestions (#1935): it lists a different kind of thing, so
// silently keeping its tab highlighted would be a lie (#692, #854).
function _leaveSentenceView() {
  if (!['starred', 'flagged', 'suggested'].includes(_browseCardStatus)) return;
  _browseCardStatus = 'all';
  _starredSentencesCache = null;  // stale on next entry — re-fetch (#773)
  _flaggedSentencesCache = null;
  _syncSortOptions();
  renderBrowseChips();
}

// The two dropdowns and the mode must always say the same thing as the state —
// they are set from code (openBrowseForDeck, a chip click) as often as by hand.
function _syncBrowseSelects() {
  const type = document.getElementById('browse-type');
  const deck = document.getElementById('browse-deck');
  const hanzi = _browseMode === 'hanzi';
  if (type) { type.value = _browseFilter; type.disabled = hanzi; }
  if (deck) { deck.value = _browseDeckId === null ? '' : String(_browseDeckId); deck.disabled = hanzi; }
}

function onBrowseDeckSelect(val) {
  setBrowseDeckFilter(val === '' ? null : Number(val));
}

function setBrowseDeckFilter(deckId) {
  _leaveSentenceView();
  _browseMode   = 'notes';
  _browseDeckId = deckId;
  _syncBrowseSelects();
  document.getElementById('browse-search').value = '';
  _browseSelected.clear();
  _updateBrowseActionBar();
  renderBrowseChips();
  renderBrowseWords(_filteredBrowseWords());
}

async function openBrowseForDeck(deckId) {
  // A deck's words are the point here, not the Star List default.
  await openBrowse({ status: 'all' });
  setBrowseDeckFilter(deckId);
}

// Browse opens on the Star List by default: that is where Daniel goes to pick
// words to promote; the other compartments are one chip away.
//
// #1775: the view shows IMMEDIATELY (no full-screen loading page, the Words tab
// stays highlighted, nothing blocks the other tabs). The first page of words
// (newest first) renders as soon as it lands and the remaining pages stream in
// behind it with a progress line. A word list cached from an earlier visit in
// the same language renders at once and is refreshed in the background.
// Resolves after the first page is rendered, not after all pages.
// Language flags on the Words page (#1807): one language at a time, only
// shown when more than one is enabled. Clicking calls setActiveLang(), which
// already reloads Browse in the new language (#819).
const _BROWSE_LANG_FLAGS = { zh: '🇨🇳', fr: '🇫🇷', es: '🇪🇸', en: '🇬🇧' };
function _renderBrowseLangFlags() {
  const box = document.getElementById('browse-lang-flags');
  if (!box) return;
  if (_availableLangs.length <= 1) { box.hidden = true; box.replaceChildren(); return; }
  const cur = activeLang();
  box.replaceChildren();
  for (const l of _availableLangs) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'browse-lang-flag' + (l === cur ? ' is-active' : '');
    b.setAttribute('role', 'radio');
    b.setAttribute('aria-checked', l === cur ? 'true' : 'false');
    b.title = (typeof _LANG_TAB_LABELS !== 'undefined' && _LANG_TAB_LABELS[l]) || l;
    b.textContent = _BROWSE_LANG_FLAGS[l] || l.toUpperCase();
    b.onclick = () => { if (l !== activeLang()) setActiveLang(l); };
    box.appendChild(b);
  }
  box.hidden = false;
}

async function openBrowse({ status = 'saved' } = {}) {
  navPush('browse');
  viewTicket();   // invalidates pending loads of other views
  const gen = ++_browseLoadGen;
  const stale = () => gen !== _browseLoadGen;
  // Browse is language-scoped like every other view (#815): the word list, the
  // deck picker and the search all take the active tab's lang, so French words
  // can never show up under the Chinese tab.
  const langKey = _langQ();
  const qp = _langQP('&');
  let cached = browseWords.length > 0 && _browseCacheLang === langKey;
  if (!cached) {
    // #1826: last full list from IndexedDB; the background refresh below
    // replaces it with the server's current state.
    const stored = await localCacheGet('browseWords:' + langKey);
    if (stale()) return;
    if (stored && Array.isArray(stored.words) && stored.words.length > 0) {
      browseWords = stored.words;
      _browseCacheLang = langKey;
      cached = true;
    }
  }
  _browseRetryStatus = status;
  if (!cached) { browseWords = []; _browseCacheLang = null; }
  _browseSelected.clear();
  _browseCardStatus = 'all';
  _starredSentencesCache = null;  // fresh browse open — re-fetch, don't reuse a stale list (#773)
  _flaggedSentencesCache = null;
  _syncSortOptions();
  _leSyncBox();
  _leLoad();   // owner only; the "Suggested" chip needs its count (#1935)
  showView('browse');
  _renderBrowseLangFlags();
  document.getElementById('browse-search').value = '';
  _updateBrowseActionBar();
  _browseLoading = true;
  _browseLoadStatus(null);
  const decksP = api('GET', `/api/decks${_langQP('?')}`);
  if (cached) {
    _renderBrowseDeckSelect();
    setBrowseFilter('notes', 'all');
    if (status !== 'all') setBrowseStatusFilter(status);
  } else {
    _browseMode = 'notes';
    _browseFilter = 'all';
    _browseDeckId = null;
    renderBrowseChips();   // counts show '…'; reserves the chip rows' height
    const sub = document.getElementById('wortschatz-sub');
    if (sub) sub.textContent = uiText('Loading words…');
    _browseListLoader('Loading words…');
  }
  let first = null;
  try {
    const [page, deckTree] = await Promise.all([
      cached ? null : _fetchBrowsePage(0, 300, qp),
      decksP,
    ]);
    if (stale()) return;
    _browseDecks = _flattenDecks(deckTree);
    // Top-level user decks: children of the "All" virtual root
    const _allRoot = deckTree.find(d => d.virtual && d.id !== 'unfinished');
    _browseDeckTree = _allRoot ? (_allRoot.children || []) : deckTree.filter(d => !d.virtual);
    _renderBrowseDeckSelect();
    if (cached) {
      _syncBrowseSelects();   // the rebuilt <select> lost its value
    } else {
      first = page;
      browseWords = page.words;
      _browseCacheLang = langKey;
      setBrowseFilter('notes', 'all');
      if (status !== 'all') setBrowseStatusFilter(status);
    }
  } catch (e) {
    if (stale()) return;
    _browseLoading = false;
    showError('Browse failed: ' + e.message);
    if (!cached) {
      const sub = document.getElementById('wortschatz-sub');
      if (sub) sub.textContent = '';
      const chips = document.getElementById('browse-chips');
      if (chips) chips.innerHTML = '';   // no counts to show
      _browseListError('Could not load words: ' + e.message, '_browseRetry()');
    } else {
      renderBrowseChips();
    }
    return;
  }
  // Not awaited on purpose: it reports its own errors and stops when a newer
  // load takes over.
  _browseLoadRest(gen, langKey, qp, first);
}

function _browseRetry() { openBrowse({ status: _browseRetryStatus }); }

async function _fetchBrowsePage(offset, limit, qp) {
  const r = await api('GET', `/api/browse-words?offset=${offset}&limit=${limit}${qp}`);
  if (!r || !Array.isArray(r.words) || typeof r.total !== 'number') {
    throw new Error('unexpected /api/browse-words response');
  }
  return r;
}

// Every word, page by page (newest first). `first` is an already fetched first
// page (kept in the result, not reported to onPage). onPage(pageWords, loaded,
// total) runs for each later page. Resolves to null when isStale() turns true.
async function _fetchAllBrowseWords(onPage, { first = null, firstLimit = 300, qp = _langQP('&'), isStale = () => false } = {}) {
  const res = first || await _fetchBrowsePage(0, firstLimit, qp);
  if (isStale()) return null;
  const all = [...res.words];
  const seen = new Set(all.map(w => w.id));
  const total = res.total;
  if (!first && onPage) onPage(res.words, all.length, total);
  while (all.length < total) {
    const page = await _fetchBrowsePage(all.length, 1000, qp);
    if (isStale()) return null;
    if (!page.words.length) break;
    // A word added mid-load shifts later pages by one: drop the duplicate.
    const fresh = page.words.filter(w => !seen.has(w.id));
    fresh.forEach(w => seen.add(w.id));
    all.push(...fresh);
    if (onPage) onPage(fresh, all.length, total);
  }
  return all;
}

// Pages 2..n (or, with a cache and no `first`, a full background refresh).
async function _browseLoadRest(gen, langKey, qp, first) {
  const stale = () => gen !== _browseLoadGen;
  const refresh = first === null;
  const verb = refresh ? 'Refreshing words…' : 'Loading words…';
  if (first) _browseLoadStatus(first.words.length, first.total, verb);
  try {
    const all = await _fetchAllBrowseWords((page, loaded, total) => {
      if (stale()) return;
      if (!refresh) { browseWords.push(...page); _browseRerender(); }
      _browseLoadStatus(loaded, total, verb);
    }, { first, qp, isStale: stale });
    if (all === null || stale()) return;
    if (refresh) { browseWords = all; _browseCacheLang = langKey; }
    _browseLoading = false;
    // #1826: persist the complete list for the next cold start (fire-and-forget).
    localCacheSet('browseWords:' + langKey, { words: browseWords, savedAt: Date.now() });
    _browseLoadStatus(null);
    _browseRerender();
  } catch (e) {
    if (stale()) return;
    _browseLoading = false;
    showError('Browse failed: ' + e.message);
    _browseLoadStatusError();
    renderBrowseChips();
  }
}

// Re-render with the current filters/search as pages arrive, keeping the scroll.
function _browseRerender() {
  renderBrowseChips();
  if (_browseMode === 'hanzi') return;
  if (['starred', 'flagged', 'suggested'].includes(_browseCardStatus)) return;  // not word lists
  const q = document.getElementById('browse-search').value.trim();
  if (q) onBrowseSearch(q, { keepScroll: true });
  else renderBrowseWords(_filteredBrowseWords(), { keepScroll: true });
}

// Stops a running load (a newer navigation or a full reload takes over).
function _browseSupersedeLoad() {
  _browseLoadGen++;
  _browseLoading = false;
  _browseLoadStatus(null);
}

function _browseLoadStatus(done, total, verb) {
  const el = document.getElementById('browse-load-status');
  if (!el) return;
  el.classList?.remove('bls-error');
  if (done === null || done === undefined) { el.style.display = 'none'; return; }
  el.style.display = '';
  el.querySelector('.vl-bar').style.display = '';
  el.querySelector('.vl-bar-fill').style.width =
    (total > 0 ? Math.min(100, Math.round(done / total * 100)) : 0) + '%';
  el.querySelector('.bls-text').textContent = `${verb} ${_fmtNum(done)} / ${_fmtNum(total)}`;
}

function _browseLoadStatusError() {
  const el = document.getElementById('browse-load-status');
  if (!el) return;
  el.style.display = '';
  el.classList?.add('bls-error');
  el.querySelector('.vl-bar').style.display = 'none';
  el.querySelector('.bls-text').innerHTML =
    `Loading stopped — the list may be incomplete. <button class="vl-retry" onclick="_browseRetry()">${uiText("Retry")}</button>`;
}

// Skeleton with the same markup as the real rows, so nothing shifts on arrival.
function _browseListLoader(label, { hanzi = false } = {}) {
  _bwDisconnect();
  const bar = w => `<span class="sk-line sk-w${w}"></span>`;
  const right = hanzi ? ''
    : '<span class="rcat-btn sk-dot"></span>'.repeat(3) +
      `<span class="bw-del-btn sk-hidden">${uiIcon('trash', 16)}</span>`;
  const row = `<div class="bw-row sk-row">
    <div class="bw-left"><span class="bw-hanzi">${bar(60)}</span><span class="bw-pinyin">${bar(40)}</span></div>
    <div class="bw-mid"><span class="bw-def">${bar(60)}</span></div>
    <div class="bw-right">${right}</div>
  </div>`;
  document.getElementById('browse-list').innerHTML =
    (hanzi ? `<div class="browse-section-label">${bar(20)}</div>` : '') +
    `<div class="bw-list" aria-busy="true"><span class="shell-sr" role="status">${_escHtml(label)}</span>${row.repeat(10)}</div>`;
}

// retryJs is a fixed internal call string, never user data.
function _browseListError(msg, retryJs) {
  _bwDisconnect();
  document.getElementById('browse-list').innerHTML =
    `<div class="browse-inline-loader"><div class="browse-empty">${_escHtml(msg)}</div>` +
    `<button class="vl-retry" onclick="${retryJs}">${uiText("Retry")}</button></div>`;
}

function _flattenDecks(tree) {
  const result = [];
  function walk(nodes) {
    for (const n of nodes) {
      if (!n.virtual) result.push(n);
      if (n.children?.length) walk(n.children);
    }
  }
  walk(tree);
  return result;
}

// Deck picker (#1023). The tree became a flat option list: an indented select
// says the same thing in one line, and "which deck" is a narrowing filter, not
// a place to browse around in. Parents stay selectable — picking one includes
// its whole subtree, exactly as the tree did.
function _browseDeckOptions(nodes, depth, out) {
  for (const d of [...nodes].sort((a, b) => a.name.localeCompare(b.name))) {
    if (d.category || d.virtual) continue;
    out.push(`<option value="${d.id}">${'\u00a0'.repeat(depth * 3)}${_escHtml(d.name)}</option>`);
    if (d.children?.length) _browseDeckOptions(d.children, depth + 1, out);
  }
  return out;
}

function _renderBrowseDeckSelect() {
  const sel = document.getElementById('browse-deck');
  if (!sel) return;
  const opts = _browseDeckOptions(_browseDeckTree, 0, []);
  sel.innerHTML = `<option value="">${uiText("All decks")}</option>` + opts.join('');
}

function onBrowseSearch(val, { keepScroll = false } = {}) {
  clearTimeout(_browseSearchTimer);
  _leaveSentenceView();  // searching is word-level (#692)
  const q = val.trim();
  if (_browseMode === 'hanzi') { _showHanziList(q); return; }
  if (!q) { renderBrowseWords(_filteredBrowseWords(), { keepScroll }); return; }
  _browseSearchTimer = setTimeout(async () => {
    try {
      const result = await api('GET', `/api/search-words?q=${encodeURIComponent(q)}${_langQP('&')}`);
      if (_browseCardStatus === 'suggested') return;   // chip tapped meanwhile (#1935)
      const base = _filteredBrowseWords();
      const primarySet   = new Set(result.primary);
      const secondarySet = new Set(result.secondary);
      const primary   = base.filter(w => primarySet.has(w.id));
      const secondary = base.filter(w => secondarySet.has(w.id));
      renderBrowseSearchResults(primary, secondary, q, { keepScroll });
    } catch (e) { showError('Search failed: ' + e.message); }
  }, 250);
}

function _wordRow(w) {
  const def = (w.definition || '').slice(0, 60) + ((w.definition || '').length > 60 ? '…' : '');
  const sel = _browseSelected.has(w.id) ? ' bw-row-selected' : '';
  // Unfiltered list only: the status (as the chips count it) is the one thing
  // telling a leech apart from a word long since learned (#1015). Active is the
  // normal case and stays unmarked.
  let statusHtml = '';
  if (_browseCardStatus === 'all') {
    const status = _wordStatus(w);
    if (status === 'leech') statusHtml = `<span class="badge badge-leech">${uiText("Leech")}</span>`;
    else if (status !== 'active') {
      statusHtml = `<span class="bw-status">${BROWSE_STATUSES.find(s => s.key === status).label}</span>`;
    }
  }
  let rightHtml;
  if (_browseCardStatus === 'saved') {
    // Words parked via ★ List (#677) already carry a full entry — offering
    // "Generate" there would just burn an API call to re-produce it.
    rightHtml =
      (w.definition ? '' :
        `<button class="bw-saved-btn" onclick="event.stopPropagation();savedGenerate(${w.id},this)" title="${uiText("Generate content with AI")}">${uiText("Generate")}</button>`) +
      `<button class="bw-saved-btn bw-saved-promote" onclick="event.stopPropagation();savedPromote(${w.id},this)" title="${uiText("Add to today's Daily deck")}">${uiText("Add to Daily")}</button>`;
  } else if (_browseCardStatus === 'leech' && w.cards.some(c => c.is_leech)) {
    rightHtml =
      `<button class="bw-unleech-btn" onclick="event.stopPropagation();browseUnleechWord(${w.id},this)"` +
      ` title="${uiText("Clear the leech flag and unsuspend")}">${uiText("Unleech")}</button>` +
      `<button class="bw-saved-btn" onclick="event.stopPropagation();browseLeechNewWord(${w.id},this)" title="${uiText("Restart this word's leech cards from scratch")}">${uiText("Set as new")}</button>`;
  } else if (w.cards.length === 0) {
    rightHtml = `<button class="bw-add-btn" onclick="openAddToDeckModal(event,${w.id})" title="${uiText("Add to deck")}">${uiText("＋ Add")}</button>`;
  } else {
    const CAT_LETTER = { listening: 'L', reading: 'R', creating: 'C' };
    rightHtml = ['listening', 'reading', 'creating'].map(cat => {
      const c = w.cards.find(c => c.category === cat);
      const letter = CAT_LETTER[cat];
      if (!c) return `<button class="rcat-btn bw-rcat-missing" title="${cat}: —" disabled>${letter}</button>`;
      const isSusp = c.state === 'suspended';
      const cls = `rcat-btn ${isSusp ? 'rcat-susp' : 'rcat-active'}`;
      const tip = `${cat}: ${c.state} — click to ${isSusp ? 'activate' : 'suspend'}`;
      return `<button class="${cls}" title="${tip}" onclick="toggleBrowseDotSuspend(event,${c.id},${w.id})">${letter}</button>`;
    }).join('');
  }
  // Per-row delete (#815) — always present, whatever the status filter shows,
  // so getting rid of one bad entry doesn't require the select-then-bulk-bar detour.
  const delBtn = `<button class="bw-del-btn" title="${uiText("Delete this word and all its cards")}"
          onclick="browseDeleteWord(event,${w.id})">${uiIcon('trash', 16)}</button>`;
  return `
    <div class="bw-row${sel}" data-word-id="${w.id}" data-row tabindex="0" aria-label="${String(w.word_zh).replace(/"/g, '&quot;')}" onclick="onBrowseRowClick(event,${w.id})">
      <div class="bw-left">
        <span class="bw-hanzi">${w.word_zh}</span>
        <span class="bw-pinyin">${w.pinyin || ''}</span>
        ${['saved', 'leech'].includes(_browseCardStatus) && _hasFrequencyRanks(activeLang()) ? `<span class="bw-pinyin" title="${activeLang() !== 'zh' ? 'Lemma frequency rank from film subtitles; lower means more frequent' : 'SUBTLEX-CH whole-word frequency rank from film subtitles; lower means more frequent'}">${w.frequency_rank ? 'Rank #' + w.frequency_rank : 'Rank: unlisted'}</span>` : ''}
      </div>
      <div class="bw-mid">
        <span class="bw-def">${def}</span>${statusHtml}
      </div>
      <div class="bw-right">${rightHtml}${delBtn}</div>
    </div>`;
}

// Clear the leech flag on every leeched card of a word (Leeched list, single row).
async function browseUnleechWord(wordId, btn) {
  btn.disabled = true;
  const orig = btn.textContent;
  if (typeof holdWidth === 'function') holdWidth(btn);
  btn.textContent = '…';
  try {
    await api('POST', '/api/cards/bulk-unleech', { word_ids: [wordId] });
    await _browseReload();
    showQuickAddBanner('Leech cleared', false);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = orig;
    showError('Unleech failed: ' + e.message);
  }
}

// Restart just this word's leech cards; healthy sibling cards keep their progress.
async function browseLeechNewWord(wordId, btn) {
  btn.disabled = true;
  const orig = btn.textContent;
  if (typeof holdWidth === 'function') holdWidth(btn);
  btn.textContent = '…';
  try {
    await api('POST', '/api/cards/bulk-leech-new', { word_ids: [wordId] });
    await _browseReload();
    const decks = await api('GET', `/api/decks${_langQP('?')}`);
    _cachedDecks = decks;
    _browseDecks = _flattenDecks(decks);
    const allRoot = decks.find(d => d.virtual && d.id !== 'unfinished');
    _browseDeckTree = allRoot ? (allRoot.children || []) : decks.filter(d => !d.virtual);
    _renderBrowseDeckSelect();
    renderDecks(decks);
    showQuickAddBanner('Leech cards set as new', false);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = orig;
    showError('Set as new failed: ' + e.message);
  }
}

// Generate AI content for a saved word (stays in the Saved list, now filled in).
async function savedGenerate(wordId, btn) {
  btn.disabled = true;
  const orig = btn.textContent;
  if (typeof holdWidth === 'function') holdWidth(btn);
  btn.textContent = '…';
  try {
    await api('POST', `/api/word/${wordId}/ai-enrich`);
    await _browseReload();
    showQuickAddBanner('Content generated', false);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = orig;
    showError('Generate failed: ' + e.message);
  }
}

// Promote a saved word into today's Daily deck (leaves the Saved list, #728).
async function savedPromote(wordId, btn) {
  btn.disabled = true;
  const orig = btn.textContent;
  if (typeof holdWidth === 'function') holdWidth(btn);
  btn.textContent = '…';
  try {
    const r = await api('POST', `/api/saved/${wordId}/promote`);
    await _browseReload();
    showQuickAddBanner(`Added to ${r.deck_path}`, false);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = orig;
    showError('Add to Daily failed: ' + e.message);
  }
}

function onBrowseRowClick(e, wordId) {
  if (e.metaKey || e.ctrlKey || _browseSelected.size > 0) {
    if (_browseSelected.has(wordId)) {
      _browseSelected.delete(wordId);
    } else {
      _browseSelected.add(wordId);
    }
    document.querySelectorAll(`.bw-row[data-word-id="${wordId}"]`).forEach(el => {
      el.classList.toggle('bw-row-selected', _browseSelected.has(wordId));
    });
    _updateBrowseActionBar();
  } else {
    openWordDetail(wordId);
  }
}

function _updateBrowseActionBar() {
  const bar = document.getElementById('browse-action-bar');
  const n = _browseSelected.size;
  if (!n) { bar.style.display = 'none'; return; }
  bar.style.display = 'flex';
  document.getElementById('ba-count').textContent = `${n} word${n > 1 ? 's' : ''} selected`;
  // Populate move deck dropdown
  const sel = document.getElementById('ba-move-deck');
  const current = sel.value;
  sel.innerHTML = _browseDecks
    .filter(d => !d.virtual)
    .map(d => `<option value="${d.id}">${d.name}</option>`)
    .join('');
  if (current) sel.value = current;
}

function clearBrowseSelection() {
  _browseSelected.clear();
  document.querySelectorAll('.bw-row-selected').forEach(el => el.classList.remove('bw-row-selected'));
  _updateBrowseActionBar();
}

function toggleBrowseMovePanel() {
  const panel = document.getElementById('ba-move-panel');
  panel.style.display = panel.style.display === 'none' ? '' : 'none';
}

async function browseActionBury() {
  const word_ids = [..._browseSelected];
  try {
    await api('POST', '/api/cards/bulk-bury', { word_ids });
    await _browseReload();
  } catch (e) { showError('Bury failed: ' + e.message); }
}

async function browseActionSuspend() {
  const word_ids = [..._browseSelected];
  try {
    await api('POST', '/api/cards/bulk-suspend', { word_ids });
    await _browseReload();
  } catch (e) { showError('Suspend failed: ' + e.message); }
}

async function browseActionUnleech() {
  const word_ids = [..._browseSelected];
  try {
    const r = await api('POST', '/api/cards/bulk-unleech', { word_ids });
    await _browseReload();
    showQuickAddBanner(`Leech cleared on ${r.count} card${r.count === 1 ? '' : 's'}`, false);
  } catch (e) { showError('Unleech failed: ' + e.message); }
}

async function browseActionDelete() {
  const n = _browseSelected.size;
  const ok = await showConfirm(`Delete ${n} note${n > 1 ? 's' : ''}? This cannot be undone.`);
  if (!ok) return;
  const word_ids = [..._browseSelected];
  try {
    await api('POST', '/api/cards/bulk-delete', { word_ids });
    await _browseReload();
  } catch (e) { showError('Delete failed: ' + e.message); }
}

async function browseActionMove() {
  const deck_id = parseInt(document.getElementById('ba-move-deck').value);
  if (!deck_id) return;
  const word_ids = [..._browseSelected];
  try {
    await api('POST', '/api/cards/bulk-move', { word_ids, deck_id });
    document.getElementById('ba-move-panel').style.display = 'none';
    await _browseReload();
  } catch (e) { showError('Move failed: ' + e.message); }
}

async function _browseReload() {
  const q = document.getElementById('browse-search').value.trim();
  _browseSupersedeLoad();   // a still-streaming load would append to the old list (#1775)
  browseWords = await _fetchAllBrowseWords(null, { firstLimit: 1000 });
  _browseCacheLang = _langQ();
  _browseSelected.clear();
  _updateBrowseActionBar();
  renderBrowseChips();   // unleeching / promoting a word moves it between buckets
  if (_browseCardStatus === 'suggested') return;   // its list is not a word list (#1935)
  if (q) onBrowseSearch(q, { keepScroll: true });
  else renderBrowseWords(_filteredBrowseWords(), { keepScroll: true });
}

// ── Add to deck modal ─────────────────────────────────────────────────────────
let _addToDeckEntryId = null;

function openAddToDeckModal(e, entryId) {
  e.stopPropagation();
  _addToDeckEntryId = entryId;
  const select = document.getElementById('add-to-deck-select');
  // Only decks that already own the three category leaf-decks can take a card:
  // database.add_entry_to_deck() writes into '<parent> · Listening/Reading/Creating'
  // and fails outright when they are missing. Tree roots ('All', 'Français') and
  // the 'Saved' staging deck have none, so offering them guaranteed an error —
  // and under a language tab the root was the *first* option in the list.
  const parentDecks = _browseDecks.filter(
    d => !d.category && !d.virtual && (d.children || []).some(c => c.category));
  if (!parentDecks.length) { showError('No deck with Listening/Reading/Creating sub-decks available'); return; }
  select.innerHTML = parentDecks.map(d => `<option value="${d.id}">${d.name}</option>`).join('');
  document.getElementById('add-to-deck-modal-overlay').style.display = '';
  document.getElementById('add-to-deck-modal').style.display = '';
}

function closeAddToDeckModal() {
  document.getElementById('add-to-deck-modal-overlay').style.display = 'none';
  document.getElementById('add-to-deck-modal').style.display = 'none';
  _addToDeckEntryId = null;
}

async function confirmAddToDeck() {
  const deckId = parseInt(document.getElementById('add-to-deck-select').value);
  if (!deckId || !_addToDeckEntryId) return;
  try {
    await api('POST', `/api/entries/${_addToDeckEntryId}/add-to-deck`, { deck_id: deckId });
    closeAddToDeckModal();
    await _browseReload();
  } catch (e) { showError('Failed to add to deck: ' + e.message); }
}

// Incremental rendering (#1775): ~6,600 rows in one innerHTML froze the phone,
// so only the first BW_CHUNK rows are in the DOM; an IntersectionObserver on a
// sentinel below the list appends the next chunk as it nears the viewport.
const BW_CHUNK = 30;
let _bwSorted = [];      // sorted words behind the current list
let _bwRendered = 0;     // how many of them are in the DOM
let _bwIO = null;

function _bwDisconnect() {
  if (_bwIO) { _bwIO.disconnect(); _bwIO = null; }
}

// The element that actually scrolls the list, or null when the window does.
function _browseScroller() {
  let el = document.getElementById('browse-list');
  while (el && el !== document.body) {
    const oy = getComputedStyle(el).overflowY;
    if ((oy === 'auto' || oy === 'scroll') && el.scrollHeight > el.clientHeight + 1) return el;
    el = el.parentElement;
  }
  return null;
}
function _browseScrollPos(sc) { return sc ? sc.scrollTop : window.scrollY; }
function _browseScrollTo(sc, y) { if (sc) sc.scrollTop = y; else window.scrollTo(0, y); }

function _bwMore(list, sentinel) {
  if (!sentinel.isConnected) { _bwDisconnect(); return; }   // list was replaced
  const holder = list.querySelector('.bw-list');
  if (!holder) { _bwDisconnect(); return; }
  const next = _bwSorted.slice(_bwRendered, _bwRendered + BW_CHUNK);
  holder.insertAdjacentHTML('beforeend', next.map(_wordRow).join(''));
  _bwRendered += next.length;
  if (_bwRendered >= _bwSorted.length) {
    _bwDisconnect();
    sentinel.remove();
  } else if (_bwIO) {
    // Re-observe so the observer reports again if the sentinel is still in range.
    _bwIO.unobserve(sentinel);
    _bwIO.observe(sentinel);
  }
}

function _bwObserve(list) {
  const sentinel = list.querySelector('.bw-more');
  if (!sentinel) return;
  if (!('IntersectionObserver' in window)) {
    // No observer support: fall back to rendering everything.
    while (sentinel.isConnected) _bwMore(list, sentinel);
    return;
  }
  _bwIO = new IntersectionObserver(entries => {
    if (entries.some(e => e.isIntersecting)) _bwMore(list, sentinel);
  }, { root: _browseScroller(), rootMargin: '600px' });
  _bwIO.observe(sentinel);
}

function renderBrowseWords(words, { keepScroll = false } = {}) {
  const list = document.getElementById('browse-list');
  _bwDisconnect();
  if (!words.length) {
    _bwSorted = []; _bwRendered = 0;
    // T62: the account owns no word at all (not just an empty filter) -> empty state.
    // While pages are still arriving an empty list only means "not here yet" (#1775).
    list.innerHTML = _browseLoading
      ? `<div class="browse-empty">${uiText("Nothing here yet — still loading words…")}</div>`
      : browseWords.length === 0
        ? emptyStateHtml('wordsEmpty')
        : `<div class="browse-empty">${uiText("No words found")}</div>`;
    return;
  }
  const sc = _browseScroller();
  const pos = keepScroll && _currentView === 'browse' ? _browseScrollPos(sc) : null;
  _bwSorted = _sortWords(words);
  const n = Math.min(keepScroll ? Math.max(BW_CHUNK, _bwRendered) : BW_CHUNK, _bwSorted.length);
  _bwRendered = n;
  list.innerHTML = `<div class="bw-list">${_bwSorted.slice(0, n).map(_wordRow).join('')}</div>` +
    (n < _bwSorted.length ? '<div class="bw-more"></div>' : '');
  if (pos !== null) _browseScrollTo(sc, pos);
  _bwObserve(list);
}

// Hard-deletes the entry itself, not just its cards — the entry is what a
// Browse row *is*. Irreversible (no trash), hence the confirm; the row is
// removed from the local list rather than re-fetching the whole page.
async function browseDeleteWord(e, wordId) {
  e.stopPropagation();
  const word = browseWords.find(w => w.id === wordId);
  // ★ List rows (#1637) are a staging area: nothing there has review progress
  // to lose, so a confirm is just an extra click. Everywhere else it stays.
  if (!(word && _wordStatus(word) === 'saved')) {
    const ok = await showConfirm(
      `Delete "${word ? word.word_zh : wordId}" and all its cards? This cannot be undone.`);
    if (!ok) return;
  }
  try {
    await api('DELETE', `/api/word/${wordId}`);
    await collapseRow(document.querySelector(`.bw-row[data-word-id="${wordId}"]`));
    browseWords = browseWords.filter(w => w.id !== wordId);
    _browseSelected.delete(wordId);
    _updateBrowseActionBar();
    const q = document.getElementById('browse-search').value.trim();
    if (q) onBrowseSearch(q); else renderBrowseWords(_filteredBrowseWords());
  } catch (err) { showError('Delete failed: ' + err.message); }
}

// ── Starred / Flagged sentences views (#692, #854) ───────────────────────────
// Two independent judgments only possible in the instant you read a sentence
// during review: ★ a good one worth keeping as a positive prompt-tuning example,
// ⚑ a bad one (grammar mistake, awkward phrasing) worth keeping as a negative
// one. Both list sentences, not words, so they share one rendering branch that
// none of the word filters above can handle — this config drives that branch.
const _SENTENCE_VIEWS = {
  starred: {
    field: 'starred', tsField: 'starred_at', apiPath: '/api/starred-sentences',
    toggleUrl: id => `/api/story-sentence/${id}/star`,
    icon: '★', emptyIcon: '☆', emptyShortcut: 'Shift+F', emptyLabel: 'starred',
    undoTitle: 'Remove the star', undoVerb: 'Unstar',
  },
  flagged: {
    field: 'flagged', tsField: 'flagged_at', apiPath: '/api/flagged-sentences',
    toggleUrl: id => `/api/story-sentence/${id}/flag`,
    icon: '⚑', emptyIcon: '⚐', emptyShortcut: 'Shift+G', emptyLabel: 'flagged',
    undoTitle: 'Remove the flag', undoVerb: 'Unflag',
  },
};

let _starredSentencesCache = null;  // avoids a refetch when only the sort changes (#773)
let _flaggedSentencesCache = null;  // same idea, for the flagged view (#854)

function _sentenceCache(kind) {
  return kind === 'starred' ? _starredSentencesCache : _flaggedSentencesCache;
}
function _setSentenceCache(kind, val) {
  if (kind === 'starred') _starredSentencesCache = val; else _flaggedSentencesCache = val;
}

// {kind}-asc = oldest first; anything else (including the default) = newest
// first. Sentences without a timestamp (shouldn't happen, but defensive) sort
// last regardless of direction, same rule as the leeched sort.
function _sortSentenceView(kind, sentences) {
  const cfg = _SENTENCE_VIEWS[kind];
  const asc = _browseSort === `${kind}-asc`;
  const sorted = [...sentences];
  sorted.sort((a, b) => {
    const ka = a[cfg.tsField] || '', kb = b[cfg.tsField] || '';
    if (!ka && !kb) return 0;
    if (!ka) return 1;
    if (!kb) return -1;
    if (ka === kb) return 0;
    return (ka < kb) === asc ? -1 : 1;
  });
  return sorted;
}

// Single paint path for both the fetched and the cached list, so the empty
// state can't go missing on one of them (removing the last sentence goes
// through the cached branch).
function _paintSentenceView(kind, sentences) {
  const cfg = _SENTENCE_VIEWS[kind];
  const list = document.getElementById('browse-list');
  _bwDisconnect();
  if (!sentences.length) {
    list.innerHTML = `<div class="browse-empty">No ${cfg.emptyLabel} sentences yet — press ${cfg.emptyShortcut} ` +
                     `or tap ${cfg.emptyIcon} while reviewing to mark one.</div>`;
    return;
  }
  const rows = _sortSentenceView(kind, sentences);
  list.innerHTML = `<div class="bw-list">${rows.map(s => _sentenceRow(kind, s)).join('')}</div>`;
  list.querySelectorAll('.ss-zh').forEach((node, i) =>
    enableSentenceLookup(node, rows[i].lang || rows[i].story_lang || 'zh'));
}

async function _renderSentenceView(kind) {
  const cfg = _SENTENCE_VIEWS[kind];
  const list = document.getElementById('browse-list');
  const cached = _sentenceCache(kind);
  if (cached) { _paintSentenceView(kind, cached); return; }
  const bar = w => `<span class="sk-line sk-w${w}"></span>`;
  const row = `<div class="bw-row ss-row sk-row"><div class="ss-main"><div class="ss-zh">${bar(80)}</div>` +
    `<div class="ss-trans">${bar(60)}</div><div class="ss-meta">${bar(40)}</div></div></div>`;
  list.innerHTML = `<div class="bw-list" aria-busy="true"><span class="shell-sr" role="status">${uiText("Loading…")}</span>${row.repeat(6)}</div>`;
  let sentences;
  try {
    const r = await api('GET', `${cfg.apiPath}${_langQP('?')}`);
    sentences = r.sentences;
  } catch (e) {
    list.innerHTML = `<div class="browse-empty">Could not load ${cfg.emptyLabel} sentences: ${_escHtml(e.message)}</div>`;
    return;
  }
  if (_browseCardStatus !== kind) return;  // user switched tabs while loading
  _setSentenceCache(kind, sentences);
  _paintSentenceView(kind, sentences);
}

function renderStarredSentences() { return _renderSentenceView('starred'); }
function renderFlaggedSentences() { return _renderSentenceView('flagged'); }

function _sentenceRow(kind, s) {
  const cfg = _SENTENCE_VIEWS[kind];
  const trans = s.sentence_de || s.sentence_fr || s.sentence_en || '';
  const words = (s.words || []).map(w => _escHtml(w.word_zh)).join('、');
  const source = s.source_url
    ? `<a class="ss-source" href="${_escHtml(s.source_url)}" target="_blank" rel="noopener"
          onclick="event.stopPropagation()">${_escHtml(s.source_title || s.source_name || 'source')}</a>`
    : (s.source_title ? `<span class="ss-source">${_escHtml(s.source_title)}</span>` : '');
  const meta = [
    `<span class="ss-mode">${_escHtml(s.mode || 'story')}</span>`,
    s.story_date ? `<span>${_escHtml(s.story_date)}</span>` : '',
    s.deck_name ? `<span>${_escHtml(s.deck_name)}</span>` : '',
    words ? `<span class="ss-words">${words}</span>` : '',
    source,
  ].filter(Boolean).join('<span class="ss-dot">·</span>');

  // The prompt link is the point of the whole feature (#697) — a starred or
  // flagged sentence is only actionable next to the prompt that produced it.
  const promptBtn = s.has_prompt
    ? `<button class="ss-prompt-btn" title="${uiText("Show the prompt that generated this sentence")}"
               onclick="showStoryPrompt(${s.story_id})">${uiText("Show prompt")}</button>`
    : `<button class="ss-prompt-btn" disabled
               title="${uiText("No prompt stored for this story (legacy story, or an offline snapshot — it strips prompt_text)")}">${uiText("Show prompt")}</button>`;

  return `<div class="bw-row ss-row">
    <div class="ss-main">
      <div class="ss-zh">${_escHtml(s.sentence_zh)}</div>
      ${trans ? `<div class="ss-trans">${_escHtml(trans)}</div>` : ''}
      <div class="ss-meta">${meta}</div>
    </div>
    <div class="ss-actions">
      ${promptBtn}
      <button class="ss-unstar" title="${cfg.undoTitle}"
              onclick="_removeFromSentenceView('${kind}', ${s.id}, this)">${cfg.icon}</button>
    </div>
  </div>`;
}

async function _removeFromSentenceView(kind, sentenceId, btn) {
  const cfg = _SENTENCE_VIEWS[kind];
  btn.disabled = true;
  try {
    await api('POST', cfg.toggleUrl(sentenceId), { [cfg.field]: false });
    const cached = _sentenceCache(kind);
    if (cached) _setSentenceCache(kind, cached.filter(s => s.id !== sentenceId));
    const row = btn.closest('.ss-row');
    await collapseRow(row);
    row?.remove();
    if (!document.querySelector('.ss-row')) _renderSentenceView(kind);  // back to empty state
  } catch (e) {
    btn.disabled = false;
    showError(`${cfg.undoVerb} failed: ` + e.message);
  }
}

function renderBrowseSearchResults(primary, secondary, q, { keepScroll = false } = {}) {
  const list = document.getElementById('browse-list');
  _bwDisconnect();   // search results render in full, no infinite scroll (#1775)
  const sc = _browseScroller();
  const pos = keepScroll && _currentView === 'browse' ? _browseScrollPos(sc) : null;
  if (!primary.length && !secondary.length) {
    list.innerHTML = emptyStateHtml('wordsNoMatch', { q });   // escapes q (T62)
    return;
  }
  let html = '';
  if (primary.length) {
    html += `<div class="browse-section-label">Words (${primary.length})</div>
             <div class="bw-list">${_sortWords(primary).map(_wordRow).join('')}</div>`;
  }
  if (secondary.length) {
    html += `<div class="browse-section-label">Found in examples / notes (${secondary.length})</div>
             <div class="bw-list">${_sortWords(secondary).map(_wordRow).join('')}</div>`;
  }
  list.innerHTML = html;
  if (pos !== null) _browseScrollTo(sc, pos);
}

// /api/hanzi is only fetched when the Hanzi chip is first used (#1775).
let _hanziLoaded  = false;
let _hanziLoading = false;

async function _showHanziList(q = '') {
  if (_hanziLoaded) { renderHanziList(_allHanzi, q); return; }
  _browseListLoader('Loading characters…', { hanzi: true });
  renderBrowseChips();
  if (_hanziLoading) return;   // the fetch in flight renders when it lands
  _hanziLoading = true;
  try {
    _allHanzi = await api('GET', '/api/hanzi');
    _hanziLoaded = true;
  } catch (e) {
    showError('Characters failed: ' + e.message);
    if (_browseMode === 'hanzi') _browseListError('Could not load characters: ' + e.message, '_showHanziList()');
    return;
  } finally {
    _hanziLoading = false;
  }
  renderBrowseChips();
  if (_browseMode === 'hanzi') renderHanziList(_allHanzi, document.getElementById('browse-search').value.trim());
}

function renderHanziList(hanzi, q = '') {
  const list = document.getElementById('browse-list');
  _bwDisconnect();
  let items = hanzi;
  if (q) {
    const lq = q.toLowerCase();
    items = hanzi.filter(h =>
      h.char.includes(q) || (h.pinyin || '').toLowerCase().includes(lq) ||
      (h.etymology || '').toLowerCase().includes(lq)
    );
  }
  if (!items.length) {
    list.innerHTML = `<div class="browse-empty">${uiText("No hanzi found")}</div>`;
    return;
  }
  // Group alphabetically by pinyin first letter
  const groups = {};
  items.forEach(h => {
    const key = (h.pinyin || '?')[0].toUpperCase();
    (groups[key] = groups[key] || []).push(h);
  });
  const sortedKeys = Object.keys(groups).sort();
  let html = '';
  for (const key of sortedKeys) {
    html += `<div class="browse-section-label">${key}</div>
             <div class="bw-list">${groups[key].map(_hanziRow).join('')}</div>`;
  }
  list.innerHTML = html;
}

function _hanziRow(h) {
  const hsk = h.hsk_level ? `<span class="bw-hsk">HSK${h.hsk_level}</span>` : '';
  const etym = (h.etymology || '').slice(0, 60) + ((h.etymology || '').length > 60 ? '…' : '');
  return `<div class="bw-row" data-row role="button" tabindex="0" onclick="openHanziDetail(${h.id})">
    <div class="bw-left">
      <span class="bw-hanzi">${h.char}</span>
      <span class="bw-pinyin">${h.pinyin || ''}</span>
    </div>
    <div class="bw-mid"><span class="bw-def">${etym}</span></div>
    <div class="bw-right">${hsk}</div>
  </div>`;
}

// ── Word Detail ───────────────────────────────────────────────────────────────
async function openWordByZh(zh) {
  let word = browseWords.find(w => w.word_zh === zh);
  if (word) { openWordDetail(word.id); return; }
  try {
    _browseSupersedeLoad();
    const all = await _fetchAllBrowseWords(null, { firstLimit: 1000 });
    browseWords = all;
    _browseCacheLang = _langQ();
    const found = all.find(w => w.word_zh === zh);
    if (found) openWordDetail(found.id);
    else showError(`"${zh}" not found`);
  } catch (e) { showError(e.message); }
}

async function openWordDetail(wordId) {
  navPush(`word:${wordId}`);
  // Capture which view we're coming from so we can go back to it
  const views = ['review', 'browse', 'hanzi-detail', 'word-detail', 'stats', 'done', 'decks'];
  _prevView = views.find(v => document.getElementById(`view-${v}`)?.style.display !== 'none') || null;
  _currentWordId = wordId;
  const ticket = viewTicket();   // #1775: inline loader, see openStats
  const known = browseWords.find(w => w.id === wordId);
  showView('word-detail');
  const loader = viewLoaderShow('word-detail', known ? `Loading ${known.word_zh}…` : 'Loading word…');
  try {
    const word = await api('GET', `/api/word/${wordId}`);
    word.cards = await api('GET', `/api/words/${wordId}/cards`);
    if (!viewTicketLive(ticket)) { loader.done(); return; }
    renderWordDetail(word);
    const backBtn = document.getElementById('wd-back-review-btn');
    if (backBtn) backBtn.style.display = _prevView === 'review' ? 'block' : 'none';
    loader.done();
  } catch (e) {
    if (!viewTicketLive(ticket)) { loader.done(); console.warn('word load failed after navigating away', e); return; }
    showError('Failed to load word: ' + e.message);
    loader.error('Could not load word: ' + e.message, () => openWordDetail(wordId));
  }
}

// The same word detail, as a popup instead of a whole-page navigation (#1077).
// Tapping a word inside a review card must not throw Daniel out of the card he
// is answering — he wants to see what is saved about the word and carry on.
// Deliberately shares openWordDetail's fetch shape and renderWordDetail: one
// renderer, one set of ids, nothing to keep in sync.
async function openWordDetailPopup(wordId) {
  const el = document.getElementById('view-word-detail');
  if (!el) return;
  try {
    const word = await api('GET', `/api/word/${wordId}`);
    word.cards = await api('GET', `/api/words/${wordId}/cards`);
    _currentWordId = wordId;
    renderWordDetail(word);
  } catch (e) {
    showError('Failed to load word: ' + e.message);
    return;
  }
  const backBtn = document.getElementById('wd-back-review-btn');
  if (backBtn) backBtn.style.display = 'none';
  document.getElementById('wd-popup-close').style.display = '';
  document.getElementById('wd-popup-overlay').style.display = 'block';
  el.style.display = 'block';
  el.scrollTop = 0;
  document.body.classList.add('wd-popup');
}

function closeWordDetailPopup() {
  if (!document.body.classList.contains('wd-popup')) return;
  document.body.classList.remove('wd-popup');
  document.getElementById('wd-popup-overlay').style.display = 'none';
  document.getElementById('wd-popup-close').style.display = 'none';
  // Back to whatever showView() would have it be: the popup floated the real
  // view element, so leaving it displayed would leave it stranded on the page.
  document.getElementById('view-word-detail').style.display =
    _currentView === 'word-detail' ? 'block' : 'none';
}

// Headword with its article ("la cuenta"), display only (#1294). The edit
// modal edits word_zh itself and must never go through this.
function _withArticle(word, article) {
  return article ? `${article} ${word}` : word;
}

// Verb-Etikett „reg.“ / „irreg.“ (#1315); ohne verb_regularity ausgeblendet
function _setVerbBadge(el, word) {
  if (!el) return;
  const r = word?.verb_regularity;
  el.hidden = !r;
  el.textContent = r === 'irregular' ? 'irreg.' : r === 'regular' ? 'reg.' : '';
  el.classList.toggle('irregular', r === 'irregular');
  el.title = r === 'irregular' ? 'verbo irregular' : r === 'regular' ? 'verbo regular' : '';
}

function renderWordDetail(word) {
  _setVerbBadge(document.getElementById('wd-verb-badge'), word);
  document.getElementById('wd-edit-btn').onclick = () => openWordEditModal(word);
  const regenAllBtn = document.getElementById('wd-regen-all-btn');
  if (regenAllBtn) regenAllBtn.onclick = () => word.id && regenAllFields(word.id);
  _setHeadword(document.getElementById('wd-hanzi'), document.getElementById('wd-form-tag'),
    word, word.article);
  _bindPronunciation(document.getElementById('wd-pronounce'),
    formCardParts(word)?.word || word.word_zh, word.lang || activeLang());
  document.getElementById('wd-pinyin').textContent = word.pinyin || '';
  document.getElementById('wd-def').textContent = word.definition ? `🇬🇧 ${word.definition}` : '';
  const posEl = document.getElementById('wd-pos');
  posEl.textContent = word.pos || '—';
  posEl.style.display = 'inline-block';
  const regEl = document.getElementById('wd-register');
  const regLabels = {
    spoken: '口语', written: '书面语', both: '通用',
    spoken_colloquial: '口语俚语', spoken_neutral: '中性口语',
    neutral: '通用', formal_written: '正式书面语', literary: '文学语体'
  };
  if (word.register) {
    regEl.textContent = regLabels[word.register] || word.register;
    regEl.style.display = 'inline-block';
  } else {
    regEl.style.display = 'none';
  }
  const defZhEl = document.getElementById('wd-def-zh');
  defZhEl.textContent = word.definition_zh || '';
  defZhEl.style.display = word.definition_zh ? 'block' : 'none';
  const defDeEl = document.getElementById('wd-def-de');
  defDeEl.textContent = word.definition_de ? `🇩🇪 ${word.definition_de}` : '';
  defDeEl.style.display = word.definition_de ? 'block' : 'none';
  const conjEl = document.getElementById('wd-conj-row');
  if (conjEl) {
    conjEl.textContent = word.conjugation_row || '';
    conjEl.style.display = word.conjugation_row ? 'block' : 'none';
  }
  const defFrEl = document.getElementById('wd-def-fr');
  defFrEl.textContent = word.definition_fr ? `🇫🇷 ${word.definition_fr}` : '';
  defFrEl.style.display = word.definition_fr ? 'block' : 'none';

  const defRegenEl = document.getElementById('wd-def-regen');
  if (defRegenEl) {
    defRegenEl.innerHTML = word.id
      ? `<button class="field-regen-btn" onclick="event.stopPropagation();regenFields(${word.id},['definition','definition_zh','definition_de','definition_fr','pos'],'wd-def-block')" title="${uiText("Regenerate definitions & part of speech")}">↺</button>`
      : '';
  }

  // Synonyms / antonyms section — collapsible, clickable
  const relEl = document.getElementById('wd-relations-section');
  const synonyms = (word.relations || []).filter(r => r.relation_type === 'synonym');
  const antonyms = (word.relations || []).filter(r => r.relation_type === 'antonym');
  if (synonyms.length || antonyms.length) {
    const _relItem = r =>
      `<span class="wd-rel-item wd-rel-link" title="${r.related_de || ''}"
        onclick="openWordByZh(${_ea(JSON.stringify(r.related_zh))})">${r.related_zh}` +
      (r.related_pinyin ? ` <span class="wd-rel-pin">${r.related_pinyin}</span>` : '') +
      `</span>`;
    let inner = '';
    if (synonyms.length) {
      inner += `<div class="wd-rel-group"><span class="wd-rel-label">近义词</span>`;
      inner += synonyms.map(_relItem).join('');
      inner += `</div>`;
    }
    if (antonyms.length) {
      inner += `<div class="wd-rel-group"><span class="wd-rel-label">反义词</span>`;
      inner += antonyms.map(_relItem).join('');
      inner += `</div>`;
    }
    relEl.innerHTML =
      `<div class="section-label section-toggle" onclick="toggleSection('wd-relations-body')">` +
        `<span id="wd-relations-body-arrow">${SECTION_ARROWS.closed}</span> ${uiText("Relations")}</div>` +
      `<div id="wd-relations-body" style="display:none">${inner}</div>`;
  } else {
    relEl.innerHTML = '';
  }

  // Shared sections (notes, conjugation, word analysis, examples)
  renderConjugationSection(document.getElementById('wd-conjugation-section'), word);
  renderInflectionSection(document.getElementById('wd-inflection-section'), word);
  renderNotesSection(document.getElementById('wd-notes-section'), word.notes, word.id, word.lang);
  renderWordAnalysis(document.getElementById('wd-word-analysis-section'), word, word.id);
  renderEtymologySection(document.getElementById('wd-etymology-section'), word, word.id);
  renderVocabDetail(document.getElementById('wd-examples-section'), word.examples, word.id, word.lang || activeLang());

  // Cards section
  renderWordDetailCards(word.cards || [], word.id);

  // Schedule tile (interval graph / calendar)
  _wdLoadCardTile(word.cards || []);
}

function renderWordDetailCards(cards, wordId) {
  const el = document.getElementById('wd-cards-section');
  if (!cards.length) { el.innerHTML = ''; return; }
  const CAT_FULL = { listening: 'Listening', reading: 'Reading', creating: 'Creating' };
  const STATE_LABEL = { new: 'New', learning: 'Learning', review: 'Review', relearn: 'Relearning', suspended: 'Suspended' };
  const rows = cards.map(c => {
    const isSuspended = c.state === 'suspended';
    const intv  = c.interval > 0 ? `${c.interval}d` : '—';
    const ease  = c.ease ? `${Math.round(c.ease * 100)}%` : '—';
    const due   = c.due ? c.due.slice(0, 10) : '—';
    const isBuried = c.buried_until && c.buried_until >= new Date().toISOString().slice(0, 10);
    return `
      <div class="wd-card-block" id="wd-card-${c.id}">
        <div class="wd-card-head">
          <span class="wd-cat-label">${CAT_FULL[c.category] || c.category}</span>
          <span class="badge badge-${c.state}">${STATE_LABEL[c.state] || c.state}</span>
          ${c.is_leech ? `<span class="badge badge-leech" title="${uiText("Suspended as a leech")}">${uiText("Leech")}</span>` : ''}
          ${isBuried ? `<span class="badge badge-buried">${uiText("Buried")}</span>` : ''}
          <div class="wd-card-menu-wrap">
            <button class="wd-menu-btn" onclick="toggleCardMenu(${c.id}, event)">⋯</button>
            <div class="wd-card-menu" id="wd-menu-${c.id}" style="display:none">
              <button class="wd-menu-item" onclick="cardAction(${c.id}, 'bury', ${wordId})">${uiText("Bury until tomorrow")}</button>
              <button class="wd-menu-item ${isSuspended ? 'wd-menu-item-active' : ''}"
                      onclick="cardAction(${c.id}, 'suspend', ${wordId})">
                ${isSuspended ? 'Unsuspend' : 'Suspend'}
              </button>
              <button class="wd-menu-item" onclick="openMoveCardPanel(${c.id}, event)">${uiText("Move to deck…")}</button>
              <button class="wd-menu-item wd-menu-item-danger"
                      onclick="cardAction(${c.id}, 'reset', ${wordId})">${uiText("Reset to new")}</button>
            </div>
            <div class="wd-move-panel" id="wd-move-${c.id}" style="display:none" onclick="event.stopPropagation()">
              <input id="wd-move-inp-${c.id}" class="wd-deck-picker-input" autocomplete="off" placeholder="Deck…"
                onfocus="wdPickerOpen(this)" oninput="wdPickerFilter(this)" onkeydown="wdPickerKey(event, this)">
              <button onclick="applyMoveCard(${c.id}, ${wordId})">${uiText("Apply")}</button>
            </div>
          </div>
        </div>
        <div class="wd-card-stats">
          <span>Deck <b>${c.deck_path || c.deck_name || '—'}</b></span>
          <span>${uiText("Interval")} <b>${intv}</b></span>
          <span>${uiText("Due")} <b>${due}</b></span>
          <span>${uiText("Ease")} <b>${ease}</b></span>
          <span>${uiText("Lapses")} <b>${c.lapses}</b></span>
        </div>
      </div>`;
  }).join('');
  const CAT_LETTER = { listening: 'L', reading: 'R', creating: 'C' };
  const circles = ['listening', 'reading', 'creating'].map(cat => {
    const c = cards.find(c => c.category === cat);
    const letter = CAT_LETTER[cat];
    if (!c) return `<button class="rcat-btn bw-rcat-missing" disabled title="${cat}: —">${letter}</button>`;
    const isSusp = c.state === 'suspended';
    const cls = `rcat-btn ${isSusp ? 'rcat-susp' : 'rcat-active'}`;
    const tip = `${cat}: ${c.state} — click to ${isSusp ? 'activate' : 'suspend'}`;
    return `<button class="${cls}" title="${tip}" onclick="toggleBrowseDotSuspend(event,${c.id},${wordId})">${letter}</button>`;
  }).join('');
  el.innerHTML = `<div class="wd-section-head wd-cards-head">
    <span>${uiText("Cards")} <span class="wd-cat-circles">${circles}</span></span>
    <span class="wd-cards-head-actions">
      <button class="wd-move-all-btn" onclick="wordCardsToDay(${wordId}, 'today')" title="${uiText("Move cards to today (active cards are reset to new)")}">${uiText("→ Today")}</button>
      <button class="wd-move-all-btn" onclick="wordCardsToDay(${wordId}, 'tomorrow')" title="${uiText("Move cards to tomorrow (active cards are reset to new)")}">${uiText("→ Tomorrow")}</button>
      <button class="wd-move-all-btn" onclick="openMoveAllCardsPanel(${wordId})">${uiText("Move all…")}</button>
    </span>
  </div>
  <div class="wd-move-all-panel" id="wd-move-all-${wordId}" style="display:none" onclick="event.stopPropagation()">
    <input id="wd-move-all-inp-${wordId}" class="wd-deck-picker-input" autocomplete="off" placeholder="Deck…"
      onfocus="wdPickerOpen(this)" oninput="wdPickerFilter(this)" onkeydown="wdPickerKey(event, this)">
    <button onclick="applyMoveAllCards(${wordId})">${uiText("Apply")}</button>
    <button onclick="document.getElementById('wd-move-all-${wordId}').style.display='none';wdPickerClose()">✕</button>
  </div>
  <div class="wd-cards-list">${rows}</div>`;
}

function toggleCardMenu(cardId, e) {
  e.stopPropagation();
  const menu = document.getElementById(`wd-menu-${cardId}`);
  const isOpen = menu.style.display !== 'none';
  closeAllCardMenus();
  if (!isOpen) menu.style.display = 'block';
}

function closeAllCardMenus() {
  document.querySelectorAll('.wd-card-menu').forEach(m => m.style.display = 'none');
  document.querySelectorAll('.wd-move-panel').forEach(p => p.style.display = 'none');
}

document.addEventListener('click', closeAllCardMenus);

async function cardAction(cardId, action, wordId) {
  closeAllCardMenus();
  try {
    await api('POST', `/api/cards/${cardId}/${action}`);
    const word = await api('GET', `/api/word/${wordId}`);
    renderWordDetailCards(word.cards || [], wordId);
  } catch (e) {
    showError(`Action failed: ${e.message}`);
  }
}

function openMoveAllCardsPanel(wordId) {
  const panel = document.getElementById(`wd-move-all-${wordId}`);
  if (!panel) return;
  const isOpen = panel.style.display !== 'none';
  if (isOpen) { panel.style.display = 'none'; wdPickerClose(); return; }
  panel.style.display = 'flex';
  const inp = document.getElementById(`wd-move-all-inp-${wordId}`);
  inp.value = '';
  inp.focus();
}

// Wortdetail: Karten nach heute/morgen holen. Aus ★ List = befördern; schon
// aktive Karten werden nach Rückfrage (mit Auswahl der Kartenarten) als neue
// Karten zurückgesetzt.
async function wordCardsToDay(wordId, day) {
  let done = null;
  await moveWordToDay(wordId, day, (state, text) => {
    if (state === 'done') done = text;
    else if (state === 'error') showError(`Move failed: ${text}`);
  });
  if (done === null) return;
  showNotice(done);
  try {
    const cards = await api('GET', `/api/words/${wordId}/cards`);
    renderWordDetailCards(cards || [], wordId);
  } catch (e) {
    showError(`Move failed: ${e.message}`);
  }
}

async function applyMoveAllCards(wordId) {
  const panel = document.getElementById(`wd-move-all-${wordId}`);
  const inp = document.getElementById(`wd-move-all-inp-${wordId}`);
  const path = inp.value.trim();
  if (!path) return;
  panel.style.display = 'none';
  wdPickerClose();
  try {
    const deck_id = await _wdResolveDeck(path);
    await api('POST', '/api/cards/bulk-move', { word_ids: [wordId], deck_id });
    const word = await api('GET', `/api/word/${wordId}`);
    word.cards = await api('GET', `/api/words/${wordId}/cards`);
    renderWordDetailCards(word.cards || [], wordId);
  } catch (e) {
    showError(`Move failed: ${e.message}`);
  }
}

async function toggleBrowseDotSuspend(e, cardId, wordId) {
  e.stopPropagation();
  const btn = e.currentTarget;
  const isSuspended = btn.classList.contains('rcat-susp');
  const newState = isSuspended ? 'new' : 'suspended';
  try {
    await api('POST', `/api/cards/${cardId}/suspend`);
    // Update in-memory browseWords
    const word = browseWords.find(w => w.id === wordId);
    if (word) {
      const card = word.cards.find(c => c.id === cardId);
      if (card) card.state = newState;
    }
    btn.className = `rcat-btn ${newState === 'suspended' ? 'rcat-susp' : 'rcat-active'}`;
    btn.title = btn.title.replace(/— .+$/, `— ${newState === 'suspended' ? 'click to activate' : 'click to suspend'}`);
  } catch (err) {
    showError('Suspend failed: ' + err.message);
  }
}

function openMoveCardPanel(cardId, e) {
  e.stopPropagation();
  closeAllCardMenus();
  const panel = document.getElementById(`wd-move-${cardId}`);
  document.querySelectorAll('.wd-move-panel').forEach(p => p.style.display = 'none');
  wdPickerClose();
  panel.style.display = 'flex';
  const inp = document.getElementById(`wd-move-inp-${cardId}`);
  inp.value = '';
  inp.focus();
}

async function applyMoveCard(cardId, wordId) {
  const panel = document.getElementById(`wd-move-${cardId}`);
  const inp = document.getElementById(`wd-move-inp-${cardId}`);
  const path = inp.value.trim();
  if (!path) return;
  panel.style.display = 'none';
  wdPickerClose();
  try {
    const deck_id = await _wdResolveDeck(path);
    await api('POST', `/api/cards/${cardId}/move`, { deck_id });
    const word = await api('GET', `/api/word/${wordId}`);
    word.cards = await api('GET', `/api/words/${wordId}/cards`);
    renderWordDetailCards(word.cards || [], wordId);
  } catch (e) {
    showError(`Move failed: ${e.message}`);
  }
}

// ── Word edit (from word-detail view) ────────────────────────────────────────
function openWordEditModal(word) {
  _editFromWord = true;
  _openEditModal(word);
}

// ── Hanzi Regenerate Modal ───────────────────────────────────────────────────
let _regenCharId     = null;
let _regenFromReview = false;

function openHanziRegenModal(charId, char, pinyin, fromReview = false) {
  _regenCharId     = charId;
  _regenFromReview = fromReview;
  document.getElementById('hanzi-regen-char').textContent = char;
  document.getElementById('hanzi-regen-pin').textContent  = pinyin || '';
  document.getElementById('hanzi-regen-modal-overlay').style.display = '';
  document.getElementById('hanzi-regen-modal').style.display         = '';
}

function closeHanziRegenModal() {
  document.getElementById('hanzi-regen-modal-overlay').style.display = 'none';
  document.getElementById('hanzi-regen-modal').style.display         = 'none';
}

async function confirmHanziRegen() {
  closeHanziRegenModal();
  try {
    const updated = await api('POST', `/api/hanzi/${_regenCharId}/regenerate`);
    if (_regenFromReview) {
      // Patch in-memory wordDetails and re-render the card back without navigating away
      if (wordDetails?.characters) {
        wordDetails.characters = wordDetails.characters.map(c =>
          c.char_id === _regenCharId
            ? { ...c, etymology: updated.etymology, other_meanings: updated.other_meanings }
            : c
        );
      }
      _callRenderWordAnalysis();
    } else {
      if (_currentWordId) await openWordDetail(_currentWordId);
    }
  } catch (e) {
    showError('Regeneration failed: ' + e.message);
  }
}

// ── Hanzi Detail ─────────────────────────────────────────────────────────────
async function openHanziDetail(charId) {
  navPush(`hanzi:${charId}`);
  _currentHanziId = charId;
  const ticket = viewTicket();   // #1775: inline loader, see openStats
  showView('hanzi-detail');
  const loader = viewLoaderShow('hanzi-detail', 'Loading character…');
  try {
    const hanzi = await api('GET', `/api/hanzi/${charId}`);
    if (!viewTicketLive(ticket)) { loader.done(); return; }
    renderHanziDetail(hanzi);
    loader.done();
  } catch (e) {
    if (!viewTicketLive(ticket)) { loader.done(); console.warn('hanzi load failed after navigating away', e); return; }
    showError('Failed to load hanzi: ' + e.message);
    loader.error('Could not load character: ' + e.message, () => openHanziDetail(charId));
  }
}

function renderHanziDetail(h) {
  document.getElementById('hd-char').textContent   = h.char || '';
  document.getElementById('hd-pinyin').textContent = h.pinyin || '';
  const tradRow = document.getElementById('hd-trad-row');
  if (h.traditional) {
    document.getElementById('hd-trad').textContent = h.traditional;
    tradRow.style.display = '';
  } else {
    tradRow.style.display = 'none';
  }
  document.getElementById('hd-edit-btn').onclick = () => openHanziEditModal(h);

  let bodyHtml = '';

  if (h.etymology) {
    bodyHtml += `<div class="wd-section-head">${uiText("Etymology")}</div>
      <div class="wd-section-body"><div class="wd-etym">${h.etymology}</div></div>`;
  }

  const compounds = Array.isArray(h.compounds) ? h.compounds : [];
  if (compounds.length) {
    bodyHtml += `<div class="wd-section-head">${uiText("Compounds")}</div>
      <div class="wd-section-body"><div class="hd-compounds">` +
      compounds.map(c => {
        const zh = c.compound_zh || c.simplified || String(c);
        const tip = c.meaning ? ` title="${c.meaning}"` : '';
        return `<span class="hd-compound"${tip}>${zh}</span>`;
      }).join('') +
      `</div></div>`;
  }

  if (h.words?.length) {
    bodyHtml += `<div class="wd-section-head">Words containing ${h.char}</div>
      <div class="wd-section-body bw-list">` +
      h.words.map(w => `<div class="bw-row" data-row role="button" tabindex="0" onclick="openWordDetail(${w.id})">
        <div class="bw-left"><span class="bw-hanzi">${w.word_zh}</span><span class="bw-pinyin">${w.pinyin||''}</span></div>
        <div class="bw-mid"><span class="bw-def">${(w.definition||'').slice(0,60)}</span></div>
      </div>`).join('') +
      `</div>`;
  }

  document.getElementById('hd-body').innerHTML = bodyHtml || `<div class="browse-empty">${uiText("No data")}</div>`;
}

// ── Hanzi edit modal ──────────────────────────────────────────────────────────
let _editHanziId = null;

function openHanziEditModal(h) {
  _editHanziId = h.id;
  document.getElementById('hedit-pinyin').value    = h.pinyin    || '';
  document.getElementById('hedit-trad').value      = h.traditional || '';
  document.getElementById('hedit-hsk').value       = h.hsk_level != null ? h.hsk_level : '';
  document.getElementById('hedit-etym').value      = h.etymology  || '';
  document.getElementById('hedit-compounds').value = Array.isArray(h.compounds)
    ? JSON.stringify(h.compounds, null, 2)
    : (h.compounds || '');
  document.getElementById('hanzi-edit-modal-overlay').style.display = '';
  document.getElementById('hanzi-edit-modal').style.display         = '';
}
function closeHanziEditModal() {
  document.getElementById('hanzi-edit-modal-overlay').style.display = 'none';
  document.getElementById('hanzi-edit-modal').style.display         = 'none';
}
async function saveHanziEdit() {
  const body = {
    pinyin:        document.getElementById('hedit-pinyin').value.trim(),
    traditional:   document.getElementById('hedit-trad').value.trim(),
    hsk_level:     document.getElementById('hedit-hsk').value ? parseInt(document.getElementById('hedit-hsk').value) : null,
    etymology:     document.getElementById('hedit-etym').value.trim(),
    compounds:     document.getElementById('hedit-compounds').value.trim(),
  };
  try {
    const updated = await api('PUT', `/api/hanzi/${_editHanziId}`, body);
    closeHanziEditModal();
    renderHanziDetail(updated);
  } catch (e) {
    showError('Save failed: ' + e.message);
  }
}

// ── Stats ────────────────────────────────────────────────────────────────────
async function openStats() {
  navPush('stats');
  // #1775: show the view at once with an inline loader instead of the
  // full-screen loading page; a later navigation drops this result.
  const ticket = viewTicket();
  showView('stats');
  // #1826: last /api/stats result from localStorage, shown at once (dimmed)
  // while the fresh numbers load.
  let cachedStats = null;
  try {
    const raw = localStorage.getItem('statsCache');
    if (raw) cachedStats = JSON.parse(raw);
  } catch (e) { console.warn('stats cache unreadable', e); }
  const statsView = document.getElementById('view-stats');
  let loader;
  if (cachedStats) {
    try {
      renderStats(cachedStats);
      applyProgressEmptyState();
    } catch (e) {
      // An old cache shape must not block the fresh load.
      console.warn('cached stats not drawn', e);
      cachedStats = null;
    }
  }
  if (cachedStats) {
    if (statsView) statsView.classList.add('stats-stale');
    loader = { done() {}, error() {} };
  } else {
    loader = viewLoaderShow('stats', 'Loading stats…');
  }
  // Start the charts now: their placeholders reserve the space before the
  // stats arrive, so nothing below them jumps later.
  if (typeof initHomeCalendar === 'function') initHomeCalendar();
  if (typeof initHomeEvolution === 'function') initHomeEvolution();
  if (cachedStats) applyProgressEmptyState();
  const unstale = () => { if (statsView) statsView.classList.remove('stats-stale'); };
  try {
    const [data] = await Promise.all([
      api('GET', '/api/stats'),
      // T62: fresh "no reviews yet" fact for the empty state.
      refreshFirstUseState().catch(e => { console.warn('first-use state unavailable', e); }),
    ]);
    if (!viewTicketLive(ticket)) { unstale(); loader.done(); return; }
    renderStats(data);
    // Calendar heatmap + evolution chart live on the Progress page (#1764).
    if (typeof initHomeCalendar === 'function') initHomeCalendar();
    if (typeof initHomeEvolution === 'function') initHomeEvolution();
    applyProgressEmptyState();
    unstale();
    loader.done();
    try { localStorage.setItem('statsCache', JSON.stringify(data)); }
    catch (e) { console.warn('stats cache not saved', e); }
  } catch (e) {
    unstale();
    if (!viewTicketLive(ticket)) { loader.done(); console.warn('stats load failed after navigating away', e); return; }
    showError('Stats failed: ' + e.message);
    if (!cachedStats) loader.error('Could not load stats: ' + e.message, openStats);
  }
}
