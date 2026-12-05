
// ── Story error modal ─────────────────────────────────────────────────────────
let _storyErrorResolve = null;

function _openStoryErrorModal(errorData) {
  document.getElementById('story-error-msg').textContent =
    `Failed using ${errorData.model}: ${errorData.reason}`;
  const histBtn  = document.getElementById('story-error-history-btn');
  const histNote = document.getElementById('story-error-history-note');
  if (errorData.has_history) {
    histBtn.disabled = false;
    histBtn.style.opacity = '';
    histNote.textContent = '⚠ Saved sentences may not include all current words';
    histNote.style.display = '';
  } else {
    histBtn.disabled = true;
    histBtn.style.opacity = '0.4';
    histNote.style.display = 'none';
  }
  const sel = document.getElementById('story-error-model');
  for (const opt of sel.options) {
    if (opt.value !== errorData.model) { opt.selected = true; break; }
  }
  document.getElementById('story-error-overlay').style.display = 'block';
  document.getElementById('story-error-modal').style.display = 'flex';
  return new Promise(r => { _storyErrorResolve = r; });
}

function _closeStoryErrorModal() {
  document.getElementById('story-error-overlay').style.display = 'none';
  document.getElementById('story-error-modal').style.display = 'none';
}

function storyErrorSkip() {
  _closeStoryErrorModal();
  if (_storyErrorResolve) { _storyErrorResolve({ action: 'skip' }); _storyErrorResolve = null; }
}

function storyErrorRetry() {
  const model = document.getElementById('story-error-model').value;
  _closeStoryErrorModal();
  if (_storyErrorResolve) { _storyErrorResolve({ action: 'retry', model }); _storyErrorResolve = null; }
}

function storyErrorUseHistory() {
  _closeStoryErrorModal();
  if (_storyErrorResolve) { _storyErrorResolve({ action: 'history' }); _storyErrorResolve = null; }
}

async function _resolveStory(storyData, resolvedeckId, resolveCat, topic, maxHsk, grammarFocus, grammarPct, mode = 'story') {
  if (!storyData?.error) return storyData;
  const choice = await _openStoryErrorModal(storyData);
  if (choice.action === 'skip') return null;
  if (choice.action === 'history') {
    try { return await api('GET', `/api/story/${resolvedeckId}/${resolveCat}/history${_langQP('?')}`); }
    catch (_) { return null; }
  }
  // retry with new model — not counted toward the 2-attempt limit
  setLoading('Generating your story…', true);
  setLoadingStep(10, null, 'Sending request to AI…');
  _startFakeProgress(10, 55, 45000);
  _startStoryProgressPoll(resolvedeckId, resolveCat);
  let newData;
  try {
    newData = await api('GET', `/api/story/${resolvedeckId}/${resolveCat}` + _storyParams(topic, maxHsk, choice.model, grammarFocus, grammarPct, mode));
  } catch (e) {
    newData = { error: true, reason: e.message, model: choice.model, has_history: storyData.has_history };
  }
  _stopFakeProgress(); _stopStoryProgressPoll();
  return _resolveStory(newData, resolvedeckId, resolveCat, topic, maxHsk, grammarFocus, grammarPct, mode);
}

// ── Story setup modal ────────────────────────────────────────────────────────
let _setupResolve = null;
let _setupIsRegen = false;
let _setupIsMixed = false;
let _setupIsUnfinished = false;
let _setupIsDeckListRegen = false;
let _deckListRegenId = null;
// Category the deck-list ↺ targets (#857): 'unified' for the parent-row button
// (whole-deck mixed story, unchanged pre-#857 behavior), or 'listening' /
// 'reading' / 'creating' when a mode pill's own ↺ was clicked.
let _deckListRegenCategory = 'unified';

function openStorySetup(sentenceCount, { isMixed = false, isUnfinished = false, learningCount = 0, estimatedTokens = 0 } = {}) {
  _setupIsRegen = !isMixed && !isUnfinished && !!card; // card exists (fresh single-cat) → regenerating
  _setupIsMixed = isMixed;
  _setupIsUnfinished = isUnfinished;
  _setupIsDeckListRegen = false;
  const _countLabel = document.getElementById('setup-count-label');
  _countLabel.textContent =
    `This story will have ${sentenceCount} sentence${sentenceCount !== 1 ? 's' : ''}.`;
  // Remember this text so switching away from Words-only mode restores it (#547).
  _countLabel.dataset.storyText = _countLabel.textContent;
  const warn = document.getElementById('setup-learning-warning');
  if (learningCount > 0) {
    warn.textContent = `⚠ ${learningCount} card${learningCount !== 1 ? 's' : ''} still in the Again queue. Generating now may cause a mismatch between story order and review order.`;
    warn.style.display = 'block';
  } else {
    warn.style.display = 'none';
  }
  const tokenWarn = document.getElementById('setup-token-warning');
  if (tokenWarn) {
    if (estimatedTokens > 3000) {
      tokenWarn.textContent = `⚠ ~${estimatedTokens.toLocaleString()} tokens estimated. This story is large and may be slow or expensive.`;
      tokenWarn.style.display = 'block';
    } else {
      tokenWarn.style.display = 'none';
    }
  }
  document.getElementById('setup-topic').value = '';
  _renderSetupVoice();
  document.getElementById('setup-grammar').value = '';
  document.getElementById('setup-grammar-pct').value = 50;
  // Knowledge-item multi-select (issue #752): each fresh open of the modal starts
  // with nothing picked, same as topic/grammar being cleared above — a leftover
  // selection from a previous session would silently reuse the wrong sources.
  _setupSelectedEpisodes.clear();
  _renderSetupSelectedEpisodes();
  // In-session regenerate: prefill mode + HSK from the active story's gen_params
  // so a quick regenerate keeps Kontextsummary / kahneman / … instead of silently
  // downgrading to mode=story (issue #468 — a briefing was overwritten exactly
  // this way). Other entry points (fresh session, unfinished mode) keep the
  // 'story' default so another deck's mode is never carried over by accident.
  let _prefillGp = null;
  if (_setupIsRegen) {
    try {
      const raw = story?.gen_params;
      _prefillGp = raw ? (typeof raw === 'string' ? JSON.parse(raw) : raw) : null;
    } catch { _prefillGp = null; }
  }
  // Default background level: HSK 3 for zh, A2 (=2) for CEFR languages (#596)
  const _setupLang = setupLang();
  document.getElementById('setup-hsk-slider').value =
    _prefillGp?.max_hsk ?? (_setupLang === 'zh' ? 3 : 2);
  const _modeSel = document.getElementById('setup-mode');
  // Remembered mode (#972): Daniel almost always regenerates with the same mode
  // he used last time, so re-defaulting to 'story' on every open means picking
  // it again by hand each day. Stored per language because the zh-only modes
  // (kahneman/contextsummary/paste) don't exist for fr/es — a fr deck must not
  // inherit 'contextsummary' from the zh tab. gen_params still wins for regenerate.
  _modeSel.value = _prefillGp?.mode || localStorage.getItem('setupMode:' + _setupLang) || 'story';
  if (_modeSel.selectedIndex < 0) _modeSel.value = 'story'; // unknown/stale mode
  updateHskLabel();
  _applySetupLangRestrictions();
  updateSetupMode();
  document.getElementById('setup-modal-overlay').style.display = 'block';
  document.getElementById('setup-modal').style.display        = 'flex';
  document.getElementById('setup-topic').focus();
  return new Promise(resolve => { _setupResolve = resolve; });
}

// Story setup modal: kahneman/contextsummary/paste and grammar-focus are
// Chinese-only server features (backend rejects those modes, and grammar
// patterns like 把字句 don't apply to French) — hide them for non-zh decks.
// Knowledge mode is deliberately NOT in this list (issue #806): it's
// language-agnostic (the source material's language doesn't matter, the AI
// writes in the deck's target language), so it stays visible for every deck.
function _applySetupLangRestrictions() {
  const lang = setupLang();
  const modeSelect = document.getElementById('setup-mode');
  // 🌐 multi-language session (#1378): only the plain prose modes (and
  // words-only) exist; everything else is built around one language's material.
  // Runs for every language so a previous multi session never leaves hidden options.
  const _multiOk = ['story', 'qa', 'expository', 'vocab'];
  [...modeSelect.options].forEach(opt => {
    const off = lang === 'multi' && !_multiOk.includes(opt.value);
    opt.hidden = off; opt.disabled = off;
  });
  if (lang === 'multi' && !_multiOk.includes(modeSelect.value)) modeSelect.value = 'story';
  const zhOnlyOptions = modeSelect.querySelectorAll('option.setup-mode-zh-only');
  // hidden alone is ignored by iOS Safari for <option> — disabled greys it out there
  zhOnlyOptions.forEach(opt => { opt.hidden = lang !== 'zh'; opt.disabled = lang !== 'zh'; });
  if (lang !== 'zh' && zhOnlyOptions && [...zhOnlyOptions].some(o => o.value === modeSelect.value)) {
    modeSelect.value = 'story';
  }
  const grammarLabel = document.getElementById('setup-grammar-label');
  if (grammarLabel) grammarLabel.style.display = lang === 'zh' ? '' : 'none';
  // Difficulty slider label follows the deck's level system (#596)
  const hskLabelText = document.getElementById('setup-hsk-label-text');
  if (hskLabelText) hskLabelText.textContent = lang === 'zh'
    ? 'Max HSK level for background vocabulary'
    : lang === 'multi'
      ? 'Max level for background vocabulary (HSK · CEFR)'
      : 'Max CEFR level for background vocabulary';
}

function togglePriceTable(e) {
  e.preventDefault();
  e.stopPropagation();
  const popup = document.getElementById('price-table-popup');
  popup.style.display = popup.style.display === 'none' ? 'block' : 'none';
}

function updateHskLabel() {
  const v = parseInt(document.getElementById('setup-hsk-slider').value, 10);
  const lang = setupLang();
  document.getElementById('setup-hsk-badge').textContent = levelLabel(lang, v);
}

function updateSetupMode() {
  const mode = document.getElementById('setup-mode').value;
  const topicLabel = document.getElementById('setup-topic-label');
  const topicInput = document.getElementById('setup-topic');
  const btn = document.getElementById('setup-generate-btn');
  const kahnemanSection = document.getElementById('setup-kahneman-section');
  const pasteSection = document.getElementById('setup-paste-section');
  const podcastSection = document.getElementById('setup-podcast-section');
  const bookSection = document.getElementById('setup-book-section');
  pasteSection.style.display = 'none';
  if (podcastSection) podcastSection.style.display = 'none';
  if (bookSection) bookSection.style.display = 'none';
  _autoSwitchModelForMode(mode);

  // Words-only mode (issue #547): no story is generated, so the story-only
  // controls (model, HSK-background level, grammar focus) don't apply — hide them.
  // Non-vocab modes restore Model/HSK unconditionally; grammar follows the deck's
  // language (Chinese-only, same rule as _applySetupLangRestrictions).
  const isVocab = mode === 'vocab';
  const modelLabel = document.getElementById('setup-model-label');
  const hskLabel = document.getElementById('setup-hsk-label');
  const grammarLabel = document.getElementById('setup-grammar-label');
  if (modelLabel) modelLabel.style.display = isVocab ? 'none' : '';
  if (hskLabel) hskLabel.style.display = isVocab ? 'none' : '';
  // Words per AI call (issue #574): per-mode persisted value, hidden in
  // words-only mode (nothing is generated there).
  const batchLabel = document.getElementById('setup-batch-label');
  const batchInp = document.getElementById('setup-batch-size');
  if (batchLabel) batchLabel.style.display = isVocab ? 'none' : '';
  if (batchInp) batchInp.value = _savedBatchSize(mode) || '';
  // Prompt template editor (issue #581): only modes with an editable template,
  // zh decks only (fr uses the built-in language-neutral prompt path).
  const editPromptBtn = document.getElementById('setup-edit-prompt-btn');
  if (editPromptBtn) {
    const editable = ['story', 'qa', 'expository', 'knowledge'].includes(mode)
      && setupLang() === 'zh';
    editPromptBtn.style.display = editable ? '' : 'none';
  }
  if (grammarLabel) grammarLabel.style.display =
    isVocab ? 'none' : (setupLang() === 'zh' ? '' : 'none');
  const countLabel = document.getElementById('setup-count-label');
  // Restore the story-count text when switching back from Words-only mode.
  if (!isVocab && countLabel && countLabel.dataset.storyText != null)
    countLabel.textContent = countLabel.dataset.storyText;

  if (mode === 'qa') {
    topicLabel.childNodes[0].textContent = 'Question ';
    topicInput.placeholder = 'e.g. How was life in ancient China?';
    btn.textContent = 'Generate answer';
    topicLabel.style.display = '';
    kahnemanSection.style.display = 'none';
  } else if (mode === 'expository') {
    topicLabel.childNodes[0].textContent = 'Topic ';
    topicInput.placeholder = 'e.g. The Second World War';
    btn.textContent = 'Generate text';
    topicLabel.style.display = '';
    kahnemanSection.style.display = 'none';
  } else if (mode === 'kahneman') {
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'block';
    btn.textContent = 'Generate Kahneman';
    _loadKahnemanChapters();
  } else if (mode === 'contextsummary') {
    // Kontextsummary (issue #1011): the renamed News flow, now sourced from the
    // knowledge base — it reuses knowledge mode's item multi-select rather than
    // getting a second copy of the same picker.
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'none';
    if (podcastSection) podcastSection.style.display = 'block';
    btn.textContent = 'Generate Kontextsummary';
    _loadPodcastEpisodesForSetup();
  } else if (mode === 'paste') {
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'none';
    pasteSection.style.display = 'block';
    btn.textContent = 'Generate summary';
    if (!document.getElementById('setup-paste-blocks').children.length) addPasteBlock();
  } else if (mode === 'knowledge') {
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'none';
    if (podcastSection) podcastSection.style.display = 'block';
    btn.textContent = 'Generate from source';
    _loadPodcastEpisodesForSetup();
  } else if (mode === 'book') {
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'none';
    if (bookSection) bookSection.style.display = 'block';
    btn.textContent = 'Generate from chapter';
    _loadBooksForSetup();
  } else if (mode === 'vocab') {
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'none';
    btn.textContent = 'Start (words only)';
    if (countLabel) countLabel.textContent = 'Review the due words directly — no story is generated.';
  } else {
    topicLabel.childNodes[0].textContent = 'Topic ';
    topicInput.placeholder = 'e.g. a day at a coffee shop';
    btn.textContent = 'Generate story';
    topicLabel.style.display = '';
    kahnemanSection.style.display = 'none';
  }
}

