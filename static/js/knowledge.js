
// ── Knowledge base: one unified material library ────────────────────────────
// #936 (umbrella #934) replaced the four kind sub-tabs (podcast/video/reel/
// article, #653/#764) with a SINGLE list. Kind is now just one filter among
// several, because "which of the four buckets did I put this in" is not how
// Daniel looks for something — "the thing I processed last week by that
// author" is. Two parallel list implementations were also two places to fix
// every future sort and filter, so the tabs are gone rather than kept
// alongside.
//
// Screens (_knowledgeScreen):
//   'list'  the unified material list — sort bar, filter bar, one Add button
//   'feed'  one RSS feed's episodes (unchanged from #502; reachable from the
//           feed filter chip and from the feeds screen)
//   'feeds' RSS feed management (add/delete/auto-process/detail level) — it
//           moved off the old podcast tab into its own screen behind the
//           header's 📡 button
// Layer 3 (item detail) is shared by all of them, unchanged.
//
// Hash routes (the bare "podcast" prefix is kept working FOREVER — episode
// links already went out in notification emails and Signal messages):
//   #podcast-<id>      / #knowledge-<id>       -> item detail
//   #podcast-feed-<id> / #knowledge-feed-<id>  -> one feed's episodes
//   #knowledge-podcast|video|reel|article      -> the unified list with that
//                                                 kind preselected as a filter
//                                                 (the /knowledge/<kind>
//                                                 redirect's target, #704)
// The tab form is letters-only and the other two digits-only, so they can
// never collide.
const PODCAST_STATUS_LABEL = {
  summarized:    'Summarized',
  no_transcript: 'No transcript',
  error:         'Error',
  pending:       'Pending',
  processing:    'processing…',
};
const PODCAST_STATUS_CLASS = {
  summarized:    'podcast-badge-ok',
  no_transcript: 'podcast-badge-muted',
  error:         'podcast-badge-error',
  pending:       'podcast-badge-pending',
  processing:    'podcast-badge-pending',
};

const KNOWLEDGE_KIND_LABEL = {
  podcast: '🎙️ Podcast', video: '📺 Video',
  article: '📄 Article', newsletter: '📰 Newsletter',
  audiobook: '🎧 Audiobook',
};
const KNOWLEDGE_PLATFORM_LABEL = {
  youtube: 'YouTube', instagram: 'Instagram', podcast: 'Podcast RSS',
  web: 'Web', upload: 'Upload', paste: 'Paste', email: 'E-Mail', signal: 'Signal',
};
// Label + backend sort key. Must stay in sync with database.EPISODE_SORTS —
// an unknown key doesn't 400, it silently falls back to the default order,
// which would look like "the sort button does nothing".
const KNOWLEDGE_SORTS = [
  ['processed_at', 'Date'],
  ['published_at', 'Published'],
  ['created_at',   'Added'],
  ['title',        'Title'],
  ['author',       'Author'],
  ['duration',     'Length'],
];
const KNOWLEDGE_SINCE = [['', 'Any time'], ['7', 'Last 7 days'],
                         ['30', 'Last 30 days'], ['365', 'This year']];

let _podcastFeeds = [];
let _podcastEpisodes = [];
let _podcastConfig = null;
let _podcastCurrentFeedId = null;   // 'feed' screen: whose episodes are shown
let _podcastPollTimer = null;       // re-poll while any listed item is "processing"
let _knowledgeFacets = null;        // GET /api/knowledge/facets — the filter bar's option lists
let _knowledgeScreen = 'list';      // 'list' | 'feed' | 'feeds'
let _knowledgeAddOpen = false;
let _knowledgeAddMode = 'link';     // 'link' | 'text' | 'file' | 'feed'

// Filters live in localStorage: Daniel comes back to this page many times a
// day and re-picking the same three filters every time is the kind of friction
// that makes a filter bar go unused.
const KNOWLEDGE_FILTER_DEFAULTS = {
  sort: 'processed_at', order: 'desc',
  kind: [], platform: [], author: [], tag: [], status: [],
  since: '', archived: false, listId: null,
};
function _loadKnowledgeFilters() {
  try {
    const saved = JSON.parse(localStorage.getItem('knowledgeFilters') || '{}');
    // Merge onto the defaults rather than trusting the stored object: a
    // filter added in a later version must not be `undefined` for anyone who
    // already has a saved blob.
    return { ...KNOWLEDGE_FILTER_DEFAULTS, ...saved };
  } catch (e) { return { ...KNOWLEDGE_FILTER_DEFAULTS }; }
}
let _kFilters = _loadKnowledgeFilters();

function _saveKnowledgeFilters() {
  try { localStorage.setItem('knowledgeFilters', JSON.stringify(_kFilters)); }
  catch (e) { /* private mode / quota — filtering still works this session */ }
}

function _clearPodcastPoll() {
  if (_podcastPollTimer) { clearTimeout(_podcastPollTimer); _podcastPollTimer = null; }
}

function _isInstagramEpisode(ep) {
  // platform (#935) is now authoritative; the URL check stays as the fallback
  // for any row that predates the backfill or was hand-edited to blank.
  if (ep.platform) return ep.platform === 'instagram';
  let host = '';
  try { host = new URL(ep.youtube_url || '').hostname; } catch (e) { return false; }
  return /(^|\.)instagram\.com$/.test(host);
}

// A row stays self-describing wherever it's rendered (#761): the icon says
// what kind of material this is, since the list no longer sits inside a tab
// that already answered that.
function _knowledgeSourceIcon(ep) {
  if (_isInstagramEpisode(ep)) return '📱 ';
  return ({ podcast: '🎙️ ', video: '📺 ', article: '📄 ', newsletter: '📰 ', audiobook: '🎧 ' })[ep.kind] || '';
}

// Query string for the material list. Every axis repeats (?tag=a&tag=b), which
// the backend reads as OR-within-axis / AND-across-axes.
function _knowledgeQuery() {
  const p = new URLSearchParams();
  p.set('limit', '1000');
  p.set('sort', _kFilters.sort);
  p.set('order', _kFilters.order);
  for (const axis of ['kind', 'platform', 'author', 'tag', 'status']) {
    for (const v of _kFilters[axis] || []) p.append(axis, v);
  }
  if (_kFilters.since) {
    const days = parseInt(_kFilters.since, 10);
    if (days > 0) {
      const d = new Date(Date.now() - days * 86400000);
      p.set('since', d.toISOString().slice(0, 10));
    }
  }
  if (_kFilters.archived) p.set('include_archived', 'true');
  if (_kFilters.listId != null) p.set('list_id', String(_kFilters.listId));
  return p.toString();
}

// ── Screen: the unified material list ───────────────────────────────────────

// `tab` (optional) comes from the #knowledge-<kind> hash route and the
// /knowledge/<kind> redirect (#704). Those links predate #936 and must keep
// working, so a tab name is translated into the equivalent filter: 'reel' is
// platform=instagram (it was always a frontend-only split of kind=video,
// #764), everything else is a kind.
async function openKnowledge(tab) {
  navPush('knowledge:list');
  if (tab) {
    _kFilters.kind = [];
    _kFilters.platform = [];
    if (tab === 'reel') _kFilters.platform = ['instagram'];
    else if (tab) _kFilters.kind = [tab];
    _saveKnowledgeFilters();
  }
  _clearPodcastPoll();
  _podcastCurrentFeedId = null;
  _knowledgeScreen = 'list';
  setLoading('Loading…');
  await _loadKnowledgeList();
}

async function _loadKnowledgeList() {
  _clearPodcastPoll();
  _podcastCurrentFeedId = null;
  _knowledgeScreen = 'list';
  try {
    const [episodes, facets] = await Promise.all([
      api('GET', `/api/podcast/episodes?${_knowledgeQuery()}`),
      api('GET', '/api/knowledge/facets'),
    ]);
    _podcastEpisodes = episodes || [];
    _knowledgeFacets = facets || null;
    // facets already carries the list catalog — no second request for it.
    _knowledgeLists = facets?.lists || _knowledgeLists;
    _renderKnowledgeList();
    showView('knowledge');
    _initKnowledgeSwipe();
    _schedulePodcastPollIfNeeded();
  } catch (e) {
    showError('Knowledge failed: ' + e.message);
    showView('decks');
  }
}

// Re-fetch after a filter change without the full-screen loading flash — the
// bar stays put, only the rows below it swap.
async function _refreshKnowledgeList() {
  try {
    const [episodes, lists] = await Promise.all([
      api('GET', `/api/podcast/episodes?${_knowledgeQuery()}`),
      api('GET', '/api/knowledge/lists'),
    ]);
    _podcastEpisodes = episodes || [];
    _knowledgeLists = lists || _knowledgeLists;
    _renderKnowledgeList();
    _schedulePodcastPollIfNeeded();
  } catch (e) {
    showError('Knowledge failed: ' + e.message);
  }
}

function _knowledgeOptionsHtml(axis, facetKey, labels) {
  const opts = (_knowledgeFacets?.[facetKey] || [])
    .filter(o => !(_kFilters[axis] || []).includes(o.value))
    .map(o => `<option value="${_escHtml(o.value)}">${_escHtml((labels && labels[o.value]) || o.value)} (${o.count})</option>`)
    .join('');
  return opts;
}

// One <select> per axis that ADDS a chip and resets itself. Plain selects
// rather than a custom multi-select widget: no build step here, and the
// native picker is the one control that is genuinely good on iOS.
let _knowledgeFiltersOpen = (() => {
  try { return localStorage.getItem('knowledgeFiltersOpen') === '1'; } catch (e) { return false; }
})();

// One document-level listener closes any open dropdown (details.kn-menu) when
// the click lands outside it. Registered once; the detail page re-renders its
// innerHTML often, so per-render listeners would pile up.
if (!window._knMenuListenerBound) {
  window._knMenuListenerBound = true;
  document.addEventListener('click', (ev) => {
    document.querySelectorAll('details.kn-menu[open]').forEach(d => {
      if (!d.contains(ev.target)) d.open = false;
    });
  });
}

function knowledgeToggleFilters() {
  _knowledgeFiltersOpen = !_knowledgeFiltersOpen;
  try { localStorage.setItem('knowledgeFiltersOpen', _knowledgeFiltersOpen ? '1' : '0'); } catch (e) { /* private mode */ }
  _renderKnowledgeList();
}

function knowledgeToggleKind(v) {
  const cur = _kFilters.kind || [];
  _kFilters.kind = cur.includes(v) ? cur.filter(k => k !== v) : [...cur, v];
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}
function knowledgeClearKinds() {
  _kFilters.kind = [];
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}

