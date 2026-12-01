
// ── Hand-editing an item's metadata (#937) ─────────────────────────────────
// Title/author/platform/date come from RSS, yt-dlp or an AI extraction, and
// all three get it wrong regularly. Everything saved here is recorded server
// side in manual_fields, so no later AI pass overwrites it.
let _knowledgeEditOpen = false;

function toggleKnowledgeEdit() {
  _knowledgeEditOpen = !_knowledgeEditOpen;
  if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode);
}

// Disk usage line (#1054): an audiobook's downloaded mp3 is 300-500 MB and
// the whole server disk is 55 GB (CLAUDE.md) — worth a glance, not a
// separate screen. Omitted entirely when there's nothing on disk (an
// ordinary article/podcast episode with no local audio file at all).
function _knowledgeDiskUsageLabel(ep) {
  const bytes = ep.disk_bytes;
  if (!bytes) return '';
  const mb = bytes / (1024 * 1024);
  const text = mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb.toFixed(0)} MB`;
  return `💾 ${text} on disk`;
}

function _knowledgePlatformLabel(ep) {
  return ep.platform ? (KNOWLEDGE_PLATFORM_LABEL[ep.platform] || ep.platform) : '';
}

function _knowledgeTagRowHtml(ep) {
  const tags = ep.tags || [];
  if (!tags.length) return '';
  return `<div class="knowledge-tag-row" style="margin:6px 0">${tags.map(t =>
    `<span class="knowledge-tag ${t.source === 'ai' ? 'knowledge-tag-ai' : ''}">${_escHtml(t.name)}</span>`
  ).join('')}</div>`;
}

function _knowledgeEditFormHtml(ep) {
  // Every platform the app knows about, plus whatever this row already has —
  // a value typed in by hand or invented by a future ingest path must not
  // silently disappear from its own dropdown.
  const platforms = [...Object.keys(KNOWLEDGE_PLATFORM_LABEL)];
  if (ep.platform && !platforms.includes(ep.platform)) platforms.push(ep.platform);
  const platformOpts = ['<option value="">—</option>'].concat(platforms.map(pl =>
    `<option value="${_escHtml(pl)}" ${ep.platform === pl ? 'selected' : ''}>${_escHtml(KNOWLEDGE_PLATFORM_LABEL[pl] || pl)}</option>`
  )).join('');
  const tagValue = (ep.tags || []).map(t => t.name).join(', ');
  return `<div class="knowledge-edit-form">
    <label class="knowledge-edit-row"><span>Title</span>
      <input type="text" class="edit-input" id="kedit-title" value="${_escHtml(ep.title || '')}"></label>
    <label class="knowledge-edit-row"><span>Author</span>
      <input type="text" class="edit-input" id="kedit-author" value="${_escHtml(ep.author || '')}"></label>
    <label class="knowledge-edit-row"><span>Platform</span>
      <select class="opt-input" id="kedit-platform">${platformOpts}</select></label>
    <label class="knowledge-edit-row"><span>Published</span>
      <input type="text" class="edit-input" id="kedit-published" placeholder="YYYY-MM-DD"
             value="${_escHtml(ep.published_at ? String(ep.published_at).slice(0, 10) : '')}"></label>
    <label class="knowledge-edit-row"><span>Link</span>
      <input type="text" class="edit-input" id="kedit-url" value="${_escHtml(ep.youtube_url || '')}"></label>
    <label class="knowledge-edit-row"><span>Tags</span>
      <input type="text" class="edit-input" id="kedit-tags" list="kedit-tag-options"
             placeholder="comma separated" value="${_escHtml(tagValue)}"></label>
    <datalist id="kedit-tag-options">${
      (_knowledgeFacets?.tags || []).map(t => `<option value="${_escHtml(t.name)}"></option>`).join('')
    }</datalist>
    <div class="knowledge-edit-row">
      <span></span>
      <span style="display:flex;gap:8px;align-items:center">
        <button class="btn-secondary" onclick="saveKnowledgeEdit()">Save</button>
        <span id="kedit-msg" style="font-size:12px;color:var(--muted)"></span>
      </span>
    </div>
    <p class="keymap-hint" style="margin:2px 0 0">Anything you change here is yours — later AI passes leave it alone. Tags saved here are never removed by re-tagging.</p>
  </div>`;
}

async function saveKnowledgeEdit() {
  const ep = _knowledgeDetailEpisode;
  if (!ep) return;
  const msg = document.getElementById('kedit-msg');
  const val = (id) => (document.getElementById(id)?.value || '').trim();
  const payload = {
    title: val('kedit-title'),
    author: val('kedit-author'),
    platform: val('kedit-platform'),
    published_at: val('kedit-published'),
    youtube_url: val('kedit-url'),
    tags: val('kedit-tags').split(',').map(t => t.trim()).filter(Boolean),
  };
  if (msg) msg.textContent = 'Saving…';
  try {
    const updated = await api('PATCH', `/api/podcast/episodes/${ep.id}`, payload);
    // Re-fetch rather than trusting the PATCH response: the detail view also
    // needs the per-language rendition, which the PATCH endpoint knows nothing
    // about (it would come back missing and the summary would blank out).
    _knowledgeEditOpen = false;
    // The facet lists just changed (a new author, a new tag), so drop the
    // cached copy — the filter bar rebuilds from the server on next open.
    _knowledgeFacets = null;
    await openKnowledgeItem(updated?.id || ep.id);
  } catch (e) {
    if (msg) msg.textContent = 'Error: ' + e.message;
  }
}

function _togglePodcastTranscript() {
  const body = document.getElementById('podcast-transcript-body');
  if (!body) return;
  body.style.display = body.style.display === 'none' ? 'block' : 'none';
}

// ── One-click copy of a knowledge item's summary / transcript (#943) ─────────
// The summary is <p>/<b> markup and the transcript is a two-column bilingual
// layout: selecting either by hand is painful, so both get a button that puts
// plain text on the clipboard.

// Plain text out of the summary markup. Everything is pushed through
// _summaryZhHtml first (escape, then whitelist <p>/<b>/<em>/<i>/<br>), so the
// detached div below can never be handed model-written markup verbatim.
function _htmlToPlainText(html) {
  const div = document.createElement('div');
  div.innerHTML = String(html || '').replace(/<br\s*\/?>/gi, '\n');
  const paras = div.querySelectorAll('p');
  if (paras.length) {
    return Array.from(paras).map(p => p.textContent.trim()).filter(Boolean).join('\n\n');
  }
  return div.textContent.trim();
}

// Mirrors _knowledgeSummaryHtml's language split: zh copies both the Chinese
// and the German summary, every other language copies its rendition.
function _knowledgeSummaryText(ep) {
  if (!ep) return '';
  if (activeLang() === 'zh') {
    return [ep.summary_zh, ep.summary_de]
      .map(t => _htmlToPlainText(_summaryZhHtml(t)))
      .filter(Boolean).join('\n\n');
  }
  return ep.rendition ? _htmlToPlainText(_summaryZhHtml(ep.rendition.summary || '')) : '';
}

// transcript_zh stores the source language, regardless of the column name.
// Never rebuild the original from bilingual pairs: those may be translated.
function _knowledgeOriginalTranscriptText(ep) {
  return String((ep && ep.transcript_zh) || '').trim();
}

// Bilingual transcripts (#772) copy as "<Chinese line>\n<other line>" per
// segment; single-language transcripts copy as they are.
function _knowledgeTranscriptText(ep) {
  if (!ep) return '';
  const pairs = Array.isArray(ep.transcript_de) ? ep.transcript_de : [];
  if (pairs.length) {
    return pairs.map(p => [p.zh || '', p.de || ''].map(t => String(t).trim()).filter(Boolean).join('\n'))
                .filter(Boolean).join('\n\n');
  }
  return String(ep.transcript_zh || '').trim();
}

// navigator.clipboard only exists in a secure context — the local/offline
// instance runs on plain http, so keep the old execCommand path as a fallback
// rather than letting the button do nothing there.
function _copyTextFallback(text) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.setAttribute('readonly', '');
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  document.body.removeChild(ta);
  return ok;
}

async function _copyToClipboard(text, btn) {
  if (!text) { showError('Nothing to copy'); return; }
  let ok = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      ok = true;
    }
  } catch (e) { ok = false; }
  if (!ok) ok = _copyTextFallback(text);
  if (!ok) { showError('Could not copy to clipboard'); return; }
  if (!btn) return;
  const original = btn.textContent;
  btn.textContent = '\u2713 Copied';
  setTimeout(() => { btn.textContent = original; }, 1500);
}

function doKnowledgeCopySummary(btn) {
  _copyToClipboard(_knowledgeSummaryText(_knowledgeDetailEpisode), btn);
}

function doKnowledgeCopyOriginalTranscript(btn) {
  _copyToClipboard(_knowledgeOriginalTranscriptText(_knowledgeDetailEpisode), btn);
}

function doKnowledgeCopyTranscript(btn) {
  _copyToClipboard(_knowledgeTranscriptText(_knowledgeDetailEpisode), btn);
}

// Episode id for the currently rendered podcast detail — used by
// doPodcastNotify (#530) so the Send to Signal/Email buttons don't need to
// embed the id in their onclick attribute.
let _podcastDetailEpisodeId = null;

// The full episode object behind the detail view (#943) — the copy buttons
// need summary/transcript text, not just the id.
let _knowledgeDetailEpisode = null;

// Regenerate the summary of the currently shown episode (#567): POST kicks
// off a background thread on the server, then poll the detail endpoint until
// the overlaid status leaves 'processing' and re-render with the new summary.
// A NotebookLM round can take ~10 min, so polling is deliberately patient.
let _podcastRegenTimer = null;

// ↻ Retag (#938): replace this item's machine-guessed tags. Synchronous — one
// cheap call over the summary, not a transcription. Tags Daniel typed himself
// are untouched (the server only replaces source='ai' rows).
async function doKnowledgeRetag() {
  const btn = document.getElementById('knowledge-retag');
  const id = _podcastDetailEpisodeId;
  if (id == null) return;
  if (btn) { btn.disabled = true; btn.textContent = '↻ Tagging…'; }
  try {
    await api('POST', `/api/podcast/episodes/${id}/retag`);
    _knowledgeFacets = null;   // new tags may have entered the vocabulary
    await openKnowledgeItem(id);
  } catch (e) {
    showError('Retag failed: ' + e.message);
    if (btn) { btn.disabled = false; btn.textContent = '↻ Retag'; }
  }
}

async function doPodcastRegenerateSummary() {
  const btn = document.getElementById('podcast-regen-summary');
  const id = _podcastDetailEpisodeId;
  if (!btn || !id) return;
  btn.disabled = true;
  btn.textContent = 'Regenerating…';
  try {
    await api('POST', `/api/podcast/episodes/${id}/regenerate-summary`);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = 'Regenerate summary';
    showError(e.message || 'Failed to start regeneration');
    return;
  }
  const poll = async () => {
    if (_podcastDetailEpisodeId !== id) return; // user navigated away
    try {
      const ep = await api('GET', `/api/podcast/episodes/${id}`);
      if (ep.status !== 'processing') {
        _renderKnowledgeDetail(ep);
        return;
      }
    } catch (e) { /* transient error — keep polling */ }
    _podcastRegenTimer = setTimeout(poll, 5000);
  };
  _podcastRegenTimer = setTimeout(poll, 5000);
}

async function doPodcastNotify(channel) {
  const btnId = channel === 'signal' ? 'podcast-notify-signal' : 'podcast-notify-email';
  const label = channel === 'signal' ? 'Send to Signal' : 'Send Email';
  const btn = document.getElementById(btnId);
  if (!btn || !_podcastDetailEpisodeId) return;
  btn.disabled = true;
  btn.textContent = '…';
  try {
    const result = await api('POST', `/api/podcast/episodes/${_podcastDetailEpisodeId}/notify`, { channel });
    if (result.sent) {
      btn.textContent = '✓ sent';
      setTimeout(() => { btn.disabled = false; btn.textContent = label; }, 2000);
    } else {
      btn.disabled = false;
      btn.textContent = label;
      showError(result.detail || `Failed to send via ${channel}`);
    }
  } catch (e) {
    btn.disabled = false;
    btn.textContent = label;
    showError(e.message || `Failed to send via ${channel}`);
  }
}

// `extraBtn` (#967) is the button of the tap-a-word popup over the text. Both
// it and the table row's own button show the same progress, so a word added
// from the text does not leave a still-clickable "★ List" in the table below
// suggesting nothing happened.
function doWordTableAdd(idx, extraBtn) {
  const btns = [document.getElementById(`word-table-add-${idx}`), extraBtn].filter(Boolean);
  _addWordFromDict(_wordTableWords[idx], btns);
}

// The add itself, keyed on the word dict rather than a table index (#1149):
// the tap panel over a word the annotator did NOT flag has no table row to
// point at, but goes through this very same path — one add pipeline (#643).
// day (#1482): 'list' (default) | 'today' | 'tomorrow' — the tap panel's
// T / T+1 buttons, same targets as the dictionary's (_DICT_ADD_TARGETS).
const _TAP_ADD_LABELS = { list: '★ List', today: 'T', tomorrow: 'T+1' };

function _addWordFromDict(w, btns, day) {
  if (!w || !btns.length) return;
  day = _TAP_ADD_LABELS[day] ? day : 'list';
  // #1293: send the lemma, not the inflected form. `lemma` is a real lemma only
  // when the lexicon found exactly one (else it equals `word`; Chinese entries
  // carry none), so this is a no-op for everything but unambiguous Spanish forms.
  const wordZh = w.lemma || w.word || w.word_zh || '';
  if (!wordZh) return;

  _setWordBtns(btns, '…', { disabled: true });
  // Generation takes ~30s in the background — the other rows stay clickable,
  // so several words can be queued up at once.
  //
  // ★ List by default (#715): a word met while reading goes to the staging
  // area, never straight into today's or tomorrow's review queue. Activating
  // it is a separate, deliberate step in Browse's saved view — or the tap
  // panel's explicit T / T+1 buttons.
  //
  // lang (#804): file the word under the language it was actually read in,
  // not always Chinese — same reasoning as #726's addWordViaAi lang param.
  const wordLang = _wordTableLang;
  addWordViaAi(wordZh, day, (state, text, _deckPath, wordId) => {
    // 'idle' (#888): the "already in your collection" confirmation was
    // cancelled — nothing happened, so put the row's button back as if it
    // had never been clicked.
    if (state === 'idle') {
      _setWordBtns(btns, _TAP_ADD_LABELS[day], { disabled: false, error: false, done: false });
      return;
    }
    if (state === 'done' && wordId) _hintWordSaved(wordZh, wordLang, wordId);
    // Only a failure is worth retrying; a finished add is not repeatable.
    _setWordBtns(btns, text, { disabled: state !== 'error', error: state === 'error',
                               done: state === 'done' });
  }, wordLang);
}

// Same label and state on every button standing for one word — the table row's
// and, when the word was tapped in the text, the popup's (#967).
function _setWordBtns(btns, text, { disabled, error, done } = {}) {
  btns.forEach(b => {
    b.textContent = text;
    if (disabled !== undefined) b.disabled = disabled;
    if (error !== undefined) b.classList.toggle('podcast-add-error', error);
    // #1003: "★ List" -> "★ added to your list" is one word apart at a
    // glance, and a disabled button just looks greyed out — the green state
    // is what actually says "that worked".
    if (done !== undefined) b.classList.toggle('word-table-btn-done', done);
  });
}

// ── New-words table, shared by the knowledge detail page and the book reader ─
//
// Both screens show the same thing — words the annotator flagged in the text
// above, each with ★ List and ✓ Known — so they share one renderer and one
// pair of handlers (#836). A second copy would mean the next fix to the add
// path lands on only one of them, which is exactly what #643 was about.
//
// The word objects are kept in a module-level array so the buttons can look
// them up by index rather than serialising word/definition text (quotes,
// apostrophes) into onclick attributes.
let _wordTableWords = [];
let _wordTableLang = 'zh';

function setWordTable(words, lang) {
  _wordTableWords = words || [];
  _wordTableLang = lang || 'zh';
}

function wordTableHtml(emptyHint) {
  const rows = _wordTableWords.map((w, idx) => `<tr id="word-table-row-${idx}">
      <td class="word-zh">${_escHtml(w.word || w.word_zh || '')}</td>
      <td class="word-pinyin">${_escHtml(w.pinyin || '')}</td>
      <td>${_escHtml(w.definition_de || w.definition || '')}</td>
      <td><button id="word-table-add-${idx}" class="word-table-btn" onclick="doWordTableAdd(${idx})" title="Add to the ★ List">★ List</button></td>
      <td><button id="word-table-known-${idx}" class="word-table-btn" onclick="doWordTableKnown(${idx})" title="I already know this word — stop flagging it">✓ Known</button></td>
    </tr>`).join('');
  if (!rows) return `<p class="keymap-hint">${_escHtml(emptyHint)}</p>`;
  return `<div class="word-table-wrap"><table class="cost-table cost-table-compact"><thead><tr><th>Word</th><th>Pinyin</th><th>German</th><th>Save</th><th>Known</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}