// Dropdown value meaning "let the server pick the model" — mirrors
// routes/story.SERVER_MODEL_SENTINEL. Not a model: the backend maps it to
// BRIEFING_MODEL and it is deliberately absent from ALLOWED_MODELS.
const SERVER_MODEL_VALUE = 'briefing-server';

// ── Modes that default to the server-resolved model ─────────────────────────
// paste (#910) and contextsummary (#1011) share the server-side briefing
// pipeline. Neither locks the dropdown: the OpenAI lock only ever existed
// because DeepSeek censors *news*, and #1011 removed the news auto-fetch
// entirely — pasted text and knowledge-base items are not news. Both merely
// *default* to the server placeholder, the only configuration this pipeline is
// verified on. knowledge mode made the same move earlier (#561/#640).

// Per-mode remembered model (issue #561): first use follows ai.DEFAULT_MODEL;
// later visits keep the user's explicit selection.
// paste/contextsummary default to the server placeholder itself.
const MODE_MODEL_DEFAULTS = {
  story: 'gpt-6-luna',
  kahneman: 'gpt-6-luna',
  podcast: 'gpt-6-luna',
  knowledge: 'gpt-6-luna',
  book: 'gpt-6-luna',
  paste: SERVER_MODEL_VALUE,
  contextsummary: SERVER_MODEL_VALUE,
};
// The previous default was also saved as a per-mode choice. Migrate it once
// so existing browsers receive the new default, while later manual picks stay.
if (!localStorage.getItem('gpt6LunaDefaultApplied')) {
  for (const mode of ['story', 'knowledge', 'book', 'kahneman', 'podcast']) {
    if (localStorage.getItem('setupModel:' + mode) === 'deepseek-v4-flash')
      localStorage.setItem('setupModel:' + mode, 'gpt-6-luna');
  }
  if (localStorage.getItem('knowledgeChatModel') === 'deepseek-v4-flash')
    localStorage.setItem('knowledgeChatModel', 'gpt-6-luna');
  localStorage.setItem('gpt6LunaDefaultApplied', '1');
}
let _modelSelMode = 'story';   // mode the model dropdown's current value belongs to

// Modes whose dropdown carries the "let the server decide" option.
const SERVER_MODEL_MODES = ['paste', 'contextsummary'];

function _autoSwitchModelForMode(mode) {
  const modelSel = document.getElementById('setup-model');
  if (!modelSel) return;

  // The "let the server decide" option exists for the modes the server may
  // resolve on its own. routes/story.py maps this value back to BRIEFING_MODEL
  // (SERVER_MODEL_SENTINEL there).
  const wantsServerOpt = SERVER_MODEL_MODES.includes(mode);
  let serverOpt = document.getElementById('setup-model-server-opt');
  if (wantsServerOpt && !serverOpt) {
    serverOpt = document.createElement('option');
    serverOpt.id = 'setup-model-server-opt';
    serverOpt.value = SERVER_MODEL_VALUE;
    serverOpt.textContent = 'Server: BRIEFING_MODEL (gpt-6-luna)';
    modelSel.appendChild(serverOpt);
  }

  modelSel.disabled = false;
  modelSel.title = wantsServerOpt
    ? 'Server: BRIEFING_MODEL is the default — pick another model to override it'
    : '';
  if (serverOpt && !wantsServerOpt) {
    // Leaving a server-placeholder mode: the placeholder is not a model, so it
    // must never survive into a mode whose branch does not understand it.
    if (modelSel.value === SERVER_MODEL_VALUE) modelSel.value = '';
    serverOpt.remove();
  }
  // Every mode remembers its own model selection (issue #561) — save the
  // outgoing mode's value, then restore the incoming mode's last pick (or its
  // hardcoded default, or just leave the current value untouched).
  // paste/contextsummary may persist the server placeholder: for them it is a
  // real choice ("let the server decide"), not a locked-in stand-in (#910).
  if (_modelSelMode
      && (modelSel.value !== SERVER_MODEL_VALUE || SERVER_MODEL_MODES.includes(_modelSelMode)))
    localStorage.setItem('setupModel:' + _modelSelMode, modelSel.value);
  const remembered = localStorage.getItem('setupModel:' + mode);
  modelSel.value = remembered || MODE_MODEL_DEFAULTS[mode] || modelSel.value;
  if (!modelSel.value) modelSel.selectedIndex = 0;   // remembered value no longer in the list
  _modelSelMode = mode;
}

// ── Paste mode: repeatable pasted-content blocks ────────────────────────────
let _pasteBlockSeq = 0;

function addPasteBlock() {
  const container = document.getElementById('setup-paste-blocks');
  const id = `paste-block-${_pasteBlockSeq++}`;
  const block = document.createElement('div');
  block.className = 'paste-block';
  block.id = id;
  block.style.cssText = 'border:1px solid var(--border,#ddd);border-radius:6px;padding:8px;margin-bottom:8px';
  block.innerHTML = `
    <div style="display:flex;gap:8px;margin-bottom:6px;align-items:center">
      <input class="edit-input paste-block-title" type="text" placeholder="Title (optional)" style="flex:1;min-width:0;box-sizing:border-box">
      <input class="edit-input paste-block-url" type="url" placeholder="URL (optional)" style="flex:1;min-width:0;box-sizing:border-box">
      <button class="edit-cancel-btn" style="padding:4px 10px;font-size:12px;flex-shrink:0" onclick="document.getElementById('${id}').remove()">✕</button>
    </div>
    <textarea class="edit-input paste-block-text" rows="5" placeholder="Paste content here…" style="display:block;width:100%;box-sizing:border-box;resize:vertical"></textarea>`;
  container.appendChild(block);
}

function _collectPastedContents() {
  return Array.from(document.querySelectorAll('#setup-paste-blocks .paste-block'))
    .map(block => ({
      title: block.querySelector('.paste-block-title').value.trim(),
      url: block.querySelector('.paste-block-url').value.trim(),
      text: block.querySelector('.paste-block-text').value.trim(),
    }))
    .filter(a => a.text);
}

let _kahnemanChapters = null;

async function _ensureKahnemanChapters() {
  if (_kahnemanChapters) return;
  try {
    const data = await api('GET', '/api/kahneman/chapters');
    if (data.available && data.chapters.length) _kahnemanChapters = data.chapters;
  } catch (e) { /* silent */ }
}

// ── Kahneman examples popup (chapter summary + book's original quotes) ──────────
const _kahnemanExamplesCache = {}; // chapter number → { summary, examples }

async function openKahnemanExamples(chNum, conceptZh) {
  const overlay = document.getElementById('kahneman-examples-overlay');
  const modal   = document.getElementById('kahneman-examples-modal');
  const titleEl = document.getElementById('kahneman-examples-title');
  const bodyEl  = document.getElementById('kahneman-examples-body');
  titleEl.textContent = conceptZh || `第${chNum}章`;
  bodyEl.innerHTML = '<div class="kahneman-examples-loading">加载中…</div>';
  overlay.style.display = '';
  modal.style.display = '';

  let chapter = _kahnemanExamplesCache[chNum];
  if (!chapter) {
    try {
      const data = await api('GET', `/api/kahneman/chapter/${chNum}`);
      chapter = {
        summary: data.chapter?.concept_zh || '',
        detail: data.chapter?.summary_zh || '',
        examples: data.chapter?.examples_zh || [],
        part: data.chapter?.part_zh || '',
        titleEn: data.chapter?.title_en || '',
      };
      _kahnemanExamplesCache[chNum] = chapter;
    } catch (e) { chapter = { summary: '', examples: [], part: '' }; }
  }
  if (modal.style.display === 'none') return; // closed while loading
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const enHtml = chapter.titleEn
    ? `<div class="kahneman-title-en">${esc(chapter.titleEn)}</div>` : '';
  const partHtml = chapter.part
    ? `<div class="kahneman-part-label">${esc(chapter.part)}</div>` : '';
  const summaryHtml = chapter.summary
    ? `<div class="kahneman-summary">${esc(chapter.summary)}</div>` : '';
  const detailHtml = chapter.detail
    ? `<div class="kahneman-examples-label">本章机制与典型情境</div>`
      + `<div class="kahneman-detail">${esc(chapter.detail)}</div>`
    : '';
  const examplesHtml = chapter.examples.length
    ? `<div class="kahneman-examples-label">书中原句</div>`
      + chapter.examples.map(ex => `<p class="kahneman-example">${esc(ex)}</p>`).join('')
    : '<div class="kahneman-examples-loading">本章暂无书中原句。</div>';
  bodyEl.innerHTML = enHtml + partHtml + summaryHtml + detailHtml + examplesHtml;
}

function closeKahnemanExamples() {
  document.getElementById('kahneman-examples-overlay').style.display = 'none';
  document.getElementById('kahneman-examples-modal').style.display = 'none';
}

let _currentReasoning = '';
let _currentSourceUrl = '';
let _currentReasoningIsNews = false;
// Knowledge mode (#931) is the third kind of reasoning popup, next to
// kahneman's and news flow's — the title is picked from this rather than from
// another boolean, because "which of N" stops being expressible as a flag the
// moment there are three of them.
let _currentReasoningIsKnowledge = false;
// Knowledge mode (#1197): {id, title} of the item the current sentence came
// from, for the popup's "open source" button. null in every other mode.
let _currentReasoningEpisode = null;

// Episode id encoded in a sentence's source_url, or null.
//
// Since #790 knowledge mode stores the IN-APP detail page as source_url
// ("/#podcast-12" for podcasts, "/#knowledge-12" for everything else), never
// the external article/video URL. So the episode id a sentence came from is
// already carried per sentence — no gen_params lookup (which only knows the
// story's FIRST source, wrong as soon as several were selected, #752/#776)
// and no new column. Returns null for kahneman, briefing/news flow, book mode
// and any external URL. Kontextsummary (#1011) DOES match — its material comes
// from the knowledge base — so ask _hidesInlineContext() below, not this
// function, whenever the question is "does this mode use the light bulb".
function _episodeIdFromSourceUrl(url) {
  const m = /^\/#(?:podcast|knowledge)-(\d+)$/.exec(url || '');
  return m ? parseInt(m[1], 10) : null;
}

// Whether this sentence's explanation belongs in the 💡 popup (knowledge/book,
// #931) instead of an inline context block above the sentence.
//
// The episode id alone is NOT enough since #1011: Kontextsummary sources its
// material from the knowledge base too, so its sentences carry the same in-app
// source_url — but it IS the inline-context mode (context_de / reasoning_zh are
// the whole point of it), so it must not be swept into the knowledge branch by
// URL shape. Navigation stays URL-based (an in-app hash link must pop the modal
// rather than open a tab) — only the context/light-bulb split is mode-based.
function _hidesInlineContext(s) {
  return _episodeIdFromSourceUrl(s?.source_url) !== null
      && _activeStoryMode() !== 'contextsummary';
}
// Mode of the last story generation started from the setup modal ('' when the
// session was resumed without it) — only used to pick the background-popup title.
let _currentStoryMode = '';

// Mode of the currently loaded story — reads the story's stored gen_params
// (survives session resume, unlike _currentStoryMode).
function _activeStoryMode() {
  try {
    const gp = story?.gen_params;
    if (gp) return (typeof gp === 'string' ? JSON.parse(gp) : gp).mode || '';
  } catch { /* malformed gen_params — fall through */ }
  return _currentStoryMode || '';
}

// ── Kontextsummary display language (issue #452) ────────────────────────────
// Toggle whether the context text and article titles show in the original
// language (German, 'de') or Chinese ('zh'). Publisher (source_name) is a brand
// name, always shown as-is. Persisted in localStorage; press g or use the
// settings switch to flip. Chinese title falls back to the German source title
// for the briefing pipeline (which has no AI headline).
let _newsflowLang = (localStorage.getItem('newsflowLang') === 'zh') ? 'zh' : 'de';

