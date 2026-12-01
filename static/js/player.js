
// ── 摘要朗读 (#993) ─────────────────────────────────────────────────────────
// Listen to the summary (or the full text) in the reading language. Two rules
// from Daniel: the server never generates audio on its own — only pressing ▶
// does, so opening an item costs nothing — and the speed must be adjustable.
//
// Speed is the browser's playbackRate, not edge-tts's `rate`: the latter would
// mint a separate mp3 per speed for the very same sentence (the cache is keyed
// on the text) and changing speed would mean regenerating everything.
// 0.5/0.6 exist for audiobooks (#1065), not for summaries: the original
// range started at 0.75 because it was chosen for edge-tts reading a few
// hundred words of summary — synthetic speech at an already even, unhurried
// pace. An audiobook (#1054) is a native narrator at native speed for hours,
// read along with subtitles and word taps at HSK 4-5. 0.75 isn't slow enough
// for that. Costs nothing to add: rate is the browser's audio.playbackRate
// (#993), so no audio is ever regenerated for a new step.
const KNOWLEDGE_TTS_RATES = [0.5, 0.6, 0.75, 1, 1.25, 1.5, 1.75, 2];
// #1109: the full-screen player's rate control (see _raFsRateInput) is a
// continuous slider, not this preset list — these are the two bounds it's
// clamped to. Kept next to KNOWLEDGE_TTS_RATES since both describe the same
// axis, just at two different granularities.
const RATE_MIN = 0.5, RATE_MAX = 2;
const _KTTS_CHUNK_MAX = 180;   // chars per request — one edge-tts round trip

// #1109: the two <select>s below (the summary bar's and the read-along
// toolbar's) both list KNOWLEDGE_TTS_RATES, but the full-screen slider can
// leave _kTtsRate on a value that isn't one of those presets (e.g. 1.15) —
// selecting that value on a <select> without a matching <option> silently
// falls back to the first option, so the dropdown would then claim a speed
// that isn't the real one. Union the current value in, sorted, deduped.
function _rateOptionsHtml(current) {
  const rates = Array.from(new Set([...KNOWLEDGE_TTS_RATES, current])).sort((a, b) => a - b);
  return rates.map(r => `<option value="${r}"${r === current ? ' selected' : ''}>${r}×</option>`).join('');
}
function _ttsRateOptionsHtml() { return _rateOptionsHtml(_kTtsRate); }
// Two reading modes (#1017). 'plain' is the original behaviour; 'gloss' reads
// the German definition of every word Daniel does not know yet, immediately
// followed by the word itself, and then carries on with the sentence.
const KNOWLEDGE_TTS_MODES = { plain: 'Plain', gloss: '+ Vokabeln' };
// A chunk is now {text, lang}: the gloss parts are German, everything else is
// the reading language. Plain mode simply tags every chunk with that language.
let _kTts = { key: '', chunks: [], idx: -1, playing: false, src: '' };
let _kTtsRate = (() => {
  const v = parseFloat(localStorage.getItem('knowledgeTtsRate'));
  // #1109: this used to require an exact preset match (KNOWLEDGE_TTS_RATES
  // .includes(v)); the full-screen slider can now persist an arbitrary value
  // like 1.15, which that check would silently reset to 1 on next launch.
  return (Number.isFinite(v) && v >= RATE_MIN && v <= RATE_MAX) ? v : 1;
})();
let _kTtsMode = (() => {
  const v = localStorage.getItem('knowledgeTtsMode');
  return KNOWLEDGE_TTS_MODES[v] ? v : 'plain';
})();

// Inline annotations are for the eye, not the ear: "生态（shēngtài - Ökologie）"
// read aloud by a Chinese voice is unlistenable, and the romance annotator's
// " (Gloss)" is German dropped into a French sentence. Both are parenthesised,
// so both go. Losing a genuine parenthetical from the source is a fair price.
function _kTtsStripAnnotations(text, lang) {
  let out = String(text || '').replace(/（[^（）]*）/g, '');
  if (lang !== 'zh') out = out.replace(/\([^()]*\)/g, '');
  return out.replace(/[ \t]{2,}/g, ' ');
}

// Sentence boundaries, scanned by hand rather than with a lookbehind regex —
// the terminator set differs per script (。！？ vs. a period that is only a
// terminator when whitespace follows, so "12.5" and "z. B." stay whole).
function _kTtsSentences(para) {
  const TERM = '。！？…；;!?';
  const out = [];
  let buf = '';
  for (let i = 0; i < para.length; i++) {
    buf += para[i];
    const next = para[i + 1] || '';
    // A period ends a sentence only with whitespace after it AND at least two
    // letters/digits before it — "z. B." and "M. Dupont" would otherwise be
    // torn into their own chunks.
    const isTerm = TERM.includes(para[i]) ||
      (para[i] === '.' && (!next || /\s/.test(next)) && /[\p{L}\p{N}]{2}$/u.test(buf.slice(0, -1)));
    if (!isTerm || TERM.includes(next) || next === '.') continue;
    // Pull in the closing quote/bracket and the space that belong to this sentence.
    while (i + 1 < para.length && /["'\u201d\u2019)）\s]/.test(para[i + 1])) buf += para[++i];
    out.push(buf);
    buf = '';
  }
  if (buf) out.push(buf);
  return out;
}

// Split into chunks of at most _KTTS_CHUNK_MAX chars, at sentence boundaries.
// A single oversized sentence is cut at its last space — better a seam
// mid-sentence than a minute-long edge-tts request waited out in silence.
function _kTtsChunks(text, lang) {
  const out = [];
  for (const para of _kTtsStripAnnotations(text, lang).split(/\n+/)) {
    let buf = '';
    for (let s of _kTtsSentences(para)) {
      while (s.length > _KTTS_CHUNK_MAX) {
        if (buf) { out.push(buf); buf = ''; }
        const head = s.slice(0, _KTTS_CHUNK_MAX);
        const cut = head.lastIndexOf(' ') > _KTTS_CHUNK_MAX / 2 ? head.lastIndexOf(' ') : _KTTS_CHUNK_MAX;
        out.push(s.slice(0, cut));
        s = s.slice(cut);
      }
      if (buf && (buf + s).length > _KTTS_CHUNK_MAX) { out.push(buf); buf = ''; }
      buf += s;
    }
    if (buf) out.push(buf);
  }
  return out.map(c => c.trim()).filter(c => /[\p{L}\p{N}]/u.test(c));
}

// Every occurrence of `word` in `text`, as start offsets. Chinese has no word
// boundaries so a plain substring match is right; for the romance languages it
// would match "chat" inside "château", so the neighbouring characters must not
// be letters or digits. Matching is case-insensitive there (a word at the start
// of a sentence is capitalised, the vocabulary list is not).
function _kTtsIsWordChar(ch) {
  return !!ch && /[\p{L}\p{N}]/u.test(ch);
}

function _kTtsWordHits(text, word, lang) {
  const hits = [];
  const cjk = lang === 'zh';
  const hay = cjk ? text : text.toLowerCase();
  const needle = cjk ? word : word.toLowerCase();
  if (!needle) return hits;
  let i = 0;
  while ((i = hay.indexOf(needle, i)) !== -1) {
    if (cjk || (!_kTtsIsWordChar(hay[i - 1]) && !_kTtsIsWordChar(hay[i + needle.length])))
      hits.push(i);
    i += needle.length;
  }
  return hits;
}

// The definition column is written for the eye: "der Fluss; Strom (geogr.)".
// Read aloud, the semicolon list and the abbreviated register note are noise,
// so only the first sense is spoken and parentheticals are dropped.
function _kTtsGlossText(gloss) {
  return String(gloss || '')
    .replace(/[(（][^()（）]*[)）]/g, ' ')
    .split(/[;；]/)[0]
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 80);
}

// Split one chunk around the words Daniel does not know yet: everything up to
// the word in the reading language, the German gloss, then the word itself,
// then on with the rest. `used` is shared across the whole text, so a word is
// glossed at its first occurrence only — hearing it on every repetition would
// be unbearable.
function _kTtsGlossParts(text, lang, words, used) {
  const marks = [];
  for (const w of words) {
    const word = String(w.word || w.word_zh || '').trim();
    const gloss = _kTtsGlossText(w.definition_de || w.definition || '');
    if (!word || !gloss || used.has(word)) continue;
    const hits = _kTtsWordHits(text, word, lang);
    if (hits.length) marks.push({ pos: hits[0], word, gloss });
  }
  marks.sort((a, b) => a.pos - b.pos || b.word.length - a.word.length);
  const parts = [];
  let cursor = 0;
  for (const m of marks) {
    // A shorter word starting inside one already glossed ("模型" inside
    // "大语言模型") would tear the longer one apart — skip it, and leave it
    // unmarked in `used` so it can still be glossed where it stands alone.
    if (m.pos < cursor) continue;
    used.add(m.word);
    const head = text.slice(cursor, m.pos);
    if (head.trim()) parts.push({ text: head, lang });
    parts.push({ text: m.gloss, lang: 'de' });
    parts.push({ text: text.substr(m.pos, m.word.length), lang });
    cursor = m.pos + m.word.length;
  }
  const tail = text.slice(cursor);
  if (tail.trim()) parts.push({ text: tail, lang });
  return parts;
}

// The vocabulary of whatever is on screen — the same list the word table
// below the text is built from (the full text and the summary have different
// vocabulary, and offering one while reading the other would be two texts'
// words side by side).
function _kTtsNewWords(ep, lang) {
  if (_knowledgeView === 'fulltext') {
    const ft = _knowledgeFulltextFor(ep, lang);
    return (ft && ft.new_words) || [];
  }
  if (lang === 'zh') return ep.hsk_words || [];
  return (ep.rendition && ep.rendition.new_words) || [];
}

// What is on screen right now — the reading-language block, or the full text
// when that tab is open. The German summary_de block is deliberately not in
// here: there is no German voice in the language registry, and that block is
// the gist Daniel reads to decide, not the material he studies.
function _kTtsSourceText(ep, lang) {
  if (_knowledgeView === 'fulltext') {
    const ft = _knowledgeFulltextFor(ep, lang);
    return ft ? _htmlToPlainText(_summaryZhHtml(ft.text || '')) : '';
  }
  if (lang === 'zh') return _htmlToPlainText(_summaryZhHtml(ep.summary_zh || ''));
  return ep.rendition ? _htmlToPlainText(_summaryZhHtml(ep.rendition.summary || '')) : '';
}

// Episode + language + view identify the audio: switching any of them means
// the bar is now pointing at different words, so playback resets.
function _kTtsSync(ep, lang) {
  const key = `${ep.id}|${lang}|${_knowledgeView}|${_kTtsMode}`;
  if (_kTts.key === key) return _kTts.chunks;
  if (_kTts.playing || _kTts.idx >= 0) _kTtsStopPlayback();
  const texts = _kTtsChunks(_kTtsSourceText(ep, lang), lang);
  let chunks;
  if (_kTtsMode === 'gloss') {
    const words = _kTtsNewWords(ep, lang);
    const used = new Set();
    chunks = texts.flatMap(t => _kTtsGlossParts(t, lang, words, used));
  } else {
    chunks = texts.map(text => ({ text, lang }));
  }
  _kTts = { key, chunks, idx: -1, playing: false, src: '' };
  return _kTts.chunks;
}

// #1135: the only call site left (_audioBarHtml) only ever reaches this
// while _kTts.idx >= 0 — i.e. this bar is now only ever rendered mid-chunk
// or paused. The `_kTts.idx < 0` half of the ternaries below (the old idle
// "🔊 Listen" / "N parts" row with its own mode+speed dropdowns) is dead
// code: nothing can land on it anymore. Left as-is rather than trimmed,
// because _kTtsSync's memoized rebuild can legitimately reset idx back to
// -1 mid-call (a different item's stale chunks get discarded here — see
// _audioBarHtml's comment), so this function still needs to cope with idx
// being -1 for one render even though nothing calls it wanting that state.
function _kTtsBarHtml(ep, lang) {
  const chunks = _kTtsSync(ep, lang);
  if (!chunks.length) return '';
  const pos = _kTts.idx >= 0 ? `${_kTts.idx + 1} / ${chunks.length}` : `${chunks.length} parts`;
  return `
    <div class="knowledge-tts-bar">
      <button class="btn-secondary" id="knowledge-tts-toggle" onclick="toggleKnowledgeTts()">${
        _kTts.playing ? '⏸ Pause' : (_kTts.idx >= 0 ? '▶ Resume' : '🔊 Listen')}</button>
      ${_kTts.idx >= 0 ? `<button class="btn-secondary" onclick="stopKnowledgeTts()">■</button>` : ''}
      <span class="keymap-hint" id="knowledge-tts-pos">${pos}</span>
      <select class="knowledge-tts-rate" onchange="setKnowledgeTtsMode(this.value)" title="Reading mode">
        ${Object.entries(KNOWLEDGE_TTS_MODES).map(([v, label]) =>
          `<option value="${v}"${v === _kTtsMode ? ' selected' : ''}>${label}</option>`).join('')}
      </select>
      <select class="knowledge-tts-rate" onchange="setKnowledgeTtsRate(this.value)" title="Playback speed">
        ${_ttsRateOptionsHtml()}
      </select>
    </div>`;
}

// Repaint the bar in place — a full _renderKnowledgeDetail() on every chunk
// would rebuild the whole detail view (and scroll position) six times a minute.
function _kTtsUpdateBar() {
  const btn = document.getElementById('knowledge-tts-toggle');
  const pos = document.getElementById('knowledge-tts-pos');
  if (btn) btn.textContent = _kTts.playing ? '⏸ Pause' : (_kTts.idx >= 0 ? '▶ Resume' : '🔊 Listen');
  if (pos) pos.textContent = _kTts.idx >= 0 ? `${_kTts.idx + 1} / ${_kTts.chunks.length}`
                                            : `${_kTts.chunks.length} parts`;
}

function _kTtsPlayAt(idx) {
  if (idx < 0 || idx >= _kTts.chunks.length) { stopKnowledgeTts(); return; }
  // #1049: the read-along player shares this same _sharedAudio element —
  // starting a chunked-reading chunk must take it away cleanly, not race the
  // read-along's own onended/ontimeupdate handlers.
  _raStop();
  _kTts.idx = idx;
  _kTts.playing = true;
  const seq = ++_playSeq;
  const a = _getAudioEl();
  a.onended = () => { if (seq === _playSeq) _kTtsPlayAt(idx + 1); };
  a.onerror = () => { if (seq === _playSeq) _kTtsPlayAt(idx + 1); };
  _kTts.src = _ttsUrl(_kTts.chunks[idx].text, _kTts.chunks[idx].lang);
  a.src = _kTts.src;
  a.playbackRate = _kTtsRate;
  a.play().catch(() => { if (seq === _playSeq) _kTtsPlayAt(idx + 1); });
  // The only audio generated ahead of time: the one chunk that plays next,
  // fetched while this one sounds. Without it every seam is a silent wait for
  // edge-tts. Nothing is warmed before ▶ is pressed.
  if (idx + 1 < _kTts.chunks.length)
    _warmAudio(_ttsUrl(_kTts.chunks[idx + 1].text, _kTts.chunks[idx + 1].lang));
  _kTtsUpdateBar();
}

function _kTtsStopPlayback() {
  _stopSharedPlayback();
  _kTts.playing = false;
}

function toggleKnowledgeTts() {
  if (!_kTts.chunks.length) return;
  const a = _sharedAudio;
  if (_kTts.playing) {
    // A real pause, not a stop: the onended chain stays armed, so resuming
    // continues the chunk where it stopped instead of replaying it.
    _kTts.playing = false;
    try { a && a.pause(); } catch (_) {}
    _kTtsUpdateBar();
    return;
  }
  // Resume only if the shared element is still holding our chunk — anything
  // else (a word tapped in the review view) has taken it over since.
  if (_kTts.idx >= 0 && a && _kTts.src && a.src === new URL(_kTts.src, location.href).href) {
    _kTts.playing = true;
    a.playbackRate = _kTtsRate;
    a.play().catch(() => {});
    _kTtsUpdateBar();
    return;
  }
  _kTtsPlayAt(_kTts.idx >= 0 ? _kTts.idx : 0);
  if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode);
}

function stopKnowledgeTts() {
  _kTtsStopPlayback();
  _kTts.idx = -1;
  if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode);
}

// Switching mode changes what the parts are, so playback resets — resuming at
// part 12 of a list that no longer exists would land in the middle of a
// different sentence.
function setKnowledgeTtsMode(value) {
  if (!KNOWLEDGE_TTS_MODES[value] || value === _kTtsMode) return;
  _kTtsStopPlayback();
  _kTts = { key: '', chunks: [], idx: -1, playing: false, src: '' };
  _kTtsMode = value;
  try { localStorage.setItem('knowledgeTtsMode', value); } catch (_) {}
  if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode);
}

// #1109: used to require an exact match in KNOWLEDGE_TTS_RATES — fine for the
// detail-page/mini-player <select>s, which only ever offer those presets, but
// the full-screen player (#1109) hands this a continuous slider value, and
// that check would silently drop anything like 1.15 on the floor.
function setKnowledgeTtsRate(value) {
  const rate = parseFloat(value);
  if (!Number.isFinite(rate)) return;
  const clamped = Math.round(Math.min(RATE_MAX, Math.max(RATE_MIN, rate)) * 100) / 100;
  _kTtsRate = clamped;
  try { localStorage.setItem('knowledgeTtsRate', String(clamped)); } catch (_) {}
  if (_sharedAudio) _sharedAudio.playbackRate = clamped;   // takes effect mid-chunk
  // #1083: the lock screen's scrubber math depends on playbackRate — keep it
  // in sync the moment the rate changes, not just on the next timeupdate tick.
  _raUpdateMediaSessionPosition();
}