// "✓ Known" in the HSK word table (#710): Daniel already knows this word, it
// just never made it into the collection. One background POST — no reload, no
// re-render of the episode, the other rows stay clickable.
//
// The row is greyed out immediately rather than removed: the annotations in
// the summary text above were baked in when it was generated and don't change,
// so making the row vanish would suggest the word is gone from the page when
// it plainly isn't. What actually changes is the NEXT summary.
function doWordTableKnown(idx, extraBtn) {
  const btns = [document.getElementById(`word-table-known-${idx}`), extraBtn].filter(Boolean);
  _markKnownFromDict(_wordTableWords[idx], btns, idx);
}

// ✨ Generate entry in the tap panel (#1149): the ★ List add, then the
// entry opens itself once it lands. On success the word gets its id so a
// second tap on the same word offers 📖 Details instead of generating again.
function _generateEntryFromDict(w, btn) {
  const wordZh = w.word || w.word_zh || '';
  if (!wordZh) return;
  _setWordBtns([btn], '…', { disabled: true });
  const wordLang = _wordTableLang;
  addWordViaAi(wordZh, 'list', (state, text, _deckPath, wordId) => {
    if (state === 'idle') {
      _setWordBtns([btn], '✨ Generate entry', { disabled: false, error: false, done: false });
      return;
    }
    _setWordBtns([btn], text, { disabled: state !== 'error', error: state === 'error',
                                done: state === 'done' });
    if (state === 'done' && wordId) {
      w.word_id = wordId;
      _hintWordSaved(wordZh, wordLang, wordId);
      closeWordActions();
      openWordDetailPopup(wordId);
    }
  }, wordLang);
}

