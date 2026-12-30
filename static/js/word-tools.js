
// Word tools shared by the review screen and the other reading surfaces: the
// new-words table, tappable words, glosses and the word popup. Moved verbatim
// out of knowledge-detail.js (#1748, T07) so that file can be deleted without
// taking these with it. The gloss-on translation mode was removed in #1758.
//
// Loaded right after app.js. Top level only declares; nothing here runs at load
// time.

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
  const wordLang = w.lookupLang || _wordTableLang;
  addWordViaAi(wordZh, day, (state, text, _deckPath, wordId) => {
    // 'idle' (#888): the "already in your collection" confirmation was
    // cancelled — nothing happened, so put the row's button back as if it
    // had never been clicked.
    if (state === 'idle') {
      _setWordBtns(btns, _TAP_ADD_LABELS[day], { disabled: false, error: false, done: false });
      return;
    }
    if (state === 'done' && wordId) {
      w.word_id = wordId;
      _hintWordSaved(wordZh, wordLang, wordId);
    }
    // Only a failure is worth retrying; a finished add is not repeatable.
    _setWordBtns(btns, text, { disabled: state !== 'error', error: state === 'error',
                               done: state === 'done' });
  }, wordLang);
}

// Same label and state on every button standing for one word — the table row's
// and, when the word was tapped in the text, the popup's (#967).
function _setWordBtns(btns, text, { disabled, error, done } = {}) {
  btns.forEach(b => {
    if (typeof holdWidth === 'function') holdWidth(b);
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
      <td><button id="word-table-add-${idx}" class="word-table-btn" onclick="doWordTableAdd(${idx})" title="${uiText("Add to the ★ List")}">${uiText("★ List")}</button></td>
      <td><button id="word-table-known-${idx}" class="word-table-btn" onclick="doWordTableKnown(${idx})" title="${uiText("I already know this word — stop flagging it")}">${uiText("✓ Known")}</button></td>
    </tr>`).join('');
  if (!rows) return `<p class="keymap-hint">${_escHtml(emptyHint)}</p>`;
  return `<div class="word-table-wrap"><table class="cost-table cost-table-compact"><thead><tr><th>${uiText("Word")}</th><th>Pinyin</th><th>${uiText("German")}</th><th>${uiText("Save")}</th><th>${uiText("Known")}</th></tr></thead><tbody>${rows}</tbody></table></div>`;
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
  const wordLang = w.lookupLang || _wordTableLang;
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
      const span = e.target.closest?.('.tap-word, .gloss-word, .hint-blank-word');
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

  // #1018: everything else in the text gets glossed too, not just the new
  // words above — fetched live (once per unique text+lang, cached both here
  // and per-word on the server) and layered in as a second, interactive
  // pass once it lands. Never blocks the first pass above.
  if (originalText && originalText.trim()) {
    const lang = _wordTableLang;
    _fetchAllWords(originalText, lang).then(words => {
      if (!root.isConnected) return;   // page moved on while this was in flight
      if (root.textContent !== originalText && !glossText) return;
      // Pinyin may have arrived first. Match whole words before splitting
      // their text into individual characters again.
      const annotated = root.querySelector?.('[data-py]');
      if (annotated) {
        root.querySelectorAll('[data-py]').forEach(el => el.replaceWith(el.textContent));
        root.normalize();
      }
      _wrapAllWordGlosses(root, words, lang);
      if (annotated) _annotatePinyin(root, pinyinCache[originalText]);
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
      _allWordsErrors.delete(key);
      _allWordsResolved.set(key, words);
      return words;
    })
    .catch(() => {
      _allWordsCache.delete(key);
      _allWordsErrors.add(key);
      _allWordsResolved.set(key, []);
      return [];
    });
  _allWordsCache.set(key, promise);
  return promise;
}

// Segmentation-only list (#1838): no glosses, so it lands long before the
// mode='all' answer. The listening hint only needs the word boundaries.
let _segWordsCache = new Map();
let _segWordsResolved = new Map();

function _segWordsSync(text, lang) { return _segWordsResolved.get(_allWordsKey(text, lang)); }

function _fetchSegWords(text, lang) {
  const key = _allWordsKey(text, lang);
  if (_segWordsCache.has(key)) return _segWordsCache.get(key);
  const promise = api('POST', '/api/new-words', { text, lang, mode: 'segments' })
    .then(r => {
      const words = r.words || [];
      _segWordsResolved.set(key, words);
      return words;
    })
    .catch(() => {
      _segWordsResolved.set(key, []);
      return [];
    });
  _segWordsCache.set(key, promise);
  return promise;
}

// Masked listening hints are rendered as HTML and carry a lookup key.
let _glossWordIndex = new Map();

// Secondary views can coexist with a review card in another language.
function enableSentenceLookup(root, lang) {
  // Immediate fallback while glosses load, or if the batch request fails.
  bindWordTranslation(root, () => lang);
  const load = async () => {
    const text = root.textContent;
    if (!text.trim()) return;
    const words = await _fetchAllWords(text, lang);
    if (!root.isConnected || root.textContent !== text) return;
    _wrapAllWordGlosses(root, words, lang);
    root.addEventListener('click', e => {
      const span = e.target.closest('.gloss-word');
      if (!span) return;
      e.preventDefault();
      e.stopPropagation();
      _openKnownWordActions(span.dataset.glossKey, span);
    });
  };
  // Saved lists may contain hundreds of sentences, examples may be collapsed.
  if (!window.IntersectionObserver) return load();
  const observer = new IntersectionObserver(entries => {
    if (!entries.some(entry => entry.isIntersecting)) return;
    observer.disconnect();
    load();
  });
  observer.observe(root);
}

function _wrapAllWordGlosses(root, words, lang = _wordTableLang) {
  if (!root || !words || !words.length) return;
  const isZh = lang === 'zh';
  const index = new Map();
  words.forEach(w => {
    const key = (w.word || '').trim();
    // A word with an entry stays tappable even without a gloss — the entry
    // itself is the answer, and it is a better one than a machine translation.
    // #1042 used to drop a word with no gloss and no entry. It is still worth
    // wrapping (#1110): the panel shows its pinyin, and a word that opens
    // nothing at all reads as "the app doesn't know this word".
    if (!key) return;
    const k = isZh ? key : key.toLowerCase();
    if (index.has(k)) return;
    index.set(k, w);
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
      const entry = index.get(key);
      entry.lookupLang = lang;
      span.lookupEntry = entry;
      span.className = entry && entry.word_id ? 'gloss-word known-word' : 'gloss-word';
      // Every word carries the key, entry or not (#1110): tapping any word
      // must show its pinyin + gloss. Only the class differs, and with it
      // whether the panel offers 📖 Details.
      span.dataset.glossKey = key;
      span.appendChild(document.createTextNode(match[0]));
      frag.appendChild(span);
      cursor = match.index + match[0].length;
    }
    if (!frag) return;
    frag.appendChild(document.createTextNode(text.slice(cursor)));
    node.parentNode.replaceChild(frag, node);
  });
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
      <button type="button" class="pronounce"></button>
      <button class="word-actions-close" aria-label="${uiText("Close")}">✕</button>
    </div>
    ${_wordGrammarHtml(w, word)}
    ${glossHtml}
    <div class="word-actions-buttons">
      <button class="word-table-btn" id="word-actions-add">${uiText("★ List")}</button>
      ${_tapDayButtonsHtml()}
      <button class="word-table-btn" id="word-actions-known">${uiText("✓ Known")}</button>
    </div>`;
  document.body.appendChild(box);

  _bindPronunciation(box.querySelector('.pronounce'), anchor.textContent.trim() || w.word || w.word_zh, w.lookupLang || _wordTableLang);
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
// rendered by the one existing detail page — plus T / T+1 (#1923), which move
// that entry's cards by id into today's/tomorrow's deck (the confirm dialog
// lets Daniel choose which cards are reset). When there is NO entry it offers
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
  const w = anchor?.lookupEntry || (key && _glossWordIndex.get(key));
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
      <button type="button" class="pronounce"></button>
      <button class="word-actions-close" aria-label="${uiText("Close")}">✕</button>
    </div>
    ${_wordGrammarHtml(w, w.word || '')}
    ${glossHtml}
    <div class="word-actions-buttons">${w.word_id
      ? `<button class="word-table-btn" id="word-actions-detail">📖 Details</button>
         ${_tapDayButtonsHtml()}`
      : `<button class="word-table-btn" id="word-actions-add">${uiText("★ List")}</button>
         ${_tapDayButtonsHtml()}
         <button class="word-table-btn" id="word-actions-generate">${uiText("✨ Generate entry")}</button>`}
    </div>`;
  document.body.appendChild(box);

  const spoken = anchor.dataset?.glossKey || anchor.textContent.trim() || w.word || w.word_zh;
  _bindPronunciation(box.querySelector('.pronounce'), spoken, w.lookupLang || _wordTableLang);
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
  }
  _bindTapDayButtons(box, w);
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
  return `<button class="word-table-btn word-actions-day" id="word-actions-today" title="${uiText("Add to today's deck")}">T</button>
      <button class="word-table-btn word-actions-day" id="word-actions-tomorrow" title="${uiText("Add to tomorrow's deck")}">T+1</button>`;
}

function _bindTapDayButtons(box, w) {
  for (const day of ['today', 'tomorrow']) {
    const b = box.querySelector(`#word-actions-${day}`);
    if (!b) continue;
    b.onclick = () => {
      if (!w.word_id) return _addWordFromDict(w, [b], day);
      // #1923: an existing entry is moved by id, never via the headword string.
      _setWordBtns([b], '…', { disabled: true });
      moveWordToDay(w.word_id, day, (state, text) => {
        if (state === 'idle') {
          _setWordBtns([b], _TAP_ADD_LABELS[day], { disabled: false, error: false, done: false });
          return;
        }
        const failed = state === 'error';
        // The panel is narrow: the full success text goes into the tooltip.
        _setWordBtns([b], failed ? text : '✓', { disabled: !failed, error: failed, done: !failed });
        if (!failed) b.title = text;
        // A click in the confirm dialog closes the panel: still say what happened.
        if (!b.isConnected || b.closest?.('.is-leaving')) (failed ? showError : showNotice)(text);
      });
    };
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
  motionOrigin(box, anchor);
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
  motionRemove(document.getElementById('word-actions'));
  document.removeEventListener('click', _wordActionsOutside);
  document.removeEventListener('keydown', _wordActionsEscape, true);
}
