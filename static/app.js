// ── Markdown renderer (notes field) ─────────────────────────────────────────
function renderMarkdown(text) {
  if (!text) return '';
  // Escape HTML first
  let html = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
  // Bold: **text**
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  // Italic: *text* (single asterisk, not matched by bold)
  html = html.replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, '<em>$1</em>');
  // Inline code and `# Heading` lines (AI chat answers, #1362)
  html = html.replace(/`([^`\n]+)`/g, '<code>$1</code>');
  html = html.replace(/^#{1,6}\s+(.+)$/gm, '<strong>$1</strong>');
  // Split into lines for block-level processing
  const lines = html.split('\n');
  const out = [];
  let inList = false;
  // Consecutive prose lines are joined into one <p>: AI-written notes come from
  // YAML `|` block scalars hard-wrapped every ~80 chars, so a per-line <p>
  // split sentences mid-way (#1350). A heading line (`**Label:**` alone), a
  // line starting with <strong>, a list, or a blank line still starts a new block.
  let para = null;        // open paragraph text, or null
  let paraIsHeading = false;
  const flushPara = () => {
    if (para !== null) out.push(`<p>${para}</p>`);
    para = null;
    paraIsHeading = false;
  };
  for (const line of lines) {
    const li = line.match(/^[-*]\s+(.*)/);
    if (li) {
      flushPara();
      if (!inList) { out.push('<ul>'); inList = true; }
      out.push(`<li>${li[1]}</li>`);
    } else {
      if (inList) { out.push('</ul>'); inList = false; }
      if (line.trim() === '') {
        flushPara();
        out.push('<br>');
      } else {
        const text = line.trim();
        const isHeading = /^<strong>(?:(?!<\/?strong>).)*<\/strong>$/.test(text);
        if (para !== null && !paraIsHeading && !isHeading && !text.startsWith('<strong>')) {
          para += ' ' + text;
        } else {
          flushPara();
          para = text;
          paraIsHeading = isHeading;
        }
      }
    }
  }
  flushPara();
  if (inList) out.push('</ul>');
  return out.join('');
}

// Playback-rate bounds of the review speed picker (story-setup.js); read at
// load time. (Moved here from the removed player.js, #1748.)
const RATE_MIN = 0.5, RATE_MAX = 2;

// ── Small line icons (#1777) ─────────────────────────────────────────────────
// Plain stroke pictograms instead of emoji (⚙ ▶ ⏸ ⏳ render as coloured emoji
// on iOS and did not fit the app). They take currentColor, so CSS colours them.
const _UI_ICON_PATHS = {
  gear: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  play: '<path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/>',
  pause: '<path d="M9 6v12M15 6v12"/>',
  'chevron-right': '<path d="M9 6l6 6-6 6"/>',
  'chevron-down': '<path d="M6 9l6 6 6-6"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  lock: '<rect x="5.5" y="10.5" width="13" height="9.5" rx="2"/><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5"/>',
  // #1796: review-screen icons that replace 🔄 👀 ☆★ ⚐⚑ 💡 📈 🎉
  refresh: '<path d="M20 11a8 8 0 0 0-14.3-4.9L4 8"/><path d="M4 4v4h4"/><path d="M4 13a8 8 0 0 0 14.3 4.9L20 16"/><path d="M20 20v-4h-4"/>',
  eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
  star: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.8l-5.2 2.8 1-5.8-4.3-4.1 5.9-.9z"/>',
  'star-fill': '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.8l-5.2 2.8 1-5.8-4.3-4.1 5.9-.9z" fill="currentColor"/>',
  flag: '<path d="M5.5 21V4"/><path d="M5.5 4.5h11l-2 4 2 4h-11"/>',
  'flag-fill': '<path d="M5.5 21V4"/><path d="M5.5 4.5h11l-2 4 2 4h-11z" fill="currentColor"/>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
  chart: '<path d="M4 4v16h16"/><path d="M7.5 15l4-4.5 3 3L20 7.5"/>',
  'check-circle': '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 9.5"/>',
};
function uiIcon(name, size = 16) {
  const p = _UI_ICON_PATHS[name];
  if (!p) throw new Error(`Unknown icon: ${name}`);
  return `<svg class="ui-icon" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
}

// ── State ──────────────────────────────────────────────────────────────────
let deckId      = null;
let rootDeckId      = null;   // set when studying all categories (mixed mode)
let _existingSentencesSession = false;  // All → "Use existing sentences" (#1723): never generate a story
let unfinishedMode  = false;  // set when studying the "Unfinished Cards" virtual deck
// Unfinished-deck options. Scope persists; story mode is re-chosen each session.
let _unfinishedScope     = localStorage.getItem('unfinishedScope') || 'unfinished'; // 'unfinished' | 'all'
// A stored value that is not one of the two valid choices (e.g. a removed story
// mode name from an older build, #1748) falls back to the default.
let _unfinishedStoryMode = ['existing', 'new'].includes(localStorage.getItem('unfinishedStoryMode'))
  ? localStorage.getItem('unfinishedStoryMode') : 'existing'; // 'existing' | 'new'
let quickMode       = false;  // set when reviewing without AI story generation
let deckName    = '';
let category    = '';
let card        = null;   // current card dict from API
let story       = null;   // story dict with sentences[]
let sentence    = null;   // current sentence from story (may be null)
let wordDetails = null;   // full word data: examples + characters
let _currentWordId = null; // word ID open in word-detail view
let _currentHanziId = null;   // #1009: nav snapshots need the hanzi-detail id

let _prevView = null;      // view we came from before opening word-detail
let _sessionReviewedCount = 0; // cards rated this session (for clap animation)
let _sessionReviewedIds = [];  // card ids reviewed this session (for summary graph)
let userInput   = '';     // creating category: what the user typed
let wordBankTokens = [];  // [{char, num}] shuffled non-target tokens
let wordBankOrder  = [];  // [{type:'char'|'target', char?, word?, num?}] original order
let browseWords  = [];   // all words from /api/browse-words
// Newest first is the default (#846): the words Daniel just added via ＋ / ★ List
// are the ones he comes to Browse for; alphabetical order buries them.
const DEFAULT_BROWSE_SORT = 'newest';
let _browseSort  = DEFAULT_BROWSE_SORT;
let _browseSelected = new Set();  // selected word IDs (multiselect)
let _browseDecks = [];            // flat deck list for move dropdown
let _browseDeckTree = [];         // top-level user decks (children of All) for sidebar tree
let optDeckId    = null; // deck whose options modal is open
let optCategory  = null; // category whose scheduling the modal edits (null = deck mode, #1372)
let optLang      = null; // language of that category binding (category mode only)
const collapsed  = new Set(JSON.parse(localStorage.getItem('collapsedDecks') || '[]'));  // parent deck IDs that are collapsed
let _retentionData = null;  // cached result from GET /api/retention
let _cachedDecks = null;       // last fetched deck tree (for toggle re-renders)
let _deckLangById = {};        // deckId → 'zh'|'fr', rebuilt whenever decks load (flatten(decks))
let _availableLangs = ['zh'];  // distinct langs in use, from GET /api/langs — tab bar shows only when > 1
let _langsInUse = ['zh'];      // all langs that have decks, unfiltered by Settings (#1252)
let _offlineMode = false;     // GET /api/mode — no outbound calls possible right now (#612)
let _localMode = false;        // GET /api/mode — laptop instance; shows the sync button (#625)
let _currentView = 'loading';  // last name passed to showView(), so the mode poll can re-apply it
let _loadingContextToken = null;  // optional owner for a cancellable loading view
let _modePollTimer = null;     // LOCAL_MODE only: re-checks connectivity every 60s (#625)
let _syncPollTimer = null;     // active /api/sync/progress poll (#625)

// The main-page language tab bar (issue #436) is the single source of truth for
// "what language am I studying right now" on the home page: deck list, All-deck
// aggregation, unfinished cards, and the stats charts all read this. Persisted
// so it survives reloads; defaults to 'zh' so pure-Chinese users see no change.
function activeLang() {
  const stored = localStorage.getItem('activeLang') || 'zh';
  // A language switched off in Settings (#1252) must not stay active.
  return _availableLangs.includes(stored) ? stored : (_availableLangs[0] || 'zh');
}
// Display order of the three categories (#1765): the per-language card
// priority from Settings → Languages → Card priority per word, left = first.
// Home pills, the review counts and the deck-options tiles all follow it.
const _CAT_ORDER_FALLBACK = ['creating', 'listening', 'reading'];  // = server DEFAULT_ORDER
let _catOrder = null;  // GET /api/sibling-priority → {orders: {lang: [...]}, default: [...]}
async function loadCatOrder() {
  try {
    _catOrder = await api('GET', '/api/sibling-priority');
  } catch (e) {
    console.warn('category order unavailable, using the default', e);
  }
}
function catDisplayOrder(lang) {
  const o = _catOrder && ((_catOrder.orders || {})[lang] || _catOrder.default);
  return Array.isArray(o) && o.length === 3 ? o.slice() : _CAT_ORDER_FALLBACK.slice();
}
// Moves the per-category children of `container` into display order;
// `elFor(cat)` returns the child for one category (or null).
function orderCatElements(container, lang, elFor) {
  if (!container) return;
  for (const cat of catDisplayOrder(lang)) {
    const el = elFor(cat);
    if (el && el.parentElement === container) container.appendChild(el);
  }
}
// Whether requests must carry lang. Switched-off languages still have decks, so
// as long as more than one language is in use every request needs lang —
// otherwise French cards would leak into the Chinese queue after disabling
// French (#1252). Not the same as the tab bar, which uses _availableLangs.
function _langScoped() { return _langsInUse.length > 1; }
// Query-string fragment for the active tab's lang — empty when only one
// language is in use, so pure-Chinese installs send no lang param at all
// (byte-identical to pre-#436 requests). Use `?${_langQ()}` when the URL has
// no query string yet, or `&${_langQ()}` when appending to an existing one
// (both are safe no-ops — trailing '?'/'&' with nothing after them — when
// _langQ() is empty, but callers still guard with `${_langQ() ? '&...' : ''}`
// style where a stray separator would look odd).
// 🌐 Languages session (#1378): while true, every review/story request carries
// lang=multi (all enabled languages together, one story). Set only by
// startReviewMulti(); reset by showView('decks') and by every other session starter.
let _multiLangSession = false;
let _homeDecks = null;   // unscoped deck tree of the home page (#1390)
let _homeAllId = null;   // id of the aggregating root 'All'