// ── Read-along player (#1049, phase 2 of the #1047 umbrella) ───────────────
//
// Karaoke-style highlight synced to an audio/track.py cue list (#1048). This
// coexists with the #993/#1017 chunked reader above rather than replacing it
// — a track has to be generated first, and until then (or on a browser that
// can't do the sync) the chunked reader is still the only way to listen.
//
// The hard part: cue.char_start/char_end are offsets into the PLAIN TEXT
// handed to the aligner (track.source_text) — not into the rendered,
// annotated HTML Daniel actually reads (which has <p>/<b> markup and, after
// _makeWordsTappable() runs, extra <span class="tap-word"> wrappers). So
// every render we walk the live container's text nodes, concatenate them
// into `domText`, and align source_text to domText with a whitespace-
// insensitive two-pointer scan (paragraph boundaries differ: source_text
// has "\n\n" between <p>s, the DOM has none). The result is two parallel
// arrays — srcToDom[i] and domToSrc[i] — built in the SAME pass, so a cue's
// char range converts to a DOM Range, and a click anywhere in the DOM
// converts back to a cue index.
//
// Highlighting never touches the DOM tree (Range.surroundContents() would
// throw the moment a cue crosses a <b> boundary, which happens constantly) —
// it uses the CSS Custom Highlight API instead, which paints over a Range
// without altering it. That also means the word-tap spans #967/#1018 already
// installed are completely undisturbed.

// #1050: generalized from "episode" to any read-along OWNER — {kind: 'episode'
// | 'book_page', id, lang, variant, containerId}. `containerId` is computed
// once by whoever builds the owner descriptor (_raOwnerForEpisode /
// _raOwnerForBookPage below) rather than re-derived from (variant, lang)
// inside every function here, because the book reader's container id has
// nothing to do with either of those. Knowledge-base callers still pass
// exactly what they always did, just wrapped in this shape — the outward
// behavior is a pure refactor, not a change (see _raOwnerForEpisode).
let _raTrack = null;        // {owner_kind, owner_id, lang, variant, status, track_id, audio_url, cues, source_text}
let _raTrackBusy = false;   // a POST .../track is in flight (generating)

// #1078: the saved playback position for whichever owner _raTrack currently
// points at — same one-slot-not-a-map pattern as _raTrack itself (only ever
// one read-along owner "current" at a time).
let _raProgress = null;     // {owner_kind, owner_id, lang, variant, position_ms, finished}
let _raLastSaveAt = 0;      // Date.now() of the last progress save, for throttling
const _RA_SAVE_INTERVAL_MS = 10000;

let _raFollow = (() => {
  try { return localStorage.getItem('readalongFollow') !== '0'; } catch (_) { return true; }
})();

let _raPlayer = {
  key: '', containerId: '', cues: [], sourceText: '', audioUrl: '',
  title: '', nav: null, durationMs: 0, lastMs: 0,   // #1082
  map: null, mapReason: '', activeIdx: -1, playing: false, follow: _raFollow,
  queueNote: '',  // #1084: transient "skipped X" / "queue empty" message for the mini player
};

function _raTrackChecked(owner) {
  const t = _raTrack;
  return !!(t && t.owner_kind === owner.kind && t.owner_id === owner.id &&
           t.lang === owner.lang && t.variant === owner.variant);
}

function _raTrackFor(owner) {
  const t = _raTrack;
  return (_raTrackChecked(owner) && t.status === 'ready') ? t : null;
}

// GET never generates (same contract as .../fulltext) — opening a detail
// page must not silently kick off a TTS run.
async function _raLoadTrack(owner) {
  try {
    const data = await api('GET', `/api/audio/track?owner_kind=${owner.kind}&owner_id=${owner.id}` +
      `&lang=${encodeURIComponent(owner.lang)}&variant=${encodeURIComponent(owner.variant)}`);
    _raTrack = data.status === 'ready'
      ? { owner_kind: owner.kind, owner_id: owner.id, lang: owner.lang, variant: owner.variant,
          status: 'ready', track_id: data.track_id, audio_url: data.audio_url,
          cues: data.cues || [], source_text: data.source_text || '', duration_ms: data.duration_ms || 0 }
      : { owner_kind: owner.kind, owner_id: owner.id, lang: owner.lang, variant: owner.variant, status: 'absent' };
  } catch (e) {
    _raTrack = { owner_kind: owner.kind, owner_id: owner.id, lang: owner.lang, variant: owner.variant, status: 'absent' };
  }
  // #1078: load the saved position BEFORE the re-render below — _raSync only
  // seeds the resume banner the first time it builds a player for this
  // owner+track, and that first build happens during the re-render this
  // function triggers next.
  if (_raTrack.status === 'ready') await _raLoadProgress(owner);
  if (owner.kind === 'episode') {
    if (_knowledgeDetailEpisode && _knowledgeDetailEpisode.id === owner.id)
      _renderKnowledgeDetail(_knowledgeDetailEpisode);
  } else if (owner.kind === 'book_page') {
    _refreshBookReadalongBar(owner.id);
  }
}

// #1078: GET .../progress, mirroring _raLoadTrack's own contract (never
// generates anything, absent-or-error both resolve to "nothing saved").
async function _raLoadProgress(owner) {
  try {
    const data = await api('GET', `/api/audio/progress?owner_kind=${owner.kind}&owner_id=${owner.id}` +
      `&lang=${encodeURIComponent(owner.lang)}&variant=${encodeURIComponent(owner.variant)}`);
    _raProgress = data.status === 'none'
      ? { owner_kind: owner.kind, owner_id: owner.id, lang: owner.lang, variant: owner.variant,
          position_ms: 0, finished: false }
      : { owner_kind: owner.kind, owner_id: owner.id, lang: owner.lang, variant: owner.variant,
          position_ms: data.position_ms || 0, finished: !!data.finished };
  } catch (e) {
    _raProgress = { owner_kind: owner.kind, owner_id: owner.id, lang: owner.lang, variant: owner.variant,
                   position_ms: 0, finished: false };
  }
}

function _raProgressFor(owner) {
  const p = _raProgress;
  return (p && p.owner_kind === owner.kind && p.owner_id === owner.id &&
         p.lang === owner.lang && p.variant === owner.variant) ? p : null;
}

// ── Play queue / "Up next" (#1084) ──────────────────────────────────────────
// Lets Daniel line up several episodes/book pages and have them play back to
// back instead of the track just stopping. Stored in localStorage, NOT the
// database, and deliberately so: "what I feel like listening to next" is a
// throwaway arrangement in this one browser tab, not real learning state —
// unlike #1078's playback position (which server-side matters because it's
// what "where was I" means across devices/reloads), losing the queue on a
// different device or a cleared localStorage costs nothing. No new table, no
// new endpoint (CLAUDE.md's instruction for this issue).
const _RA_QUEUE_KEY = 'raPlayQueue';

// Each entry is a plain owner descriptor — the SAME {kind, id, lang, variant,
// title, nav} shape _raOwnerForEpisode/_raOwnerForBookPage already build.
// Reusing it rather than inventing a second identity scheme is the whole
// reason _raQueueAdvance below can hand an entry straight to _raSync once its
// track is confirmed ready.
function _raQueueLoad() {
  try {
    const raw = JSON.parse(localStorage.getItem(_RA_QUEUE_KEY) || '[]');
    if (!Array.isArray(raw)) return [];
    // Tolerate stale/garbage entries (an older format, a hand-edited value) —
    // same idiom as #936's knowledgeFilters merge: a bad stored value must
    // never throw and wipe out today's queue.
    return raw.filter(it => it && typeof it === 'object' &&
      (it.kind === 'episode' || it.kind === 'book_page') && it.id != null &&
      typeof it.lang === 'string' && typeof it.variant === 'string');
  } catch (_) { return []; }
}

function _raQueueSave() {
  try { localStorage.setItem(_RA_QUEUE_KEY, JSON.stringify(_raQueue)); } catch (_) {}
}

let _raQueue = _raQueueLoad();
let _raQueuePanelOpen = false;

function _raQueueKeyFor(o) { return `${o.kind}|${o.id}|${o.lang}|${o.variant}`; }

// Called from the "+ Queue" buttons — never builds its own owner shape, only
// takes one already produced by the existing owner builders (or reconstructed
// from an /api/audio/library row in the same shape, see raQueueAddFromShelf).
function raQueueAdd(owner) {
  if (!owner || owner.id == null) return;
  const key = _raQueueKeyFor(owner);
  if (_raQueue.some(it => _raQueueKeyFor(it) === key)) {
    showNotice('Already in the queue');
    return;
  }
  _raQueue.push({ kind: owner.kind, id: owner.id, lang: owner.lang, variant: owner.variant,
                 title: owner.title || '(untitled)', nav: owner.nav || null });
  _raQueueSave();
  showNotice(`+ Queue: ${owner.title || 'item'}`);
  _raUpdateMiniPlayer();
  if (_raQueuePanelOpen) _raRenderQueuePanel();
}

// "+ Queue" inside the active read-along toolbar (_raBarHtml) — at that point
// _raPlayer IS already synced to the owner the bar is showing (_raBarHtml
// calls _raSync just before rendering it), so there is nothing to look up.
function raQueueAddCurrent() {
  if (!_raPlayer.key) return;
  raQueueAdd({ kind: _raPlayer.ownerKind, id: _raPlayer.ownerId, lang: _raPlayer.lang,
              variant: _raPlayer.variant, title: _raPlayer.title, nav: _raPlayer.nav });
}

// Turns a /api/audio/library row into the {kind, id, lang, variant,
// containerId, title, nav} owner shape — the one definition of "what is this
// shelf row" shared by "+ Queue" and the ▶ play button below. Mirrors exactly
// what _openListeningItem already does to turn the same row into a `nav`.
function _raShelfOwner(item) {
  return item.owner_kind === 'book_page'
    ? { kind: 'book_page', id: item.owner_id, lang: item.lang, variant: item.variant,
        containerId: _raContainerId('book_page', item.variant, item.lang),
        title: item.title, nav: { kind: 'book_page', bookId: item.book_id, pageNo: item.page_no, lang: item.lang } }
    : { kind: 'episode', id: item.owner_id, lang: item.lang, variant: item.variant,
        containerId: _raContainerId('episode', item.variant, item.lang),
        title: item.title, nav: { kind: 'episode', id: item.owner_id, variant: item.variant } };
}

// "+ Queue" on a Listening-shelf row (#1085's list) — the row itself was
// never synced into _raPlayer, so the owner has to be rebuilt from the
// /api/audio/library item at that index.
function raQueueAddFromShelf(idx) {
  const item = _listeningState.items && _listeningState.items[idx];
  if (!item) return;
  raQueueAdd(_raShelfOwner(item));
}

// #1174: the shelf's ▶ — play (or pause/resume if it's already the active
// player) without leaving the shelf; the mini player takes over from here.
function raPlayFromShelf(idx) {
  const item = _listeningState.items && _listeningState.items[idx];
  if (!item) return;
  const owner = _raShelfOwner(item);
  if (_raIsActive(owner) && _raPlayer.activeIdx >= 0) {
    toggleReadalong();
    _renderListeningShelf();
    return;
  }
  // Daniel asked for the full-screen read-along to open straight away —
  // pressing ▶ on the shelf means "listen now", and that screen is where
  // listening happens. Only after the track actually started (true);
  // opening it over a skipped item would show an empty player.
  _raPlayOwnerNow(owner).then((ok) => { _renderListeningShelf(); if (ok) _raOpenFullscreen(); });
}

function raQueueRemoveAt(idx) {
  _raQueue.splice(idx, 1);
  _raQueueSave();
  _raUpdateMiniPlayer();
  _raRenderQueuePanel();
}

function raQueueClear() {
  _raQueue = [];
  _raQueueSave();
  _raUpdateMiniPlayer();
  _raRenderQueuePanel();
}

function _raToggleQueuePanel() {
  const panel = document.getElementById('mini-player-queue-panel');
  if (!panel) return;
  _raQueuePanelOpen = !_raQueuePanelOpen;
  panel.style.display = _raQueuePanelOpen ? 'block' : 'none';
  if (_raQueuePanelOpen) _raRenderQueuePanel();
}

function _raRenderQueuePanel() {
  const list = document.getElementById('mini-player-queue-list');
  if (!list) return;
  list.textContent = '';
  if (!_raQueue.length) {
    const empty = document.createElement('div');
    empty.className = 'tasks-empty';
    empty.textContent = 'Queue is empty.';
    list.appendChild(empty);
    return;
  }
  _raQueue.forEach((item, idx) => {
    const row = document.createElement('div');
    row.className = 'task-row task-row-head';
    const label = document.createElement('span');
    label.className = 'task-row-label';
    label.textContent = `${idx + 1}. ${item.title || 'untitled'}`;
    row.appendChild(label);
    const remove = document.createElement('button');
    remove.className = 'task-cancel-btn';
    remove.textContent = '✕';
    remove.title = 'Remove from queue';
    remove.onclick = () => raQueueRemoveAt(idx);
    row.appendChild(remove);
    list.appendChild(row);
  });
}

// Sets/clears the mini player's transient note line ("Skipped X…", "Queue
// empty…") and auto-clears it after a while — same lifespan idea as
// showError/showNotice's timed banners, just living on the mini player
// instead of the top banner since the top banner would be torn down by
// _renderTasks/navigation while this message is still relevant. Guarded by
// object identity (`ref`) rather than a raw setTimeout id: if a NEW player
// object has since taken over (a successful queue advance replaces
// _raPlayer wholesale via _raSync), the old note must not stomp on it.
function _raSetQueueNote(text) {
  _raPlayer.queueNote = text;
  const ref = _raPlayer;
  _raUpdateMiniPlayer();
  if (text) {
    setTimeout(() => {
      if (_raPlayer === ref && _raPlayer.queueNote === text) {
        _raPlayer.queueNote = '';
        _raUpdateMiniPlayer();
      }
    }, 8000);
  }
}

async function doGenerateReadalong(ownerKind, ownerId, lang, variant, btn) {
  if (_raTrackBusy) return;
  _raTrackBusy = true;
  if (btn) { btn.disabled = true; btn.textContent = 'Generating…'; }
  try {
    const data = await api('POST', `/api/audio/track?owner_kind=${ownerKind}&owner_id=${ownerId}` +
      `&lang=${encodeURIComponent(lang)}&variant=${encodeURIComponent(variant)}`);
    _raTrack = { owner_kind: ownerKind, owner_id: ownerId, lang, variant, status: 'ready',
                 track_id: data.track_id, audio_url: data.audio_url,
                 cues: data.cues || [], source_text: data.source_text || '', duration_ms: data.duration_ms || 0 };
    // #1078: regenerating a track never clears a saved position (see
    // schema.sql's audio_progress comment) — load it before the finally
    // block's re-render so _raSync can seed the resume banner right away.
    await _raLoadProgress({ kind: ownerKind, id: ownerId, lang, variant });
  } catch (e) {
    showError('Could not generate the read-along track: ' + (e.message || 'error'));
  } finally {
    _raTrackBusy = false;
    if (ownerKind === 'episode') {
      if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode);
    } else if (ownerKind === 'book_page') {
      _refreshBookReadalongBar(ownerId);
    }
  }
}

// Same ids _makeWordsTappable() is applied to (see the call site below) for
// episodes; the book reader has its own single container.
function _raContainerId(ownerKind, variant, lang) {
  if (ownerKind === 'book_page') return 'book-page-text';
  if (variant === 'fulltext') return 'knowledge-fulltext';
  return lang === 'zh' ? 'podcast-summary-zh' : 'podcast-summary-rendition';
}

// Owner-descriptor builders — the only two places that know how to turn an
// episode or a book page into the {kind, id, lang, variant, containerId}
// shape every function below takes.
//
// #1082: also carry `title` and `nav` — a plain, serializable {kind, ...ids}
// descriptor (never a closure over mutable state like _bookState, which
// would go stale the moment Daniel opens a second book while the first one
// is still playing in the mini player). These two fields are copied onto
// _raPlayer by _raSync and are the only thing the persistent mini player
// needs to label itself and to know what "jump back to it" means — see
// _raOpenOwner.
function _raOwnerForEpisode(ep, lang) {
  const variant = _knowledgeView === 'fulltext' ? 'fulltext' : 'summary';
  return { kind: 'episode', id: ep.id, lang, variant,
           containerId: _raContainerId('episode', variant, lang),
           title: ep.title || '(untitled)', nav: { kind: 'episode', id: ep.id } };
}

// Reads _bookState's CURRENT values at call time (a fresh plain object each
// call, not a reference to _bookState itself) — safe even though _bookState
// is a single mutable global that keeps changing as Daniel turns pages or
// opens a different book.
function _raOwnerForBookPage(pageId, lang) {
  const title = _bookState.title
    ? (_bookState.author ? `${_bookState.title} · ${_bookState.author}` : _bookState.title)
    : 'Book';
  return { kind: 'book_page', id: pageId, lang, variant: 'fulltext',
           containerId: _raContainerId('book_page', 'fulltext', lang),
           title, nav: { kind: 'book_page', bookId: _bookState.bookId, pageNo: _bookState.pageNo, lang } };
}