function _escHtml(t) {
  return String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

// Chinese summary of a knowledge item (#708): a full translation of the German
// one, carrying the same <p>/<b> markup. Mirrors podcast._summary_zh_html —
// escape everything, then let only those structural tags back through, so a
// model that ignores the contract can't inject markup into the page.
// Summaries written before #708 are plain text: their blank-line paragraphs
// become <p> here, since the CSS no longer preserves newlines.
function _summaryZhHtml(t) {
  const esc = _escHtml(t).replace(/&lt;(\/?(?:p|b|strong|em|i)|br\s*\/?)&gt;/g, '<$1>');
  if (esc.includes('<p>')) return esc;
  return esc.split(/\n\s*\n/).map(p => p.trim()).filter(Boolean)
            .map(p => `<p>${p.replace(/\n/g, '<br>')}</p>`).join('');
}

// Context text for the current news card in the selected language.
function _newsContextText(s) {
  if (!s) return '';
  return _newsflowLang === 'zh' ? (s.reasoning_zh || '') : (s.context_de || '');
}

// Small "title · publisher" HTML (an <a> when a source_url exists, else <span>).
function _newsSourceHtml(s) {
  if (!s) return '';
  const title = _newsflowLang === 'zh'
    ? (s.concept_zh || s.source_title || '')
    : (s.source_title || '');
  const label = [title, s.source_name || ''].filter(Boolean).join(' · ');
  if (!label) return '';
  const inner = `${_escHtml(label)} ↗`;
  if (s.source_url) {
    const href = _escHtml(s.source_url).replace(/"/g, '&quot;');
    return `<a class="news-source-line" href="${href}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${inner}</a>`;
  }
  return `<span class="news-source-line">${_escHtml(label)}</span>`;
}

// Knowledge mode's 📄 source button (#931), used on both card faces.
//
// Same idea as book mode's chapter link (#865): the source title points at an
// in-app page (#790), so letting the <a> navigate would throw Daniel out of
// the review session. Clicking pops the item's summary in the shared modal
// (#930) and closing it lands back on the card, mid-review.
//
// Applies to every sentence whose source_url is an in-app hash link, which
// since #1011 includes Kontextsummary — that mode keeps its inline context but
// its source title is an in-app page just the same, so it must pop the modal
// rather than open a tab. Historical news/briefing stories carry real external
// article links and keep opening in a new tab.
function _wireKnowledgeSourceLink(container, s) {
  const epId = _episodeIdFromSourceUrl(s?.source_url);
  if (epId === null || !container) return;
  const link = container.querySelector('a.news-source-line');
  if (!link) return;
  link.onclick = (e) => {
    e.preventDefault();
    e.stopPropagation();
    openKnowledgeSummaryPopup(epId, s?.source_title || '');
  };
}

// Verb slot tag (#1295): "Indefinido · 3. Sg." on front and back of the card.
// textContent only; called on every card so no tag survives onto the next card.
function _renderGrammarHint(s) {
  let text = s?.grammar_hint || '';
  // reg./irreg. im selben Etikett (#1363), sobald /api/word geladen ist
  const r = (wordDetails && card && wordDetails.id === card.word_id)
    ? wordDetails.verb_regularity : null;
  if (text && r) text += r === 'irregular' ? ' · irreg.' : ' · reg.';
  // Second back box: the conjugation pattern (Musterkarten), only next to a tense box
  const patternText = text ? _patternOnly(s?.conj_pattern_label) : '';
  // Reading/listening: the tag on the front would reveal what is being tested.
  const cat = card?.category || category;
  const frontAllowed = cat !== 'reading' && cat !== 'listening';
  // Word-bank (Tiles) mode: the tag sits under "Reconstruct the sentence"
  // instead of above the sentence.
  const wbWrap = document.getElementById('word-bank-wrap');
  const inWordBank = !!wbWrap && wbWrap.style.display !== 'none';
  const show = {
    'grammar-hint': !inWordBank && frontAllowed,
    'grammar-hint-wb': inWordBank && frontAllowed,
    'grammar-hint-back': true,
  };
  for (const id of Object.keys(show)) {
    const el = document.getElementById(id);
    if (!el) continue;
    // Front: blur the tense so Daniel first works it out himself; a tap
    // reveals it. The person stays readable. The back always shows it plain.
    if (id !== 'grammar-hint-back' && text && _tenseBlurEnabled()) {
      _setBlurredTenseHint(el, text);
    } else {
      // Back: tense and pattern in ONE tag (two boxes took too much room).
      el.textContent = (id === 'grammar-hint-back' && patternText)
        ? text + ' · ' + patternText : text;
      el.onclick = null;
    }
    el.style.display = (text && show[id]) ? '' : 'none';
  }
  const pat = document.getElementById('grammar-pattern-back');
  if (pat) { pat.textContent = ''; pat.style.display = 'none'; }
}

// Blurred tense on the front of the verb slot tag. Stored per device
// (localStorage, default on); switch under Settings → Spanish.
function _tenseBlurEnabled() {
  try { return localStorage.getItem('esTenseBlur') !== 'false'; } catch { return true; }
}
function setTenseBlur(on) {
  try { localStorage.setItem('esTenseBlur', on ? 'true' : 'false'); } catch {}
  if (typeof sentence !== 'undefined' && sentence) _renderGrammarHint(sentence);
}
// "Imperfecto · 3. Sg. · irreg." → blurred "Imperfecto", rest plain. textContent only.
function _setBlurredTenseHint(el, text) {
  const parts = text.split(' · ');
  el.textContent = '';
  const tense = document.createElement('span');
  tense.className = 'grammar-tense-blur';
  tense.textContent = parts[0];
  tense.title = 'Tippen zum Aufdecken';
  el.appendChild(tense);
  if (parts.length > 1) el.appendChild(document.createTextNode(' · ' + parts.slice(1).join(' · ')));
  el.onclick = (e) => {
    e.stopPropagation();
    tense.classList.add('revealed');
  };
}

// "Presente · -er (regelmäßig)" → "-er (regelmäßig)": the tense is in the other box (#1448).
function _patternOnly(label) {
  const parts = String(label || '').split(' · ');
  // "(regelmäßig)" repeats the reg./irreg. already in the tense tag.
  return (parts.length > 1 ? parts.slice(1).join(' · ') : '')
    .replace(/\s*\((?:un)?regelmäßig\)/g, '').trim();
}

// Front side: context (above the Chinese sentence) + source line (below it).
function _renderNewsFront() {
  const ctxDe = document.getElementById('sentence-context-de');
  const url = sentence?.source_url || '';
  // Knowledge mode (#931): the reasoning lives in the 💡 popup now, not printed
  // above the sentence. On the front it was worse than clutter — reasoning_zh
  // starts with the very fact the sentence retells, so a reading card showed
  // the answer before it was flipped. Kontextsummary keeps its context (#452).
  const ctxText = _hidesInlineContext(sentence) ? '' : _newsContextText(sentence);
  ctxDe.textContent = ctxText;
  ctxDe.style.display = ctxText ? 'block' : 'none';
  const ctxClickable = !!(ctxText && url);
  ctxDe.classList.toggle('clickable-sentence', ctxClickable);
  ctxDe.onclick = ctxClickable ? () => window.open(url, '_blank', 'noopener') : null;

  // Title · publisher on the front for every category (issue #464) — listening
  // and creating cards were previously excluded, matching nothing on the back.
  const srcEl = document.getElementById('news-source-front');
  if (srcEl) {
    const html = _newsSourceHtml(sentence);
    srcEl.innerHTML = html;
    srcEl.style.display = html ? 'block' : 'none';
    _wireKnowledgeSourceLink(srcEl, sentence);
  }
}

// Back side: context + source line, small, above the target sentence
// (replaces the old light bulb for the briefing pipeline). Kahneman keeps its light bulb.
function _renderNewsBackSource(s) {
  const el = document.getElementById('news-back-source');
  if (!el) return;
  const ctx = _newsContextText(s);
  const srcHtml = _newsSourceHtml(s);
  if (!ctx && !srcHtml) { el.style.display = 'none'; el.innerHTML = ''; return; }
  const url = s?.source_url || '';
  // Knowledge mode (#931): the reasoning moves into the 💡 popup (wired up in
  // the card renderer) and the source title becomes the 📄 button below, so
  // the inline context block is NOT rendered here — Daniel asked for the two
  // clean kahneman-style buttons instead of a wall of text above the sentence.
  // Kontextsummary keeps its inline context: that block is what #452/#454/#464
  // deliberately built, and its cards have no light bulb to move it into.
  const knowledgeEpId = _hidesInlineContext(s) ? _episodeIdFromSourceUrl(url) : null;
  // Title · publisher above the context (issue #454).
  let html = srcHtml;
  if (ctx && knowledgeEpId === null) html += `<div class="news-back-context${url ? ' clickable-sentence' : ''}">${_escHtml(ctx)}</div>`;
  el.innerHTML = html;
  el.style.display = 'block';
  if (ctx && url && knowledgeEpId === null) {
    const c = el.querySelector('.news-back-context');
    if (c) c.onclick = () => window.open(url, '_blank', 'noopener');
  }
  // Knowledge mode's 📄 button (#931): same idea as book mode's chapter link
  // below — the source title is an in-app page, so opening it in a new tab
  // would throw Daniel out of the review session. Clicking pops the item's
  // summary in the shared modal (openKnowledgeSummaryPopup, #930) and closing
  // it lands back on the card, mid-review, exactly where he was.
  _wireKnowledgeSourceLink(el, s);
  // Book mode's clickable source title (issue #865): the same news-back-source
  // slot knowledge mode uses, but a book chapter isn't an external page to open
  // in a new tab — clicking it pops the chapter's own summary modal (#864's
  // kahneman-style concept + summary), which is what Daniel actually asked for
  // ("quick summary of this chapter while reviewing").
  const bookLink = el.querySelector('a.news-source-line');
  if (bookLink) {
    const m = /^\/#book-(\d+)-chapter-(\d+)$/.exec(bookLink.getAttribute('href') || '');
    if (m) {
      bookLink.onclick = (e) => {
        e.preventDefault();
        e.stopPropagation();
        openBookChapterSummary(parseInt(m[1], 10), parseInt(m[2], 10));
      };
    }
  }
}

// Flip the news-flow display language and re-render the visible news UI.
function toggleNewsflowLang() {
  _newsflowLang = _newsflowLang === 'zh' ? 'de' : 'zh';
  localStorage.setItem('newsflowLang', _newsflowLang);
  _renderNewsFront();
  _renderNewsBackSource(sentence);
  _syncNewsflowLangSwitch();
}

// Keep the settings switch label in sync with the current value.
function _syncNewsflowLangSwitch() {
  const sw = document.getElementById('newsflow-lang-switch');
  if (sw) {
    sw.checked = _newsflowLang === 'zh';
    const lbl = document.getElementById('newsflow-lang-value');
    if (lbl) lbl.textContent = _newsflowLang === 'zh' ? '中文' : 'Original (DE)';
  }
}

function setNewsflowLangFromSwitch(checked) {
  _newsflowLang = checked ? 'zh' : 'de';
  localStorage.setItem('newsflowLang', _newsflowLang);
  _renderNewsFront();
  _renderNewsBackSource(sentence);
  _syncNewsflowLangSwitch();
}

function openReasoning() {
  if (!_currentReasoning && !_currentSourceUrl) return;
  document.getElementById('reasoning-modal-title').textContent =
    _currentReasoningIsKnowledge
      ? '💡 为什么选这句?'
      : _currentReasoningIsNews
        ? (_currentStoryMode === 'paste' ? '📋 内容背景' : '📰 新闻背景')
        : '💡 为什么这句体现本章偏误?';
  document.getElementById('reasoning-body').textContent = _currentReasoning;
  const linkEl = document.getElementById('reasoning-source-link');
  if (_currentSourceUrl) {
    linkEl.href = _currentSourceUrl;
    linkEl.style.display = '';
  } else {
    linkEl.style.display = 'none';
  }
  // Knowledge mode (#1197): the source is an in-app page — a button that
  // swaps this popup for the item's summary popup, never an <a href>.
  const kBtn = document.getElementById('reasoning-knowledge-btn');
  if (kBtn) kBtn.style.display = (_currentReasoningIsKnowledge && _currentReasoningEpisode?.id != null) ? '' : 'none';
  document.getElementById('reasoning-overlay').style.display = '';
  document.getElementById('reasoning-modal').style.display = '';
}

// Knowledge mode (#1197): from the 💡 popup straight to the item's summary
// (the tappable-word popup of #930/#1191), closing back onto the card.
function openReasoningSource() {
  const ep = _currentReasoningEpisode;
  if (!ep || ep.id == null) return;
  closeReasoning();
  openKnowledgeSummaryPopup(ep.id, ep.title);
}

function closeReasoning() {
  document.getElementById('reasoning-overlay').style.display = 'none';
  document.getElementById('reasoning-modal').style.display = 'none';
}

async function _loadKahnemanChapters() {
  const container = document.getElementById('setup-kahneman-chapters');
  const loading = document.getElementById('setup-kahneman-loading');
  if (_kahnemanChapters) { _renderKahnemanChapters(); return; }
  container.style.display = 'none';
  loading.style.display = 'block';
  try {
    const data = await api('GET', '/api/kahneman/chapters');
    if (!data.available || !data.chapters.length) {
      loading.textContent = 'No chapters found. Run python extract_kahneman.py first.';
      return;
    }
    _kahnemanChapters = data.chapters;
    loading.style.display = 'none';
    container.style.display = 'block';
    _renderKahnemanChapters();
  } catch (e) {
    loading.textContent = 'Failed to load chapters.';
  }
}

function _renderKahnemanChapters() {
  const container = document.getElementById('setup-kahneman-chapters');
  if (!_kahnemanChapters) return;
  let lastPart = null;
  container.innerHTML = _kahnemanChapters.map(ch => {
    // Insert a part header (with a select-all checkbox) before the first chapter of each part.
    let header = '';
    if (ch.part_number != null && ch.part_number !== lastPart) {
      lastPart = ch.part_number;
      header = `
      <label class="kahneman-part-header">
        <input type="checkbox" class="kahneman-part-cb" data-part="${ch.part_number}"
               onchange="_toggleKahnemanPart(${ch.part_number}, this.checked)">
        <span class="kahneman-part-title">${ch.part_zh || ''}</span>
      </label>`;
    }
    return header + `
    <label class="kahneman-chapter-row">
      <input type="checkbox" class="kahneman-chapter-cb" value="${ch.number}" data-part="${ch.part_number}" onchange="_updateKahnemanCount()">
      <div class="kahneman-chapter-info">
        <span class="kahneman-chapter-title">第${ch.number}章 ${ch.title_zh}</span>
        <span class="kahneman-chapter-concept">${ch.concept_zh}</span>
      </div>
    </label>`;
  }).join('');
  _updateKahnemanCount();
}

function _toggleKahnemanPart(partNum, checked) {
  document.querySelectorAll(`.kahneman-chapter-cb[data-part="${partNum}"]`)
    .forEach(cb => { cb.checked = checked; });
  _updateKahnemanCount();
}

function _updateKahnemanCount() {
  const checked = document.querySelectorAll('.kahneman-chapter-cb:checked').length;
  const countEl = document.getElementById('setup-kahneman-count');
  countEl.textContent = checked ? `(${checked} selected)` : '(none selected → random 5)';
  // Sync each part checkbox: checked if all chapters selected, indeterminate if some.
  document.querySelectorAll('.kahneman-part-cb').forEach(partCb => {
    const part = partCb.dataset.part;
    const chapters = document.querySelectorAll(`.kahneman-chapter-cb[data-part="${part}"]`);
    const sel = document.querySelectorAll(`.kahneman-chapter-cb[data-part="${part}"]:checked`).length;
    partCb.checked = sel > 0 && sel === chapters.length;
    partCb.indeterminate = sel > 0 && sel < chapters.length;
  });
}

function randomKahnemanChapters() {
  if (!_kahnemanChapters) return;
  const all = Array.from(document.querySelectorAll('.kahneman-chapter-cb'));
  all.forEach(cb => { cb.checked = false; });
  const indices = [];
  while (indices.length < Math.min(5, all.length)) {
    const i = Math.floor(Math.random() * all.length);
    if (!indices.includes(i)) indices.push(i);
  }
  indices.forEach(i => { all[i].checked = true; });
  _updateKahnemanCount();
}

// ── Knowledge item picker (issue #482, feed filter #561, kind filter #654) —
// single-select, template copied from the kahneman chapter selector above
// but radio-style (one item per story). Renamed from podcast-only to
// knowledge (podcast/video/article) in #654 — element ids kept as
// setup-podcast-* to minimize churn (they're internal, not user-facing).
let _setupPodcastFeeds = null;              // null = not loaded yet
// key `${kind}|${feedId}` ('' feedId = all podcasts, only meaningful for kind=podcast) → episodes array
let _setupPodcastEpisodesByFeed = {};
let _setupKnowledgeKind = localStorage.getItem('setupKnowledgeKind') || 'podcast';
// Multi-select of knowledge-base items (issue #752): id -> {id, title, kind}. This
// Map — not the checkbox DOM — is the single source of truth, because switching
// Source type or podcast feed re-renders #setup-podcast-episodes from scratch and
// would otherwise wipe out any selection made under a different kind/feed.
// Modes that source their material from the knowledge base and therefore share
// this multi-select: knowledge (#752) and contextsummary (#1011).
const KNOWLEDGE_SOURCE_MODES = ['knowledge', 'contextsummary'];
let _setupSelectedEpisodes = new Map();
// Words per AI call (issue #563 podcast-only, #574 all modes): persisted per
// mode like setupModel. null = the mode's default chunking. Read by
// _storyParams for every generation URL.
function _savedBatchSize(mode) {
  return parseInt(localStorage.getItem('setupBatch:' + mode), 10) || null;
}
// One-time migrations: the podcast-only #563 key, then the #654 mode rename
// (podcast -> knowledge) so an existing per-mode batch size still applies.
(() => {
  const old = localStorage.getItem('podcastBatchSize');
  if (old) {
    localStorage.setItem('setupBatch:podcast', old);
    localStorage.removeItem('podcastBatchSize');
  }
  const oldPodcastBatch = localStorage.getItem('setupBatch:podcast');
  if (oldPodcastBatch && !localStorage.getItem('setupBatch:knowledge')) {
    localStorage.setItem('setupBatch:knowledge', oldPodcastBatch);
  }
  const oldPodcastModel = localStorage.getItem('setupModel:podcast');
  if (oldPodcastModel && !localStorage.getItem('setupModel:knowledge')) {
    localStorage.setItem('setupModel:knowledge', oldPodcastModel);
  }
})();

async function _loadPodcastEpisodesForSetup() {
  const container = document.getElementById('setup-podcast-episodes');
  const loading = document.getElementById('setup-podcast-loading');
  const feedSel = document.getElementById('setup-podcast-feed');
  const kindSel = document.getElementById('setup-knowledge-kind');
  if (!container) return;
  if (kindSel) {
    kindSel.value = _setupKnowledgeKind;
    kindSel.onchange = _onKnowledgeKindChange;
  }
  // The feed filter dropdown only makes sense for the podcast kind — videos
  // and articles aren't grouped by RSS feed (issue #654).
  if (feedSel) feedSel.style.display = _setupKnowledgeKind === 'podcast' ? '' : 'none';
  if (_setupPodcastFeeds === null) {
    try {
      const feeds = await api('GET', '/api/podcast/feeds');
      _setupPodcastFeeds = feeds || [];
      if (feedSel) {
        const esc = s => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
        feedSel.innerHTML = '<option value="">All podcasts</option>' +
          _setupPodcastFeeds.map(f => `<option value="${f.id}">${esc(f.title || f.url)}</option>`).join('');
        feedSel.onchange = _onPodcastFeedFilterChange;
      }
    } catch (e) {
      _setupPodcastFeeds = [];
    }
  }
  await _loadPodcastEpisodesForCurrentFeed();
}

// Source-type switch (🎙️ podcast | 📺 video | 📄 article |
// 📰 newsletter, issues #654/#925) —
// re-renders the episode list for the newly selected kind.
function _onKnowledgeKindChange() {
  const kindSel = document.getElementById('setup-knowledge-kind');
  _setupKnowledgeKind = (kindSel && kindSel.value) || 'podcast';
  localStorage.setItem('setupKnowledgeKind', _setupKnowledgeKind);
  const feedSel = document.getElementById('setup-podcast-feed');
  if (feedSel) feedSel.style.display = _setupKnowledgeKind === 'podcast' ? '' : 'none';
  // The list is re-rendered from scratch for the new kind, but the selection
  // itself survives (issue #752) — _setupSelectedEpisodes, not the DOM, is
  // the source of truth, and _renderPodcastEpisodes re-checks boxes from it.
  _loadPodcastEpisodesForCurrentFeed();
}

function _onPodcastFeedFilterChange() {
  _loadPodcastEpisodesForCurrentFeed();
}

async function _loadPodcastEpisodesForCurrentFeed() {
  const container = document.getElementById('setup-podcast-episodes');
  const loading = document.getElementById('setup-podcast-loading');
  const feedSel = document.getElementById('setup-podcast-feed');
  if (!container) return;
  const kind = _setupKnowledgeKind || 'podcast';
  const feedId = (kind === 'podcast' && feedSel) ? feedSel.value : '';
  const cacheKey = `${kind}|${feedId}`;
  if (_setupPodcastEpisodesByFeed[cacheKey]) { _renderPodcastEpisodes(cacheKey); return; }
  container.style.display = 'none';
  if (loading) loading.style.display = 'block';
  try {
    // kind=podcast keeps the existing feed_id filter; video/article ignore it
    // and just list every item of that kind (issue #654 — /api/podcast/episodes
    // already supports ?kind= since #651).
    const url = '/api/podcast/episodes?limit=1000&kind=' + encodeURIComponent(kind) +
      (feedId ? `&feed_id=${feedId}` : '');
    const data = await api('GET', url);
    // Only items with a finished summary can seed a story (issue #482).
    _setupPodcastEpisodesByFeed[cacheKey] = (data || []).filter(ep => ep.status === 'summarized');
    if (loading) loading.style.display = 'none';
    container.style.display = 'block';
    _renderPodcastEpisodes(cacheKey);
  } catch (e) {
    if (loading) loading.textContent = 'Failed to load items.';
  }
}

function _renderPodcastEpisodes(cacheKey) {
  const container = document.getElementById('setup-podcast-episodes');
  const episodes = _setupPodcastEpisodesByFeed[cacheKey];
  if (!container || !episodes) return;
  if (!episodes.length) {
    container.innerHTML = '<div style="padding:12px;text-align:center;color:var(--muted,#888);font-size:13px">No summarized items yet.</div>';
    return;
  }
  const esc = s => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  // Checkboxes, not radios (issue #752 — multiple items can seed one story).
  // `checked` is driven by _setupSelectedEpisodes, not by what was checked
  // before the list was re-rendered (e.g. after switching Source type).
  container.innerHTML = episodes.map(ep => `
    <label class="kahneman-chapter-row">
      <input type="checkbox" class="podcast-episode-cb" value="${ep.id}"
        ${_setupSelectedEpisodes.has(ep.id) ? 'checked' : ''}
        onchange="_onEpisodeCheckboxChange(this, ${ep.id}, '${_setupKnowledgeKind}')">
      <div class="kahneman-chapter-info">
        <span class="kahneman-chapter-title">${esc(ep.title || '(untitled)')}</span>
        <span class="kahneman-chapter-concept">${esc(_localDate(ep.published_at || ''))}</span>
      </div>
    </label>`).join('');
}

// Checkbox change handler for the knowledge-item list (issue #752). Keeps
// _setupSelectedEpisodes (the source of truth) in sync and re-renders the
// "Selected: N" chip list above it. Title/kind are captured from the row at
// check-time so the chip list still shows a name after the underlying list
// is re-rendered for a different kind/feed.
function _onEpisodeCheckboxChange(cb, id, kind) {
  if (cb.checked) {
    // Pull the title straight from the row rather than re-searching the
    // cached lists — the row that fired this event always has it.
    const title = cb.closest('.kahneman-chapter-row')
      ?.querySelector('.kahneman-chapter-title')?.textContent || `#${id}`;
    _setupSelectedEpisodes.set(id, { id, title, kind });
  } else {
    _setupSelectedEpisodes.delete(id);
  }
  _renderSetupSelectedEpisodes();
}

// Renders the "Selected: N" chip list above the item picker (issue #752).
// Hidden entirely when nothing is selected — an empty chip bar is just noise.
function _renderSetupSelectedEpisodes() {
  const box = document.getElementById('setup-podcast-selected');
  if (!box) return;
  const esc = s => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const items = Array.from(_setupSelectedEpisodes.values());
  if (!items.length) { box.style.display = 'none'; box.innerHTML = ''; return; }
  box.style.display = 'block';
  const kindIcon = { podcast: '🎙️', video: '📺', article: '📄', newsletter: '📰' };
  box.innerHTML = `<div style="font-size:12px;color:var(--muted,#888);margin-bottom:4px">Selected: ${items.length}</div>` +
    items.map(it => `
      <span style="display:inline-flex;align-items:center;gap:4px;background:var(--hover-bg,#f0f0f0);
        border-radius:12px;padding:2px 8px 2px 10px;margin:0 4px 4px 0;font-size:12px;max-width:100%">
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:220px">${kindIcon[it.kind] || ''} ${esc(it.title)}</span>
        <span role="button" aria-label="Remove" onclick="_setupRemoveEpisode(${it.id})"
          style="cursor:pointer;color:var(--muted,#888);font-weight:700;padding:0 2px">×</span>
      </span>`).join('');
}

// Removing via the chip's × (issue #752): drop from the selection map, then
// uncheck the corresponding checkbox if it's currently visible in the list
// (it won't be if the user is looking at a different kind/feed right now).
function _setupRemoveEpisode(id) {
  _setupSelectedEpisodes.delete(id);
  const cb = document.querySelector(`.podcast-episode-cb[value="${id}"]`);
  if (cb) cb.checked = false;
  _renderSetupSelectedEpisodes();
}

function _getSelectedChapterIds() {
  return Array.from(document.querySelectorAll('.kahneman-chapter-cb:checked'))
    .map(cb => parseInt(cb.value));
}

// ── Book chapter picker (issue #865): two dropdowns, book then chapter — a
// reading list makes no sense here (unlike knowledge mode's multi-select),
// Daniel's ask was "pick a book, pick a chapter". Only EPUBs are listed
// (PDFs have no chapter structure, #864) and only chapters with
// status==='summarized' are selectable (an unsummarized chapter has no
// material to build sentences from).
let _setupBooks = null;          // null = not loaded yet; [] once loaded (possibly empty)
let _setupBookChaptersCache = {}; // book id -> chapters response ({chapters, available, reason})

async function _loadBooksForSetup() {
  const bookSel = document.getElementById('setup-book-select');
  const loading = document.getElementById('setup-book-loading');
  if (!bookSel) return;
  if (_setupBooks === null) {
    if (loading) loading.style.display = 'block';
    try {
      const books = await api('GET', '/api/books');
      _setupBooks = (books || []).filter(b => b.format === 'epub');
    } catch (e) {
      _setupBooks = [];
    }
    if (loading) loading.style.display = 'none';
  }
  const esc = s => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  if (!_setupBooks.length) {
    bookSel.innerHTML = '<option value="">No books uploaded yet</option>';
    bookSel.disabled = true;
    _renderSetupBookChapters([], null);
    return;
  }
  bookSel.disabled = false;
  bookSel.innerHTML = _setupBooks.map(b => `<option value="${b.id}">${esc(b.title)}</option>`).join('');
  await _onSetupBookChange();
}

async function _onSetupBookChange() {
  const bookSel = document.getElementById('setup-book-select');
  const loading = document.getElementById('setup-book-loading');
  if (!bookSel || !bookSel.value) { _renderSetupBookChapters([], null); return; }
  const bookId = parseInt(bookSel.value, 10);
  if (!_setupBookChaptersCache[bookId]) {
    if (loading) loading.style.display = 'block';
    try {
      _setupBookChaptersCache[bookId] = await api('GET', `/api/books/${bookId}/chapters`);
    } catch (e) {
      _setupBookChaptersCache[bookId] = { chapters: [], available: false, reason: 'Failed to load chapters.' };
    }
    if (loading) loading.style.display = 'none';
  }
  _renderSetupBookChapters(_setupBookChaptersCache[bookId].chapters, _setupBookChaptersCache[bookId]);
}

function _renderSetupBookChapters(chapters, data) {
  const chapterSel = document.getElementById('setup-book-chapter-select');
  const hint = document.getElementById('setup-book-hint');
  if (!chapterSel) return;
  const esc = s => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  // Only chapters that already have a summary can seed a story (issue #865) —
  // an unsummarized chapter has no material for the AI to work from.
  const summarized = (chapters || []).filter(ch => ch.status === 'summarized');
  if (!chapters || !chapters.length) {
    chapterSel.innerHTML = '<option value="">—</option>';
    chapterSel.disabled = true;
    if (hint) {
      hint.style.display = 'block';
      hint.textContent = (data && data.reason) || 'Select a book first.';
    }
    return;
  }
  if (!summarized.length) {
    chapterSel.innerHTML = '<option value="">—</option>';
    chapterSel.disabled = true;
    if (hint) {
      hint.style.display = 'block';
      hint.textContent = '这本书还没有生成过章节摘要';
    }
    return;
  }
  if (hint) hint.style.display = 'none';
  chapterSel.disabled = false;
  chapterSel.innerHTML = summarized.map(ch =>
    `<option value="${ch.id}">第${ch.number}章 · ${esc(ch.title_zh || ch.ref_label || '')}</option>`).join('');
}

function _getSelectedBookChapterId() {
  const chapterSel = document.getElementById('setup-book-chapter-select');
  const v = chapterSel && chapterSel.value;
  return v ? parseInt(v, 10) : null;
}

// Podcast/video/article item picker (issue #482, multi-select since #752).
// Reads from _setupSelectedEpisodes (not the DOM) so a selection made under
// a different Source type/feed — currently not rendered — still counts.
function _getSelectedEpisodeIds() {
  return Array.from(_setupSelectedEpisodes.keys());
}

function confirmStorySetup() {
  const topic       = document.getElementById('setup-topic').value.trim() || null;
  const maxHsk      = parseInt(document.getElementById('setup-hsk-slider').value, 10);
  const model       = document.getElementById('setup-model').value;
  const grammarFocus = document.getElementById('setup-grammar').value.trim() || null;
  const grammarPct  = parseInt(document.getElementById('setup-grammar-pct').value, 10) || 75;
  const mode        = document.getElementById('setup-mode').value;
  // Remember this mode's model choice (issue #561). The server placeholder is
  // a real selection for paste/contextsummary — "let the server decide" is what
  // those modes default to and the user may deliberately keep it (#910/#1011);
  // for every other mode it is not a model and must not be persisted.
  if (model && (model !== SERVER_MODEL_VALUE || SERVER_MODEL_MODES.includes(mode)))
    localStorage.setItem('setupModel:' + mode, model);
  // Remember the mode itself, per language (#972) — see openStorySetup().
  localStorage.setItem('setupMode:' + setupLang(), mode);
  const chapterIds  = mode === 'kahneman' ? _getSelectedChapterIds() : null;
  const articles    = mode === 'paste' ? _collectPastedContents() : null;
  // Kontextsummary shares knowledge mode's item picker (issue #1011).
  const episodeIds  = KNOWLEDGE_SOURCE_MODES.includes(mode) ? _getSelectedEpisodeIds() : null;
  // #929: snapshot the picked items (title + kind) for the loading screen's
  // source buttons. A snapshot, not a live read of _setupSelectedEpisodes —
  // that Map is cleared the next time the setup modal opens.
  // Kahneman (#980) gets the same buttons for its chapters. Seeded here so they
  // appear the instant the loading screen does; the server then reports the
  // chapters it actually used through /api/story-progress (authoritative — an
  // empty selection means "random 5", which only the server knows).
  _storyLoadingSources = KNOWLEDGE_SOURCE_MODES.includes(mode)
    ? Array.from(_setupSelectedEpisodes.values()).map(e => ({ id: e.id, title: e.title, kind: e.kind }))
    : mode === 'kahneman'
    ? (chapterIds || []).map(n => {
        const ch = _kahnemanChapters?.find(c => c.number === n);
        return { id: n, kind: 'kahneman', title: `第${n}章 ${ch?.title_zh || ''}`.trim() };
      })
    : [];
  const bookChapterId = mode === 'book' ? _getSelectedBookChapterId() : null;
  // Kontextsummary never sends articles: the server builds them from the picked
  // knowledge items (#1011). Paste needs at least one non-empty text (#396).
  if (mode === 'paste' && !articles.length) {
    showError('Paste mode needs at least one text — paste some content first.');
    return;
  }
  // Knowledge and Kontextsummary require at least one source item (#482/#654/#752/#1011).
  if (KNOWLEDGE_SOURCE_MODES.includes(mode) && !episodeIds.length) {
    showError('This mode needs a source — select at least one knowledge item first.');
    return;
  }
  // Book mode requires picking a chapter (issue #865).
  if (mode === 'book' && !bookChapterId) {
    showError('Book mode needs a chapter — select one first.');
    return;
  }
  // Words per AI call (issue #563 podcast-only, #574 all modes): empty input
  // = the mode's default chunking; persisted per mode like setupModel.
  {
    const batchInp = document.getElementById('setup-batch-size');
    const v = parseInt((batchInp && batchInp.value) || '', 10);
    if (v > 0) localStorage.setItem('setupBatch:' + mode, v);
    else localStorage.removeItem('setupBatch:' + mode);
  }
  _currentStoryMode = mode;
  _closeSetupModal();
  // Words-only mode (issue #547): no story to generate — start a quick words-only
  // session directly, reusing the same path as the ⚡ speed button. Handled before
  // the story-generation dispatch below so every entry point behaves consistently.
  if (mode === 'vocab') {
    quickMode = true;
    story = null;
    if (_setupIsDeckListRegen) {
      if (_deckListRegenCategory === 'unified') {
        // Parent-row ↺ targets a whole deck → words-only mixed (all-category) review.
        rootDeckId = _deckListRegenId;
        deckId = _deckListRegenId;
        _doStartReviewMixed(null, 2, null, null, 50, 'story', true);
      } else {
        // Mode-pill ↺ (#857) targets one category → words-only single-category
        // review, same path startReview() itself uses for its ⚡ quick mode.
        rootDeckId = null;
        deckId = _deckListRegenId;
        category = _deckListRegenCategory;
        _doStartReview(null, 2);
      }
    } else if (_setupIsMixed || rootDeckId) {
      _doStartReviewMixed(null, 2, null, null, 50, 'story', true);
    } else {
      _doStartReview(null, 2);
    }
    return;
  }
  if (_setupIsDeckListRegen) {
    _doRegenStoryForDeckList(_deckListRegenId, topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, articles, episodeIds, bookChapterId);
  } else if (_setupIsRegen) {
    _doRegenerateStory(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, articles, episodeIds, bookChapterId);
  } else if (_setupIsUnfinished) {
    _doStartReviewUnfinished(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, articles, episodeIds, bookChapterId);
  } else if (_setupIsMixed) {
    // noStory=false: confirmStorySetup always wants a fresh generation, unlike
    // the `?scope=` quick paths above that call this with noStory=true directly.
    // (Pre-#482 this call under-supplied args, so chapterIds silently landed in
    // the noStory slot — harmless for story/paste/news since chapterIds was null
    // there, but it would have broken kahneman+podcast in mixed review.)
    _doStartReviewMixed(topic, maxHsk, model, grammarFocus, grammarPct, mode, false, chapterIds, articles, episodeIds, bookChapterId);
  } else {
    _doStartReview(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, articles, episodeIds, bookChapterId);
  }
}

function cancelStorySetup() {
  _closeSetupModal();
  if (!_setupIsRegen && !_setupIsDeckListRegen) showView('decks');
}

function _closeSetupModal() {
  document.getElementById('setup-modal-overlay').style.display = 'none';
  document.getElementById('setup-modal').style.display        = 'none';
  document.getElementById('price-table-popup').style.display  = 'none';
}

// ── Story modal ───────────────────────────────────────────────────────────────
// Article section-header HTML shown once per article in the full-story modal
// (replaces the old per-sentence source line, issue #454). Same title/label
// logic as _newsSourceHtml, minus the trailing arrow.
function _articleHeaderHtml(s, escAttr) {
  const title = _newsflowLang === 'zh'
    ? (s.concept_zh || s.source_title || '')
    : (s.source_title || '');
  const label = [title, s.source_name || ''].filter(Boolean).join(' · ');
  if (!label) return '';
  const url = s.source_url || '';
  return `<div class="story-article-header"${url ? ` data-url="${escAttr(url)}"` : ''}>📰 ${escAttr(label)}</div>`;
}

function openStoryModal() {
  if (!story?.sentences?.length) return;
  const escAttr = s => String(s || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const currentPos = sentence?.position ?? -1;
  const parts = [];
  let prevUrl = null;
  for (const s of story.sentences) {
    const isCurrent = s.position === currentPos;
    const url = s.source_url || '';
    // Kontextsummary: source section header, inserted once whenever a new source
    // article starts (issue #454; replaces the old per-sentence source line).
    if (url && url !== prevUrl) {
      parts.push(_articleHeaderHtml(s, escAttr));
      prevUrl = url;
    }
    // Kontextsummary: context sentence(s) preceding this target — shown between the
    // target sentences (Chinese + German), clickable to the source (issue #452).
    const ctxZh = s.reasoning_zh || '';
    const ctxDe = s.context_de || '';
    if (ctxZh || ctxDe) {
      parts.push(`<div class="story-context${url ? ' clickable-sentence' : ''}"${url ? ` data-url="${escAttr(url)}"` : ''}>
        ${ctxZh ? `<div class="story-context-zh">${escAttr(ctxZh)}</div>` : ''}
        ${ctxDe ? `<div class="story-context-de">🇩🇪 ${escAttr(ctxDe)}</div>` : ''}
      </div>`);
    }
    const highlighted = s.sentence_zh.replace(
      s.word_zh,
      `<span class="story-target">${s.word_zh}</span>`
    );
    const conceptBadge = s.concept_zh
      ? `<div class="story-concept-badge" title="${s.concept_en || ''}">
           <span class="concept-name">${s.concept_zh}</span>
         </div>`
      : '';
    parts.push(`<div class="story-sentence${isCurrent ? ' story-sentence-current' : ''}" data-idx="${s.position}">
      <span class="story-num">${s.position + 1}</span>
      <div class="story-content">
        <div class="story-zh${url ? ' clickable-sentence' : ''}"${url ? ` data-url="${escAttr(url)}"` : ''}>${highlighted}</div>
        ${conceptBadge}
        ${s.sentence_fr ? `<div class="story-fr">🇫🇷 ${s.sentence_fr}</div>` : ''}
        ${s.sentence_de ? `<div class="story-de">🇩🇪 ${s.sentence_de}</div>` : ''}
      </div>
      <button class="story-play-btn" onclick="storyJumpTo(${s.position})" title="Play">▶</button>
    </div>`);
  }
  document.getElementById('story-modal-body').innerHTML = parts.join('');
  // Attach click-to-open handlers for elements carrying a source URL (avoids
  // inline-onclick URL-injection issues).
  document.querySelectorAll('#story-modal-body [data-url]').forEach(el => {
    el.onclick = (ev) => { ev.stopPropagation(); window.open(el.dataset.url, '_blank', 'noopener'); };
  });
  document.getElementById('story-modal-title').textContent = story.topic || 'Full story';
  if (_storyPlaying && _currentPlayIdx >= 0) updateStoryHighlight(_currentPlayIdx);
  document.getElementById('story-modal-overlay').style.display = 'block';
  document.getElementById('story-modal').style.display = 'flex';
  // Jump straight to the current sentence (issue #454).
  document.querySelector('#story-modal-body .story-sentence-current')?.scrollIntoView({ block: 'center' });
}

let _storyPlaying = false;
let _currentPlayIdx = -1;
let _storyStoppedAt = -1;

// ── iOS-friendly shared audio element (#606) ─────────────────────────────────
// iOS Safari only lets you play() an Audio element whose FIRST play() happened
// inside a user gesture. So we keep ONE element, unlock it on the first
// pointerdown with a silent clip, then reuse it for every playback. That way
// autoplay (listening front, reveal) and the onended-driven full-story chain —
// none of which run inside a gesture — are still allowed to play on iPhone.
const _SILENT_WAV = 'data:audio/wav;base64,UklGRnQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YVAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==';
let _sharedAudio = null;
let _playSeq = 0;   // bumped on every (re)start so stale onended/onerror handlers no-op

// iOS（Safari 16.4+）：解锁用的静音片段若以默认音频会话播放，会抢走音频焦点，
// 一打开应用 Spotify 等就被暂停。静音片段用 'ambient'（与其他音频混音、不打断），
// 真正播放前切回 'playback'。不支持 navigator.audioSession 的浏览器什么都不做。
function _setAudioSessionType(type) {
  try {
    const s = navigator.audioSession;
    if (s && s.type !== type) s.type = type;
  } catch (_) {}
}

function _getAudioEl() {
  if (!_sharedAudio) {
    _sharedAudio = new Audio();
    _sharedAudio.preload = 'auto';
    const origPlay = _sharedAudio.play.bind(_sharedAudio);
    _sharedAudio.play = function () {
      const silent = this.src === _SILENT_WAV;
      if (!silent) this.muted = false;
      _setAudioSessionType(silent ? 'ambient' : 'playback');
      return origPlay();
    };
  }
  return _sharedAudio;
}

// Stop whatever the shared element is doing and invalidate pending chain callbacks.
//
// #1082: this is the single choke point every other player on the page (the
// chunked #993/#1017 reader, full-story playback, review's sentence replay,
// and the read-along player's own _raStop) routes through before taking the
// element for themselves. Three of those four are short, one-off replays —
// losing their place is meaningless. The read-along player is the odd one
// out: it's long-running background listening (a 90-minute podcast, a book
// chapter), and Daniel flipping a review card or tapping a word must never
// make it vanish. So if IT was the one actually holding the element when
// something else came to take it, save exactly where it got to and mark it
// paused — never silently stopped — before the takeover proceeds. The mini
// player then reads back as "⏸ paused, tap ▶ to continue" instead of
// disappearing, and toggleReadalong's own preemption branch (see its
// comment) resumes from this exact position rather than the cue's start.
function _stopSharedPlayback() {
  if (_raPlayer.playing) {
    const a0 = _sharedAudio;
    if (a0) _raPlayer.lastMs = Math.max(0, Math.round((a0.currentTime || 0) * 1000));
    _raPlayer.playing = false;
    _raSaveProgress(false);
    _raUpdateBar();   // repaints the mini player (and, if visible, the detail bar) as paused
  }
  _playSeq++;
  const a = _sharedAudio;
  if (a) { a.onended = null; a.onerror = null; try { a.pause(); } catch (_) {} }
}

// Unlock the shared element on the first pointerdown by play()ing a silent clip
// inside the gesture; retries on each pointerdown until one succeeds.
function _unlockAudio() {
  const a = _getAudioEl();
  try {
    a.src = _SILENT_WAV;
    // #1396：静音（muted）播放在 iOS 上不抢音频焦点，但仍算在手势内 play() 过，解锁照样生效
    a.muted = true;
    const p = a.play();
    const done = () => {
      try { a.pause(); a.currentTime = 0; a.muted = false; } catch (_) {}
      document.removeEventListener('pointerdown', _unlockAudio, true);
    };
    if (p && p.then) p.then(done).catch(() => {});
    else done();
  } catch (_) {}
}
document.addEventListener('pointerdown', _unlockAudio, true);

function updateStoryHighlight(idx) {
  document.querySelectorAll('#story-modal-body .story-sentence').forEach(el => {
    const isPlaying = parseInt(el.dataset.idx) === idx;
    el.classList.toggle('story-sentence-playing', isPlaying);
    const playBtn = el.querySelector('.story-play-btn');
    if (playBtn) playBtn.textContent = isPlaying ? '⏸' : '▶';
    if (isPlaying) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  });
}

function _storyAudioUrl(idx) {
  // Multi-language stories carry the language per sentence (#1378)
  const s = story.sentences[idx];
  return `/api/tts-file?text=${encodeURIComponent(s.sentence_zh)}&lang=${s.lang || currentCardLang()}`;
}

function _playStoryAtIdx(idx) {
  if (!_storyPlaying || idx < 0 || idx >= story.sentences.length) {
    _storyPlaying = false;
    _currentPlayIdx = -1;
    updateStoryHighlight(-1);
    const btn = document.getElementById('story-play-all-btn');
    if (btn) btn.textContent = '▶ Play full story';
    return;
  }

  _currentPlayIdx = idx;
  updateStoryHighlight(idx);

  // Reuse the unlocked shared element so the onended-driven chain keeps playing
  // on iOS (a fresh Audio() would be rejected outside the user gesture). seq
  // guards against stale handlers firing after a jump/stop.
  const seq = ++_playSeq;
  const a = _getAudioEl();
  a.onended = () => { if (seq === _playSeq) _playStoryAtIdx(idx + 1); };
  a.onerror = () => { if (seq === _playSeq) _playStoryAtIdx(idx + 1); };
  a.src = _storyAudioUrl(idx);
  a.defaultPlaybackRate = _reviewTtsRate;   // 换 src 会触发 load，load 会把 playbackRate 重置成 defaultPlaybackRate
  a.playbackRate = _reviewTtsRate;
  a.play().catch(() => { if (seq === _playSeq) _playStoryAtIdx(idx + 1); });
}

async function _startPlayback(startIdx) {
  if (!story?.sentences?.length) return;
  _storyPlaying = true;
  const btn = document.getElementById('story-play-all-btn');

  btn.textContent = '⏳ Loading audio…';
  const storyDeckId = rootDeckId || deckId;
  try {
    await api('POST', `/api/preload-session/${storyDeckId}/${category}${_langQP('?')}`);
  } catch (_) {}

  if (!_storyPlaying) return;

  _storyStoppedAt = -1;
  if (btn) btn.textContent = '■ Stop';
  _playStoryAtIdx(startIdx);
}

async function toggleFullStory() {
  if (_storyPlaying) { stopFullStory(); return; }
  const startIdx = _storyStoppedAt >= 0 ? _storyStoppedAt : 0;
  await _startPlayback(startIdx);
}

function storyJumpTo(idx) {
  _stopSharedPlayback();
  if (!_storyPlaying) {
    _storyPlaying = true;
    const btn = document.getElementById('story-play-all-btn');
    if (btn) btn.textContent = '■ Stop';
  }
  _playStoryAtIdx(idx);
}

function storySkipNext() {
  if (!_storyPlaying || _currentPlayIdx < 0) return;
  const next = _currentPlayIdx + 1;
  if (next >= story.sentences.length) return;
  storyJumpTo(next);
}

function storySkipPrev() {
  if (!_storyPlaying || _currentPlayIdx < 0) return;
  storyJumpTo(Math.max(0, _currentPlayIdx - 1));
}

function storyRepeat() {
  if (_currentPlayIdx < 0) return;
  storyJumpTo(_currentPlayIdx);
}

function stopFullStory() {
  if (!_storyPlaying) return;
  _storyStoppedAt = _currentPlayIdx;
  _storyPlaying = false;
  _currentPlayIdx = -1;
  _stopSharedPlayback();
  updateStoryHighlight(-1);
  const btn = document.getElementById('story-play-all-btn');
  if (btn) btn.textContent = '▶ Continue';
}

function closeStoryModal() {
  stopFullStory();
  document.getElementById('story-modal-overlay').style.display = 'none';
  document.getElementById('story-modal').style.display = 'none';
}

// ── Edit card modal ───────────────────────────────────────────────────────────
let _editWordId   = null;   // word ID being edited
let _editFromWord = false;  // true when opened from word-detail view
let _editHasEtymology = false;  // #906: only then does saving touch entries.etymology
let _editFormTense = null;      // #1569: tense label of a form card being edited, else null

function _openEditModal(wordObj) {
  _editWordId = wordObj.word_id || wordObj.id;
  // #1569: field labels follow the entry's language; a form card's tense gets
  // its own field instead of sitting inside the headword.
  const editLang = _entryLang(wordObj);
  const parts = formCardParts(wordObj);
  _editFormTense = parts ? parts.tense : null;
  const wordInput = document.getElementById('edit-word-zh');
  wordInput.value = parts ? parts.word : (wordObj.word_zh || '');
  wordInput.lang = editLang;
  document.getElementById('edit-word-zh-title').textContent =
    editLang === 'zh' ? 'Hanzi' : ({ es: 'Spanish', fr: 'French' }[editLang] || 'Word');
  document.querySelectorAll('#edit-modal [data-zh-only]')
    .forEach(el => { el.style.display = editLang === 'zh' ? '' : 'none'; });
  document.getElementById('edit-definition-fr-label').style.display = editLang === 'fr' ? 'none' : '';
  const tenseSel = document.getElementById('edit-form-tense');
  tenseSel.replaceChildren();
  if (parts) {
    const opts = [...(wordObj.form_tense_options || [])];
    if (!opts.includes(parts.tense)) opts.unshift(parts.tense);
    for (const t of opts) tenseSel.add(new Option(t, t, false, t === parts.tense));
  }
  document.getElementById('edit-form-tense-label').style.display = parts ? '' : 'none';
  document.getElementById('edit-pinyin').value        = wordObj.pinyin        || '';
  document.getElementById('edit-definition').value    = wordObj.definition    || '';
  document.getElementById('edit-pos').value           = wordObj.pos           || '';
  document.getElementById('edit-traditional').value   = wordObj.traditional   || '';
  document.getElementById('edit-definition-zh').value = wordObj.definition_zh || '';
  document.getElementById('edit-definition-de').value = wordObj.definition_de || '';
  document.getElementById('edit-definition-fr').value = wordObj.definition_fr || '';
  document.getElementById('edit-notes').value         = wordObj.notes         || '';
  // Etymology is a Romance-only column (#906) — the field stays hidden for
  // Chinese entries so nobody types prose into a column nothing renders.
  //
  // The review card row (database/cards.py) does not select entries.etymology,
  // so during review the text comes from the wordDetails fetch. If neither
  // source carries the column, the field stays hidden and saveEditCard() omits
  // it entirely — saving an empty textarea would silently wipe the entry.
  const _etymSource = ('etymology' in wordObj) ? wordObj
    : (wordDetails?.id === (wordObj.word_id || wordObj.id) ? wordDetails : null);
  _editHasEtymology = !!_etymSource && _entryLang(wordObj) !== 'zh';
  document.getElementById('edit-etymology').value = _etymSource?.etymology || '';
  document.getElementById('edit-etymology-label').style.display = _editHasEtymology ? '' : 'none';
  // Show card action menu only when opened during active review
  const menuWrap = document.getElementById('edit-card-menu-wrap');
  menuWrap.style.display = _editFromWord ? 'none' : 'inline-block';
  if (!_editFromWord && card) {
    const isSuspended = card.state === 'suspended';
    document.getElementById('edit-suspend-btn').textContent = isSuspended ? 'Unsuspend' : 'Suspend';
  }
  document.getElementById('edit-card-menu').style.display = 'none';
  document.getElementById('edit-modal-overlay').style.display = 'block';
  document.getElementById('edit-modal').style.display         = 'flex';
}

function openEditCard() {
  _editFromWord = false;
  _openEditModal(card);
}

function closeEditCard() {
  document.getElementById('edit-modal-overlay').style.display = 'none';
  document.getElementById('edit-modal').style.display         = 'none';
  document.getElementById('edit-card-menu').style.display     = 'none';
}

function toggleEditCardMenu(e) {
  e.stopPropagation();
  const menu = document.getElementById('edit-card-menu');
  menu.style.display = menu.style.display === 'none' ? 'block' : 'none';
}

function toggleReviewCardMenu(e) {
  e.stopPropagation();
  const menu = document.getElementById('review-card-menu');
  menu.style.display = menu.style.display === 'none' ? 'block' : 'none';
}

async function reviewCardAction(action) {
  if (!card) return;
  document.getElementById('review-card-menu').style.display = 'none';
  const cardId = card.id;
  try {
    if (action === 'delete') {
      await api('DELETE', `/api/cards/${cardId}`);
    } else {
      await api('POST', `/api/cards/${cardId}/${action}`);
    }
    if (action === 'leech') showStateChangeAnim({ to: 'suspended' });
    let nextData;
    if (unfinishedMode) {
      nextData = await api('GET', `/api/today-unfinished?scope=${_unfinishedScope}${_langQP('&')}`);
    } else if (rootDeckId) {
      nextData = await api('GET', `/api/today-mixed/${rootDeckId}${_langQP('?')}`);
    } else {
      nextData = await api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`);
    }
    if (!nextData.card) {
      rootDeckId = null;
      unfinishedMode = false;
      showView('done');
      return;
    }
    if (unfinishedMode || rootDeckId) category = nextData.card.category;
    loadCard(nextData.card, nextData.counts);
  } catch (e) {
    showError(`Action failed: ${e.message}`);
  }
}

document.addEventListener('click', () => {
  const menu = document.getElementById('edit-card-menu');
  if (menu) menu.style.display = 'none';
  const rmenu = document.getElementById('review-card-menu');
  if (rmenu) rmenu.style.display = 'none';
});

async function editModalCardAction(action) {
  if (!card) return;
  const cardId = card.id;
  closeEditCard();
  try {
    if (action === 'delete') {
      await api('DELETE', `/api/cards/${cardId}`);
    } else {
      await api('POST', `/api/cards/${cardId}/${action}`);
    }
    // Advance to next card
    let nextData;
    if (unfinishedMode) {
      nextData = await api('GET', `/api/today-unfinished?scope=${_unfinishedScope}${_langQP('&')}`);
    } else if (rootDeckId) {
      nextData = await api('GET', `/api/today-mixed/${rootDeckId}${_langQP('?')}`);
    } else {
      nextData = await api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`);
    }
    if (!nextData.card) {
      rootDeckId = null;
      unfinishedMode = false;
      showView('done');
      return;
    }
    if (unfinishedMode || rootDeckId) category = nextData.card.category;
    loadCard(nextData.card, nextData.counts);
  } catch (e) {
    showError(`Action failed: ${e.message}`);
  }
}

async function saveEditCard() {
  // #1569: a form card's headword is stored as "lemma · Tense" — rejoin the two fields
  const wordVal = document.getElementById('edit-word-zh').value.trim();
  const body = {
    word_zh:       _editFormTense !== null
      ? `${wordVal} · ${document.getElementById('edit-form-tense').value}` : wordVal,
    pinyin:        document.getElementById('edit-pinyin').value.trim(),
    definition:    document.getElementById('edit-definition').value.trim(),
    pos:           document.getElementById('edit-pos').value.trim(),
    traditional:   document.getElementById('edit-traditional').value.trim(),
    definition_zh: document.getElementById('edit-definition-zh').value.trim(),
    definition_de: document.getElementById('edit-definition-de').value.trim(),
    definition_fr: document.getElementById('edit-definition-fr').value.trim(),
    notes:         document.getElementById('edit-notes').value.trim(),
  };
  if (_editHasEtymology) {
    body.etymology = document.getElementById('edit-etymology').value.trim();
  }
  try {
    const updated = await api('PUT', `/api/word/${_editWordId}`, body);
    closeEditCard();
    if (_editFromWord) {
      await openWordDetail(_editWordId);
    } else {
      // Refresh review card in place
      Object.assign(card, {
        word_zh: updated.word_zh, pinyin: updated.pinyin,
        definition: updated.definition, pos: updated.pos,
        traditional: updated.traditional, definition_zh: updated.definition_zh,
        definition_de: updated.definition_de,
        definition_fr: updated.definition_fr,
        notes: updated.notes,
        etymology: updated.etymology,
        form_lemma: updated.form_lemma, form_tense: updated.form_tense,
        form_tense_options: updated.form_tense_options,
      });
      _setHeadword(document.getElementById('word-zh'), document.getElementById('word-form-tag'),
        card, wordDetails?.id === card.word_id ? wordDetails.article : null);
      document.getElementById('word-pin').textContent = updated.pinyin  || '';
      document.getElementById('word-def').textContent = updated.definition ? `🇬🇧 ${updated.definition}` : '';
      const wordDefDeEl2 = document.getElementById('word-def-de');
      wordDefDeEl2.textContent = updated.definition_de ? `🇩🇪 ${updated.definition_de}` : '';
      wordDefDeEl2.style.display = updated.definition_de ? 'block' : 'none';
      const wordDefFrEl2 = document.getElementById('word-def-fr');
      wordDefFrEl2.textContent = updated.definition_fr ? `🇫🇷 ${updated.definition_fr}` : '';
      wordDefFrEl2.style.display = updated.definition_fr ? 'block' : 'none';
      const posEl = document.getElementById('word-pos');
      posEl.textContent   = updated.pos || '';
      posEl.style.display = updated.pos ? 'inline-block' : 'none';
      renderNotesSection();
      // updated is the full entry row, so the Etymology block (#906) picks the
      // edit up straight away instead of showing the pre-edit text.
      if (wordDetails?.id === updated.id) wordDetails = { ...wordDetails, ...updated };
      renderEtymologySection();
    }
  } catch (e) {
    showError('Save failed: ' + e.message);
  }
}

// ── AI Enrich (HSK badge click) ──────────────────────────────────────────────
async function enrichCard() {
  if (!card) return;
  const badge = document.getElementById('card-hsk-badge');
  badge.textContent = '…';
  badge.disabled = true;
  try {
    const updated = await api('POST', `/api/word/${card.word_id}/ai-enrich`);
    // Update in-memory card HSK level
    if (updated?.hsk_level) card.hsk_level = updated.hsk_level;
    badge.textContent = card.hsk_level ? `HSK ${card.hsk_level}` : 'HSK -';
    badge.classList.toggle('hsk-unknown', !card.hsk_level);
    // Refresh word detail if back is visible
    if (updated && document.getElementById('side-back').style.display !== 'none') {
      wordDetails = updated;
      renderVocabDetail();
      _callRenderWordAnalysis();
    }
  } catch (e) {
    badge.textContent = card.hsk_level ? `HSK ${card.hsk_level}` : 'HSK -';
    showError('AI enrich failed: ' + e.message);
  } finally {
    badge.disabled = false;
  }
}

// ── TTS ─────────────────────────────────────────────────────────────────────
let _listenCount = 0;

// 复习的语速和知识库/听读的语速是两个独立设置（#1121）：听一小时播客的
// 速度和逐句学新词的速度不是一回事，共用一个值会让两边互相打架。
// 走浏览器的 audio.playbackRate，不用 edge-tts 的 rate —— 后者会让同一段
// 文字按每个速度各存一份 mp3（缓存键是文本），改速度还要重新生成（#993）。
//
// 持久化方式与 Word bank 的 Tiles 滑块、听力提示滑块一致（☆/★ 模式）：
// 改动只影响当前这张卡，按 ☆ 才把它存成下一张卡的默认值。原因同那两处——
// 复习时随手调一下速度（比如这句话太快听不清）不该悄悄改变以后每张卡的行为。
//
// 默认值按语言分开存（#1700）：中文想听慢一点，西语正常速度。键是
// `reviewTtsRate:<lang>`，语言取当前卡片的（currentCardLang()）；无后缀的旧键
// 只作回退读取（旧设置成为各语言的起始值），不再写入——同 #1426 的听力提示。
let _reviewTtsRate = _reviewTtsRateDefault();

function _reviewRateLang() {
  try { return (typeof currentCardLang === 'function' && currentCardLang()) || 'zh'; }
  catch (_) { return 'zh'; }
}

function _reviewTtsRateDefault(lang = _reviewRateLang()) {
  const ok = v => Number.isFinite(v) && v >= RATE_MIN && v <= RATE_MAX;
  const own = parseFloat(localStorage.getItem(`reviewTtsRate:${lang}`));
  if (ok(own)) return own;
  const legacy = parseFloat(localStorage.getItem('reviewTtsRate'));
  return ok(legacy) ? legacy : 1;
}

function setReviewTtsRate(value) {
  const rate = parseFloat(value);
  if (!Number.isFinite(rate)) return;
  const clamped = Math.round(Math.min(RATE_MAX, Math.max(RATE_MIN, rate)) * 100) / 100;
  _reviewTtsRate = clamped;   // 只改内存，不写 localStorage —— 只对这张卡生效
  // 共享的 <audio> 元素可能正被听读播放器或分块朗读占着（它们各有各的
  // 速度设置），那时候绝不能顺手改掉它们的速度。
  if (_sharedAudio && !_raPlayer.playing && !_kTts.playing) {
    _sharedAudio.playbackRate = clamped;   // 正在播的这句立刻生效
  }
  _syncReviewRateUI();
}

function saveReviewTtsRateDefault() {
  try { localStorage.setItem(`reviewTtsRate:${_reviewRateLang()}`, String(_reviewTtsRate)); } catch (_) {}
  _syncReviewRateUI();
}

// 当前速度是否等于已存的默认值，决定 ☆/★。
function _updateReviewRateStar() {
  const btn = document.getElementById('review-rate-save-btn');
  if (!btn) return;
  const isSaved = _reviewTtsRate === _reviewTtsRateDefault();
  const lang = String(_reviewRateLang()).toUpperCase();
  btn.textContent = isSaved ? `★ Default (${lang})` : `☆ Save as default (${lang})`;
  btn.classList.toggle('saved', isSaved);
}

// 把药丸按钮、（打开着的）速度选择器和 ☆ 同步到 _reviewTtsRate。
function _syncReviewRateUI() {
  const pct = document.getElementById('review-rate-pct');
  if (pct) pct.textContent = `${_reviewTtsRate}×`;
  const btn = document.getElementById('review-rate-btn');
  if (btn) btn.classList.toggle('changed', _reviewTtsRate !== _reviewTtsRateDefault());
  _rrpPaint();
  _updateReviewRateStar();
}

// 快捷键的一步 = 滑块的一步（0.05）。走 setReviewTtsRate，所以 clamp、
// 星标、滑块位置、正在播的音频全都自动跟上。
const REVIEW_RATE_STEP = 0.05;
function nudgeReviewTtsRate(delta) {
  setReviewTtsRate(_reviewTtsRate + delta);
}

function onReviewRateSlider(value) { setReviewTtsRate(value); }

// ── 速度选择器（#1704）────────────────────────────────────────────────────
// 照搬 lernapp 播放器的 speedPicker()：横向刻度尺，用手指滑，按 0.05 吸附；
// 下面是圆形快捷键。改动立即生效（走 setReviewTtsRate），☆ 才存成该语言默认值。
const _RRP_PRESETS = [0.75, 0.9, 1, 1.25, 1.5];
const _RRP_TICK_PX = 22;
const _rrp = { el: null, ruler: null, track: null, programmatic: false, progT: 0 };

const _rrpSteps = () => Math.round((RATE_MAX - RATE_MIN) / REVIEW_RATE_STEP);
const _rrpFmt = v => String(Math.round(v * 100) / 100);

function _rrpBuild() {
  const el = document.createElement('div');
  el.id = 'review-rate-picker';
  el.className = 'rrp';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', 'Playback speed');
  let ticks = '';
  for (let i = 0; i <= _rrpSteps(); i++) {
    const v = RATE_MIN + i * REVIEW_RATE_STEP;
    const major = i % 10 === 0, mid = i % 2 === 0;
    ticks += `<span class="rrp-tick${major ? ' major' : mid ? ' mid' : ''}">${major ? `<span class="rrp-lbl">${_rrpFmt(v)}</span>` : ''}</span>`;
  }
  el.innerHTML = `
    <div class="rrp-value" aria-live="polite"></div>
    <div class="rrp-scale"><span class="rrp-pointer" aria-hidden="true"></span>
      <div class="rrp-ruler" tabindex="0" role="slider" aria-label="Playback speed"
           aria-valuemin="${RATE_MIN}" aria-valuemax="${RATE_MAX}"><div class="rrp-track">${ticks}</div></div>
    </div>
    <div class="rrp-presets">${_RRP_PRESETS.map(v =>
      `<button type="button" class="rrp-preset" data-v="${v}">${_rrpFmt(v)}</button>`).join('')}</div>
    <button type="button" class="rrp-save" id="review-rate-save-btn"></button>`;
  _rrp.el = el;
  _rrp.ruler = el.querySelector('.rrp-ruler');
  _rrp.track = el.querySelector('.rrp-track');
  const ruler = _rrp.ruler;
  ruler.addEventListener('scroll', () => {
    if (_rrp.programmatic) return;
    setReviewTtsRate(RATE_MIN + Math.round(ruler.scrollLeft / _RRP_TICK_PX) * REVIEW_RATE_STEP);
  }, { passive: true });
  ruler.addEventListener('scrollend', () => { _rrp.programmatic = false; });
  ruler.addEventListener('keydown', e => {
    const d = (e.key === 'ArrowRight' || e.key === 'ArrowUp') ? 1
      : (e.key === 'ArrowLeft' || e.key === 'ArrowDown') ? -1 : 0;
    if (!d) return;
    e.preventDefault(); e.stopPropagation();
    nudgeReviewTtsRate(d * REVIEW_RATE_STEP);
    _rrpScrollTo(_reviewTtsRate, false);
  });
  // Maus: ziehen wie mit dem Finger
  let drag = null;
  ruler.addEventListener('pointerdown', e => {
    if (e.pointerType !== 'mouse') return;
    drag = { x: e.clientX, left: ruler.scrollLeft };
    ruler.classList.add('drag');
    ruler.setPointerCapture(e.pointerId);
  });
  ruler.addEventListener('pointermove', e => { if (drag) ruler.scrollLeft = drag.left - (e.clientX - drag.x); });
  const endDrag = () => {
    if (!drag) return;
    drag = null;
    ruler.classList.remove('drag');
    _rrpScrollTo(_reviewTtsRate, true);
  };
  ruler.addEventListener('pointerup', endDrag);
  ruler.addEventListener('pointercancel', endDrag);
  el.querySelectorAll('.rrp-preset').forEach(b => b.addEventListener('click', () => {
    setReviewTtsRate(+b.dataset.v);
    _rrpScrollTo(_reviewTtsRate, true);
  }));
  el.querySelector('.rrp-save').addEventListener('click', saveReviewTtsRateDefault);
  el.addEventListener('click', e => e.stopPropagation());
  return el;
}

function _rrpScrollTo(v, smooth) {
  if (!_rrp.ruler) return;
  _rrp.programmatic = true;
  clearTimeout(_rrp.progT);
  _rrp.progT = setTimeout(() => { _rrp.programmatic = false; }, smooth ? 600 : 50);
  _rrp.ruler.scrollTo({ left: Math.round((v - RATE_MIN) / REVIEW_RATE_STEP) * _RRP_TICK_PX,
                        behavior: smooth ? 'smooth' : 'auto' });
}

// Zahl, aktueller Strich, aktiver Schnellknopf — ohne zu scrollen (der Finger
// liegt womöglich gerade auf der Skala).
function _rrpPaint() {
  const el = _rrp.el;
  if (!el || !el.isConnected) return;
  const v = _reviewTtsRate;
  el.querySelector('.rrp-value').textContent = `${_rrpFmt(v)}×`;
  _rrp.ruler.setAttribute('aria-valuenow', _rrpFmt(v));
  const idx = Math.round((v - RATE_MIN) / REVIEW_RATE_STEP);
  _rrp.track.querySelector('.rrp-tick.cur')?.classList.remove('cur');
  _rrp.track.children[idx]?.classList.add('cur');
  el.querySelectorAll('.rrp-preset').forEach(b =>
    b.classList.toggle('on', Math.abs(+b.dataset.v - v) < 1e-6));
}

function _rrpOutside(e) {
  if (_rrp.el?.contains(e.target) || e.target.closest?.('#review-rate-btn')) return;
  closeReviewRatePicker();
}
function _rrpKey(e) {
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeReviewRatePicker(); }
}

function openReviewRatePicker() {
  const btn = document.getElementById('review-rate-btn');
  if (!btn) return;
  const el = _rrp.el || _rrpBuild();
  document.body.appendChild(el);
  // Unter dem Knopf, aber im Bildschirm (auf dem Handy fast volle Breite).
  const r = btn.getBoundingClientRect();
  const w = Math.min(340, window.innerWidth - 16);
  el.style.width = `${w}px`;
  el.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.right - w))}px`;
  el.style.top = `${r.bottom + window.scrollY + 6}px`;
  btn.setAttribute('aria-expanded', 'true');
  _syncReviewRateUI();
  requestAnimationFrame(() => _rrpScrollTo(_reviewTtsRate, false));
  setTimeout(() => document.addEventListener('click', _rrpOutside, true), 0);
  document.addEventListener('keydown', _rrpKey, true);
}

function closeReviewRatePicker() {
  if (!_rrp.el?.isConnected) return;
  _rrp.el.remove();
  document.getElementById('review-rate-btn')?.setAttribute('aria-expanded', 'false');
  document.removeEventListener('click', _rrpOutside, true);
  document.removeEventListener('keydown', _rrpKey, true);
}

function toggleReviewRatePicker(e) {
  e?.stopPropagation();
  if (_rrp.el?.isConnected) closeReviewRatePicker(); else openReviewRatePicker();
}

function _updateListenCounters() {
  const label = _listenCount > 0 ? `×${_listenCount}` : '';
  const show  = _listenCount > 0;
  ['listen-counter-meta'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = label;
    el.style.display = show ? 'inline-block' : 'none';
  });
}

// 语速行和 🔊 按钮同进同出：能听才有必要选速度。
function _setReviewRateVisible(visible) {
  const row = document.getElementById('review-rate-row');
  if (row) row.style.display = visible ? 'flex' : 'none';
  if (!visible) closeReviewRatePicker();
  if (visible) _syncReviewRateUI();
}

// 把速度拉回已存的默认值，同 _initWordBankSlider() 的行为——当场调的值不跟到
// 下一张卡，只有按 ☆ 才会。**每张卡一次，不是每一面一次**：挂在 showFront()
// 上而不是 _setReviewRateVisible() 里，否则在正面调慢的速度会在翻面时被悄悄
// 重置。正面隐藏控件的类别（reading/creating）也要重置，不然速度会从上一张
// 卡漏过来。
function _resetReviewTtsRate() {
  _reviewTtsRate = _reviewTtsRateDefault();
  _syncReviewRateUI();
}

// TTS URL for `text` in `lang`.
function _ttsUrl(text, lang) {
  if (!text) return null;
  return `/api/tts-file?text=${encodeURIComponent(text)}&lang=${lang}`;
}

// TTS URL for the current card's sentence (falls back to the bare word).
function _sentenceAudioUrl() {
  return _ttsUrl(sentence?.sentence_zh || card?.word_zh,
                 (sentence?.sentence_zh && sentence.lang) || currentCardLang());
}

// Browser-side TTS prefetch (#554, #557, #606). /api/tts-file is immutable-cached,
// so fetch()ing a URL downloads the mp3 into the browser HTTP cache; a later
// play() of the same URL then starts with no network round trip. We use fetch()
// (not Audio.load()) because iOS Safari ignores `preload` and won't buffer media
// outside a user gesture, which left mobile playback slow. _warmed just dedups
// URLs already fetched (LRU-capped).
const _warmed = new Set();
const _WARM_MAX = 200;
function _warmAudio(url) {
  if (!url || _warmed.has(url)) return;
  _warmed.add(url);
  if (_warmed.size > _WARM_MAX) _warmed.delete(_warmed.values().next().value);
  fetch(url).then(r => { if (!r.ok) _warmed.delete(url); }).catch(() => _warmed.delete(url));
}

// Warm the current card's sentence audio.
function _prefetchSentenceAudio() {
  _warmAudio(_sentenceAudioUrl());
}

// Warm every sentence in the loaded story so later listening fronts / flips play
// instantly — prefetched in the background while the user reviews earlier cards.
function _prefetchStoryAudio(sentences) {
  if (!Array.isArray(sentences)) return;
  const lang = currentCardLang();
  for (const s of sentences) _warmAudio(_ttsUrl(s?.sentence_zh, s?.lang || lang));
}

// Clicking the front-side mascot replays the sentence (listening only).
function mascotClick() {
  if (category !== 'listening') return;
  playSentence();
}

function playSentence() {
  const url = _sentenceAudioUrl();
  if (!url) return;
  _listenCount++;
  _updateListenCounters();
  _stopSharedPlayback();
  // Play through the shared, gesture-unlocked element so autoplay (listening
  // front, reveal) works on iOS too — a fresh Audio() created outside a user
  // gesture is silently rejected on iPhone (#590 → #606). The URL is
  // immutable-cached, so setting .src replays instantly once the mp3 is cached.
  const a = _getAudioEl();
  a.src = url;
  a.defaultPlaybackRate = _reviewTtsRate;   // 换 src 会触发 load，load 会把 playbackRate 重置成 defaultPlaybackRate
  a.playbackRate = _reviewTtsRate;
  a.play().catch(() => {});
}

// ── Regenerate story ─────────────────────────────────────────────────────────
async function regenerateStory() {
  const count = story?.sentences?.length ?? 0;
  let learning = 0;
  try {
    if (deckId && category) {
      const todayCounts = await api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`);
      learning = todayCounts?.counts?.learning_future || 0;
    }
  } catch (_) {}
  try {
    await openStorySetup(count, { learningCount: learning });
  } catch (_) {
    showView('review');
  }
}