// Home has no language tabs any more (#1390): a deck row carries its own
// language, so every action started from it switches activeLang to that
// language first — the rest of the app (lang=… on requests) keeps working.
// The root 'All' belongs to no language; a language row sets it explicitly.
function _setLangQuiet(lang) {
  if (!lang || lang === activeLang() || !_availableLangs.includes(lang)) return;
  localStorage.setItem('activeLang', lang);
  _applyLangTheme();
  invalidateHomeEvolution();
}
function _adoptDeckLang(id) {
  if (id == null || id === _homeAllId) return;
  _setLangQuiet(_deckLangById[id]);
}
function _langQ() {
  if (_multiLangSession) return 'lang=multi';
  return _langScoped() ? `lang=${activeLang()}` : '';
}
// Convenience: '?lang=fr' / '&lang=fr' / '' depending on separator + whether a tab bar is active.
function _langQP(sep) { const q = _langQ(); return q ? `${sep}${q}` : ''; }
function setActiveLang(lang) {
  if (lang === activeLang()) return;
  localStorage.setItem('activeLang', lang);
  _applyLangTheme();  // recolour immediately, don't wait for the reload (#824)
  invalidateHomeEvolution();
  // #819: switching tabs while browsing reloads Browse in the new language
  // instead of dropping the user back on the deck list. loadDecks still runs,
  // because Browse reads _deckLangById / _cachedDecks for its sidebar — but it
  // must keep the view (#822): its parameter is an object, and a bare `true`
  // silently falls back to keepView=false, racing openBrowse() for the view.
  if (_currentView === 'browse') { loadDecks({ keepView: true }); openBrowse({ status: _browseCardStatus }); return; }
  loadDecks();
}

// Resolve the language of the card currently being reviewed. The server's
// card.word_lang (entries.lang, always sent by get_card) wins (#1688): the
// deck lookup below only works once the home deck tree has filled
// _deckLangById, and its 'zh' fallback made a Spanish card search its target
// with the Chinese indexOf — the cloze blank was never found and the answer
// stayed visible. Otherwise prefers the card's own deck_id (set per-card in
// unfinished/mixed mode), then the review view's current deckId; 'zh' when
// unknown, which keeps the existing Chinese-only affordances working.
function currentCardLang() {
  if (typeof card !== 'undefined' && card?.word_lang) return card.word_lang;
  const id = (typeof card !== 'undefined' && card?.deck_id) ? card.deck_id
    : (typeof deckId !== 'undefined' ? deckId : null);
  if (id == null) return 'zh';
  return _deckLangById[id] || 'zh';
}

// Language of the story about to be generated (#908). Mirrors the server's
// rule — the `lang` parameter wins, the deck's own lang is only the fallback
// (see _langQ(), which sends that parameter under exactly this condition).
// Reading the deck's own lang was wrong for the aggregating root deck 'All':
// it is lang='zh' in the database yet reviews every language under the tab
// bar, so a French session rendered as Chinese — the editable Chinese prompt
// template button appeared (and edits there do nothing: non-zh generation
// goes through ai._KNOWLEDGE_PROMPT_NON_ZH, #806), the difficulty slider read
// "HSK", and the zh-only modes stayed selectable until the backend rejected
// them. currentCardLang() above deliberately keeps using the card's own deck
// (#726): the word being added comes from that card, not from the tab.
function setupLang() {
  if (_multiLangSession) return 'multi';
  return _langScoped() ? activeLang() : (_deckLangById[deckId] || 'zh');
}

// Shared 1-6 difficulty value → per-language label (issue #596):
// zh uses HSK levels, every other language the CEFR scale (A1=1 … C2=6).
const CEFR_LABELS = { 1: 'A1', 2: 'A2', 3: 'B1', 4: 'B2', 5: 'C1', 6: 'C2' };
function levelLabel(lang, lvl) {
  if (lang === 'multi') return `HSK ${lvl} · ${CEFR_LABELS[lvl] || lvl}`;
  return lang === 'zh' ? `HSK ${lvl}` : (CEFR_LABELS[lvl] || `${lvl}`);
}

// — Customizable review shortcuts (#856 expands this to cover almost every
// hardcoded shortcut in the app, not just the original review-view 10) —
// Each action maps to one key. Defaults below are the active bindings, and
// match byte-for-byte what used to be hardcoded — this is a pure
// configurability upgrade, not a behavior change.
// User overrides persist in localStorage('reviewKeymap'). Rating keys 1-4,
// Escape, Enter and Tab stay fixed (see KEYMAP_RESERVED).
//
// `scope` says which views/contexts an action's shortcut applies in, and is
// used only for conflict detection in the settings UI when the user tries to
// rebind a key — it does NOT gate where the keydown handler's own code runs
// (that's still whatever view checks the handler already has).
const KEYMAP_SCOPES = {
  // NOTE: `global` deliberately excludes `story`. The story-modal keydown
  // branch runs first and returns early whenever the modal is open, before
  // the global-nav branch is ever reached — so a `global` binding never
  // actually competes with a `story` binding for the same keypress, even
  // though nav-back/story-next share the default key 'd'. See the keydown
  // handler around line ~10880 (search for "storyOverlay").
  global:        ['review', 'word-detail', 'home'],
  review:        ['review'],
  shared:        ['review', 'word-detail'],
  'word-detail': ['word-detail'],
  home:          ['home'],
  story:         ['story'],
};
function _scopeSet(scope) { return new Set(KEYMAP_SCOPES[scope] || [scope]); }
// Display order + labels for the grouped settings-page rendering (#856).
const KEYMAP_SCOPE_GROUPS = [
  { scope: 'review',       name: 'Review' },
  { scope: 'shared',       name: 'Review + word detail' },
  { scope: 'word-detail',  name: 'Word detail' },
  { scope: 'story',        name: 'Story player' },
  { scope: 'global',       name: 'Navigation' },
  { scope: 'home',         name: 'Home' },
];
function _scopeDisplayName(scope) {
  return (KEYMAP_SCOPE_GROUPS.find(g => g.scope === scope) || {}).name || scope;
}

const KEYMAP_DEFAULTS = {
  reveal:         ' ',
  replay:         'q',
  pinyin:         'p',
  translation:    't',
  worddef:        'k',
  'new-sentence': '5',
  undo:           'z',
  'hint-minus':   'a',
  'hint-plus':    's',
  // #1206: the two keys right of L on a US layout (review playback speed).
  'rate-minus':   ';',
  'rate-plus':    "'",
  'story-modal':  'x',
  // shared (review card-back + word-detail page)
  examples:       'u',
  notes:          'n',
  'word-analysis':'w',
  conjugation:    'j',
  'regen-all':    'C',
  // review-only
  'suspend-reading':   'f',
  'suspend-listening': 'v',
  'suspend-creating':  'c',
  'delete-card':       'D',
  'delete-card-alt':   '7',
  leech:               'L',
  'deck-options':      'o',
  reasoning:           'g',
  'restart-server':    'R',
  'star-sentence':     'F',
  'flag-sentence':     'G',
  // E/R: Daniel's choice for rating the conjugation (examples/relations moved to U/I)
  'conj-ok':           'e',
  'conj-fail':         'r',
  'fsrs-inspector':    'S',
  // word-detail only
  relations:      'i',
  // story modal
  'story-play':   ' ',
  'story-prev':   'a',
  'story-repeat': 's',
  'story-next':   'd',
  // global navigation
  'nav-back':      'd',
  'nav-browse':    'b',
  'nav-add-card':  'a',
  // #927: ⌘A has always opened the add-word modal (#788), but a Cmd combo can't
  // be shown in the keymap list (single keys only), so the action was invisible
  // there. Listed with no default binding — ⌘A keeps working either way, so
  // this is a pure discoverability fix, not a behavior change.
  'add-word':      null,
  // home (decks view)
  'home-listening': 'l',
  'home-creating':  'c',
};
const KEYMAP_ACTIONS = [
  { id: 'reveal',       label: 'Reveal answer',                scope: 'review' },
  { id: 'replay',       label: 'Replay audio',                 scope: 'review' },
  { id: 'pinyin',       label: 'Toggle pinyin',                scope: 'review' },
  { id: 'translation',  label: 'Toggle translation',           scope: 'review' },
  { id: 'worddef',      label: 'Toggle word definition',       scope: 'review' },
  { id: 'new-sentence', label: 'New sentence (regenerate)',    scope: 'review' },
  { id: 'undo',         label: 'Undo last review',             scope: 'review' },
  { id: 'hint-minus',   label: 'Listening hint −',             scope: 'review' },
  { id: 'hint-plus',    label: 'Listening hint +',             scope: 'review' },
  { id: 'rate-minus',   label: 'Audio speed −', scope: 'review' },
  { id: 'rate-plus',    label: 'Audio speed +', scope: 'review' },
  { id: 'story-modal',  label: 'Open summary (full story)',    scope: 'review' },

  { id: 'examples',       label: 'Toggle examples',            scope: 'shared' },
  { id: 'notes',           label: 'Toggle notes',               scope: 'shared' },
  { id: 'word-analysis',   label: 'Toggle word analysis / etymology', scope: 'shared' },
  { id: 'conjugation',     label: 'Toggle conjugation',         scope: 'shared' },
  { id: 'regen-all',      label: 'Regenerate all fields',      scope: 'shared' },

  { id: 'suspend-reading',   label: 'Suspend/resume reading',     scope: 'review' },
  { id: 'suspend-listening', label: 'Suspend/resume listening',   scope: 'review' },
  { id: 'suspend-creating',  label: 'Suspend/resume creating',    scope: 'review' },
  { id: 'delete-card',       label: 'Delete card',                scope: 'review' },
  { id: 'delete-card-alt',   label: 'Delete card (alt key)',      scope: 'review' },
  { id: 'leech',             label: 'Mark as leech',              scope: 'review' },
  { id: 'deck-options',      label: 'Deck options',               scope: 'review' },
  { id: 'reasoning',         label: 'Background popup / context language', scope: 'review' },
  { id: 'restart-server',    label: 'Restart server',             scope: 'review' },
  { id: 'star-sentence',     label: 'Star this sentence',         scope: 'review' },
  { id: 'flag-sentence',     label: 'Flag this sentence',         scope: 'review' },
  { id: 'conj-ok',           label: 'Konjugation richtig',        scope: 'review' },
  { id: 'conj-fail',         label: 'Konjugation falsch',         scope: 'review' },
  { id: 'fsrs-inspector',    label: 'FSRS scheduler inspector',   scope: 'review' },

  { id: 'relations',    label: 'Toggle relations',             scope: 'word-detail' },

  { id: 'story-play',   label: 'Play / pause full story',      scope: 'story' },
  { id: 'story-prev',   label: 'Previous sentence',            scope: 'story' },
  { id: 'story-repeat', label: 'Repeat sentence',               scope: 'story' },
  { id: 'story-next',   label: 'Next sentence',                scope: 'story' },

  { id: 'nav-back',      label: 'Back',                        scope: 'global' },
  { id: 'nav-browse',    label: 'Open Browse',                 scope: 'global' },
  { id: 'nav-add-card',  label: 'New card',                    scope: 'global' },
  { id: 'add-word',      label: 'Add a new word (also ⌘A)',    scope: 'global' },

  { id: 'home-listening', label: 'All deck · Listening',       scope: 'home' },
  { id: 'home-creating',  label: 'All deck · Creating',        scope: 'home' },
];
// Keys that can never be reassigned to: rating keys, and the fixed
// navigation/editing keys used throughout the app.
const KEYMAP_RESERVED = ['1','2','3','4','Enter','Tab','Escape'];
// Modifier keys fire a keydown of their own before the key they modify (#885);
// the rebinding capture must skip those instead of storing them as the binding.
const KEYMAP_MODIFIER_KEYS = ['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'AltGraph'];
function _loadKeymap() {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem('reviewKeymap') || '{}'); } catch (e) {}
  // _saveKeymap() stores the whole map, so a browser that ever saved one
  // keeps the old defaults forever. One-time move of the untouched old
  // defaults to the new ones (conj ok/fail → E/R, examples → U, relations → I).
  const _OLD_TO_NEW = { 'conj-ok': ['u', 'e'], 'conj-fail': ['i', 'r'], examples: ['e', 'u'], relations: ['r', 'i'] };
  try {
    if (!localStorage.getItem('reviewKeymapConjER')) {
      for (const [id, [oldK, newK]] of Object.entries(_OLD_TO_NEW)) {
        if (saved[id] === oldK) saved[id] = newK;
      }
      localStorage.setItem('reviewKeymap', JSON.stringify(saved));
      localStorage.setItem('reviewKeymapConjER', '1');
    }
  } catch (e) {}
  return { ...KEYMAP_DEFAULTS, ...saved };
}
let _keymap = _loadKeymap();
function _key(id) { return _keymap[id]; }
function _saveKeymap() {
  localStorage.setItem('reviewKeymap', JSON.stringify(_keymap));
  if (typeof _syncShortcutTitles === 'function') _syncShortcutTitles();
}
// A single uppercase letter as e.key means Shift was held (#856) — spell that
// out, otherwise the settings page shows a bare "F" for what you press as
// Shift+F. Digits and symbols are shown as-is.
function _keyLabel(k) {
  if (k == null) return 'None';
  if (k === ' ') return 'Space';
  if (k.length !== 1) return k;
  if (k >= 'A' && k <= 'Z') return `Shift+${k}`;
  return k.toUpperCase();
}