// ── "Listen" (#1074): a podcast episode's OWN audio, time-aligned against
// its own transcript (audio/anchored.py), one click, no second "generate"
// step to press once it's ready.
//
// Deliberately always owner_kind='episode', lang='zh', variant='fulltext':
// that's the exact key POST/GET /api/podcast/episodes/{id}/listen build and
// read back (routes/podcast.py) — transcript_zh is the correct-text side of
// the alignment, so this only ever makes sense in the zh tab. The generic
// _raBarHtml/_raOwnerForEpisode machinery is reused untouched for the actual
// playback once the track exists (see doStartListen below) — a second
// player implementation is exactly what #643/#836's "one pipeline" lesson
// warns against.
let _listenBuildingId = null;   // episode id currently downloading+aligning, or null
let _listenErrors = {};         // episode id -> last failure's message
let _listenPollTimer = null;
// episode id -> latest progress line from GET .../listen's `detail` (#1100:
// "第 2/3 块", "已转录 4:20 / 11:03", or the cloud->local fallback notice).
// Absent (not '') while nothing has been reported yet, so the bar falls
// back to the static "正在同步…" instead of ever showing a blank line.
let _listenProgress = {};

function _raOwnerForEpisodeListen(ep) {
  return { kind: 'episode', id: ep.id, lang: 'zh', variant: 'fulltext',
           containerId: _raContainerId('episode', 'fulltext', 'zh'),
           title: ep.title || '(untitled)', nav: { kind: 'episode', id: ep.id } };
}

function _clearListenPoll() {
  if (_listenPollTimer) { clearTimeout(_listenPollTimer); _listenPollTimer = null; }
}

function _scheduleListenPoll(episodeId, owner) {
  _clearListenPoll();
  _listenPollTimer = setTimeout(async () => {
    if (_listenBuildingId !== episodeId) return;  // left this item, or a new attempt started
    try {
      const data = await api('GET', `/api/podcast/episodes/${episodeId}/listen`);
      if (data.status === 'building') {
        if (data.detail && data.detail !== _listenProgress[episodeId]) {
          _listenProgress[episodeId] = data.detail;
          if (_knowledgeDetailEpisode && _knowledgeDetailEpisode.id === episodeId)
            _renderKnowledgeDetail(_knowledgeDetailEpisode);
        }
        _scheduleListenPoll(episodeId, owner);
        return;
      }
      _listenBuildingId = null;
      delete _listenProgress[episodeId];
      if (data.status === 'error') {
        _listenErrors[episodeId] = data.detail || 'Sync failed';
        if (_knowledgeDetailEpisode && _knowledgeDetailEpisode.id === episodeId)
          _renderKnowledgeDetail(_knowledgeDetailEpisode);
        return;
      }
      // 'ready' (or 'idle', which should not happen right after a build) —
      // _raLoadTrack re-renders the detail view itself once it lands.
      await _raLoadTrack(owner);
    } catch (e) {
      // Transient (network blip) — never surfaced as a failure, same idiom
      // as _schedulePodcastPollIfNeeded: just try again next tick.
      _scheduleListenPoll(episodeId, owner);
    }
  }, 4000);
}

// #1135: only the "busy" half of what used to be _knowledgeListenBarHtml —
// the idle "press to build" button it used to render is gone, folded into
// the merged mode dropdown in _audioIdleBarHtml below. This keeps the
// building/error states (which must still preempt everything else — CLAUDE.md's
// "never silently nothing happens" rule for this feature) as their own query,
// independent of the chunked reader and the read-along player.
// `lang` reproduces the isZh gate the old call site applied before this ever
// ran — the sync it reports on is hardcoded to lang='zh' (see
// _raOwnerForEpisodeListen), so it has nothing to say on other language tabs.
function _listenBusyBarHtml(ep, lang) {
  if (lang !== 'zh' || !ep.audio_url || !ep.transcript_zh) return '';
  if (_listenBuildingId === ep.id) {
    // Progress (#1100) is optional — data.detail only shows up once the
    // build has actually reported something. Keep the plain "正在同步…"
    // until then rather than a blank line.
    const detail = _listenProgress[ep.id];
    const label = detail ? `⏳ ${_escHtml(detail)}` : '⏳ 正在同步…';
    return `<div class="readalong-bar"><p class="keymap-hint">${label}</p></div>`;
  }
  const err = _listenErrors[ep.id];
  if (err) {
    return `<div class="readalong-bar">
      <p class="keymap-hint">⚠ 同步失败：${_escHtml(err)}</p>
      <button class="btn-secondary" onclick="doStartListen(${ep.id})">Retry</button>
    </div>`;
  }
  return '';
}

async function doStartListen(episodeId) {
  const ep = _knowledgeDetailEpisode;
  if (!ep || ep.id !== episodeId || _listenBuildingId === episodeId) return;
  // "自动进入 live 模式" — switch to the Full text tab right away so the
  // transcript (and, the moment it lands, the synced player) is what he's
  // looking at, instead of making him press a second button once it's ready.
  _knowledgeView = 'fulltext';
  delete _listenErrors[episodeId];
  delete _listenProgress[episodeId];
  _listenBuildingId = episodeId;
  _renderKnowledgeDetail(ep);
  const owner = _raOwnerForEpisodeListen(ep);
  try {
    const data = await api('POST', `/api/podcast/episodes/${episodeId}/listen`);
    if (data.status === 'ready') {
      _listenBuildingId = null;
      await _raLoadTrack(owner);
      return;
    }
    _scheduleListenPoll(episodeId, owner);
  } catch (e) {
    _listenBuildingId = null;
    _listenErrors[episodeId] = e.message || 'error';
    if (_knowledgeDetailEpisode && _knowledgeDetailEpisode.id === episodeId)
      _renderKnowledgeDetail(_knowledgeDetailEpisode);
  }
}

// Stops whatever the shared audio element is doing on our behalf. Does NOT
// touch _kTts's state — the two players guard against stealing the element
// from each other by calling this (or _kTtsStopPlayback()) before they start.
function _raStop() {
  if (!_raPlayer.playing && _raPlayer.activeIdx < 0) return;
  _stopSharedPlayback();
  if (_sharedAudio) _sharedAudio.ontimeupdate = null;
  _raPlayer.playing = false;
}

// Owner kind + id + language + variant + track id identify the player state —
// any of them changing means we're pointing at different audio and cues
// entirely.
function _raSync(owner, track) {
  const key = `${owner.kind}|${owner.id}|${owner.lang}|${owner.variant}|${track.track_id}`;
  if (_raPlayer.key === key) return _raPlayer;
  _raStop();
  // #1078: seed the resume offer from whatever _raLoadProgress last fetched
  // for this exact owner — only offered when it's meaningfully non-zero (a
  // saved 0:02 isn't worth a banner) and the track wasn't already finished
  // (a finished item should read like a fresh one, never stall on the last
  // second). This only runs once per owner+track change (see the early
  // return above), which is why _raLoadTrack/doGenerateReadalong both await
  // _raLoadProgress() before triggering the re-render that gets here.
  const progress = _raProgressFor(owner);
  const resumeMs = (progress && !progress.finished && progress.position_ms > 3000)
    ? progress.position_ms : 0;
  _raPlayer = {
    key, ownerKind: owner.kind, ownerId: owner.id, lang: owner.lang, variant: owner.variant,
    containerId: owner.containerId, cues: track.cues || [],
    sourceText: track.source_text || '', audioUrl: track.audio_url,
    // #1082: title/nav label the persistent mini player and let it navigate
    // back; durationMs/lastMs feed its progress fill and the lock-screen
    // setPositionState() call even when the shared <audio> element currently
    // holds something else entirely (see _stopSharedPlayback's preemption
    // branch, which is the only other place lastMs gets written).
    title: owner.title || '', nav: owner.nav || null, durationMs: track.duration_ms || 0,
    map: null, mapReason: '', activeIdx: -1, playing: false, follow: _raFollow,
    resumeMs, resumeConsumed: false, lastMs: resumeMs,
    queueNote: '',  // #1084: a fresh player never carries over the old one's note
  };
  _raBindScrollListener();
  return _raPlayer;
}

// #1082: is `owner` the one the persistent player is currently pointed at?
// Used to decide whether a detail page should attach LIVE controls (build
// the highlight map, reflect real play/pause) or a passive "play this
// instead" affordance — see _raBarHtml/_raAfterRender. Deliberately ignores
// track_id (unlike _raPlayer.key): a track being regenerated for the exact
// owner that's already playing shouldn't count as "a different owner".
function _raIsActive(owner) {
  return !!_raPlayer.key && _raPlayer.ownerKind === owner.kind && _raPlayer.ownerId === owner.id &&
         _raPlayer.lang === owner.lang && _raPlayer.variant === owner.variant;
}

function _raBarHtml(owner) {
  if (_raTrackBusy) {
    return `<div class="readalong-bar"><p class="keymap-hint">Generating the read-along track — this can take up to a minute for long material…</p></div>`;
  }
  const t = _raTrackFor(owner);
  if (!t) {
    // Not checked yet this session: fire the (cheap, cached) lookup and
    // render nothing until it lands — same pattern as _loadKnowledgeFulltext.
    if (!_raTrackChecked(owner)) {
      _raLoadTrack(owner);
      return '';
    }
    // #1133: an episode with its own recording must never be offered a
    // synthetic voice alongside it — Daniel only ever wants the real audio.
    // #1135: unreachable through the one call site that renders episodes now
    // (_audioBarHtml only reaches _raBarHtml once a track already exists —
    // see its own comment), because the merged idle control's dropdown
    // already excludes "Synthetic voice" whenever a real recording exists
    // (_audioModeOptions). Left in place as a second line of defense in case
    // _raBarHtml is ever called directly for this owner again before a track
    // exists. Guard against a stale _knowledgeDetailEpisode (e.g.
    // mid-navigation) by checking its id first.
    //
    // Only lang 'zh': a real recording can only ever occupy that exact slot
    // (transcript_zh is the correct-text side of the alignment) — a
    // French/Spanish full text is a translation nobody ever recorded, so TTS
    // stays on offer there.
    if (owner.kind === 'episode' && owner.variant === 'fulltext' && owner.lang === 'zh' &&
        _knowledgeDetailEpisode && _knowledgeDetailEpisode.id === owner.id &&
        _knowledgeDetailEpisode.audio_url) {
      return '';
    }
    return `<div class="readalong-bar">
      <button class="btn-secondary" onclick="doGenerateReadalong('${owner.kind}', ${owner.id}, '${owner.lang}', '${owner.variant}', this)">🎧 Generate read-along</button>
    </div>`;
  }
  // #1082: this owner has a track, but a DIFFERENT owner may already be the
  // one actually sounding (the persistent mini player at the bottom of the
  // screen). Rendering this bar must never silently steal the shared audio
  // element out from under it just because Daniel opened another item —
  // that's exactly the "leaving the page kills the audio" bug this issue
  // exists to fix, just moved one level down. Only _raSwitchTo (an explicit
  // click) is allowed to hand control over.
  if (!_raIsActive(owner) && _raPlayer.key && (_raPlayer.playing || _raPlayer.activeIdx >= 0)) {
    return `<div class="readalong-bar">
      <p class="keymap-hint">🎧 Currently playing: ${_escHtml(_raPlayer.title || 'another item')}</p>
      <button class="btn-secondary" onclick="_raSwitchTo('${owner.kind}', ${owner.id})">▶ Play this instead</button>
    </div>`;
  }
  const player = _raSync(owner, t);
  return `<div class="readalong-bar">
    <div class="readalong-resume keymap-hint" id="readalong-resume">${_raResumeBannerHtml(player)}</div>
    <div class="knowledge-tts-bar">
      <button class="btn-secondary" id="readalong-toggle" onclick="toggleReadalong()">${_raToggleLabel(player)}</button>
      <button class="btn-secondary" id="readalong-stop" style="${player.activeIdx >= 0 ? '' : 'display:none'}" onclick="stopReadalong()">■</button>
      <select class="knowledge-tts-rate" onchange="setKnowledgeTtsRate(this.value)" title="Playback speed">
        ${_ttsRateOptionsHtml()}
      </select>
      <button class="btn-secondary" id="readalong-follow-btn" style="${player.follow ? 'display:none' : ''}" onclick="_raJumpToFollow()">⤓ Follow</button>
      <button class="btn-secondary" onclick="raQueueAddCurrent()" title="Play this next after the current queue">+ Queue</button>
      <button class="btn-secondary" onclick="raAddBookmark()" title="Bookmark this moment (#1086)">☆</button>
    </div>
    <p class="keymap-hint readalong-note" id="readalong-note"></p>
    ${_raBookmarksHtml(owner)}
  </div>`;
}

// ── One "Listen" row (#1135) ─────────────────────────────────────────────
// Before this issue, a knowledge item's detail page stacked three separate
// rows — _kTtsBarHtml (chunked synthetic reading), _knowledgeListenBarHtml
// (build from the item's own recording, #1074) and _raBarHtml (the
// read-along player, #1048) — one under the other, and two of the three
// idle buttons were both labeled "Listen". _audioBarHtml is the single
// function _renderKnowledgeDetail calls now. It changes nothing about how
// any of those three actually play: whichever one is already building,
// erroring, or playing is handed off to untouched; only the true idle state
// (nothing built, nothing playing) gets the new merged control below.
function _audioBarHtml(ep, lang) {
  const busy = _listenBusyBarHtml(ep, lang);
  if (busy) return busy;
  // Resync the chunked reader to the (episode, lang, view, mode) actually on
  // screen before reading _kTts.idx — otherwise a stale idx>=0 left over
  // from an item navigated away from mid-playback would be misread as "this
  // item is playing". _kTtsSync is what stops that stale playback the
  // moment its key no longer matches (see its own comment) — this call is
  // also what makes opening a different item silently stop the old one's
  // chunked reading, exactly as it already did before this issue.
  const chunks = _kTtsSync(ep, lang);
  if (_kTts.idx >= 0) return _kTtsBarHtml(ep, lang);
  const raOwner = _raOwnerForEpisode(ep, lang);
  if (_raTrackFor(raOwner)) return _raBarHtml(raOwner);
  // Not known yet this session: fire the same cheap lookup _raBarHtml itself
  // used to fire (see its own _raTrackChecked branch) so a track built in an
  // earlier session is discovered instead of forever showing the idle
  // dropdown below. Fire-and-forget — _raLoadTrack re-renders on its own
  // once it lands.
  if (!_raTrackChecked(raOwner)) _raLoadTrack(raOwner);
  if (!chunks.length) return '';  // nothing on screen this item can read at all
  return _audioIdleBarHtml(ep, lang);
}

// What "Listen" can build from this exact (episode, lang, view) slot. Order
// is the default preference: a real recording beats a synthetic one.
function _audioModeOptions(ep, lang) {
  // Same guard #1133 already applies to the read-along "generate" button:
  // an item with its own recording must never be offered a synthetic voice
  // instead. Only the zh/Full text slot can ever hold a real recording —
  // transcript_zh is the correct-text side of the alignment (#1074).
  const hasOriginal = lang === 'zh' && _knowledgeView === 'fulltext' &&
                       !!ep.audio_url && !!ep.transcript_zh;
  return hasOriginal
    ? [['original', 'Original audio'], ['gloss', 'Voice + glosses']]
    : [['voice', 'Synthetic voice'], ['gloss', 'Voice + glosses']];
}

// Falls back to the first available option when the stored choice no longer
// applies here (e.g. last picked "Original audio" while on Full text, now
// looking at the Summary tab, which never has one) — never an empty or
// broken <select>.
function _knowledgeAudioMode(ep, lang) {
  const opts = _audioModeOptions(ep, lang).map(([v]) => v);
  let stored = null;
  try { stored = localStorage.getItem('knowledgeAudioMode'); } catch (_) {}
  return opts.includes(stored) ? stored : opts[0];
}

// A new key (not knowledgeTtsMode, which is the chunked reader's own
// plain/gloss setting and means something different — "how much of the
// chunked reading includes glosses" vs "which of the three players to use
// at all"). Reusing the old key would make the two settings fight each
// other's re-renders.
function setKnowledgeAudioMode(value) {
  try { localStorage.setItem('knowledgeAudioMode', value); } catch (_) {}
  if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode);
}

// The merged idle control: one button, one dropdown. No speed, no Follow, no
// Queue, no bookmark star — nothing is playing yet, so none of them have
// anything to act on. Only reached once _audioBarHtml has already confirmed
// there is text to read and nothing is currently building or playing.
function _audioIdleBarHtml(ep, lang) {
  const opts = _audioModeOptions(ep, lang);
  const mode = _knowledgeAudioMode(ep, lang);
  return `
    <div class="readalong-bar">
      <div class="knowledge-tts-bar">
        <button class="btn-secondary kn-pill" id="audio-listen-btn" onclick="doAudioListen(${ep.id})">🎧 Listen</button>
        <select class="knowledge-tts-rate kn-select kn-select-inline" onchange="setKnowledgeAudioMode(this.value)" title="How to listen">
          ${opts.map(([v, label]) => `<option value="${v}"${v === mode ? ' selected' : ''}>${label}</option>`).join('')}
        </select>
      </div>
    </div>`;
}