// Kind is a row of pills (not a dropdown): it is the one axis you flip between
// all day, so it should be one tap away.
function _knowledgeKindPillsHtml() {
  const kinds = _knowledgeFacets?.kinds || [];
  const sel = _kFilters.kind || [];
  const pill = (active, onclick, label, count) =>
    `<button class="kn-kind-pill${active ? ' active' : ''}" onclick="${onclick}">${label}${
      count != null ? ` <span class="kn-kind-count">${count}</span>` : ''}</button>`;
  const pills = kinds.map(k => pill(sel.includes(k.value),
    `knowledgeToggleKind(${JSON.stringify(k.value).replace(/"/g, '&quot;')})`,
    _escHtml(KNOWLEDGE_KIND_LABEL[k.value] || k.value), k.count));
  return `<div class="kn-kind-pills">${pill(!sel.length, 'knowledgeClearKinds()', 'All', null)}${pills.join('')}</div>`;
}

function _knowledgeActiveFilterCount() {
  return ['platform', 'author', 'tag', 'status'].reduce((n, a) => n + (_kFilters[a] || []).length, 0)
    + (_kFilters.since ? 1 : 0) + (_kFilters.archived ? 1 : 0);
}

function _knowledgeFilterBarHtml() {
  const axes = [
    ['platform', 'platforms', 'Platform', KNOWLEDGE_PLATFORM_LABEL],
    ['author', 'authors', 'Author', null],
    ['tag', null, 'Tag', null],
    ['status', 'statuses', 'Status', null],
  ];
  const selects = axes.map(([axis, facetKey, label, labels]) => {
    const opts = axis === 'tag'
      ? (_knowledgeFacets?.tags || [])
          .filter(t => !(_kFilters.tag || []).includes(t.name))
          .map(t => `<option value="${_escHtml(t.name)}">${_escHtml(t.name)} (${t.count})</option>`).join('')
      : _knowledgeOptionsHtml(axis, facetKey, labels);
    if (!opts) return '';
    return `<label class="kn-field"><span class="kn-field-label">${label}</span>
            <select class="kn-select"
                    onchange="knowledgeAddFilter('${axis}', this.value); this.selectedIndex=0">
              <option value="">Add…</option>${opts}
            </select></label>`;
  }).join('');

  const sinceOpts = KNOWLEDGE_SINCE.map(([v, l]) =>
    `<option value="${v}" ${_kFilters.since === v ? 'selected' : ''}>${l}</option>`).join('');
  const archivedCount = _knowledgeFacets?.archived_count || 0;

  return `<div class="kn-filter-panel">
    <div class="kn-filter-grid">
      ${selects}
      <label class="kn-field"><span class="kn-field-label">Time</span>
        <select class="kn-select" onchange="knowledgeSetSince(this.value)">${sinceOpts}</select></label>
    </div>
    ${archivedCount ? `<label class="kn-filter-archived">
      <input type="checkbox" ${_kFilters.archived ? 'checked' : ''} onchange="knowledgeToggleArchived(this.checked)">
      Show archived (${archivedCount})
    </label>` : ''}
  </div>`;
}

function _knowledgeChipsHtml() {
  const chips = [];
  const labelFor = {
    kind: (v) => KNOWLEDGE_KIND_LABEL[v] || v,
    platform: (v) => KNOWLEDGE_PLATFORM_LABEL[v] || v,
    author: (v) => v, tag: (v) => '#' + v, status: (v) => v,
  };
  for (const axis of ['platform', 'author', 'tag', 'status']) {
    for (const v of _kFilters[axis] || []) {
      chips.push(`<button class="knowledge-chip" onclick="knowledgeRemoveFilter('${axis}', ${JSON.stringify(v).replace(/"/g, '&quot;')})">
        ${_escHtml(labelFor[axis](v))} ✕</button>`);
    }
  }
  if (!chips.length) return '';
  return `<div class="knowledge-chips">${chips.join('')}
    <button class="knowledge-chip knowledge-chip-clear" onclick="knowledgeClearFilters()">Clear all</button></div>`;
}

function _knowledgeSortBarHtml() {
  const opts = KNOWLEDGE_SORTS.map(([v, l]) =>
    `<option value="${v}" ${_kFilters.sort === v ? 'selected' : ''}>${l}</option>`).join('');
  const arrow = _kFilters.order === 'asc' ? '↑' : '↓';
  return `<div class="kn-sort">
    <select onchange="knowledgeSetSort(this.value)" title="Sort by">${opts}</select>
    <button onclick="knowledgeToggleOrder()"
            title="${_kFilters.order === 'asc' ? 'Ascending' : 'Descending'}">${arrow}</button>
  </div>`;
}

function _knowledgeToolbarHtml() {
  const n = _knowledgeActiveFilterCount();
  return `<div class="kn-toolbar">
    ${_knowledgeListsBarHtml()}
    <span style="flex:1"></span>
    <button class="kn-chip-btn${_knowledgeFiltersOpen ? ' pressed' : ''}" onclick="knowledgeToggleFilters()">⚙ Filters${
      n ? `<span class="kn-badge">${n}</span>` : ''}</button>
    ${_knowledgeSortBarHtml()}
  </div>`;
}

function _renderKnowledgeList() {
  const el = document.getElementById('view-knowledge-content');
  if (!el) return;
  const anyFilter = ['kind', 'platform', 'author', 'tag', 'status']
    .some(a => (_kFilters[a] || []).length) || _kFilters.since;
  const grouped = ['processed_at', 'published_at', 'created_at'].includes(_kFilters.sort);
  let lastDay = null;
  const rows = _podcastEpisodes.map(ep => {
    let header = '';
    if (grouped) {
      const day = _knowledgeDayKey(ep);
      if (day !== lastDay) {
        header = `<div class="knowledge-day-header">${_escHtml(_knowledgeDayLabel(day))}</div>`;
        lastDay = day;
      }
    }
    return header + _knowledgeMaterialRowHtml(ep, grouped);
  }).join('') ||
    `<div class="keymap-hint">${anyFilter
      ? 'Nothing matches these filters.'
      : 'Nothing here yet — use ＋ Add to paste a link, some text or a file.'}</div>`;
  const total = _podcastEpisodes.length;
  const unprocessed = _podcastEpisodes.filter(e => e.status !== 'summarized').length;
  el.innerHTML = `
    <div class="kn-header">
      <div class="kn-header-text">
        <h2 class="kn-h2">Knowledge</h2>
        <div class="kn-sub">${total} item${total === 1 ? '' : 's'}${unprocessed ? ` · ${unprocessed} unprocessed` : ''}</div>
      </div>
      <div class="kn-header-actions">
        <button class="kn-icon-btn" onclick="openKnowledgeTags()" title="Manage tags">🏷<span class="kn-btn-label"> Tags</span></button>
        <button class="kn-icon-btn" onclick="openMailbox()" title="Gmail inbox — pick what to read">📬<span class="kn-btn-label"> Inbox</span></button>
        <button class="kn-icon-btn" onclick="openKnowledgeSubs()" title="Newsletters and podcast feeds you subscribe to">📡<span class="kn-btn-label"> Subscriptions</span></button>
        <button class="kn-primary-btn" onclick="toggleKnowledgeAdd()">${_knowledgeAddOpen ? '✕ Close' : '＋ Add'}</button>
      </div>
    </div>
    ${_knowledgeAddOpen ? _knowledgeAddPanelHtml() : ''}
    ${_knowledgeSearchBarHtml()}
    ${_knowledgeSearchResults !== null ? _knowledgeSearchResultsHtml() : `
    ${_knowledgeKindPillsHtml()}
    ${_knowledgeToolbarHtml()}
    ${_knowledgeFiltersOpen ? _knowledgeFilterBarHtml() : ''}
    ${_knowledgeChipsHtml()}
    <div class="podcast-list">${rows}</div>`}`;
  const box = document.getElementById('knowledge-search-input');
  // Re-focus after the re-render, and put the caret at the end: this input is
  // rebuilt on every keystroke's response, and losing focus mid-word would
  // make the search box unusable.
  if (box && _knowledgeSearchFocused) { box.focus(); box.selectionStart = box.selectionEnd = box.value.length; }
}

// ── Search (#939) ───────────────────────────────────────────────────────────
// Searches everything: titles, transcripts, both AI summaries and every
// per-language rendition. It replaces the list rather than filtering it —
// relevance order and "which field did this match in?" are the point, and
// neither survives being folded into the sort/filter bar.
let _knowledgeSearchQuery = '';
let _knowledgeSearchResults = null;   // null = not searching; [] = no hits
let _knowledgeSearchTimer = null;
let _knowledgeSearchFocused = false;

function _knowledgeSearchBarHtml() {
  return `<div class="kn-search">
    <span class="kn-search-icon">🔍</span>
    <input type="text" id="knowledge-search-input"
           placeholder="Search titles, transcripts, summaries, translations…"
           value="${_escHtml(_knowledgeSearchQuery)}"
           oninput="onKnowledgeSearchInput(this.value)"
           onfocus="_knowledgeSearchFocused = true"
           onblur="_knowledgeSearchFocused = false">
    ${_knowledgeSearchQuery ? `<button class="kn-search-clear" onclick="clearKnowledgeSearch()" title="Clear search">✕</button>` : ''}
  </div>`;
}

function onKnowledgeSearchInput(value) {
  _knowledgeSearchQuery = value;
  _knowledgeSearchFocused = true;
  if (_knowledgeSearchTimer) clearTimeout(_knowledgeSearchTimer);
  if (!value.trim()) {
    _knowledgeSearchResults = null;
    _renderKnowledgeList();
    return;
  }
  // Debounced: this hits FTS over every transcript in the library, and firing
  // it per keystroke would queue up requests whose answers arrive out of order.
  _knowledgeSearchTimer = setTimeout(() => _runKnowledgeSearch(value), 250);
}

async function _runKnowledgeSearch(query) {
  try {
    const results = await api('GET', `/api/knowledge/search?q=${encodeURIComponent(query)}`);
    // A slow response for an older query must not overwrite a newer one.
    if (query !== _knowledgeSearchQuery) return;
    _knowledgeSearchResults = results || [];
    _renderKnowledgeList();
  } catch (e) {
    showError('Search failed: ' + e.message);
  }
}

function clearKnowledgeSearch() {
  _knowledgeSearchQuery = '';
  _knowledgeSearchResults = null;
  if (_knowledgeSearchTimer) clearTimeout(_knowledgeSearchTimer);
  _renderKnowledgeList();
}