// Keeps the static `title="… (X)"` shortcut hints in index.html in sync with
// the current keymap (#856) — elements opt in via data-shortcut-action (the
// KEYMAP_ACTIONS id) + data-shortcut-title (the hint text without the key).
// An optional data-shortcut-suffix is appended after the key, inside the
// parens (used by the FSRS inspector's "Close (S / Esc)").
// Unbound actions drop the parenthetical entirely rather than show "(None)".
function _syncShortcutTitles() {
  document.querySelectorAll('[data-shortcut-action]').forEach(el => {
    const base = el.dataset.shortcutTitle || '';
    const k = _key(el.dataset.shortcutAction);
    if (k == null) { el.title = base; return; }
    const suffix = el.dataset.shortcutSuffix || '';
    el.title = `${base} (${_keyLabel(k)}${suffix})`;
  });
}

let _timerInterval = null;
let _timerStart = null;
const _TIMER_CAP_MS = 40000;  // beyond this the user is likely doing something else
let _sessionTotalMs = 0;
let _sessionRatedCount = 0;

// ── Card schedule calendar ───────────────────────────────────────────────────
let _calData     = null;   // {history, future} from API
let _calYear     = null;
let _calMonth    = null;   // 0-based
let _calCategory = null;   // current card's category — shown on today even if not in dues
let _calTimeline = null;   // {cards} from /api/cards/{id}/timeline — for per-day state borders
let _calFocusCat = null;   // focus category — its chips stay full, other categories fade

// Fade level for non-focus category chips — user-adjustable, persisted.
let _calFade = (() => {
  const v = parseFloat(localStorage.getItem('calFade'));
  return v >= 0.15 && v <= 1 ? v : 0.3;
})();
function _calFadeApply() { document.documentElement.style.setProperty('--cal-fade', _calFade); }
function setCalFade(v) {
  _calFade = parseFloat(v);
  localStorage.setItem('calFade', _calFade);
  _calFadeApply();
  document.querySelectorAll('.cal-fade-input').forEach(el => {
    if (parseFloat(el.value) !== _calFade) el.value = _calFade;
  });
}
function _calFadeSliderHtml() {
  return `<label class="cal-fade-ctl" title="Other-category opacity">
    <span>Fade</span>
    <input type="range" class="cal-fade-input" min="0.15" max="1" step="0.05"
           value="${_calFade}" oninput="setCalFade(this.value)">
  </label>`;
}

const _RATING_CLASS = { 1: 'again', 2: 'hard', 3: 'good', 4: 'easy' };
const _CAT_CLASS    = { listening: 'listening', reading: 'reading', creating: 'creating' };

const _CAT_LETTER = { listening: '听', reading: '读', creating: '创' };

function _buildCalDayMap() {
  // Deduplicate: per (date, category) keep only the last review
  const histByKey = {};
  for (const h of (_calData?.history || [])) {
    histByKey[`${h.date}|${h.category}`] = h;
  }
  const dueByKey = {};
  for (const f of (_calData?.future || [])) {
    dueByKey[`${f.due}|${f.category}`] = f;
  }

  const map = {};
  for (const h of Object.values(histByKey)) {
    if (!map[h.date]) map[h.date] = { ratings: [], dues: [] };
    map[h.date].ratings.push({ rating: h.rating, category: h.category });
  }
  for (const f of Object.values(dueByKey)) {
    if (!map[f.due]) map[f.due] = { ratings: [], dues: [] };
    map[f.due].dues.push({ category: f.category, state: f.state });
  }
  return map;
}

function _renderCal(timelineId = 'cal-timeline', panelId = 'review-cal-panel') {
  const timelineEl = document.getElementById(timelineId);
  if (!timelineEl) return;
  _calFadeApply();

  // Per-(category, date) card state, for the colored chip borders. Built from
  // the timeline data so each review chip shows the state the card was in then.
  const stateByCatDate = {};
  for (const card of (_calTimeline?.cards || [])) {
    const m = stateByCatDate[card.category] = {};
    for (const p of (card.points || [])) m[p.at.slice(0, 10)] = p.state;
  }

  const today = new Date();
  const todayStr = today.toISOString().slice(0, 10);
  const monthNames = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const dayMap = _buildCalDayMap();

  // Range: first history date → today + 3 months
  const allDates = [
    ...(_calData?.history || []).map(h => h.date),
    ...(_calData?.future  || []).map(f => f.due),
  ];
  let startDate = today;
  if (allDates.length) {
    const minStr = allDates.reduce((a, b) => a < b ? a : b);
    const parsed = new Date(minStr);
    if (!isNaN(parsed)) startDate = parsed;
  }
  const endDate = new Date(today.getFullYear(), today.getMonth() + 4, 0); // last day of today+3 months

  // Find first review date to scroll to on open
  const histDates = (_calData?.history || []).map(h => h.date).filter(Boolean).sort();
  let firstMonthId = null;
  if (histDates.length) {
    const firstParsed = new Date(histDates[0]);
    if (!isNaN(firstParsed)) {
      firstMonthId = `cal-month-${firstParsed.getFullYear()}-${firstParsed.getMonth()}`;
    }
  }

  let html = '';
  let yr = startDate.getFullYear(), mo = startDate.getMonth();
  const endYr = endDate.getFullYear(), endMo = endDate.getMonth();
  let todayMonthId = null;

  while (yr < endYr || (yr === endYr && mo <= endMo)) {
    const monthId = `cal-month-${yr}-${mo}`;
    if (yr === today.getFullYear() && mo === today.getMonth()) todayMonthId = monthId;

    html += `<div class="cal-month-block" id="${monthId}">`;
    html += `<div class="cal-month-heading">${monthNames[mo]} ${yr}</div>`;
    html += `<div class="cal-weekdays"><span>Mo</span><span>Tu</span><span>We</span><span>Th</span><span>Fr</span><span>Sa</span><span>Su</span></div>`;
    html += `<div class="cal-grid">`;

    const firstDay = new Date(yr, mo, 1);
    let startOffset = firstDay.getDay() - 1;
    if (startOffset < 0) startOffset = 6;
    for (let i = 0; i < startOffset; i++) html += '<div class="cal-cell cal-empty"></div>';

    const daysInMonth = new Date(yr, mo + 1, 0).getDate();
    for (let d = 1; d <= daysInMonth; d++) {
      const mm = String(mo + 1).padStart(2, '0');
      const dd = String(d).padStart(2, '0');
      const dateStr = `${yr}-${mm}-${dd}`;
      const isToday = dateStr === todayStr;
      const info = dayMap[dateStr];

      // The current category's chip is suppressed (we're already reviewing it),
      // so only ratings + other-category dues count as visible content. A date
      // whose only due is the current category must render like an empty day:
      // no grey "has-future" background, and its day number must still show.
      const ratings     = info?.ratings || [];
      const visibleDues = (info?.dues || []).filter(f => f.category !== _calCategory);
      const hasVisible   = ratings.length > 0 || visibleDues.length > 0;
      const hasFutureDue = dateStr > todayStr && visibleDues.length > 0;
      html += `<div class="cal-cell${isToday ? ' cal-today' : ''}${hasFutureDue ? ' cal-has-future' : ''}">`;
      if (hasVisible) {
        html += '<div class="cal-chips">';
        for (const r of ratings) {
          const rCls = _RATING_CLASS[r.rating] || 'good';
          const st = stateByCatDate[r.category]?.[dateStr];
          const faded = (_calFocusCat && r.category !== _calFocusCat) ? ' cal-chip-faded' : '';
          const cls = `cal-chip cal-chip-${rCls}${st ? ' cal-chip-state' : ''}${faded}`;
          const style = st ? ` style="border-color:${_STATE_COLOR[st]}"` : '';
          const stTip = st ? ` · ${_CGRAPH_LABEL[st] || st}` : '';
          // No category glyph: the active category shows full colour, others fade.
          html += `<span class="${cls}"${style} title="${r.category}: ${rCls}${stTip}"></span>`;
        }
        for (const f of visibleDues) {
          const cCls = _CAT_CLASS[f.category] || '';
          const faded = (_calFocusCat && f.category !== _calFocusCat) ? ' cal-chip-faded' : '';
          html += `<span class="cal-chip cal-chip-due cal-chip-due-${cCls}${faded}" title="${f.category} due"></span>`;
        }
        html += '</div>';
      } else if (isToday && _calCategory) {
        const cCls = _CAT_CLASS[_calCategory] || '';
        html += `<div class="cal-chips"><span class="cal-chip cal-chip-due cal-chip-due-${cCls}" title="${_calCategory} today"></span></div>`;
      } else {
        html += `<span class="cal-day-num${isToday ? ' cal-day-num-today' : ''}">${d}</span>`;
      }
      html += '</div>';
    }

    html += '</div></div>'; // close cal-grid + cal-month-block

    mo++;
    if (mo > 11) { mo = 0; yr++; }
  }

  timelineEl.innerHTML = html;

  // Scroll to first reviewed month (or today if no history)
  const scrollTargetId = firstMonthId || todayMonthId;
  if (scrollTargetId && panelId) {
    requestAnimationFrame(() => {
      const panel = document.getElementById(panelId);
      const el    = document.getElementById(scrollTargetId);
      if (panel && el) {
        const panelRect = panel.getBoundingClientRect();
        const elRect    = el.getBoundingClientRect();
        panel.scrollTop += elRect.top - panelRect.top;
      }
    });
  }
}