// Dispatches the single "🎧 Listen" button to whichever of the three
// underlying players the dropdown currently points at.
function doAudioListen(episodeId) {
  const ep = _knowledgeDetailEpisode;
  if (!ep || ep.id !== episodeId) return;
  const lang = activeLang();
  const mode = _knowledgeAudioMode(ep, lang);
  if (mode === 'original') {
    doStartListen(episodeId);
  } else if (mode === 'voice') {
    const owner = _raOwnerForEpisode(ep, lang);
    doGenerateReadalong(owner.kind, owner.id, owner.lang, owner.variant,
      document.getElementById('audio-listen-btn'));
  } else {  // 'gloss'
    // Switch the chunked reader into gloss mode first (if it wasn't already)
    // and resync its chunks for the new mode before playing — otherwise
    // toggleKnowledgeTts() below would start reading whatever chunks were
    // last built for 'plain'.
    if (_kTtsMode !== 'gloss') {
      _kTtsMode = 'gloss';
      try { localStorage.setItem('knowledgeTtsMode', 'gloss'); } catch (_) {}
    }
    _kTtsSync(ep, lang);
    toggleKnowledgeTts();
  }
}

// ── Bookmarks (#1086, scoped down from the #1081 umbrella — no chapters, see
// schema.sql's audio_bookmarks comment) ─────────────────────────────────────
// Same "one slot, not a map" pattern as _raTrack/_raProgress above: only ever
// one owner's bookmark list is "current" on screen at a time.
let _raBookmarks = null;       // list for _raBookmarksOwner below, or null if never fetched this session
let _raBookmarksOwner = null;  // {kind, id, lang, variant} matching _raBookmarks, or null

function _raBookmarksChecked(owner) {
  const o = _raBookmarksOwner;
  return !!(o && o.kind === owner.kind && o.id === owner.id &&
           o.lang === owner.lang && o.variant === owner.variant);
}

function _raBookmarksFor(owner) {
  return _raBookmarksChecked(owner) ? _raBookmarks : null;
}

// Re-renders whatever screen is currently showing `owner` — the same
// dispatch _raLoadTrack/_raLoadProgress already do after landing, kept
// separate rather than shared because this fires strictly less often (once
// per item view, not once per player-state tick) and inlining it here reads
// clearer than adding another parameter to those.
function _raRerenderBookmarkOwner(owner) {
  if (owner.kind === 'episode') {
    if (_knowledgeDetailEpisode && _knowledgeDetailEpisode.id === owner.id)
      _renderKnowledgeDetail(_knowledgeDetailEpisode);
  } else if (owner.kind === 'book_page') {
    _refreshBookReadalongBar(owner.id);
  }
  // #1208: the full-screen screen has its own bookmarks panel/markers —
  // repaint it too when it's the one currently open, regardless of which
  // detail page (if any) is showing underneath.
  if (_raFsOpen) _raFsUpdateBookmarks();
}

// GET never generates anything (there's nothing to generate) — this just
// fetches once per owner per session, same contract as _raLoadTrack.
async function _raLoadBookmarks(owner) {
  try {
    const data = await api('GET', `/api/audio/bookmarks?owner_kind=${owner.kind}&owner_id=${owner.id}` +
      `&lang=${encodeURIComponent(owner.lang)}&variant=${encodeURIComponent(owner.variant)}`);
    _raBookmarks = data.bookmarks || [];
  } catch (e) {
    _raBookmarks = [];
  }
  _raBookmarksOwner = { kind: owner.kind, id: owner.id, lang: owner.lang, variant: owner.variant };
  _raRerenderBookmarkOwner(owner);
}

// No bookmarks means the whole block is absent, not an empty header (#821's
// "no tasks -> hide the whole button" rule, applied here).
function _raBookmarksHtml(owner) {
  const list = _raBookmarksFor(owner);
  if (list === null) {
    if (!_raBookmarksChecked(owner)) _raLoadBookmarks(owner);
    return '';
  }
  if (!list.length) return '';
  return `<div class="readalong-bookmarks">
    ${list.map(b => `
      <div class="readalong-bookmark-row">
        <button class="btn-secondary" onclick="raJumpToBookmark(${b.id})">${_raFormatMs(b.position_ms)}</button>
        <span class="readalong-bookmark-text">${_escHtml(b.cue_text || '')}</span>
        <button class="btn-secondary" onclick="raDeleteBookmark(${b.id})" title="Delete bookmark">✕</button>
      </div>`).join('')}
  </div>`;
}

// Jumps straight to a bookmarked moment — reuses the exact same seek path
// #1078's resume banner uses (_raPlayAt + _raCueIndexForMs), never a second
// implementation of "find the cue for this timestamp and play from there".
// Only reachable from a bookmark row, which only renders once _raSync has
// already pointed _raPlayer at this exact owner (see _raBarHtml above), so
// _raPlayer.cues is guaranteed to be the right track's cues here.
function raJumpToBookmark(id) {
  const list = _raBookmarks;
  if (!list) return;
  const b = list.find(x => x.id === id);
  if (!b) return;
  _raPlayAt(_raCueIndexForMs(_raPlayer.cues, b.position_ms), b.position_ms);
}

// Bookmarks the exact moment the read-along bar is currently at — the
// currently-playing sentence's text if there is one, otherwise none.
// Optimistic (same reasoning as #692's toggleSentenceStar): a stalled button
// mid-listening is more disruptive than a bookmark that turns out not to
// have saved.
async function raAddBookmark() {
  const player = _raPlayer;
  if (!player.key) return;
  const owner = { kind: player.ownerKind, id: player.ownerId, lang: player.lang, variant: player.variant };
  const positionMs = Math.round(player.lastMs || 0);
  const cue = player.activeIdx >= 0 ? player.cues[player.activeIdx] : null;
  const cueText = cue ? cue.text : null;
  const tempId = `tmp-${Date.now()}`;
  const optimistic = { id: tempId, position_ms: positionMs, cue_text: cueText, note: null };
  if (!_raBookmarksChecked(owner)) { _raBookmarks = []; _raBookmarksOwner = owner; }
  _raBookmarks = [..._raBookmarks, optimistic].sort((a, b) => a.position_ms - b.position_ms);
  _raRerenderBookmarkOwner(owner);
  try {
    const saved = await api('POST', '/api/audio/bookmarks', {
      owner_kind: owner.kind, owner_id: owner.id, lang: owner.lang, variant: owner.variant,
      position_ms: positionMs, cue_text: cueText,
    });
    if (_raBookmarksChecked(owner)) {
      _raBookmarks = _raBookmarks.map(b => b.id === tempId ? { ...optimistic, id: saved.id } : b);
      _raRerenderBookmarkOwner(owner);
    }
  } catch (e) {
    if (_raBookmarksChecked(owner)) {
      _raBookmarks = _raBookmarks.filter(b => b.id !== tempId);
      _raRerenderBookmarkOwner(owner);
    }
    showError('Bookmark failed: ' + e.message);
  }
}

async function raDeleteBookmark(id) {
  const owner = _raBookmarksOwner;
  if (!owner || _raBookmarks === null) return;
  const prev = _raBookmarks;
  _raBookmarks = _raBookmarks.filter(b => b.id !== id);
  _raRerenderBookmarkOwner(owner);
  try {
    await api('DELETE', `/api/audio/bookmarks/${id}`);
  } catch (e) {
    _raBookmarks = prev;
    _raRerenderBookmarkOwner(owner);
    showError('Delete bookmark failed: ' + e.message);
  }
}

// #1082: hand control of the shared audio element from whatever owner is
// currently active to THIS one — the only place besides toggleReadalong's
// resume-mid-track fallback that's allowed to do so, and only ever reached
// from the "▶ Play this instead" button _raBarHtml renders for a non-active
// owner (never called automatically). kind/id are enough to re-derive the
// owner: lang/variant come from whatever is currently on screen for that
// kind (activeLang()/_knowledgeView for an episode, _bookState.lang for a
// book page) — this button only ever renders for the owner the CURRENT view
// is showing, so those are guaranteed to already match.
function _raSwitchTo(kind, id) {
  const owner = kind === 'episode'
    ? (_knowledgeDetailEpisode && _knowledgeDetailEpisode.id === id
        ? _raOwnerForEpisode(_knowledgeDetailEpisode, activeLang()) : null)
    : _raOwnerForBookPage(id, _bookState.lang);
  if (!owner) return;
  const t = _raTrackFor(owner);
  if (!t) return;
  _raSync(owner, t);
  toggleReadalong();
  if (owner.kind === 'episode') { if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode); }
  else _refreshBookReadalongBar(id);
}

// Repaint just the controls — a full _renderKnowledgeDetail() on every
// timeupdate tick would rebuild (and lose scroll position on) the whole
// detail view several times a second.
function _raUpdateBar() {
  const btn = document.getElementById('readalong-toggle');
  const stop = document.getElementById('readalong-stop');
  const follow = document.getElementById('readalong-follow-btn');
  if (btn) btn.textContent = _raToggleLabel(_raPlayer);
  if (stop) stop.style.display = _raPlayer.activeIdx >= 0 ? '' : 'none';
  if (follow) follow.style.display = _raPlayer.follow ? 'none' : '';
  // #1082: every caller of _raUpdateBar (play, pause, seek, stop, the idx
  // change inside _raOnTimeUpdate) is exactly the set of moments the
  // persistent mini player and the lock-screen/Media Session state need to
  // repaint too — one choke point, not three copies of "when does this
  // change" logic.
  _raUpdateMiniPlayer();
  _raFsUpdate();  // #1105: the full-screen view's own repaint of the same state change
}

// #1172: the button says what the click will do — "Continue from 3:21"
// while a saved position is still on offer, plain "Read along" otherwise.
function _raToggleLabel(player) {
  if (player.playing) return '⏸ Pause';
  if (player.resumeMs && !player.resumeConsumed && player.activeIdx < 0) {
    return `▶ Continue from ${_raFormatMs(player.resumeMs)}`;
  }
  return '🎧 Read along';
}

// #1078: jumping straight into the middle of a track without saying so would
// be startling — this banner is the "say so explicitly" half of that,
// _raStartOver is the escape hatch. Gone the instant playback actually starts
// (activeIdx >= 0), whether that's via this banner's own resume jump or an
// ordinary click.
function _raResumeBannerHtml(player) {
  if (!player.resumeMs || player.resumeConsumed || player.activeIdx >= 0) return '';
  return `<button class="btn-secondary" style="padding:2px 8px" onclick="_raStartOver()">⏮ Start over</button>`;
}

function _raFormatMs(ms) {
  let totalSec = Math.floor(ms / 1000);
  const h = Math.floor(totalSec / 3600);
  totalSec -= h * 3600;
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
}

// The banner's own escape hatch — dismisses the resume offer without playing
// anything, so the NEXT "🎧 Read along" click starts from the beginning
// (same idea as toggleReadalong's normal idx-0 path).
function _raStartOver() {
  _raPlayer.resumeConsumed = true;
  const el = document.getElementById('readalong-resume');
  if (el) el.innerHTML = _raResumeBannerHtml(_raPlayer);
  _raUpdateBar();
}

const _RA_MAP_REASON_TEXT = {
  unsupported: "This browser doesn't support synced highlighting — playing audio only.",
  'no-source-text': 'This read-along track has no alignment data — playing audio only.',
  mismatch: "Text and audio don't line up here — playing audio only.",
};

function _raUpdateNote() {
  const el = document.getElementById('readalong-note');
  if (!el) return;
  el.textContent = _RA_MAP_REASON_TEXT[_raPlayer.mapReason] || '';
}

// Walks every text node under `root` (skipping the hidden #996/#1018 gloss
// text that _makeWordsTappable()/_wrapAllWordGlosses() insert — that text
// exists in the DOM but not in source_text, and would throw the alignment
// off by however long the gloss is) and returns the concatenation plus a
// segment table for converting a domText offset back into a (node, offset).
function _raDomIndex(root) {
  const segments = [];
  let domText = '';
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      // #1111 removed the only code that ever created .tap-word-gloss nodes
      // (gloss-on now renders one whole-block translation from a CSS ::after,
      // which is invisible to this walk by construction). The filter stays as
      // a guard: anything that reintroduces inline gloss TEXT into a
      // read-along container would silently break the alignment, and that is
      // not a failure mode worth rediscovering.
      return (node.parentElement && node.parentElement.closest('.tap-word-gloss'))
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
    },
  });
  let node;
  while ((node = walker.nextNode())) {
    const text = node.nodeValue || '';
    if (!text) continue;
    segments.push({ node, domStart: domText.length, length: text.length });
    domText += text;
  }
  return { segments, domText };
}

// Bracket-group vocabulary gloss detection — mirrors audio/__init__.py's
// _should_strip()/_BRACKET_RE exactly (same shape, same CJK range) so the
// frontend and backend agree on what counts as "our own annotation" rather
// than a parenthetical a human actually wrote, like "(ca. 12:30)".
const _RA_ANNOTATION_CJK_RE = /[一-鿿㐀-䶿豈-﫿]/;

function _raShouldStripAnnotation(bracketGroup) {
  let inner = bracketGroup.trim();
  if (inner && '(（'.includes(inner[0]) && ')）'.includes(inner[inner.length - 1])) {
    inner = inner.slice(1, -1);
  }
  return inner.indexOf(' - ') !== -1 || _RA_ANNOTATION_CJK_RE.test(inner);
}

// If a #638/#1001-style inline gloss "词（pīnyīn - Definition）" starts at (or
// one space before) domText[di], returns the domText index just past it;
// otherwise -1. Brackets never nest (same assumption as the Python side), so
// finding the next close of either width is enough. NOTE: as of #1001,
// Romance-language rendering (annotate/romance.py) no longer inserts inline
// glosses at all — new words surface only via the tap/Cmd-hold gloss UI, not
// in the text itself — so this only matters for Chinese today. If that ever
// changes, re-check whether " (Gloss)" romance glosses satisfy this rule
// (they wouldn't: no CJK, no ' - ') and update _should_strip on both sides
// together, not just here.
function _raAnnotationSpanAt(domText, di) {
  let i = di;
  if (domText[i] === ' ') i++;
  const open = domText[i];
  if (open !== '(' && open !== '（') return -1;
  for (let j = i + 1; j < domText.length; j++) {
    const ch = domText[j];
    if (ch === ')' || ch === '）') {
      return _raShouldStripAnnotation(domText.slice(di, j + 1)) ? j + 1 : -1;
    }
    if (ch === '(' || ch === '（') return -1; // nested open — not our shape, bail
  }
  return -1; // unterminated
}

// Whitespace-insensitive two-pointer alignment of `src` (source_text) against
// `domText` (see _raDomIndex). Both index arrays are built in the same pass:
// srcToDom[i] = "src position i begins at this domText offset", and vice
// versa. A genuine character mismatch (not just a whitespace-run difference,
// and not one of our own inline glosses — see _raAnnotationSpanAt) means the
// rendered text has drifted from what was sent to the aligner — we bail with
// null rather than guess, per #1049's contract.
function _raAlignSrcToDom(src, domText) {
  const isWs = (ch) => ch !== undefined && /[\s　]/.test(ch);
  const n = src.length, m = domText.length;
  const srcToDom = new Array(n + 1);
  const domToSrc = new Array(m + 1);
  let si = 0, di = 0;
  while (si < n) {
    srcToDom[si] = di;
    domToSrc[di] = si;
    if (isWs(src[si])) { si++; continue; }
    while (di < m && isWs(domText[di])) { di++; domToSrc[di] = si; }
    if (di < m && domText[di] !== src[si]) {
      const spanEnd = _raAnnotationSpanAt(domText, di);
      if (spanEnd > di) {
        // The gloss belongs entirely to src[si] — nothing in source_text
        // corresponds to it, so every dom position it spans maps back to the
        // same src offset. Loop back to the top rather than duplicating the
        // whitespace-skip/compare logic: srcToDom[si] gets overwritten with
        // the post-gloss `di` on the next pass, which is the position this
        // src char actually corresponds to.
        for (let d = di; d < spanEnd; d++) domToSrc[d] = si;
        di = spanEnd;
        continue;
      }
    }
    if (di >= m || domText[di] !== src[si]) return null;
    si++; di++;
  }
  srcToDom[n] = di;
  domToSrc[di] = n;
  // Anything past the matched region (trailing DOM content the aligner never
  // saw) clamps to the end of source_text rather than staying undefined.
  for (let d = 0; d <= m; d++) if (domToSrc[d] === undefined) domToSrc[d] = n;
  return { srcToDom, domToSrc };
}

function _raBuildMap(root, sourceText) {
  if (!root || !sourceText) return null;
  const { segments, domText } = _raDomIndex(root);
  if (!segments.length) return null;
  const aligned = _raAlignSrcToDom(sourceText, domText);
  if (!aligned) return null;
  return { segments, srcToDom: aligned.srcToDom, domToSrc: aligned.domToSrc };
}

function _raDomPositionAt(segments, offset) {
  if (!segments.length) return null;
  if (offset <= segments[0].domStart) return { node: segments[0].node, offset: 0 };
  const last = segments[segments.length - 1];
  if (offset >= last.domStart + last.length) return { node: last.node, offset: last.length };
  let lo = 0, hi = segments.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (segments[mid].domStart <= offset) lo = mid; else hi = mid - 1;
  }
  const seg = segments[lo];
  return { node: seg.node, offset: offset - seg.domStart };
}