// The server marks matches with \x02/\x03 — characters that cannot occur in
// real text. Escape the snippet FIRST, then turn the sentinels into <mark>:
// this text was written by an AI or copied off the web, so it never gets to
// contribute markup of its own.
function _knowledgeSnippetHtml(snippet) {
  return _escHtml(snippet || '')
    .split('\u0002').join('<mark>')
    .split('\u0003').join('</mark>');
}

function _knowledgeSearchResultsHtml() {
  const results = _knowledgeSearchResults || [];
  if (!results.length) {
    return `<div class="keymap-hint">Nothing matches “${_escHtml(_knowledgeSearchQuery)}”.</div>`;
  }
  const rows = results.map(r => {
    const clickable = r.status === 'summarized';
    return `<div class="podcast-row${clickable ? ' podcast-row-clickable' : ''}"
                 ${clickable ? `onclick="openKnowledgeItem(${r.episode_id})"` : ''}>
      <span class="podcast-row-title podcast-row-title-stack">
        <span>${_knowledgeSourceIcon(r)}${_escHtml(r.title || '(untitled)')}</span>
        <span class="knowledge-snippet">${_knowledgeSnippetHtml(r.snippet)}</span>
        <span class="knowledge-snippet-fields">${r.fields.map(f => _escHtml(f)).join(' · ')}</span>
      </span>
      <span class="podcast-row-meta">
        ${r.author ? `<span class="podcast-row-date">${_escHtml(r.author)}</span>` : ''}
        <span class="podcast-row-date">${_localDate(r.processed_at || r.published_at || r.created_at || '')}</span>
      </span>
    </div>`;
  }).join('');
  return `<div class="knowledge-sort-row">
      <span class="keymap-label">Search results</span>
      <span class="knowledge-count">${results.length} item${results.length === 1 ? '' : 's'}</span>
    </div>
    <div class="podcast-list">${rows}</div>`;
}

function knowledgeAddFilter(axis, value) {
  if (!value) return;
  if (!(_kFilters[axis] || []).includes(value)) _kFilters[axis] = [...(_kFilters[axis] || []), value];
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}
function knowledgeRemoveFilter(axis, value) {
  _kFilters[axis] = (_kFilters[axis] || []).filter(v => v !== value);
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}
function knowledgeClearFilters() {
  _kFilters = { ..._kFilters, kind: [], platform: [], author: [], tag: [], status: [],
                since: '', listId: null };
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}
function knowledgeSetSort(sort) {
  _kFilters.sort = sort;
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}
function knowledgeToggleOrder() {
  _kFilters.order = _kFilters.order === 'asc' ? 'desc' : 'asc';
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}
function knowledgeSetSince(v) {
  _kFilters.since = v;
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}
function knowledgeToggleArchived(checked) {
  _kFilters.archived = !!checked;
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}

// A row shows what the filters filter on — kind icon, title, author, platform,
// tags, the processed date. Without those the filter bar would be operating on
// data the list never displays.
//
// The row is wrapped in a swipe container (#940): the two coloured action
// panes sit behind it and are revealed as the row itself is dragged sideways.
// list_date is the server-normalized UTC 'YYYY-MM-DD HH:MM:SS' the list was
// sorted by (#1259). Returns a Date, or null for empty/invalid.
function _utcListDate(s) {
  if (!s) return null;
  const d = new Date(String(s).replace(' ', 'T') + 'Z');
  return isNaN(d.getTime()) ? null : d;
}

// Berlin-local day (YYYY-MM-DD) of a row, '' when it has no date.
function _knowledgeDayKey(ep) {
  const d = _utcListDate(ep.list_date);
  return d ? _localDate(d.toISOString()) : '';
}

function _knowledgeDayLabel(day) {
  if (!day) return 'No date';
  const now = new Date();
  if (day === _localDate(now.toISOString())) return 'Today';
  if (day === _localDate(new Date(now.getTime() - 86400000).toISOString())) return 'Yesterday';
  const d = new Date(day + 'T12:00:00Z');  // noon UTC: same calendar day in Berlin
  const opts = { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'Europe/Berlin' };
  if (day.slice(0, 4) !== _localDate(now.toISOString()).slice(0, 4)) opts.year = 'numeric';
  return d.toLocaleDateString('en-GB', opts);
}

function _knowledgeMaterialRowHtml(ep, grouped) {
  const status = ep.status || 'pending';
  const label = PODCAST_STATUS_LABEL[status] || status;
  const cls = PODCAST_STATUS_CLASS[status] || 'podcast-badge-muted';
  const clickable = status === 'summarized';
  const listDate = _utcListDate(ep.list_date);
  const date = grouped ? '' : (listDate
    ? _localDate(listDate.toISOString())
    : _localDate(ep.processed_at || ep.published_at || ep.created_at || ''));
  let source = ep.author || '';
  if (!source && ep.youtube_url) {
    try { source = new URL(ep.youtube_url).hostname.replace(/^www\./, ''); } catch (e) { /* leave blank */ }
  }
  const platform = ep.platform ? (KNOWLEDGE_PLATFORM_LABEL[ep.platform] || ep.platform) : '';
  const tags = (ep.tags || []).map(t =>
    `<span class="knowledge-tag ${t.source === 'ai' ? 'knowledge-tag-ai' : ''}">${_escHtml(t.name)}</span>`).join('');
  const transcribable = ['pending', 'no_transcript', 'error'].includes(status);
  const transcribeBtn = transcribable
    ? `<button class="btn-secondary podcast-transcribe-btn" onclick="event.stopPropagation(); _transcribePodcastEpisode(${ep.id})">Transcribe</button>`
    : '';
  const inReadLater = _knowledgeInReadLater(ep);
  const archived = !!ep.archived_at;
  return `<div class="knowledge-swipe" data-episode-id="${ep.id}">
    <div class="knowledge-swipe-action knowledge-swipe-left">${inReadLater ? '✕ Read Later' : '📖 Read Later'}</div>
    <div class="knowledge-swipe-action knowledge-swipe-right">${archived ? '↩ Unarchive' : '🗄 Archive'}</div>
    <div class="podcast-row knowledge-swipe-row${clickable ? ' podcast-row-clickable' : ''}${archived ? ' knowledge-row-archived' : ''}${status !== 'summarized' ? ' knowledge-row-pending' : ''}"
         ${clickable ? `onclick="openKnowledgeItem(${ep.id})"` : ''}>
      <span class="podcast-row-title podcast-row-title-stack">
        <span class="podcast-row-title-main">${inReadLater ? '<span title="Read Later">📖 </span>' : ''}${_knowledgeSourceIcon(ep)}${_escHtml(ep.title || '(untitled)')}</span>
        ${ep.title_en ? `<span style="font-size:12px;color:var(--muted)">${_escHtml(ep.title_en)}</span>` : ''}
        ${tags ? `<span class="knowledge-tag-row">${tags}</span>` : ''}
      </span>
      <span class="podcast-row-meta">
        ${(source || platform) ? `<span class="podcast-row-date">${[source, platform].filter(Boolean).map(_escHtml).join(' · ')}</span>` : ''}
        ${date ? `<span class="podcast-row-date">${date}</span>` : ''}
        ${status === 'summarized' ? '' : `<span class="podcast-badge ${cls}">${label}</span>`}
        ${transcribeBtn}
        <span class="knowledge-hover-actions">
          <button class="btn-secondary podcast-transcribe-btn" title="Read Later"
                  onclick="event.stopPropagation(); toggleKnowledgeReadLater(${ep.id})">${inReadLater ? '✕📖' : '📖'}</button>
          <button class="btn-secondary podcast-transcribe-btn" title="${archived ? 'Unarchive' : 'Archive'}"
                  onclick="event.stopPropagation(); toggleKnowledgeArchived(${ep.id})">${archived ? '↩' : '🗄'}</button>
        </span>
      </span>
    </div>
  </div>`;
}

// ── Lists, archiving and the swipe gesture (#940) ───────────────────────────
// Ingesting and reading are two different moments: material is fetched and
// summarized long before Daniel sits down with it. Read Later is where the
// second moment gets recorded, and swiping is how it gets recorded without
// opening anything.

let _knowledgeLists = [];

function _readLaterId() {
  const builtin = _knowledgeLists.find(l => l.is_builtin);
  return builtin ? builtin.id : null;
}

function _knowledgeInReadLater(ep) {
  const id = _readLaterId();
  return id != null && (ep.list_ids || []).includes(id);
}

function _knowledgeListsBarHtml() {
  if (!_knowledgeLists.length) return '';
  const btn = (id, label, count, extra = '') =>
    `<button class="kn-list-tab${_kFilters.listId === id ? ' active' : ''}"
             onclick="knowledgeSetList(${id === null ? 'null' : id})">${label}${
      count != null ? ` <span class="kn-list-count">${count}</span>` : ''}${extra}</button>`;
  const buttons = [btn(null, 'All', null)].concat(_knowledgeLists.map(l =>
    btn(l.id, `${l.icon || '📂'} ${_escHtml(l.name)}`, l.count))).join('');
  const current = _knowledgeLists.find(l => l.id === _kFilters.listId);
  return `<div class="kn-list-tabs">
      ${buttons}
      <button class="kn-list-tab" onclick="createKnowledgeList()" title="New list">＋</button>
      ${current && !current.is_builtin
        ? `<button class="kn-list-tab" onclick="deleteKnowledgeList(${current.id})" title="Delete this list">🗑</button>`
        : ''}
    </div>`;
}

function knowledgeSetList(listId) {
  _kFilters.listId = listId;
  _saveKnowledgeFilters();
  _refreshKnowledgeList();
}

async function createKnowledgeList() {
  const name = prompt('New list name');
  if (!name || !name.trim()) return;
  try {
    const created = await api('POST', '/api/knowledge/lists', { name: name.trim() });
    _knowledgeLists = await api('GET', '/api/knowledge/lists') || [];
    _kFilters.listId = created?.id ?? null;
    _saveKnowledgeFilters();
    await _refreshKnowledgeList();
  } catch (e) {
    showError('Could not create list: ' + e.message);
  }
}

async function deleteKnowledgeList(listId) {
  const list = _knowledgeLists.find(l => l.id === listId);
  if (!confirm(`Delete the list "${list?.name || ''}"? The material itself is kept.`)) return;
  try {
    await api('DELETE', `/api/knowledge/lists/${listId}`);
    _knowledgeLists = await api('GET', '/api/knowledge/lists') || [];
    _kFilters.listId = null;
    _saveKnowledgeFilters();
    await _refreshKnowledgeList();
  } catch (e) {
    showError('Could not delete list: ' + e.message);
  }
}