async function _loadCardTile(cardId, category) {
  const panel = document.getElementById('review-cal-panel');
  _calData     = null;
  _ctlData     = null;
  _calCategory = category || null;
  _ctlCategory = category || null;
  if (panel) panel.style.display = 'none';
  try {
    const [cal, tl] = await Promise.all([
      api('GET', `/api/cards/${cardId}/calendar`),
      api('GET', `/api/cards/${cardId}/timeline`).catch(() => null),
    ]);
    if (!cal && !tl) return;
    _calData = cal;
    _ctlData = tl;
    const today = new Date();
    _calYear  = today.getFullYear();
    _calMonth = today.getMonth();
    _renderCardTile();
    if (panel) panel.style.display = '';
  } catch (e) { /* silently skip if unavailable */ }
}

// ── Card interval graph + calendar (issue #323) — graph on top, calendar below
let _ctlData     = null;   // {cards} from /api/cards/{id}/timeline (review view)
let _ctlCategory = null;   // category of the card being reviewed

// Colorblind-safe card-state palette (Okabe-Ito). Tuned for Daniel's red-green
// CB: no green, no red, and — crucially — no black, since black vs dark-blue is
// the pair he could not tell apart on thin lines. The four states now sit on
// hues he reads reliably: light sky blue, orange, dark blue, magenta. The two
// blues are kept far apart in lightness; orange↔magenta differ on the blue↔
// yellow axis. Every pair is distinguishable under deuteranopia/protanopia.
const _STATE_COLOR = {
  new:      '#56B4E9',  // sky blue (light)
  learning: '#E69F00',  // orange
  review:   '#0072B2',  // blue (dark)
  relearn:  '#CC79A7',  // magenta / reddish purple
};
const _CGRAPH_COLOR = _STATE_COLOR;

// Label + colour shown when a card's state changes during review.
// 'suspended' here always means a leech (review can only suspend via leech).
// The label is in the language of the card being learned (#1831); unknown
// languages fall back to Chinese.
const _STATE_ANIM = {
  new:       { color: _STATE_COLOR.new },
  learning:  { color: _STATE_COLOR.learning },
  review:    { color: _STATE_COLOR.review },
  relearn:   { color: _STATE_COLOR.relearn },
  suspended: { color: 'var(--amber-ink, #b45309)' },
};
const _STATE_ANIM_TEXT = {
  zh: { new: '新词',   learning: '学习中',     review: '学会了',       relearn: '重新学习',   suspended: '难词！' },
  es: { new: 'Nueva',  learning: 'Aprendiendo', review: '¡Aprendida!', relearn: 'Repasar',    suspended: '¡Difícil!' },
  fr: { new: 'Nouveau', learning: 'En cours',  review: 'Appris !',     relearn: 'À revoir',   suspended: 'Difficile !' },
};
function _stateAnimText(key, lang) {
  return (_STATE_ANIM_TEXT[lang] || _STATE_ANIM_TEXT.zh)[key];
}

// Floating state-change cue: fades + scales in, drifts up, removes itself.
function showStateChangeAnim(transition) {
  let key = transition?.to;
  // Graduating to 'review' but below learned_interval isn't "learned" yet —
  // show the learning cue instead of the "learned" one.
  if (key === 'review' && transition?.learned === false) key = 'learning';
  const info = _STATE_ANIM[key];
  if (!info) return;
  const el = document.createElement('div');
  el.className = 'state-anim';
  el.textContent = _stateAnimText(key, currentCardLang());
  el.style.color = info.color;
  // Fixed overlays use viewport coordinates; center on the sentence panel
  // rather than the window, which also includes the navigation sidebar.
  const panel = document.getElementById('review-card');
  const rect = panel?.getBoundingClientRect();
  if (rect?.width > 0) el.style.left = `${rect.left + rect.width / 2}px`;
  document.body.appendChild(el);
  el.addEventListener('animationend', () => el.remove(), { once: true });
  // Safety net in case animationend never fires (e.g. reduced-motion)
  setTimeout(() => el.remove(), 2000);
}
const _CGRAPH_LABEL = { new: 'New', learning: 'Learning', review: 'Learnt', relearn: 'Relearn' };
const _CGRAPH_RATING = { 1: 'Again', 2: 'Hard', 3: 'Good', 4: 'Easy' };

// Review-view tile: interval graph stacked above the calendar
function _renderCardTile() {
  const g = document.getElementById('card-graph');
  if (g) {
    const cards = _ctlData?.cards || [];
    const card = cards.find(k => k.category === _ctlCategory) || cards[0];
    g.innerHTML = _cardGraphHtml(card);
  }
  // Scroll the calendar's own container (not the outer panel) so the graph
  // above it stays visible instead of being pushed out of view.
  const fadeRow = document.getElementById('cal-fade-row');
  if (fadeRow) fadeRow.innerHTML = _calFadeSliderHtml();
  _calTimeline = _ctlData;
  _calFocusCat = _ctlCategory;
  if (_calData) _renderCal('cal-timeline', 'card-calendar');
}

// Format a scheduled interval (in days) for tooltips: sub-day → min/h, else days.
function _fmtIval(days) {
  if (days >= 1) return `${Math.round(days)}d`;
  const mins = Math.round(days * 1440);
  if (mins < 60) return `${mins}m`;
  return `${Math.round(mins / 60)}h`;
}

// Shared SVG renderer: x = time, y = interval (days), colored by card state
function _cardGraphHtml(card) {
  const pts = (card?.points || []).slice();
  if (card?.scheduled) pts.push({ ...card.scheduled, scheduled: true });
  if (!pts.length) return '<div class="cgraph-empty">No reviews yet.</div>';

  const W = 340, H = 150, PT = 8, PB = 6, PL = 6, PR = 8;
  const t = s => new Date(s.replace(' ', 'T')).getTime();
  const t0 = t(pts[0].at);
  let t1 = t(pts[pts.length - 1].at);
  if (t1 <= t0) t1 = t0 + 86400000;
  let ymax = Math.max(1, ...pts.map(p => p.gap));
  ymax = ymax <= 5 ? Math.ceil(ymax) : ymax <= 30 ? Math.ceil(ymax / 5) * 5 : Math.ceil(ymax / 10) * 10;

  const x = p => PL + (t(p.at) - t0) / (t1 - t0) * (W - PL - PR);
  const y = p => PT + (1 - p.gap / ymax) * (H - PT - PB);

  let svg = [0.5, 1].map(f => {
    const gy = (PT + (1 - f) * (H - PT - PB)).toFixed(1);
    return `<line x1="${PL}" y1="${gy}" x2="${W - PR}" y2="${gy}" stroke="var(--border)" stroke-width="0.6"/>`;
  }).join('');
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1], b = pts[i];
    const color = _CGRAPH_COLOR[b.state] || 'var(--muted)';
    svg += `<line x1="${x(a).toFixed(1)}" y1="${y(a).toFixed(1)}" x2="${x(b).toFixed(1)}" y2="${y(b).toFixed(1)}"
              stroke="${color}" stroke-width="2.8" stroke-linecap="round"${b.scheduled ? ' stroke-dasharray="5 4"' : ''}/>`;
  }
  // Small tick under every data point so the x-axis marks the days with data
  const baseY = (H - PB).toFixed(1);
  svg += pts.map(p =>
    `<line x1="${x(p).toFixed(1)}" y1="${baseY}" x2="${x(p).toFixed(1)}" y2="${(H - PB + 3).toFixed(1)}"
           stroke="var(--muted)" stroke-width="0.8" opacity="0.7"/>`).join('');
  svg += pts.map(p => {
    const color = _CGRAPH_COLOR[p.state] || 'var(--muted)';
    const day = p.at.slice(0, 10);
    const tip = p.scheduled
      ? `${day} · due · interval ${_fmtIval(p.gap)}`
      : `${day} · interval ${_fmtIval(p.gap)} · ${_CGRAPH_RATING[p.rating] || ''} · ${_CGRAPH_LABEL[p.state] || p.state}`;
    return `<circle cx="${x(p).toFixed(1)}" cy="${y(p).toFixed(1)}" r="4"
              fill="${p.scheduled ? 'var(--card)' : color}" stroke="${color}" stroke-width="2.2"><title>${tip}</title></circle>`;
  }).join('');

  const legend = Object.keys(_CGRAPH_LABEL).map(k =>
    `<span class="evo-leg"><span class="hcal-leg-sw" style="background:${_CGRAPH_COLOR[k]}"></span>${_CGRAPH_LABEL[k]}</span>`).join('');
  const fmtD = s => { const [m, d] = s.slice(5, 10).split('-'); return `${+m}/${+d}`; };

  // Label each data point's date along the x-axis, thinning so labels never
  // overlap (keep one only if far enough from the last kept), always keeping
  // the first and last point.
  const MIN_GAP = 30;  // viewBox units between adjacent labels
  const keep = [];
  let lastX = -Infinity;
  for (const p of pts) {
    const px = x(p);
    if (px - lastX >= MIN_GAP) { keep.push({ p, px }); lastX = px; }
  }
  const lastPt = pts[pts.length - 1];
  if (!keep.length || keep[keep.length - 1].p !== lastPt) {
    const lpx = x(lastPt);
    if (keep.length && lpx - keep[keep.length - 1].px < MIN_GAP) keep.pop();
    keep.push({ p: lastPt, px: lpx });
  }
  const xlabels = keep.map(({ p, px }) => {
    const pct = Math.min(97.5, Math.max(2.5, px / W * 100));  // clamp so edge labels aren't clipped
    return `<span class="cgraph-xlabel" style="left:${pct.toFixed(2)}%">${fmtD(p.at)}</span>`;
  }).join('');

  return `
    <div class="cgraph-wrap">
      <span class="cgraph-ymax">${ymax}d</span>
      <svg class="cgraph-svg" viewBox="0 0 ${W} ${H}">${svg}</svg>
      <div class="cgraph-xaxis">${xlabels}</div>
      <div class="cgraph-legend">${legend}<span class="evo-leg">╌╌ scheduled</span></div>
    </div>`;
}

// ── Session summary graph (issue #337) ───────────────────────────────────────
// Overlays every reviewed card's interval timeline. Hover a line → its word;
// click → open that card's browse (word detail).

// Distinct line colours, cycled per card. Chosen to stay separable for Daniel's
// red-green CB (no red/green pairs adjacent; spans blue↔orange↔purple).
const _SUMMARY_PALETTE = [
  '#0072B2', '#E69F00', '#CC79A7', '#56B4E9',
  '#9467bd', '#8c564b', '#117733', '#882255',
];