// Same split as _addWordFromDict (#1149): the gloss-word panel marks a word
// known without a table row behind it. `rowIdx` is only for greying the
// table row when there is one.
function _markKnownFromDict(w, btns, rowIdx) {
  if (!w || !btns.length) return;
  // #1293: mark the lemma known, so "fui"-type forms retire the whole word.
  const wordZh = w.lemma || w.word || w.word_zh || '';
  if (!wordZh) return;

  _setWordBtns(btns, '…', { disabled: true });
  // lang (#804): known_words is per-language — see markWordKnown's docstring.
  markWordKnown(wordZh, _wordTableLang).then(() => {
    _setWordBtns(btns, '✓ marked known', { done: true });
    if (rowIdx !== undefined) {
      document.getElementById(`word-table-row-${rowIdx}`)?.classList.add('podcast-word-known');
    }
  }).catch(e => {
    // only a failure is worth retrying
    _setWordBtns(btns, e.message || 'failed', { disabled: false, error: true, done: false });
  });
}

// ── Tapping a new word in the text itself (#967) ────────────────────────────
//
// The word table under the text already offers ★ List and ✓ Known, but while
// reading, the eye is up in the sentence and the hand has to go hunt for the
// same word in a table below — on a phone especially. The Chrome extension
// solves this on the desktop (K / Shift+K over any word); a phone cannot run
// extensions at all, which is what this is for.
//
// Every caller sets the word table (setWordTable()) immediately before
// calling this: knowledge detail, book page, and — since #1191 — the source
// summary popup on the story loading screen, which shares
// _knowledgeSummaryHtml() with the detail page's summary view. A caller
// that skipped setWordTable() first would wrap against whatever list the
// previous screen left behind.
function _makeWordsTappable(root, glossText) {
  if (!root) return;
  // Captured before any DOM mutation below — the #1018 all-words fetch at
  // the bottom needs the ORIGINAL text. Since #1111 there is no hidden gloss
  // text node to worry about folding in any more (glosses render from a CSS
  // ::after on the block, never as DOM text), but the mutation below still
  // rewraps text into <span>s, so capturing textContent first is still right.
  //
  // The text sent for segmentation. Callers whose DOM is not the plain
  // sentence pass it explicitly — the listening hint (#1006) renders masked
  // characters ("__的__"), and sending that would both waste the request and
  // poison the per-text cache with a garbage entry. Everyone else keeps
  // reading it off the DOM as before.
  const originalText = glossText || root.textContent;

  if (_wordTableWords.length) {
    const isZh = _wordTableLang === 'zh';
    // First index wins: the table is in order of first appearance, and a word
    // repeated in the list would otherwise point the text at the later row.
    const index = new Map();
    _wordTableWords.forEach((w, i) => {
      const key = (w.word || w.word_zh || '').trim();
      if (key && !index.has(isZh ? key : key.toLowerCase())) {
        index.set(isZh ? key : key.toLowerCase(), i);
      }
    });
    // A bare `return` here would also skip the gloss-reveal binding and the
    // #1018 all-words fetch below — this only needs to skip the new-word
    // wrapping itself.
    if (index.size) {
    // Longest first, so "大语言模型" wins over "模型" at the same position.
    const alternation = [...index.keys()]
      .sort((a, b) => b.length - a.length)
      .map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
      .join('|');
    const re = new RegExp(`(${alternation})`, isZh ? 'g' : 'gi');

    const nodes = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) nodes.push(walker.currentNode);

    nodes.forEach(node => {
      const text = node.nodeValue;
      if (!text || !text.trim()) return;
      re.lastIndex = 0;
      let match, cursor = 0, frag = null;
      while ((match = re.exec(text)) !== null) {
        // Letter boundaries are checked here rather than with a lookbehind in
        // the pattern: Safari only learned lookbehind in 16.4, and a phone is
        // exactly where this feature matters. Chinese needs no check — it has
        // no letter boundaries to respect.
        if (!isZh && (_isLetter(text[match.index - 1]) ||
                      _isLetter(text[match.index + match[0].length]))) continue;
        frag = frag || document.createDocumentFragment();
        frag.appendChild(document.createTextNode(text.slice(cursor, match.index)));
        const wordIdx = index.get(isZh ? match[0] : match[0].toLowerCase());
        const span = document.createElement('span');
        span.className = 'tap-word';
        span.dataset.wordIdx = String(wordIdx);
        span.appendChild(document.createTextNode(match[0]));
        // #1111: no more per-word gloss text node here — gloss-on now shows one
        // whole-sentence German translation per block (see _ensureSentenceGlosses
        // below), rendered from a CSS ::after so it never becomes a text node
        // read-along's DOM walk or the segmentation call above would trip over.
        frag.appendChild(span);
        cursor = match.index + match[0].length;
      }
      if (!frag) return;
      frag.appendChild(document.createTextNode(text.slice(cursor)));
      node.parentNode.replaceChild(frag, node);
    });

    }
  }

  // Bound once per element (#1006): the listening hint re-renders into the
  // same node on every slider move, and a second listener would mean two
  // panels opening for one tap.
  //
  // Bound outside the new-word block (#1042): the all-words pass below lands
  // asynchronously and adds its own tappable spans, so the listener has to
  // exist even on a text whose new-word list is empty.
  if (!root.dataset.tapBound) {
    root.dataset.tapBound = '1';
    root.addEventListener('click', (e) => {
      const span = e.target.closest?.('.tap-word, .gloss-word');
      if (!span) return;
      e.preventDefault();
      // #1049: the read-along player binds its own click-to-seek listener on
      // this exact same element (podcast-summary-zh etc.) to jump playback to
      // wherever was tapped. Without this, every word lookup would ALSO jump
      // the audio — checking a word must never move the tape.
      e.stopPropagation();
      if (span.dataset.wordIdx !== undefined) _openWordActions(Number(span.dataset.wordIdx), span);
      else _openKnownWordActions(span.dataset.glossKey, span);
    });
  }

  _initGlossReveal(root);

  // #1018: everything else in the text gets glossed too, not just the new
  // words above — fetched live (once per unique text+lang, cached both here
  // and per-word on the server) and layered in as a second, non-interactive
  // pass once it lands. Never blocks the first pass above.
  if (originalText && originalText.trim()) {
    _fetchAllWords(originalText, _wordTableLang).then(words => {
      if (!root.isConnected) return;   // page moved on while this was in flight
      _wrapAllWordGlosses(root, words);
    });
  }
}