// Both actions are optimistic — on a phone, a row that sits still for half a
// second after a swipe feels broken. On failure the change is rolled back and
// the error is shown; nothing is silently dropped.
async function toggleKnowledgeReadLater(episodeId) {
  const listId = _readLaterId();
  if (listId == null) return;
  const ep = _podcastEpisodes.find(e => e.id === episodeId);
  if (!ep) return;
  const wasIn = _knowledgeInReadLater(ep);
  ep.list_ids = wasIn ? (ep.list_ids || []).filter(id => id !== listId)
                      : [...(ep.list_ids || []), listId];
  _renderKnowledgeList();
  try {
    if (wasIn) await api('DELETE', `/api/knowledge/lists/${listId}/items/${episodeId}`);
    else await api('POST', `/api/knowledge/lists/${listId}/items`, { episode_id: episodeId });
    _knowledgeToast(wasIn ? 'Removed from Read Later' : 'Added to Read Later',
                    () => toggleKnowledgeReadLater(episodeId));
  } catch (e) {
    ep.list_ids = wasIn ? [...(ep.list_ids || []), listId]
                        : (ep.list_ids || []).filter(id => id !== listId);
    _renderKnowledgeList();
    showError('Read Later failed: ' + e.message);
  }
}

async function toggleKnowledgeArchived(episodeId) {
  const ep = _podcastEpisodes.find(e => e.id === episodeId);
  if (!ep) return;
  const wasArchived = !!ep.archived_at;
  ep.archived_at = wasArchived ? null : new Date().toISOString();
  // An archived row leaves the default view entirely, so drop it from the
  // in-memory list too rather than leaving a ghost behind.
  const hideIt = !wasArchived && !_kFilters.archived;
  if (hideIt) _podcastEpisodes = _podcastEpisodes.filter(e => e.id !== episodeId);
  _renderKnowledgeList();
  try {
    await api('POST', `/api/podcast/episodes/${episodeId}/archive?archived=${!wasArchived}`);
    _knowledgeToast(wasArchived ? 'Unarchived' : 'Archived',
                    () => _undoArchive(episodeId, wasArchived));
  } catch (e) {
    showError('Archive failed: ' + e.message);
    await _refreshKnowledgeList();
  }
}

async function _undoArchive(episodeId, wasArchived) {
  try {
    await api('POST', `/api/podcast/episodes/${episodeId}/archive?archived=${wasArchived}`);
    await _refreshKnowledgeList();
  } catch (e) {
    showError('Undo failed: ' + e.message);
  }
}

// A short-lived undo strip. Mis-swiping on a phone is far too easy for an
// action to be one-way.
let _knowledgeToastTimer = null;
function _knowledgeToast(message, undo) {
  let el = document.getElementById('knowledge-toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'knowledge-toast';
    document.body.appendChild(el);
  }
  el.textContent = '';
  el.appendChild(document.createTextNode(message + ' '));
  if (undo) {
    const btn = document.createElement('button');
    btn.textContent = 'Undo';
    btn.onclick = () => { _hideKnowledgeToast(); undo(); };
    el.appendChild(btn);
  }
  el.style.display = 'flex';
  if (_knowledgeToastTimer) clearTimeout(_knowledgeToastTimer);
  _knowledgeToastTimer = setTimeout(_hideKnowledgeToast, 5000);
}
function _hideKnowledgeToast() {
  const el = document.getElementById('knowledge-toast');
  if (el) el.style.display = 'none';
  if (_knowledgeToastTimer) { clearTimeout(_knowledgeToastTimer); _knowledgeToastTimer = null; }
}

// Swipe, iPhone-Mail style. Plain touch events — this project has no build
// step and no room for a gesture library.
const _SWIPE_TRIGGER = 90;     // px past which the action fires on release
const _SWIPE_MAX = 130;        // px the row can be dragged
const _SWIPE_DECIDE = 12;      // px of movement before the axis is locked in

let _swipe = null;

function _initKnowledgeSwipe() {
  const host = document.getElementById('view-knowledge-content');
  if (!host || host.dataset.swipeBound) return;
  host.dataset.swipeBound = '1';
  // Delegated, and bound once: the list's innerHTML is replaced on every
  // filter change, so per-row listeners would have to be re-attached forever.
  host.addEventListener('touchstart', _onSwipeStart, { passive: true });
  host.addEventListener('touchmove', _onSwipeMove, { passive: false });
  host.addEventListener('touchend', _onSwipeEnd);
  host.addEventListener('touchcancel', _onSwipeEnd);
}

function _onSwipeStart(e) {
  const wrap = e.target.closest?.('.knowledge-swipe');
  if (!wrap || e.touches.length !== 1 || _isRightEdgeTouch(e.touches[0])) return;
  const t = e.touches[0];
  _swipe = { wrap, row: wrap.querySelector('.knowledge-swipe-row'),
             x0: t.clientX, y0: t.clientY, dx: 0, axis: null,
             id: parseInt(wrap.dataset.episodeId, 10) };
}

function _onSwipeMove(e) {
  if (!_swipe) return;
  const t = e.touches[0];
  const dx = t.clientX - _swipe.x0;
  const dy = t.clientY - _swipe.y0;
  if (_swipe.axis === null) {
    if (Math.abs(dx) < _SWIPE_DECIDE && Math.abs(dy) < _SWIPE_DECIDE) return;
    // Lock the axis once, on the first real movement. Without this the page
    // can no longer be scrolled past the list — a vertical drag that starts
    // with a pixel of horizontal noise would be eaten as a swipe.
    _swipe.axis = Math.abs(dx) > Math.abs(dy) * 1.5 ? 'x' : 'y';
  }
  if (_swipe.axis !== 'x') return;
  e.preventDefault();
  _swipe.dx = Math.max(-_SWIPE_MAX, Math.min(_SWIPE_MAX, dx));
  _swipe.wrap.classList.add('knowledge-swipe-active');
  if (_swipe.row) _swipe.row.style.transform = `translateX(${_swipe.dx}px)`;
}

function _onSwipeEnd() {
  const swipe = _swipe;
  _swipe = null;
  if (!swipe || swipe.axis !== 'x') return;
  if (swipe.row) { swipe.row.style.transform = ''; }
  swipe.wrap.classList.remove('knowledge-swipe-active');
  if (swipe.dx >= _SWIPE_TRIGGER) toggleKnowledgeReadLater(swipe.id);
  else if (swipe.dx <= -_SWIPE_TRIGGER) toggleKnowledgeArchived(swipe.id);
}

// ── The one Add button ──────────────────────────────────────────────────────
// #936: every way material gets in is behind this single button. Before, a
// link box lived on three tabs, the paste/file boxes only on Articles, and
// "add an RSS feed" was a fourth box on a different screen — which of them you
// got depended on which tab you happened to be standing on.

function toggleKnowledgeAdd() {
  _knowledgeAddOpen = !_knowledgeAddOpen;
  _renderKnowledgeList();
  if (_knowledgeAddOpen) {
    const first = document.getElementById('knowledge-add-url')
               || document.getElementById('knowledge-add-text');
    if (first) first.focus();
  }
}

function switchKnowledgeAddMode(mode) {
  _knowledgeAddMode = mode;
  _renderKnowledgeList();
}

function _knowledgeAddModeBarHtml() {
  const modes = [['link', '🔗 Link'], ['text', '📋 Text'], ['file', '📎 File'], ['feed', '📡 Feed']];
  const btns = modes.map(([id, label]) =>
    `<button class="hcal-seg-btn ${_knowledgeAddMode === id ? 'active' : ''}" onclick="switchKnowledgeAddMode('${id}')">${label}</button>`
  ).join('');
  return `<div class="hcal-seg" style="margin-bottom:12px">${btns}</div>`;
}

// china-kritisch (#731): DeepSeek summarizes these dishonestly, so the box
// sends a flag that makes the server's API fallback use GPT. Deliberately
// resets to unchecked on every re-render — the overwhelming majority of
// material is fine on the cheap model, and a sticky checkbox would silently
// spend GPT money on all of it.
function _knowledgeChinaCriticalChecked() {
  return !!document.getElementById('knowledge-add-china')?.checked;
}

const _KNOWLEDGE_CHINA_ROW = `
  <label class="keymap-row" style="gap:6px;font-size:12px;color:var(--muted);cursor:pointer">
    <input type="checkbox" id="knowledge-add-china" style="margin:0">
    china-kritisch — summarize with GPT instead of DeepSeek
  </label>
  <span id="knowledge-add-msg" style="font-size:12px;color:var(--muted)"></span>`;

// Audiobook ingestion (#1054): YouTube audiobooks have no caption track at
// all, so this checkbox routes the link to downloading the audio and
// queueing it for local ASR transcription instead of the ordinary
// (caption-only) path — see knowledge/ingest.py's _ingest_audiobook. Only
// meaningful for YouTube links, and only offered on the 🔗 Link panel (a
// pasted body/uploaded file has no audio to download in the first place).
// Deliberately resets to unchecked on every re-render, same reasoning as
// _KNOWLEDGE_CHINA_ROW above — a sticky box would silently start
// downloading audio for every link pasted afterwards.
function _knowledgeAudiobookChecked() {
  return !!document.getElementById('knowledge-add-audiobook')?.checked;
}

const _KNOWLEDGE_AUDIOBOOK_ROW = `
  <label class="keymap-row" style="gap:6px;font-size:12px;color:var(--muted);cursor:pointer">
    <input type="checkbox" id="knowledge-add-audiobook" style="margin:0">
    audiobook — download the audio and queue it for transcription (YouTube only)
  </label>`;

// The three optional metadata fields the text/file forms share (#833/#835):
// whatever is left blank is read out of the material itself by one cheap AI
// call, so none of them is required.
const _KNOWLEDGE_META_FIELDS = `
  <input type="text" class="edit-input" id="knowledge-add-source-url"
         placeholder="Original link (optional)">
  <input type="text" class="edit-input" id="knowledge-add-title"
         placeholder="Title (optional — read from the text)">
  <input type="text" class="edit-input" id="knowledge-add-author"
         placeholder="Author (optional — read from the text)">`;