async function openSessionSummary() {
  const ids = [...new Set(_sessionReviewedIds)];
  const body = document.getElementById('session-summary-body');
  document.getElementById('session-summary-overlay').style.display = 'block';
  document.getElementById('session-summary-modal').style.display = 'block';
  if (!ids.length) {
    body.innerHTML = '<div class="cgraph-empty">No cards reviewed yet this session.</div>';
    return;
  }
  body.innerHTML = '<div class="cgraph-empty">Loading…</div>';
  try {
    const data = await api('POST', '/api/session-timelines', { ids });
    body.innerHTML = _sessionSummaryHtml(data.cards || []);
  } catch (e) {
    body.innerHTML = `<div class="cgraph-empty">Failed to load: ${e.message}</div>`;
  }
}

function closeSessionSummary() {
  document.getElementById('session-summary-overlay').style.display = 'none';
  document.getElementById('session-summary-modal').style.display = 'none';
}

function sumLineClick(wordId) {
  closeSessionSummary();
  openWordDetail(wordId);
}

function _sessionSummaryHtml(cards) {
  // Keep only cards that actually have a line to draw
  const drawn = cards.filter(c => (c.points || []).length);
  if (!drawn.length) return '<div class="cgraph-empty">No interval history yet for these cards.</div>';

  const W = 600, H = 340, PT = 14, PB = 20, PL = 30, PR = 14;
  const t = s => new Date(s.replace(' ', 'T')).getTime();

  // Each card's full point list (reviews + the scheduled due point)
  const series = drawn.map(c => {
    const pts = (c.points || []).slice();
    if (c.scheduled) pts.push({ ...c.scheduled, scheduled: true });
    return { card: c, pts };
  });

  const allPts = series.flatMap(s => s.pts);
  let t0 = Math.min(...allPts.map(p => t(p.at)));
  let t1 = Math.max(...allPts.map(p => t(p.at)));
  if (t1 <= t0) t1 = t0 + 86400000;
  const ymax = Math.max(1, ...allPts.map(p => p.gap));

  const x = p => PL + (t(p.at) - t0) / (t1 - t0) * (W - PL - PR);
  // sqrt scale on y so short and long intervals are both legible
  const y = p => PT + (1 - Math.sqrt(p.gap) / Math.sqrt(ymax)) * (H - PT - PB);

  // Horizontal gridlines + interval labels at a few sqrt-spaced levels
  let svg = '';
  const yTicks = [0, ymax * 0.25, ymax * 0.5, ymax].map(v => Math.round(v));
  for (const v of [...new Set(yTicks)]) {
    const gy = (PT + (1 - Math.sqrt(v) / Math.sqrt(ymax)) * (H - PT - PB)).toFixed(1);
    svg += `<line x1="${PL}" y1="${gy}" x2="${W - PR}" y2="${gy}" stroke="var(--border)" stroke-width="0.6"/>`;
    svg += `<text x="${PL - 4}" y="${(+gy + 3).toFixed(1)}" text-anchor="end" font-size="9" fill="var(--muted)">${v}d</text>`;
  }

  // One group per card: polyline (+dashed scheduled tail), hover shows the word
  series.forEach((s, i) => {
    const color = _SUMMARY_PALETTE[i % _SUMMARY_PALETTE.length];
    const real = s.card.points.map(p => `${x(p).toFixed(1)},${y(p).toFixed(1)}`).join(' ');
    let body = `<polyline points="${real}" fill="none" stroke="${color}"/>`;
    if (s.card.scheduled && s.card.points.length) {
      const a = s.card.points[s.card.points.length - 1], b = s.card.scheduled;
      body += `<line x1="${x(a).toFixed(1)}" y1="${y(a).toFixed(1)}" x2="${x(b).toFixed(1)}" y2="${y(b).toFixed(1)}"
                 stroke="${color}" stroke-dasharray="4 3"/>`;
    }
    body += s.pts.map(p => `<circle cx="${x(p).toFixed(1)}" cy="${y(p).toFixed(1)}" r="2.5" fill="${color}"/>`).join('');
    const label = `${s.card.word_zh}${s.card.pinyin ? ' ' + s.card.pinyin : ''} · ${_CGRAPH_LABEL[s.card.state] || s.card.state}`;
    svg += `<g class="sum-card" onclick="sumLineClick(${s.card.word_id})"><title>${label}</title>${body}</g>`;
  });

  const fmtD = s => { const [m, d] = s.slice(5, 10).split('-'); return `${+m}/${+d}`; };
  const d0 = new Date(t0), d1 = new Date(t1);
  const iso = dt => dt.toISOString().slice(0, 10);

  return `
    <div class="session-summary-info">${drawn.length} cards · y = scheduled interval (days) · hover a line to see the word, click to open it</div>
    <div class="cgraph-wrap">
      <svg class="session-summary-svg" viewBox="0 0 ${W} ${H}">${svg}</svg>
      <div class="hcal-graph-axis"><span>${fmtD(iso(d0))}</span><span>${fmtD(iso(d1))}</span></div>
    </div>`;
}

// ── Word-detail tile (browse) ────────────────────────────────────────────────
let _wdTlData  = null;
let _wdCalData = null;
let _wdCat     = null;

function _wdLoadCardTile(cards) {
  const el = document.getElementById('wd-card-tile-section');
  if (!el) return;
  _wdTlData = null;
  _wdCalData = null;
  const withId = (cards || []).filter(c => c.id);
  if (!withId.length) { el.innerHTML = ''; return; }
  _wdCat = withId[0].category;
  el.innerHTML = '<div class="hcal-loading">Loading schedule…</div>';
  Promise.all([
    api('GET', `/api/cards/${withId[0].id}/timeline`),
    api('GET', `/api/cards/${withId[0].id}/calendar`),
  ]).then(([tl, cal]) => {
    _wdTlData = tl;
    _wdCalData = cal;
    const withPts = (tl?.cards || []).find(c => c.points.length);
    if (withPts) _wdCat = withPts.category;
    _wdRenderCardTile();
  }).catch(() => { el.innerHTML = ''; });
}

function wdSetTileCat(cat) { _wdCat = cat; _wdRenderCardTile(); }

function _wdRenderCardTile() {
  const el = document.getElementById('wd-card-tile-section');
  if (!el || !_wdTlData) return;
  const catBtns = (_wdTlData.cards || []).map(c =>
    `<button class="hcal-seg-btn ${c.category === _wdCat ? 'active' : ''}"
             onclick="wdSetTileCat('${c.category}')">${_CAT_LETTER[c.category] || c.category}</button>`).join('');
  const cards = _wdTlData.cards || [];
  const card = cards.find(c => c.category === _wdCat) || cards[0];
  el.innerHTML = `
    <div class="section-label">Schedule</div>
    <div class="wd-card-tile">
      <div class="card-tile-head">
        <div class="hcal-seg">${catBtns}</div>
        ${_calFadeSliderHtml()}
      </div>
      <div id="wd-tile-graph">${_cardGraphHtml(card)}</div>
      <div class="card-calendar wd-cal-scroll" id="wd-cal-scroll"><div id="wd-cal-timeline"></div></div>
    </div>`;
  if (_wdCalData) {
    const saved = _calData, savedCat = _calCategory, savedTl = _calTimeline, savedFocus = _calFocusCat;
    _calData = _wdCalData;
    _calCategory = null;
    _calTimeline = _wdTlData;
    _calFocusCat = _wdCat;
    _renderCal('wd-cal-timeline', 'wd-cal-scroll');
    _calData = saved;
    _calCategory = savedCat;
    _calTimeline = savedTl;
    _calFocusCat = savedFocus;
  }
}

// ── Card timer ──────────────────────────────────────────────────────────────
function _startTimer() {
  _stopTimer();
  _timerStart = Date.now();
  const el = document.getElementById('card-timer');
  el.classList.remove('card-timer-capped');
  el.textContent = '0s';
  el.style.display = 'block';
  _timerInterval = setInterval(() => {
    const ms = Date.now() - _timerStart;
    if (ms >= _TIMER_CAP_MS) {
      // Freeze at the cap — the time past 40s won't count toward the average.
      el.textContent = '40s';
      el.classList.add('card-timer-capped');
      clearInterval(_timerInterval); _timerInterval = null;
      return;
    }
    const s = Math.floor(ms / 1000);
    el.textContent = s < 60 ? `${s}s` : `${Math.floor(s / 60)}m${s % 60}s`;
  }, 1000);
}
function _stopTimer() {
  if (_timerInterval) { clearInterval(_timerInterval); _timerInterval = null; }
  document.getElementById('card-timer').style.display = 'none';
}
function _updateAvgTimeBadge() {
  const el = document.getElementById('avg-time-badge');
  if (_sessionRatedCount === 0) { el.style.display = 'none'; return; }
  const avgS = Math.round(_sessionTotalMs / _sessionRatedCount / 1000);
  const label = avgS < 60 ? `${avgS}s` : `${Math.floor(avgS / 60)}m${avgS % 60}s`;
  el.textContent = `avg ${label}/card`;
  el.style.display = 'inline';
}

// ── Story info row (Sentence x/y · Topic) ───────────────────────────────────
function _updateStoryInfoRow() {
  const row = document.getElementById('story-info-row');
  if (sentence && story?.sentences?.length) {
    const pos = `Sentence ${sentence.position + 1} / ${story.sentences.length}`;
    // paste / kahneman / …: show the mode name + story date to the
    // right of the counter (issue #452). Plain stories keep the topic.
    // Historical stories from removed modes (podcast / knowledge / contextsummary)
    // keep a plain label so old stories still display (#1748).
    const modeName = { kahneman: 'Kahneman', news: 'News', briefing: 'News flow', contextsummary: 'Kontextsummary', paste: 'Paste', podcast: 'Podcast', knowledge: 'Knowledge', book: 'Book' }[_activeStoryMode()];
    const parts = [pos];
    if (modeName) {
      const date = String(story.date || story.generated_at || '').slice(0, 10);
      parts.push(date ? `${modeName} · ${date}` : modeName);
    } else if (story.topic) {
      parts.push(story.topic);
    }
    row.innerHTML = `<span class="story-info-label">${parts.join('  ·  ')}</span><button class="story-regen-btn" onclick="event.stopPropagation();regenerateStory()" title="Regenerate story">↺</button>`;
    row.style.display = 'flex';
  } else {
    row.style.display = 'none';
  }
}