// ── Glossing every word, not just the new ones (#1018) ─────────────────────
//
// #996 only ever glossed the new-word table. This fetches the live
// "everything" list once per unique (lang, text) and caches the in-flight
// promise so re-renders of the same sentence (the listening-hint slider
// moves, a card reappears) never refetch. Server-side, the words are cached
// per-process too (zh_annotate._translation_cache / annotate.romance's
// batch), so a repeat visit after the page cache is gone is still fast.
let _allWordsCache = new Map();
// The same results, once they have landed — the listening hint (#1077) needs
// them synchronously while it builds its markup, and re-rendering on every
// slider move must not re-await a promise that already resolved.
let _allWordsResolved = new Map();
const _allWordsErrors = new Set();

function _allWordsKey(text, lang) { return (lang || 'zh') + '\n' + text; }

// undefined = not fetched yet (or still in flight); an array (possibly empty)
// = the answer, failures included.
function _allWordsSync(text, lang) { return _allWordsResolved.get(_allWordsKey(text, lang)); }

function _fetchAllWords(text, lang) {
  const key = _allWordsKey(text, lang);
  if (_allWordsCache.has(key)) return _allWordsCache.get(key);
  const promise = api('POST', '/api/new-words', { text, lang, mode: 'all' })
    .then(r => {
      const words = r.words || [];
      _allWordsResolved.set(key, words);
      return words;
    })
    .catch(() => {
      _allWordsErrors.add(key);
      _allWordsResolved.set(key, []);
      return [];
    });
  _allWordsCache.set(key, promise);
  return promise;
}

// Second pass: wraps whatever text in `root` is NOT already inside a
// .tap-word span (the new-word pass above already claimed those — re-matching
// them would double the translation into the hidden gloss text it left
// behind).
//
// Two kinds of span come out of it (#1042):
//   .gloss-word   — display-only, as #1018 left it. Daniel knows the word and
//                   there is nothing saved about it to open.
//   .known-word   — the word has an entry (word_id from the server), so it is
//                   tappable and its panel leads to the full entry. These are
//                   exactly the words he studied, i.e. the ones he is most
//                   likely to want to look up again while reading.
// Neither gets the ★ List / ✓ Known panel: that is for new words only (#967).
let _glossWordIndex = new Map();   // match key -> the word dict from the server

function _wrapAllWordGlosses(root, words) {
  if (!root || !words || !words.length) return;
  const isZh = _wordTableLang === 'zh';
  const index = new Map();
  words.forEach(w => {
    const key = (w.word || '').trim();
    const gloss = (w.definition_de || '').trim();
    // A word with an entry stays tappable even without a gloss — the entry
    // itself is the answer, and it is a better one than a machine translation.
    // #1042 used to drop a word with no gloss and no entry. It is still worth
    // wrapping (#1110): the panel shows its pinyin, and a word that opens
    // nothing at all reads as "the app doesn't know this word".
    if (!key) return;
    const k = isZh ? key : key.toLowerCase();
    if (index.has(k)) return;
    index.set(k, gloss);
    _glossWordIndex.set(k, w);
  });
  if (!index.size) return;
  const alternation = [...index.keys()]
    .sort((a, b) => b.length - a.length)
    .map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    .join('|');
  const re = new RegExp(`(${alternation})`, isZh ? 'g' : 'gi');

  const nodes = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      return node.parentElement && node.parentElement.closest('.tap-word')
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
    }
  });
  while (walker.nextNode()) nodes.push(walker.currentNode);

  nodes.forEach(node => {
    const text = node.nodeValue;
    if (!text || !text.trim()) return;
    re.lastIndex = 0;
    let match, cursor = 0, frag = null;
    while ((match = re.exec(text)) !== null) {
      if (!isZh && (_isLetter(text[match.index - 1]) ||
                    _isLetter(text[match.index + match[0].length]))) continue;
      frag = frag || document.createDocumentFragment();
      frag.appendChild(document.createTextNode(text.slice(cursor, match.index)));
      const key = isZh ? match[0] : match[0].toLowerCase();
      const span = document.createElement('span');
      const entry = _glossWordIndex.get(key);
      span.className = entry && entry.word_id ? 'gloss-word known-word' : 'gloss-word';
      // Every word carries the key, entry or not (#1110): tapping any word
      // must show its pinyin + gloss. Only the class differs, and with it
      // whether the panel offers 📖 Details.
      span.dataset.glossKey = key;
      span.appendChild(document.createTextNode(match[0]));
      // #1111: per-word gloss text node removed — see the matching note in
      // _makeWordsTappable above. index.get(key) is still what feeds the tap
      // panel's definition text, just not rendered inline any more.
      frag.appendChild(span);
      cursor = match.index + match[0].length;
    }
    if (!frag) return;
    frag.appendChild(document.createTextNode(text.slice(cursor)));
    node.parentNode.replaceChild(frag, node);
  });
}