function _raRangeForCue(map, cue) {
  const clamp = (v, max) => Math.max(0, Math.min(v, max));
  const startOff = map.srcToDom[clamp(cue.char_start, map.srcToDom.length - 1)];
  const endOff = map.srcToDom[clamp(cue.char_end, map.srcToDom.length - 1)];
  if (startOff == null || endOff == null || endOff <= startOff) return null;
  const startPos = _raDomPositionAt(map.segments, startOff);
  const endPos = _raDomPositionAt(map.segments, endOff);
  if (!startPos || !endPos) return null;
  try {
    const range = new Range();
    range.setStart(startPos.node, startPos.offset);
    range.setEnd(endPos.node, endPos.offset);
    return range;
  } catch (e) {
    return null;
  }
}

// Paints the current cue via the CSS Custom Highlight API — never mutates
// the DOM, so it can span a <b> boundary or land inside a .tap-word span
// without disturbing either.
function _raHighlight(idx) {
  if (!(window.CSS && CSS.highlights)) return;
  const player = _raPlayer;
  if (!player.map) { CSS.highlights.delete('readalong'); return; }
  const cue = player.cues[idx];
  if (!cue) { CSS.highlights.delete('readalong'); return; }
  const range = _raRangeForCue(player.map, cue);
  if (!range) { CSS.highlights.delete('readalong'); return; }
  CSS.highlights.set('readalong', new Highlight(range));
}

function _raCueIndexForSrcOffset(cues, srcOffset) {
  let lo = 0, hi = cues.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (cues[mid].char_start <= srcOffset) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans;
}

// Click-to-seek, delegated once per (freshly rendered) container — the
// detail view's innerHTML is rebuilt on every full re-render, so the dataset
// guard needs to key off the CURRENT element the same way #940's swipe
// handler does, not a name that outlives it.
function _raBindContainerClicks(container) {
  if (container.dataset.raBound) return;
  container.dataset.raBound = '1';
  container.addEventListener('click', (e) => {
    const player = _raPlayer;
    if (!player.map || !player.audioUrl) return;
    // Belt-and-suspenders alongside _makeWordsTappable()'s stopPropagation():
    // both listeners sit on this same element, and stopPropagation() does not
    // stop a second listener bound to the SAME node from also firing.
    if (e.target.closest && e.target.closest('.tap-word, .known-word, .gloss-word')) return;
    let node, offset;
    if (document.caretPositionFromPoint) {
      const pos = document.caretPositionFromPoint(e.clientX, e.clientY);
      if (!pos) return;
      node = pos.offsetNode; offset = pos.offset;
    } else if (document.caretRangeFromPoint) {
      const range = document.caretRangeFromPoint(e.clientX, e.clientY);
      if (!range) return;
      node = range.startContainer; offset = range.startOffset;
    } else {
      return;
    }
    if (!node || node.nodeType !== Node.TEXT_NODE || !container.contains(node)) return;
    const seg = player.map.segments.find(s => s.node === node);
    if (!seg) return;
    const domOffset = seg.domStart + offset;
    const srcOffset = player.map.domToSrc[Math.min(domOffset, player.map.domToSrc.length - 1)];
    const idx = _raCueIndexForSrcOffset(player.cues, srcOffset);
    if (idx < 0) return;
    _raPlayAt(idx);
  });
}

// Called after _makeWordsTappable() and after the container is live in the
// DOM (see the call site in _renderKnowledgeDetail) — building the map needs
// real text nodes to walk, which don't exist yet while the HTML is still a
// string being assembled. Rebuilt on every render rather than cached: the
// detail view replaces the container's innerHTML wholesale on each render,
// which invalidates any Range/segment referencing the OLD nodes.
function _raAfterRender(owner) {
  const t = _raTrackFor(owner);
  if (!t) return;
  // #1082: a different owner may be the one actually active (see
  // _raBarHtml's "play this instead" branch) — this container's text isn't
  // sounding, so there's nothing to attach a highlight to. _raSync would
  // otherwise silently steal the shared audio element right here, on a
  // passive render pass nobody asked for.
  if (!_raIsActive(owner) && _raPlayer.key && (_raPlayer.playing || _raPlayer.activeIdx >= 0)) return;
  const player = _raSync(owner, t);
  const container = document.getElementById(player.containerId);
  if (!container) return;
  if (!(window.CSS && CSS.highlights)) {
    player.map = null; player.mapReason = 'unsupported';
  } else if (!player.sourceText) {
    player.map = null; player.mapReason = 'no-source-text';
  } else {
    player.map = _raBuildMap(container, player.sourceText);
    player.mapReason = player.map ? '' : 'mismatch';
  }
  _raUpdateNote();
  _raBindContainerClicks(container);
  if (player.activeIdx >= 0 && player.map) _raHighlight(player.activeIdx);
}

function toggleReadalong() {
  const player = _raPlayer;
  if (!player.audioUrl) return;
  const a = _sharedAudio;
  if (player.playing) {
    // A real pause, not a stop: resuming continues from currentTime instead
    // of jumping back to the cue's start (same idiom as toggleKnowledgeTts).
    player.playing = false;
    try { a && a.pause(); } catch (_) {}
    if (a) player.lastMs = Math.max(0, Math.round((a.currentTime || 0) * 1000));
    _raUpdateBar();
    _raSaveProgress(false);  // #1078: save on pause
    return;
  }
  // #1186: paused by sentence-step mode → ▶ means "next sentence", from its
  // own start, not "resume the last few ms of the one just heard".
  if (player.stepPaused && _raSentenceStep && player.activeIdx + 1 < player.cues.length) {
    _raPlayAt(player.activeIdx + 1);
    return;
  }
  if (a && a.src && player.activeIdx >= 0 && a.src === new URL(player.audioUrl, location.href).href) {
    _kTtsStopPlayback();
    player.playing = true;
    a.playbackRate = _kTtsRate;
    a.ontimeupdate = _raOnTimeUpdate;
    a.play().catch(() => {});
    _raUpdateBar();
    return;
  }
  // #1078: first play of a fresh player with an un-dismissed saved position —
  // jump to it instead of the beginning. Only fires once (resumeConsumed),
  // and only from this exact idx-0-ish "nothing has played yet" branch —
  // an ordinary click-to-seek or the ▶/⏸ toggle once playback has already
  // started must never be redirected by a stale saved position.
  if (player.activeIdx < 0 && player.resumeMs && !player.resumeConsumed) {
    player.resumeConsumed = true;
    _raPlayAt(Math.max(_raCueIndexForMs(player.cues, player.resumeMs), 0), player.resumeMs);
    return;
  }
  // #1082: activeIdx >= 0 but the shared element no longer holds our audio —
  // something else preempted it since we last played (a review sentence
  // replay, the chunked #993 reader, a full-story playback — see
  // _stopSharedPlayback, the single choke point all of those route through).
  // Resume at the exact ms we were at instead of snapping back to the
  // current cue's start.
  if (player.activeIdx >= 0 && typeof player.lastMs === 'number') {
    _raPlayAt(player.activeIdx, player.lastMs);
    return;
  }
  _raPlayAt(player.activeIdx >= 0 ? player.activeIdx : 0);
}

function _raCueIndexForMs(cues, ms) {
  let lo = 0, hi = cues.length - 1, ans = 0;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (cues[mid].start_ms <= ms) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans;
}

function stopReadalong() {
  // Save BEFORE tearing the player down (#1078): pressing ■ is the clearest
  // "I'm done here for now" there is, and the throttled timeupdate save can
  // be up to 10s stale at that moment. Losing ten seconds of an audiobook is
  // exactly the kind of small annoyance that makes a resume feature feel
  // untrustworthy. _raStop() below clears the state this reads from, so the
  // order matters.
  _raSaveProgress();
  _raStop();
  _raPlayer.activeIdx = -1;
  if (_raPlayer.map) _raHighlight(-1);
  _raUpdateBar();
}

// `exactMs` (#1078) overrides the cue's own start_ms as the seek target —
// used only by the resume jump above, where the saved position usually falls
// somewhere INSIDE a sentence, not at its start; every other caller (click-
// to-seek, the plain idx-0 fallback) omits it and gets the cue boundary as
// before.
function _raPlayAt(idx, exactMs) {
  const player = _raPlayer;
  if (!player.audioUrl || idx < 0 || idx >= player.cues.length) return;
  player.queueNote = '';  // #1084: a real (re)start of playback supersedes any stale note
  player.stepPaused = false;  // #1186: any explicit (re)start ends the step pause
  // #1049: taking the shared element away from the chunked reader cleanly —
  // see the matching call in _kTtsPlayAt for the reverse direction.
  _kTtsStopPlayback();
  const seq = ++_playSeq;
  const a = _getAudioEl();
  a.onended = () => {
    if (seq !== _playSeq) return;
    player.playing = false; player.activeIdx = -1;
    if (player.map) _raHighlight(-1);
    _raUpdateBar();
    _raSaveProgress(true);  // #1078: reaching the end is unambiguously "finished"
    _raAdvanceQueue();      // #1084: play the next queued item, if any
  };
  a.onerror = () => { if (seq === _playSeq) { player.playing = false; _raUpdateBar(); } };
  a.ontimeupdate = _raOnTimeUpdate;
  const seekMs = (typeof exactMs === 'number') ? exactMs : player.cues[idx].start_ms;
  player.lastMs = seekMs;  // #1082: read back if something preempts us before the next tick/save
  const doSeek = () => { try { a.currentTime = seekMs / 1000; a.playbackRate = _kTtsRate; } catch (_) {} };
  // Assigning .src — even to the SAME string — makes the browser reset the
  // media element and re-fetch from scratch. Jumping between sentences of
  // the same track is this feature's core interaction (every click in
  // _raBindContainerClicks ends up here), so re-triggering a multi-MB
  // download and zeroing readyState on every click would turn each jump into
  // a stall. Only reload when the track itself actually changed. Compare
  // against an ABSOLUTE url: a.src always reads back absolute, but
  // player.audioUrl is a relative "/api/audio/file/12" — comparing those
  // directly never matches and silently defeats this check.
  const absUrl = new URL(player.audioUrl, location.href).href;
  const needsLoad = a.src !== absUrl;
  if (needsLoad) a.src = player.audioUrl;
  player.playing = true;
  player.activeIdx = idx;
  // playbackRate is set inside doSeek(), not here: a real reload resets it,
  // so it must be reapplied only after that reload has actually happened
  // (immediately when there's no reload, on loadedmetadata when there is).
  if (!needsLoad || a.readyState >= 1) doSeek(); else a.addEventListener('loadedmetadata', doSeek, { once: true });
  a.play().catch(() => { if (seq === _playSeq) { player.playing = false; _raUpdateBar(); } });
  _raUpdateBar();
  if (player.map) _raHighlight(idx);
  if (player.follow) _raScrollToActive();
}

// #1174: load this owner's track and start it right here, honouring the
// saved position (#1078) — no navigation. Shared by the queue advance
// (_raAdvanceQueue) and the shelf's ▶ button so "play this now" has one
// definition. Resolves false (with a visible queue note) when the owner
// has no ready track yet.
async function _raPlayOwnerNow(owner) {
  let data;
  try {
    data = await api('GET', `/api/audio/track?owner_kind=${owner.kind}&owner_id=${owner.id}` +
      `&lang=${encodeURIComponent(owner.lang)}&variant=${encodeURIComponent(owner.variant)}`);
  } catch (e) {
    data = { status: 'absent' };
  }
  if (data.status !== 'ready') {
    _raSetQueueNote(`Skipped ${owner.title || 'an item'}: no read-along track yet`);
    return false;
  }
  // Same shape _raLoadTrack builds — keeping _raTrack in sync means a
  // detail page for this exact owner, opened right after, sees the track
  // as already resolved instead of re-fetching it.
  _raTrack = { owner_kind: owner.kind, owner_id: owner.id, lang: owner.lang, variant: owner.variant,
              status: 'ready', track_id: data.track_id, audio_url: data.audio_url,
              cues: data.cues || [], source_text: data.source_text || '', duration_ms: data.duration_ms || 0 };
  await _raLoadProgress(owner);
  const player = _raSync(owner, _raTrack);
  // Honour the saved position here too, exactly as toggleReadalong does
  // (#1078): _raLoadProgress was just called, so playing something already
  // half-listened-to and then restarting it from zero would throw away the
  // very state that feature exists to keep. _raSync only sets resumeMs for
  // an unfinished item past the first few seconds, so a finished one still
  // correctly starts at 0.
  if (player.resumeMs && !player.resumeConsumed) {
    player.resumeConsumed = true;
    _raPlayAt(Math.max(_raCueIndexForMs(player.cues, player.resumeMs), 0), player.resumeMs);
  } else {
    _raPlayAt(0);
  }
  // Repaint whichever detail view happens to be open for this owner — same
  // idiom _raLoadTrack/doStartListen use after landing a track.
  if (owner.kind === 'episode') {
    if (_knowledgeDetailEpisode && _knowledgeDetailEpisode.id === owner.id) _renderKnowledgeDetail(_knowledgeDetailEpisode);
  } else if (owner.kind === 'book_page') {
    _refreshBookReadalongBar(owner.id);
  }
  return true;
}

// #1084: called when the current track reaches its natural end, or when
// Daniel presses "next" (lock screen / a future mini-player button — see
// _raSkipToNext). Walks the queue in order; an entry whose track isn't ready
// yet is SKIPPED with a visible reason instead of silently stopping — a
// player that just goes quiet with no explanation is indistinguishable from
// a bug (the CLAUDE.md rule this issue was written under). Each attempt
// mutates the module-level _raQueue/_raPlayer directly, so there is nothing
// to return — callers just fire-and-forget it.
async function _raAdvanceQueue() {
  while (_raQueue.length) {
    const next = _raQueue.shift();
    _raQueueSave();
    _raUpdateMiniPlayer();  // reflect the shrunken queue immediately, before the network round trip
    const owner = { kind: next.kind, id: next.id, lang: next.lang, variant: next.variant,
                    containerId: _raContainerId(next.kind, next.variant, next.lang),
                    title: next.title, nav: next.nav };
    if (await _raPlayOwnerNow(owner)) return;
  }
  _raSetQueueNote('Queue empty — playback finished');
}

// Manual "next" (Media Session's nexttrack button — see _raUpdateMediaSession).
// Saves wherever Daniel actually was first (he skipped, he didn't necessarily
// finish — forceFinished=false, unlike the natural-end path in _raPlayAt's
// onended), then hands off exactly like reaching the end would.
function _raSkipToNext() {
  if (!_raQueue.length) return;
  _raSaveProgress(false);
  _raStop();
  _raPlayer.activeIdx = -1;
  if (_raPlayer.map) _raHighlight(-1);
  _raUpdateBar();
  _raAdvanceQueue();
}

// timeupdate fires ~4x/second; with articles running thousands of cues this
// MUST be a cursor, never a full-table find(). Almost every tick just checks
// "has the next cue started yet"; the backward walk only runs after a scrub.
function _raOnTimeUpdate() {
  const player = _raPlayer;
  if (!player.playing || !player.cues.length) return;
  const a = _sharedAudio;
  if (!a) return;
  const ms = a.currentTime * 1000;
  player.lastMs = ms;  // #1082: last known position — read back by toggleReadalong
                        // if something preempts the shared element before the
                        // next throttled save below lands.
  // #1186: sentence-step mode — the current sentence has been heard to its
  // end (or the next one is about to start: cues can abut with no gap, and a
  // tick can land past end_ms) → pause HERE, before the index moves, so the
  // highlight stays on the sentence just heard. toggleReadalong() sees
  // stepPaused and plays the next sentence instead of resuming.
  if (_raSentenceStep && player.activeIdx >= 0) {
    const cue = player.cues[player.activeIdx];
    const next = player.cues[player.activeIdx + 1];
    const atEnd = (cue.end_ms && ms >= cue.end_ms) || (next && next.start_ms <= ms);
    if (atEnd && next) {
      player.playing = false;
      player.stepPaused = true;
      try { a.pause(); } catch (_) {}
      player.lastMs = cue.end_ms || ms;
      _raUpdateBar();
      _raSaveProgress(false);
      return;
    }
  }
  let idx = player.activeIdx < 0 ? 0 : player.activeIdx;
  while (idx + 1 < player.cues.length && player.cues[idx + 1].start_ms <= ms) idx++;
  while (idx > 0 && player.cues[idx].start_ms > ms) idx--;
  if (idx !== player.activeIdx) {
    player.activeIdx = idx;
    if (player.map) _raHighlight(idx);
    _raUpdateBar();
    if (player.follow) _raScrollToActive();
  }
  // #1082: cheap per-tick repaints that don't warrant _raUpdateBar's fuller
  // (idx-change-only) cascade — the mini player's progress fill and the
  // lock screen's scrubber both want to move continuously, not just on cue
  // boundaries.
  _raUpdateMiniProgress();
  _raUpdateMediaSessionPosition();
  // #1078: throttled to once per _RA_SAVE_INTERVAL_MS — this tick fires
  // ~4x/second, an unthrottled save here would be ~14k requests/hour on a
  // 90-minute podcast.
  if (Date.now() - _raLastSaveAt >= _RA_SAVE_INTERVAL_MS) _raSaveProgress(false);
}

// #1078: "the last 30s count as finished" — matches the spec Daniel asked
// for (剩余不足 30 秒 → finished=1). Checked against the live element's
// duration rather than audio_tracks.duration_ms: this is the actual media
// currently loaded, which is what determines when 'ended' will fire.
function _raIsFinishedNow() {
  const a = _sharedAudio;
  if (!a || !isFinite(a.duration) || !a.duration) return false;
  return (a.duration - a.currentTime) <= 30;
}