// ── Prompt modal ────────────────────────────────────────────────────────────
let _promptResolve = null;
function showPrompt(title, defaultValue = '') {
  return new Promise(resolve => {
    _promptResolve = resolve;
    document.getElementById('prompt-modal-title').textContent = title;
    const input = document.getElementById('prompt-modal-input');
    input.value = defaultValue;
    document.getElementById('prompt-modal-overlay').style.display = '';
    document.getElementById('prompt-modal').style.display = '';
    setTimeout(() => { input.focus(); input.select(); }, 50);
  });
}
function confirmPromptModal() {
  const input = document.getElementById('prompt-modal-input');
  const val = input.style.display === 'none' ? true : input.value;
  const resolve = _promptResolve;
  _resetPromptModal();
  closePromptModal();
  if (resolve) resolve(val);
}
function cancelPromptModal() {
  const resolve = _promptResolve;
  _resetPromptModal();
  closePromptModal();
  if (resolve) resolve(null);
}
function _resetPromptModal() {
  const input = document.getElementById('prompt-modal-input');
  input.style.display = '';
  const btn = document.getElementById('prompt-modal-confirm-btn');
  btn.textContent = 'OK';
  btn.style.color = 'var(--primary)';
  btn.style.borderColor = 'var(--primary)';
}
function closePromptModal() {
  document.getElementById('prompt-modal-overlay').style.display = 'none';
  document.getElementById('prompt-modal').style.display = 'none';
  _promptResolve = null;
}
// confirmLabel/color (#1054) default to the destructive red "Delete" every
// existing caller relies on — overridden only by callers confirming a
// non-destructive action (e.g. "start a long download?") where a red
// "Delete" button would say the wrong thing.
function showConfirm(message, confirmLabel = 'Delete', color = '#e53e3e') {
  return new Promise(resolve => {
    _promptResolve = resolve;
    document.getElementById('prompt-modal-title').textContent = message;
    document.getElementById('prompt-modal-input').style.display = 'none';
    document.getElementById('prompt-modal-confirm-btn').textContent = confirmLabel;
    document.getElementById('prompt-modal-confirm-btn').style.color = color;
    document.getElementById('prompt-modal-confirm-btn').style.borderColor = color;
    document.getElementById('prompt-modal-overlay').style.display = '';
    document.getElementById('prompt-modal').style.display = '';
  });
}

// ── API helper ─────────────────────────────────────────────────────────────
// api() and addWordViaAi() live in shared.js — the standalone /add page (#668)
// needs both without loading this file.

// ── View switcher ──────────────────────────────────────────────────────────
function _triggerClapAnimation() {
  const emojis = ['👏', '👏', '👏', '⭐', '✨', '🌟'];
  const count = 18;
  for (let i = 0; i < count; i++) {
    setTimeout(() => {
      const el = document.createElement('span');
      el.className = 'clap-particle';
      el.textContent = emojis[Math.floor(Math.random() * emojis.length)];
      const x = 5 + Math.random() * 90;
      const rise = 55 + Math.random() * 35;
      const dur = 1.4 + Math.random() * 0.8;
      const tilt = (Math.random() - 0.5) * 30;
      el.style.cssText = `left:${x}vw;--rise:-${rise}vh;--dur:${dur}s;--tilt:${tilt}deg`;
      document.body.appendChild(el);
      el.addEventListener('animationend', () => el.remove());
    }, i * 80);
  }
}

// Last counts payload seen from the review API — the only thing that knows how
// many Again cards are still pending when the queue runs dry (#844).
let _lastCounts = null;

// m <= 0 → "不到 1 分钟"，否则 "约 N 分钟"（#1182）。
function _fmtSoonMinutes(m) {
  return m <= 0 ? '不到 1 分钟' : `约 ${m} 分钟`;
}

function _renderDoneHint() {
  const el = document.getElementById('done-soon-hint');
  if (!el) return;
  const n = _lastCounts?.learning_soon || 0;
  el.style.display = n > 0 ? '' : 'none';
  if (n <= 0) {
    el.textContent = '';
    return;
  }
  const first = _lastCounts?.learning_soon_first_min;
  const last = _lastCounts?.learning_soon_last_min;
  // 旧服务端或字段缺失时退回原句，不猜时间。
  if (typeof first !== 'number' || typeof last !== 'number') {
    el.textContent = `还有 ${n} 张卡在学习步骤里，稍后会回来。`;
    return;
  }
  el.textContent = (n === 1 || first === last)
    ? `还有 ${n} 张卡在学习步骤里，${_fmtSoonMinutes(first)}后回来。`
    : `还有 ${n} 张卡在学习步骤里，第一张${_fmtSoonMinutes(first)}后回来，最后一张${_fmtSoonMinutes(last)}后。`;
}

function showView(name) {
  // #1077: the word-detail popup floats the real #view-word-detail element, so
  // any navigation out of it (a hanzi chip, a related word) would hide the
  // popup's own body and leave the overlay stranded on screen. Closing first
  // also puts that element's display back under this function's control.
  if (document.body.classList.contains('wd-popup')) closeWordDetailPopup();
  _currentView = name;
  document.body.dataset.view = name;  // CSS hooks per view (mobile.css)
  // T61: leaving review for anything but the loading screen ends the resumable session.
  if (name !== 'review' && name !== 'loading' && typeof _clearReviewPointer === 'function') _clearReviewPointer();
  if (name === 'decks') _multiLangSession = false;  // the 🌐 session ends back home (#1378)
  if (name !== 'loading') _loadingContextToken = null;
  // #1137: the calendar/evolution tooltip is a direct child of <body>, so it
  // survives every view switch on its own. Clear it on any navigation.
  hcalHideTip();
  if (name === 'done') _renderDoneHint();
  if (name === 'done' && _sessionReviewedCount > 0) _triggerClapAnimation();
  // #929: the source buttons belong to one story generation. Leaving the
  // loading screen ends that run, so they must not survive into the next
  // unrelated setLoading().
  if (name !== 'loading') _storyLoadingSources = [];
  ['loading', 'decks', 'review', 'done', 'browse', 'word-detail', 'hanzi-detail', 'stats', 'settings', 'archive', 'ask'].forEach(v => {
    document.getElementById(`view-${v}`).style.display = 'none';
  });
  document.getElementById(`view-${name}`).style.display =
    (name === 'browse' || name === 'ask') ? 'flex' : 'block';
  document.querySelector('main').classList.toggle('browse-open', name === 'browse');
  document.querySelector('main').classList.toggle('review-open', name === 'review');
  const countsRow = document.getElementById('counts-row');
  if (countsRow) countsRow.style.display = name === 'review' ? 'flex' : 'none';
  _renderHeaderLangTabs();
  _updateBackBtn();
  document.getElementById('header-title').textContent =
    name === 'review'       ? deckName :
    name === 'browse'       ? 'Browse' :
    name === 'word-detail'  ? 'Word Detail' :
    name === 'hanzi-detail' ? 'Hanzi Detail' :
    name === 'stats'        ? 'Stats' :
    name === 'settings'     ? 'Settings' :
    name === 'ask'          ? 'Ask' :
    name === 'archive'      ? 'Archive' : 'biangbiangmian3000';
  if (name === 'decks') quickMode = false;
  // #1055 replaced the header ＋ with the search box, which needs no per-view
  // handling: it shows in every view, offline included — searching the local
  // vocabulary is exactly what still works without a network. The two AI rows
  // inside its panel are the part that goes away offline, and
  // _renderHeaderSearchPanel handles that itself.
  // #1785: the header ↺ (regenerate story) is gone — Undo sits there now, shown only in review.
  const undoBtn = document.getElementById('undo-btn');
  if (undoBtn) undoBtn.style.display = name === 'review' ? '' : 'none';
  // Offline mode hides the regenerate affordance — it can only fail (#612).
  if (name === 'review') {
    const regenBtn = document.querySelector('.regen-btn');
    if (regenBtn) regenBtn.style.display = (unfinishedMode || quickMode || _offlineMode) ? 'none' : '';
  }
  // Mobile shell (T60): active tab, tab bar visibility.
  if (typeof shellOnViewChange === 'function') shellOnViewChange(name);
}

// Show the loading view. Pass useProgress=true for story/audio generation to show the progress bar.
function setLoading(msg, useProgress = false, contextToken = null) {
  _loadingContextToken = contextToken;
  document.getElementById('loading-msg').textContent = msg || 'Loading…';
  const wrap = document.getElementById('loading-progress-wrap');
  const bar  = document.getElementById('loading-progress-bar');
  const sub  = document.getElementById('loading-sub');
  const spinner = document.getElementById('loading-spinner');
  if (useProgress) {
    wrap.style.display = 'block';
    bar.style.width = '0%';
    bar.className = '';
  } else {
    wrap.style.display = 'none';
  }
  if (sub) { sub.textContent = ''; sub.className = ''; }
  const arts = document.getElementById('loading-articles');
  if (arts) { arts.innerHTML = ''; arts.style.display = 'none'; }
  if (spinner) spinner.style.visibility = '';
  _loadingStepsHide();
  _renderLoadingSources();
  showView('loading');
}

// ── Step list on the story loading screen (#1759) ───────────────────────────
// What happens while you wait, one row per stage with a live counter:
// cards gathered → AI writes sentences (12/40) → translating → audio. Driven by
// the story progress poll and the audio preload; hidden for every other
// loading screen (setLoading resets it).
const _LOADING_STEP_LABELS = {
  cards: 'Gathering cards',
  write: 'AI writes sentences',
  translate: 'Translating',
  audio: 'Preparing audio',
};
let _loadingStepsTimer = null;
let _loadingStepsStart = 0;