// ── Showing every gloss at once, under the hanzi (#996) ─────────────────────
//
// Tapping one word at a time (#967) answers "what is this word"; this answers
// "what does this paragraph say" without leaving the text. The glosses are
// already in the DOM, so both triggers are one class on <body> — no re-render,
// no reflow beyond the line height growing.
//
// Desktop: hold Option (Alt) and everything is glossed; release and it is gone.
// A held key is the right shape for it — it is a glance, not a mode to
// remember to turn off. Cmd is deliberately *not* a trigger any more (#1110):
// on a Mac it is the modifier of every browser shortcut (Cmd+T/W/L/Tab), so
// the text lit up on the way to doing something else.
// Phone: swipe left across the text toggles it, swipe left again clears it.
// A phone has no modifier key, and a tap is already taken by the popup.
//
// #1111: what "everything is glossed" shows changed from a per-word German
// gloss under each word (a wall of tiny text once a paragraph has more than a
// few new words) to one whole-block German translation, filled in lazily the
// first time gloss-on is switched on.
function _setGlossMode(on) {
  document.body.classList.toggle('gloss-on', !!on);
  _updateGlossToggleBtn();
  // Turning it off by ANY route (button, swipe, key) drops the pin (#1170):
  // a pinned-but-hidden state would make the next Option press behave in a
  // way nothing on screen explains.
  if (!on) { _glossPinned = false; return; }
  _glossErrorShown = false;   // a fresh gesture deserves a fresh answer, error included
  _ensureSentenceGlosses();
}

// #1117: a visible button, because on a phone the left-swipe simply does not
// fire — reported as "works on the computer with the modifier key, does nothing on the
// phone". Whichever touch heuristic is eating it (the 90px threshold, the
// axis lock, Safari's own edge-swipe), a gesture that is the ONLY way to
// reach a feature and works only sometimes is not a way to reach it at all.
// The swipe stays as a shortcut for when it does work; this is the entry
// point that is always there.
//
// Shown only while some registered gloss root is actually on screen — a
// button for text that isn't there is the "empty chip" #821 already ruled
// against.
function toggleGlossMode() {
  _setGlossMode(!document.body.classList.contains('gloss-on'));
}

function _updateGlossToggleBtn() {
  const btn = document.getElementById('gloss-toggle-btn');
  if (!btn) return;
  let live = false;
  for (const root of [..._glossRoots]) {
    if (root.isConnected) { live = true; break; }
    _glossRoots.delete(root);
  }
  btn.style.display = live ? '' : 'none';
  const on = document.body.classList.contains('gloss-on');
  btn.classList.toggle('is-on', on);
  btn.title = on ? 'Hide the German translations' : 'Show a German translation under each block';
}

// Every container _initGlossReveal() has ever bound to — swipe-in views (book
// page, knowledge detail, review cards) call it on each fresh render, so this
// is how _ensureSentenceGlosses() below finds "every place on screen that
// might need a translation" without each caller having to say so itself.
let _glossRoots = new Set();

// One translation per distinct (lang, text), same double-Map shape as
// _allWordsCache/_allWordsResolved above: `_glossTrCache` holds the in-flight
// promise (so the exact same sentence appearing in two roots at once — e.g.
// the mini player and the full-screen view — is only ever requested once),
// `_glossTrResolved` holds the answer ("" included) once it lands.
let _glossTrCache = new Map();
let _glossTrResolved = new Map();
function _glossTrKey(lang, text) { return (lang || 'zh') + '\n' + text; }

// One request never covers a whole article: the server caps a batch at 300
// texts / 40000 chars (routes/knowledge.py), and even well under that cap a
// single Google Translate round trip for an entire transcript takes long
// enough that nothing would appear for many seconds. So the work is cut into
// small batches, applied as each one lands, nearest-the-viewport first — the
// paragraph he is actually looking at gets its translation in about a second
// instead of after the whole article finished.
const _GLOSS_BATCH_TEXTS = 40;
const _GLOSS_BATCH_CHARS = 6000;

// Fires one batched request and registers the (shared) resulting promise
// under every text's cache key BEFORE returning — the registration has to be
// synchronous, before anything is awaited, or two callers racing on the same
// new text would each start their own request.
function _fetchSentenceGlossBatch(texts, lang) {
  const keys = texts.map(t => _glossTrKey(lang, t));
  const promise = api('POST', '/api/translate-sentences', { texts, lang, target: 'de' })
    .then(r => {
      // #1140: an `error` means the translation endpoint gave us nothing (it
      // never 500s — see routes/knowledge.py). Throwing here does two things
      // a silent empty answer did not: the banner below tells him WHY the 译
      // button did nothing, and the keys are dropped from the cache instead
      // of being remembered as "" — which used to make every later press of
      // the button a no-op for the rest of the page's life, long after the
      // endpoint had recovered.
      if (r.error) throw new Error(r.error);
      const translations = r.translations || [];
      keys.forEach((k, i) => _glossTrResolved.set(k, translations[i] || ''));
    })
    .catch(e => {
      // Drop the in-flight entries so the next gloss-on toggle simply tries
      // again instead of being stuck forever on a rejected promise.
      keys.forEach(k => _glossTrCache.delete(k));
      throw e;   // the caller reports it — see _ensureSentenceGlosses
    });
  keys.forEach(k => _glossTrCache.set(k, promise));
  return promise;
}

// The block-level elements sentence translation attaches to. Falls back to
// the root itself for containers with no <p>/<li>/etc. of their own — e.g. a
// review card front, which is often just a bare <div>.
function _glossBlocksIn(root) {
  const blocks = [...root.querySelectorAll('p, li, blockquote, h1, h2, h3, h4, .ra-fs-line')];
  return blocks.length ? blocks : [root];
}

// Distance from the middle of the viewport, so the batches below start with
// what is on screen. getBoundingClientRect() on a few hundred blocks once per
// toggle is cheap; doing it per batch would not be.
function _glossViewportDistance(el) {
  const r = el.getBoundingClientRect();
  return Math.abs((r.top + r.bottom) / 2 - window.innerHeight / 2);
}

// Only reported once per toggle even when several batches fail — one banner
// answers "why is nothing appearing", ten answer it ten times.
let _glossErrorShown = false;

// #1177: the scrollable ancestor of a gloss block — the full-screen reader's
// #ra-fs-text scrolls itself (overflow-y:auto), while every other gloss root
// (book page, knowledge detail, review card) scrolls the whole document.
// Walking up rather than hard-coding #ra-fs-text keeps this generic for
// whichever root called _ensureSentenceGlosses.
function _glossScrollParent(el) {
  let node = el.parentElement;
  while (node && node !== document.body) {
    const style = getComputedStyle(node);
    if ((style.overflowY === 'auto' || style.overflowY === 'scroll') &&
        node.scrollHeight > node.clientHeight) return node;
    node = node.parentElement;
  }
  return document.scrollingElement || document.documentElement;
}

// #1177: picks the block to hold fixed on screen while translations land —
// the active read-along line if there is one (that's the one thing he's
// looking at), else whichever gloss block is nearest the viewport centre
// (same distance function the batching order already uses).
function _glossAnchorFor(root) {
  const active = root.querySelector && root.querySelector('.ra-fs-line.is-active');
  const blocks = _glossBlocksIn(root);
  const el = active || blocks
    .reduce((best, b) => !best || _glossViewportDistance(b) < _glossViewportDistance(best) ? b : best, null);
  if (!el) return null;
  return { el, top: el.getBoundingClientRect().top };
}