function _raProgressBody(player, positionMs, finished) {
  return {
    owner_kind: player.ownerKind, owner_id: player.ownerId,
    lang: player.lang, variant: player.variant,
    position_ms: positionMs, finished: !!finished,
  };
}

// Normal (fetch-based) save — used by every hook except beforeunload, where
// a plain fetch() would be cancelled by the navigation before it lands (see
// _raSaveProgressBeacon). Never lets a save failure interrupt playback —
// losing one progress update is far less bad than an error popping up mid
// listen, so failures only go to console.
function _raSaveProgress(forceFinished) {
  const player = _raPlayer;
  if (!player.key || !player.audioUrl || player.activeIdx < 0) return;
  const a = _sharedAudio;
  const finished = !!forceFinished || _raIsFinishedNow();
  // A finished track always resumes from 0 next time (see _raSync's
  // resumeMs computation), so there's no reason to also persist a
  // near-the-end position that will never be read back.
  const positionMs = finished ? 0 : (a ? Math.max(0, Math.round((a.currentTime || 0) * 1000)) : 0);
  _raLastSaveAt = Date.now();
  api('POST', '/api/audio/progress', _raProgressBody(player, positionMs, finished))
    .catch(e => console.warn('audio progress: save failed', e));
}

// beforeunload's only reliable option — a plain fetch() gets aborted by the
// navigation before the browser actually sends it, sendBeacon() is designed
// to survive exactly this moment. Can only POST, so the body has to be a
// Blob with an explicit content type rather than the api() helper's fetch().
function _raSaveProgressBeacon() {
  const player = _raPlayer;
  if (!player.key || !player.audioUrl || player.activeIdx < 0 || !navigator.sendBeacon) return;
  const a = _sharedAudio;
  const finished = _raIsFinishedNow();
  const positionMs = finished ? 0 : (a ? Math.max(0, Math.round((a.currentTime || 0) * 1000)) : 0);
  const blob = new Blob([JSON.stringify(_raProgressBody(player, positionMs, finished))],
                        { type: 'application/json' });
  try { navigator.sendBeacon('/api/audio/progress', blob); } catch (e) { /* best effort */ }
}

// Tab switched away / minimized — the read-along audio keeps playing (or sits
// paused) but nothing else will touch it until Daniel comes back, so this is
// the last reliable moment to save before an unknown gap.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') _raSaveProgress(false);
});

// Closing the tab/window entirely.
window.addEventListener('beforeunload', () => {
  _raSaveProgressBeacon();
});

let _raAutoScrolling = false;
let _raScrollBound = false;

// A manual scroll (Daniel wants to look back at something already read)
// pauses auto-follow — without this, the next highlight tick would yank the
// page right back down.
function _raBindScrollListener() {
  if (_raScrollBound) return;
  _raScrollBound = true;
  window.addEventListener('scroll', () => {
    if (_raAutoScrolling || !_raPlayer.follow) return;
    _raPlayer.follow = false;
    _raFollow = false;
    try { localStorage.setItem('readalongFollow', '0'); } catch (_) {}
    _raUpdateBar();
  }, { passive: true });
}

function _raJumpToFollow() {
  _raPlayer.follow = true;
  _raFollow = true;
  try { localStorage.setItem('readalongFollow', '1'); } catch (_) {}
  _raUpdateBar();
  _raScrollToActive(true);
}

// Anchor the highlighted cue near the top third of the viewport rather than
// dead center — leaves room to see the next few sentences below, while a
// sliver of already-read context above is enough to not feel jarring.
const _RA_SCROLL_ANCHOR = 0.33;

function _raScrollToActive(force = false) {
  const player = _raPlayer;
  if (player.activeIdx < 0 || !player.map) return;
  const cue = player.cues[player.activeIdx];
  if (!cue) return;
  const range = _raRangeForCue(player.map, cue);
  if (!range) return;
  // In the full-text view the highlighted span's parent can be an entire
  // <p> spanning thousands of characters — centering THAT means the active
  // sentence lands wherever it happens to fall inside the paragraph, not
  // where Daniel is actually reading. Scroll to the highlight's own
  // bounding rect instead; scrollIntoView() on the parent is only a
  // fallback for when the rect can't be measured (e.g. it spans a node
  // that isn't laid out).
  const rect = range.getBoundingClientRect();
  if (!rect || (rect.width === 0 && rect.height === 0)) {
    const node = range.startContainer.nodeType === Node.TEXT_NODE
      ? range.startContainer.parentElement : range.startContainer;
    if (!node || !node.scrollIntoView) return;
    _raAutoScrolling = true;
    node.scrollIntoView({ block: 'center', behavior: 'smooth' });
    setTimeout(() => { _raAutoScrolling = false; }, 600);
    return;
  }
  // Don't fight the reader every single cue — only correct course once the
  // highlight has actually drifted out of the comfortable reading band.
  // _raJumpToFollow() passes force=true because there the user explicitly
  // asked to jump back to where playback is.
  const vh = window.innerHeight;
  if (!force && rect.top >= vh * 0.15 && rect.bottom <= vh * 0.75) return;
  _raAutoScrolling = true;
  window.scrollTo({
    top: Math.max(0, window.scrollY + rect.top - vh * _RA_SCROLL_ANCHOR),
    behavior: 'smooth',
  });
  setTimeout(() => { _raAutoScrolling = false; }, 600);
}

// ── Persistent mini player (#1082, the "常驻迷你播放器" half of #1081) ──────
//
// Everything above this point already treats _raPlayer as a module-level
// singleton that survives navigation — the actual bug being fixed here was
// that closeKnowledgeDetail()/openKnowledgeItem()/_showBookPage() used to
// call _raStop() and reset it on the way out. That's fixed at each of those
// three call sites (see their own comments). What's added here is the
// bottom-of-screen bar (#mini-player in index.html) that makes the surviving
// state visible and controllable from ANY view — without it, playback would
// carry on invisibly and Daniel would have no way to pause/resume/see what's
// playing once he's navigated away from the item that started it.
//
// This bar is a VIEW of _raPlayer, not a second copy of its state (same
// "one pipeline" rule as #643/#836) — it reads _raPlayer/_sharedAudio
// directly and reuses toggleReadalong()/stopReadalong() for its buttons.

// Hidden whenever there's nothing to show controls FOR — a permanently
// visible empty bar is exactly the noise #821's task indicator already
// decided against for the same reason. "Something to show" means playback
// has actually started at least once this session (activeIdx >= 0) or is
// currently playing; a track that's merely loaded (e.g. right after opening
// a detail page, before any ▶ press) does not count.
//
// #1084: a pending queueNote ALSO counts — right after a track ends with a
// queue behind it, playing/activeIdx have already gone false/-1 (see
// _raPlayAt's onended), but "skipped X, still looking" or "queue empty" is
// exactly the kind of silent-looking stop this issue's CLAUDE.md rule
// forbids. Without this the bar would flash away and reappear (or vanish for
// good) mid-explanation.
function _raUpdateMiniPlayer() {
  const el = document.getElementById('mini-player');
  const p = _raPlayer;
  const visible = !!(p.key && p.audioUrl && (p.playing || p.activeIdx >= 0 || p.queueNote));
  if (el) el.style.display = visible ? '' : 'none';
  // #1119: the gloss toggle shares this corner — it reads this class to know
  // whether it has to sit above the bar or can stay in the corner.
  document.body.classList.toggle('mini-player-visible', visible);
  // The bar is position:fixed, so without this it sits ON TOP of whatever is
  // at the bottom of the page — the last row of a list, the last button of a
  // form. Measured rather than hardcoded: the bar's real height includes
  // env(safe-area-inset-bottom), which differs per device. +16 (#1105) is the
  // gap the bar now floats above the viewport edge by (see #mini-player's
  // `bottom` in style.css) — the bar itself no longer reaches the edge, so
  // page content needs that same gap reserved underneath it too.
  if (el) document.body.style.paddingBottom = visible ? `${el.offsetHeight + 16}px` : '';
  if (!visible) {
    if ('mediaSession' in navigator) {
      try { navigator.mediaSession.playbackState = 'none'; } catch (_) {}
    }
    // #1105: an empty full-screen player is meaningless — same "nothing to
    // show controls for" condition that hides the mini player itself.
    if (_raFsOpen) _raCloseFullscreen();
    return;
  }
  if (el) {
    const title = document.getElementById('mini-player-title');
    if (title) title.textContent = p.title || '…';
    const toggle = document.getElementById('mini-player-toggle');
    // #1260: icons are inline SVGs switched by CSS (.is-playing), not glyphs
    if (toggle) {
      toggle.classList.toggle('is-playing', !!p.playing);
      toggle.setAttribute('aria-label', p.playing ? 'Pause' : 'Play');
    }
    el.classList.toggle('is-playing', !!p.playing);
  }
  // #1084: "Next: …" line — hidden entirely (same "no empty chip" rule as
  // the bar itself, and as #821's task indicator) when the queue is empty,
  // never a blank row.
  const queueLine = document.getElementById('mini-player-queue-line');
  const queueBtn = document.getElementById('mini-player-queue-btn');
  if (queueLine) {
    if (_raQueue.length) {
      queueLine.style.display = '';
      if (queueBtn) queueBtn.textContent = `\u{1F4CB} Next: ${_raQueue[0].title || 'untitled'} (${_raQueue.length})`;
    } else {
      queueLine.style.display = 'none';
      _raQueuePanelOpen = false;
      const panel = document.getElementById('mini-player-queue-panel');
      if (panel) panel.style.display = 'none';
    }
  }
  const note = document.getElementById('mini-player-note');
  if (note) {
    if (p.queueNote) { note.style.display = ''; note.textContent = p.queueNote; }
    else note.style.display = 'none';
  }
  _raUpdateMiniProgress();
  _raUpdateMediaSession();
}

// Split out from _raUpdateMiniPlayer so _raOnTimeUpdate's ~4x/second tick
// can move the fill bar without also touching the title/toggle text or the
// Media Session metadata on every tick.
function _raUpdateMiniProgress() {
  const fill = document.getElementById('mini-player-fill');
  if (!fill) return;
  const p = _raPlayer;
  const durationMs = p.durationMs || ((_sharedAudio && isFinite(_sharedAudio.duration)) ? _sharedAudio.duration * 1000 : 0);
  const posMs = typeof p.lastMs === 'number' ? p.lastMs : 0;
  fill.style.width = durationMs > 0 ? `${Math.min(100, Math.max(0, posMs / durationMs * 100))}%` : '0%';
  const timeEl = document.getElementById('mini-player-time');   // #1260
  if (timeEl) timeEl.textContent = durationMs > 0 ? `${_raFormatMs(posMs)} / ${_raFormatMs(durationMs)}` : _raFormatMs(posMs);
  _raFsUpdateProgress();  // #1105: the same cheap per-tick repaint, for the full-screen seek bar
}

function _raMiniToggle() {
  if (!_raPlayer.key) return;
  toggleReadalong();
}

// "Close" means "stop and hide the bar for this session", not "forget where
// I was" — the server-side saved position (#1078) is untouched, so pressing
// ▶ on the same item later still offers the resume banner.
//
// #1084: also clears any pending queueNote — without this, closing the bar
// right after a "Skipped X" / "Queue empty" message would leave
// _raUpdateMiniPlayer's visibility check (which now also fires on queueNote)
// holding the bar open, defeating the ✕ button entirely.
function _raMiniClose() {
  _raPlayer.queueNote = '';
  stopReadalong();
}

function _raMiniOpen() {
  _raOpenOwner(_raPlayer.nav);
}

// The only place that knows how to turn a `nav` descriptor (see the owner
// builders above) back into a screen — kept separate from the mini player
// functions above so a future third read-along owner kind only has to add a
// branch here, not touch the rendering code.
function _raOpenOwner(nav) {
  if (!nav) return;
  // nav.variant (#1085) rides along so the episode lands on the tab its
  // track actually belongs to. Extended here — the ONE place that turns an
  // owner into navigation — rather than in the shelf, which would be a
  // second copy of this dispatch.
  if (nav.kind === 'episode') openKnowledgeItem(nav.id, nav.variant);
  else if (nav.kind === 'book_page') openBook(nav.bookId, nav.pageNo, nav.lang);
}

// ── Full-screen player (#1105) ──────────────────────────────────────────
//
// This is the THIRD view of _raPlayer (after the detail-page toolbar's
// _raBarHtml and the persistent mini bar's _raUpdateMiniPlayer above) — not
// a second copy of playback state, and every control here hands off to the
// exact same functions those two already use (toggleReadalong via
// _raMiniToggle, _raPlayAt, setKnowledgeTtsRate). The only
// genuinely new piece of state is which line is highlighted on THIS screen
// and whether it's open at all.

let _raFsOpen = false;
let _raFsRenderedKey = '';   // _raPlayer.key when the lines below were last built — guards against rebuilding the whole line list on every ~4x/second tick
let _raFsActiveIdx = -1;
let _raFsSeeking = false;    // true while a pointer is down on #ra-fs-seek — see _raFsUpdateProgress
let _raFsRateDragging = false;  // true briefly while a finger is on #ra-fs-rate — see _raFsRateInput/_raFsUpdateRate
let _raFsRateDragTimer = null;
let _raFsWordTableKey = '';  // _raPlayer.key whose words are currently loaded into the global word table, or '' if we haven't touched it
let _raFsSearchHome = null;  // {parent, nextSibling} of #header-search-wrap before we borrowed it — see _raFsMountSearch/_raFsUnmountSearch

// #1109: this screen is position:fixed; inset:0 and sits above the app
// header, so the header's multi-purpose search box (#header-search-wrap,
// #1055) is unreachable while it's open. Rather than build a second search
// box here — which would mean ⌘K, history, and every future tweak to #1055
// having to know about two copies of the same element — the ONE element is
// physically relocated into #ra-fs-search-slot for as long as this screen is
// open, and put back exactly where it came from on close.
function _raFsMountSearch() {
  if (_raFsSearchHome) return;  // already moved — don't lose track of the real home by overwriting it
  const el = document.getElementById('header-search-wrap');
  const slot = document.getElementById('ra-fs-search-slot');
  if (!el || !slot) return;  // search box is a nice-to-have here, not worth failing the player over
  _raFsSearchHome = { parent: el.parentNode, nextSibling: el.nextSibling };
  slot.appendChild(el);
}

function _raFsUnmountSearch() {
  const home = _raFsSearchHome;
  if (!home) return;
  const el = document.getElementById('header-search-wrap');
  _raFsSearchHome = null;
  if (!el) return;
  // insertBefore(el, home.nextSibling), not appendChild(home.parent) — the
  // header row has other buttons after this one (#975's ⚙/⟳/↺), and
  // appending to the end would silently reorder them.
  home.parent.insertBefore(el, home.nextSibling);
}

function _raOpenFullscreen() {
  if (!_raPlayer.key || !_raPlayer.audioUrl) return;  // nothing playing/loaded — nothing to show full-screen
  const el = document.getElementById('ra-fullscreen');
  if (!el) return;
  el.style.display = 'flex';
  _raFsOpen = true;
  document.body.classList.add('ra-fullscreen-open');   // #1119: this screen covers the mini bar, so the gloss toggle can use the corner
  // Locks the page underneath from scrolling behind this full-bleed overlay
  // — same reasoning as any other full-screen modal in this app.
  document.body.style.overflow = 'hidden';
  _raFsMountSearch();
  _raBindFsKeys();
  _raFsRenderLines();
  _raFsUpdate();
  _raFsUpdateProgress();
}

function _raCloseFullscreen() {
  // #1109: first thing, unconditionally — if anything below this line threw,
  // the search box must not be left stranded inside a display:none screen,
  // which would make it vanish from the whole app until next reload.
  _raFsUnmountSearch();
  const el = document.getElementById('ra-fullscreen');
  if (el) el.style.display = 'none';
  _raFsOpen = false;
  document.body.classList.remove('ra-fullscreen-open');
  document.body.style.overflow = '';
  // #1105: if opening this screen borrowed the global word table from
  // whatever detail page was open underneath, hand it back now — otherwise
  // that page's own ★ List / ✓ Known buttons would keep pointing at OUR
  // words after we've left. _raFsRenderLines() is the only place that ever
  // sets _raFsWordTableKey, so an empty value here means it never touched
  // the table and there's nothing to restore.
  if (_raFsWordTableKey) {
    const owner = { kind: _raPlayer.ownerKind, id: _raPlayer.ownerId,
                    lang: _raPlayer.lang, variant: _raPlayer.variant };
    _raFsWordTableKey = '';
    _raRerenderBookmarkOwner(owner);
  }
}

// "Open this item's page" — reuses _raMiniOpen's own dispatch (_raOpenOwner)
// rather than a second copy of "turn a nav descriptor into a screen".
function _raFsGoToItem() {
  _raCloseFullscreen();
  _raMiniOpen();
}

// #1208: bookmarks panel state for the full-screen screen. The list itself
// (_raBookmarks/_raBookmarksOwner) is the same single-slot cache #1086
// already maintains for the detail-page bar — this is just whether the
// panel is expanded on THIS screen.
let _raFsBookmarksOpen = false;