function _knowledgeAddPanelHtml() {
  let body;
  if (_knowledgeAddMode === 'file') {
    body = `<div class="keymap-row" style="align-items:flex-start">
        <div style="flex:1;display:flex;flex-direction:column;gap:6px">
          <input type="file" id="knowledge-add-file"
                 accept=".txt,.md,.markdown,.pdf,.docx,.mp3,.m4a,.wav" style="font-size:13px">
          ${_KNOWLEDGE_META_FIELDS}
        </div>
        <button class="btn-secondary" onclick="submitKnowledgeFile()" style="flex-shrink:0">Add</button>
      </div>${_KNOWLEDGE_CHINA_ROW}`;
  } else if (_knowledgeAddMode === 'text') {
    body = `<div class="keymap-row" style="align-items:flex-start">
        <div style="flex:1;display:flex;flex-direction:column;gap:6px">
          <textarea class="edit-input" id="knowledge-add-text" rows="10"
                    placeholder="Paste the full article text here…"
                    style="width:100%;box-sizing:border-box;resize:vertical"></textarea>
          ${_KNOWLEDGE_META_FIELDS}
        </div>
        <button class="btn-secondary" onclick="submitKnowledgeText()" style="flex-shrink:0">Add</button>
      </div>${_KNOWLEDGE_CHINA_ROW}`;
  } else if (_knowledgeAddMode === 'feed') {
    // Subscribing to a podcast is "adding material" too, so it belongs behind
    // the same button; managing the existing feeds is a different job and
    // lives on its own screen (📡 Feeds).
    body = `<div class="keymap-row">
        <input type="text" class="opt-input" id="knowledge-add-feed-url"
               placeholder="Podcast RSS feed URL…" style="flex:1"
               onkeydown="if(event.key==='Enter') submitKnowledgeFeed()">
        <button class="btn-secondary" onclick="submitKnowledgeFeed()">Add</button>
      </div>
      <span id="knowledge-add-msg" style="font-size:12px;color:var(--muted)"></span>
      <p class="keymap-hint" style="margin:6px 0 0">New episodes are crawled hourly. Manage feeds under 📡 Feeds.</p>`;
  } else {
    body = `<div class="keymap-row">
        <input type="text" class="opt-input" id="knowledge-add-url"
               placeholder="Paste a link — article, YouTube, Instagram Reel…" style="flex:1"
               onkeydown="if(event.key==='Enter') submitKnowledgeUrl()">
        <button class="btn-secondary" onclick="submitKnowledgeUrl()">Add</button>
      </div>${_KNOWLEDGE_AUDIOBOOK_ROW}${_KNOWLEDGE_CHINA_ROW}`;
  }
  return `<div class="keymap-panel">${_knowledgeAddModeBarHtml()}${body}</div>`;
}

// Submits, clears immediately so the next link can be pasted right away (same
// pattern as the #636 add-word box), then kicks off processing and starts
// polling for the status update.
async function submitKnowledgeUrl() {
  const input = document.getElementById('knowledge-add-url');
  const msg = document.getElementById('knowledge-add-msg');
  const url = (input?.value || '').trim();
  if (!url) return;
  // Read the checkboxes BEFORE clearing/re-rendering — _submitKnowledgeAdd
  // rebuilds this panel's DOM when it refreshes the list.
  const china_critical = _knowledgeChinaCriticalChecked();
  const as_audiobook = _knowledgeAudiobookChecked();
  if (input) { input.value = ''; input.focus(); }
  await _submitKnowledgeAdd({ url, china_critical, as_audiobook }, msg);
}

// The confirmFn ingestKnowledge() calls when a video's length couldn't be
// confirmed short (#1054) — shows the ordinary confirm modal (showConfirm,
// from app.js) rather than inventing a second one.
async function _confirmLongAudiobook(res) {
  const hours = res.duration_seconds != null ? (res.duration_seconds / 3600).toFixed(1) : null;
  const length = hours ? `${hours}h long` : 'of unknown length';
  return showConfirm(
    `"${res.title || 'This video'}" is ${length} — downloading its audio and ` +
    `transcribing it can take a long time and a few hundred MB of disk space. Continue?`,
    'Continue', 'var(--primary)',
  );
}

// Paste-a-body (#668) — for paywalled pieces the server can't fetch. Only the
// body is required (#833): a blank title/author/link is filled in server-side
// from the text itself, so there is nothing to validate here beyond "is there
// a body".
async function submitKnowledgeText() {
  const titleInput = document.getElementById('knowledge-add-title');
  const authorInput = document.getElementById('knowledge-add-author');
  const urlInput = document.getElementById('knowledge-add-source-url');
  const textInput = document.getElementById('knowledge-add-text');
  const msg = document.getElementById('knowledge-add-msg');
  const text = (textInput?.value || '').trim();
  if (!text) return;
  const payload = {
    text,
    title: (titleInput?.value || '').trim(),
    author: (authorInput?.value || '').trim(),
    source_url: (urlInput?.value || '').trim(),
    china_critical: _knowledgeChinaCriticalChecked(),
  };
  for (const input of [titleInput, authorInput, urlInput]) if (input) input.value = '';
  if (textInput) { textInput.value = ''; textInput.focus(); }
  await _submitKnowledgeAdd(payload, msg);
}

// File upload (#835) — .txt/.md/.pdf/.docx. Goes through ingestKnowledgeFile()
// in shared.js, which posts the file and then starts processing exactly like a
// paste does.
//
// #1068: .mp3/.m4a/.wav share this same tab/picker (same "I have a file"
// gesture) but skip text extraction entirely and go through
// ingestKnowledgeAudio() instead, which reports upload progress — a
// several-hundred-MB audiobook with no feedback looks exactly like a hang.
const _KNOWLEDGE_AUDIO_EXTS = ['.mp3', '.m4a', '.wav'];
function _isKnowledgeAudioFile(name) {
  const lower = (name || '').toLowerCase();
  return _KNOWLEDGE_AUDIO_EXTS.some(ext => lower.endsWith(ext));
}

async function submitKnowledgeFile() {
  const fileInput = document.getElementById('knowledge-add-file');
  const msg = document.getElementById('knowledge-add-msg');
  const file = fileInput?.files?.[0];
  if (!file) {
    if (msg) msg.textContent = 'Pick a file first.';
    return;
  }
  const fields = {
    title: (document.getElementById('knowledge-add-title')?.value || '').trim(),
    author: (document.getElementById('knowledge-add-author')?.value || '').trim(),
    source_url: (document.getElementById('knowledge-add-source-url')?.value || '').trim(),
    china_critical: _knowledgeChinaCriticalChecked(),
  };
  if (msg) msg.textContent = `Uploading ${file.name}…`;
  try {
    let res, done;
    if (_isKnowledgeAudioFile(file.name)) {
      res = await ingestKnowledgeAudio(file, fields, (frac) => {
        const live = document.getElementById('knowledge-add-msg');
        if (live) live.textContent = `Uploading ${file.name}… ${Math.round(frac * 100)}%`;
      });
      done = res?.status === 'already_exists'
        ? 'Already in your library.' : 'Uploaded — queued for transcription.';
    } else {
      res = await ingestKnowledgeFile(file, fields);
      done = res?.status === 'already_exists'
        ? 'Already in your library.' : 'Added — processing on the server.';
    }
    await _refreshKnowledgeList();
    // Re-query: the refresh above rebuilds this panel, so the element
    // captured before it is no longer on the page.
    const after = document.getElementById('knowledge-add-msg');
    if (after) after.textContent = done;
  } catch (e) {
    if (msg) msg.textContent = 'Error: ' + e.message;
  }
}

async function submitKnowledgeFeed() {
  const input = document.getElementById('knowledge-add-feed-url');
  const msg = document.getElementById('knowledge-add-msg');
  const url = (input?.value || '').trim();
  if (!url) return;
  if (msg) msg.textContent = 'Adding…';
  try {
    await api('POST', '/api/podcast/feeds', { url });
    if (input) input.value = '';
    await _refreshKnowledgeList();
    const after = document.getElementById('knowledge-add-msg');
    if (after) after.textContent = 'Feed added — its latest episodes are being fetched.';
  } catch (e) {
    if (msg) msg.textContent = 'Error: ' + e.message;
  }
}

// Shared tail end of the add boxes: ingest (shared.js kicks off processing),
// then refresh the list.
async function _submitKnowledgeAdd(payload, msg) {
  if (msg) msg.textContent = 'Adding…';
  try {
    const res = await ingestKnowledge(payload, payload.as_audiobook ? _confirmLongAudiobook : undefined);
    await _refreshKnowledgeList();
    const after = document.getElementById('knowledge-add-msg');
    if (after) {
      if (res?.status === 'cancelled') {
        after.textContent = 'Cancelled.';
      } else if (res?.status === 'already_exists') {
        after.textContent = 'Already in your library.';
      } else if (res?.queued) {
        after.textContent = 'Added — audio downloaded, queued for transcription.';
      } else {
        after.textContent = 'Added — processing on the server.';
      }
    }
  } catch (e) {
    const after = document.getElementById('knowledge-add-msg') || msg;
    if (after) after.textContent = 'Error: ' + e.message;
  }
}

// ── Screen: tag management (#938) ───────────────────────────────────────────
// The AI tagger will produce near-duplicates ('KI' next to 'AI') no matter how
// carefully the prompt asks it not to. Without a place to merge and delete
// them, the tag vocabulary degrades until the filter is useless — so this
// screen is part of the feature, not an extra.

let _knowledgeTags = [];

async function openKnowledgeTags() {
  navPush('knowledge:tags');
  _clearPodcastPoll();
  _podcastCurrentFeedId = null;
  _knowledgeScreen = 'tags';
  setLoading('Loading…');
  try {
    _knowledgeTags = await api('GET', '/api/knowledge/tags') || [];
    _renderKnowledgeTags();
    showView('knowledge');
  } catch (e) {
    showError('Tags failed: ' + e.message);
    openKnowledge();
  }
}

function _renderKnowledgeTags() {
  const el = document.getElementById('view-knowledge-content');
  if (!el) return;
  const rows = _knowledgeTags.map(t => `
    <div class="podcast-row">
      <span class="podcast-row-title">
        <input type="text" class="edit-input" value="${_escHtml(t.name)}"
               onchange="renameKnowledgeTag(${t.id}, this.value)">
      </span>
      <span class="podcast-row-meta">
        <span class="podcast-row-date">${t.count} item${t.count === 1 ? '' : 's'}</span>
        <button class="btn-secondary podcast-transcribe-btn" onclick="deleteKnowledgeTag(${t.id})">Delete</button>
      </span>
    </div>`).join('') || '<div class="keymap-hint">No tags yet — they appear once material is summarized.</div>';
  el.innerHTML = `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Tags</h2>
      <p class="keymap-hint">Rename a tag onto an existing name to <b>merge</b> the two — that is how near-duplicates from the auto-tagger get cleaned up. Deleting a tag removes it from every item.</p>
    </div>
    <div class="podcast-list">${rows}</div>`;
}