// Fetches and fills in `data-gloss-tr` for every registered gloss root that
// still needs it. Reads block.textContent directly: since #1111 there is no
// per-word gloss text node mixed into it any more (translations render from a
// CSS ::after, see style.css), so the plain text is exactly the sentence as
// displayed.
async function _ensureSentenceGlosses() {
  for (const root of [..._glossRoots]) {
    if (!root.isConnected) { _glossRoots.delete(root); continue; }
    if (root.dataset.glossTrPending) continue;   // Option keydown fires repeatedly while held

    // The text is captured HERE, once, together with its element. Recomputing
    // the cache key from textContent after an await would silently look up a
    // different key if anything re-rendered the block in the meantime.
    const pending = _glossBlocksIn(root)
      .filter(b => !b.dataset.glossTr && !b.dataset.glossBusy && b.textContent.trim())
      .map(b => ({ el: b, text: b.textContent }))
      .sort((a, b) => _glossViewportDistance(a.el) - _glossViewportDistance(b.el));
    if (!pending.length) continue;

    root.dataset.glossTrPending = '1';
    // Marks these blocks as taken so a second toggle (or another root sharing
    // them) doesn't queue the same work again while it's in flight; the
    // ::after rule shows a quiet placeholder for exactly this state, so a slow
    // article looks like it's loading rather than like nothing happened.
    pending.forEach(p => { p.el.dataset.glossBusy = '1'; });
    try {
      let batch = [], chars = 0;
      const flush = async () => {
        if (!batch.length) return;
        const items = batch;
        batch = []; chars = 0;
        const texts = [];
        const seen = new Set();
        items.forEach(({ text }) => {
          const key = _glossTrKey(_wordTableLang, text);
          if (_glossTrCache.has(key) || seen.has(key)) return;
          seen.add(key);
          texts.push(text);
        });
        if (texts.length) _fetchSentenceGlossBatch(texts, _wordTableLang);
        await Promise.all(items
          .map(({ text }) => _glossTrCache.get(_glossTrKey(_wordTableLang, text)))
          .filter(Boolean));
        // #1177: writing data-gloss-tr makes ::after render a whole extra
        // line under the block, growing its height. The scroll container's
        // scrollTop doesn't move, so everything below the newly-tall block
        // gets shoved down the page under whatever he was reading — most
        // noticeable in the full-screen reader where blocks land one batch
        // at a time while he's mid-read. Anchor on a stable block's position
        // before the mutation and nudge scrollTop back by however much it
        // moved, so the content he's looking at doesn't jump.
        const glossOn = document.body.classList.contains('gloss-on');
        const anchor = glossOn ? _glossAnchorFor(root) : null;
        items.forEach(({ el, text }) => {
          delete el.dataset.glossBusy;
          // An empty answer means the server had nothing useful to say (see
          // routes/knowledge.py's same-as-source check) — leave the attribute
          // unset so ::after renders nothing at all, not an empty line.
          const tr = _glossTrResolved.get(_glossTrKey(_wordTableLang, text));
          if (tr) el.dataset.glossTr = tr;
        });
        if (anchor && anchor.el.classList.contains('is-active')) {
          // #1184: the active read-along line stays bottom-aligned, with its
          // fresh translation as the last visible thing — not top-fixed.
          _raFsScrollLineIntoPlace(anchor.el, _glossScrollParent(anchor.el), false);
        } else if (anchor) {
          const newTop = anchor.el.getBoundingClientRect().top;
          // Skip if the anchor was already off-screen — nothing to preserve,
          // and correcting for an invisible reference point would be a guess.
          if (anchor.top >= 0 && anchor.top <= window.innerHeight) {
            const delta = newTop - anchor.top;
            if (delta) {
              const scroller = _glossScrollParent(anchor.el);
              scroller.scrollTop += delta;
            }
          }
        }
      };
      for (const item of pending) {
        if (batch.length >= _GLOSS_BATCH_TEXTS || chars + item.text.length > _GLOSS_BATCH_CHARS) {
          await flush();
        }
        batch.push(item);
        chars += item.text.length;
      }
      await flush();
    } catch (e) {
      // Visible, not a console.warn: he pressed something and asked for this.
      // A silent no-op on a phone is indistinguishable from a broken feature —
      // which is exactly how #1111 was first reported.
      if (!_glossErrorShown) {
        _glossErrorShown = true;
        showError('Could not load the sentence translations: ' + (e.message || 'error'));
      }
    } finally {
      delete root.dataset.glossTrPending;
      _glossBlocksIn(root).forEach(b => { delete b.dataset.glossBusy; });
    }
  }
}

function _glossKeyIsModifier(e) {
  // #1161: Option (Alt) on the Mac — Daniel's machine. Reported as e.key 'Alt'
  // on both platforms; 'AltGraph' is a different key and deliberately not here.
  return e.key === 'Alt';
}

let _glossKeysBound = false;

// #1170: a quick double-tap of the modifier pins the glosses on, so a long
// read does not mean a thumb on Option for ten minutes. The hold-to-glance
// behaviour is unchanged; pinning is only the second tap landing within
// _GLOSS_DOUBLE_TAP_MS of the first release. One more tap while pinned
// unpins (hidden again on release).
const _GLOSS_DOUBLE_TAP_MS = 400;
let _glossPinned = false;
let _glossLastKeyUp = 0;
let _glossPinJustSet = false;   // the press that pinned is still held — its release must not unpin

function _bindGlossKeys() {
  if (_glossKeysBound) return;
  _glossKeysBound = true;
  document.addEventListener('keydown', (e) => {
    if (!_glossKeyIsModifier(e)) return;
    // Held modifiers auto-repeat keydown; only the first press of a tap counts.
    if (e.repeat) return;
    if (!_glossPinned && performance.now() - _glossLastKeyUp <= _GLOSS_DOUBLE_TAP_MS) {
      _glossPinned = true;
      _glossPinJustSet = true;
    }
    _setGlossMode(true);
  });
  document.addEventListener('keyup', (e) => {
    if (!_glossKeyIsModifier(e)) return;
    _glossLastKeyUp = performance.now();
    if (_glossPinJustSet) { _glossPinJustSet = false; return; }   // release of the pinning tap
    _setGlossMode(false);   // plain glance, or one more tap while pinned → unpin
  });
  // Switch windows while holding the key and the keyup lands in the other
  // window: without this the page would still be fully glossed on return.
  // A pinned page stays pinned — he asked for it to stay.
  window.addEventListener('blur', () => { if (!_glossPinned) _setGlossMode(false); });
}

