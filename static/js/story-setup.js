function _advancedStorySetup() {
  return !window.BBM_ACCOUNT || !!window.BBM_ACCOUNT.is_admin;
}

function _setupHelp(control, name, explanation) {
  const label = control.closest('label');
  if (label.querySelector('.setup-info')) return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'setup-info';
  button.textContent = 'ⓘ';
  button.setAttribute('aria-label', uiText('About') + ' ' + uiText(name));
  button.setAttribute('aria-expanded', 'false');
  const help = document.createElement('span');
  help.className = 'setup-help';
  help.hidden = true;
  help.textContent = explanation;
  button.onclick = event => {
    event.preventDefault();
    help.hidden = !help.hidden;
    button.setAttribute('aria-expanded', String(!help.hidden));
  };
  label.classList.add('setup-explained');
  const heading = label.querySelector('#setup-hsk-label-text') || label.firstChild;
  heading.after(button, help);
}

function _setupCount(sentenceCount) {
  const label = document.getElementById('setup-count-label');
  label.textContent = sentenceCount == null ? uiText('Sentence estimate unavailable.')
    : (typeof uiLanguage === 'function' && uiLanguage() === 'de'
      ? `Geschätzte Länge: ${sentenceCount} ${sentenceCount === 1 ? 'Satz' : 'Sätze'}.`
      : `Estimated length: ${sentenceCount} sentence${sentenceCount !== 1 ? 's' : ''}.`);
  label.dataset.storyText = label.textContent;
}

async function _regenCount(id, cat) {
  try {
    const data = await api('GET', `/api/story/${id}/${cat}/count${_langQP('?')}`);
    return data?.count ?? null;
  } catch (error) {
    console.warn('Story count unavailable', error);
    return null;
  }
}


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
    histNote.textContent = uiText('Saved sentences may not include all current words');
    histNote.style.display = '';
  } else {
    histBtn.disabled = true;
    histBtn.style.opacity = '0.4';
    histNote.style.display = 'none';
  }
  const sel = document.getElementById('story-error-model');
  sel.closest('label').style.display = _advancedStorySetup() ? '' : 'none';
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
  const model = _advancedStorySetup() ? document.getElementById('story-error-model').value : null;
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
  setLoading(uiText('Generating your story…'), true);
  setLoadingStep(10, null, uiText('Sending request to AI…'));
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
  _setupCount(sentenceCount);
  const warn = document.getElementById('setup-learning-warning');
  if (learningCount > 0) {
    warn.textContent = (typeof uiLanguage === 'function' && uiLanguage() === 'de'
      ? `Noch ${learningCount} ${learningCount === 1 ? 'Karte' : 'Karten'} in der Warteschlange „Nochmal“. Wenn du jetzt eine Geschichte erstellst, kann die Reihenfolge von der Wiederholung abweichen.`
      : `${learningCount} card${learningCount !== 1 ? 's' : ''} still in the Again queue. Generating now may cause a mismatch between story order and review order.`);
    warn.style.display = 'block';
  } else {
    warn.style.display = 'none';
  }
  document.getElementById('setup-topic').value = '';
  _renderSetupVoice();
  document.getElementById('setup-grammar').value = '';
  document.getElementById('setup-grammar-pct').value = 50;
  // In-session regenerate: prefill mode + HSK from the active story's gen_params
  // so a quick regenerate keeps paste / kahneman / … instead of silently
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
  // (kahneman/paste) don't exist for fr/es — a fr deck must not inherit
  // 'kahneman' from the zh tab. gen_params still wins for regenerate.
  // A stored/old mode that was removed (#1748: knowledge, contextsummary,
  // podcast) falls back to the default mode.
  const _storedMode = localStorage.getItem('setupMode:' + _setupLang);
  _modeSel.value = _validSetupMode(_prefillGp?.mode) || _validSetupMode(_storedMode) || 'story';
  if (_modeSel.selectedIndex < 0) _modeSel.value = 'story'; // unknown/stale mode
  updateHskLabel();
  _applySetupLangRestrictions();
  updateSetupMode();
  document.getElementById('price-table-popup').style.display = 'none';
  document.getElementById('setup-modal-overlay').style.display = 'block';
  document.getElementById('setup-modal').style.display        = 'flex';
  if (_advancedStorySetup()) autoFocus(document.getElementById('setup-topic'));
  return new Promise(resolve => { _setupResolve = resolve; });
}