// {kind, id, lang, variant} for whatever's currently loaded in the shared
// player — the exact shape _raBookmarksFor/_raLoadBookmarks expect, built
// the same way raAddBookmark already does (never a second construction).
function _raFsCurrentOwner() {
  return { kind: _raPlayer.ownerKind, id: _raPlayer.ownerId, lang: _raPlayer.lang, variant: _raPlayer.variant };
}

function _raFsToggleBookmarks() {
  _raFsBookmarksOpen = !_raFsBookmarksOpen;
  _raFsUpdateBookmarks();
}

// Repaints the 🔖 toggle label, the panel (when open) and the ☆ markers on
// the line list. Reuses _raBookmarksHtml(owner) for the panel body — never a
// second bookmark-row template — and _raLoadBookmarks(owner) for fetching,
// same as the detail-page bar. Cheap enough to call from _raFsUpdate's every
// repaint: the list is a handful of rows at most.
function _raFsUpdateBookmarks() {
  if (!_raFsOpen) return;
  const owner = _raFsCurrentOwner();
  const list = _raBookmarksFor(owner);
  if (list === null) {
    // Not fetched yet for this owner — kick off the load. _raLoadBookmarks
    // calls _raRerenderBookmarkOwner when it lands, which calls back into
    // this function (via the ra-fullscreen branch added below) once the
    // list is actually there.
    if (!_raBookmarksChecked(owner)) _raLoadBookmarks(owner);
    return;
  }
  const toggle = document.getElementById('ra-fs-bookmarks-toggle');
  if (toggle) toggle.textContent = list.length ? `🔖 ${list.length}` : '🔖';
  const panel = document.getElementById('ra-fs-bookmarks');
  if (panel) {
    if (_raFsBookmarksOpen && list.length) {
      panel.style.display = '';
      // This runs on every sentence change (via _raFsUpdate); only touch the
      // DOM when the rows actually differ, so a ✕ about to be clicked isn't
      // replaced under the finger.
      const html = _raBookmarksHtml(owner);
      if (panel.dataset.rendered !== html) { panel.innerHTML = html; panel.dataset.rendered = html; }
    } else {
      panel.style.display = 'none';
    }
  }
  // Mark the bookmarked lines with a ☆ (CSS ::before, see style.css) — line
  // index i in #ra-fs-text corresponds 1:1 to _raPlayer.cues[i], same
  // ordering _raFsRenderLines() built them in.
  const container = document.getElementById('ra-fs-text');
  if (container) {
    const marked = new Set(list.map(b => _raCueIndexForMs(_raPlayer.cues, b.position_ms)));
    const lines = container.children;
    for (let i = 0; i < lines.length; i++) {
      lines[i].classList.toggle('has-bookmark', marked.has(i));
    }
  }
}

// j: jump back to the nearest earlier bookmark. Subtracting 1.5s from the
// current position (rather than comparing against it directly) means
// pressing j repeatedly walks further back through the list instead of
// landing on the bookmark we just jumped to every time.
function _raFsJumpBackBookmark() {
  const list = _raBookmarksFor(_raFsCurrentOwner());
  if (!list || !list.length) return;
  const pos = _raPlayer.lastMs || 0;
  const earlier = list.filter(b => b.position_ms < pos - 1500);
  const target = earlier.length ? earlier[earlier.length - 1] : list[list.length - 1];
  raJumpToBookmark(target.id);
}

let _raFsKeysBound = false;

function _raBindFsKeys() {
  if (_raFsKeysBound) return;
  _raFsKeysBound = true;
  document.addEventListener('keydown', (e) => {
    if (!_raFsOpen) return;
    if (e.key === 'Escape') { _raCloseFullscreen(); return; }
    // #1109 moves the app's search box INTO this screen, so "is a field
    // focused" is not hypothetical here — without this guard, typing "sad"
    // into it would skip the audio around instead of searching.
    const t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ''))) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;   // leave browser/OS shortcuts alone
    // ←/→ the seconds jump, s/d the block jump (#1155), Space play/pause
    // (#1165). All mirror the buttons exactly — same functions, so they can't
    // drift apart. Space is bound HERE and not globally on purpose: it is
    // "reveal answer" in review, play in the story modal, and plain page
    // scrolling everywhere else.
    if (e.code === 'Space') { toggleReadalong(); e.preventDefault(); return; }
    // #1206: same speed keys as review (`rate-minus`/`rate-plus`, rebindable in
    // settings), same 0.05 step. setKnowledgeTtsRate() updates the slider and
    // the playing audio, so this can't drift from the on-screen control.
    // _raFsUpdateRate() is needed explicitly: _raFsUpdate only repaints on
    // play/pause/seek, so the slider would otherwise lag the audio.
    if (e.key === _key('rate-minus')) { setKnowledgeTtsRate(_kTtsRate - REVIEW_RATE_STEP); _raFsUpdateRate(); e.preventDefault(); return; }
    if (e.key === _key('rate-plus'))  { setKnowledgeTtsRate(_kTtsRate + REVIEW_RATE_STEP); _raFsUpdateRate(); e.preventDefault(); return; }
    const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (key === 'ArrowLeft') _raSeekBy(-_raSkipSeconds);
    else if (key === 'ArrowRight') _raSeekBy(_raSkipSeconds);
    else if (key === 's') _raSkipSentence(-1);
    else if (key === 'd') _raSkipSentence(1);
    // #1208: b bookmarks the current moment, j jumps back to the previous
    // bookmark — mirrors the ☆/🔖 buttons exactly, same functions.
    else if (key === 'b') raAddBookmark();
    else if (key === 'j') _raFsJumpBackBookmark();
    else return;
    e.preventDefault();   // ←/→ would otherwise scroll the line list sideways
  });
}

// Builds the one-line-per-cue text and wires up word-tapping — only when the
// track has actually changed (_raFsRenderedKey guard), never on the timer
// tick that drives highlighting.
function _raFsRenderLines() {
  const player = _raPlayer;
  if (_raFsRenderedKey === player.key) return;
  const container = document.getElementById('ra-fs-text');
  if (!container) return;
  // Only the CHILDREN are rebuilt — #ra-fs-text itself is a static element in
  // index.html and never gets recreated, so the delegated click listener
  // bound below (guarded by container.dataset.fsBound) stays valid across
  // every track switch; re-binding it here would stack a second listener on
  // the same node each time the track changes.
  container.innerHTML = '';
  player.cues.forEach((cue, idx) => {
    const line = document.createElement('div');
    line.className = 'ra-fs-line';
    line.dataset.idx = String(idx);
    // Built with textContent, not innerHTML — this text comes from a
    // transcript/translation, never trusted markup (same rule as every
    // other AI/scraped text in this app).
    line.textContent = cue.text || '';
    container.appendChild(line);
  });
  _raFsActiveIdx = -1;  // the old highlighted element no longer exists after the rebuild above

  // #1177: register this container for gloss-reveal RIGHT NOW, not after the
  // /api/new-words round trip below — _makeWordsTappable() only calls
  // _initGlossReveal() once it resolves, which used to mean the first 译 tap
  // right after opening full-screen landed on a container _glossRoots didn't
  // know about yet and did nothing. _initGlossReveal is idempotent (the Set
  // add and the swipe-listener bind are both guarded), so this doesn't
  // conflict with the one _makeWordsTappable() does moments later.
  _initGlossReveal(container);

  // #1105: this screen needs a tappable word list too. Reuse it if it's
  // already loaded for this exact track+lang; otherwise fetch one — same
  // "new-words" endpoint the detail pages use (#1006), not a second
  // word-lookup path.
  if (_raFsWordTableKey !== player.key) {
    const fullText = player.cues.map(c => c.text || '').join('\n');
    api('POST', '/api/new-words', { text: fullText, lang: player.lang, mode: 'new' })
      .then(data => {
        if (_raFsRenderedKey !== player.key) return;  // track changed again while this was in flight
        setWordTable(data.words || [], player.lang);
        _raFsWordTableKey = player.key;
        _makeWordsTappable(container, fullText);
      })
      .catch(e => {
        const hint = document.createElement('p');
        hint.className = 'keymap-hint';
        hint.textContent = 'Could not load the word list — tapping words is unavailable right now.';
        container.insertBefore(hint, container.firstChild);
      });
  } else {
    // Already the right table (e.g. reopening full-screen for the same
    // track without navigating away) — still needs the tap spans wired up
    // on this freshly rebuilt container.
    _makeWordsTappable(container, player.cues.map(c => c.text || '').join('\n'));
  }

  if (!container.dataset.fsBound) {
    container.dataset.fsBound = '1';
    container.addEventListener('click', (e) => {
      // Tapping a word looks up its meaning — it must never ALSO jump
      // playback, same rule _raBindContainerClicks already enforces for the
      // detail-page text.
      if (e.target.closest && e.target.closest('.tap-word, .known-word, .gloss-word')) return;
      const line = e.target.closest('.ra-fs-line');
      if (!line) return;
      _raPlayAt(Number(line.dataset.idx));
    });
  }

  _raFsRenderedKey = player.key;
}

// #1109: the rate control here is a continuous <input type=range>, not the
// fixed-step <select> the detail-page toolbar and mini player use. Every
// change goes through the one function (setKnowledgeTtsRate) that already
// clamps/persists/applies it to _sharedAudio — this is just the slider's
// onchange wiring plus the drag guard below.
function _raFsRateInput(value) {
  _raRangeFill(document.getElementById('ra-fs-rate'));   // #1260
  setKnowledgeTtsRate(value);
  _raFsRateDragging = true;
  clearTimeout(_raFsRateDragTimer);
  // Same debounce shape as _raFsSeekInput: a beat after the finger stops
  // moving, this flag drops so _raFsUpdateRate resumes writing .value again.
  _raFsRateDragTimer = setTimeout(() => { _raFsRateDragging = false; }, 150);
  _raFsUpdateRate();  // the label must follow the finger; the guard above keeps it off the slider's own .value
}

// Syncs the slider + its label to _kTtsRate. Split out of _raFsUpdate so
// _raFsRateInput can call it too (to refresh the label immediately while
// dragging, without touching the slider's own .value mid-drag — see below).
function _raFsUpdateRate() {
  const label = document.getElementById('ra-fs-rate-label');
  if (label) label.textContent = `${_kTtsRate}×`;
  // Don't fight a finger that's mid-drag on the slider — same reasoning as
  // _raFsUpdateProgress's _raFsSeeking guard on #ra-fs-seek. Rewriting
  // .value here while the pointer is still down would make the thumb jump
  // under the finger.
  if (_raFsRateDragging) return;
  const rate = document.getElementById('ra-fs-rate');
  if (rate) { rate.value = String(_kTtsRate); _raRangeFill(rate); }
}

// Repaints title/toggle/rate controls and the active-line highlight —
// called from _raUpdateBar, i.e. on every real state change (play/pause/seek/
// stop/idx change), never from the raw timer tick.
function _raFsUpdate() {
  if (!_raFsOpen) return;
  // The queue (#1084) can advance to a different item while this screen is
  // open — the guard inside makes this a no-op for the common case where the
  // track hasn't changed, so it's cheap enough to check on every repaint.
  _raFsRenderLines();
  const player = _raPlayer;
  const title = document.getElementById('ra-fs-title');
  if (title) title.textContent = player.title || '…';
  const toggle = document.getElementById('ra-fs-toggle');
  if (toggle) {   // #1260: SVG icons switched by CSS (.is-playing)
    toggle.classList.toggle('is-playing', !!player.playing);
    toggle.setAttribute('aria-label', player.playing ? 'Pause' : 'Play');
  }
  const fsEl = document.getElementById('ra-fullscreen');
  if (fsEl) fsEl.classList.toggle('is-playing', !!player.playing);

  _raFsUpdateRate();
  _raFsUpdateSkip();   // #1152: labels follow the setting
  _raFsUpdateStep();   // #1186: Step toggle reflects the setting

  // A freshly opened, paused player previews the saved line without
  // pretending playback has started (Play still consumes resumeMs).
  const previewIdx = player.activeIdx < 0 && player.resumeMs && !player.resumeConsumed
    ? _raCueIndexForMs(player.cues, player.resumeMs) : player.activeIdx;
  _raFsSetActive(previewIdx);
  _raFsUpdateBookmarks();  // #1208: toggle label + panel + ☆ line markers
}

// Highlights the active line and dims everything before it. Cheap on the
// common case (idx unchanged -> early return, since this runs every tick via
// _raOnTimeUpdate -> _raUpdateBar); when it DOES change, a single pass over
// all lines is acceptable — the line count is the sentence count of one
// article/chapter, i.e. low hundreds at most, not the tens of thousands a
// per-tick full-table scan elsewhere in this file would be unacceptable for.
// #1184: px between the active block's bottom and the text container's bottom edge.
const _RA_FS_BOTTOM_GAP = 16;

// #1184: the active block sits at the BOTTOM of the viewport, as the last
// thing visible — Daniel reads the lines already spoken above it, not what is
// coming. line.offsetHeight already includes the gloss-on German translation
// (rendered via ::after), so with translations on the translation is the last
// visible thing instead; same formula either way. A block taller than the
// container pins to the top so its start is at least readable.
// _RA_FS_BOTTOM_GAP keeps it clear of the container's bottom edge.
// Also called from _ensureSentenceGlosses when a translation lands under the
// active line: keeping the line's top fixed there (the generic anchor
// compensation) would push the new translation below the bottom edge.
function _raFsScrollLineIntoPlace(line, container, smooth) {
  const bottomAligned = line.offsetTop + line.offsetHeight - container.clientHeight + _RA_FS_BOTTOM_GAP;
  const top = line.offsetHeight > container.clientHeight ? line.offsetTop : bottomAligned;
  container.scrollTo({ top: Math.max(0, top), behavior: smooth ? 'smooth' : 'auto' });
}

function _raFsSetActive(idx) {
  if (!_raFsOpen || idx === _raFsActiveIdx) return;
  const container = document.getElementById('ra-fs-text');
  if (container) {
    const lines = container.children;
    for (let i = 0; i < lines.length; i++) {
      const el = lines[i];
      el.classList.toggle('is-active', i === idx);
      el.classList.toggle('is-past', i < idx);
    }
    if (idx >= 0 && lines[idx]) {
      // Scrolls the CONTAINER, not the window — #ra-fs-text has its own
      // overflow-y:auto (see style.css), unlike the detail-page's
      // _raScrollToActive which scrolls the whole window.
      _raFsScrollLineIntoPlace(lines[idx], container, true);
    }
  }
  _raFsActiveIdx = idx;
}

// Cheap per-tick repaint (seek bar position + elapsed/total text) — called
// from _raUpdateMiniProgress, the same ~4x/second choke point the mini
// player's fill bar already uses, rather than a second timer.
function _raFsUpdateProgress() {
  if (!_raFsOpen) return;
  const player = _raPlayer;
  const durationMs = player.durationMs || ((_sharedAudio && isFinite(_sharedAudio.duration)) ? _sharedAudio.duration * 1000 : 0);
  const posMs = typeof player.lastMs === 'number' ? player.lastMs : 0;
  const pos = document.getElementById('ra-fs-pos');
  if (pos) pos.textContent = _raFormatMs(posMs);
  const dur = document.getElementById('ra-fs-dur');
  if (dur) dur.textContent = _raFormatMs(durationMs);
  // Don't fight a finger that's mid-drag on the slider — see _raFsSeekInput.
  if (_raFsSeeking) return;
  const seek = document.getElementById('ra-fs-seek');
  if (seek) {
    seek.value = String(durationMs > 0 ? Math.min(1000, Math.max(0, Math.round(posMs / durationMs * 1000))) : 0);
    _raRangeFill(seek);
  }
}

// (#1260) Native range inputs can't colour the already-played part
// cross-browser, so the track gradient reads this --fill custom property.
function _raRangeFill(el) {
  if (!el) return;
  const min = Number(el.min) || 0, max = Number(el.max) || 100;
  const pct = max > min ? (Number(el.value) - min) / (max - min) * 100 : 0;
  el.style.setProperty('--fill', `${Math.max(0, Math.min(100, pct))}%`);
}

let _raFsSeekTimer = null;

function _raFsSeekInput(value) {
  _raRangeFill(document.getElementById('ra-fs-seek'));   // #1260: the filled part follows the finger
  _raFsSeeking = true;
  clearTimeout(_raFsSeekTimer);
  // Commits the seek a beat after the finger stops moving, rather than on
  // every input event (dragging fires this continuously) or waiting for a
  // separate 'change' event this <input type=range> may not reliably send
  // consistently across touch browsers.
  _raFsSeekTimer = setTimeout(() => {
    _raFsSeeking = false;
    const durationMs = _raPlayer.durationMs ||
      ((_sharedAudio && isFinite(_sharedAudio.duration)) ? _sharedAudio.duration * 1000 : 0);
    if (durationMs > 0) _raSeekTo(Number(value) / 1000 * durationMs);
  }, 150);
}