function _initGlossReveal(root) {
  _bindGlossKeys();
  // #1111: register this container so a later gloss-on toggle (Option or swipe,
  // from anywhere) knows to fill in its sentence translations. Added even on
  // repeat calls (a Set, so re-adding is a no-op) — the early return just
  // below is only about not double-binding the swipe listener.
  _glossRoots.add(root);
  _updateGlossToggleBtn();   // #1117: a newly rendered readable container is what makes the button relevant
  // #1111: if the mode is already on when this container renders (he toggled
  // it, then navigated), its blocks start out untranslated — fill them in
  // rather than making him toggle off and on again.
  if (document.body.classList.contains('gloss-on')) _ensureSentenceGlosses();
  if (root.dataset.glossSwipeBound) return;
  root.dataset.glossSwipeBound = '1';
  let g = null;
  root.addEventListener('touchstart', (e) => {
    if (e.touches.length !== 1 || _isRightEdgeTouch(e.touches[0])) { g = null; return; }
    g = { x0: e.touches[0].clientX, y0: e.touches[0].clientY, axis: null };
  }, { passive: true });
  // Never preventDefault: the axis lock alone decides whether this was a
  // swipe, and stealing the touch would stop the page scrolling (#940).
  root.addEventListener('touchmove', (e) => {
    if (!g || g.axis !== null) return;
    const dx = e.touches[0].clientX - g.x0;
    const dy = e.touches[0].clientY - g.y0;
    if (Math.abs(dx) < _SWIPE_DECIDE && Math.abs(dy) < _SWIPE_DECIDE) return;
    g.axis = Math.abs(dx) > Math.abs(dy) * 1.5 ? 'x' : 'y';
    g.dx = dx;
  }, { passive: true });
  root.addEventListener('touchend', (e) => {
    const swipe = g;
    g = null;
    if (!swipe || swipe.axis !== 'x') return;
    const dx = (e.changedTouches[0]?.clientX ?? swipe.x0) - swipe.x0;
    if (dx <= -_SWIPE_TRIGGER) _setGlossMode(!document.body.classList.contains('gloss-on'));
  });
  root.addEventListener('touchcancel', () => { g = null; });
}

function _isLetter(ch) {
  return !!ch && /[\p{L}\p{M}]/u.test(ch);
}

// The grammar line under the panel head (#1293): the lexicon's label for an
// inflected form ("ir/ser · Indefinido · 1. Sg."), else a bare "→ lemma" when
// the annotator only resolved a lemma. Empty for Chinese and for languages
// without a lexicon. The text is server data, so it is escaped like any other.
function _wordGrammarHtml(w, word) {
  if (w.grammar) return `<p class="word-actions-grammar">${_escHtml(w.grammar)}</p>`;
  if (w.lemma && w.lemma !== word) return `<p class="word-actions-grammar">→ ${_escHtml(w.lemma)}</p>`;
  return '';
}

// The tap target's own little panel: what the word means, and the same two
// actions as its table row. Both buttons hand off to the table's handlers —
// there is exactly one add path in this application (#643) and exactly one
// "I know this" path (#710), and neither gets a second copy here.
function _openWordActions(idx, anchor) {
  closeWordActions();
  const w = _wordTableWords[idx];
  if (!w) return;
  const word = w.word || w.word_zh || '';
  const gloss = w.definition_de || w.definition || '';
  // #1140: word + pinyin and nothing else used to be indistinguishable from
  // "this word has no meaning worth showing"; it actually meant the gloss
  // lookup had failed server-side. Say so.
  const glossHtml = gloss
    ? `<p class="word-actions-gloss">${_escHtml(gloss)}</p>`
    : `<p class="word-actions-gloss word-actions-gloss-missing">keine Übersetzung</p>`;

  const box = document.createElement('div');
  box.className = 'word-actions';
  box.id = 'word-actions';
  box.innerHTML = `
    <div class="word-actions-head">
      <span class="word-actions-word">${_escHtml(word)}</span>
      ${w.pinyin ? `<span class="word-actions-pinyin">${_escHtml(w.pinyin)}</span>` : ''}
      <button class="word-actions-close" aria-label="Close">✕</button>
    </div>
    ${_wordGrammarHtml(w, word)}
    ${glossHtml}
    <div class="word-actions-buttons">
      <button class="word-table-btn" id="word-actions-add">★ List</button>
      ${_tapDayButtonsHtml()}
      <button class="word-table-btn" id="word-actions-known">✓ Known</button>
    </div>`;
  document.body.appendChild(box);

  box.querySelector('.word-actions-close').onclick = closeWordActions;
  const addBtn = box.querySelector('#word-actions-add');
  const knownBtn = box.querySelector('#word-actions-known');
  addBtn.onclick = () => doWordTableAdd(idx, addBtn);
  knownBtn.onclick = () => doWordTableKnown(idx, knownBtn);
  _bindTapDayButtons(box, _wordTableWords[idx]);

  _placeWordActions(box, anchor);
  setTimeout(() => document.addEventListener('click', _wordActionsOutside), 0);
  document.addEventListener('keydown', _wordActionsEscape, true);
}

// The panel for any word that is not new (#1042) — one he has an entry for,
// or simply one the annotator did not flag. Same shape as _openWordActions
// above — word, pinyin, gloss. When there IS an entry it offers the entry
// itself: examples, hanzi breakdown, measure words, synonyms, card state,
// rendered by the one existing detail page. When there is NO entry it offers
// ✨ Generate entry (#1149, Daniel 2026-09-15): the annotator skipping a word
// (baseline list, HSK 1-4) is a heuristic, not his verdict — a machine gloss
// is often not enough and he wants the proper entry. That is the ★ List add
// (#643, same pipeline: full AI entry, staged in Saved) followed by opening
// the entry as soon as it exists. ★ List sits next to it: same add, no popup
// afterwards. No ✓ Known here: the app already treats the word as known, so
// marking it again would do nothing.
//
// A word with no entry still opens this panel (#1110): on a phone there is no
// Option to hold, so a tap is the only way to ask about one single word, and a
// word that answers nothing at all reads as one the app failed to recognise.
function _openKnownWordActions(key, anchor) {
  closeWordActions();
  const w = key && _glossWordIndex.get(key);
  if (!w) return;
  const gloss = w.definition_de || w.definition || '';
  // Same as _openWordActions above (#1140): an empty gloss is a failed
  // lookup far more often than a word with nothing to say.
  const glossHtml = gloss
    ? `<p class="word-actions-gloss">${_escHtml(gloss)}</p>`
    : `<p class="word-actions-gloss word-actions-gloss-missing">keine Übersetzung</p>`;

  const box = document.createElement('div');
  box.className = 'word-actions';
  box.id = 'word-actions';
  box.innerHTML = `
    <div class="word-actions-head">
      <span class="word-actions-word">${_escHtml(w.word || '')}</span>
      ${w.pinyin ? `<span class="word-actions-pinyin">${_escHtml(w.pinyin)}</span>` : ''}
      <button class="word-actions-close" aria-label="Close">✕</button>
    </div>
    ${_wordGrammarHtml(w, w.word || '')}
    ${glossHtml}
    <div class="word-actions-buttons">${w.word_id
      ? `<button class="word-table-btn" id="word-actions-detail">📖 Details</button>`
      : `<button class="word-table-btn" id="word-actions-add">★ List</button>
         ${_tapDayButtonsHtml()}
         <button class="word-table-btn" id="word-actions-generate">✨ Generate entry</button>`}
    </div>`;
  document.body.appendChild(box);

  box.querySelector('.word-actions-close').onclick = closeWordActions;
  if (!w.word_id) {
    const addBtn = box.querySelector('#word-actions-add');
    const genBtn = box.querySelector('#word-actions-generate');
    // Both run the very same add (#643); ★ List stays in the popup with the
    // usual "★ added to your list", ✨ goes on to open the entry. Daniel
    // 2026-09-15: ★ List is how he says "I do NOT know this word" — and once
    // it is in the collection the annotator stops treating it as a baseline
    // word, so that is exactly what happens.
    addBtn.onclick = () => _addWordFromDict(w, [addBtn]);
    genBtn.onclick = () => _generateEntryFromDict(w, genBtn);
    _bindTapDayButtons(box, w);
  }
  if (w.word_id) box.querySelector('#word-actions-detail').onclick = () => {
    const id = w.word_id;
    closeWordActions();
    // #1077: a popup, not a page navigation — this word was just tapped
    // mid-review (a card back, or a masked-but-known word in the listening
    // hint), and a whole-page jump would throw Daniel out of the card.
    openWordDetailPopup(id);
  };

  _placeWordActions(box, anchor);
  setTimeout(() => document.addEventListener('click', _wordActionsOutside), 0);
  document.addEventListener('keydown', _wordActionsEscape, true);
}