function _loadingStepsInit(keys) {
  const list = document.getElementById('loading-steps');
  if (!list) return;
  list.innerHTML = '';
  for (const key of keys) {
    const li = document.createElement('li');
    li.dataset.step = key;
    li.className = 'todo';
    const icon = document.createElement('span');
    icon.className = 'ls-icon';
    const label = document.createElement('span');
    label.className = 'ls-label';
    label.textContent = _LOADING_STEP_LABELS[key] || key;
    const detail = document.createElement('span');
    detail.className = 'ls-detail';
    li.append(icon, label, detail);
    list.appendChild(li);
  }
  list.style.display = keys.length ? '' : 'none';
  // Compact layout: the active row has its own spinner, and on a phone the
  // Cancel / background buttons must stay above the search bar.
  document.getElementById('view-loading')?.classList.toggle('with-steps', keys.length > 0);
  _loadingStepsStart = Date.now();
  const el = document.getElementById('loading-elapsed');
  if (el) { el.textContent = '0:00'; el.style.display = ''; }
  clearInterval(_loadingStepsTimer);
  _loadingStepsTimer = setInterval(() => {
    const view = document.getElementById('view-loading');
    if (!el || !view || view.offsetParent === null) {
      clearInterval(_loadingStepsTimer); _loadingStepsTimer = null; return;
    }
    const sec = Math.floor((Date.now() - _loadingStepsStart) / 1000);
    el.textContent = `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
  }, 1000);
}

// state: 'todo' | 'active' | 'done' | 'warn'. Earlier steps are marked done
// when a later one becomes active, so a missed poll never leaves a stale row.
function _loadingStepSet(key, state, detail) {
  const list = document.getElementById('loading-steps');
  if (!list || list.style.display === 'none') return;
  const rows = [...list.children];
  const idx = rows.findIndex(li => li.dataset.step === key);
  if (idx < 0) return;
  if (state === 'active' || state === 'done') {
    for (const li of rows.slice(0, idx)) if (li.className !== 'done') li.className = 'done';
  }
  const li = rows[idx];
  li.className = state;
  if (detail !== undefined) li.querySelector('.ls-detail').textContent = detail || '';
}

function _loadingStepsHide() {
  const list = document.getElementById('loading-steps');
  if (list) { list.innerHTML = ''; list.style.display = 'none'; }
  document.getElementById('view-loading')?.classList.remove('with-steps');
  const el = document.getElementById('loading-elapsed');
  if (el) el.style.display = 'none';
  clearInterval(_loadingStepsTimer); _loadingStepsTimer = null;
}

// Story progress phases → step rows. Unknown phases (news, kahneman…) only
// keep the AI row active; their text still shows in the sub line and the log.
function _loadingStepsFromProgress(p) {
  if (!p) return;
  if (p.phase === 'writing') {
    const total = p.sentences_total || 0;
    _loadingStepSet('write', 'active', total ? `${p.sentences_done || 0} / ${total}` : '');
  } else if (p.phase === 'warning') {
    _loadingStepSet('write', 'warn', 'retrying');
  } else if (p.phase === 'translating') {
    const m = /(\d+)\/(\d+)/.exec(p.msg || '');
    _loadingStepSet('translate', 'active', m ? `${m[1]} / ${m[2]}` : '');
  } else if (p.phase === 'ai_done') {
    _loadingStepSet('translate', 'done', '');
  } else if (p.phase && p.phase !== 'idle') {
    _loadingStepSet('write', 'active', 'waiting for AI');
  }
}

// ── Source buttons on the story loading screen (#929) ───────────────────────
// A Kahneman run shows one button per chapter it generates from; the generation
// takes minutes, so the chapter can be read while waiting.
//
// Set once in confirmStorySetup() (and restored from the resume context when a
// background story is re-opened); every _doStartReview*/regenerate variant goes
// through there, so there is no per-flow plumbing. [{id, title, kind}].
// Sources of removed kinds (podcast/video/article/newsletter, #1748) are not
// rendered: they have no screen to open any more.
let _storyLoadingSources = [];

function _renderLoadingSources() {
  const el = document.getElementById('loading-sources');
  if (!el) return;
  el.innerHTML = '';
  const shown = _storyLoadingSources.filter(src => src && src.kind === 'kahneman');
  if (!shown.length) { el.style.display = 'none'; return; }
  const label = document.createElement('div');
  label.className = 'loading-sources-label';
  label.textContent = 'Material — tap to read it while you wait:';
  el.appendChild(label);
  for (const src of shown) {
    const btn = document.createElement('button');
    btn.className = 'loading-source-btn';
    // textContent, never innerHTML
    btn.textContent = `\u{1F4A1} ${src.title || '(untitled)'}`;
    btn.title = src.title || '';
    // Kahneman chapters (#980) open the chapter modal that the concept box
    // opens during review; closing it lands back on this loading screen.
    btn.onclick = () => openKahnemanExamples(src.id, src.title);
    el.appendChild(btn);
  }
  el.style.display = 'block';
}

// Update progress bar and status text during a multi-step loading operation.
// percent: 0–100; msg: main heading (optional); sub: detail line (optional)
function setLoadingStep(percent, msg, sub) {
  const bar   = document.getElementById('loading-progress-bar');
  const msgEl = document.getElementById('loading-msg');
  const subEl = document.getElementById('loading-sub');
  if (bar)   { bar.style.width = percent + '%'; bar.className = ''; }
  if (msgEl && msg) msgEl.textContent = msg;
  if (subEl) { subEl.textContent = sub || ''; subEl.className = ''; }
}

// Slowly advance the progress bar from `from` → `to` percent over `durationMs`.
// Returns a cancel function. Does NOT set the bar above `to`.
let _fakeProgressTimer = null;
function _startFakeProgress(from, to, durationMs) {
  _stopFakeProgress();
  const steps = Math.ceil(durationMs / 250);
  const inc   = (to - from) / steps;
  let current = from;
  _fakeProgressTimer = setInterval(() => {
    current = Math.min(current + inc, to);
    const bar = document.getElementById('loading-progress-bar');
    if (bar && parseFloat(bar.style.width) < current) bar.style.width = current + '%';
  }, 250);
}
function _stopFakeProgress() {
  if (_fakeProgressTimer) { clearInterval(_fakeProgressTimer); _fakeProgressTimer = null; }
}

// Poll /api/story-progress/{deckId}/{cat} and update the loading sub-text + progress bar.
// Handles warning phase (retry): resets bar to 5% and restarts fake progress.
let _storyProgressPoll = null;
function _startStoryProgressPoll(deckId, cat) {
  _stopStoryProgressPoll();
  _storyProgressPoll = setInterval(async () => {
    try {
      const p = await fetch(`/api/story-progress/${deckId}/${cat}${_langQP('?')}`).then(r => r.json());
      if (!p || p.phase === 'idle') return;
      _loadingStepsFromProgress(p);
      const subEl = document.getElementById('loading-sub');
      const bar   = document.getElementById('loading-progress-bar');
      if (p.phase === 'writing' && bar && typeof p.percent === 'number') {
        // Real progress from the streamed AI answer (#1759) replaces the fake one.
        _stopFakeProgress();
        const cur = parseFloat(bar.style.width) || 0;
        if (p.percent > cur) bar.style.width = p.percent + '%';
        bar.className = '';
      }
      if (p.translate_warn) {
        if (subEl) { subEl.textContent = p.translate_warn; subEl.className = 'warn'; }
        return;
      }
      if (p.phase === 'warning') {
        _stopFakeProgress();
        if (bar) { bar.style.width = '5%'; bar.className = 'warn'; }
        _startFakeProgress(5, 50, 30000);
        if (subEl) { subEl.textContent = p.msg; subEl.className = 'warn'; }
      } else if (p.msg) {
        // Briefing pipeline (issue #407): append the overall word counter and drive the
        // bar with the backend's real percent (never move it backwards).
        let txt = p.msg;
        if (p.words_total) txt += ` · 生词 ${p.words_done ?? 0}/${p.words_total}`;
        if (subEl) { subEl.textContent = txt; subEl.className = ''; }
        if (bar && p.phase !== 'ai_done') bar.className = '';
        if (bar && p.words_total && typeof p.percent === 'number') {
          const cur = parseFloat(bar.style.width) || 0;
          if (p.percent > cur) bar.style.width = p.percent + '%';
        }
      }
      // Headlines currently being summarized (news flow) — plain textContent
      // per line, the titles come from external news sources.
      const artEl = document.getElementById('loading-articles');
      if (artEl) {
        const titles = Array.isArray(p.articles) ? p.articles : [];
        const key = titles.join('');
        if (artEl.dataset.key !== key) {
          artEl.dataset.key = key;
          artEl.innerHTML = '';
          for (const t of titles) {
            const line = document.createElement('div');
            line.textContent = `📰 ${t}`;
            artEl.appendChild(line);
          }
        }
        artEl.style.display = titles.length ? 'block' : 'none';
      }
      // Material buttons (#980): the backend reports the chapters/items this run
      // actually uses, which for kahneman's "none selected → random 5" is the
      // only place they exist. Compared by key so the buttons are not rebuilt
      // (and their click handlers dropped) every 400 ms.
      if (Array.isArray(p.sources) && p.sources.length) {
        const srcKey = p.sources.map(x => `${x.kind}:${x.id}`).join('|');
        const curKey = _storyLoadingSources.map(x => `${x.kind}:${x.id}`).join('|');
        if (srcKey !== curKey) { _storyLoadingSources = p.sources; _renderLoadingSources(); }
      }
      // Generation log (issue #642): cumulative backend lines, appended only
      // (re-rendering the whole list every 400ms would fight the scrollbar).
      // Auto-scrolls to the newest line unless the user scrolled up to read.
      const logEl = document.getElementById('loading-log');
      if (logEl) {
        const lines = Array.isArray(p.log) ? p.log : [];
        const shown = logEl.childElementCount;
        if (lines.length < shown) logEl.innerHTML = '';   // new run reset the log
        const atBottom = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 20;
        for (const line of lines.slice(logEl.childElementCount)) {
          const div = document.createElement('div');
          div.textContent = line;      // backend text, never HTML
          logEl.appendChild(div);
        }
        logEl.style.display = lines.length ? 'block' : 'none';
        if (atBottom) logEl.scrollTop = logEl.scrollHeight;
      }
    } catch (_) {}
  }, 400);
}
function _stopStoryProgressPoll() {
  if (_storyProgressPoll) { clearInterval(_storyProgressPoll); _storyProgressPoll = null; }
}

// Preload TTS for a session while polling per-sentence progress.
// deckId/cat → used to build the API URL and progress-poll key.
// onProgress(done, total) called whenever progress updates.
// startAfter (#1759): resolve as soon as that many sentences have audio; the
// server keeps generating the rest while the review already runs (a sentence
// that is not ready yet is generated on demand by /api/tts-file).
async function _preloadWithProgress(deckId, cat, onProgress, startAfter = 0) {
  let finished = false;
  const preloadDone = fetch(`/api/preload-session/${deckId}/${cat}${_langQP('?')}`, { method: 'POST' })
    .then(() => { finished = true; })
    .catch(() => { finished = true; });

  // Poll progress endpoint until preload completes
  while (!finished) {
    await new Promise(r => setTimeout(r, 350));
    if (finished) break;
    try {
      const p = await fetch(`/api/tts-progress/${deckId}/${cat}${_langQP('?')}`).then(r => r.json());
      if (p.total > 0) onProgress(p.done, p.total);
      if (startAfter > 0 && p.total > 0 && p.done >= Math.min(startAfter, p.total)) return;
      if (p.error) {
        const subEl = document.getElementById('loading-sub');
        if (subEl) { subEl.textContent = p.error; subEl.className = 'warn'; }
      }
    } catch (_) {}
  }
  await preloadDone;
}

function _showLoadingSuccess(msg) {
  const bar   = document.getElementById('loading-progress-bar');
  const msgEl = document.getElementById('loading-msg');
  const subEl = document.getElementById('loading-sub');
  const spinner = document.getElementById('loading-spinner');
  if (bar)    { bar.style.width = '100%'; bar.className = 'success'; }
  if (msgEl)  msgEl.textContent = msg || 'Done!';
  if (subEl)  { subEl.textContent = ''; subEl.className = ''; }
  if (spinner) spinner.style.visibility = 'hidden';
}

function _showLoadingError(headline, detail) {
  const bar   = document.getElementById('loading-progress-bar');
  const msgEl = document.getElementById('loading-msg');
  const subEl = document.getElementById('loading-sub');
  const spinner = document.getElementById('loading-spinner');
  if (bar)    { bar.className = 'error'; }
  if (msgEl)  msgEl.textContent = headline || 'Failed';
  if (subEl)  { subEl.textContent = detail || ''; subEl.className = detail ? 'error' : ''; }
  if (spinner) spinner.style.visibility = 'hidden';
}

function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }

function showError(msg) {
  const el = document.getElementById('error-banner');
  el.classList.remove('notice');
  el.textContent = msg;
  el.style.display = 'block';
  setTimeout(() => { el.style.display = 'none'; }, 6000);
}

// Non-alarming amber notice (reuses the error banner). Used e.g. when a story
// fails to generate and we silently fall back to words-only quick mode.
function showNotice(msg) {
  const el = document.getElementById('error-banner');
  el.classList.add('notice');
  el.textContent = msg;
  el.style.display = 'block';
  setTimeout(() => { el.style.display = 'none'; el.classList.remove('notice'); }, 6000);
}

// Persistent reminder that this instance can't reach the network, so an empty
// story or a silent sentence is expected rather than a bug (issue #612).
// Dismissal is per browser session only — a permanently hidden banner would
// leave Daniel wondering why regenerate is missing days later (#621).
// In LOCAL_MODE the banner comes and goes with the Wi-Fi, so it is re-rendered
// on every mode poll rather than built once (#625).
function _renderOfflineBanner() {
  const existing = document.getElementById('offline-banner');
  if (!_offlineMode || sessionStorage.getItem('offlineBannerDismissed')) {
    if (existing) existing.remove();
    return;
  }
  if (existing) return;
  const el = document.createElement('div');
  el.id = 'offline-banner';
  const text = document.createElement('span');
  text.textContent = _localMode
    ? '✈️ No network — stories and audio are read-only until the connection is back'
    : '✈️ Offline mode — stories and audio are read-only from the last sync';
  const close = document.createElement('button');
  close.id = 'offline-banner-close';
  close.type = 'button';
  close.title = 'Hide until next browser session';
  close.setAttribute('aria-label', 'Dismiss offline notice');
  close.textContent = '×';
  close.onclick = () => {
    sessionStorage.setItem('offlineBannerDismissed', '1');
    el.remove();
  };
  el.append(text, close);
  document.body.prepend(el);
}



// ── Background-task indicator (#821) ────────────────────────────────────────
// "Continue in background" on the story loading screen dropped Daniel on a deck
// list that looked completely idle while the AI call, the translations and the
// TTS preload kept running for another minute — and adding a word or processing
// a knowledge item is just as invisible. GET /api/tasks aggregates whatever the
// server is actually doing; this renders it in the header.

let _tasksTimer = null;
let _tasksPanelOpen = false;
let _tasksCount = 0;

// Poll fast while something runs (the detail text changes every few seconds),
// slowly while idle — every open tab runs this poll, so an idle install must
// not hammer the server.
const _TASKS_POLL_BUSY = 3000;
const _TASKS_POLL_IDLE = 15000;

function _startTasksPolling() {
  if (_tasksTimer) return;
  const tick = async () => {
    // Hidden tabs do not poll (#1664); visibilitychange refreshes on return.
    if (document.hidden) {
      _tasksTimer = setTimeout(tick, _TASKS_POLL_IDLE);
      return;
    }
    await _refreshTasks();
    _tasksTimer = setTimeout(tick,
      (_tasksCount > 0 || _tasksPanelOpen) ? _TASKS_POLL_BUSY : _TASKS_POLL_IDLE);
  };
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) _refreshTasks();
  });
  tick();
}

async function _refreshTasks() {
  // A failed poll must not clear the indicator: a dropped request is not
  // evidence that the work stopped. Keep showing the last known state.
  const r = await api('GET', '/api/tasks').catch(() => null);
  if (!r || !Array.isArray(r.tasks)) return;
  _tasksCount = r.tasks.length;
  _renderTasks(r.tasks);
}

function _renderTasks(tasks) {
  const wrap = document.getElementById('tasks-wrap');
  if (!wrap) return;
  if (tasks.length === 0) {
    wrap.style.display = 'none';
    _tasksPanelOpen = false;
    document.getElementById('tasks-panel').style.display = 'none';
    return;
  }
  wrap.style.display = '';
  document.getElementById('tasks-count').textContent = String(tasks.length);
  document.getElementById('tasks-btn').title =
    tasks.map(t => `${t.icon} ${t.label}`).join('\n');

  const list = document.getElementById('tasks-list');
  list.textContent = '';
  for (const t of tasks) {
    const row = document.createElement('div');
    row.className = 'task-row';

    const head = document.createElement('div');
    head.className = 'task-row-head';
    const label = document.createElement('span');
    label.className = 'task-row-label';
    label.textContent = t.label || '';  // #1777: no emoji icons
    head.appendChild(label);
    const age = _taskAge(t.started_at);
    if (age) {
      const ageEl = document.createElement('span');
      ageEl.className = 'task-row-age';
      ageEl.textContent = age;
      head.appendChild(ageEl);
    }
    // ✕ only where the server says a cancel actually does something (#877):
    // most task kinds have no interruption point, and a button that silently
    // does nothing is worse than none — he would stop trusting the panel.
    if (t.cancellable) {
      const cancel = document.createElement('button');
      cancel.className = 'task-cancel-btn';
      cancel.textContent = '✕';
      cancel.title = 'Cancel this task';
      cancel.onclick = (e) => { e.stopPropagation(); _cancelTask(t.id, cancel, row); };
      head.appendChild(cancel);
    }
    row.appendChild(head);

    if (t.detail) {
      const detail = document.createElement('div');
      detail.className = 'task-row-detail';
      detail.textContent = t.detail;
      row.appendChild(detail);
    }
    if (typeof t.percent === 'number') {
      const bar = document.createElement('div');
      bar.className = 'task-bar';
      const fill = document.createElement('div');
      fill.style.width = Math.max(0, Math.min(100, t.percent)) + '%';
      bar.appendChild(fill);
      row.appendChild(bar);
    }
    list.appendChild(row);
  }
}

async function _cancelTask(taskId, btn, row) {
  btn.disabled = true;
  row.classList.add('task-row-cancelling');
  try {
    await api('POST', '/api/tasks/cancel', { id: taskId });
    // The run clears itself on its next progress check; refresh so the row
    // disappears rather than sitting there greyed out until the next poll.
    await _refreshTasks();
  } catch (e) {
    // Re-enable: the task is still running, and pretending otherwise is exactly
    // what the server-side 400/404 is there to prevent.
    btn.disabled = false;
    row.classList.remove('task-row-cancelling');
    showError('Could not cancel: ' + e.message);
  }
}

// started_at is a server-side epoch in seconds; only the jobs that have no
// progress bar of their own carry it.
function _taskAge(startedAt) {
  if (!startedAt) return '';
  const secs = Math.max(0, Math.round(Date.now() / 1000 - startedAt));
  if (secs < 60) return `${secs}s`;
  return `${Math.floor(secs / 60)}m ${secs % 60}s`;
}

function toggleTasksPanel() {
  const panel = document.getElementById('tasks-panel');
  if (!panel) return;
  _tasksPanelOpen = !_tasksPanelOpen;
  panel.style.display = _tasksPanelOpen ? 'block' : 'none';
  if (_tasksPanelOpen) _refreshTasks();
}

document.addEventListener('click', (e) => {
  if (!_tasksPanelOpen) return;
  const wrap = document.getElementById('tasks-wrap');
  if (wrap && !wrap.contains(e.target)) toggleTasksPanel();
});


// ── Local mode + sync (#625) ────────────────────────────────────────────────
// The laptop instance is a full copy of the app that happens to lose its AI
// and TTS when the network goes away, so `offline` is a live value: poll it and
// re-apply the UI bits that depend on it.

async function _refreshMode() {
  const mode = await api('GET', '/api/mode').catch(() => null);
  if (!mode) return;
  const wasOffline = _offlineMode;
  _offlineMode = !!mode.offline;
  _localMode = !!mode.local;
  const syncBtn = document.getElementById('sync-btn');
  if (syncBtn) syncBtn.style.display = _localMode ? '' : 'none';
  _renderOfflineBanner();
  // The regenerate affordances are hidden while offline; re-run the logic that
  // owns them if the network state actually flipped.
  if (wasOffline !== _offlineMode) showView(_currentView);
}

function _startModePolling() {
  if (!_localMode || _modePollTimer) return;
  _modePollTimer = setInterval(_refreshMode, 60000);
}

function openSyncPopup() {
  document.getElementById('sync-modal-overlay').style.display = 'block';
  document.getElementById('sync-modal').style.display = 'block';
  if (!_syncPollTimer) _pollSyncProgress();   // pick up a run started earlier
}

function closeSyncPopup() {
  document.getElementById('sync-modal-overlay').style.display = 'none';
  document.getElementById('sync-modal').style.display = 'none';
}

async function startSync(mode = 'sync') {
  document.getElementById('sync-run-btn').disabled = true;
  document.getElementById('sync-force-btn').style.display = 'none';
  document.getElementById('sync-status').textContent = 'Starting…';
  try {
    await api('POST', `/api/sync/start?mode=${mode}`);
  } catch (e) {
    // 409 means a run is already going — just attach to it.
    document.getElementById('sync-status').textContent = String(e.message || e);
  }
  _pollSyncProgress();
}

// Escape hatch for a local database the server refuses to merge: no sync token
// (it never came from a pull) or a rotated one (already pushed). Downloading
// over it is the only way forward, so make the data loss explicit (#625).
async function forcePull() {
  const ok = await showConfirm(
    'Throw away this local database and download the server\'s copy?\n\n' +
    'Any reviews done here that were never synced will be lost.');
  if (ok) startSync('pull');
}

// Polls until the run finishes. The database was swapped underneath us, so a
// successful sync ends in a full reload rather than a partial refresh.
async function _pollSyncProgress() {
  clearTimeout(_syncPollTimer);
  const p = await api('GET', '/api/sync/progress').catch(() => null);
  if (!p) { _syncPollTimer = setTimeout(_pollSyncProgress, 2000); return; }

  const log = document.getElementById('sync-log');
  if (p.lines.length) {
    const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
    log.style.display = 'block';
    log.textContent = p.lines.join('\n');
    if (atBottom) log.scrollTop = log.scrollHeight;
  }
  const status = document.getElementById('sync-status');
  const btn = document.getElementById('sync-run-btn');

  if (p.running) {
    status.textContent = 'Syncing…';
    btn.disabled = true;
    _syncPollTimer = setTimeout(_pollSyncProgress, 1000);
    return;
  }
  _syncPollTimer = null;
  btn.disabled = false;
  if (p.ok === true) {
    status.textContent = '✅ Done — reloading…';
    setTimeout(() => location.reload(), 1200);
  } else if (p.ok === false) {
    status.textContent = `❌ ${p.error || 'Sync failed'}`;
    // A refused merge is the one failure the user can resolve from here.
    const refused = p.lines.some(l => l.includes('sync token'));
    document.getElementById('sync-force-btn').style.display = refused ? '' : 'none';
  } else {
    status.textContent = '';
  }
}