async function _doRegenerateStory(topic, maxHsk, model, grammarFocus, grammarPct, mode = 'story', chapterIds = null, articles = null, episodeIds = null, bookChapterId = null) {
  setLoading('Regenerating story…', true);
  setLoadingStep(10, null, 'Sending request to AI…');
  _startFakeProgress(10, 55, 45000);
  const storyDeckId = rootDeckId || deckId;
  const storyCategory = rootDeckId ? 'unified' : category;
  // Cancel ✕ / Continue in background on this screen too (#868): a regenerate
  // takes as long as a first generation and used to be an unbreakable wait.
  // isRegen routes both buttons back into the review session instead of the
  // deck list, and tells _continueStoryInBackground not to hand this run to the
  // `background=true` poller — this POST is the only thing that will deliver it.
  _bgLeaveRequested = false;
  _regenBgRequested = false;
  _regenCancelRequested = false;
  _bgActiveResume = { key: `${storyDeckId}/${storyCategory}`, storyDeckId, storyCategory, isRegen: true };
  _showLoadingBgButton();
  try {
    _startStoryProgressPoll(storyDeckId, storyCategory);
    let storyData;
    try {
      storyData = await api('POST', `/api/story/${storyDeckId}/${storyCategory}/regenerate` + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds, bookChapterId), { articles });
    } catch (e) {
      _stopFakeProgress(); _stopStoryProgressPoll();
      _clearRegenBgState();
      if (_regenBgRequested) { _hideRegenBgBanner(); showError('Regenerate failed: ' + e.message); return; }
      _showLoadingError('AI request failed', e.message);
      await new Promise(r => setTimeout(r, 2500));
      showError('Regenerate failed: ' + e.message);
      showView('review');
      return;
    }
    _stopFakeProgress(); _stopStoryProgressPoll();

    // Cancelled (#828/#868): nothing was written, so the old story stands, and
    // _cancelStoryGeneration already returned the user to their card. The local
    // flag covers the race where the server finished just before the flag
    // landed — the user asked to abandon this run either way.
    if ((storyData && storyData.cancelled) || _regenCancelRequested) { _clearRegenBgState(); return; }

    // Left in the background: the user is reviewing on the old story. Load the
    // new one into memory but do not touch what is on screen — turn the banner
    // into the offer to switch over.
    if (_regenBgRequested) {
      _clearRegenBgState();
      await _finishRegenInBackground(storyData, storyDeckId, storyCategory,
                                     topic, maxHsk, grammarFocus, grammarPct, mode);
      return;
    }

    _hideLoadingBgButton();
    _clearRegenBgState();
    setLoadingStep(65, null, 'Story received, processing…');
    story = await _resolveStory(storyData, storyDeckId, storyCategory, topic, maxHsk, grammarFocus, grammarPct, mode);
    sentence = story?.sentences?.find(s => s.word_ids?.includes(card.word_id)) || null;
    _updateStoryInfoRow();

    const sentenceCount = story?.sentences?.length ?? 0;
    setLoadingStep(70, 'Story ready!',
      sentenceCount > 0 ? `Generating audio — 0 / ${sentenceCount} sentences…` : 'Loading audio…');
    await _preloadWithProgress(storyDeckId, storyCategory, (done, total) => {
      const pct = 70 + Math.round((done / total) * 28);
      setLoadingStep(pct, null, `Generating audio — ${done} / ${total} sentences…`);
    });
    _showLoadingSuccess('Story regenerated!');
    await new Promise(r => setTimeout(r, 500));
    showView('review');
    showFront();
  } catch (e) {
    _stopFakeProgress(); _stopStoryProgressPoll();
    const wasBg = _regenBgRequested;
    _clearRegenBgState();
    if (wasBg) { _hideRegenBgBanner(); showError('Regenerate failed: ' + e.message); return; }
    _showLoadingError('Regenerate failed', e.message);
    await new Promise(r => setTimeout(r, 2500));
    showError('Regenerate failed: ' + e.message);
    showView('review');
  }
}

