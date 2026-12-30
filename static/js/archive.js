
// Archive screen (stories and sessions). Moved verbatim out of the former e-book
// reader file (#1748, T07), which has since been deleted (D13).
// ── Archive (#1023) ──────────────────────────────────────────────────────────
// The app produced two things it never let him read back: every story it wrote,
// and every session he sat through. Both are already in the database (stories /
// review_log) — this view is the reader. It is deliberately NOT part of Browse:
// Browse is the chest of words he owns, this is the record of what happened.
const _ARCHIVE_TABS = [
  { key: 'stories',  label: 'Stories'  },
  { key: 'sessions', label: 'Sessions' },
];
const _CAT_NAME = { listening: 'Listening', reading: 'Reading', creating: 'Creating', unified: 'Mixed' };
const _RATING_LABEL = { 1: 'Again', 2: 'Hard', 3: 'Good', 4: 'Easy' };

let _archiveState = { tab: 'stories', stories: null, sessions: null, storyId: null, openSession: null };

function _fmtDur(ms) {
  const s = Math.round((ms || 0) / 1000);
  if (s < 60) return `${s}s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)}h ${m % 60}m`;
}

function _fmtClock(ts) { return (ts || '').slice(11, 16); }
function _fmtDay(ts)   { return (ts || '').slice(0, 10); }
function _plural(n, word) { return `${n} ${word}${Number(n) === 1 ? '' : 's'}`; }

async function openArchive(tab = 'stories') {
  navPush(`archive:${tab}`);
  _archiveState.tab = tab;
  _archiveState.storyId = null;
  showView('archive');
  _renderArchive();
  // Each tab loads once per visit to this view; switching back is instant.
  try {
    if (tab === 'stories' && !_archiveState.stories) {
      const r = await api('GET', `/api/stories${_langQP('?')}`);
      _archiveState.stories = r.stories;
    } else if (tab === 'sessions' && !_archiveState.sessions) {
      const r = await api('GET', `/api/sessions${_langQP('?')}`);
      _archiveState.sessions = r.sessions;
    }
  } catch (e) {
    _archiveState.error = e.message;
  }
  if (_currentView === 'archive') _renderArchive();
}

function _archiveShell(body) {
  const tabs = _ARCHIVE_TABS.map(t =>
    `<button class="arch-tab${_archiveState.tab === t.key ? ' arch-tab-on' : ''}"
             onclick="openArchive('${t.key}')">${t.label}</button>`).join('');
  return `<div class="arch-head">
      <div class="arch-title"><h2>${uiText("Archive")}</h2></div>
      <div class="arch-tabs">${tabs}</div>
    </div>${body}`;
}

// Loading state with the same rows as the loaded list.
function _archiveSkeleton(tab) {
  const bar = w => `<span class="sk-line sk-w${w}"></span>`;
  const inner = tab === 'sessions'
    ? `<div class="ss-meta">${bar(60)}</div><div class="arch-bar">${bar(80)}</div>`
    : `<div class="arch-row-title">${bar(40)}</div><div class="ss-meta">${bar(60)}</div>`;
  const row = `<div class="bw-row arch-row sk-row"><div class="ss-main">${inner}</div></div>`;
  return `<div class="browse-section-label">${bar(20)}</div>` +
    `<div class="bw-list" aria-busy="true"><span class="shell-sr" role="status">${uiText("Loading…")}</span>${row.repeat(6)}</div>`;
}

function _renderArchive() {
  const box = document.getElementById('view-archive-content');
  if (!box) return;
  const paint = body => {
    box.innerHTML = _archiveShell(body);
    motionTabs(box.querySelector('.arch-tabs'), 'archive');
  };
  if (_archiveState.error) {
    paint(`<div class="browse-empty">Could not load: ${_escHtml(_archiveState.error)}</div>`);
    _archiveState.error = null;
    return;
  }
  if (_archiveState.storyId != null) {
    box.innerHTML = _archiveStoryHtml();
    const story = _archiveState.story;
    box.querySelectorAll('.arch-sent-zh').forEach((node, i) =>
      enableSentenceLookup(node, story.sentences[i].lang || story.lang || 'zh'));
    return;
  }
  const data = _archiveState.tab === 'stories' ? _archiveState.stories : _archiveState.sessions;
  if (!data) { paint(_archiveSkeleton(_archiveState.tab)); return; }
  paint(_archiveState.tab === 'stories' ? _archiveStoriesHtml(data) : _archiveSessionsHtml(data));
}

// ── Stories tab ──────────────────────────────────────────────────────────────
function _archiveStoriesHtml(stories) {
  if (!stories.length) return `<div class="browse-empty">${uiText("No stories generated yet.")}</div>`;
  let html = '', lastDay = null;
  for (const s of stories) {
    if (s.date !== lastDay) { html += `<div class="browse-section-label">${_escHtml(s.date)}</div>`; lastDay = s.date; }
    const cat = _CAT_NAME[s.category] || s.category;
    const meta = [
      s.topic ? cat : null,   // without a topic the category is already the title
      s.deck_name, _plural(s.sentence_count, 'sentence'), s.mode,
      s.model, _fmtClock(s.generated_at),
    ].filter(Boolean).map(x => `<span>${_escHtml(String(x))}</span>`).join('<span class="ss-dot">·</span>');
    html += `<div class="bw-row arch-row" data-row role="button" tabindex="0" onclick="openArchiveStory(${s.id})">
      <div class="ss-main">
        <div class="arch-row-title">${_escHtml(s.topic || cat)}</div>
        <div class="ss-meta">${meta}</div>
      </div>
    </div>`;
  }
  return `<div class="bw-list">${html}</div>`;
}