async function renameKnowledgeTag(tagId, name) {
  const trimmed = (name || '').trim();
  if (!trimmed) { _renderKnowledgeTags(); return; }
  try {
    _knowledgeTags = await api('PUT', `/api/knowledge/tags/${tagId}`, { name: trimmed }) || [];
    _knowledgeFacets = null;   // the vocabulary changed under the filter bar
    _renderKnowledgeTags();
  } catch (e) {
    showError('Rename failed: ' + e.message);
    _renderKnowledgeTags();
  }
}

async function deleteKnowledgeTag(tagId) {
  const tag = _knowledgeTags.find(t => t.id === tagId);
  if (!confirm(`Delete "${tag?.name || 'this tag'}"? It is removed from ${tag?.count || 0} item(s).`)) return;
  try {
    await api('DELETE', `/api/knowledge/tags/${tagId}`);
    _knowledgeTags = _knowledgeTags.filter(t => t.id !== tagId);
    _knowledgeFacets = null;
    _renderKnowledgeTags();
  } catch (e) {
    showError('Delete failed: ' + e.message);
  }
}

// ── Screen: Subscriptions (#988) ────────────────────────────────────────────
// "Where do I subscribe / unsubscribe?" must have exactly one answer. Before
// this the two halves lived in unrelated places — podcast RSS behind the
// Knowledge header's 📡 button, newsletter senders behind a tab inside the
// standalone Mailbox view — and Daniel could not find either. Both are now
// tabs of one screen. The ⚡ button on each inbox row stays: it is the *same*
// switch (database.mail_senders.auto_process), so the two can never disagree.
let _subsTab = 'newsletters';        // 'newsletters' | 'feeds'

async function openKnowledgeSubs(tab) {
  navPush('knowledge:subs');
  _clearPodcastPoll();
  _podcastCurrentFeedId = null;
  _knowledgeScreen = 'subs';
  if (tab) _subsTab = tab;
  _mailboxState.notice = null;
  setLoading('Loading…');
  if (_subsTab === 'feeds') {
    try {
      const [feeds, config] = await Promise.all([
        api('GET', '/api/podcast/feeds'),
        api('GET', '/api/podcast/config'),
      ]);
      _podcastFeeds = feeds || [];
      _podcastConfig = config || {};
      _renderKnowledgeSubs();
      showView('knowledge');
    } catch (e) {
      showError('Feeds failed: ' + e.message);
      openKnowledge();
    }
    return;
  }
  showView('knowledge');
  // Cached from a previous visit: a full mailbox scan is expensive, and the
  // sender list does not change from one minute to the next (⟳ forces it).
  if (_mailboxState.senders) _renderKnowledgeSubs();
  else await _loadMailboxSenders();
}

// Kept as the old entry point — hash routes and the feed screen's back button
// still call it.
function openKnowledgeFeeds() { return openKnowledgeSubs('feeds'); }

function _subsTabsHtml() {
  return `
    <div class="knowledge-header">
      <h2 class="keymap-heading" style="margin:0">Subscriptions</h2>
    </div>
    <div class="mailbox-tabs">
      <button class="mailbox-tab${_subsTab === 'newsletters' ? ' active' : ''}"
              onclick="openKnowledgeSubs('newsletters')">📰 Newsletters</button>
      <button class="mailbox-tab${_subsTab === 'feeds' ? ' active' : ''}"
              onclick="openKnowledgeSubs('feeds')">🎙 Podcasts</button>
    </div>`;
}

function _renderKnowledgeSubs() {
  const el = document.getElementById('view-knowledge-content');
  if (!el) return;
  el.innerHTML = _subsTabsHtml() +
    (_subsTab === 'feeds' ? _podcastFeedsBodyHtml() : _mailboxSendersBodyHtml());
}

function _renderPodcastFeedList() {
  if (_knowledgeScreen !== 'subs') return;
  _renderKnowledgeSubs();
}

function _podcastFeedsBodyHtml() {
  const detailLevel = _podcastConfig?.detail_level || 'medium';
  const cards = _podcastFeeds.map(f => `
    <div class="podcast-feed-card">
      <div class="podcast-feed-card-main" onclick="openPodcastFeed(${f.id})">
        <span class="podcast-feed-card-title">${_escHtml(f.title || f.url)}</span>
        <span class="podcast-feed-card-count">${f.episode_count} episode${f.episode_count === 1 ? '' : 's'}</span>
      </div>
      <div class="podcast-feed-card-controls">
        <label class="podcast-feed-auto-toggle">
          <input type="checkbox" ${f.auto_process ? 'checked' : ''} onchange="_toggleFeedAuto(${f.id}, this.checked)">
          Auto-process new episodes
        </label>
        <button class="btn-secondary podcast-feed-delete" onclick="_deletePodcastFeed(${f.id})">Delete</button>
      </div>
    </div>`).join('') || '<div class="keymap-hint">No feeds yet — add one below.</div>';

  return `
    <div class="keymap-panel">
      <p class="keymap-hint">RSS feeds crawled hourly for new episodes. Auto-process feeds are transcribed+summarized automatically; other feeds only store new episodes' metadata until you pick one to transcribe.</p>
      <div class="keymap-row">
        <span class="keymap-label">Summary detail level</span>
        <select class="opt-input" id="podcast-detail-level" style="flex:1" onchange="_savePodcastDetailLevel(this.value)">
          <option value="short" ${detailLevel === 'short' ? 'selected' : ''}>Short</option>
          <option value="medium" ${detailLevel === 'medium' ? 'selected' : ''}>Medium</option>
          <option value="detailed" ${detailLevel === 'detailed' ? 'selected' : ''}>Detailed</option>
        </select>
        <span id="podcast-detail-save-msg" style="font-size:12px;color:var(--muted);min-width:60px"></span>
      </div>
    </div>
    <div class="podcast-feed-list">${cards}</div>
    <div class="keymap-panel podcast-add-feed-panel">
      <h2 class="keymap-heading">Add feed</h2>
      <div class="keymap-row">
        <input type="text" class="opt-input" id="podcast-add-feed-url" placeholder="RSS feed URL" style="flex:1">
        <button class="btn-secondary" onclick="_addPodcastFeed()">Add</button>
      </div>
      <span id="podcast-add-feed-msg" style="font-size:12px;color:var(--muted)"></span>
    </div>`;
}

async function _toggleFeedAuto(feedId, checked) {
  try {
    await api('PUT', `/api/podcast/feeds/${feedId}`, { auto_process: checked });
    const f = _podcastFeeds.find(x => x.id === feedId);
    if (f) f.auto_process = checked ? 1 : 0;
  } catch (e) {
    showError('Failed to update feed: ' + e.message);
    _renderPodcastFeedList();
  }
}

async function _deletePodcastFeed(feedId) {
  if (!confirm('Delete this feed? Already-ingested episodes are kept as history.')) return;
  try {
    await api('DELETE', `/api/podcast/feeds/${feedId}`);
    _podcastFeeds = _podcastFeeds.filter(f => f.id !== feedId);
    _renderPodcastFeedList();
  } catch (e) {
    showError('Failed to delete feed: ' + e.message);
  }
}

async function _addPodcastFeed() {
  const input = document.getElementById('podcast-add-feed-url');
  const msg = document.getElementById('podcast-add-feed-msg');
  const url = (input?.value || '').trim();
  if (!url) return;
  if (msg) msg.textContent = 'Adding…';
  try {
    const feed = await api('POST', '/api/podcast/feeds', { url });
    _podcastFeeds.push({ ...feed, episode_count: 0 });
    _renderPodcastFeedList();
  } catch (e) {
    if (msg) msg.textContent = 'Error: ' + e.message;
  }
}

async function _savePodcastDetailLevel(value) {
  const msg = document.getElementById('podcast-detail-save-msg');
  try {
    const res = await api('PUT', '/api/podcast/config', { detail_level: value });
    _podcastConfig = res || _podcastConfig;
    if (msg) msg.textContent = '✓ Saved';
  } catch (e) {
    if (msg) msg.textContent = 'Error: ' + e.message;
  }
}

// ── Screen: one feed's episodes ─────────────────────────────────────────────
// Kept as its own screen (rather than folded into a feed filter on the unified
// list) because it owns "Load more": paging a feed's back catalog is a
// per-feed action with no meaning in a mixed list.

async function openPodcastFeed(feedId) {
  navPush(`knowledge:feed:${feedId}`);
  _clearPodcastPoll();
  _podcastCurrentFeedId = feedId;
  _knowledgeScreen = 'feed';
  setLoading('Loading episodes…');
  try {
    // Published order here, not the unified list's processed order: inside one
    // podcast, "which episode is this" is a question about the show's own
    // timeline.
    const [episodes, feeds] = await Promise.all([
      api('GET', `/api/podcast/episodes?feed_id=${feedId}&limit=1000&sort=published_at&order=desc`),
      _podcastFeeds.length ? Promise.resolve(_podcastFeeds) : api('GET', '/api/podcast/feeds'),
    ]);
    _podcastEpisodes = episodes || [];
    _podcastFeeds = feeds || [];
    showView('knowledge');
    _renderPodcastEpisodeList();
    _schedulePodcastPollIfNeeded();
  } catch (e) {
    showError('Episodes failed: ' + e.message);
    openKnowledge();
  }
}

function _formatPodcastDuration(seconds) {
  if (!seconds) return '';
  return `${Math.round(seconds / 60)} min`;
}

// 把 ISO 时间字符串转成柏林时区的 YYYY-MM-DD（#532：修正单集日期时区偏差）
function _localDate(iso) {
  if (!iso) return '';
  try { return new Date(iso).toLocaleDateString('sv-SE', { timeZone: 'Europe/Berlin' }); }
  catch (e) { return String(iso).slice(0, 10); }
}