// T / T+1 in the tap panel (#1482, Daniel 2026-11-07): straight into today's or
// tomorrow's Daily deck, like the dictionary's buttons — the same one add
// pipeline (#643), only the `day` differs from ★ List.
function _tapDayButtonsHtml() {
  return `<button class="word-table-btn" id="word-actions-today" title="Add to today's deck">T</button>
      <button class="word-table-btn" id="word-actions-tomorrow" title="Add to tomorrow's deck">T+1</button>`;
}

function _bindTapDayButtons(box, w) {
  for (const day of ['today', 'tomorrow']) {
    const b = box.querySelector(`#word-actions-${day}`);
    if (b) b.onclick = () => _addWordFromDict(w, [b], day);
  }
}

// Pin the panel to the word itself on every screen size (#994). It used to
// become a bottom sheet under 600px, but on a phone that puts the translation
// at the far end of the screen while the eye is up in the sentence — and it
// covers the text it is explaining. Below the word by default, above it when
// below does not fit and above has more room, horizontally centred on the
// word and clamped 8px inside the viewport.
const _WORD_ACTIONS_GAP = 6;
const _WORD_ACTIONS_EDGE = 8;

function _placeWordActions(box, anchor) {
  const rect = anchor.getBoundingClientRect();
  const w = box.offsetWidth;
  const h = box.offsetHeight;
  const below = window.innerHeight - rect.bottom;
  const above = rect.top;
  // Flip only when the panel genuinely does not fit below — a word near the
  // middle of the screen keeps the reading direction (word, then gloss).
  const flip = below < h + _WORD_ACTIONS_GAP + _WORD_ACTIONS_EDGE && above > below;
  const top = flip ? rect.top - h - _WORD_ACTIONS_GAP : rect.bottom + _WORD_ACTIONS_GAP;
  const left = rect.left + rect.width / 2 - w / 2;
  const maxTop = window.innerHeight - h - _WORD_ACTIONS_EDGE;
  box.style.top = `${Math.max(_WORD_ACTIONS_EDGE, Math.min(top, maxTop))}px`;
  box.style.left = `${Math.max(_WORD_ACTIONS_EDGE, Math.min(left, window.innerWidth - w - _WORD_ACTIONS_EDGE))}px`;
}

function _wordActionsOutside(e) {
  if (!e.target.closest?.('#word-actions')) closeWordActions();
}

function _wordActionsEscape(e) {
  if (e.key !== 'Escape') return;
  // Consume Escape before the player/page bubble listeners can close underneath.
  e.preventDefault();
  e.stopImmediatePropagation();
  closeWordActions();
}

function closeWordActions() {
  document.getElementById('word-actions')?.remove();
  document.removeEventListener('click', _wordActionsOutside);
  document.removeEventListener('keydown', _wordActionsEscape, true);
}

// Hash direct-link support: pre-#653 podcast emails/Signal messages link to
// /#podcast-<id> (episode detail) — that form must keep working forever.
// New links (video/article, or anything generated after #653) use
// /#knowledge-<id> and /#knowledge-feed-<id>. Called once at boot, after the
// deck list has loaded, so the knowledge view replaces it. The feed-id form
// must be checked *before* the plain item-detail form — otherwise the
// item-detail regex below never gets a chance to reject it, since both start
// with the same prefix ("#podcast-"/"#knowledge-").
function _openKnowledgeFromHash() {
  const feedMatch = /^#(?:podcast|knowledge)-feed-(\d+)$/.exec(location.hash);
  if (feedMatch) { openPodcastFeed(parseInt(feedMatch[1])); return; }
  const m = /^#(?:podcast|knowledge)-(\d+)$/.exec(location.hash);
  if (m) { openKnowledgeItem(parseInt(m[1])); return; }
  // Tab link (#704): #knowledge-video etc. — the letters-only form, which the
  // digits-only patterns above can never match. This is what the server's
  // /knowledge/videos redirect lands on; nothing in the frontend writes it.
  const tabMatch = /^#knowledge-(podcast|video|reel|article|newsletter|audiobook)$/.exec(location.hash);
  if (tabMatch) openKnowledge(tabMatch[1]);
}

function startKeyCapture(id) {
  _capturingAction = id; _settingsMsg = ''; renderSettings();
}
function resetKeymapAction(id) {
  _keymap[id] = KEYMAP_DEFAULTS[id]; _saveKeymap();
  _capturingAction = null; _settingsMsg = ''; renderSettings();
}
function clearKeymapAction(id) {
  _keymap[id] = null; _saveKeymap();
  _capturingAction = null; _settingsMsg = ''; renderSettings();
}
function resetKeymapAll() {
  _keymap = { ...KEYMAP_DEFAULTS }; _saveKeymap();
  _capturingAction = null; _settingsMsg = ''; renderSettings();
}
// Capture-phase listener: grabs the next keypress while rebinding,
// before the global review handler can act on it.
function _settingsKeydown(e) {
  if (!_capturingAction) return;
  e.preventDefault(); e.stopPropagation();
  const id = _capturingAction;
  // A modifier pressed on its own fires its own keydown first (#885): holding
  // Shift to type 'W' sends {key:'Shift'} before {key:'W'}. Taking that first
  // event as the binding ended the capture before the real key ever arrived —
  // Shift+X combos were simply unbindable. Ignore them and keep capturing.
  if (KEYMAP_MODIFIER_KEYS.includes(e.key)) return;
  if (e.key === 'Escape') { _capturingAction = null; _settingsMsg = ''; renderSettings(); return; }
  if (e.key === 'Backspace' || e.key === 'Delete') {
    _keymap[id] = null; _saveKeymap();
    _capturingAction = null; _settingsMsg = ''; renderSettings(); return;
  }
  // Shift is allowed (it's how you type 'D', 'C', 'F', etc.) — only Ctrl/Cmd/Alt
  // combos are rejected, since those are reserved for fixed app-wide shortcuts.
  if (e.ctrlKey || e.metaKey || e.altKey) {
    _settingsMsg = 'Press a key without Ctrl, Cmd or Alt.'; renderSettings(); return;
  }
  const key = e.key;
  if (KEYMAP_RESERVED.includes(key)) {
    _settingsMsg = `"${_keyLabel(key)}" is reserved and can't be reassigned.`; renderSettings(); return;
  }
  const action = KEYMAP_ACTIONS.find(a => a.id === id);
  const mySet = _scopeSet(action ? action.scope : id);
  const clash = KEYMAP_ACTIONS.find(a => {
    if (a.id === id || _keymap[a.id] !== key) return false;
    const otherSet = _scopeSet(a.scope);
    for (const v of mySet) if (otherSet.has(v)) return true;
    return false;
  });
  if (clash) {
    _settingsMsg = `"${_keyLabel(key)}" is already used by "${clash.label}" (${_scopeDisplayName(clash.scope)}).`;
    renderSettings(); return;
  }
  _keymap[id] = key; _saveKeymap();
  _capturingAction = null; _settingsMsg = ''; renderSettings();
}
document.addEventListener('keydown', _settingsKeydown, true);