async function openArchiveStory(storyId) {
  navPush(`archive:story:${storyId}`);
  _archiveState.storyId = storyId;
  _archiveState.story = null;
  showView('archive');
  _renderArchive();
  try {
    _archiveState.story = await api('GET', `/api/stories/${storyId}`);
  } catch (e) {
    _archiveState.storyId = null;
    _archiveState.error = e.message;
  }
  if (_currentView === 'archive') _renderArchive();
}

function closeArchiveStory() {
  _archiveState.storyId = null;
  _archiveState.story = null;
  _renderArchive();
}

function _archiveStoryHtml() {
  const st = _archiveState.story;
  const back = `<button class="btn-secondary arch-back" onclick="closeArchiveStory()">${uiText("← Stories")}</button>`;
  if (!st) return `${back}<div class="browse-empty">${uiText("Loading…")}</div>`;
  const meta = [st.date, st.deck_name, st.category, st.mode, st.model, st.topic]
    .filter(Boolean).map(x => `<span>${_escHtml(String(x))}</span>`).join('<span class="ss-dot">·</span>');
  const prompt = st.has_prompt
    ? `<button class="ss-prompt-btn" onclick="showStoryPrompt(${st.id})">${uiText("Show prompt")}</button>`
    : `<button class="ss-prompt-btn" disabled title="${uiText("No prompt stored for this story")}">${uiText("Show prompt")}</button>`;
  const rows = (st.sentences || []).map(s => {
    const trans = s.sentence_de || s.sentence_fr || s.sentence_en || '';
    // The target words are what makes an archived story worth reading back:
    // each one opens its entry.
    const words = (s.words || []).map(w =>
      `<button class="arch-word" onclick="openWordDetail(${w.word_id})">${_escHtml(w.word_zh)}</button>`).join('');
    return `<div class="arch-sent">
      <div class="arch-sent-zh">${_escHtml(s.sentence_zh)}</div>
      ${trans ? `<div class="arch-sent-tr">${_escHtml(trans)}</div>` : ''}
      ${words ? `<div class="arch-sent-words">${words}</div>` : ''}
    </div>`;
  }).join('');
  return `${back}
    <div class="arch-story-head">
      <h2>${_escHtml(st.topic || st.category)}</h2>
      <div class="ss-meta">${meta}</div>
      <div class="arch-story-actions">${prompt}</div>
    </div>
    <div class="arch-sentences">${rows || `<div class="browse-empty">${uiText("This story has no sentences.")}</div>`}</div>`;
}

// ── Sessions tab ─────────────────────────────────────────────────────────────
function _archiveSessionsHtml(sessions) {
  if (!sessions.length) return `<div class="browse-empty">${uiText("No reviews logged yet.")}</div>`;
  let html = '', lastDay = null;
  for (const s of sessions) {
    const day = _fmtDay(s.started_at);
    if (day !== lastDay) { html += `<div class="browse-section-label">${_escHtml(day)}</div>`; lastDay = day; }
    const open = _archiveState.openSession === s.started_at;
    // The rating split as one bar: how a session went is a shape, not four numbers.
    const bar = [1, 2, 3, 4].map(r => {
      const n = s.ratings[String(r)] || 0;
      if (!n) return '';
      return `<span class="arch-bar-seg arch-r${r}" style="flex:${n}" title="${_RATING_LABEL[r]}: ${n}"></span>`;
    }).join('');
    const meta = [
      `${_fmtClock(s.started_at)}–${_fmtClock(s.ended_at)}`,
      _plural(s.count, 'review'),
      _plural(s.unique_cards, 'card'),
      _fmtDur(s.duration_ms || s.elapsed_ms),
      s.retention != null ? `${s.retention}% retention` : null,
      Object.keys(s.categories || {}).map(c => _CAT_NAME[c] || c).join(', '),
    ].filter(Boolean).map(x => `<span>${_escHtml(String(x))}</span>`).join('<span class="ss-dot">·</span>');
    html += `<div class="bw-row arch-row" data-row role="button" tabindex="0" aria-expanded="${open}"
                  data-session="${s.started_at}" onclick="toggleArchiveSession('${s.started_at}')">
      <div class="ss-main">
        <div class="ss-meta">${meta}</div>
        <div class="arch-bar">${bar}</div>
      </div>
      <div class="arch-chev">${uiIcon(open ? 'chevron-down' : 'chevron-right', 14)}</div>
    </div>`;
    if (open) {
      const words = (s.words || []).map(w => {
        // Only the ratings worth noticing are spelled out.
        const rating = w.rating === 1 || w.rating === 2
          ? `<span class="arch-word-rating">${_RATING_LABEL[w.rating]}</span>` : '';
        return `<button class="arch-word" title="${_RATING_LABEL[w.rating]}"
                 onclick="event.stopPropagation();openWordDetail(${w.word_id})">${_escHtml(w.word_zh)}${rating}</button>`;
      }).join('');
      html += `<div class="arch-session-words">${words || `<span class="arch-sub">${uiText("No words recorded.")}</span>`}</div>`;
    }
  }
  return `<div class="bw-list">${html}</div>`;
}

function toggleArchiveSession(startedAt) {
  _archiveState.openSession = _archiveState.openSession === startedAt ? null : startedAt;
  const hadFocus = document.activeElement?.dataset?.session === startedAt;
  _renderArchive();
  // Re-rendering drops keyboard focus: put it back on the toggled row.
  if (hadFocus) document.querySelector(`.arch-row[data-session="${startedAt}"]`)?.focus();
}