function _renderPodcastEpisodeList() {
  const el = document.getElementById('view-knowledge-content');
  if (!el) return;
  const feed = _podcastFeeds.find(f => f.id === _podcastCurrentFeedId);
  const rows = _podcastEpisodes.map(ep => {
    const date = _localDate(ep.published_at || ep.created_at || '');
    const status = ep.status || 'pending';
    const label = PODCAST_STATUS_LABEL[status] || status;
    const cls = PODCAST_STATUS_CLASS[status] || 'podcast-badge-muted';
    const clickable = status === 'summarized';
    const duration = _formatPodcastDuration(ep.duration_seconds);
    const transcribable = ['pending', 'no_transcript', 'error'].includes(status);
    const transcribeBtn = transcribable
      ? `<button class="btn-secondary podcast-transcribe-btn" onclick="event.stopPropagation(); _transcribePodcastEpisode(${ep.id})">Transcribe</button>`
      : '';
    return `<div class="podcast-row${clickable ? ' podcast-row-clickable' : ''}"
                 ${clickable ? `onclick="openKnowledgeItem(${ep.id})"` : ''}>
      <span class="podcast-row-title">${_escHtml(ep.title || '(untitled)')}</span>
      <span class="podcast-row-meta">
        <span class="podcast-row-date">${date}</span>
        ${duration ? `<span class="podcast-row-date">${duration}</span>` : ''}
        <span class="podcast-badge ${cls}">${label}</span>
        ${transcribeBtn}
      </span>
    </div>`;
  }).join('') || '<div class="keymap-hint">No episodes yet.</div>';

  el.innerHTML = `
    <button class="keymap-reset-all" onclick="openKnowledgeFeeds()">← Feeds</button>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_escHtml(feed?.title || feed?.url || 'Feed')}</h2>
    </div>
    <div class="podcast-list">${rows}</div>
    <div class="podcast-load-more-row">
      <button class="btn-secondary" id="podcast-load-more-btn" onclick="_loadMorePodcastEpisodes()">Load more</button>
      <span id="podcast-load-more-msg" style="font-size:12px;color:var(--muted)"></span>
    </div>`;
}

async function _loadMorePodcastEpisodes() {
  if (_podcastCurrentFeedId == null) return;
  const btn = document.getElementById('podcast-load-more-btn');
  const msg = document.getElementById('podcast-load-more-msg');
  if (btn) btn.disabled = true;
  if (msg) msg.textContent = 'Loading…';
  try {
    const res = await api('POST', `/api/podcast/feeds/${_podcastCurrentFeedId}/load-more`);
    const episodes = await api('GET', `/api/podcast/episodes?feed_id=${_podcastCurrentFeedId}&limit=1000&sort=published_at&order=desc`);
    _podcastEpisodes = episodes || [];
    _renderPodcastEpisodeList();
    const added = res?.added || 0;
    const laterMsg = document.getElementById('podcast-load-more-msg');
    if (laterMsg) laterMsg.textContent = added ? `+${added} episode${added === 1 ? '' : 's'}` : 'No older episodes.';
  } catch (e) {
    if (msg) msg.textContent = 'Error: ' + e.message;
    if (btn) btn.disabled = false;
  }
}

async function _transcribePodcastEpisode(episodeId) {
  try {
    await api('POST', `/api/podcast/episodes/${episodeId}/process`);
    const ep = _podcastEpisodes.find(e => e.id === episodeId);
    if (ep) ep.status = 'processing';
    if (_knowledgeScreen === 'feed') _renderPodcastEpisodeList(); else _renderKnowledgeList();
    _schedulePodcastPollIfNeeded();
  } catch (e) {
    showError('Failed to start transcription: ' + e.message);
  }
}

// Re-poll while any item in the currently shown list is "processing" — works
// for both the unified list and one feed's episodes; _knowledgeScreen says
// which is on screen, so the poll re-fetches with that screen's own query.
function _schedulePodcastPollIfNeeded() {
  _clearPodcastPoll();
  const hasProcessing = _podcastEpisodes.some(ep => ep.status === 'processing');
  if (!hasProcessing || (_knowledgeScreen !== 'list' && _knowledgeScreen !== 'feed')) return;
  _podcastPollTimer = setTimeout(async () => {
    const screen = _knowledgeScreen;
    const feedId = _podcastCurrentFeedId;
    if (screen !== _knowledgeScreen) return;  // left this view meanwhile
    try {
      const url = screen === 'feed'
        ? `/api/podcast/episodes?feed_id=${feedId}&limit=1000&sort=published_at&order=desc`
        : `/api/podcast/episodes?${_knowledgeQuery()}`;
      const episodes = await api('GET', url);
      _podcastEpisodes = episodes || [];
      if (screen === 'feed') _renderPodcastEpisodeList(); else _renderKnowledgeList();
      _schedulePodcastPollIfNeeded();
    } catch (e) { /* transient error — next poll cycle will retry */ }
  }, 10000);
}

// Layer 3: item detail — shared by all three kinds -------------------------------

// _knowledgeDetailId (#804) tracks which episode is currently open so a
// language-tab switch (setActiveLang) can silently re-fetch it in the new
// language — see the hook at the bottom of setActiveLang. null when no
// detail view is open (the podcast list, or any other view).
let _knowledgeDetailId = null;

// `preferView` (#1085): which tab to land on. Normally omitted — a freshly
// opened item shows its summary. The listening shelf passes 'fulltext' when
// the track it is resuming belongs to that view: landing on the summary tab
// instead would show a "generate read-along" button for a track that already
// exists, i.e. a click that looks like it did nothing.
async function openKnowledgeItem(id, preferView, requestIsCurrent) {
  navPush(`knowledge:item:${id}`);
  const loadingContextToken = requestIsCurrent ? {} : null;
  setLoading('Loading…', false, loadingContextToken);
  _knowledgeEditOpen = false;   // #937: a fresh item opens read-only
  _knowledgeView = preferView === 'fulltext' ? 'fulltext' : 'summary';
                                // #972: otherwise the summary, not whichever
  _knowledgeFulltext = null;    //       view the previous item was left on
  // #1049/#1082: resets the descriptor of the track CHECKED for this exact
  // owner (used by _raBarHtml/_raTrackFor to decide "generate" vs "play"
  // vs "generating…"). Deliberately does NOT touch _raPlayer — if some
  // OTHER item's audio is currently playing, opening this one must not stop
  // it (that's the mini player's whole reason to exist); _raBarHtml renders
  // a "Play this instead" affordance for this item instead of silently
  // taking over.
  _raTrack = null;
  // #1074: a different item's "Listen" sync state — never carry a spinner
  // or an old error message over to whatever gets opened next.
  _listenBuildingId = null;
  _listenErrors = {};
  _clearListenPoll();
  try {
    // lang (#804): the detail endpoint returns a translated+annotated
    // rendition of the summary for non-Chinese tabs; zh's response is
    // byte-identical to before #804 either way (see routes/podcast.py).
    const ep = await api('GET', `/api/podcast/episodes/${id}?lang=${activeLang()}`);
    // Optional guard for callers that can be superseded while this request
    // is in flight (the homepage player fallback). Ordinary detail links do
    // not pass one and keep their existing behavior.
    if (requestIsCurrent &&
        (_loadingContextToken !== loadingContextToken || !requestIsCurrent())) return false;
    _clearPodcastPoll();
    _knowledgeDetailId = id;
    showView('knowledge');
    _renderKnowledgeDetail(ep);
    return true;
  } catch (e) {
    if (requestIsCurrent &&
        (_loadingContextToken !== loadingContextToken || !requestIsCurrent())) return false;
    showError('Failed to load: ' + e.message);
    openKnowledge();
    return false;
  }
}

function closeKnowledgeDetail() {
  _knowledgeDetailId = null;
  // Leaving the item stops its audio — the player bar goes with the page, and
  // a voice reading on from a screen he left is only confusing (#993).
  _kTtsStopPlayback();
  _kTts = { key: '', chunks: [], idx: -1, playing: false, src: '' };
  // #1082: the read-along player used to be stopped and reset here too
  // (#1049) — leaving the item killed its audio outright, which is exactly
  // the "常驻迷你播放器" bug this issue exists to fix. Playback (and the
  // persistent mini player at the bottom of the screen, see
  // _raUpdateMiniPlayer) now survive navigation; only the bits tied to
  // THIS container's live DOM nodes are torn down below — the painted CSS
  // Highlight, and the segment/range map built by walking this exact
  // container (_raDomIndex). _raAfterRender rebuilds both from scratch, and
  // re-syncs the highlight to wherever playback has gotten to, the next
  // time this owner's page becomes the active player's rendered view again.
  _raPlayer.map = null;
  _raPlayer.mapReason = '';
  // #1074: leaving the item mid-sync must not leave a poll ticking in the
  // background for a screen nobody is looking at.
  _listenBuildingId = null;
  _listenErrors = {};
  _clearListenPoll();
  try { if (window.CSS && CSS.highlights) CSS.highlights.delete('readalong'); } catch (_) {}
  // Back to wherever this item was opened from — through goBack(), so that
  // this ✕ and the browser's own back button end up on the same screen
  // (#1009). goBack() falls back to the deck list when there is no history
  // (an item opened straight from an email link into a fresh tab).
  goBack();
}

// A very short TL;DR, derived from a summary's lead sentences at render time
// (#971), in whatever language that summary is.
//
// No new column and no extra AI call: the summary prompt (#567) already
// requires summary_de to be <p> paragraphs whose FIRST sentence is wrapped in
// <b> and summarises that paragraph. Stringing those lead sentences together
// is the TL;DR, and it works retroactively on every item already in the
// database instead of only on ones summarised from now on. summary_zh (#708)
// and every rendition derived from summary_de (#804) keep that same <p>/<b>
// shape, which is why the caller can hand any of them to this function.
//
// Pre-#708 summaries are plain text with no <b> at all — those fall back to
// the first two sentences of the text. Returns [] when neither yields
// anything, so the caller can drop the block entirely.
//
// #1193: returns one entry per sentence rather than a joined string. Each
// lead sentence is one topic of the summary, and the caller renders each as
// its own paragraph — six topics run together in one block read as a wall.
function _knowledgeTldrText(summaryHtml) {
  const raw = (summaryHtml || '').trim();
  if (!raw) return [];
  // Parsed, never injected: the result is escaped again before it reaches the
  // page, same rule as _summaryZhHtml — AI-written text never carries markup.
  const doc = new DOMParser().parseFromString(`<div>${raw}</div>`, 'text/html');
  // Only the <b> that OPENS a paragraph counts. The same prompt also uses
  // <strong> for mid-paragraph highlights, and a plain querySelectorAll would
  // splice those loose fragments into the TL;DR.
  const leads = Array.from(doc.querySelectorAll('p'))
    .map(par => par.firstElementChild)
    .filter(el => el && /^(B|STRONG)$/.test(el.tagName)
                 && !(el.previousSibling && el.previousSibling.textContent.trim()))
    .map(el => (el.textContent || '').trim())
    .filter(Boolean);
  if (leads.length) return leads;
  const plain = (doc.body.textContent || '').replace(/\s+/g, ' ').trim();
  if (!plain) return [];
  // CJK full stops count as sentence ends too: since #1125 this fallback also
  // runs on Chinese summaries, and /[.!?]/ alone would return the whole text.
  const sentences = plain.match(/[^.!?。！？]+[.!?。！？]+/g);
  return sentences ? sentences.slice(0, 2).map(x => x.trim()) : [plain.slice(0, 300)];
}