// Seeks the shared audio element to an absolute position, WITHOUT
// re-fetching the file if it's already the one loaded — the general-purpose
// counterpart _raPlayAt doesn't expose (it always seeks to a CUE boundary,
// never an arbitrary ms). Used by both ±15s and the seek bar.
function _raSeekTo(ms) {
  const player = _raPlayer;
  if (!player.audioUrl || !player.cues.length) return;
  const durationMs = player.durationMs ||
    ((_sharedAudio && isFinite(_sharedAudio.duration)) ? _sharedAudio.duration * 1000 : 0);
  const clamped = Math.max(0, durationMs > 0 ? Math.min(ms, durationMs) : ms);
  const idx = _raCueIndexForMs(player.cues, clamped);
  const a = _sharedAudio;
  // Only touch currentTime directly if the shared element is actually
  // holding OUR audio right now (same check toggleReadalong uses to decide
  // between "resume in place" and "load fresh") — otherwise something else
  // preempted it since we last played, and the correct path is _raPlayAt,
  // which reloads the right source and seeks after it's ready.
  if (a && a.src && a.src === new URL(player.audioUrl, location.href).href) {
    try { a.currentTime = clamped / 1000; } catch (_) {}
    player.lastMs = clamped;
    player.activeIdx = idx;
    _raHighlight(idx);
    _raUpdateBar();
  } else {
    _raPlayAt(idx, clamped);
  }
}

function _raSeekBy(seconds) {
  if (!_raPlayer.key) return;
  _raSeekTo((_raPlayer.lastMs || 0) + seconds * 1000);
}

// ── Skip controls (#1152) ─────────────────────────────────────────────────
//
// Three grains of "jump". Arbitrary-time jumps route through _raSeekTo;
// sentence jumps deliberately route through _raPlayAt so either sentence
// button always starts playback, including from a paused state.
//
//  - N seconds: the amount is now a setting (default 10). It used to be a
//    hard-wired 15 that nobody could change.
//  - one sentence: a cue IS a sentence, so this is just ±1 in player.cues.
//    (#1152 had this AND a paragraph jump; #1155 kept only the paragraph one;
//    #1167 settled on the sentence — one grain, the one he actually uses.)
const RA_SKIP_CHOICES = [5, 10, 15, 30, 60];
let _raSkipSeconds = (() => {
  const v = parseInt(localStorage.getItem('readalongSkipSeconds'), 10);
  return RA_SKIP_CHOICES.includes(v) ? v : 10;
})();

// #1186: sentence-step mode — playback pauses at the end of every sentence
// and ▶ plays the next one (intensive listening / shadowing). Off by default;
// the choice sticks across sessions like the skip amount above.
let _raSentenceStep = (() => {
  try { return localStorage.getItem('readalongSentenceStep') === '1'; } catch (_) { return false; }
})();

function toggleReadalongStep() {
  _raSentenceStep = !_raSentenceStep;
  try { localStorage.setItem('readalongSentenceStep', _raSentenceStep ? '1' : '0'); } catch (_) {}
  // Switching it OFF while paused at a sentence end: the next ▶ should just
  // resume, not jump a sentence ahead.
  if (!_raSentenceStep) _raPlayer.stepPaused = false;
  _raFsUpdateStep();
}

function _raFsUpdateStep() {
  const btn = document.getElementById('ra-fs-step');
  if (btn) btn.classList.toggle('is-on', _raSentenceStep);
}

function setReadalongSkipSeconds(value) {
  const v = parseInt(value, 10);
  if (!RA_SKIP_CHOICES.includes(v)) return;   // an unknown value would persist and then silently reset on next launch
  _raSkipSeconds = v;
  try { localStorage.setItem('readalongSkipSeconds', String(v)); } catch (_) {}
  _raFsUpdateSkip();
  // #1083: the lock screen's own ±buttons use this same number.
  _raUpdateMediaSession();
}

// Where we are in cue terms right now. activeIdx is -1 before the first play
// and after a stop; the saved/last position is the honest answer then.
function _raCurrentIdx() {
  const player = _raPlayer;
  if (!player.cues.length) return -1;
  if (player.activeIdx >= 0) return player.activeIdx;
  return Math.max(0, _raCueIndexForMs(player.cues, player.lastMs || 0));
}

// One cue is one sentence (#1167 — the block-level jump #1155 put here was
// the wrong grain; Daniel wants "that sentence again", not "that paragraph").
// #1178: "previous" behaves like every music player's ⏮ — if we're more
// than _RA_RESTART_MS into the current sentence, the first press restarts
// THIS sentence ("say that again"); only from (near) its start does it go
// to the one before. "Next" is unconditional.
const _RA_RESTART_MS = 1000;

function _raSkipSentence(dir) {
  const player = _raPlayer;
  if (!player.key) return;
  const cur = _raCurrentIdx();
  if (cur < 0) return;
  let target = cur + dir;
  if (dir < 0 && (player.lastMs || 0) - player.cues[cur].start_ms > _RA_RESTART_MS) target = cur;
  target = Math.min(player.cues.length - 1, Math.max(0, target));
  _raPlayAt(target);
}

// Labels of the ±seconds buttons follow the setting. Called from _raFsUpdate
// and from setReadalongSkipSeconds.
function _raFsUpdateSkip() {
  const back = document.getElementById('ra-fs-back');
  const fwd = document.getElementById('ra-fs-fwd');
  if (back) { back.textContent = `⏪ ${_raSkipSeconds}`; back.title = `Back ${_raSkipSeconds} seconds (←)`; }
  if (fwd) { fwd.textContent = `${_raSkipSeconds} ⏩`; fwd.title = `Forward ${_raSkipSeconds} seconds (→)`; }
  const sel = document.getElementById('ra-fs-skip');
  if (sel && sel.value !== String(_raSkipSeconds)) sel.value = String(_raSkipSeconds);
}

// ── Lock screen / headset / background controls (#1083, the other half of
// #1081) ─────────────────────────────────────────────────────────────────
//
// Media Session API — capability-checked and entirely additive. A browser
// without it (most desktop browsers still, some in-app webviews) just never
// runs any of this; read-along playback behaves exactly as before.
//
// iOS gotchas (verified against real behavior, not just the spec):
//  - metadata/action handlers only "stick" once real playback has begun
//    inside a user gesture. Every call site below (_raUpdateBar, reached
//    from toggleReadalong/_raPlayAt, both always inside a button's onclick)
//    is already inside that gesture chain — nothing calls this from _raSync
//    or from a passive render.
//  - the lock screen only shows controls while audio is actually audible;
//    once paused for a while it disappears on its own. That's the OS, not a
//    bug to fix here.
function _raUpdateMediaSession() {
  if (!('mediaSession' in navigator)) return;
  const player = _raPlayer;
  if (!player.key || !player.audioUrl) return;
  try {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: player.title || 'Reading along',
      artist: 'biangbiangmian3000',
      // No per-item artwork exists (knowledge items and book pages have
      // none in this app) — a made-up placeholder cover would be worse than
      // just leaving this unset, so it's deliberately omitted.
    });
  } catch (_) {}
  navigator.mediaSession.playbackState = player.playing ? 'playing' : 'paused';
  navigator.mediaSession.setActionHandler('play', () => toggleReadalong());
  navigator.mediaSession.setActionHandler('pause', () => toggleReadalong());
  navigator.mediaSession.setActionHandler('seekbackward', (details) => {
    const a = _sharedAudio;
    if (!a) return;
    try { a.currentTime = Math.max(0, a.currentTime - (details.seekOffset || _raSkipSeconds)); } catch (_) {}
  });
  navigator.mediaSession.setActionHandler('seekforward', (details) => {
    const a = _sharedAudio;
    if (!a || !isFinite(a.duration)) return;
    try { a.currentTime = Math.min(a.duration, a.currentTime + (details.seekOffset || _raSkipSeconds)); } catch (_) {}
  });
  navigator.mediaSession.setActionHandler('seekto', (details) => {
    const a = _sharedAudio;
    if (!a || details.seekTime == null) return;
    try { a.currentTime = details.seekTime; } catch (_) {}
  });
  // #1084: 'nexttrack' only registered when there's actually somewhere to
  // advance to — passing null unregisters the handler entirely, which is how
  // a capable browser hides/disables the lock-screen button instead of
  // showing one that does nothing when pressed (the same reasoning #1083
  // used to leave both handlers off before the queue existed).
  navigator.mediaSession.setActionHandler('nexttrack', _raQueue.length ? _raSkipToNext : null);
  // 'previoustrack' means "restart the current track from 0" (the common
  // Audible/Spotify behavior for a single tap), not "go back to whatever
  // played before it" — this feature only ever tracks a forward queue, there
  // is no play HISTORY anywhere to go back to, so a true "previous" has
  // nothing to point at. Always registered: restarting doesn't depend on the
  // queue having anything in it.
  navigator.mediaSession.setActionHandler('previoustrack', () => {
    const a = _sharedAudio;
    try { if (a) a.currentTime = 0; } catch (_) {}
  });
  _raUpdateMediaSessionPosition();
}

// setPositionState must carry the current playbackRate (#1083) — omitting it
// makes the lock screen's scrubber drift out of sync with real elapsed time
// the moment Daniel listens at anything other than 1× (the #1017 rate
// selector is right there in the same bar he's using this from).
function _raUpdateMediaSessionPosition() {
  if (!('mediaSession' in navigator) || !navigator.mediaSession.setPositionState) return;
  const a = _sharedAudio;
  if (!a || !isFinite(a.duration) || !a.duration) return;
  try {
    navigator.mediaSession.setPositionState({
      duration: a.duration,
      position: Math.min(Math.max(a.currentTime || 0, 0), a.duration),
      playbackRate: a.playbackRate || 1,
    });
  } catch (_) {}
}

function _renderKnowledgeDetail(ep) {
  const el = document.getElementById('view-knowledge-content');
  if (!el) return;
  const kind = ep.kind || 'podcast';
  const isPodcast = kind === 'podcast';
  const contentLabel = kind === 'video' ? 'Subtitles' : kind === 'article' ? 'Article text' :
    kind === 'newsletter' ? 'Newsletter text' : 'Transcript';
  const date = _localDate(ep.published_at || ep.created_at || '');
  // lang (#804): zh reads hsk_words/summary_zh/summary_de exactly as before
  // #804 — not one byte of that path changes. Every other language reads
  // its lazily-generated rendition instead (routes/podcast.py attaches it
  // to the response as ep.rendition / ep.rendition_error).
  const lang = activeLang();
  const isZh = lang === 'zh';
  // Keep the raw word objects around so click handlers can look them up by
  // index instead of serializing them into onclick attributes (avoids
  // quote/apostrophe escaping issues in word_zh/definition_de text).
  // The word list belongs to whatever is on screen: reading the full text
  // and being offered the summary's words would be two different texts'
  // vocabulary side by side.
  const _ft = _knowledgeFulltextFor(ep, lang);
  setWordTable(
    _knowledgeView === 'fulltext' ? ((_ft && _ft.new_words) || [])
      : isZh ? (ep.hsk_words || [])
             : ((ep.rendition && ep.rendition.new_words) || []), lang);
  _podcastDetailEpisodeId = ep.id;
  _knowledgeDetailEpisode = ep;
  const hskTable = wordTableHtml('No HSK vocabulary extracted.');
  // Menu items. Labels are identical to what the handlers restore after they
  // flash "…" / "✓ sent" / "Regenerating…", so the text never drifts. Quick
  // feedback items (copy/notify) close the menu after a beat so the user sees
  // the ✓; the others close at once (they re-render or navigate).
  const closeLater = `var d=this.closest('details');setTimeout(function(){d.open=false;},1400);`;
  const copyItems = [
    _knowledgeOriginalTranscriptText(ep) ? `<button id="knowledge-copy-original-transcript" class="kn-menu-item" onclick="${closeLater}doKnowledgeCopyOriginalTranscript(this)">\u{1F4CB} Copy Transcript in Original Language</button>` : '',
    _knowledgeSummaryText(ep) ? `<button id="knowledge-copy-summary" class="kn-menu-item" onclick="${closeLater}doKnowledgeCopySummary(this)">\u{1F4CB} Copy summary</button>` : '',
  ].filter(Boolean).join('');
  const moreItems = ep.status === 'summarized' ? [
    `<button id="podcast-notify-signal" class="kn-menu-item" onclick="${closeLater}doPodcastNotify('signal')">Send to Signal</button>`,
    `<button id="podcast-notify-email" class="kn-menu-item" onclick="${closeLater}doPodcastNotify('email')">Send Email</button>`,
    `<button id="podcast-regen-summary" class="kn-menu-item" onclick="${closeLater}doPodcastRegenerateSummary()">Regenerate summary</button>`,
    `<button id="knowledge-retag" class="kn-menu-item" onclick="${closeLater}doKnowledgeRetag()">↻ Retag</button>`,
  ].join('') : '';
  const actions = [
    ep.youtube_url ? `<a href="${_escHtml(ep.youtube_url)}" target="_blank" rel="noopener" class="kn-pill">↗ ${isPodcast ? 'YouTube' : 'Source'}</a>` : '',
    isPodcast && ep.spotify_url ? `<a href="${_escHtml(ep.spotify_url)}" target="_blank" rel="noopener" class="kn-pill">↗ Spotify</a>` : '',
    ep.status === 'processing' ? `<span class="keymap-hint">⏳ processing…</span>` : '',
    `<span style="flex:1"></span>`,
    copyItems ? `<details class="kn-menu"><summary class="kn-pill">\u{1F4CB} Copy ▾</summary><div class="kn-menu-pop">${copyItems}</div></details>` : '',
    `<button class="kn-pill" onclick="toggleKnowledgeEdit()" title="Edit details">${_knowledgeEditOpen ? '✕' : '✎'}</button>`,
    moreItems ? `<details class="kn-menu"><summary class="kn-pill" title="More actions">⋯</summary><div class="kn-menu-pop">${moreItems}</div></details>` : '',
  ].filter(Boolean).join('');
  const kindLabel = (typeof KNOWLEDGE_KIND_LABEL !== 'undefined' && KNOWLEDGE_KIND_LABEL[kind]) || '';
  const eyebrow = [_escHtml(kindLabel), _escHtml(ep.author || ''), _escHtml(_knowledgePlatformLabel(ep)), date,
    _knowledgeDiskUsageLabel(ep)].filter(Boolean).join(' · ');
  const trPairs = Array.isArray(ep.transcript_de) ? ep.transcript_de : [];
  const trBody = trPairs.length
    ? trPairs.map(p => `<div class="podcast-tr-pair">
         <div class="podcast-tr-zh">${_escHtml(p.zh || '')}</div>
         <div class="podcast-tr-de">${_escHtml(p.de || '')}</div>
       </div>`).join('')
    : (ep.transcript_zh ? _escHtml(ep.transcript_zh).replace(/\n/g, '<br>') : '');
  const transcript = (trPairs.length || ep.transcript_zh)
    ? `<div class="podcast-transcript-wrap">
         <div class="kn-actions kn-actions-tight">
           <button class="kn-pill" onclick="_togglePodcastTranscript()">Show/hide ${contentLabel.toLowerCase()}</button>
           <button class="kn-pill" id="knowledge-copy-transcript" onclick="doKnowledgeCopyTranscript(this)">\u{1F4CB} Copy ${contentLabel.toLowerCase()} (${trPairs.length ? 'bilingual' : 'original language'})</button>
         </div>
         <div id="podcast-transcript-body" class="podcast-transcript" style="display:none">${trBody}</div>
       </div>`
    : '';
  const summaryBlock = _knowledgeSummaryHtml(ep);

  el.innerHTML = `
    <div class="keymap-panel kn-panel">
      <button class="kn-back" onclick="closeKnowledgeDetail()">← Knowledge</button>
      <div class="kn-eyebrow">${eyebrow}</div>
      <h1 class="kn-title">${_escHtml(ep.title || '(untitled)')}</h1>
      ${_knowledgeTagRowHtml(ep)}
      <div class="kn-actions">${actions}</div>
      ${_knowledgeEditOpen ? _knowledgeEditFormHtml(ep) : ''}
      ${_knowledgeViewTabs(ep)}
      ${_audioBarHtml(ep, lang)}
      ${_knowledgeView === 'fulltext' ? _knowledgeFulltextHtml(ep, lang) : summaryBlock}
    </div>
    <div class="keymap-panel kn-panel">
      <h2 class="keymap-heading">${isZh ? 'HSK vocabulary' : 'New words'}</h2>
      ${hskTable}
    </div>
    <div class="keymap-panel kn-panel">
      <h2 class="keymap-heading">${contentLabel}</h2>
      ${transcript || `<p class="keymap-hint">No ${contentLabel.toLowerCase()} available.</p>`}
    </div>
    ${_knowledgeChatHtml(ep)}`;
  // #967: only the summary/rendition blocks, not the transcript below — the
  // word list was extracted from the summary, and the bilingual transcript
  // columns are for reading along, not for picking words out of.
  ['knowledge-tldr', 'podcast-summary-zh', 'podcast-summary-de', 'podcast-summary-rendition', 'knowledge-fulltext']
    .forEach(id => _makeWordsTappable(document.getElementById(id)));
  // #1049: must run AFTER _makeWordsTappable() above — it inserts the
  // .tap-word spans the read-along map has to walk around (see
  // _raDomIndex's docstring), and the container has to already be live DOM
  // (not a string still being assembled) for the TreeWalker to find anything.
  _raAfterRender(_raOwnerForEpisode(ep, lang));
  // Ask whether a full text already exists (a newsletter's was built when it
  // was processed). GET never generates, so this is cheap and safe to fire
  // on every detail view.
  if (!_knowledgeFulltextChecked(ep, lang) && !_knowledgeFulltextBusy) _loadKnowledgeFulltext(ep.id, lang);
  // The saved conversation (#945) is fetched after the markup exists, so the
  // detail view still renders instantly when the chat request is slow.
  _loadKnowledgeChat(ep.id);
}