// Every exit from _doRegenerateStory runs this: a leaked _bgActiveResume makes
// the next Cancel click cancel the wrong run, and a stuck _regenBgRequested
// sends the following regenerate straight into the background path.
function _clearRegenBgState() {
  _bgActiveResume = null;
  _bgLeaveRequested = false;
  _regenBgRequested = false;
  _regenCancelRequested = false;
  _hideLoadingBgButton();
}

// The story finished while the user kept reviewing. Warm the audio cache, then
// offer the switch — swapping the sentence under a card being answered would
// change the question mid-answer.
async function _finishRegenInBackground(storyData, storyDeckId, storyCategory,
                                        topic, maxHsk, grammarFocus, grammarPct, mode) {
  const newStory = await _resolveStory(storyData, storyDeckId, storyCategory,
                                       topic, maxHsk, grammarFocus, grammarPct, mode);
  _preloadWithProgress(storyDeckId, storyCategory, () => {}).catch(() => {});
  const banner = document.getElementById('bg-story-banner');
  if (!banner) return;
  banner.classList.remove('bg-banner-progress');
  banner.textContent = '📖 Story regenerated — click to use it';
  banner.style.display = 'block';
  banner.onclick = () => {
    _hideRegenBgBanner();
    story = newStory;
    sentence = story?.sentences?.find(s => s.word_ids?.includes(card?.word_id)) || null;
    _updateStoryInfoRow();
    showView('review');
    showFront();
  };
}