// Story modes that were removed (#1748). A stored value naming one of them
// (localStorage setupMode:<lang>, unfinishedStoryMode, an old story's
// gen_params) must never select anything.
const _REMOVED_STORY_MODES = ['knowledge', 'contextsummary', 'podcast'];
function _validSetupMode(mode) {
  if (!mode || _REMOVED_STORY_MODES.includes(mode)) return '';
  return mode;
}

// Story setup modal: kahneman/paste and grammar-focus are
// Chinese-only server features (backend rejects those modes, and grammar
// patterns like 把字句 don't apply to French) — hide them for non-zh decks.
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
  if (!_advancedStorySetup()) {
    for (const opt of [...modeSelect.options]) {
      if (!['story', 'vocab'].includes(opt.value)) opt.remove();
      else opt.textContent = opt.value === 'story' ? uiText('Story') : uiText('Words only');
    }
    if (!modeSelect.value) modeSelect.value = 'story';
  }
  _setupHelp(modeSelect, 'content mode', uiText('Story puts your words in context. Words only starts review without generating sentences.'));
  _setupHelp(document.getElementById('setup-topic'), 'topic', uiText('Choose what the story is about, or leave this blank for a surprise.'));
  _setupHelp(document.getElementById('setup-hsk-slider'), 'difficulty', uiText('Sets the level of the surrounding vocabulary. Your review words stay the same.'));
  _setupHelp(document.getElementById('setup-grammar'), 'grammar', uiText('Enter a pattern to practise. The percentage is the share of sentences that should use it. Leave the pattern blank for no preference.'));
  // Difficulty slider label follows the deck's level system (#596)
  const hskLabelText = document.getElementById('setup-hsk-label-text');
  if (hskLabelText) hskLabelText.textContent = !_advancedStorySetup() ? uiText('Difficulty') : lang === 'zh'
    ? uiText('Max HSK level for background vocabulary')
    : lang === 'multi'
      ? uiText('Max level for background vocabulary (HSK · CEFR)')
      : uiText('Max CEFR level for background vocabulary');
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
  pasteSection.style.display = 'none';
  const advanced = _advancedStorySetup();
  if (advanced) _autoSwitchModelForMode(mode);

  // Words-only mode (issue #547): no story is generated, so the story-only
  // controls (model, HSK-background level, grammar focus) don't apply — hide them.
  // Non-vocab modes restore Model/HSK unconditionally; grammar follows the deck's
  // language (Chinese-only, same rule as _applySetupLangRestrictions).
  const isVocab = mode === 'vocab';
  const wordsButton = document.getElementById('setup-words-btn');
  if (wordsButton) wordsButton.style.display = isVocab || !advanced ? 'none' : '';
  const modelLabel = document.getElementById('setup-model-label');
  const hskLabel = document.getElementById('setup-hsk-label');
  const grammarLabel = document.getElementById('setup-grammar-label');
  if (modelLabel) modelLabel.style.display = isVocab || !advanced ? 'none' : '';
  if (hskLabel) hskLabel.style.display = isVocab ? 'none' : '';
  // Words per AI call (issue #574): per-mode persisted value, hidden in
  // words-only mode (nothing is generated there).
  const batchLabel = document.getElementById('setup-batch-label');
  const batchInp = document.getElementById('setup-batch-size');
  if (batchLabel) batchLabel.style.display = isVocab || !advanced ? 'none' : '';
  if (batchInp) batchInp.value = _savedBatchSize(mode) || '';
  // Prompt template editor (issue #581): only modes with an editable template,
  // zh decks only (fr uses the built-in language-neutral prompt path).
  const editPromptBtn = document.getElementById('setup-edit-prompt-btn');
  if (editPromptBtn) {
    const editable = advanced && ['story', 'qa', 'expository'].includes(mode)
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
    topicLabel.childNodes[0].textContent = uiText('Question') + ' ';
    topicInput.placeholder = uiText('e.g. How was life in ancient China?');
    btn.textContent = uiText('Generate answer');
    topicLabel.style.display = '';
    kahnemanSection.style.display = 'none';
  } else if (mode === 'expository') {
    topicLabel.childNodes[0].textContent = uiText('Topic') + ' ';
    topicInput.placeholder = uiText('e.g. The Second World War');
    btn.textContent = uiText('Generate text');
    topicLabel.style.display = '';
    kahnemanSection.style.display = 'none';
  } else if (mode === 'kahneman') {
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'block';
    btn.textContent = uiText('Generate Kahneman');
    _loadKahnemanChapters();
  } else if (mode === 'paste') {
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'none';
    pasteSection.style.display = 'block';
    btn.textContent = uiText('Generate summary');
    if (!document.getElementById('setup-paste-blocks').children.length) addPasteBlock();
  } else if (mode === 'vocab') {
    topicLabel.style.display = 'none';
    kahnemanSection.style.display = 'none';
    btn.textContent = uiText('Start (words only)');
    if (countLabel) countLabel.textContent = uiText('Review the due words directly — no story is generated.');
  } else {
    topicLabel.childNodes[0].textContent = uiText('Topic') + ' ';
    topicInput.placeholder = uiText('e.g. a day at a coffee shop');
    btn.textContent = uiText('Generate story');
    topicLabel.style.display = '';
    kahnemanSection.style.display = 'none';
  }
}