// Open by default: a TL;DR nobody sees is pointless. The toggle is remembered
// so Daniel can fold it away for good once he stops wanting it.
function _knowledgeTldrHtml(ep) {
  // #1125: the gist is read in the language the page is being read in, not in
  // German. #971 kept it German on the grounds that it is what he decides by
  // — but the gloss button (#1111/#1117) now puts the German one keypress
  // away on any block, so there is no reason for this one to opt out of the
  // reading language. Falls back to summary_de when the reading language's
  // side is missing (old rows, a rendition that failed or isn't built yet):
  // a German gist beats no gist.
  const lang = activeLang();
  const source = (lang === 'zh' ? ep.summary_zh : (ep.rendition || {}).summary)
    || ep.summary_de;
  const parts = _knowledgeTldrText(source);
  if (!parts.length) return '';
  const open = localStorage.getItem('knowledgeTldrOpen') === '0' ? '' : ' open';
  // The id is what gets this block into the gloss/tap-word list at the detail
  // view's render (see the _makeWordsTappable call there) — without it the 译
  // button did nothing here, which on a phone is indistinguishable from a
  // broken button. It sits on a <div> wrapping the paragraphs, not on the
  // <details>: the label "Kurzfassung" is chrome and must stay outside the
  // gloss root. One <p> per topic (#1193) — _glossBlocksIn() and
  // _makeWordsTappable() already handle a multi-<p> root, it is exactly the
  // shape of #podcast-summary-zh.
  return `<details class="knowledge-tldr" onclick="setTimeout(_rememberKnowledgeTldr, 0)"${open}>
      <summary>Kurzfassung</summary>
      <div id="knowledge-tldr">${parts.map(t => `<p>${_escHtml(t)}</p>`).join('')}</div>
    </details>`;
}

function _rememberKnowledgeTldr() {
  const el = document.querySelector('.knowledge-tldr');
  if (el) localStorage.setItem('knowledgeTldrOpen', el.open ? '1' : '0');
}

// The summary block of a knowledge item. Shared (#929) by the detail view below
// and the popup the story loading screen opens — a second copy would drift the
// moment one of the two language branches changes.
//
// #804: zh's summary block is untouched. Every other language shows its
// rendition (translated from summary_de, new words annotated inline); a
// failed/not-yet-generated rendition shows the reason rather than silently
// falling back to a German block Daniel didn't ask to read.
// Audiobooks (#1073) land as status='pending' and stay that way for hours
// while scripts/audio_worker.py gets around to the local ASR job — with no
// summary yet, the blocks below would just render two empty <div>s, i.e. a
// blank box that says nothing. audio_job (attached by GET
// /api/podcast/episodes/{id} from database.audio_jobs, #1053) is what's
// actually true right now, so show that instead of pretending there's a
// summary to look at.
function _knowledgeAudioJobStatusHtml(ep) {
  const job = ep.audio_job;
  if (!job) return '';
  // database/audio.py's status values: pending -> running -> done | error
  // (claim_next_audio_job / finish_audio_job) — 'processing' is not one of
  // them, only routes/podcast.py's *summarization* jobs use that word.
  if (job.status === 'error') {
    return `<p class="keymap-hint">⚠ 转录失败：${_escHtml(job.error || '未知错误')}</p>`;
  }
  if (job.status === 'running') {
    return `<p class="keymap-hint">🎧 正在转录…</p>`;
  }
  if (job.status === 'done') {
    // Audiobooks have no summarize() pass (they're consumed as a read-along
    // track, not a text summary — see audio_worker.py), so podcast_episodes
    // .status never becomes 'summarized' for this kind. Still worth a
    // message of its own rather than falling through to the blank summary
    // blocks below: "queued"/"transcribing" would be actively wrong once the
    // job is actually done.
    return `<p class="keymap-hint">✓ 转录已完成 — 切到 Full text 标签跟读。</p>`;
  }
  return `<p class="keymap-hint">⏳ 排队中，服务器空闲时自动转录</p>`;
}

function _knowledgeSummaryHtml(ep) {
  if (ep.status !== 'summarized' && ep.audio_job) {
    return _knowledgeTldrHtml(ep) + _knowledgeAudioJobStatusHtml(ep);
  }
  if (activeLang() === 'zh') {
    return `${_knowledgeTldrHtml(ep)}
       ${ep.summary_zh ? `<div id="podcast-summary-zh">${_summaryZhHtml(ep.summary_zh)}</div>` : ''}
       <div id="podcast-summary-de">${ep.summary_de || ''}</div>`;
  }
  return _knowledgeTldrHtml(ep) + (ep.rendition
    // Same whitelist sanitizer the zh summary uses: the rendition text
    // passed through Google Translate and the annotator, so it gets
    // escaped and only <p>/<b>/<em>/<i>/<br> are let back through.
    ? `<div id="podcast-summary-rendition">${_summaryZhHtml(ep.rendition.summary || '')}</div>`
    : `<p class="keymap-hint">${_escHtml(ep.rendition_error || 'Rendition unavailable.')}</p>`);
}

// ── Summary / Full text (#972) ─────────────────────────────────────────────
// Two views of the same item: the AI summary, and the untruncated source
// text translated into the reading language and annotated by exactly the
// same pipeline (knowledge/rendition.render_html).
//
// Per episode+language, because it is a property of what is on screen: the
// full text of a French reading of item 12 is not the one of its Chinese
// reading, and switching languages must not show the other one's text.
let _knowledgeView = 'summary';        // 'summary' | 'fulltext'
let _knowledgeFulltext = null;         // {episode_id, lang, text, new_words} | null
let _knowledgeFulltextBusy = false;

// A record with text === null means "asked, there is none yet" — without it
// every re-render (tab switch, word marked known) would fire the GET again.
function _knowledgeFulltextChecked(ep, lang) {
  const ft = _knowledgeFulltext;
  return !!(ft && ft.episode_id === ep.id && ft.lang === lang);
}

function _knowledgeFulltextFor(ep, lang) {
  const ft = _knowledgeFulltext;
  return _knowledgeFulltextChecked(ep, lang) && ft.text ? ft : null;
}

function _knowledgeViewTabs(ep) {
  return `
    <div class="mailbox-tabs kn-seg" style="margin:10px 0 12px">
      <button class="mailbox-tab${_knowledgeView === 'summary' ? ' active' : ''}"
              onclick="switchKnowledgeView('summary')">Summary</button>
      <button class="mailbox-tab${_knowledgeView === 'fulltext' ? ' active' : ''}"
              onclick="switchKnowledgeView('fulltext')">Full text</button>
    </div>`;
}

function switchKnowledgeView(view) {
  if (_knowledgeView === view) return;
  _knowledgeView = view;
  if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode);
}

function _knowledgeFulltextHtml(ep, lang) {
  if (_knowledgeFulltextBusy) {
    return `<p class="keymap-hint">Translating and annotating the full text — this takes a moment for long material…</p>`;
  }
  const ft = _knowledgeFulltextFor(ep, lang);
  if (ft) {
    // Same whitelist sanitizer as the summary blocks: this text went
    // through Google Translate and the annotator, so it is escaped and only
    // <p>/<b>/<em>/<i>/<br> come back through.
    // #1104: cached fulltexts generated before text_to_paragraph_html()
    // started splitting long transcripts into multiple <p>s are stuck as one
    // giant paragraph — this button re-runs generation with force=1 so
    // already-generated items aren't stuck that way forever.
    return `
      <button class="btn-secondary" onclick="doGenerateFulltext(true)">↻ Regenerate full text</button>
      <div id="knowledge-fulltext">${_summaryZhHtml(ft.text || '')}</div>`;
  }
  // Never generated silently on open: for anything but a newsletter this is
  // a whole transcript to translate, and most items Daniel only reads the
  // summary of.
  return `
    <p class="keymap-hint">The full text has not been generated for this language yet.</p>
    <button class="btn-secondary" onclick="doGenerateFulltext()">Generate full text</button>`;
}

async function _loadKnowledgeFulltext(episodeId, lang) {
  try {
    const data = await api('GET', `/api/podcast/episodes/${episodeId}/fulltext?lang=${encodeURIComponent(lang)}`);
    _knowledgeFulltext = data.status === 'ready'
      ? { episode_id: episodeId, lang, text: data.text, new_words: data.new_words || [] }
      : { episode_id: episodeId, lang, text: null, new_words: [] };
    if (data.status === 'ready' && _knowledgeView === 'fulltext' && _knowledgeDetailEpisode &&
        _knowledgeDetailEpisode.id === episodeId) _renderKnowledgeDetail(_knowledgeDetailEpisode);
  } catch (e) {
    // A missing full text is not an error worth interrupting the page for —
    // the tab shows the Generate button instead.
  }
}

async function doGenerateFulltext(force = false) {
  const ep = _knowledgeDetailEpisode;
  if (!ep || _knowledgeFulltextBusy) return;
  const lang = activeLang();
  _knowledgeFulltextBusy = true;
  _renderKnowledgeDetail(ep);
  try {
    const url = `/api/podcast/episodes/${ep.id}/fulltext?lang=${encodeURIComponent(lang)}${force ? '&force=1' : ''}`;
    const data = await api('POST', url);
    _knowledgeFulltext = { episode_id: ep.id, lang, text: data.text, new_words: data.new_words || [] };
    if (force) {
      // The server just deleted the 'fulltext' read-along audio track for
      // this episode/lang — its cues index into the OLD, unparagraphed
      // source_text and no longer line up with the freshly regenerated
      // markup. Clear the client's cached track descriptor too, so Read
      // along shows "generate" instead of trying to play a track that's
      // gone (see openKnowledgeItem's identical reset for why this is the
      // right variable to touch, not _raPlayer).
      _raTrack = null;
      _raUpdateBar();
    }
  } catch (e) {
    showError('Could not generate the full text: ' + (e.message || 'error'));
  } finally {
    _knowledgeFulltextBusy = false;
    _renderKnowledgeDetail(ep);
  }
}