async function regenerateStoryFromList(deckId, category = 'unified') {
  _adoptDeckLang(deckId);
  _deckListRegenId = deckId;
  _deckListRegenCategory = category;
  _setupIsDeckListRegen = true;
  _setupIsRegen = false;
  _setupIsMixed = false;
  _setupIsUnfinished = false;
  let sentenceCount = 0;
  try {
    const data = await api('GET', `/api/story/${deckId}/${category}/count${_langQP('?')}`);
    sentenceCount = data?.count ?? 0;
  } catch (_) {}
  const _countLabel = document.getElementById('setup-count-label');
  _countLabel.textContent =
    `This story will have ${sentenceCount} sentence${sentenceCount !== 1 ? 's' : ''}.`;
  // Remember this text so switching away from Words-only mode restores it (#547).
  _countLabel.dataset.storyText = _countLabel.textContent;
  const warn = document.getElementById('setup-learning-warning');
  warn.style.display = 'none';
  const tokenWarn = document.getElementById('setup-token-warning');
  if (tokenWarn) tokenWarn.style.display = 'none';
  document.getElementById('setup-topic').value = '';
  _renderSetupVoice();
  document.getElementById('setup-grammar').value = '';
  document.getElementById('setup-grammar-pct').value = 50;
  document.getElementById('setup-hsk-slider').value = 3;
  // Knowledge-item multi-select (issue #752) — reset on every fresh open, same
  // reasoning as openStorySetup above.
  _setupSelectedEpisodes.clear();
  _renderSetupSelectedEpisodes();
  updateHskLabel();
  // Sync the per-mode control visibility to the current dropdown value (e.g. hide
  // story-only controls when Words-only is selected, #547).
  updateSetupMode();
  document.getElementById('setup-modal-overlay').style.display = 'block';
  document.getElementById('setup-modal').style.display = 'flex';
  document.getElementById('setup-topic').focus();
}