// Dropdown value meaning "let the server pick the model" — mirrors
// routes/story.SERVER_MODEL_SENTINEL. Not a model: the backend maps it to
// BRIEFING_MODEL and it is deliberately absent from ALLOWED_MODELS.
const SERVER_MODEL_VALUE = 'briefing-server';

// ── Modes that default to the server-resolved model ─────────────────────────
// paste (#910) shares the server-side briefing pipeline. It does not lock the
// dropdown; it merely *defaults* to the server placeholder, the only
// configuration this pipeline is verified on.

// Per-mode remembered model (issue #561): first use follows ai.DEFAULT_MODEL;
// later visits keep the user's explicit selection.
// paste defaults to the server placeholder itself.
const MODE_MODEL_DEFAULTS = {
  story: 'gpt-6-luna',
  kahneman: 'gpt-6-luna',
  paste: SERVER_MODEL_VALUE,
};
// The previous default was also saved as a per-mode choice. Migrate it once
// so existing browsers receive the new default, while later manual picks stay.
if (!localStorage.getItem('gpt6LunaDefaultApplied')) {
  for (const mode of ['story', 'kahneman']) {
    if (localStorage.getItem('setupModel:' + mode) === 'deepseek-v4-flash')
      localStorage.setItem('setupModel:' + mode, 'gpt-6-luna');
  }
  if (localStorage.getItem('knowledgeChatModel') === 'deepseek-v4-flash')
    localStorage.setItem('knowledgeChatModel', 'gpt-6-luna');
  localStorage.setItem('gpt6LunaDefaultApplied', '1');
}
let _modelSelMode = 'story';   // mode the model dropdown's current value belongs to