// Regenerate a deck's story in the BACKGROUND: instead of a blocking full-screen
// loader, show a small persistent banner and let the user keep reviewing. When
// the new story is ready the banner turns into a clickable "open for review".
async function _doRegenStoryForDeckList(deckId, topic, maxHsk, model, grammarFocus, grammarPct, mode = 'story', chapterIds = null, articles = null, episodeIds = null, bookChapterId = null) {
  // Read (not a parameter): confirmStorySetup calls this positionally the same
  // way it's called for every other setup-modal path, and regenerateStoryFromList
  // already stashed the category here when the modal was opened (#857).
  const category = _deckListRegenCategory || 'unified';
  const deck = flatten(_cachedDecks || []).find(d => d.id === deckId);
  const deckName = deck ? deck.name : 'deck';
  const noStory = !!(deck && deck.no_story);
  const label = category === 'unified' ? deckName : `${deckName} (${category})`;

  const banner = document.getElementById('bg-story-banner');
  if (banner) {
    banner.classList.add('bg-banner-progress');
    banner.textContent = `⏳ Regenerating story for ${label} in the background — keep reviewing…`;
    banner.onclick = null;
    banner.style.display = 'block';
  }

  try {
    await api('POST', `/api/story/${deckId}/${category}/regenerate` + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds, bookChapterId), { articles });
    // Warm the audio cache in the background so review starts fast; don't block
    // the "ready" banner on it.
    _preloadWithProgress(deckId, category, () => {}).catch(() => {});
    if (banner) {
      banner.classList.remove('bg-banner-progress');
      banner.textContent = `📖 Story ready — ${label} · click to review`;
      banner.style.display = 'block';
      banner.onclick = () => {
        banner.style.display = 'none';
        banner.onclick = null;
        if (category === 'unified') {
          startReviewMixed(deckId, deckName, noStory);
        } else {
          startReview(deckId, category, deckName, noStory);
        }
      };
    }
  } catch (e) {
    if (banner) {
      banner.classList.remove('bg-banner-progress');
      banner.onclick = null;
      banner.style.display = 'none';
    }
    showError('Regenerate failed: ' + e.message);
  }
}