// Modes whose dropdown carries the "let the server decide" option.
const SERVER_MODEL_MODES = ['paste'];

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
  // paste may persist the server placeholder: for it it is a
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
      <input class="edit-input paste-block-title" type="text" placeholder="${uiText("Title (optional)")}" style="flex:1;min-width:0;box-sizing:border-box">
      <input class="edit-input paste-block-url" type="url" placeholder="URL (optional)" style="flex:1;min-width:0;box-sizing:border-box">
      <button class="edit-cancel-btn" style="padding:4px 10px;font-size:12px;flex-shrink:0" onclick="document.getElementById('${id}').remove()">✕</button>
    </div>
    <textarea class="edit-input paste-block-text" rows="5" placeholder="${uiText("Paste content here…")}" style="display:block;width:100%;box-sizing:border-box;resize:vertical"></textarea>`;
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
// Historical knowledge-mode stories (#931) keep their reasoning in the 💡
// popup; the title is picked from this rather than from another boolean.
let _currentReasoningIsKnowledge = false;

// Episode id encoded in a sentence's source_url, or null.
//
// Old stories made from the (removed, #1748) knowledge base carry an in-app
// link as source_url ("/#podcast-12" or "/#knowledge-12"). Those targets no
// longer exist: the link is only used to recognise such sentences and must
// never be rendered as a click target (see _externalSourceUrl). Returns null
// for kahneman, old book-mode stories and any external URL.
function _episodeIdFromSourceUrl(url) {
  const m = /^\/#(?:podcast|knowledge)-(\d+)$/.exec(url || '');
  return m ? parseInt(m[1], 10) : null;
}

// In-app link of an old book-mode story ("/#book-3-chapter-2"). The e-book
// reader is gone (#1748, D13), so the link is never a click target.
function _isRemovedBookLink(url) {
  return /^\/#book-\d+-chapter-\d+$/.test(url || '');
}

// source_url without links into removed screens: '' for the in-app hash links
// above, the URL itself otherwise. Everything that makes a sentence's source a
// click target goes through this, so old stories degrade to plain text.
function _externalSourceUrl(url) {
  return (_episodeIdFromSourceUrl(url) !== null || _isRemovedBookLink(url)) ? '' : (url || '');
}

// Whether this sentence's explanation belongs in the 💡 popup (old knowledge
// mode, #931) instead of an inline context block above the sentence.
//
// Old Kontextsummary stories (#1011) carry the same in-app source_url but are
// the inline-context mode, so the split is mode-based as well as URL-based.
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
  const inner = `${_escHtml(label)} ${uiIcon('external', 12)}`;
  // Links into removed screens (old knowledge/podcast/book stories) stay plain text.
  if (s.source_url && _externalSourceUrl(s.source_url)) {
    const href = _escHtml(s.source_url).replace(/"/g, '&quot;');
    return `<a class="news-source-line" href="${href}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${inner}</a>`;
  }
  return `<span class="news-source-line">${_escHtml(label)}</span>`;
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
// (localStorage, default on); switch under Settings → Spanish / French (one switch).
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
  const url = _externalSourceUrl(sentence?.source_url);
  // Old knowledge-mode stories (#931): the reasoning lives in the 💡 popup, not
  // printed above the sentence. On the front it was worse than clutter —
  // reasoning_zh starts with the very fact the sentence retells, so a reading
  // card showed the answer before it was flipped. Kontextsummary keeps its
  // context (#452).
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
  const url = _externalSourceUrl(s?.source_url);
  // Old knowledge-mode stories (#931): the reasoning is in the 💡 popup, so the
  // inline context block is NOT rendered here. Old Kontextsummary stories keep
  // their inline context (#452/#454/#464). The source title of both is plain
  // text now (the in-app item pages were removed, #1748).
  const hidesCtx = _hidesInlineContext(s);
  // Title · publisher above the context (issue #454).
  let html = srcHtml;
  if (ctx && !hidesCtx) html += `<div class="news-back-context${url ? ' clickable-sentence' : ''}">${_escHtml(ctx)}</div>`;
  el.innerHTML = html;
  el.style.display = 'block';
  if (ctx && url && !hidesCtx) {
    const c = el.querySelector('.news-back-context');
    if (c) c.onclick = () => window.open(url, '_blank', 'noopener');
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
      ? '为什么选这句?'
      : _currentReasoningIsNews
        ? (_currentStoryMode === 'paste' ? '内容背景' : '新闻背景')
        : '为什么这句体现本章偏误?';
  document.getElementById('reasoning-body').textContent = _currentReasoning;
  const linkEl = document.getElementById('reasoning-source-link');
  if (_currentSourceUrl) {
    linkEl.href = _currentSourceUrl;
    linkEl.style.display = '';
  } else {
    linkEl.style.display = 'none';
  }
  document.getElementById('reasoning-overlay').style.display = '';
  document.getElementById('reasoning-modal').style.display = '';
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
      loading.textContent = uiText('No chapters found.');
      return;
    }
    _kahnemanChapters = data.chapters;
    loading.style.display = 'none';
    container.style.display = 'block';
    _renderKahnemanChapters();
  } catch (e) {
    loading.textContent = uiText('Failed to load chapters.');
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

// Words per AI call (issue #574): persisted per mode like setupModel. null =
// the mode's default chunking. Read by _storyParams for every generation URL.
function _savedBatchSize(mode) {
  if (!_advancedStorySetup()) return null;
  return parseInt(localStorage.getItem('setupBatch:' + mode), 10) || null;
}

function _getSelectedChapterIds() {
  return Array.from(document.querySelectorAll('.kahneman-chapter-cb:checked'))
    .map(cb => parseInt(cb.value));
}

// The shortcut leaves the saved story mode and model untouched.
function startSetupWordsOnly() {
  _closeSetupModal();
  _currentStoryMode = 'vocab';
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
      // review, same path startReview() uses for quick mode.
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
}

function confirmStorySetup() {
  const topic       = document.getElementById('setup-topic').value.trim() || null;
  const maxHsk      = parseInt(document.getElementById('setup-hsk-slider').value, 10);
  const model       = _advancedStorySetup() ? document.getElementById('setup-model').value : null;
  const grammarFocus = document.getElementById('setup-grammar').value.trim() || null;
  const grammarPct  = parseInt(document.getElementById('setup-grammar-pct').value, 10) || 75;
  const mode        = document.getElementById('setup-mode').value;
  // Remember this mode's model choice (issue #561). The server placeholder is
  // a real selection for paste — "let the server decide" is what that mode
  // defaults to and the user may deliberately keep it (#910); for every other
  // mode it is not a model and must not be persisted.
  if (model && (model !== SERVER_MODEL_VALUE || SERVER_MODEL_MODES.includes(mode)))
    localStorage.setItem('setupModel:' + mode, model);
  // Remember the mode itself, per language (#972) — see openStorySetup().
  localStorage.setItem('setupMode:' + setupLang(), mode);
  const chapterIds  = mode === 'kahneman' ? _getSelectedChapterIds() : null;
  const articles    = mode === 'paste' ? _collectPastedContents() : null;
  // No story mode takes knowledge-base items any more (#1748); the episodeIds
  // slot is kept in the call chain below only so the signatures stay stable.
  const episodeIds  = null;
  // Kahneman (#980) gets a button per chapter on the loading screen. Seeded here
  // so they appear the instant the loading screen does; the server then reports
  // the chapters it actually used through /api/story-progress (authoritative —
  // an empty selection means "random 5", which only the server knows).
  _storyLoadingSources = mode === 'kahneman'
    ? (chapterIds || []).map(n => {
        const ch = _kahnemanChapters?.find(c => c.number === n);
        return { id: n, kind: 'kahneman', title: `第${n}章 ${ch?.title_zh || ''}`.trim() };
      })
    : [];
  // Paste needs at least one non-empty text (#396).
  if (mode === 'paste' && !articles.length) {
    showError(uiText('Paste mode needs at least one text — paste some content first.'));
    return;
  }
  // Words per AI call (issue #563 podcast-only, #574 all modes): empty input
  // = the mode's default chunking; persisted per mode like setupModel.
  if (_advancedStorySetup()) {
    const batchInp = document.getElementById('setup-batch-size');
    const v = parseInt((batchInp && batchInp.value) || '', 10);
    if (v > 0) localStorage.setItem('setupBatch:' + mode, v);
    else localStorage.removeItem('setupBatch:' + mode);
  }
  _currentStoryMode = mode;
  if (mode === 'vocab') return startSetupWordsOnly();
  _closeSetupModal();
  if (_setupIsDeckListRegen) {
    _doRegenStoryForDeckList(_deckListRegenId, topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, articles, episodeIds);
  } else if (_setupIsRegen) {
    _doRegenerateStory(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, articles, episodeIds);
  } else if (_setupIsUnfinished) {
    _doStartReviewUnfinished(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, articles, episodeIds);
  } else if (_setupIsMixed) {
    // noStory=false: confirmStorySetup always wants a fresh generation, unlike
    // the `?scope=` quick paths above that call this with noStory=true directly.
    // (Pre-#482 this call under-supplied args, so chapterIds silently landed in
    // the noStory slot — harmless for story/paste/news since chapterIds was null
    // there, but it would have broken kahneman+podcast in mixed review.)
    _doStartReviewMixed(topic, maxHsk, model, grammarFocus, grammarPct, mode, false, chapterIds, articles, episodeIds);
  } else {
    _doStartReview(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, articles, episodeIds);
  }
}

function cancelStorySetup() {
  _closeSetupModal();
  if (!_setupIsRegen && !_setupIsDeckListRegen) showView('decks');
}

function _closeSetupModal() {
  document.getElementById('setup-modal-overlay').style.display = 'none';
  document.getElementById('setup-modal').style.display        = 'none';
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
  const url = _externalSourceUrl(s.source_url);
  return `<div class="story-article-header"${url ? ` data-url="${escAttr(url)}"` : ''}>${escAttr(label)}</div>`;
}

function openStoryModal() {
  if (!story?.sentences?.length) return;
  const escAttr = s => String(s || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const currentPos = sentence?.position ?? -1;
  const parts = [];
  let prevUrl = null;
  for (const s of story.sentences) {
    const isCurrent = s.position === currentPos;
    // Links into removed in-app pages (#1748) are not click targets: `url` is ''
    // for them, `rawUrl` still groups the sentences of one source.
    const rawUrl = s.source_url || '';
    const url = _externalSourceUrl(rawUrl);
    // Kontextsummary: source section header, inserted once whenever a new source
    // article starts (issue #454; replaces the old per-sentence source line).
    if (rawUrl && rawUrl !== prevUrl) {
      parts.push(_articleHeaderHtml(s, escAttr));
      prevUrl = rawUrl;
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
      <button class="story-play-btn" onclick="storyJumpTo(${s.position})" title="${uiText("Play")}">${uiIcon('play', 14)}</button>
    </div>`);
  }
  document.getElementById('story-modal-body').innerHTML = parts.join('');
  document.querySelectorAll('#story-modal-body .story-zh').forEach((node, i) =>
    enableSentenceLookup(node, story.sentences[i].lang || story.lang || currentCardLang()));
  // Attach click-to-open handlers for elements carrying a source URL (avoids
  // inline-onclick URL-injection issues).
  document.querySelectorAll('#story-modal-body [data-url]').forEach(el => {
    el.onclick = (ev) => { if (ev.target.closest('.gloss-word')) return; ev.stopPropagation(); window.open(el.dataset.url, '_blank', 'noopener'); };
  });
  document.getElementById('story-modal-title').textContent = story.topic || uiText('Full story');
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
// #1082: this is the single choke point every player on the page (full-story
// playback, review's sentence replay, tappable-word playback) routes through
// before taking the element for themselves.
function _stopSharedPlayback() {
  _playSeq++;
  const a = _sharedAudio;
  if (a) { a.onended = null; a.onerror = null; a.onplaying = null; try { a.pause(); } catch (_) {} }
  _setAudioLoading(false);
}

// Unlock the shared element on the first pointerdown by play()ing a silent clip
// inside the gesture; retries on each pointerdown until one succeeds.
function _unlockAudio() {
  const a = _getAudioEl();
  // Never replace a sentence that is playing or loading: the next tap tries again.
  if (_audioLoadingUrl || (!a.paused && a.src !== _SILENT_WAV)) return;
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
    if (playBtn) playBtn.innerHTML = uiIcon(isPlaying ? 'pause' : 'play', 14);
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
    if (btn) btn.innerHTML = `${uiIcon('play', 14)} Play full story`;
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

  holdWidth(btn);
  btn.textContent = uiText('Loading audio…');
  const storyDeckId = rootDeckId || deckId;
  try {
    await api('POST', `/api/preload-session/${storyDeckId}/${category}${_langQP('?')}`);
  } catch (_) {}

  await audioAwake.ready();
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
  if (btn) btn.innerHTML = `${uiIcon('play', 14)} Continue`;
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
    editLang === 'zh' ? 'Hanzi' : ({ es: uiText('Spanish'), fr: uiText('French'), en: uiText('English') }[editLang] || uiText('Word'));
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
    document.getElementById('edit-suspend-btn').textContent = isSuspended ? uiText('Unsuspend') : uiText('Suspend');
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
  const opening = menu.style.display === 'none';
  // #1804: "New sentence" only makes sense on the front (before the flip).
  const ns = document.getElementById('new-sentence-btn');
  if (opening && ns) ns.style.display = document.getElementById('side-back')?.style.display === 'flex' ? 'none' : '';
  menu.style.display = opening ? 'block' : 'none';
}

// ⋯ → Deck options (#1912): the scheduling options of the leaf deck the card
// is in ("Kouyu · Listening"), not of its parent, which has no scheduling
// fields, and not of the session's deck (they differ in an All session).
async function openCardDeckOptions() {
  if (!card) return;
  await openOptions(card.deck_id, card.category);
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
    showError(`${uiText('Action failed:')} ${e.message}`);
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
    showError(`${uiText('Action failed:')} ${e.message}`);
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
    showError(uiText('Save failed:') + ' ' + e.message);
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
    showError(uiText('AI enrich failed:') + ' ' + e.message);
  } finally {
    badge.disabled = false;
  }
}

// ── TTS ─────────────────────────────────────────────────────────────────────
let _listenCount = 0;

// 复习的语速（逐句学新词）。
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
  if (_sharedAudio) {
    _sharedAudio.playbackRate = clamped;   // 正在播的这句立刻生效
  }
  _syncReviewRateUI();
}

function saveReviewTtsRateDefault() {
  try { localStorage.setItem(`reviewTtsRate:${_reviewRateLang()}`, String(_reviewTtsRate)); } catch (_) {}
  _syncReviewRateUI();
}

// 当前速度是否等于已存的默认值，决定按钮文字和颜色（图钉，#1811）。
function _updateReviewRateStar() {
  const btn = document.getElementById('review-rate-save-btn');
  if (!btn) return;
  const isSaved = _reviewTtsRate === _reviewTtsRateDefault();
  const lang = String(_reviewRateLang()).toUpperCase();
  btn.innerHTML = `${uiIcon(isSaved ? 'pin-fill' : 'pin', 14)} ${isSaved ? uiText('Default') : uiText('Save as default')} (${lang})`;
  btn.classList.toggle('saved', isSaved);
}

// 把药丸按钮、（打开着的）速度选择器和 ☆ 同步到 _reviewTtsRate。
function _syncReviewRateUI() {
  const slider = document.getElementById('dock-rate-slider');
  if (slider) {
    slider.value = _reviewTtsRate;
    document.getElementById('dock-rate-value').textContent = `${_reviewTtsRate}×`;
    const pin = document.getElementById('dock-rate-pin');
    const saved = _reviewTtsRate === _reviewTtsRateDefault();
    const label = saved ? uiText('Default') : uiText('Save as default');
    pin.title = `${label} (${_reviewRateLang().toUpperCase()})`;
    pin.setAttribute('aria-label', pin.title);
    pin.classList.toggle('saved', saved);
    pin.innerHTML = uiIcon(saved ? 'pin-fill' : 'pin', 18);
  }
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
  el.setAttribute('aria-label', uiText('Playback speed'));
  let ticks = '';
  for (let i = 0; i <= _rrpSteps(); i++) {
    const v = RATE_MIN + i * REVIEW_RATE_STEP;
    const major = i % 10 === 0, mid = i % 2 === 0;
    ticks += `<span class="rrp-tick${major ? ' major' : mid ? ' mid' : ''}">${major ? `<span class="rrp-lbl">${_rrpFmt(v)}</span>` : ''}</span>`;
  }
  el.innerHTML = `
    <div class="rrp-value" aria-live="polite"></div>
    <div class="rrp-scale"><span class="rrp-pointer" aria-hidden="true"></span>
      <div class="rrp-ruler" tabindex="0" role="slider" aria-label="${uiText("Playback speed")}"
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
  // Unter dem ⋯-Knopf (der Menüpunkt selbst ist dann schon zu, #1783),
  // aber im Bildschirm (auf dem Handy fast volle Breite).
  const r = (document.getElementById('review-card-menu-wrap') || btn).getBoundingClientRect();
  const w = Math.min(340, window.innerWidth - 16);
  el.style.width = `${w}px`;
  el.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.right - w))}px`;
  el.style.top = `${r.bottom + window.scrollY + 6}px`;
  motionOrigin(el, document.getElementById('review-card-menu-wrap') || btn);
  btn.setAttribute('aria-expanded', 'true');
  _syncReviewRateUI();
  requestAnimationFrame(() => _rrpScrollTo(_reviewTtsRate, false));
  setTimeout(() => document.addEventListener('click', _rrpOutside, true), 0);
  document.addEventListener('keydown', _rrpKey, true);
}

function closeReviewRatePicker() {
  if (!_rrp.el?.isConnected) return;
  const el = _rrp.el;
  _rrp.el = _rrp.ruler = _rrp.track = null;   // rebuilt on the next open
  motionRemove(el);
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
    el.style.display = show ? 'inline' : 'none';
  });
}

// ⋯ 菜单里的语速项：能听才有必要选速度；用户可在设置里关掉（#1776/#1783）。
let _reviewAudioAvailable = false;
function _setReviewRateVisible(visible) {
  _reviewAudioAvailable = visible;
  const show = visible && _reviewSpeedControlEnabled();
  const item = document.getElementById('review-rate-btn');
  if (item) item.style.display = show ? '' : 'none';
  const dock = document.getElementById('dock-rate');
  if (dock) dock.hidden = !show;
  if (!show) closeReviewRatePicker();
  if (show) _syncReviewRateUI();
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

// #1809: 听力音频还没开始播放时，卡片顶部显示细加载条，喇叭按钮轻微闪动
let _audioLoadingUrl = null;
function _setAudioLoading(on, url = null) {
  _audioLoadingUrl = on ? url : null;
  const el = document.getElementById('review-card');
  if (el) el.classList.toggle('audio-loading', !!on);
}

function _bindPronunciation(button, word, lang) {
  button.hidden = !word;
  button.textContent = '🔊';
  button.title = uiText('Listen:') + ' ' + word;
  button.setAttribute('aria-label', button.title);
  button.onclick = event => {
    event.stopPropagation();
    _playReviewAudio(_ttsUrl(word, lang), false);
  };
}

function playSentence() {
  _playReviewAudio(_sentenceAudioUrl(), true);
}

function _playReviewAudio(url, countSentence) {
  if (!url) return;
  // 同一句还在加载：再点一次不要重启加载
  if (_sharedAudio && _audioLoadingUrl === url) return;
  if (countSentence) {
    _listenCount++;
    _updateListenCounters();
  }
  _stopSharedPlayback();
  // Play through the shared, gesture-unlocked element so autoplay (listening
  // front, reveal) works on iOS too — a fresh Audio() created outside a user
  // gesture is silently rejected on iPhone (#590 → #606). The URL is
  // immutable-cached, so setting .src replays instantly once the mp3 is cached.
  const a = _getAudioEl();
  _setAudioLoading(true, url);
  const seq = _playSeq;  // _stopSharedPlayback() 已经加过一
  const clear = () => { if (seq === _playSeq) _setAudioLoading(false); };
  const play = () => {
    if (seq !== _playSeq) return;
    a.src = url;
    a.defaultPlaybackRate = _reviewTtsRate;   // 换 src 会触发 load，load 会把 playbackRate 重置成 defaultPlaybackRate
    a.playbackRate = _reviewTtsRate;
    a.onplaying = clear;
    a.onerror = clear;
    a.play().catch(clear);
  };
  // Headphones asleep: wait, or they swallow the start of the sentence.
  const waking = audioAwake.ready();
  if (waking) waking.then(play);
  else play();
}

// ── Regenerate story ─────────────────────────────────────────────────────────
async function regenerateStory() {
  const count = await _regenCount(rootDeckId || deckId, rootDeckId ? 'unified' : category);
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

async function _doRegenerateStory(topic, maxHsk, model, grammarFocus, grammarPct, mode = 'story', chapterIds = null, articles = null, episodeIds = null) {
  setLoading(uiText('Regenerating story…'), true);
  setLoadingStep(10, null, uiText('Sending request to AI…'));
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
      storyData = await api('POST', `/api/story/${storyDeckId}/${storyCategory}/regenerate` + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds), { articles });
    } catch (e) {
      _stopFakeProgress(); _stopStoryProgressPoll();
      _clearRegenBgState();
      if (_regenBgRequested) { _hideRegenBgBanner(); showError(uiText('Regenerate failed:') + ' ' + e.message); return; }
      _showLoadingError(uiText('AI request failed'), e.message);
      await new Promise(r => setTimeout(r, 2500));
      showError(uiText('Regenerate failed:') + ' ' + e.message);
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
    setLoadingStep(65, null, uiText('Story received, processing…'));
    story = await _resolveStory(storyData, storyDeckId, storyCategory, topic, maxHsk, grammarFocus, grammarPct, mode);
    sentence = story?.sentences?.find(s => s.word_ids?.includes(card.word_id)) || null;
    _updateStoryInfoRow();

    const sentenceCount = story?.sentences?.length ?? 0;
    setLoadingStep(70, uiText('Story ready!'),
      sentenceCount > 0 ? `${uiText('Generating audio')} — 0 / ${sentenceCount} ${uiText('sentences…')}` : uiText('Loading audio…'));
    await _preloadWithProgress(storyDeckId, storyCategory, (done, total) => {
      const pct = 70 + Math.round((done / total) * 28);
      setLoadingStep(pct, null, `${uiText('Generating audio')} — ${done} / ${total} ${uiText('sentences…')}`);
    });
    _showLoadingSuccess(uiText('Story regenerated!'));
    await new Promise(r => setTimeout(r, 500));
    showView('review');
    showFront();
  } catch (e) {
    _stopFakeProgress(); _stopStoryProgressPoll();
    const wasBg = _regenBgRequested;
    _clearRegenBgState();
    if (wasBg) { _hideRegenBgBanner(); showError(uiText('Regenerate failed:') + ' ' + e.message); return; }
    _showLoadingError(uiText('Regenerate failed'), e.message);
    await new Promise(r => setTimeout(r, 2500));
    showError(uiText('Regenerate failed:') + ' ' + e.message);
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
  _setupCount(await _regenCount(deckId, category));
  _applySetupLangRestrictions();
  const warn = document.getElementById('setup-learning-warning');
  warn.style.display = 'none';
  document.getElementById('setup-topic').value = '';
  _renderSetupVoice();
  document.getElementById('setup-grammar').value = '';
  document.getElementById('setup-grammar-pct').value = 50;
  document.getElementById('setup-hsk-slider').value = 3;
  updateHskLabel();
  // Sync the per-mode control visibility to the current dropdown value (e.g. hide
  // story-only controls when Words-only is selected, #547).
  updateSetupMode();
  document.getElementById('price-table-popup').style.display = 'none';
  document.getElementById('setup-modal-overlay').style.display = 'block';
  document.getElementById('setup-modal').style.display = 'flex';
  if (_advancedStorySetup()) autoFocus(document.getElementById('setup-topic'));
}

// Regenerate a deck's story in the BACKGROUND: instead of a blocking full-screen
// loader, show a small persistent banner and let the user keep reviewing. When
// the new story is ready the banner turns into a clickable "open for review".
async function _doRegenStoryForDeckList(deckId, topic, maxHsk, model, grammarFocus, grammarPct, mode = 'story', chapterIds = null, articles = null, episodeIds = null) {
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
    await api('POST', `/api/story/${deckId}/${category}/regenerate` + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds), { articles });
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
    showError(uiText('Regenerate failed:') + ' ' + e.message);
  }
}
