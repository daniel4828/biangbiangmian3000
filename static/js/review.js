
// The model dropdown's options, used by the header-search composer (review.js).
// static/index.html already carries two copies of this list for the story
// modals; this is deliberately a third *place* but the only one in JS — do not
// add a fourth by copying it into a template string somewhere else.
const KNOWLEDGE_CHAT_MODELS = [
  ['gpt-6-luna', 'GPT-6 Luna — OpenAI, default'],
  ['gpt-6-sol', 'GPT-6 Sol — OpenAI, balanced'],
  ['gpt-6.2-sol', 'GPT-6.2 Sol — OpenAI, balanced + newest'],
  ['gpt-6.1-sol', 'GPT-6.1 Sol — OpenAI, balanced'],
  ['gpt-6-astra', 'GPT-6 Astra — OpenAI flagship'],
  ['deepseek-v4-flash', 'DeepSeek V4 Flash — cheap, reliable'],
  ['deepseek-v4-pro', 'DeepSeek V4 Pro — higher quality'],
  ['glm-4.7', 'GLM-4.7 — Zhipu, best Chinese value'],
  ['glm-5', 'GLM-5 — Zhipu flagship'],
  ['glm-4.7-flash', 'GLM-4.7-Flash — Zhipu, free'],
  ['qwen-turbo', 'Qwen Turbo — Alibaba, cheap'],
  ['claude-haiku-4-5-20251001', 'Haiku — Anthropic fast'],
  ['claude-sonnet-4-6', 'Sonnet — Anthropic balanced'],
  ['claude-opus-4-6', 'Opus — Anthropic flagship'],
  ['gpt-5-mini', 'GPT-5 Mini — OpenAI, cheap'],
  ['gpt-5.6-luna', 'GPT-5.6 Luna — OpenAI, cheap + newest'],
  ['gpt-5.6-terra', 'GPT-5.6 Terra — OpenAI, balanced'],
  ['gpt-5.6-sol', 'GPT-5.6 Sol — OpenAI flagship'],
];

// Antwortfeld beim Tippen direkt über der Tastatur halten: iOS scrollt das
// fokussierte Feld sonst weit nach oben, sodass der deutsche Satz und das
// Zeit-/Personen-Etikett darüber verschwinden. Wir richten die Unterkante des
// Feldes an der Unterkante des sichtbaren Bereichs (visualViewport) aus.
// (Lag bis #1748 in books.js, das mit dem Buchleser entfernt wurde.)
(function _keepAnswerInputAboveKeyboard() {
  const vv = window.visualViewport;
  if (!vv) return;
  const IDS = new Set(['creating-input', 'word-bank-input']);
  let active = null;
  let timers = [];
  function align() {
    if (!active || document.activeElement !== active) return;
    // Tastatur noch nicht offen → nichts tun (Desktop / Hardware-Tastatur).
    if (vv.height >= window.innerHeight - 60) return;
    // Unterkante = „Check Answer“ (liegt unter dem Feld), sonst das Feld selbst.
    const btn = document.getElementById('reveal-btn');
    const anchor = (btn && btn.offsetParent) ? btn : active;
    const r = anchor.getBoundingClientRect();
    const delta = r.bottom - vv.offsetTop - vv.height + 8;
    if (Math.abs(delta) > 2) window.scrollBy(0, delta);
  }
  function schedule() {
    timers.forEach(clearTimeout);
    timers = [50, 200, 400, 700].map(ms => setTimeout(align, ms));
  }
  document.addEventListener('focusin', e => {
    if (!e.target || !IDS.has(e.target.id)) return;
    active = e.target;
    schedule();
  });
  document.addEventListener('focusout', e => {
    if (e.target === active) { active = null; timers.forEach(clearTimeout); }
  });
  vv.addEventListener('resize', () => { if (active) schedule(); });
})();

// ── Busy indicator while a deck opens (#1690) ───────────────────────────────
// Clicking a deck first asks the server for today's due cards (which also tops
// up the daily target and builds the queue) before the story-setup modal can
// open. That can take several seconds with nothing on screen, so it looked
// like the click did nothing. Shown after a short delay to avoid a flash on
// fast responses; the overlay also swallows repeated clicks meanwhile.
// Label above the creating-card input, named after the card's own language.
function _creatingInputLabel(isSentence, lang) {
  const name = { zh: 'Chinese', es: 'Spanish', fr: 'French', en: 'English' }[lang] || 'the target language';
  if (typeof uiLanguage === 'function' && uiLanguage() === 'de') {
    return isSentence ? `Deine Übersetzung auf ${uiText(name)}` : `Schreibe das Wort auf ${uiText(name)}`;
  }
  return isSentence ? `Your translation in ${name}` : `Write the word in ${name}`;
}
let _deckOpenBusyCount = 0;
let _deckOpenBusyTimer = null;
async function _withDeckOpenBusy(fn) {
  const el = document.getElementById('deck-open-busy');
  _deckOpenBusyCount += 1;
  if (el && _deckOpenBusyCount === 1) {
    el.style.display = 'block';            // blocks clicks right away
    el.classList.remove('visible');
    _deckOpenBusyTimer = setTimeout(() => el.classList.add('visible'), 150);
  }
  try {
    return await fn();
  } finally {
    _deckOpenBusyCount -= 1;
    if (el && _deckOpenBusyCount === 0) {
      clearTimeout(_deckOpenBusyTimer);
      el.classList.remove('visible');
      el.style.display = 'none';
    }
  }
}

// Story sessions start once this many sentences have audio; the rest is
// generated while you already review (#1759).
const _AUDIO_START_AFTER = 3;

// "42 cards" for the loading step list, from a /api/today* counts object.
function _dueCountText(c) {
  if (!c) return '';
  const n = (c.new || 0) + (c.learning || 0) + (c.review || 0);
  return `${n} card${n === 1 ? '' : 's'}`;
}

// ── Start review session ────────────────────────────────────────────────────
async function startReview(id, cat, name, noStory = false, quick = false, multi = false) {
  _adoptDeckLang(id);
  _multiLangSession = !!multi;
  _existingSentencesSession = false;
  navPush('review');
  quick = quick || wordsOnlySession(multi);
  quickMode = quick;
  if (quick) story = null;
  // Single-category session (#1651): a cancelled mixed setup leaves rootDeckId
  // set, which turned this category's story into a whole-deck 'unified' one.
  rootDeckId = null;
  deckId   = id;
  category = cat;
  deckName = name;
  _sessionReviewedCount = 0;
  _sessionTotalMs = 0;
  _sessionRatedCount = 0;
  _updateAvgTimeBadge();
  _updateReviewRRBadge(id);

  // A background story is already generating for this deck/category (the user
  // clicked "Continue in background"): re-open its loading screen instead of the
  // setup modal — we must not start a second generation.
  if (!noStory && !quick) {
    const bgCtx = _bgStories[`${id}/${cat}`];
    // All + category exists both as 🌐 and single-language session (#1728)
    if (bgCtx && !!bgCtx.multi === !!multi) {
      delete _bgStories[bgCtx.key];
      _resumeBackgroundReview(bgCtx);
      return;
    }
  }

  try {
    if (noStory || quick) {
      await _doStartReview(null, 2);
      return;
    }
    const [{ count, has_story, generating, estimated_tokens, today_sentences }, todayCounts] = await _withDeckOpenBusy(() => Promise.all([
      api('GET', `/api/story/${deckId}/${category}/count${_langQP('?')}`),
      api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`),
    ]));
    const learning = todayCounts?.counts?.learning_future || 0;
    if (has_story || generating || count === 0) {
      await _doStartReview(null, 2);
    } else {
      // Sentences from today already exist (#1817): offer them before generating.
      if (today_sentences > 0) {
        const choice = await _askStoryChoice(name, today_sentences, count);
        if (choice === null) {
          showView('decks');
          return;
        }
        if (choice === 'words') {
          quickMode = true;
          story = null;
          return _doStartReview(null, 2);
        }
        if (choice === 'existing') {
          _existingSentencesSession = true;
          await _doStartReviewExistingCat();
          return;
        }
      }
      await openStorySetup(count, { learningCount: learning, estimatedTokens: estimated_tokens });
    }
  } catch (e) {
    await _startQuickFallback(e.message);
    return;
  }
}

// ── Background story generation ─────────────────────────────────────────────
// Let the user leave the "Generating story…" screen and do other things (check
// stats, review another deck) while the story finishes generating server-side,
// then notify them with a clickable banner when it's ready.
const _BG_LEFT = Symbol('bg-left');
let _bgStories = {};            // key → resumeCtx, generating while the user is elsewhere
let _bgStoryPoller = null;      // interval polling those keys for readiness
let _bgActiveResume = null;     // resumeCtx for the story currently on the loading screen
let _bgLeaveRequested = false;  // set when the user clicks "Continue in background"

function _showLoadingBgButton() {
  const b = document.getElementById('loading-bg-btn');
  if (b) b.style.display = 'block';
  const c = document.getElementById('loading-cancel-btn');
  if (c) { c.style.display = 'block'; c.disabled = false; c.textContent = uiText('Cancel ✕'); }
}
function _hideLoadingBgButton() {
  const b = document.getElementById('loading-bg-btn');
  if (b) b.style.display = 'none';
  const c = document.getElementById('loading-cancel-btn');
  if (c) c.style.display = 'none';
}

// User clicked "Cancel" (#828): tell the server to stop and go back to the deck
// list WITHOUT registering the run in _bgStories. The difference from
// "Continue in background" is the whole point — that one keeps spending money
// and ends in a "Story ready" banner for a story nobody wants.
async function _cancelStoryGeneration() {
  if (!_bgActiveResume) return;
  const ctx = _bgActiveResume;
  const btn = document.getElementById('loading-cancel-btn');
  if (btn) { btn.disabled = true; holdWidth(btn); btn.textContent = uiText('Cancelling…'); }
  // Stop our own polling first so the in-flight _pollBackgroundStory resolves
  // to _BG_LEFT and its caller returns instead of racing us to showView().
  _bgLeaveRequested = true;
  _bgActiveResume = null;
  // A regenerate's POST is still in flight and will resolve regardless. If the
  // server got the flag too late and hands back a finished story, this tells
  // _doRegenerateStory to drop it rather than yank the user's screen around.
  if (ctx.isRegen) { _regenCancelRequested = true; _regenBgRequested = false; }
  _stopFakeProgress();
  _stopStoryProgressPoll();
  if (ctx.isMixed) rootDeckId = null;
  try {
    await api('POST', `/api/story/${ctx.storyDeckId}/${ctx.storyCategory}/cancel${_langQP('?')}`);
  } catch (e) {
    // The generation may well have finished a second ago — either way the user
    // asked to leave, so leaving is the honest response. Say what happened
    // rather than pretending the cancel went through.
    showNotice(uiText('Could not reach the server to cancel — generation may still be running.'));
  }
  _hideLoadingBgButton();
  // A regenerate was started from inside a review session, so that is where
  // cancelling belongs — the old story is untouched and still reviewable.
  // Dropping the user on the deck list would end a session they never left.
  if (ctx.isRegen) { showView('review'); showFront(); } else { loadDecks(); }
}

// Poll the background story endpoint until it returns a story (or an error dict),
// or the user clicks "Continue in background" (→ resolves to _BG_LEFT).
async function _pollBackgroundStory(bgUrl) {
  while (true) {
    if (_bgLeaveRequested) return _BG_LEFT;
    const r = await api('GET', bgUrl);
    if (_bgLeaveRequested) return _BG_LEFT;
    if (r && r.generating) { await new Promise(res => setTimeout(res, 1500)); continue; }
    return r;  // story | null | { error }
  }
}

// User clicked "Continue in background": register the in-flight story, start the
// global readiness poller, and return to the deck list. Generation keeps running.
function _continueStoryInBackground() {
  if (!_bgActiveResume) return;
  // Regenerate (#868) takes a different exit: its POST is already in flight and
  // resolves with the finished story, so there is nothing for _bgStories /
  // _ensureBgStoryPoller (which poll `background=true` GETs) to watch. Hand the
  // user back to their review session and let _doRegenerateStory's own promise
  // put up the "ready" banner when it lands.
  if (_bgActiveResume.isRegen) {
    _regenBgRequested = true;
    _bgActiveResume = null;
    _stopFakeProgress();
    _stopStoryProgressPoll();
    _hideLoadingBgButton();
    _showRegenBgBanner();
    showView('review');
    showFront();
    return;
  }
  _bgLeaveRequested = true;
  _bgStories[_bgActiveResume.key] = _bgActiveResume;
  // Mixed ("All"/🌐) session: leaving it must not leave rootDeckId set, or the
  // next single-category session would pick the mixed story by mistake.
  if (_bgActiveResume.isMixed) rootDeckId = null;
  _bgActiveResume = null;
  _stopFakeProgress();
  _stopStoryProgressPoll();
  _hideLoadingBgButton();
  _ensureBgStoryPoller();
  loadDecks();
}

// Key of a mixed-session story in _bgStories. The language is part of it: the
// 🌐 story and each single-language story of "All" are separate generations.
function _mixedBgKey(id) { return `${id}/unified/${_langQ() || '-'}`; }

// Set while a regenerate started from the review screen finishes in the
// background. Read once by _doRegenerateStory when its POST resolves: the user
// is back on their card, so the new story must arrive as a banner they can
// accept, never as a view switch under their hands.
let _regenBgRequested = false;
// Set by _cancelStoryGeneration for a regenerate run; see there.
let _regenCancelRequested = false;

function _showRegenBgBanner() {
  const banner = document.getElementById('bg-story-banner');
  if (!banner) return;
  banner.classList.add('bg-banner-progress');
  banner.textContent = uiText('⏳ Regenerating story in the background — keep reviewing…');
  banner.onclick = null;
  banner.style.display = 'block';
}

function _hideRegenBgBanner() {
  const banner = document.getElementById('bg-story-banner');
  if (!banner) return;
  banner.classList.remove('bg-banner-progress');
  banner.onclick = null;
  banner.style.display = 'none';
}

// Poll every in-flight background story for readiness; banner the user when ready.
function _ensureBgStoryPoller() {
  if (_bgStoryPoller) return;
  _bgStoryPoller = setInterval(async () => {
    const keys = Object.keys(_bgStories);
    if (keys.length === 0) { clearInterval(_bgStoryPoller); _bgStoryPoller = null; return; }
    for (const key of keys) {
      const ctx = _bgStories[key];
      let s = null;
      try {
        // A mixed run carries its own lang: the 🌐 flag may be reset by the time we poll.
        const langQ = ctx.isMixed ? (ctx.langQ ? '&' + ctx.langQ : '') : _langQP('&');
        s = await api('GET', `/api/story/${ctx.storyDeckId}/${ctx.storyCategory}?no_generate=true${langQ}`);
      } catch (_) { continue; }
      if (s && s.sentences) {            // ready
        delete _bgStories[key];
        _showStoryReadyBanner(ctx);
      }
    }
  }, 3000);
}

function _showStoryReadyBanner(ctx) {
  const el = document.getElementById('bg-story-banner');
  if (!el) return;
  el.textContent = `📖 ${uiText('Story ready')} — ${ctx.deckName} · ${uiText('click to review')}`;
  el.style.display = 'block';
  el.onclick = () => { el.style.display = 'none'; _resumeBackgroundReview(ctx); };
}

// Resume a session whose background story is now cached → starts instantly.
function _resumeBackgroundReview(ctx) {
  _storyLoadingSources = ctx.sources || [];   // #929
  if (ctx.isMixed) {
    // Mixed session: restore its language scope, then go through the mixed start
    // path (the story is cached by now, so it starts instantly).
    _multiLangSession = !!ctx.multi;
    if (!ctx.multi) _setLangQuiet(ctx.lang);
    deckId     = ctx.deckId;
    category   = ctx.category;
    deckName   = ctx.deckName;
    rootDeckId = ctx.rootDeckId;
    quickMode  = false;
    _doStartReviewMixed(ctx.topic, ctx.maxHsk, ctx.model, ctx.grammarFocus, ctx.grammarPct, ctx.mode, false, ctx.chapterIds, null, ctx.episodeIds);
    return;
  }
  deckId     = ctx.deckId;
  category   = ctx.category;
  deckName   = ctx.deckName;
  rootDeckId = ctx.rootDeckId;
  quickMode  = false;
  _doStartReview(ctx.topic, ctx.maxHsk, ctx.model, ctx.grammarFocus, ctx.grammarPct, ctx.mode, ctx.chapterIds, null, ctx.episodeIds);
}

async function _doStartReview(topic, maxHsk, model, grammarFocus, grammarPct, mode = 'story', chapterIds = null, articles = null, episodeIds = null) {
  if (quickMode) {
    setLoading(uiText('Loading audio…'), true);
    try {
      const todayData = await api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`);
      if (!todayData.card) { showView('done'); return; }
      try {
        await fetch(`/api/preload-session/${deckId}/${category}?quick=true${_langQP('&')}`, { method: 'POST' });
      } catch (_) {}
      showView('review');
      loadCard(todayData.card, todayData.counts);
    } catch (e) {
      showError(uiText('Failed to start session:') + ' ' + e.message);
      showView('decks');
    }
    return;
  }
  setLoading(uiText('Generating story…'), true);
  _loadingStepsInit(['cards', 'write', 'translate', 'audio']);
  _loadingStepSet('cards', 'active');
  setLoadingStep(10, null, uiText('Sending request to AI…'));
  _startFakeProgress(10, 55, 45000);
  try {
    const storyDeckId = rootDeckId || deckId;
    const storyCategory = rootDeckId ? 'unified' : category;
    _startStoryProgressPoll(storyDeckId, storyCategory);

    // Capture enough context to resume this exact session if the user chooses to
    // let the story finish generating in the background and walk away.
    const resumeCtx = {
      key: `${storyDeckId}/${storyCategory}`,
      deckId, category, deckName, rootDeckId, storyDeckId, storyCategory,
      topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds,
      sources: _storyLoadingSources,   // #929: re-shown when this run is re-opened
    };
    _bgLeaveRequested = false;
    _bgActiveResume = resumeCtx;
    _showLoadingBgButton();

    const storyUrl = `/api/story/${storyDeckId}/${storyCategory}` + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds);
    const bgUrl = storyUrl + (storyUrl.includes('?') ? '&' : '?') + 'background=true';
    let todayData, storyData;
    try {
      todayData = await api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`);
      _loadingStepSet('cards', 'done', _dueCountText(todayData?.counts));
      _loadingStepSet('write', 'active', 'waiting for AI');
      storyData = await _fetchStoryOrNewsRegen(storyDeckId, storyCategory, topic, maxHsk, model,
        grammarFocus, grammarPct, mode, chapterIds, articles, bgUrl, episodeIds);
    } catch (e) {
      await _startQuickFallback(e.message);
      return;
    }

    // User clicked "Continue in background" — we've already returned to the deck list.
    if (storyData === _BG_LEFT) return;

    _hideLoadingBgButton();
    _stopFakeProgress(); _stopStoryProgressPoll();
    setLoadingStep(65, null, uiText('Story received, processing…'));
    story = await _resolveStory(storyData, storyDeckId, storyCategory, topic, maxHsk, grammarFocus, grammarPct, mode);

    if (!todayData.card) {
      showView('done');
      return;
    }

    const sentenceCount = story?.sentences?.length ?? 0;
    setLoadingStep(70, uiText('Story ready!'),
      sentenceCount > 0 ? `${uiText('Generating audio')} — 0 / ${sentenceCount} ${uiText('sentences…')}` : uiText('Loading audio…'));
    _loadingStepSet('audio', 'active', sentenceCount ? `0 / ${sentenceCount}` : '');
    await _preloadWithProgress(deckId, category, (done, total) => {
      const pct = 70 + Math.round((done / total) * 28);
      setLoadingStep(pct, null, `${uiText('Generating audio')} — ${done} / ${total} ${uiText('sentences…')}`);
      _loadingStepSet('audio', 'active', `${done} / ${total}`);
    }, _AUDIO_START_AFTER);
    _loadingStepSet('audio', 'done');

    _showLoadingSuccess(uiText('Ready!'));
    await new Promise(r => setTimeout(r, 300));
    showView('review');
    loadCard(todayData.card, todayData.counts);
  } catch (e) {
    await _startQuickFallback(e.message);
  }
}

// Story generation failed (network hiccup or AI provider unreachable). Rather than
// kicking the user back to the deck list with nothing to review, silently fall back
// to words-only quick mode so they can keep going (issue #545). /api/today hits the
// local DB, so it works even when only the AI provider is down. Only if that also
// fails (server itself unreachable) do we surface the error and return to the decks.
async function _startQuickFallback(reason) {
  _stopFakeProgress(); _stopStoryProgressPoll(); _hideLoadingBgButton();
  _bgLeaveRequested = false; _bgActiveResume = null;
  quickMode = true;
  story = null;
  sentence = null;
  // Shown on the banner above the review view. If the fallback itself fails below,
  // showError() overwrites this same element, so no contradictory message lingers.
  showNotice(uiText('Story unavailable — words-only mode.'));
  try {
    if (rootDeckId) {
      // Mixed (all-category) session — reuse its own words-only path.
      await _doStartReviewMixed(null, 2, null, null, 50, 'story', true);
      return;
    }
    setLoading(uiText('Loading words…'), true);
    const todayData = await api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`);
    if (!todayData.card) { showView('done'); return; }
    try {
      await fetch(`/api/preload-session/${deckId}/${category}?quick=true${_langQP('&')}`, { method: 'POST' });
    } catch (_) {}
    showView('review');
    loadCard(todayData.card, todayData.counts);
  } catch (e) {
    _showLoadingError(uiText('Failed to load session'), e.message);
    await new Promise(r => setTimeout(r, 2000));
    showError(uiText('Failed to start session:') + ' ' + e.message);
    showView('decks');
  }
}

// Paste mode with pasted texts goes through the regenerate POST body (texts are
// too large for a GET query string). Everything else falls back to the normal
// GET/poll flow: it returns today's cached story if one exists (e.g. resuming
// a session).
async function _fetchStoryOrNewsRegen(storyDeckId, storyCategory, topic, maxHsk, model,
                                      grammarFocus, grammarPct, mode, chapterIds, articles, bgUrl,
                                      episodeIds) {
  if (mode === 'paste' && articles && articles.length) {
    const url = `/api/story/${storyDeckId}/${storyCategory}/regenerate`
      + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds);
    return api('POST', url, { articles });
  }
  return _pollBackgroundStory(bgUrl);
}

// episodeIds: array of item ids for knowledge mode (issue #752, multi-select —
// previously a single episodeId / `episode_id` param). Backend accepts the new
// comma-joined `episode_ids` and still accepts the old singular `episode_id`,
// but the frontend only ever sends the former now.
function _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds) {
  const p = new URLSearchParams();
  if (topic)                              p.set('topic', topic);
  if (maxHsk !== 3)                       p.set('max_hsk', maxHsk);
  if (model && model !== 'gpt-6-luna') p.set('model', model);
  if (grammarFocus)                       p.set('grammar_focus', grammarFocus);
  if (grammarFocus && grammarPct !== 75)  p.set('grammar_pct', grammarPct);
  if (mode && mode !== 'story')           p.set('mode', mode);
  if (chapterIds && chapterIds.length)    p.set('chapter_ids', chapterIds.join(','));
  if (episodeIds && episodeIds.length)    p.set('episode_ids', episodeIds.join(','));
  // Words per AI call (issue #563 podcast-only, #574 all modes) — persisted
  // per mode in localStorage (like setupModel) rather than yet another
  // positional parameter through every call chain. Unset = mode default.
  const _bs = _savedBatchSize(mode);
  if (_bs)                                p.set('batch_size', _bs);
  // Active language tab (issue #436) — only sent once more than one language is
  // in use, so a pure-Chinese install's requests stay byte-identical.
  if (_langQ())                           p.set('lang', _multiLangSession ? 'multi' : activeLang());
  const s = p.toString();
  return s ? '?' + s : '';
}

// ── Start the 🌐 Languages session (#1378) ───────────────────────────────────
// Every due card of every enabled language, one story. startReviewMixed does
// NOT reset the flag; every other entry point does (see _multiLangSession).
function startReviewMulti(id) {
  _multiLangSession = true;
  return startReviewMixed(id, uiText('All'));
}

// ↺ on the home language rows / All row: regenerate the mixed story of the
// All root scoped to one language, or to all languages (🌐, #1378).
function regenerateStoryLang(lang) {
  _multiLangSession = false;
  _setLangQuiet(lang);
  return regenerateStoryFromList(_homeAllId);
}
function regenerateStoryMulti(id) {
  _multiLangSession = true;
  return regenerateStoryFromList(id);
}

// L/R/C pills on the All row with several languages (#1728): one category,
// all languages (🌐 session).
function startReviewMultiCat(id, cat, quick = false) {
  return startReview(id, cat, uiText('All'), false, quick, true);
}

// Home-list entry for the normal "All"/deck rows: always a single-language session.
function startReviewMixedSingle(id, name, noStory = false) {
  _multiLangSession = false;
  _adoptDeckLang(id);
  return startReviewMixed(id, name, noStory);
}

// ── Start mixed (all-category) review session ────────────────────────────────
// existing: null = ask if sentences from today exist (#1817), true = use existing
// sentences, false = explicitly a new story (the All modal already asked).
async function startReviewMixed(id, name, noStory = false, quick = false, existing = null) {
  navPush('review');
  quick = quick || wordsOnlySession(_multiLangSession);
  _existingSentencesSession = existing === true && !noStory && !quick;
  quickMode  = quick;
  rootDeckId = id;
  deckId     = id;
  deckName   = name;
  story      = null;
  _sessionReviewedCount = 0;
  _sessionTotalMs = 0;
  _sessionRatedCount = 0;
  _updateAvgTimeBadge();
  _updateReviewRRBadge(id);
  // The story for this mixed session is still generating in the background:
  // re-open it instead of starting a second generation (same as startReview).
  if (!noStory && !quick && !_existingSentencesSession) {
    const bgCtx = _bgStories[_mixedBgKey(id)];
    if (bgCtx) {
      delete _bgStories[bgCtx.key];
      _resumeBackgroundReview(bgCtx);
      return;
    }
  }
  try {
    // One busy overlay for both requests, and the story check runs at the same
    // time as the queue: two overlays in a row showed "Loading cards…", then
    // nothing for a moment, then the overlay again.
    const wantStory = !noStory && !quick && !_existingSentencesSession;
    const [todayData, storyInfo] = await _withDeckOpenBusy(() => Promise.all([
      api('GET', `/api/today-mixed/${id}${_langQP('?')}`),
      wantStory ? api('GET', `/api/story/${id}/unified/count${_langQP('?')}`) : null,
    ]));
    if (!todayData.card) {
      rootDeckId = null;
      showView('done');
      return;
    }
    if (noStory || quick) {
      await _doStartReviewMixed(null, 2, null, null, 50, 'story', true);
      return;
    }
    if (_existingSentencesSession) {
      await _doStartReviewExisting(todayData);
      return;
    }
    const c = todayData.counts;
    // The generation list already accounts for sibling burial and duplicate words.
    const total = storyInfo.count;
    const learning = c.learning_future || 0;
    const firstCat = todayData.card.category;
    const { has_story, generating, estimated_tokens } = storyInfo;
    if (has_story || generating) {
      await _doStartReviewMixed(null, 2, null, null, 50, 'story');
    } else {
      // Sentences from today already exist (#1817): offer them. existing === false
      // means the All modal already said "New story" - don't ask twice.
      if (existing === null && storyInfo.today_sentences > 0) {
        const choice = await _askStoryChoice(name, storyInfo.today_sentences, total);
        if (choice === null) {
          rootDeckId = null;
          showView('decks');
          return;
        }
        if (choice === 'words') {
          quickMode = true;
          return _doStartReviewMixed(null, 2, null, null, 50, 'story', true);
        }
        if (choice === 'existing') {
          _existingSentencesSession = true;
          await _doStartReviewExisting(todayData);
          return;
        }
      }
      openStorySetup(total, { isMixed: true, learningCount: learning, estimatedTokens: estimated_tokens });
    }
  } catch (e) {
    await _startQuickFallback(e.message);
  }
}

// All → "Use existing sentences" (#1723): no AI. Every due card gets the
// newest sentence ever generated for its word (today's first, else older).
async function _doStartReviewExisting(todayData) {
  setLoading(uiText('Loading sentences…'));
  try {
    story = await api('GET', `/api/story/${rootDeckId}/unified/existing${_langQP('?')}`);
    category = todayData.card.category;
    _prefetchStoryAudio(story?.sentences);
    showView('review');
    loadCard(todayData.card, todayData.counts);
  } catch (e) {
    showError(uiText('Failed to start session:') + ' ' + e.message);
    rootDeckId = null;
    showView('decks');
  }
}

// Single deck/category variant of the above (#1817): "Use today's sentences".
async function _doStartReviewExistingCat() {
  setLoading(uiText('Loading sentences…'));
  try {
    const todayData = await api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`);
    if (!todayData.card) { showView('done'); return; }
    story = await api('GET', `/api/story/${deckId}/${category}/existing${_langQP('?')}`);
    _prefetchStoryAudio(story?.sentences);
    showView('review');
    loadCard(todayData.card, todayData.counts);
  } catch (e) {
    showError(uiText('Failed to start session:') + ' ' + e.message);
    showView('decks');
  }
}

// ── Any deck: use today's sentences or generate a new story (#1817) ─────────
// Resolves 'existing', 'new' or null (cancelled via ✕, overlay or Escape).
var _storyChoiceResolve = null;
function _storyChoiceEsc(e) {
  if (e.key !== 'Escape') return;
  e.stopPropagation(); e.preventDefault();
  _storyChoiceFinish(null);
}
function _storyChoiceFinish(value) {
  document.removeEventListener('keydown', _storyChoiceEsc, true);
  document.getElementById('story-choice-modal-overlay').style.display = 'none';
  document.getElementById('story-choice-modal').style.display = 'none';
  const r = _storyChoiceResolve;
  _storyChoiceResolve = null;
  if (r) r(value);
}
function _storyChoiceCancel() { _storyChoiceFinish(null); }
function _askStoryChoice(title, todaySentences, total) {
  if (_storyChoiceResolve) _storyChoiceFinish(null);
  return new Promise(resolve => {
    _storyChoiceResolve = resolve;
    document.getElementById('story-choice-title').textContent = title;
    document.getElementById('story-choice-info').textContent =
      (typeof uiLanguage === 'function' && uiLanguage() === 'de'
      ? `Für ${todaySentences} von ${total} Wörtern gibt es bereits einen Satz von heute.`
      : `${todaySentences} of ${total} words already have a sentence from today.`);
    document.getElementById('story-choice-new-sub').textContent = (typeof uiLanguage === 'function' && uiLanguage() === 'de'
      ? `Eine Geschichte für alle ${total} Wörter.`
      : `One story for all ${total} words.`);
    document.getElementById('story-choice-existing').onclick = () => _storyChoiceFinish('existing');
    document.getElementById('story-choice-new').onclick = () => _storyChoiceFinish('new');
    document.getElementById('story-choice-modal-overlay').style.display = 'block';
    document.getElementById('story-choice-modal').style.display = 'flex';
    document.addEventListener('keydown', _storyChoiceEsc, true);
  });
}

// ── All row: choose new story vs. existing sentences (#1723) ────────────────
let _allStartArgs = null;   // {multi, id, lang}

// #1728: remember the choice for the rest of the day (default on).
function allStartRememberEnabled() {
  try { return localStorage.getItem('allStartRemember') !== '0'; } catch (e) { return true; }
}
function setAllStartRememberEnabled(on) {
  try {
    localStorage.setItem('allStartRemember', on ? '1' : '0');
    if (!on) localStorage.removeItem('allStartChoice');
  } catch (e) { /* storage unavailable: nothing to remember anyway */ }
}
// Local date (YYYY-MM-DD) of now − 4 h: the Anki day starts at 04:00 (mirrors
// the default day boundary; the setting itself lives on the server).
function _ankiDayKey(now = new Date()) {
  const d = new Date(now.getTime() - 4 * 3600 * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function openAllStartChoice(multi, id, lang) {
  if (wordsOnlySession(multi, lang)) return multi ? startReviewMulti(id) : startReviewLang(lang);
  _allStartArgs = { multi, id, lang };
  if (allStartRememberEnabled()) {
    try {
      const stored = JSON.parse(localStorage.getItem('allStartChoice') || 'null');
      if (stored && stored.day === _ankiDayKey()) {
        confirmAllStart(!!stored.existing);
        return;
      }
    } catch (e) { /* corrupt entry: fall through and ask */ }
  }
  document.getElementById('all-start-modal-overlay').style.display = 'block';
  document.getElementById('all-start-modal').style.display = 'flex';
  document.addEventListener('keydown', _allStartEsc, true);
}
function _allStartEsc(e) {
  if (e.key !== 'Escape') return;
  e.stopPropagation(); e.preventDefault();
  closeAllStartChoice();
}
function closeAllStartChoice() {
  document.removeEventListener('keydown', _allStartEsc, true);
  document.getElementById('all-start-modal-overlay').style.display = 'none';
  document.getElementById('all-start-modal').style.display = 'none';
}
function startAllWordsOnly() {
  const a = _allStartArgs;
  closeAllStartChoice();
  if (!a) return;
  _multiLangSession = a.multi;
  if (!a.multi) _setLangQuiet(a.lang);
  return startReviewMixed(a.id, a.multi ? uiText('All') : _LANG_TAB_LABELS[a.lang] || a.lang, false, true);
}

function confirmAllStart(existing) {
  const a = _allStartArgs;
  closeAllStartChoice();
  if (!a) return;
  if (allStartRememberEnabled()) {
    try {
      localStorage.setItem('allStartChoice', JSON.stringify({ day: _ankiDayKey(), existing: !!existing }));
    } catch (e) { /* storage unavailable: just don't remember */ }
  }
  if (a.multi) {
    _multiLangSession = true;
    return startReviewMixed(a.id, uiText('All'), false, false, !!existing);
  }
  _multiLangSession = false;
  _setLangQuiet(a.lang);
  return startReviewMixed(_homeAllId, _LANG_TAB_LABELS[a.lang] || a.lang, false, false, !!existing);
}

async function _doStartReviewMixed(topic, maxHsk, model, grammarFocus, grammarPct, mode = 'story', noStory = false, chapterIds = null, articles = null, episodeIds = null) {
  setLoading(noStory ? uiText('Loading…') : uiText('Generating stories…'), !noStory);
  if (!noStory) {
    _loadingStepsInit(['cards', 'write', 'translate', 'audio']);
    _loadingStepSet('cards', 'active');
    setLoadingStep(10, null, uiText('Sending request to AI…'));
    _startFakeProgress(10, 55, 45000);
    _startStoryProgressPoll(rootDeckId, 'unified');
  }
  try {
    const todayData = await api('GET', `/api/today-mixed/${rootDeckId}${_langQP('?')}`);
    if (!todayData.card) {
      _stopFakeProgress(); _stopStoryProgressPoll();
      rootDeckId = null;
      showView('done');
      return;
    }
    category = todayData.card.category;
    _loadingStepSet('cards', 'done', _dueCountText(todayData.counts));

    if (!noStory) {
      // Load a single unified story covering all categories (1 AI call instead of 3).
      // Same background mechanism as a single category: the loading screen gets
      // "Continue in background" / Cancel, so the user can browse, chat or leave.
      const storyUrl = `/api/story/${rootDeckId}/unified` + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds);
      const bgUrl = storyUrl + (storyUrl.includes('?') ? '&' : '?') + 'background=true';
      _bgLeaveRequested = false;
      _bgActiveResume = {
        key: _mixedBgKey(rootDeckId), isMixed: true,
        langQ: _langQ(), multi: _multiLangSession, lang: activeLang(),
        deckId, category, deckName, rootDeckId,
        storyDeckId: rootDeckId, storyCategory: 'unified',
        topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds,
        sources: _storyLoadingSources,
      };
      _showLoadingBgButton();
      let storyData;
      try {
        storyData = await _fetchStoryOrNewsRegen(rootDeckId, 'unified', topic, maxHsk, model,
          grammarFocus, grammarPct, mode, chapterIds, articles, bgUrl, episodeIds);
      } catch (e) {
        await _startQuickFallback(e.message);
        return;
      }
      // User clicked "Continue in background" — already back on the deck list.
      if (storyData === _BG_LEFT) return;
      _hideLoadingBgButton(); _bgActiveResume = null;
      _stopFakeProgress(); _stopStoryProgressPoll();
      story = await _resolveStory(storyData, rootDeckId, 'unified', topic, maxHsk, grammarFocus, grammarPct, mode);
    }

    if (!noStory) {
      const sentenceCount = story?.sentences?.length ?? 0;
      setLoadingStep(70, uiText('Story ready!'),
        sentenceCount > 0 ? `${uiText('Generating audio')} — 0 / ${sentenceCount} ${uiText('sentences…')}` : uiText('Loading audio…'));
      _loadingStepSet('audio', 'active', sentenceCount ? `0 / ${sentenceCount}` : '');
      await _preloadWithProgress(rootDeckId, 'unified', (done, total) => {
        const pct = 70 + Math.round((done / total) * 28);
        setLoadingStep(pct, null, `${uiText('Generating audio')} — ${done} / ${total} ${uiText('sentences…')}`);
        _loadingStepSet('audio', 'active', `${done} / ${total}`);
      }, _AUDIO_START_AFTER);
      _loadingStepSet('audio', 'done');
      _showLoadingSuccess(uiText('Ready!'));
      await new Promise(r => setTimeout(r, 300));
    } else {
      try {
        await fetch(`/api/preload-session/${rootDeckId}/unified${_langQP('?')}`, { method: 'POST' });
      } catch (_) {}
    }
    showView('review');
    loadCard(todayData.card, todayData.counts);
  } catch (e) {
    _stopFakeProgress(); _stopStoryProgressPoll();
    _hideLoadingBgButton(); _bgActiveResume = null;
    _showLoadingError(uiText('Failed to load session'), e.message);
    await new Promise(r => setTimeout(r, 2500));
    showError(uiText('Failed to start session:') + ' ' + e.message);
    rootDeckId = null;
    showView('decks');
  }
}

// ── Unfinished-deck start modal (scope + story choice) ───────────────────────
function openUnfinishedModal() {
  document.getElementById('unfinished-story-options').hidden = wordsOnlyEnabled(activeLang());
  // Pre-select the persisted scope and last story mode
  document.querySelector(`input[name="unf-scope"][value="${_unfinishedScope}"]`).checked = true;
  document.querySelector(`input[name="unf-story"][value="${_unfinishedStoryMode}"]`).checked = true;
  document.getElementById('unfinished-modal-overlay').style.display = 'block';
  document.getElementById('unfinished-modal').style.display = 'flex';
}

function closeUnfinishedModal() {
  document.getElementById('unfinished-modal-overlay').style.display = 'none';
  document.getElementById('unfinished-modal').style.display = 'none';
}

function confirmUnfinishedStart() {
  _unfinishedScope     = document.querySelector('input[name="unf-scope"]:checked')?.value || 'unfinished';
  _unfinishedStoryMode = document.querySelector('input[name="unf-story"]:checked')?.value || 'existing';
  localStorage.setItem('unfinishedScope', _unfinishedScope);
  localStorage.setItem('unfinishedStoryMode', _unfinishedStoryMode);
  closeUnfinishedModal();
  startReviewUnfinished();
}

// ── Start "Unfinished Cards" review session ───────────────────────────────────
async function startReviewUnfinished() {
  _multiLangSession = false;
  _existingSentencesSession = false;
  navPush('review');
  quickMode = wordsOnlyEnabled(activeLang());
  deckName = uiText('Unfinished cards');
  story    = null;
  _sessionReviewedCount = 0;
  _sessionTotalMs = 0;
  _sessionRatedCount = 0;
  _updateAvgTimeBadge();
  try {
    const counts = await api('GET', `/api/today-unfinished?scope=${_unfinishedScope}${_langQP('&')}`);
    if (!counts.card) {
      showView('done');
      return;
    }
    await _doStartReviewUnfinished(null, 3, null);
  } catch (e) {
    showError(uiText('Failed to start session:') + ' ' + e.message);
    showView('decks');
  }
}

async function _doStartReviewUnfinished(topic, maxHsk, model, grammarFocus, grammarPct, mode = 'story', chapterIds = null, articles = null, episodeIds = null) {
  unfinishedMode = true;
  setLoading(uiText('Loading cards…'));
  // In "existing" story mode, never trigger generation — fetch cached stories only.
  const noGen = _unfinishedStoryMode === 'existing';
  try {
    const [combos, todayData] = await Promise.all([
      api('GET', `/api/today-unfinished-decks?scope=${_unfinishedScope}${_langQP('&')}`),
      api('GET', `/api/today-unfinished?scope=${_unfinishedScope}${_langQP('&')}`),
    ]);
    if (!todayData.card) {
      unfinishedMode = false;
      showView('done');
      return;
    }
    category = todayData.card.category;
    if (quickMode) {
      showView('review');
      loadCard(todayData.card, todayData.counts);
      return;
    }
    const firstDeckId = todayData.card.deck_id;
    // Load the first card's deck story (generate only when story mode = "new")
    try {
      if (!noGen && mode === 'paste' && articles && articles.length) {
        story = await api('POST', `/api/story/${firstDeckId}/unified/regenerate`
          + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds), { articles });
      } else {
        let url = `/api/story/${firstDeckId}/unified` + _storyParams(topic, maxHsk, model, grammarFocus, grammarPct, mode, chapterIds, episodeIds);
        if (noGen) url += (url.includes('?') ? '&' : '?') + 'no_generate=true';
        story = await api('GET', url);
      }
    } catch (e) {
      // Without a story the session still runs; a used-up AI budget is said
      // once by the "Daily limit reached" sheet (T62/T43).
      if (e && e.code === 'ai_budget_exceeded' && typeof showLimitReached === 'function') showLimitReached();
      else if (e && e.code === 'codex_quota' && typeof showCodexQuotaSheet === 'function') showCodexQuotaSheet();
    }
    if (!noGen) fetch(`/api/preload-session/${firstDeckId}/unified${_langQP('?')}`, { method: 'POST' }).catch(() => {});
    showView('review');
    loadCard(todayData.card, todayData.counts);
  } catch (e) {
    showError(uiText('Failed to start session:') + ' ' + e.message);
    unfinishedMode = false;
    showView('decks');
  }
}

// ── Load a card ─────────────────────────────────────────────────────────────
function _renderSessionCat(cat, single) {
  const el = document.getElementById('cnt-session-cat');
  if (!el) return;
  const info = {reading: ['读', uiText('Reading')], listening: ['听', uiText('Listening')], creating: ['创', uiText('Creating')]}[cat];
  if (!single || !info) {
    el.style.display = 'none';
    return;
  }
  el.textContent = info[0];
  el.title = info[1];
  el.setAttribute('aria-label', info[1]);
  el.style.display = '';
}

// Header numbers of the review screen. Separate from loadCard() so a rating that
// was saved in the background can refresh them (#1940).
function _renderReviewCounts(counts) {
  _lastCounts = counts;
  // #1951: roll only after a rating in this session; rolling from the previous
  // session's numbers into the first card would be noise.
  const roll = _sessionReviewedCount > 0;
  rollNumber(document.getElementById('cnt-new'), counts.new, roll);
  setLrnCounter('cnt-lrn', 'cnt-lrn-soon', counts, roll);
  rollNumber(document.getElementById('cnt-rev'), counts.review, roll);

  // Per-category breakdown (mixed/all mode only)
  const singleCat = !rootDeckId && !unfinishedMode;
  const byCatEl = document.getElementById('cnt-by-cat');
  if (!singleCat && counts.by_cat && byCatEl) {
    byCatEl.style.display = 'flex';
    orderCatElements(byCatEl, currentCardLang(), cat => document.getElementById(`cnt-cat-${cat}`));  // #1765
    const catMap = {r: 'reading', l: 'listening', c: 'creating'};
    for (const [prefix, cat] of Object.entries(catMap)) {
      const cc = counts.by_cat[cat] || {new: 0, learning: 0, review: 0};
      rollNumber(document.getElementById(`cnt-${prefix}-new`), cc.new, roll);
      setLrnCounter(`cnt-${prefix}-lrn`, `cnt-${prefix}-lrn-soon`, cc, roll);
      rollNumber(document.getElementById(`cnt-${prefix}-rev`), cc.review, roll);
    }
    // A category disabled via preset is absent from by_cat → hide its tile.
    // One rule for all three (#869): the reading-only special case left "创 0·0·0"
    // sitting in the top bar for a category that can never produce a card.
    for (const cat of Object.values(catMap)) {
      const item = document.getElementById(`cnt-cat-${cat}`);
      if (item) item.style.display = counts.by_cat[cat] ? '' : 'none';
    }
  } else if (byCatEl) {
    byCatEl.style.display = 'none';
  }
}

function loadCard(c, counts) {
  card = c;
  _goodPeek = null;   // #1940: belonged to the previous card (or an older state)
  _setAudioLoading(false);   // #1809：清掉上一张卡的加载条
  wordDetails = null;
  _resetConjRating();   // no conjugation choice may leak to the next card
  renderCardKindTag(); // 新卡立刻显示类别字母（暂停状态等 wordDetails 到了再更新）

  // In unfinished mode each card may belong to a different deck/category
  if (unfinishedMode) {
    category = c.category;
    deckId   = c.deck_id;
  }

  _saveReviewPointer();   // T61: lets a reload or a phone wake-up resume this session
  _armRevealGuard();      // T61: a double tap on a rating must not flip this card too
  if (!_pendingOp && !_bgRating) _setOfflineNote(false);

  // Update progress counts
  _renderReviewCounts(counts);

  // Highlight the active state item — same classification as the backend
  // counts: a review card below learned_interval is still "learning"
  const stateToItemId = { new: 'cnt-item-new', learning: 'cnt-item-lrn', review: 'cnt-item-rev', relearn: 'cnt-item-lrn' };
  ['cnt-item-new', 'cnt-item-lrn', 'cnt-item-rev'].forEach(id => document.getElementById(id)?.classList.remove('cnt-item-active'));
  const youngReview = c?.state === 'review' && (c.interval || 0) < (c.learned_interval ?? 4);
  const activeStateId = youngReview ? 'cnt-item-lrn' : stateToItemId[c?.state];
  if (activeStateId) document.getElementById(activeStateId)?.classList.add('cnt-item-active');

  // A single-category session shows only its own symbol and numbers (#1874).
  const singleCat = !rootDeckId && !unfinishedMode;
  _renderSessionCat(c?.category, singleCat);

  // Highlight the active category item (the numbers: _renderReviewCounts)
  const byCatEl = document.getElementById('cnt-by-cat');
  if (!singleCat && counts.by_cat && byCatEl) {
    ['cnt-cat-reading', 'cnt-cat-listening', 'cnt-cat-creating'].forEach(id => document.getElementById(id)?.classList.remove('cnt-cat-item-active'));
    const activeCat = c?.category;
    if (activeCat) document.getElementById(`cnt-cat-${activeCat}`)?.classList.add('cnt-cat-item-active');
  }

  // Set interval labels on rating buttons (e.g. "1m", "10m", "4d")
  const iv = card.intervals || {};
  const _ratingNames = { 1: uiText('Again'), 2: uiText('Hard'), 3: uiText('Good'), 4: uiText('Easy') };
  [1, 2, 3, 4].forEach(r => {
    const ivEl = document.getElementById(`int-${r}`);
    ivEl.textContent = iv[r] || '';
    // T61: the accessible name carries the interval ("Good, next in 3d").
    const rb = ivEl.closest('.r-btn');
    if (rb) rb.setAttribute('aria-label', iv[r] ? `${_ratingNames[r]}, ${uiText('next in')} ${iv[r]}` : _ratingNames[r]);
  });

  // Pre-fill the "note for next time" left on this card last time (if any)
  const noteInput = document.getElementById('next-note-input');
  if (noteInput) {
    noteInput.value = card.next_note || '';
    noteInput.classList.toggle('has-note', !!(card.next_note || '').trim());
  }

  // Find sentence for this card's word.
  // A card that was rated Again carries a freshly regenerated sentence (again_sentence) —
  // prefer it so the reappearing card shows something new instead of the old story sentence.
  // Otherwise look it up in the story; if no match, leave null and renderSentence() shows just the word.
  sentence = quickMode ? null : card.again_sentence
    || story?.sentences?.find(s => s.word_ids?.includes(card.word_id))
    || null;

  // Warm the browser cache for the flip audio right away (#554); the async story
  // path below re-prefetches once the real sentence arrives.
  _prefetchSentenceAudio();
  _prefetchStoryAudio(story?.sentences);
  _ensureSentenceTranslation();

  // In unfinished mode or mixed mode: story may be from a different deck/category.
  // Async-load the correct story and update the display when it arrives.
  if (!sentence && (unfinishedMode || rootDeckId) && !quickMode) {
    const snap = c;
    const storyDeckId = unfinishedMode ? c.deck_id : rootDeckId;
    // Push the freshly-found `sentence` into the visible UI (reading / cloze / sentence-note).
    const applySentenceToUI = () => {
      _updateStoryInfoRow();
      _renderGrammarHint(sentence);
      const isListening  = category === 'listening';
      const isCreating   = category === 'creating';
      const isSentenceNt = card.note_type === 'sentence';
      const isCloze      = isCreating && !isSentenceNt;
      if (!isListening && !isCreating) {
        // Reading: update sentence with full highlighted sentence
        const sentFront = document.getElementById('sentence-front');
        if (sentFront.style.display !== 'none') sentFront.innerHTML = renderSentence();
      } else if (isCloze) {
        // Word bank: sentence just loaded — update hint text and rebuild token bank.
        // Visibility (hidden unless "always show translation" is on) is controlled
        // by toggleCreatingFrontTranslation() / the t key, not here (#515).
        const enFront = document.getElementById('sentence-en-front');
        enFront.textContent = sentence.sentence_de || sentence.sentence_fr || sentence.sentence_en || '';
        enFront.style.display = _alwaysTranslation && enFront.textContent ? 'block' : 'none';
        _syncFrontTransToggle();
        if (document.getElementById('word-bank-wrap').style.display !== 'none') {
          renderWordBankUI();
        }
      } else if (isCreating && isSentenceNt) {
        // Sentence notes: update translation prompt text (visibility unchanged here).
        const inp = document.getElementById('sentence-en-front');
        inp.textContent = sentence.sentence_de || sentence.sentence_fr || '';
        _syncFrontTransToggle();
      }
      // Real sentence now known — prefetch its audio so the flip plays instantly (#554).
      _prefetchSentenceAudio();
      _ensureSentenceTranslation();
    };
    // In unfinished "existing story" mode, only fetch a cached story (never generate).
    const unfNoGen = unfinishedMode && _unfinishedStoryMode === 'existing';
    const storyUrl = `/api/story/${storyDeckId}/unified` + (unfNoGen ? `?no_generate=true${_langQP('&')}` : (_langQ() ? `?${_langQ()}` : ''));
    // All → existing sentences (#1723): never ask for the stored story (that
    // endpoint generates one); go straight to the word's own latest sentence.
    // Mixed session whose story is already in memory: the card is simply not in
    // it, so the story request would only return the same story. Refresh it in
    // the background (it also triggers the top-up) but don't make this card wait
    // for it - that serial round trip delayed the listening audio by seconds.
    const storyLoaded = rootDeckId && !unfinishedMode && story?.sentences?.length;
    if (storyLoaded && !_existingSentencesSession) {
      fetch(storyUrl).then(r => r.ok ? r.json() : null).then(s => {
        if (s?.sentences && rootDeckId === storyDeckId) {
          story = s;
          _prefetchStoryAudio(story.sentences);
        }
      }).catch(() => {});
    }
    ((_existingSentencesSession || storyLoaded) ? Promise.resolve(null)
      : fetch(storyUrl).then(r => r.ok ? r.json() : null))
      .then(s => {
        if (card !== snap) return;
        if (!unfNoGen && !_existingSentencesSession && !storyLoaded) fetch(`/api/preload-session/${storyDeckId}/unified${_langQP('?')}`, { method: 'POST' }).catch(() => {});
        if (s?.sentences) {
          story    = s;
          sentence = story.sentences.find(s => s.word_ids?.includes(card.word_id)) || null;
          _prefetchStoryAudio(story.sentences);
        }
        // Listening front: hint + auto-play only once the sentence is known —
        // otherwise the front stays blank and only the bare word is spoken.
        const startListening = () => {
          if (card !== snap || snap.category !== 'listening' ||
              document.getElementById('side-back').style.display !== 'none') return;
          _initListenHint();
          playSentence();
        };
        if (sentence) {
          applySentenceToUI();
          startListening();
        } else {
          // Word not in this story (e.g. cross-day card in mixed review): fall back to
          // the word's own most recent sentence, which carries the German translation.
          _getJsonPrefetched(`/api/sentence-for-word/${card.word_id}?card_id=${card.id}`)
            .then(d => {
              if (card !== snap) return;
              if (d?.sentence) {
                sentence = d.sentence;
                applySentenceToUI();
              }
              startListening();
            }).catch(() => startListening());
        }
      }).catch(() => {
        // On fetch error, still play audio (falls back to word_zh)
        if (card === snap && snap.category === 'listening' &&
            document.getElementById('side-back').style.display === 'none') {
          if (card === snap) playSentence();
        }
      });
  }

  // Update story info row (sentence counter + topic)
  _updateStoryInfoRow();

  // Update card type badge (note type only — category shown by circles)
  const noteLabel = { vocabulary: uiText('Word'), sentence: uiText('Sentence'), chengyu: '成语', expression: '表达' }[card.note_type] || card.note_type;
  document.getElementById('card-type-badge').textContent = noteLabel;

  // Story-mode badge: the mode name now lives in the story-info-row next to the
  // sentence counter + date (issue #452), so this separate badge stays hidden to
  // avoid showing the mode name twice.
  document.getElementById('card-mode-badge').style.display = 'none';

  // Deck path bar
  const deckPath = document.getElementById('card-deck-path');
  if (card.deck_path) {
    deckPath.textContent = card.deck_path.replace(/_/g, ' ');
    deckPath.style.display = 'block';
  } else {
    deckPath.style.display = 'none';
  }

  // Level badge — zh shows "HSK n" ("HSK -" when unknown, click to AI-fill);
  // CEFR languages show "B1" etc. when the entry has a level, otherwise the
  // badge is hidden (AI-enrich is a Chinese-only feature) — issue #596.
  const hskBadge = document.getElementById('card-hsk-badge');
  _setVerbBadge(document.getElementById('card-verb-badge'), null);
  const _cardLang = currentCardLang();
  if (_cardLang !== 'zh') {
    if (card.hsk_level) {
      hskBadge.textContent = levelLabel(_cardLang, card.hsk_level);
      hskBadge.classList.remove('hsk-unknown');
      hskBadge.disabled = true;
      hskBadge.style.display = 'inline';
    } else {
      hskBadge.style.display = 'none';
    }
  } else {
    hskBadge.textContent = card.hsk_level ? `HSK ${card.hsk_level}` : 'HSK -';
    hskBadge.classList.toggle('hsk-unknown', !card.hsk_level);
    hskBadge.disabled = false;
    hskBadge.style.display = 'inline';
  }

  // Reset pinyin (clear content + hide revealed state)
  const _pr = document.getElementById('pinyin-row');
  _pr.answer?.classList.remove('show-pinyin');
  _pr.answer = null;
  _pr.innerHTML = '';
  _pr.dataset.loadedFor = '';
  _pr.classList.remove('pinyin-revealed');

  // Close modals if open
  closeEditCard();
  closeStoryModal();
  document.getElementById('review-card-menu').style.display = 'none';
  const reviewSuspendBtn = document.getElementById('review-suspend-btn');
  if (reviewSuspendBtn) reviewSuspendBtn.textContent = (c.state === 'suspended') ? uiText('Unsuspend (⌘S)') : uiText('Suspend (⌘S)');

  // Preload full word details for the back side (local DB — near-instant)
  _getJsonPrefetched(`/api/word/${c.word_id}`)
    .then(d => {
      if (!d) return;
      wordDetails = d;
      renderWordFreq();
      // Badge lives on the back side: set it now, not only when the back is
      // already showing — the fetch usually wins the race against the flip.
      _setVerbBadge(document.getElementById('card-verb-badge'),
        wordDetails?.id === card.word_id ? wordDetails : null);
      _renderGrammarHint(sentence);  // tag gets reg./irreg. now (#1363)
      // If back is already showing (user flipped before fetch completed), re-render with full data
      if (document.getElementById('side-back').style.display !== 'none') {
        // Re-render interactive word-zh now that components are available
        const nt = wordDetails?.note_type || card.note_type;
        const wzEl = document.getElementById('word-zh');
        const isMultiWord = nt === 'sentence' || nt === 'chengyu' || nt === 'expression';
        if (isMultiWord && wordDetails?.components?.length) {
          wzEl.innerHTML = renderInteractiveZh(card.word_zh, wordDetails.components);
        } else if (!isMultiWord && wordDetails.id === card.word_id) {
          _setHeadword(wzEl, document.getElementById('word-form-tag'), card, wordDetails.article);
        }
        renderVocabDetail();
        renderNotesSection();
        renderConjugationSection();
        renderInflectionSection();
        _callRenderWordAnalysis();
        // Re-render the category tag with actual card data (suspended state)
        renderCardKindTag();
      }
    })
    .catch(() => {});

  showFront();
  _startTimer();
  _loadCardTile(c.id, c.category);

  // Auto-play audio for the listening category.
  // If sentence is missing and a story fetch is in flight, defer to the fetch callback above.
  if (category === 'listening') {
    if (!sentence && (unfinishedMode || rootDeckId) && !quickMode) {
      // Deferred — fetch callback will call playSentence() once story is loaded.
      // Must mirror the story-fetch guard above exactly: in quickMode that fetch
      // never runs, so deferring here meant nobody ever played the word (#1204).
      _setAudioLoading(true);   // #1809：故事还在取，加载条先亮起来
    } else {
      const snap = c;
      if (card === snap) playSentence();
    }
  }

  // #1940: compute what follows "Good" in the background; this card's own
  // requests go first.
  clearTimeout(_peekTimer);
  _peekTimer = setTimeout(_requestGoodPeek, 150);
}

// #1927: on stacked layouts the word box opens the card panel (word + sections
// are one card, the sentence is separate). In the three-column desktop layout
// it stays in the centre tile, above the ratings (#1256).
const _wideReviewMq = window.matchMedia ? window.matchMedia('(min-width: 1100px)') : null;
function placeWordBox() {
  const box = document.getElementById('vocab-detail');
  const panel = document.getElementById('review-vocab-panel');
  const ratings = document.getElementById('rating-row');
  if (!box || !panel || !ratings) return;
  if (_wideReviewMq?.matches) ratings.before(box);
  else panel.prepend(box);
}
_wideReviewMq?.addEventListener?.('change', placeWordBox);

// ── Front of card ───────────────────────────────────────────────────────────
function showFront() {
  const isListening  = category === 'listening';
  const isCreating   = category === 'creating';
  const isSentence   = card.note_type === 'sentence';

  renderCardKindTag();
  document.getElementById('side-front').style.display = 'flex';
  document.getElementById('side-front').style.flexDirection = 'column';
  document.getElementById('side-front').style.gap = '16px';
  document.getElementById('side-back').style.display = 'none';
  // #1787: no mascot any more — the right-hand tile only has content on the back.
  const _vp = document.getElementById('review-vocab-panel');
  if (_vp) _vp.style.display = 'none';
  const _vc = document.getElementById('vocab-content');
  if (_vc) _vc.style.display = 'none';

  // Listening: Listen button lives in the card header's second row (same spot as on the back)
  document.getElementById('meta-play-btn').style.display = isListening ? 'inline-flex' : 'none';
  _resetReviewTtsRate();
  _setReviewRateVisible(isListening);
  _listenCount = 0;
  _updateListenCounters();

  // Listening hint slider (sentence lives above the sentence area; the slider
  // row itself is docked below Show Answer, #1033)
  const hintWrap = document.getElementById('listen-hint-wrap');
  const hintSliderWrap = document.getElementById('listen-hint-slider-wrap');
  if (isListening) {
    hintWrap.style.display = 'flex';
    hintSliderWrap.style.display = 'block';
    _initListenHint();
  } else {
    hintWrap.style.display = 'none';
    hintSliderWrap.style.display = 'none';
  }

  // Word bank mode: creating category for non-sentence notes (disabled in quick mode)
  const isCloze = isCreating && !isSentence && !quickMode;

  // Reading only: Chinese sentence on front
  const sentFront = document.getElementById('sentence-front');
  sentFront.style.display = !isListening && !isCreating ? 'flex' : 'none';
  if (!isListening && !isCreating) sentFront.innerHTML = renderSentence();
  _renderGrammarHint(sentence);  // always reset: no stale tag from the previous card

  // Paste / old news stories: the Chinese sentence is clickable — open the
  // sentence's source article in a new tab (issue #444). Context + source line
  // are rendered by _renderNewsFront (respects the news-flow display-language
  // toggle, #452). In-app links of removed knowledge items are plain text
  // (_externalSourceUrl returns '' for them, #1748).
  const _sourceUrl = _externalSourceUrl(sentence?.source_url);
  const _sentClickable = !isListening && !isCreating && !!_sourceUrl;
  sentFront.classList.toggle('clickable-sentence', _sentClickable);
  sentFront.onclick = !_sentClickable ? null
    : () => window.open(_sourceUrl, '_blank', 'noopener');
  _renderNewsFront();

  // Creating: show translation row + appropriate input. The translation text
  // itself starts hidden (no blur-on-hover any more, #515) — press t to reveal
  // it, or tap 译文 in the front toolbar; shown by default only when the
  // persistent "always show translation" preference is on.
  document.getElementById('sentence-en-front-row').style.display = isCreating ? 'flex' : 'none';
  _syncCardToggleBarFront();
  document.getElementById('sentence-en-front').style.display     = 'none';
  document.getElementById('creating-input-wrap').style.display = (isCreating && !isCloze) ? 'flex' : 'none';
  document.getElementById('word-bank-wrap').style.display      = isCloze ? 'flex' : 'none';
  if (isCloze) _initWordBankSlider();
  _renderGrammarHint(sentence);  // re-place the tag now that word-bank visibility is known
  // Front toolbar stays right above whichever input is active (next to the
  // thumb, #1359). The translation always sits ABOVE the foreign-language
  // sentence (#1427): above the skeleton in word-bank mode, above the input in
  // text-input mode.
  if (isCreating) {
    const _inp = document.getElementById(isCloze ? 'word-bank-input' : 'creating-input');
    _inp.parentNode.insertBefore(document.getElementById('card-toggle-bar-front'), _inp);
    const _transRow = document.getElementById('sentence-en-front-row');
    if (isCloze) {
      const _skel = document.getElementById('word-bank-skeleton');
      _skel.parentNode.insertBefore(_transRow, _skel);
    } else {
      _inp.parentNode.insertBefore(_transRow, _inp);
    }
  }

  // Creating: target-word translation hint (🇬🇧/🇫🇷/🇩🇪). Hidden by default;
  // press k to toggle, or the eye icon to make it always show (see toggleWordDef).
  const wordDefHint   = document.getElementById('creating-word-def');
  const wordDefHintWb = document.getElementById('creating-word-def-wb');
  const wordDefRow    = document.getElementById('creating-word-def-row');
  const wordDefRowWb  = document.getElementById('creating-word-def-wb-row');
  if (isCreating) {
    const parts = [];
    // #1442/#1444: form card → first German sense only (infinitive fallback)
    const formHint = formCardHint(card);
    if (formHint) parts.push(`🇩🇪 ${formHint}`);
    if (card.definition) parts.push(`🇬🇧 ${card.definition}`);
    if (card.definition_fr) parts.push(`🇫🇷 ${card.definition_fr}`);
    if (card.definition_de && !formHint) parts.push(`🇩🇪 ${card.definition_de}`);
    const defText = parts.join('<br>');
    // Only one placement is active (word bank for cloze, plain otherwise); clear the other.
    const activeHint = isCloze ? wordDefHintWb : wordDefHint;
    const activeRow  = isCloze ? wordDefRowWb  : wordDefRow;
    const otherHint  = isCloze ? wordDefHint   : wordDefHintWb;
    const otherRow   = isCloze ? wordDefRow    : wordDefRowWb;
    otherHint.innerHTML = '';
    otherRow.style.display = 'none';
    activeHint.innerHTML = defText;
    activeRow.style.display = defText ? 'flex' : 'none';
    // Hidden unless the persistent "always show" preference is on.
    activeHint.style.display = (defText && _alwaysWordDef) ? 'block' : 'none';
  } else {
    wordDefHint.innerHTML = '';
    wordDefHintWb.innerHTML = '';
    wordDefRow.style.display = 'none';
    wordDefRowWb.style.display = 'none';
  }
  _syncWordDefEye();

  if (isCreating) {
    if (isSentence || quickMode) {
      // Sentence notes or quick mode: text input
      const prompt = isSentence
        ? (card.source_sentence || card.definition || '')
        : (formCardHint(card) || card.definition_de || card.definition || '');
      document.getElementById('sentence-en-front').textContent = prompt;
      document.getElementById('creating-input-label').textContent = _creatingInputLabel(isSentence, currentCardLang());
      document.getElementById('creating-input').placeholder = uiText('Type here…');
      const inp = document.getElementById('creating-input');
      inp.value = '';
      userInput = '';
      setTimeout(() => autoFocus(inp), 80);
    } else {
      // Word bank mode: German/French translation as hint; word bank renders below
      document.getElementById('sentence-en-front').textContent = sentence?.sentence_de || sentence?.sentence_fr || sentence?.sentence_en || '';
      userInput = '';
      renderWordBankUI();
    }
    // Default visibility: shown when "always show translation" is on, else hidden
    // (press t to toggle, or tap 译文 in the front toolbar).
    const _enFront = document.getElementById('sentence-en-front');
    _enFront.style.display = (_alwaysTranslation && _enFront.textContent) ? 'block' : 'none';
    _syncFrontTransToggle();
  }

  // Rename reveal button for creating
  document.getElementById('reveal-btn').textContent = isCreating ? uiText('Check Answer') : uiText('Show Answer');
  _hsLayout();  // #1866: never carry a stale keyboard offset to a new card
}

// ── Answer diff (creating category) ─────────────────────────────────────────
function diffAnswer(userInput, correct, wordZh) {
  if (!userInput) return { html: '(no answer)', pct: 0, bar: '░'.repeat(10) };

  const userChars = [...userInput];
  const corrChars = correct ? [...correct] : [];

  // Find where the target word starts in the user's input
  const wordIdx = userInput.indexOf(wordZh);
  const wordLen = [...wordZh].length;

  // Bag-of-characters: which hanzi from correct appear in user's answer?
  const hanzi = /[\u4e00-\u9fff\u3400-\u4dbf]/;
  const corrSet = new Set(corrChars.filter(ch => hanzi.test(ch)));
  const userSet = new Set(userChars.filter(ch => hanzi.test(ch)));
  const total   = corrSet.size;
  const matched = [...corrSet].filter(ch => userSet.has(ch)).length;
  const pct = total > 0 ? Math.round((matched / total) * 100) : 0;
  const filled = Math.round(pct / 10);
  const bar = '▓'.repeat(filled) + '░'.repeat(10 - filled);

  // Per-character coloring: green if char appears anywhere in correct sentence
  const html = userChars.map((ch, i) => {
    const inWord = wordIdx >= 0 && i >= wordIdx && i < wordIdx + wordLen;
    if (inWord) return `<span class="ch-target">${ch}</span>`;
    if (hanzi.test(ch) && corrSet.has(ch)) return `<span class="ch-match">${ch}</span>`;
    return `<span class="ch-miss">${ch}</span>`;
  }).join('');

  return { html, pct, bar };
}

// ── Back of card ────────────────────────────────────────────────────────────
function revealAnswer() {
  // Keep the timer running on the back side (it freezes at the 40s cap).
  _armRatingGuard();   // T61: ignore touch taps on the ratings for a moment
  _requestGoodPeek();  // #1940: refresh a missing or old "Good" preview
  const isCreating = category === 'creating';

  // Capture user input before hiding front
  if (isCreating) {
    const isClozeMode = card.note_type !== 'sentence' && !quickMode;
    if (isClozeMode) {
      // Word bank mode: parse number sequence into reconstructed sentence
      const wbRaw = document.getElementById('word-bank-input').value.trim();
      userInput = _parseWordBankInput(wbRaw).join('');
    } else {
      userInput = document.getElementById('creating-input').value.trim();
    }
  }

  document.getElementById('side-front').style.display = 'none';
  document.getElementById('side-back').style.display  = 'flex';
  document.getElementById('side-back').style.flexDirection = 'column';
  document.getElementById('side-back').style.gap = '16px';
  _hsLayout();  // #1866: hiding the front removed the focused input
  placeWordBox();
  const _vpBack = document.getElementById('review-vocab-panel');
  if (_vpBack) _vpBack.style.display = '';
  const _vcBack = document.getElementById('vocab-content');
  if (_vcBack) _vcBack.style.display = 'block';
  // Back of card = answer revealed, so audio is fine for every mode (including
  // creating, where the front deliberately hides it to avoid leaking the answer).
  _setReviewRateVisible(true);
  _updateListenCounters();

  // Load pinyin in the background; shown right away if it was on for the last
  // card, else on 拼音 / p. Chinese only — pypinyin garbles French text.
  const _pinyinText = sentence?.sentence_zh || card?.word_zh;
  const _pinyinOn = currentCardLang() === 'zh' && !!_pinyinText;
  document.getElementById('pinyin-row').classList.toggle('pinyin-revealed', _pinyinOn && _alwaysPinyin);

  const isSentenceNote = card.note_type === 'sentence';

  // Translation row goes ABOVE the foreign-language sentence on the back (#1427).
  {
    const _tr = document.getElementById('sentence-trans-row');
    const _anchor = document.getElementById(isCreating ? 'creating-answer-section' : 'grammar-hint-row');
    if (_tr && _anchor) _anchor.parentNode.insertBefore(_tr, _anchor);
  }

  if (isCreating) {
    // Show answer comparison block; hide normal sentence row
    document.getElementById('creating-answer-section').style.display = 'flex';
    document.getElementById('sentence-row-back').style.display = 'none';
    const matchBar = document.getElementById('answer-match-bar');

    if (!isSentenceNote) {
      // ── Word bank mode: compare reconstructed sentence ────────────────────
      const correctZh = sentence?.sentence_zh || card.word_zh;

      // LCS-based match percentage (handles missing/extra words gracefully)
      const ua = [...userInput], ca = [...correctZh];
      const dp = Array(ua.length + 1).fill(null).map(() => Array(ca.length + 1).fill(0));
      for (let i = 1; i <= ua.length; i++)
        for (let j = 1; j <= ca.length; j++)
          dp[i][j] = ua[i-1] === ca[j-1] ? dp[i-1][j-1] + 1 : Math.max(dp[i-1][j], dp[i][j-1]);
      const lcs = dp[ua.length][ca.length];
      const pct = ca.length > 0 ? Math.round((lcs / ca.length) * 100) : 0;

      // Per-character coloring: target word = blue, others green/red by presence
      const corrSet = new Set(ca);
      const hanzi = /[\u4E00-\u9FFF]/;
      const targetIdx = userInput.indexOf(card.word_zh);
      const targetLen = [...card.word_zh].length;
      let userHtml;
      if (!userInput) {
        userHtml = '<span class="ch-miss">(no answer)</span>';
      } else {
        const chars = [...userInput];
        const tStart = targetIdx >= 0 ? [...userInput.slice(0, targetIdx)].length : -1;
        userHtml = chars.map((ch, i) => {
          if (tStart >= 0 && i >= tStart && i < tStart + targetLen)
            return `<span class="ch-target">${ch}</span>`;
          if (hanzi.test(ch) && corrSet.has(ch)) return `<span class="ch-match">${ch}</span>`;
          return `<span class="ch-miss">${ch}</span>`;
        }).join('');
      }
      document.getElementById('user-answer-text').innerHTML = userHtml;

      if (userInput) {
        const filled = Math.round(pct / 10);
        const bar = '▓'.repeat(filled) + '░'.repeat(10 - filled);
        const color = pct >= 100 ? 'var(--good)' : pct >= 60 ? 'var(--hard)' : 'var(--again)';
        matchBar.innerHTML = `<span class="match-bar" style="color:${color}">${bar} ${pct}%</span>`;
        matchBar.style.display = 'block';
        if (pct >= 100) triggerApplause();
      } else {
        matchBar.style.display = 'none';
      }
      document.getElementById('correct-answer-text').innerHTML = renderSentence();
    } else {
      // ── Sentence notes: full translation comparison (old behaviour) ──────
      const correctZh = card.word_zh;
      const { html: userHtml, pct, bar } = diffAnswer(userInput, correctZh, card.word_zh);
      document.getElementById('user-answer-text').innerHTML = userHtml;
      if (correctZh && userInput) {
        const color = pct >= 80 ? 'var(--good)' : pct >= 50 ? 'var(--hard)' : 'var(--again)';
        matchBar.innerHTML = `<span class="match-bar" style="color:${color}">${bar} ${pct}%</span>`;
        matchBar.style.display = 'block';
        if (pct >= 100) triggerApplause();
      } else {
        matchBar.style.display = 'none';
      }
      document.getElementById('correct-answer-text').innerHTML = renderSentence();
    }
    // #1311: same as the listening back below — the answer is out, so every
    // word in it may be looked up.
    setWordTable([], currentCardLang());
    _makeWordsTappable(document.getElementById('correct-answer-text'));
  } else {
    document.getElementById('creating-answer-section').style.display = 'none';
    document.getElementById('sentence-row-back').style.display = 'flex';
    document.getElementById('sentence-back').innerHTML = renderSentence();
    // #1077: the back is where the answer is already out, so every word in the
    // sentence may as well be lookup-able — Option/swipe for the inline glosses,
    // a tap on a word he already has an entry for for the entry itself.
    // setWordTable([]) first: there is no word table on a card, and
    // _makeWordsTappable would otherwise wrap against whatever list the
    // previous screen (a book page, the listening hint) left behind.
    setWordTable([], currentCardLang());
    _makeWordsTappable(document.getElementById('sentence-back'));
  }

  const answer = document.getElementById(isCreating ? 'correct-answer-text' : 'sentence-back');
  document.getElementById('pinyin-row').answer = answer;
  answer.classList.toggle('show-pinyin', _pinyinOn && _alwaysPinyin);
  if (_pinyinOn) _loadPinyinRow(_pinyinText);

  // Sentence notes have no story — hide story button; show German/French translation
  const _sentFrEl = document.getElementById('sentence-fr');
  const _sentDeEl = document.getElementById('sentence-de');
  // Fill in the translation text but keep it hidden by default — press u to toggle.
  if (isSentenceNote) {
    _sentFrEl.textContent = '';
    _sentDeEl.textContent = card.definition || '';
  } else {
    _sentFrEl.textContent = sentence?.sentence_fr || '';
    _sentDeEl.textContent = sentence?.sentence_de || '';
  }
  // Default visibility: shown when "always show translation" is on, else hidden (press u to toggle).
  _sentFrEl.style.display = (_alwaysTranslation && _sentFrEl.textContent) ? '' : 'none';
  _sentDeEl.style.display = (_alwaysTranslation && _sentDeEl.textContent) ? '' : 'none';
  _syncCardToggleBar();

  // Kahneman concept box (compact: part + chapter title only) + reasoning light
  // bulb — Kahneman mode only. Paste / old news stories show context + source
  // title/publisher above the target sentence instead (news-back-source, #452).
  const _conceptRow = document.getElementById('sentence-concept-row');
  const _conceptEl = document.getElementById('sentence-concept');
  const _reasonBtn = document.getElementById('sentence-reasoning-btn');
  // Old knowledge-mode stories' front-side 💡 (#1197) — only that branch shows it.
  const _reasonRowFront = document.getElementById('sentence-concept-row-front');
  const _chNum = (!isSentenceNote && sentence?.concept_en)
    ? parseInt(sentence.concept_en.match(/Chapter (\d+)/)?.[1]) : null;
  const _isKahneman = !isSentenceNote && !!_chNum;
  const _hasNewsSrc = !isSentenceNote && !_isKahneman
    && !!(sentence?.reasoning_zh || sentence?.context_de || sentence?.source_url
          || sentence?.concept_zh || sentence?.source_title);

  // Kontextsummary: render the context + source block above the sentence; no light bulb.
  _renderNewsBackSource(_hasNewsSrc ? sentence : null);

  if (_isKahneman) {
    const renderConcept = (ch) => {
      _conceptEl.innerHTML =
          (ch?.part_zh ? `<span class="concept-part-label">${ch.part_zh}</span>` : '')
        + `<span class="concept-chapter-title">${sentence.concept_zh}</span>`;
      _conceptEl.classList.add('concept-clickable');
      _conceptEl.onclick = () => openKahnemanExamples(_chNum, sentence.concept_zh);
    };
    _conceptEl.style.display = '';
    const cachedCh = _kahnemanChapters ? _kahnemanChapters.find(c => c.number === _chNum) : null;
    renderConcept(cachedCh);
    if (!cachedCh) {
      _ensureKahnemanChapters().then(() => {
        const ch = _kahnemanChapters?.find(c => c.number === _chNum);
        if (ch) renderConcept(ch);
      });
    }
    // Light bulb opens the per-sentence reasoning popup (only if content exists)
    _currentReasoning = sentence.reasoning_zh || '';
    _currentSourceUrl = _externalSourceUrl(sentence.source_url);
    _currentReasoningIsNews = false;
    _reasonBtn.style.display = (_currentReasoning || _currentSourceUrl) ? '' : 'none';
    _currentReasoningIsKnowledge = false;
    _conceptRow.style.display = '';
    if (_reasonRowFront) _reasonRowFront.style.display = 'none';
  } else if (_hidesInlineContext(sentence) && sentence?.reasoning_zh) {
    // Old knowledge-mode story (#931): same 💡 light bulb kahneman has, holding
    // the model's "Fakt: … Warum: …" note about why it picked this passage. No
    // concept box — knowledge sentences have no chapter, concept_zh is empty.
    // _currentSourceUrl stays EMPTY: the source item no longer exists (#1748).
    _conceptRow.style.display = '';
    _conceptEl.innerHTML = '';
    _conceptEl.style.display = 'none';
    _currentReasoning = sentence.reasoning_zh || '';
    _currentSourceUrl = '';
    _currentReasoningIsNews = false;
    _currentReasoningIsKnowledge = true;
    _reasonBtn.style.display = '';
    // #1197: same 💡 on the front, before the flip.
    if (_reasonRowFront) _reasonRowFront.style.display = '';
  } else {
    _conceptRow.style.display = 'none';
    _conceptEl.innerHTML = '';
    _conceptEl.style.display = '';
    _reasonBtn.style.display = 'none';
    _currentReasoning = '';
    _currentSourceUrl = '';
    _currentReasoningIsNews = false;
    _currentReasoningIsKnowledge = false;
    if (_reasonRowFront) _reasonRowFront.style.display = 'none';
  }

  const noteType = wordDetails?.note_type || card.note_type;
  const wordZhEl = document.getElementById('word-zh');
  const isMultiWord = noteType === 'sentence' || noteType === 'chengyu' || noteType === 'expression';
  const formTagEl = document.getElementById('word-form-tag');
  if (isMultiWord && wordDetails?.components?.length) {
    wordZhEl.innerHTML = renderInteractiveZh(card.word_zh, wordDetails.components);
    _setHeadword(null, formTagEl, card);
  } else {
    // wordDetails belongs to this card only if the ids match (a slow fetch for
    // the previous card must not leak its article here, #1294).
    _setHeadword(wordZhEl, formTagEl, card,
      wordDetails?.id === card.word_id ? wordDetails.article : null);
  }
  _bindPronunciation(document.getElementById('review-pronounce'),
    formCardParts(card)?.word || card.word_zh, currentCardLang());
  const wordPinEl = document.getElementById('word-pin');
  wordPinEl.textContent = isSentenceNote ? '' : (card.pinyin || '');
  wordPinEl.style.display = isSentenceNote ? 'none' : '';
  document.getElementById('word-def').textContent = card.definition ? `🇬🇧 ${card.definition}` : '';
  const wordDefDeEl = document.getElementById('word-def-de');
  wordDefDeEl.textContent = card.definition_de ? `🇩🇪 ${card.definition_de}` : '';
  wordDefDeEl.style.display = card.definition_de ? 'block' : 'none';
  const wordConjEl = document.getElementById('word-conj-row');
  if (wordConjEl) {
    wordConjEl.textContent = card.conjugation_row || '';
    wordConjEl.style.display = card.conjugation_row ? 'block' : 'none';
  }
  const wordDefFrEl = document.getElementById('word-def-fr');
  wordDefFrEl.textContent = card.definition_fr ? `🇫🇷 ${card.definition_fr}` : '';
  wordDefFrEl.style.display = card.definition_fr ? 'block' : 'none';
  renderWordFreq();

  const posEl = document.getElementById('word-pos');
  posEl.textContent   = card.pos || '';
  posEl.style.display = card.pos ? 'inline-block' : 'none';

  const regEl = document.getElementById('word-register');
  const regLabels = {
    spoken: '口语', written: '书面语', both: '通用',
    spoken_colloquial: '口语俚语', spoken_neutral: '中性口语',
    neutral: '通用', formal_written: '正式书面语', literary: '文学语体'
  };
  if (card.register) {
    regEl.textContent = regLabels[card.register] || card.register;
    regEl.style.display = 'inline-block';
  } else {
    regEl.style.display = 'none';
  }

  // Re-enable rating buttons
  document.querySelectorAll('.r-btn').forEach(b => b.disabled = false);

  // Show multi-word rating UI when the sentence contains multiple vocab words
  _renderMultiRatingIfNeeded();

  // Populate character breakdown, examples, notes, conjugation, and word analysis
  renderNotesSection();
  renderConjugationSection();
  renderInflectionSection();
  _callRenderWordAnalysis();
  renderVocabDetail();
  renderCardKindTag();

  // Auto-play audio immediately on reveal (all categories) — issue #539.
  playSentence();
}

// ── Initial state of the collapsible card/word sections (#1356) ──────────────
// 'analysis' covers Word Analysis AND Etymology (one shortcut, one slot).
const SECTION_DEFAULTS = { examples: 'closed', notes: 'peek', analysis: 'open', conjugation: 'open', inflection: 'closed' };
const SECTION_STATES = ['open', 'peek', 'closed'];
const SECTION_SETTING_LABELS = [
  ['examples', uiText('Examples')], ['notes', uiText('Notes')], ['analysis', uiText('Word analysis / Etymology')],
  ['conjugation', uiText('Conjugation')], ['inflection', uiText('Inflection')],
];
// No ▶ here: iOS renders U+25B6 as a blue emoji tile.
const SECTION_ARROWS = { open: '▾', peek: '▹', closed: '▸' };
// User overrides merged ONTO the defaults; unknown keys / invalid values ignored.
function _loadSectionDefaults() {
  const out = { ...SECTION_DEFAULTS };
  try {
    const saved = JSON.parse(localStorage.getItem('sectionDefaults') || '{}');
    if (saved && typeof saved === 'object') {
      for (const k of Object.keys(SECTION_DEFAULTS)) {
        if (SECTION_STATES.includes(saved[k])) out[k] = saved[k];
      }
    }
  } catch (e) {}
  return out;
}
function _saveSectionDefault(key, state) {
  if (!(key in SECTION_DEFAULTS) || !SECTION_STATES.includes(state)) return;
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem('sectionDefaults') || '{}') || {}; } catch (e) {}
  saved[key] = state;
  try { localStorage.setItem('sectionDefaults', JSON.stringify(saved)); } catch (e) {}
}
function resetSectionDefaults() {
  try { localStorage.removeItem('sectionDefaults'); } catch (e) {}
  renderSettings();
}
// Attribute string for a section body div + the arrow char for its header.
// Three-state cycle (data-peek) only where peek makes sense: notes/analysis
// always had it, others only when the user picked "peek" — otherwise a
// shortcut press would land on peek instead of open (#1356).
// Auf dem Handy kein halb geöffneter Zustand (Daniel 2026-11-17): Peek wird
// dort zu Open und der Zyklus überspringt Peek. Schalter: sectionPeekMobile.
function _noPeekHere() {
  let on = false;
  try { on = localStorage.getItem('sectionPeekMobile') === '1'; } catch (e) {}
  return !on && window.matchMedia && window.matchMedia('(max-width: 600px)').matches;
}
function _setSectionPeekMobile(on) {
  try { localStorage.setItem('sectionPeekMobile', on ? '1' : '0'); } catch (e) {}
}
function _sectionInit(key, extraClass = '') {
  let state = _loadSectionDefaults()[key];
  if (state === 'peek' && _noPeekHere()) state = 'open';
  const peekable = !_noPeekHere() && (state === 'peek' || key === 'notes' || key === 'analysis');
  const cls = [extraClass, state === 'peek' ? 'section-peek' : state === 'open' ? 'section-open' : '']
    .filter(Boolean).join(' ');
  const attrs = (cls ? `class="${cls}" ` : '') + (peekable ? `data-peek="1" data-state="${state}"` : '') +
    (state === 'closed' ? ' style="display:none"' : '');
  return { attrs, arrow: SECTION_ARROWS[state] };
}

// ── Populate vocab detail (chars + examples) ────────────────────────────────
function toggleSection(id) {
  const body = document.getElementById(id);
  const arrow = document.getElementById(id + '-arrow');
  if (body.dataset.peek) {
    // Three-state cycle: peek → open → closed → peek
    const state = body.dataset.state || 'peek';
    if (state === 'peek') {
      body.classList.remove('section-peek');
      body.classList.add('section-open');
      body.style.display = '';
      body.dataset.state = 'open';
      arrow.textContent = SECTION_ARROWS.open;
    } else if (state === 'open') {
      body.classList.remove('section-open');
      body.style.display = 'none';
      body.dataset.state = 'closed';
      arrow.textContent = SECTION_ARROWS.closed;
    } else {
      body.classList.add('section-peek');
      body.classList.remove('section-open');
      body.style.display = '';
      body.dataset.state = 'peek';
      arrow.textContent = SECTION_ARROWS.peek;
    }
  } else {
    const open = body.style.display !== 'none';
    body.style.display = open ? 'none' : 'block';
    arrow.textContent = open ? SECTION_ARROWS.closed : SECTION_ARROWS.open;
  }
}

// ── Interactive sentence/chengyu rendering ───────────────────────────────────

// Wrap component words in hoverable spans; unmatched chars are plain text.
function renderInteractiveZh(text, components) {
  // Build a list of (start, end, compIdx) matches
  const matches = [];
  for (let i = 0; i < components.length; i++) {
    const w = components[i].word_zh;
    const pos = text.indexOf(w);
    if (pos !== -1) matches.push({ start: pos, end: pos + [...w].length, idx: i });
  }
  // Sort by start; drop overlaps
  matches.sort((a, b) => a.start - b.start);
  const used = [];
  for (const m of matches) {
    if (used.length && used[used.length - 1].end > m.start) continue;
    used.push(m);
  }
  // Build HTML char-by-char
  const chars = [...text];
  let html = '';
  let i = 0;
  for (const m of used) {
    while (i < m.start) html += chars[i++];
    const span = chars.slice(m.start, m.end).join('');
    html += `<span class="iword" data-comp-idx="${m.idx}" ` +
            `onmouseenter="showWordTip(${m.idx},this)" ` +
            `onmouseleave="hideWordTip()">${span}</span>`;
    i = m.end;
  }
  while (i < chars.length) html += chars[i++];
  return html;
}

let _tipTimeout = null;

function showWordTip(idx, el) {
  clearTimeout(_tipTimeout);
  const comp = wordDetails?.components?.[idx];
  if (!comp) return;

  const tipChars = comp.characters || [];
  let inner = `<div class="tip-header">
    <span class="tip-zh">${comp.word_zh}</span>
    ${comp.pinyin ? `<span class="tip-pin">${comp.pinyin}</span>` : ''}
  </div>`;
  if (comp.definition) inner += `<div class="tip-def">${comp.definition}</div>`;
  if (tipChars.length) {
    inner += `<hr class="tip-divider">`;
    for (const c of tipChars) {
      inner += `<div class="tip-char-row">
        <span class="tip-char-zh">${c.char}</span>
        ${c.pinyin ? `<span class="tip-char-pin">${c.pinyin}</span>` : ''}
        ${c.meaning_in_context ? `<span class="tip-char-ctx">— ${c.meaning_in_context}</span>` : ''}
      </div>`;
      if (c.etymology) inner += `<div class="tip-etym">${c.etymology.trim()}</div>`;
    }
  }

  const tip = document.getElementById('word-tip');
  tip.innerHTML = inner;
  tip.style.display = 'block';

  // Position: centred above (or below if not enough room)
  const rect = el.getBoundingClientRect();
  const tipW = Math.min(300, window.innerWidth - 24);
  let left = rect.left + rect.width / 2 - tipW / 2;
  left = Math.max(12, Math.min(left, window.innerWidth - tipW - 12));
  tip.style.maxWidth = tipW + 'px';
  tip.style.left = left + 'px';
  const tipH = tip.offsetHeight || 200;
  tip.style.top = rect.top > tipH + 8
    ? (rect.top - tipH - 8) + 'px'
    : (rect.bottom + 8) + 'px';
}

function hideWordTip() {
  _tipTimeout = setTimeout(() => {
    const tip = document.getElementById('word-tip');
    if (tip) tip.style.display = 'none';
  }, 80);
}

// ── 卡片类别字母（#1776）：左上角只显示当前类别，暂停时划线 ────────────────
function renderCardKindTag() {
  const el = document.getElementById('card-kind-tag');
  if (!el) return;
  if (!card) { el.style.display = 'none'; return; }
  const LETTERS = { listening: 'L', creating: 'C', reading: 'R' };
  const NAMES = { listening: uiText('Listening card'), creating: uiText('Creating card'), reading: uiText('Reading card') };
  const letter = LETTERS[card.category];
  if (!letter) { el.style.display = 'none'; return; }
  const c = (wordDetails?.cards || []).find(c => c.category === card.category && !c.deleted_at);
  const isSusp = !!c && c.state === 'suspended';
  el.textContent = letter;
  el.title = NAMES[card.category] + (isSusp ? ' (suspended)' : '');
  el.className = 'card-kind-tag' + (isSusp ? ' is-susp' : '');
  el.style.display = 'inline-flex';
}

function _toggleSuspendCat(category) {
  const cards = wordDetails?.cards || [];
  const c = cards.find(c => c.category === category && !c.deleted_at);
  if (c) toggleReviewCat(c.id);
}

async function toggleReviewCat(cardId) {
  try {
    await api('POST', `/api/cards/${cardId}/suspend`);
    const updated = await api('GET', `/api/words/${card.word_id}/cards`);
    if (wordDetails) wordDetails.cards = updated;
    renderCardKindTag();
  } catch (e) {
    showError(uiText('Failed:') + ' ' + e.message);
  }
}

function _getActiveWordId() {
  return _currentWordId ?? wordDetails?.id ?? card?.word_id ?? null;
}

// ── Regen preview modal ──────────────────────────────────────────────────────
let _regenState = null; // { wordId, fields, containerId }

// Fields "↺ All" regenerates. The last three are character-level and only
// exist for Chinese; a Romance entry gets its entry-level etymology instead
// (#906) — asking the Chinese prompt to analyse the characters of "parler"
// would spend money on nonsense.
function _allRegenFields(wordData) {
  const base = ['definition', 'definition_zh', 'definition_de', 'definition_fr', 'pos',
                'notes', 'examples'];
  return _entryLang(wordData) === 'zh'
    ? [...base, 'etymology', 'compounds', 'other_meanings']
    : [...base, 'entry_etymology', 'conjugations'];
}

function regenAllFields(wordId) {
  regenFields(wordId, _allRegenFields(wordDetails), 'wd-all');
}

function regenAllFieldsFromReview() {
  const wordId = _getActiveWordId();
  if (!wordId) return showError(uiText('No active word'));
  regenFields(wordId, _allRegenFields(wordDetails), 'review-regen-all');
}

async function regenFields(wordId, fields, containerId) {
  const el = document.getElementById(containerId);
  // Die beiden „↺ All“-Knöpfe liegen nicht im Container (#regen-all): ohne
  // eigene Zuordnung bekamen sie keinerlei Rückmeldung, während die KI läuft.
  const allBtnId = { 'wd-all': 'wd-regen-all-btn', 'review-regen-all': 'review-regen-all-btn' }[containerId];
  const btn = el?.querySelector('.field-regen-btn') || (allBtnId && document.getElementById(allBtnId));
  // #1927: icon buttons keep their SVG — only disable and pulse them.
  const isIcon = !!btn?.classList.contains('card-act-btn');
  const oldLabel = btn?.textContent;
  if (btn) {
    btn.disabled = true;
    if (!isIcon) { holdWidth(btn); btn.textContent = allBtnId ? uiText('⏳ Generating…') : '…'; }
    btn.classList.add('regen-busy');
  }
  try {
    const preview = await api('POST', `/api/word/${wordId}/regenerate-fields`, { fields, preview: true });
    _regenState = { wordId, fields, containerId };
    _showRegenPreviewModal(preview);
  } catch (e) {
    showError(uiText('Regeneration failed:') + ' ' + e.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      if (!isIcon) btn.textContent = oldLabel || '↺';
      btn.classList.remove('regen-busy');
    }
  }
}

function _showRegenPreviewModal(previewData) {
  _closeRegenPreviewModal();
  const { fields, result } = previewData;
  const overlay = document.createElement('div');
  overlay.id = 'regen-preview-overlay';
  overlay.className = 'regen-preview-overlay';
  overlay.onclick = (e) => { if (e.target === overlay) _closeRegenPreviewModal(); };

  const wantEtym = fields.includes('etymology');
  const wantComp = fields.includes('compounds');

  let bodyHtml = '';

  const DEF_FIELDS = ['definition', 'definition_zh', 'definition_de', 'definition_fr', 'pos'];
  if (fields.some(f => DEF_FIELDS.includes(f))) {
    const esc = s => (s || '').replace(/"/g, '&quot;');
    let defHtml = '';
    if (fields.includes('pos'))
      defHtml += `<div class="regen-def-row"><label>${uiText("POS")}</label><input type="text" id="regen-pos" value="${esc(result.pos)}" placeholder="n. / v. / adj."></div>`;
    if (fields.includes('definition'))
      defHtml += `<div class="regen-def-row"><label>EN</label><input type="text" id="regen-def" value="${esc(result.definition)}" placeholder="${uiText("English definition")}"></div>`;
    if (fields.includes('definition_zh'))
      defHtml += `<div class="regen-def-row"><label>ZH</label><input type="text" id="regen-def-zh" value="${esc(result.definition_zh)}" placeholder="中文释义"></div>`;
    if (fields.includes('definition_de'))
      defHtml += `<div class="regen-def-row"><label>DE</label><input type="text" id="regen-def-de" value="${esc(result.definition_de)}" placeholder="Deutsche Definition"></div>`;
    if (fields.includes('definition_fr'))
      defHtml += `<div class="regen-def-row"><label>FR</label><input type="text" id="regen-def-fr" value="${esc(result.definition_fr)}" placeholder="Définition française"></div>`;
    bodyHtml += `<div><div class="regen-section-label">Definitions &amp; Part of Speech</div><div class="regen-def-group">${defHtml}</div></div>`;
  }

  if (fields.includes('notes')) {
    const text = (result.notes || '').replace(/"/g, '&quot;');
    bodyHtml += `<div>
      <div class="regen-section-label">${uiText("Notes")}</div>
      <textarea id="regen-notes-text" class="regen-notes-textarea">${result.notes || ''}</textarea>
    </div>`;
  }

  if (fields.includes('entry_etymology')) {
    bodyHtml += `<div>
      <div class="regen-section-label">${uiText("Etymology")}</div>
      <textarea id="regen-entry-etym-text" class="regen-notes-textarea">${result.entry_etymology || ''}</textarea>
    </div>`;
  }

  if (fields.includes('conjugations') && (result.conjugations || []).length) {
    // Read-only preview: the table is applied as generated (#conj-regen).
    _regenState = { ...(_regenState || {}), conjugations: result.conjugations, gender: result.gender };
    const byParadigm = {};
    for (const f of result.conjugations) (byParadigm[f.paradigm] ||= []).push(f.slot ? `${f.slot}: ${f.form}` : f.form);
    const rows = Object.entries(byParadigm).map(([p, cells]) =>
      `<div><b>${_escHtml(p)}</b> — ${_escHtml(cells.join(' · '))}</div>`).join('');
    bodyHtml += `<div><div class="regen-section-label">${uiText("Conjugation / Forms")}</div><div style="font-size:13px;line-height:1.5">${rows}</div></div>`;
  }

  if (fields.includes('examples')) {
    const exRows = (result.examples || []).map((ex, i) => _regenExampleRowHtml(ex, i)).join('');
    bodyHtml += `<div>
      <div class="regen-section-label">${uiText("Examples")}</div>
      <div class="regen-example-labels">
        <span>ZH</span><span>Pinyin</span><span>${uiText("English")}</span><span>DE</span><span></span>
      </div>
      <div id="regen-examples-list">${exRows}</div>
      <button class="regen-add-btn" onclick="_addRegenExample()">+ Add example</button>
    </div>`;
  }

  const wantMeanings = fields.includes('other_meanings');
  if (wantEtym || wantComp || wantMeanings) {
    const chars = result.characters || [];
    const charSections = chars.map(c => {
      const charEsc = (c.char || '').replace(/'/g, "\\'");
      let inner = `<div class="regen-char-header">${c.char || ''}</div>`;
      if (wantMeanings) {
        const meanVal = Array.isArray(c.other_meanings) ? c.other_meanings.join(', ') : (c.other_meanings || '');
        inner += `<input type="text" class="regen-meanings-input" data-field="other_meanings" placeholder="Bedeutungen (kommagetrennt)" value="${meanVal.replace(/"/g, '&quot;')}">`;
      }
      if (wantEtym) {
        inner += `<textarea class="regen-etym-textarea" data-field="etymology" placeholder="${uiText("Etymology…")}">${c.etymology || ''}</textarea>`;
      }
      if (wantComp) {
        const cpRows = (c.compounds || []).map(cp => _regenCompoundRowHtml(cp)).join('');
        inner += `<div class="regen-compound-labels">
          <span>${uiText("Simplified")}</span><span>Pinyin</span><span>${uiText("Meaning")}</span><span></span>
        </div>
        <div class="regen-compounds-list">${cpRows}</div>
        <button class="regen-add-btn" onclick="_addRegenCompound(this)">+ Add compound</button>`;
      }
      return `<div class="regen-char-group" data-char-id="${c.char_id || ''}" data-char="${charEsc}">${inner}</div>`;
    }).join('');
    bodyHtml += `<div>
      <div class="regen-section-label">${uiText("Characters")}</div>
      <div id="regen-chars-list">${charSections}</div>
    </div>`;
  }

  overlay.innerHTML = `<div class="regen-preview-modal" onclick="event.stopPropagation()">
    <div class="regen-preview-header">
      <span>${uiText("AI Preview")}</span>
      <button onclick="_closeRegenPreviewModal()">×</button>
    </div>
    <div class="regen-preview-body">${bodyHtml}</div>
    <div id="regen-modal-error" style="display:none;color:var(--red-ink, #b91c1c);background:var(--red-bg, #fef2f2);border:1px solid var(--red-line, #fecaca);border-radius:6px;padding:8px 12px;margin:8px 16px;font-size:13px"></div>
    <div class="regen-preview-footer">
      <button class="regen-btn regen-btn-regenerate" id="regen-btn-regen" onclick="_rerunRegen()">${uiText("Regenerate")}</button>
      <button class="regen-btn regen-btn-reject" onclick="_closeRegenPreviewModal()">${uiText("Discard")}</button>
      <button class="regen-btn regen-btn-apply" id="regen-btn-apply" onclick="_applyRegenResult()">${uiText("Apply")}</button>
    </div>
  </div>`;
  document.body.appendChild(overlay);
}

function _regenExampleRowHtml(ex, idx) {
  const esc = s => (s || '').replace(/"/g, '&quot;');
  return `<div class="regen-example-row">
    <input type="text" data-field="zh" value="${esc(ex.zh)}" placeholder="中文">
    <input type="text" data-field="pinyin" value="${esc(ex.pinyin)}" placeholder="pīnyīn">
    <input type="text" data-field="english" value="${esc(ex.english)}" placeholder="${uiText("English")}">
    <input type="text" data-field="de" value="${esc(ex.de)}" placeholder="Deutsch">
    <button class="regen-row-del" onclick="this.closest('.regen-example-row').remove()">−</button>
  </div>`;
}

function _regenCompoundRowHtml(cp) {
  const esc = s => (s || '').replace(/"/g, '&quot;');
  return `<div class="regen-compound-row">
    <input type="text" data-field="simplified" value="${esc(cp.simplified || cp.compound_zh)}" placeholder="词">
    <input type="text" data-field="pinyin" value="${esc(cp.pinyin)}" placeholder="pīnyīn">
    <input type="text" data-field="meaning" value="${esc(cp.meaning)}" placeholder="Bedeutung">
    <button class="regen-row-del" onclick="this.closest('.regen-compound-row').remove()">−</button>
  </div>`;
}

function _addRegenExample() {
  const list = document.getElementById('regen-examples-list');
  if (list) list.insertAdjacentHTML('beforeend', _regenExampleRowHtml({}, list.children.length));
}

function _addRegenCompound(btn) {
  const list = btn.previousElementSibling;
  if (list) list.insertAdjacentHTML('beforeend', _regenCompoundRowHtml({}));
}

function _closeRegenPreviewModal() {
  motionRemove(document.getElementById('regen-preview-overlay'));
}

function _getRegenResultFromModal() {
  const result = {};
  const fields = _regenState?.fields || [];

  const DEF_FIELDS = ['definition', 'definition_zh', 'definition_de', 'definition_fr', 'pos'];
  if (fields.some(f => DEF_FIELDS.includes(f))) {
    if (fields.includes('pos'))           result.pos           = document.getElementById('regen-pos')?.value?.trim()    || '';
    if (fields.includes('definition'))    result.definition    = document.getElementById('regen-def')?.value?.trim()    || '';
    if (fields.includes('definition_zh')) result.definition_zh = document.getElementById('regen-def-zh')?.value?.trim() || '';
    if (fields.includes('definition_de')) result.definition_de = document.getElementById('regen-def-de')?.value?.trim() || '';
    if (fields.includes('definition_fr')) result.definition_fr = document.getElementById('regen-def-fr')?.value?.trim() || '';
  }

  if (fields.includes('notes')) {
    result.notes = document.getElementById('regen-notes-text')?.value?.trim() || '';
  }

  if (fields.includes('entry_etymology')) {
    result.entry_etymology = document.getElementById('regen-entry-etym-text')?.value?.trim() || '';
  }

  if (fields.includes('conjugations') && _regenState?.conjugations) {
    result.conjugations = _regenState.conjugations;
    if (_regenState.gender) result.gender = _regenState.gender;
  }

  if (fields.includes('examples')) {
    const rows = document.querySelectorAll('#regen-examples-list .regen-example-row');
    result.examples = Array.from(rows).map(row => ({
      zh:      row.querySelector('[data-field="zh"]')?.value?.trim() || '',
      pinyin:  row.querySelector('[data-field="pinyin"]')?.value?.trim() || '',
      english: row.querySelector('[data-field="english"]')?.value?.trim() || '',
      de:      row.querySelector('[data-field="de"]')?.value?.trim() || '',
    })).filter(ex => ex.zh);
  }

  if (fields.includes('etymology') || fields.includes('compounds')) {
    const charGroups = document.querySelectorAll('#regen-chars-list .regen-char-group');
    result.characters = Array.from(charGroups).map(group => {
      const rawId = parseInt(group.dataset.charId);
      const charResult = {
        char:    group.dataset.char,
        char_id: isNaN(rawId) ? null : rawId,
      };
      if (fields.includes('other_meanings')) {
        const raw = group.querySelector('[data-field="other_meanings"]')?.value?.trim() || '';
        charResult.other_meanings = raw ? raw.split(',').map(s => s.trim()).filter(Boolean) : [];
      }
      if (fields.includes('etymology')) {
        charResult.etymology = group.querySelector('[data-field="etymology"]')?.value?.trim() || '';
      }
      if (fields.includes('compounds')) {
        const cpRows = group.querySelectorAll('.regen-compound-row');
        charResult.compounds = Array.from(cpRows).map(row => ({
          simplified: row.querySelector('[data-field="simplified"]')?.value?.trim() || '',
          pinyin:     row.querySelector('[data-field="pinyin"]')?.value?.trim() || '',
          meaning:    row.querySelector('[data-field="meaning"]')?.value?.trim() || '',
        })).filter(c => c.simplified);
      }
      return charResult;
    });
  }

  return result;
}

async function _applyRegenResult() {
  const { wordId, fields, containerId } = _regenState || {};
  if (!wordId) return;
  const applyBtn = document.getElementById('regen-btn-apply');
  const regenBtn = document.getElementById('regen-btn-regen');
  if (applyBtn) applyBtn.disabled = true;
  if (regenBtn) regenBtn.disabled = true;
  try {
    const result = _getRegenResultFromModal();
    const updated = await api('POST', `/api/word/${wordId}/apply-regen-result`, { fields, result });
    _closeRegenPreviewModal();
    if (wordDetails?.id === wordId) wordDetails = updated;
    const DEF_FIELDS = ['definition', 'definition_zh', 'definition_de', 'definition_fr', 'pos'];
    const isDefRegen = fields.some(f => DEF_FIELDS.includes(f));
    console.log('[apply] wordId=', wordId, '_currentWordId=', _currentWordId, 'fields=', fields, 'containerId=', containerId, 'isDefRegen=', isDefRegen);
    if (containerId === 'review-regen-all') {
      // Re-render all review side-panel sections
      renderNotesSection(null, updated.notes, wordId);
      renderWordAnalysis(null, updated, wordId);
      renderEtymologySection(null, updated, wordId);
      renderVocabDetail(null, updated.examples, wordId);
    } else if (containerId === 'wd-all' && _currentWordId === wordId) {
      updated.cards = wordDetails?.cards || [];
      renderWordDetail(updated);
    } else if (isDefRegen && _currentWordId === wordId) {
      // Definition/POS regen: full re-render is safe (header is always visible)
      updated.cards = wordDetails?.cards || [];
      renderWordDetail(updated);
    } else {
      // Section regen (notes/examples/etymology/compounds): targeted re-render to keep section open
      const target = document.getElementById(containerId);
      console.log('[apply] target=', target, 'containerId=', containerId);
      if (target) {
        if (isDefRegen) {
          const posEl = document.getElementById('wd-pos');
          if (posEl) { posEl.textContent = updated.pos || '—'; posEl.style.display = 'inline-block'; }
          const defEl = document.getElementById('wd-def');
          if (defEl) defEl.textContent = updated.definition ? `🇬🇧 ${updated.definition}` : '';
          const defZhEl = document.getElementById('wd-def-zh');
          if (defZhEl) { defZhEl.textContent = updated.definition_zh || ''; defZhEl.style.display = updated.definition_zh ? 'block' : 'none'; }
          const defDeEl = document.getElementById('wd-def-de');
          if (defDeEl) { defDeEl.textContent = updated.definition_de ? `🇩🇪 ${updated.definition_de}` : ''; defDeEl.style.display = updated.definition_de ? 'block' : 'none'; }
          const defFrEl = document.getElementById('wd-def-fr');
          if (defFrEl) { defFrEl.textContent = updated.definition_fr ? `🇫🇷 ${updated.definition_fr}` : ''; defFrEl.style.display = updated.definition_fr ? 'block' : 'none'; }
        } else if (fields.includes('notes'))            renderNotesSection(target, updated.notes, wordId);
        else if (fields.includes('examples'))           renderVocabDetail(target, updated.examples, wordId);
        else if (fields.includes('entry_etymology'))    renderEtymologySection(target, updated, wordId);
        else                                            renderWordAnalysis(target, updated, wordId);
        const body  = document.getElementById(containerId + '-body');
        const arrow = document.getElementById(containerId + '-body-arrow');
        console.log('[apply] body=', body, 'arrow=', arrow);
        if (body)  body.style.display = 'block';
        if (arrow) arrow.textContent = SECTION_ARROWS.open;
      }
    }
  } catch (e) {
    const modalErr = document.getElementById('regen-modal-error');
    if (modalErr) { modalErr.textContent = uiText('Apply failed:') + ' ' + e.message; modalErr.style.display = 'block'; }
    else showError(uiText('Apply failed:') + ' ' + e.message);
    if (applyBtn) applyBtn.disabled = false;
    if (regenBtn) regenBtn.disabled = false;
  }
}

async function _rerunRegen() {
  const { wordId, fields, containerId } = _regenState || {};
  if (!wordId) return;
  const regenBtn = document.getElementById('regen-btn-regen');
  const applyBtn = document.getElementById('regen-btn-apply');
  if (regenBtn) { regenBtn.disabled = true; holdWidth(regenBtn); regenBtn.textContent = '…'; }
  if (applyBtn) applyBtn.disabled = true;
  try {
    const preview = await api('POST', `/api/word/${wordId}/regenerate-fields`, { fields, preview: true });
    _regenState = { wordId, fields, containerId };
    _showRegenPreviewModal(preview);
  } catch (e) {
    showError(uiText('Regeneration failed:') + ' ' + e.message);
    if (regenBtn) { regenBtn.disabled = false; regenBtn.textContent = uiText('Regenerate'); }
    if (applyBtn) applyBtn.disabled = false;
  }
}

function renderVocabDetail(container, examples, wordId, lang) {
  const el = container ?? document.getElementById('examples-section');
  const items = examples ?? wordDetails?.examples ?? [];
  const wid = wordId ?? _getActiveWordId();
  const bodyId = el.id + '-body';
  const regenBtn = wid ? `<button class="field-regen-btn" onclick="event.stopPropagation();regenFields(${wid},['examples'],'${el.id}')" title="${uiText("Regenerate examples")}">↺</button>` : '';
  const html = items.length > 0
    ? items.map(ex => {
        let h = `<div class="example-item">`;
        h += `<div class="example-zh">${ex.example_zh || ''}</div>`;
        if (ex.example_pinyin) h += `<div class="example-pin">${ex.example_pinyin}</div>`;
        if (ex.example_de)     h += `<div class="example-de">${ex.example_de}</div>`;
        h += `</div>`;
        return h;
      }).join('')
    : `<div class="section-empty">—</div>`;
  const init = _sectionInit('examples');
  el.innerHTML =
    `<div class="section-label section-label-row section-toggle" onclick="toggleSection('${bodyId}')">` +
      `<span><span id="${bodyId}-arrow">${init.arrow}</span> ${uiText("Examples")}</span>${regenBtn}</div>` +
    `<div id="${bodyId}" ${init.attrs}>${html}</div>`;
  if (lang) el.dataset.lang = lang;
  el.querySelectorAll('.example-zh').forEach(node =>
    enableSentenceLookup(node, el.dataset.lang || currentCardLang()));
}

function renderNotesSection(container, notes, wordId, lang) {
  const el = container ?? document.getElementById('notes-section');
  const text = notes ?? card?.notes;
  const wid = wordId ?? _getActiveWordId();
  const bodyId = el.id + '-body';
  const regenBtn = wid ? `<button class="field-regen-btn" onclick="event.stopPropagation();regenFields(${wid},['notes'],'${el.id}')" title="${uiText("Regenerate notes")}">↺</button>` : '';
  const bodyContent = text
    ? `<div class="notes-body" lang="de">${renderMarkdown(text)}</div>`
    : `<div class="section-empty">—</div>`;
  const init = _sectionInit('notes');
  el.innerHTML =
    `<div class="section-label section-label-row section-toggle" onclick="toggleSection('${bodyId}')">` +
      `<span><span id="${bodyId}-arrow">${init.arrow}</span> ${uiText("Notes")}</span>${regenBtn}</div>` +
    `<div id="${bodyId}" ${init.attrs}>${bodyContent}</div>`;
  el.style.display = '';
  if (lang) el.dataset.lang = lang;
  bindWordTranslation(el.querySelector('.notes-body'), () => el.dataset.lang || currentCardLang());
}

// Word-origin section (issue #906) — Romance languages only.
//
// A French word has no characters to break down, so the Chinese "Word
// Analysis" block degenerates to a single row repeating the headword. This
// takes its place in the panel: entries.etymology, German prose written by the
// entry prompt (or the ↺ button here). Chinese entries render nothing —
// their etymology is per character and already lives inside Word Analysis.
function renderEtymologySection(container, wordData, wordId) {
  const el = container ?? document.getElementById('etymology-section');
  if (!el) return;
  const wd = wordData ?? wordDetails;
  if (_entryLang(wd) === 'zh') { el.innerHTML = ''; return; }

  const wid = wordId ?? _getActiveWordId();
  const regenBtn = wid
    ? `<button class="field-regen-btn" onclick="event.stopPropagation();regenFields(${wid},['entry_etymology'],'${el.id}')" title="${uiText("Regenerate etymology")}">↺</button>`
    : '';
  const text = (wd?.etymology || '').trim();
  const bodyId = el.id + '-body';
  const bodyContent = text
    ? `<div class="notes-body" lang="de">${renderMarkdown(text)}</div>`
    : `<div class="section-empty">—</div>`;
  const init = _sectionInit('analysis');
  el.innerHTML =
    `<div class="section-label section-label-row section-toggle" onclick="toggleSection('${bodyId}')">` +
      `<span><span id="${bodyId}-arrow">${init.arrow}</span> ${uiText("Etymology")}</span>${regenBtn}</div>` +
    `<div id="${bodyId}" ${init.attrs}>${bodyContent}</div>`;
  el.style.display = '';
  bindWordTranslation(el.querySelector('.notes-body'), () => _entryLang(wd));
}

// Which language an entry belongs to. Word detail passes the entry row (which
// carries `lang`); during review the fetch for /api/word/{id} may not have
// landed yet, so fall back to the current card's deck language.
function _entryLang(wordData) {
  return wordData?.lang || currentCardLang() || 'zh';
}

// #1283: frequency rank in the vocab box's corner — lower = more common.
// Chinese (SUBTLEX-CH) and Spanish/French (lemma rank, #1386, #1717) have ranks; frequency_rank arrives with /api/word/{id}.
function renderWordFreq() {
  const el = document.getElementById('word-freq');
  if (!el) return;
  const show = !!wordDetails && wordDetails.id === card?.word_id && _hasFrequencyRanks(_entryLang(wordDetails));
  el.hidden = !show;
  if (show) el.textContent = wordDetails.frequency_rank ? `${uiText('Rank')} #${wordDetails.frequency_rank}` : uiText('Rank: unlisted');
}

// Verb conjugation section (issue #596) — French & future conjugating
// languages. wordData.conjugations rows come pre-ordered by position; group
// them back into per-tense cards (person '' = impersonal form, e.g. participle).
// #1499: which tense to open in review mode. Hint ("Indefinido · 3. Sg." -> "Indefinido")
// wins; else the tense whose form (longest) appears in the sentence; else null.
function _conjOpenTense(tenses, byTense, hint, sentenceText) {
  const toks = s => String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .split(/[^a-z]+/).filter(x => x && x !== 'de' && x !== 'del');
  const hintPart = String(hint || '').split(' · ')[0].trim();
  const hTok = toks(hintPart);
  if (hTok.length) {
    let best = null, bestExtra = Infinity;
    for (const t of tenses) {
      const set = new Set(toks(t));
      if (!hTok.every(x => set.has(x))) continue;
      const extra = set.size - hTok.length;
      if (extra < bestExtra) { best = t; bestExtra = extra; }
    }
    if (best !== null) return best;
  }
  const text = String(sentenceText || '').toLowerCase();
  if (text) {
    let best = null, bestLen = 0;
    for (const t of tenses) {
      for (const c of (byTense.get(t) || [])) {
        const f = String(c.form || '').toLowerCase().trim();
        if (!f || f.length <= bestLen) continue;
        const esc = f.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        if (new RegExp('(^|[^\\p{L}])' + esc + '(?=$|[^\\p{L}])', 'iu').test(text)) {
          best = t; bestLen = f.length;
        }
      }
    }
    if (best !== null) return best;
  }
  return null;
}

function renderConjugationSection(container, wordData) {
  const el = container ?? document.getElementById('conjugation-section');
  if (!el) return;
  const conj = (wordData ?? wordDetails)?.conjugations || [];
  if (!conj.length) { el.innerHTML = ''; return; }
  const tenses = [];
  const byTense = new Map();
  conj.forEach(c => {
    if (!byTense.has(c.tense)) { byTense.set(c.tense, []); tenses.push(c.tense); }
    byTense.get(c.tense).push(c);
  });
  const bodyId = el.id + '-body';
  // #1340: one collapsible <details> per tense, only one is open.
  // #1499: in review mode that is the tense the current sentence/form card uses; else the first.
  let openT = tenses[0];
  if (!container) {
    let hint = (typeof sentence !== 'undefined' && sentence?.grammar_hint) || '';
    const wz = (typeof card !== 'undefined' && card?.word_zh) || '';
    if (!hint && wz.includes(' · ')) hint = wz.slice(wz.indexOf(' · ') + 3);
    const text = (typeof sentence !== 'undefined' && sentence?.sentence_zh) || '';
    openT = _conjOpenTense(tenses, byTense, hint, text) ?? tenses[0];
  }
  // #1537: red dot = this form deviates from the regular formation.
  const irrDot = c => c.irregular
    ? '<span class="conj-irr-dot" title="unregelmäßig"></span>' : '';
  const cell = c => !c ? '<div class="conj-cell"></div>' :
    `<div class="conj-cell"><span class="conj-person">${_escHtml(c.person)}</span>` +
    `<span class="conj-form">${_escHtml(c.form)}${irrDot(c)}</span></div>`;
  const cards = tenses.map((t, i) => {
    const list = byTense.get(t);
    let body;
    // #1547: the imperative has no yo — pad it so it uses the same two columns.
    const grid = (list.length === 5 && list.every(c => c.person) && /^imperativ/i.test(t))
      ? [null, ...list] : list;
    if (grid.length === 6 && grid.every(c => !c || c.person)) {
      // Row i: singular person i on the left, plural person i+3 on the right.
      const pairs = [0, 1, 2].map(k => cell(grid[k]) + cell(grid[k + 3])).join('');
      body = `<div class="conj-pairs">${pairs}</div>`;
    } else {
      body = list.map(c =>
        c.person
          ? `<div class="conj-row"><span class="conj-person">${_escHtml(c.person)}</span><span class="conj-form">${_escHtml(c.form)}${irrDot(c)}</span></div>`
          : `<div class="conj-row"><span class="conj-form">${_escHtml(c.form)}${irrDot(c)}</span></div>`
      ).join('');
    }
    const preview = list.map(c => _escHtml(c.form)).join(' · ');
    return `<details class="conj-tense"${t === openT ? ' open' : ''}>` +
      `<summary class="conj-tense-head"><span class="conj-tense-title">${_escHtml(t)}${list.some(c => c.irregular) ? '<span class="conj-irr-dot" title="unregelmäßige Formen"></span>' : ''}</span>` +
      `<span class="conj-tense-preview">${preview}</span><span class="conj-chevron">›</span></summary>` +
      `<div class="conj-tense-body">${body}</div></details>`;
  }).join('');
  const init = _sectionInit('conjugation');
  el.innerHTML =
    `<div class="section-label section-toggle" onclick="toggleSection('${bodyId}')">` +
      `<span id="${bodyId}-arrow">${init.arrow}</span> ${uiText("Conjugation")}</div>` +
    `<div id="${bodyId}" ${init.attrs}><div class="conj-list">${cards}</div></div>`;
}

// Noun/adjective inflection section (issue #805) — plural, gender agreement.
// Chinese entries never have wordData.gender or .inflections, so this section
// is simply absent for them. wordData.inflections rows come pre-ordered by
// position, shaped like conjugations ({paradigm, slot, form}); group them
// back into per-dimension cards (e.g. paradigm='nombre'/'genre').
const GENDER_LABELS = { m: 'masculine', f: 'feminine', mf: 'masculine/feminine' };

function renderInflectionSection(container, wordData) {
  const el = container ?? document.getElementById('inflection-section');
  if (!el) return;
  const wd = wordData ?? wordDetails;
  const inflections = wd?.inflections || [];
  const gender = wd?.gender;
  if (!inflections.length && !gender) { el.innerHTML = ''; return; }

  let genderRow = '';
  if (gender) {
    genderRow = `<div class="conj-row"><span class="conj-person">${uiText("Gender")}</span>` +
      `<span class="conj-form">${GENDER_LABELS[gender] || gender}</span></div>`;
  }

  const paradigms = [];
  const byParadigm = new Map();
  inflections.forEach(f => {
    if (!byParadigm.has(f.paradigm)) { byParadigm.set(f.paradigm, []); paradigms.push(f.paradigm); }
    byParadigm.get(f.paradigm).push(f);
  });
  const cards = paradigms.map(p => {
    const rows = byParadigm.get(p).map(f =>
      f.slot
        ? `<div class="conj-row"><span class="conj-person">${f.slot}</span><span class="conj-form">${f.form}</span></div>`
        : `<div class="conj-row"><span class="conj-form">${f.form}</span></div>`
    ).join('');
    return `<div class="conj-tense-card"><div class="conj-tense-name">${p}</div>${rows}</div>`;
  }).join('');

  const bodyId = el.id + '-body';
  const genderCard = genderRow ? `<div class="conj-tense-card">${genderRow}</div>` : '';
  const init = _sectionInit('inflection');
  el.innerHTML =
    `<div class="section-label section-toggle" onclick="toggleSection('${bodyId}')">` +
      `<span id="${bodyId}-arrow">${init.arrow}</span> ${uiText("Inflection")}</div>` +
    `<div id="${bodyId}" ${init.attrs}><div class="conj-grid">${genderCard}${cards}</div></div>`;
}

function renderWordAnalysis(container, wordData, wordId) {
  const el = container ?? document.getElementById('word-analysis-section');
  const wd = wordData ?? wordDetails;
  // Chinese-only block (issue #906): character breakdown, measure words and
  // component words are all 汉字 machinery. For a French/Spanish entry it
  // rendered one row repeating the headword — renderEtymologySection() takes
  // this slot instead.
  if (_entryLang(wd) !== 'zh') { el.innerHTML = ''; return; }
  const nt = wd?.note_type ?? card?.note_type;
  const isMultiWord = nt === 'sentence' || nt === 'chengyu' || nt === 'expression';
  const prefix = el.id;
  const bodyId = prefix + '-body';

  // Build word groups for all note types
  let wordGroups = [];
  if (isMultiWord) {
    wordGroups = wd?.components || [];
    // chengyu/sentence with no components: fall back to characters linked directly to the entry
    if (wordGroups.length === 0 && wd?.characters?.length > 0) {
      wordGroups = [{
        id: wd.id,
        word_zh:       wd.word_zh    || card?.word_zh,
        pinyin:        wd.pinyin     || card?.pinyin,
        hsk_level:     wd.hsk_level  || card?.hsk_level,
        definition:    wd.definition || card?.definition,
        measure_words: wd.measure_words || [],
        characters:    wd.characters || [],
      }];
    }
  } else if (wd?.components?.length > 0) {
    // New-format vocabulary: word_analyses stored as components (each with own characters)
    wordGroups = wd.components;
  } else if (wd) {
    // Old-format vocabulary: characters linked directly to the entry
    wordGroups = [{
      id: wd.id,
      word_zh:       wd.word_zh    || card?.word_zh,
      pinyin:        wd.pinyin     || card?.pinyin,
      hsk_level:     wd.hsk_level  || card?.hsk_level,
      definition:    wd.definition || card?.definition,
      measure_words: wd.measure_words || [],
      characters:    wd.characters || [],
    }];
  }

  const wid = wordId ?? _getActiveWordId();
  const regenBtnWA = wid ? `<button class="field-regen-btn" onclick="event.stopPropagation();regenFields(${wid},['etymology','compounds','other_meanings'],'${el.id}')" title="Regenerate etymology, compounds &amp; meanings">↺</button>` : '';
  const parentWid = wid;  // the map below shadows `wid` with the component id

  const initWA = _sectionInit('analysis', 'wa-list');
  if (wordGroups.length === 0) {
    el.innerHTML =
      `<div class="section-label section-label-row section-toggle" onclick="toggleSection('${bodyId}')">` +
        `<span><span id="${bodyId}-arrow">${initWA.arrow}</span> Word Analysis</span>${regenBtnWA}</div>` +
      `<div id="${bodyId}" ${initWA.attrs}><div class="section-empty">—</div></div>`;
    return;
  }

  const wordCards = wordGroups.map((comp, idx) => {
    const wid = comp.id;
    const charBodyId = `${prefix}-wa-${idx}`;

    // Header: word (clickable to Browse) + pinyin + HSK + definition
    const zhSpan = wid
      ? `<span class="wa-word-zh wa-browse-link" onclick="openWordDetail(${wid})">${comp.word_zh || ''}</span>`
      : `<span class="wa-word-zh">${comp.word_zh || ''}</span>`;
    let header = zhSpan;
    if (comp.pinyin)     header += `<span class="wa-word-pin">${comp.pinyin}</span>`;
    if (comp.hsk_level)  header += `<span class="wa-hsk-badge">HSK ${comp.hsk_level}</span>`;
    const compDef = comp.definition || (() => {
      try { const m = JSON.parse(comp.characters?.[0]?.other_meanings || '[]'); return m.slice(0, 2).join('; '); }
      catch { return ''; }
    })();
    if (compDef) header += `<span class="wa-word-def">${compDef}</span>`;

    // Measure words row
    let mwHtml = '';
    const mw = comp.measure_words || [];
    if (mw.length) {
      const items = mw.map(m =>
        `<span class="wa-mw-item">${m.measure_zh}` +
        (m.pinyin ? ` <span class="wa-mw-pin">${m.pinyin}</span>` : '') +
        (m.meaning ? ` <span class="wa-mw-meaning">${m.meaning}</span>` : '') +
        `</span>`
      ).join('');
      mwHtml = `<div class="wa-measure-row"><span class="wa-rel-label">量词</span>${items}</div>`;
    }

    // Characters body (collapsed sub-toggle)
    const chars = comp.characters || [];
    let charBody = '';
    if (chars.length) {
      charBody = chars.map(c => {
        const charEsc = (c.char || '').replace(/'/g, "\\'");
        const pinEsc  = (c.pinyin || '').replace(/'/g, "\\'");
        let right = '';
        if (c.pinyin) right += `<span class="wa-char-pin">${c.pinyin}</span>`;
        const charMeaning = c.meaning_in_context || (() => {
          try { const m = JSON.parse(c.other_meanings || '[]'); return m.slice(0, 2).join('; '); }
          catch { return ''; }
        })();
        if (charMeaning) right += `<span class="wa-char-ctx">${charMeaning}</span>`;
        if (c.compounds?.length) {
          const cps = c.compounds.map(cp => {
            const highlightedZh = (cp.compound_zh || '').split('').map(ch =>
              ch === c.char ? `<span class="wa-compound-hl">${ch}</span>` : ch
            ).join('');
            const zhEsc = (cp.compound_zh || '').replace(/'/g, "\\'");
            const pinEsc = (cp.pinyin || '').replace(/'/g, "\\'");
            const meanEsc = (cp.meaning || '').replace(/'/g, "\\'");
            return `<span class="wa-compound-item wa-compound-clickable" onclick="event.stopPropagation();openQuickAddMenu(event,'${zhEsc}','${pinEsc}','${meanEsc}')">${highlightedZh}` +
              (cp.pinyin ? ` <span class="wa-compound-pin">${cp.pinyin}</span>` : '') +
              (cp.meaning ? ` <span class="wa-compound-meaning">${cp.meaning}</span>` : '') +
              `</span>`;
          }).join('');
          right += `<div class="wa-compounds">${cps}</div>`;
        }
        if (c.etymology) right += `<div class="wa-char-etym">${c.etymology}</div>`;
        const tradHtml = (c.traditional && c.traditional !== c.char)
          ? `<span class="wa-char-trad">${c.traditional}</span>`
          : '';
        return `<div class="wa-char-row" onclick="openHanziRegenModal(${c.char_id},'${charEsc}','${pinEsc}',true)">` +
          `<span class="wa-char-zh-col"><span class="wa-char-zh">${c.char}</span>${tradHtml}</span>` +
          `<div class="wa-char-right">${right}</div>` +
          `</div>`;
      }).join('');
    }

    const hasChars = charBody.length > 0;
    return `<div class="wa-word-card">` +
      `<div class="wa-word-header">${header}</div>` +
      (mwHtml ? `<div class="wa-word-extra">${mwHtml}</div>` : '') +
      (hasChars ? `<div class="wa-chars-list">${charBody}</div>` : '') +
      ((!hasChars && chars.length === 0 && parentWid)
        ? `<div class="wa-chars-missing"><button class="wa-gen-btn" onclick="event.stopPropagation();regenFields(${parentWid},['etymology','compounds','other_meanings'],'${el.id}')">${uiText("Generate analysis")}</button></div>`
        : '') +
      `</div>`;
  }).join('');

  el.innerHTML =
    `<div class="section-label section-label-row section-toggle" onclick="toggleSection('${bodyId}')">` +
      `<span><span id="${bodyId}-arrow">${initWA.arrow}</span> Word Analysis</span>${regenBtnWA}</div>` +
    `<div id="${bodyId}" ${initWA.attrs}>${wordCards}</div>`;
}

function _callRenderWordAnalysis() {
  // Two mutually exclusive renderers share this slot in the review panel:
  // Word Analysis for Chinese, Etymology for everything else (#906). Both are
  // called; each one clears itself for the language it doesn't serve.
  renderWordAnalysis();
  renderEtymologySection();
}

// ── Quick-add compound word to tomorrow's Daily deck ────────────────────────

let _quickAddMenu = null;

function openQuickAddMenu(event, wordZh, pinyin, meaning) {
  closeQuickAddMenu();

  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  const tomorrowStr = String(tomorrow.getMonth() + 1).padStart(2, '0') + '-' + String(tomorrow.getDate()).padStart(2, '0');

  const menu = document.createElement('div');
  menu.id = 'quick-add-menu';
  menu.className = 'quick-add-menu';
  const wEsc = wordZh.replace(/'/g, "\\'");
  const pEsc = pinyin.replace(/'/g, "\\'");
  const mEsc = meaning.replace(/'/g, "\\'");
  menu.innerHTML =
    `<div class="qa-word">${wordZh}` +
      (pinyin ? ` <span class="qa-pin">${pinyin}</span>` : '') +
    `</div>` +
    (meaning ? `<div class="qa-meaning">${meaning}</div>` : '') +
    `<button class="qa-add-btn qa-save-btn" onclick="doSaveWord('${wEsc}','${pEsc}','${mEsc}',this)">${uiText("★ Save for later")}</button>` +
    `<div class="qa-deck-label">or add now to daily::${tomorrowStr}</div>` +
    `<button class="qa-add-btn" onclick="doQuickAdd('${wEsc}',this)">+ Add to Daily deck</button>`;

  document.body.appendChild(menu);
  _quickAddMenu = menu;

  // Position near the click
  const x = Math.min(event.clientX, window.innerWidth - 220);
  const y = event.clientY + 8;
  menu.style.left = x + 'px';
  menu.style.top = y + 'px';
  motionOrigin(menu, event);

  // Close on outside click
  setTimeout(() => document.addEventListener('click', closeQuickAddMenu, { once: true }), 0);
}

function closeQuickAddMenu() {
  if (_quickAddMenu) {
    motionRemove(_quickAddMenu);
    _quickAddMenu = null;
  }
}

async function doSaveWord(wordZh, pinyin, meaning, btn) {
  btn.disabled = true;
  btn.textContent = '…';
  try {
    // Same reasoning as doQuickAdd: the word came out of a card, so it is
    // staged in that card's language's Saved deck (#726).
    const result = await api('POST', '/api/save-word',
                             { word_zh: wordZh, pinyin, meaning, lang: currentCardLang() });
    closeQuickAddMenu();
    const msgs = {
      saved:            `★ "${wordZh}" saved for later`,
      already_saved:    `"${wordZh}" is already saved`,
      exists_elsewhere: `"${wordZh}" is already in a deck`,
    };
    showQuickAddBanner(msgs[result.status] || '★ Saved', result.status !== 'saved');
  } catch (e) {
    btn.disabled = false;
    btn.textContent = uiText('★ Save for later');
    showError(e.message || uiText('Failed to save word'));
  }
}

// pinyin/meaning are no longer passed: DeepSeek writes every field itself (#643).
function doQuickAdd(wordZh, btn) {
  btn.disabled = true;
  btn.textContent = '…';
  // The menu closes immediately — generation takes ~30s in the background and
  // reports through the banner, so reviewing is never blocked (#643).
  closeQuickAddMenu();
  showQuickAddBanner(`⏳ Generating entry for "${wordZh}"…`, true);
  // The word was long-pressed inside a card, so it belongs to that card's
  // language — never to whatever tab the home page happens to be on (#726).
  addWordViaAi(wordZh, 'tomorrow', (state, text, deckPath) => {
    if (state === 'running') return;
    // 'idle' (#888): the "already in your collection" confirmation was
    // cancelled — nothing happened, so just clear the "Generating…" banner
    // rather than reporting either success or failure.
    if (state === 'idle') {
      hideQuickAddBanner();
      return;
    }
    showQuickAddBanner(
      state === 'done' ? `✓ "${wordZh}" added to ${deckPath}` : `❌ "${wordZh}": ${text}`,
      state !== 'done');
  }, currentCardLang());
}

function showQuickAddBanner(msg, isInfo) {
  let el = document.getElementById('quick-add-banner');
  if (!el) {
    el = document.createElement('div');
    el.id = 'quick-add-banner';
    el.className = 'quick-add-banner';
    document.body.appendChild(el);
  }
  el.textContent = msg;
  el.className = 'quick-add-banner' + (isInfo ? ' qa-info' : ' qa-success');
  el.style.display = 'block';
  clearTimeout(el._hideTimer);
  el._hideTimer = setTimeout(() => { el.style.display = 'none'; }, 3500);
}

function hideQuickAddBanner() {
  const el = document.getElementById('quick-add-banner');
  if (!el) return;
  clearTimeout(el._hideTimer);
  el.style.display = 'none';
}

// ── Add a word from the header (#627) ───────────────────────────────────────
// Type a Chinese word → DeepSeek writes a full de-zh-bot style entry → it lands
// in today's Daily deck, due today. Generation takes ~30s, so the request only
// returns a job id and we poll for the outcome.

// Generation takes ~30s but the request returns a job id immediately, so the
// input never blocks: each submitted word becomes a queue entry that polls its
// own job while the user types the next one (#636).
let _addWordQueue = [];             // [{key, wordZh, state, text}]
let _addWordSeq = 0;
// Which language the next word is added in (#726). Set from the home page's
// active tab each time the modal opens, then switchable per word: adding one
// French word should not mean leaving the Chinese tab and coming back.
let _addWordLang = 'zh';

// Placeholder + hint lead per language — the backend rejects the wrong script
// outright, so the box has to say which one it wants.
const _ADD_WORD_PROMPTS = {
  zh: { placeholder: '新词…' },
  fr: { placeholder: 'Nouveau mot…' },
  en: { placeholder: 'New word…' },
  es: { placeholder: 'Nueva palabra…' },
};

// Where the next word goes (T63): 'today' (due in today's review) or 'list'
// (★ List, suspended). Default: ★ List for the owner and in single-user mode
// (#715, Daniel's workflow); "Study today" for members, who have no Browse
// habit and must see added words in a review. The last choice is remembered in
// localStorage 'addWordTarget' (account data, cleared by T42 on account change).
const _ADD_WORD_HINTS = {
  today: "AI writes the entry. The word is in today's review.",
  list:  'AI writes the entry and saves it to your ★ List.',
};
function _defaultAddWordTarget(account, stored) {
  if (stored === 'today' || stored === 'list') return stored;
  return (account && !account.is_owner) ? 'today' : 'list';
}
let _addWordTarget = 'list';

function setAddWordTarget(target, remember = true) {
  if (target !== 'today' && target !== 'list') return;
  _addWordTarget = target;
  if (remember) {
    try { localStorage.setItem('addWordTarget', target); } catch (_) { /* private mode */ }
  }
  document.querySelectorAll('#add-word-target .awt-btn').forEach(b => {
    const on = b.dataset.target === target;
    b.classList.toggle('awt-active', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  const hint = document.getElementById('add-word-hint');
  if (hint) hint.textContent = _ADD_WORD_HINTS[target];
}

function setAddWordLang(lang) {
  _addWordLang = lang;
  const p = _ADD_WORD_PROMPTS[lang] || _ADD_WORD_PROMPTS.zh;
  const input = document.getElementById('add-word-input');
  input.placeholder = p.placeholder;
  _renderAddWordLangs();
  input.focus();
}

function _renderAddWordLangs() {
  const el = document.getElementById('add-word-langs');
  if (!el) return;
  // One language in use → no picker at all, exactly as before #726.
  if (_availableLangs.length <= 1) { el.innerHTML = ''; return; }
  el.innerHTML = _availableLangs.map(l => {
    const label = _LANG_TAB_LABELS[l] || l;
    const active = l === _addWordLang ? ' lang-tab-active' : '';
    return `<button class="lang-tab${active}" onclick="setAddWordLang('${l}')">${label}</button>`;
  }).join('');
}

// ── Header search box (#1055) ────────────────────────────────────────────────
//
// Took over the header slot that held ＋ (#829/#958). Meeting a word, the
// first question is usually "do I already have this one?" — and answering it
// meant leaving whatever screen he was on for Browse. So: type here, hit the
// vocabulary; a hit opens the full entry, a miss (or a whole sentence) goes to
// the AI dictionary. Adding is still one row down in the panel, so the phone
// entry point #829 was written for is not lost.

let _headerSearchTimer = null;
let _headerSearchSeq = 0;      // guards against a slow earlier request landing last
let _headerSearchRows = [];    // the matched entries currently drawn
let _headerSearchActive = -1;  // keyboard cursor across rows + actions

// Same rule as the ＋ this replaced (#829): during review the word was picked
// out of the card in front of him, so that card's language wins — the home
// page's tab is irrelevant there.
// A language picked in the flag selector wins over that (#1384).
function _headerSearchLang() {
  try {
    const stored = localStorage.getItem('headerSearchLang');
    if (stored && _availableLangs.includes(stored)) return stored;
  } catch (e) { /* storage unavailable: fall through */ }
  return _currentView === 'review' ? currentCardLang() : activeLang();
}

const _HS_FLAGS = { zh: '🇨🇳', fr: '🇫🇷', es: '🇪🇸', en: '🇬🇧' };

// Flag picker (#1384): only shown with more than one language.
function _renderHeaderSearchLang() {
  const select = document.getElementById('header-search-lang');
  const wrap = document.getElementById('header-search-wrap');
  if (!select || !wrap) return;
  if (_availableLangs.length <= 1) {
    select.hidden = true;
    wrap.classList.remove('hs-has-lang');
    return;
  }
  select.replaceChildren();
  for (const l of _availableLangs) {
    const opt = document.createElement('option');
    opt.value = l;
    opt.textContent = _HS_FLAGS[l] || l.toUpperCase();
    opt.title = _LANG_TAB_LABELS[l] || l;
    select.appendChild(opt);
  }
  select.value = _headerSearchLang();
  select.hidden = false;
  wrap.classList.add('hs-has-lang');
}

// Clear button (#1384): visible only while the field has text.
function _updateHeaderSearchClear() {
  const input = _headerSearchInput();
  const btn = document.getElementById('header-search-clear');
  if (input && btn) btn.hidden = !input.value;
  const send = document.getElementById('hs-send');
  if (input && send) send.disabled = !input.value.trim();
}

// ── Composer tool row (#1403): model pill, mic, keyboard offset ─────────────
// Model for dictionary lookups; '' = the server default (first entry).
function _hsModel() {
  try {
    const m = localStorage.getItem('dictModel') || '';
    return KNOWLEDGE_CHAT_MODELS.some(x => x[0] === m) ? m : '';
  } catch (e) { return ''; }
}
function _hsModelShort(id) {
  const m = KNOWLEDGE_CHAT_MODELS.find(x => x[0] === id) || KNOWLEDGE_CHAT_MODELS[0];
  return m[1].split(' — ')[0];
}
function _renderHsModel() {
  const sel = document.getElementById('hs-model');
  const label = document.getElementById('hs-model-label');
  if (!sel || !label) return;
  const cur = _hsModel() || KNOWLEDGE_CHAT_MODELS[0][0];
  if (!sel.options.length) {
    for (const [id, name] of KNOWLEDGE_CHAT_MODELS) {
      const o = document.createElement('option');
      o.value = id; o.textContent = name;
      sel.appendChild(o);
    }
  }
  sel.value = cur;
  label.textContent = _hsModelShort(cur);
  // Members always get the server's allowed model (limits.effective_model):
  // a picker that changes nothing would only confuse.
  const pill = sel.closest('.hs-model-pill');
  if (pill) pill.hidden = typeof _isOwnerAccount === 'function' && !_isOwnerAccount();
}

// Dictation: browser speech recognition in German (lookups are typed in
// German most of the time). Without it, focus the field so the keyboard's own
// dictation key is one tap away.
let _hsRecog = null;
function _hsToggleMic() {
  const btn = document.getElementById('hs-mic');
  const input = _headerSearchInput();
  if (_hsRecog) { _hsRecog.stop(); return; }
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { input.focus(); return; }
  const r = new SR();
  r.lang = 'de-DE';
  r.interimResults = true;
  r.continuous = false;
  const before = input.value ? input.value.replace(/\s*$/, ' ') : '';
  r.onresult = (ev) => {
    let t = '';
    for (const res of ev.results) t += res[0].transcript;
    input.value = before + t;
    _updateHeaderSearchClear();
  };
  r.onend = () => {
    _hsRecog = null;
    btn.classList.remove('listening');
    if (input.value.trim()) onHeaderSearchInput();
  };
  r.onerror = (ev) => { if (ev.error !== 'aborted' && ev.error !== 'no-speech') showError(uiText('Dictation failed:') + ' ' + ev.error); };
  _hsRecog = r;
  btn.classList.add('listening');
  try { r.start(); } catch (e) { _hsRecog = null; btn.classList.remove('listening'); }
}

// #1866: height of the on-screen keyboard, 0 without one. Only a focused text
// field can have a keyboard, and iOS sometimes reports a bogus viewport height
// (0 in the background): such values pushed Show Answer off the screen for good.
function _keyboardInset() {
  const vv = window.visualViewport;
  if (!vv || !_shellIsTextField(document.activeElement)) return 0;
  const kb = window.innerHeight - vv.height - vv.offsetTop;
  return kb > 60 && kb < window.innerHeight * 0.75 ? Math.round(kb) : 0;
}

// Keeps the composer directly above the on-screen keyboard (iOS leaves
// position:fixed elements behind it) and publishes its height for the page
// padding, mini player and dictionary sheet.
function _hsLayout() {
  const wrap = document.getElementById('header-search-wrap');
  const root = document.documentElement.style;
  const kb = _keyboardInset();
  root.setProperty('--kb-offset', `${kb}px`);
  if (!wrap || wrap.closest('#ra-fs-search-slot')) return;
  // Mid-morph (#1869) the box is not its real size: don't publish it every frame.
  if (document.body.classList.contains('hs-morphing')) return;
  const rect = wrap.getBoundingClientRect();
  if (!rect.height) return;  // composer hidden (phones, Ask view, #1763): nothing to measure
  const h = window.innerHeight - kb - rect.top;
  if (h > 40) root.setProperty('--search-bar-h', `${Math.round(h)}px`);
}

function _headerSearchInput() { return document.getElementById('header-search-input'); }
function _headerSearchPanelEl() { return document.getElementById('header-search-panel'); }

function closeHeaderSearchPanel() {
  const panel = _headerSearchPanelEl();
  // The rows stay for the fade-out (#1951); the next render replaces them.
  if (panel) panel.style.display = 'none';
  _headerSearchRows = [];
  _headerSearchActive = -1;
}

function _hsRowEls() {
  const panel = _headerSearchPanelEl();
  if (!panel || panel.style.display === 'none') return [];
  return Array.from(panel.querySelectorAll('.hs-row, .hs-action'));
}

function _hsSetActive(idx) {
  const els = _hsRowEls();
  if (!els.length) return;
  _headerSearchActive = (idx + els.length) % els.length;
  els.forEach((el, i) => el.classList.toggle('hs-row-active', i === _headerSearchActive));
  els[_headerSearchActive].scrollIntoView({ block: 'nearest' });
}

// Everything here is built with createElement + textContent, never innerHTML:
// the rows carry his own vocabulary and the raw query string.
function _hsRow(cls, parts, onClick) {
  const row = document.createElement('div');
  row.className = cls;
  for (const [spanCls, text] of parts) {
    if (!text) continue;
    const span = document.createElement('span');
    span.className = spanCls;
    span.textContent = text;
    row.appendChild(span);
  }
  row.onclick = onClick;
  return row;
}

function _renderHeaderSearchPanel(q, words) {
  const panel = _headerSearchPanelEl();
  if (!panel) return;
  panel.replaceChildren();
  _headerSearchRows = words;
  _headerSearchActive = -1;

  if (!words.length) {
    const msg = document.createElement('div');
    msg.className = 'hs-msg';
    msg.textContent = uiText('Not in your vocabulary');
    panel.appendChild(msg);
  }
  for (const w of words) {
    const def = w.definition_de || w.definition || w.definition_zh || '';
    panel.appendChild(_hsRow('hs-row', [
      ['hs-word', w.word_zh],
      ['hs-pinyin', w.pinyin],
      ['hs-def', def],
    ], () => { closeHeaderSearchPanel(); openWordDetail(w.id); }));
  }

  // Offline both actions are an AI call away and can only fail (#612) — the
  // same reason the ＋ used to hide itself there. Searching still works.
  if (!_offlineMode) {
    panel.appendChild(_hsRow('hs-action', [['hs-def', uiLanguage() === 'de' ? `📖 „${q}“ nachschlagen` : '📖 Look up "' + q + '"']],
                             () => headerSearchLookup(q)));
    // Kept on purpose: the header ＋ was the only add-word entry point on a
    // phone (#829/#958, ⌘A helps nobody there), so replacing it with a search
    // box must not take adding away.
    panel.appendChild(_hsRow('hs-action', [['hs-def', uiLanguage() === 'de' ? `＋ „${q}“ zur ★-Liste hinzufügen` : '＋ Add "' + q + '" to ★ List']],
                             () => headerSearchAdd(q, 'list')));
    // #1686: same entry point, other destinations.
    panel.appendChild(_hsRow('hs-action', [['hs-def', uiLanguage() === 'de' ? `＋ „${q}“ für heute hinzufügen` : '＋ Add "' + q + '" to Today']],
                             () => headerSearchAdd(q, 'today')));
    panel.appendChild(_hsRow('hs-action', [['hs-def', uiLanguage() === 'de' ? `＋ „${q}“ für morgen hinzufügen` : '＋ Add "' + q + '" to Tomorrow']],
                             () => headerSearchAdd(q, 'tomorrow')));
  }
  panel.style.display = 'block';
}

function onHeaderSearchInput() {
  clearTimeout(_headerSearchTimer);
  const q = _headerSearchInput().value.trim();
  if (!q) { closeHeaderSearchPanel(); return; }
  _headerSearchTimer = setTimeout(async () => {
    // Typing fast, an earlier request can land after a later one and paint a
    // stale answer over the current query — so only the newest reply renders.
    const seq = ++_headerSearchSeq;
    try {
      const url = '/api/word-search?q=' + encodeURIComponent(q)
                + '&lang=' + _headerSearchLang() + '&limit=8';
      const res = await api('GET', url);
      if (seq !== _headerSearchSeq) return;
      _renderHeaderSearchPanel(q, res.words || []);
    } catch (e) {
      if (seq !== _headerSearchSeq) return;
      showError(uiText('Search failed:') + ' ' + e.message);
    }
  }, 250);
}

function onHeaderSearchKey(e) {
  if (e.key === 'Escape') {
    // #1321: with the suggestion panel closed, Escape dismisses the dictionary
    // popup first; the panel (if open) still closes on its own first.
    const panel = _headerSearchPanelEl();
    const panelOpen = panel && panel.style.display === 'block';
    if (!panelOpen && document.body.classList.contains('dict-result-open')) {
      closeDictResultModal();
      return;
    }
    closeHeaderSearchPanel();
    _headerSearchInput().blur();
    return;
  }
  const els = _hsRowEls();
  if (e.key === 'ArrowDown' && els.length) { e.preventDefault(); _hsSetActive(_headerSearchActive + 1); return; }
  if (e.key === 'ArrowUp'   && els.length) { e.preventDefault(); _hsSetActive(_headerSearchActive - 1); return; }
  if (e.key !== 'Enter') return;
  e.preventDefault();
  headerSearchSubmit();
}

// Enter and the composer's send button (#1403) do the same thing.
function headerSearchSubmit() {
  const els = _hsRowEls();
  if (_headerSearchActive >= 0 && els[_headerSearchActive]) { els[_headerSearchActive].click(); return; }
  const q = _headerSearchInput().value.trim();
  if (!q) return;
  // Nothing picked: an exact word_zh match is the one unambiguous case, so it
  // opens. Anything else — a partial match, a definition hit, a sentence — is
  // a question for the dictionary, not a guess at which row he meant.
  const exact = _headerSearchRows.find(w => w.word_zh === q);
  if (exact) { closeHeaderSearchPanel(); openWordDetail(exact.id); return; }
  if (!_offlineMode) headerSearchLookup(q);
}

function headerSearchAdd(q, day = 'list') {
  closeHeaderSearchPanel();
  _headerSearchInput().value = '';
  _updateHeaderSearchClear();
  showQuickAddBanner('Generating "' + q + '"…', true);
  addWordViaAi(q, day, (state, text, deckPath) => {
    // 'idle' is the cancelled "already in your collection" confirmation
    // (#888) — nothing happened, so say nothing.
    if (state === 'running' || state === 'idle') return;
    if (state === 'error') { showError('"' + q + '": ' + text); return; }
    showQuickAddBanner('✓ "' + q + '" added to ' + deckPath, false);
  }, _headerSearchLang());
}

function closeDictResultModal() {
  document.getElementById('dict-result-overlay').style.display = 'none';
  document.getElementById('dict-result-modal').style.display = 'none';
  // The body is cleared by the next lookup, not here: it is visible while fading.
  document.body.classList.remove('dict-result-open');
}

// The /dict pipeline (#746), rendered in place by the very same function that
// page uses (shared.js renderDictResult, extracted in #1055) — star buttons
// included, so adding from here still goes through the one add-word pipeline
// (#643).
// #1321: he can type the next word while the popup is open, so a slow earlier
// lookup must not paint over the newer word's answer.
let _dictLookupSeq = 0;
async function headerSearchLookup(q) {
  closeHeaderSearchPanel();
  // #1321: a suggestion fetch still debouncing from the last keystroke (or in
  // flight) would reopen the panel over the popup — cancel and outdate it.
  clearTimeout(_headerSearchTimer);
  _headerSearchSeq++;
  const seq = ++_dictLookupSeq;
  const body = document.getElementById('dict-result-body');
  document.getElementById('dict-result-title').textContent = q;
  body.replaceChildren();
  const msg = document.createElement('div');
  msg.className = 'hs-msg';
  msg.textContent = uiText('Looking up…');
  body.appendChild(msg);
  document.getElementById('dict-result-overlay').style.display = 'block';
  document.getElementById('dict-result-modal').style.display = 'block';
  // #1321: lifts the search pill above the overlay (see style.css).
  document.body.classList.add('dict-result-open');
  // Keep the text selected so typing replaces the old query. Never call
  // focus(): its focus listener would reopen the suggestion panel over the popup.
  const input = _headerSearchInput();
  if (document.activeElement === input) input.select();
  const lang = _headerSearchLang();
  try {
    // #1381: streamed — the headline and options paint while the model writes.
    const model = _hsModel();
    const record = await dictLookupStream({ query: q, lang, ...(model ? { model } : {}) }, partial => {
      if (seq !== _dictLookupSeq) return;
      renderDictResult(body, { query: q, lang, result: partial },
                       { pending: true, addLang: lang });
    });
    if (seq !== _dictLookupSeq) return;
    // No onRepeat here: a repeat overwrites the stored answer (#777), and the
    // history that belongs to lives on /dict — that page is where re-asking
    // has a meaning. Here it would silently rewrite a row he cannot see.
    renderDictResult(body, record, { addLang: lang });
  } catch (e) {
    if (seq !== _dictLookupSeq) return;
    body.replaceChildren();
    const err = document.createElement('div');
    err.className = 'hs-msg';
    // api() carries the server's `detail` through in e.message — showing it
    // beats a blank popup that looks like the lookup found nothing.
    err.textContent = e.message || uiText('Lookup failed');
    body.appendChild(err);
  }
}

function initHeaderSearch() {
  const input = _headerSearchInput();
  if (!input) return;
  foldSearchComposer();  // #1869: folded before the first paint of the deck list
  input.addEventListener('input', _updateHeaderSearchClear);
  input.addEventListener('input', onHeaderSearchInput);
  input.addEventListener('keydown', onHeaderSearchKey);
  input.addEventListener('focus', () => {
    _renderHeaderSearchLang();
    if (input.value.trim()) onHeaderSearchInput();
  });
  // #1384: clear button and language picker, bound once.
  const clearBtn = document.getElementById('header-search-clear');
  if (clearBtn) clearBtn.addEventListener('click', () => {
    clearTimeout(_headerSearchTimer);
    _headerSearchSeq++;
    input.value = '';
    closeHeaderSearchPanel();
    _updateHeaderSearchClear();
    input.focus();
  });
  const langSel = document.getElementById('header-search-lang');
  if (langSel) langSel.addEventListener('change', () => {
    try { localStorage.setItem('headerSearchLang', langSel.value); } catch (e) { /* ignore */ }
    if (input.value.trim()) onHeaderSearchInput();
    input.focus();
  });
  _renderHeaderSearchLang();
  _updateHeaderSearchClear();
  // #1403: composer tool row.
  setTimeout(_renderHsModel, 0);
  const modelSel = document.getElementById('hs-model');
  if (modelSel) modelSel.addEventListener('change', () => {
    try { localStorage.setItem('dictModel', modelSel.value); } catch (e) { /* ignore */ }
    _renderHsModel();
  });
  document.getElementById('hs-send')?.addEventListener('click', () => {
    headerSearchSubmit();
  });
  document.getElementById('hs-mic')?.addEventListener('click', _hsToggleMic);
  document.getElementById('hs-collapse')?.addEventListener('click', () => {
    if (_hsReviewFolds()) _setReviewComposerOpen(false);  // #1839: review only
    else setSearchComposerHidden(true);
  });
  if (window.visualViewport) {
    visualViewport.addEventListener('resize', _hsLayout);
    visualViewport.addEventListener('scroll', _hsLayout);
  }
  window.addEventListener('resize', _hsLayout);
  // #1866: iOS may send no resize after the keyboard goes or on return to the
  // app. focusout is delayed so the dock doesn't move under a tapping finger.
  document.addEventListener('focusin', _hsLayout);
  document.addEventListener('focusout', () => setTimeout(_hsLayout, 300));
  window.addEventListener('pageshow', _hsLayout);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return;
    _hsLayout();
    setTimeout(_hsLayout, 300);
  });
  const wrapEl = document.getElementById('header-search-wrap');
  if (wrapEl && window.ResizeObserver) new ResizeObserver(_hsLayout).observe(wrapEl);
  _hsLayout();
  // Bound once on the document, not per rendered row: the panel's contents are
  // rebuilt on every keystroke, so per-row listeners would have to be rebound
  // forever (#940's lesson on the knowledge list).
  document.addEventListener('click', (e) => {
    if (!e.target.closest('#header-search-wrap')) closeHeaderSearchPanel();
  });
}

// preferredLang: the review header's ＋ passes the current card's language
// (#829) — the word was picked out of that card, so the home page's tab is
// irrelevant there. Everywhere else it's omitted and the tab decides.
function openAddWordModal(preferredLang) {
  document.getElementById('add-word-overlay').style.display = 'block';
  document.getElementById('add-word-modal').style.display = 'block';
  const input = document.getElementById('add-word-input');
  input.value = '';
  input.disabled = false;
  document.getElementById('add-word-status').textContent = '';
  // Follow the home page's language tab, but only for languages that exist —
  // a stale localStorage value must not send words into an unknown tree.
  const wanted = preferredLang || activeLang();
  let stored = null;
  try { stored = localStorage.getItem('addWordTarget'); } catch (_) { /* private mode */ }
  setAddWordTarget(_defaultAddWordTarget(window.BBM_ACCOUNT, stored), false);
  setAddWordLang(_availableLangs.includes(wanted) ? wanted : activeLang());
  // Jobs that finished while the modal was closed already reported via banner.
  _addWordQueue = _addWordQueue.filter(item => item.state === 'running');
  _renderAddWordQueue();
  input.focus();
}

function closeAddWordModal() {
  document.getElementById('add-word-overlay').style.display = 'none';
  document.getElementById('add-word-modal').style.display = 'none';
  // Running jobs keep going server-side and their polls keep the queue up to
  // date; closing only hides the list. Drop finished rows so reopening the
  // modal shows a clean slate.
  _addWordQueue = _addWordQueue.filter(item => item.state === 'running');
}

// Shared by the two keyboard ways in (#788's ⌘A and #927's optional single
// key) — one toggle so both can never drift apart.
function toggleAddWordModal() {
  const modal = document.getElementById('add-word-modal');
  if (modal && modal.style.display !== 'none') { closeAddWordModal(); return; }
  // In review the word was picked out of the card, so that card's language
  // wins (same rule as the header ＋, #829). Anywhere else the argument must
  // stay omitted so the home page's language tab decides.
  openAddWordModal(_currentView === 'review' ? currentCardLang() : undefined);
}

function _renderAddWordQueue() {
  const el = document.getElementById('add-word-queue');
  if (!el) return;
  // Built with textContent, not innerHTML — the word is free user input.
  el.textContent = '';
  for (const item of _addWordQueue) {
    const row = document.createElement('div');
    row.className = 'add-word-queue-item awq-' + item.state;
    const word = document.createElement('b');
    word.textContent = item.wordZh;
    const state = document.createElement('span');
    state.textContent = item.text;
    row.append(word, state);
    el.appendChild(row);
  }
}

function _setAddWordItem(item, state, text) {
  item.state = state;
  item.text = text;
  _renderAddWordQueue();
}

function submitAddWord() {
  const input = document.getElementById('add-word-input');
  const wordZh = input.value.trim();
  if (!wordZh) return;

  // Clear right away — the whole point is being able to type the next word
  // while this one generates in the background.
  input.value = '';
  input.focus();
  document.getElementById('add-word-status').textContent = '';

  const item = { key: ++_addWordSeq, wordZh, state: 'running', text: uiText('Generating…') };
  _addWordQueue.unshift(item);
  _renderAddWordQueue();

  // The target follows the Add sheet's choice (T63). Default: ★ List for the
  // owner / single-user (#715: parked in Saved, suspended, promoted in Browse),
  // "Study today" for members. See _defaultAddWordTarget.
  addWordViaAi(wordZh, _addWordTarget, (state, text, deckPath) => {
    // 'idle' (#888): the "already in your collection" confirmation was
    // cancelled — nothing happened, so drop the queued entry entirely rather
    // than leaving it stuck on "Generating…".
    if (state === 'idle') {
      const idx = _addWordQueue.indexOf(item);
      if (idx !== -1) _addWordQueue.splice(idx, 1);
      _renderAddWordQueue();
      return;
    }
    _setAddWordItem(item, state, text);
    // The modal may already be closed; the banner is how the user finds out.
    if (state === 'done' &&
        document.getElementById('add-word-modal').style.display === 'none') {
      showQuickAddBanner(`✓ "${wordZh}" added to ${deckPath}`, false);
    }
  }, _addWordLang);
}

// ── Listening hint slider (#1006) ───────────────────────────────────────────
//
// Stable stage IDs preserve saved defaults; slider indices follow user order.
// Original three stages (additional HSK and unsaved stages configured below):
// Previously replaced the 0..8 HSK scale and its two
// blanking modes (#850/#862/#874/#983/#984):
//
//   0  Show all         — the whole sentence except the target word, which is
//                         blanked at every stop: it is the answer.
//   1  New words only   — everything he already knows is blanked; what stays
//                         standing is what he would have to look up.
//   2  Hide all         — nothing but blanks.
//
// Stop 1 asks the SAME judge the knowledge reader and the book reader ask
// (POST /api/new-words -> annotate.annotate_summary), instead of the old
// browser-side vocab-index + hsk_levels.json rule: that one knew nothing about
// known_words (#710), the baseline lists (#922) or the transparent-compound
// filter (#638), so the same word could count as new while reading and as
// known while reviewing.
const _HINT_MIN = 0;
const _HINT_LABELS = ['Show all', 'New words only', 'Hide all',
  'HSK 1', 'HSK 2', 'HSK 3', 'HSK 4', 'HSK 5', 'HSK 6', 'Unsaved words',
  'A1', 'A2', 'B1', 'B2'];
// #1369: ids 10-13 are CEFR A1-B2 (Spanish and French, like HSK 3-8 for Chinese):
// "A1" hides words of word.cefr <= 1 and keeps harder and unlisted ones.
const _HINT_ORDER = [0, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 1, 9, 2];

// #1426: hint settings are stored per language as "<key>:<lang>". The old
// shared key (no suffix) is only read as a fallback, never written.
function _hintStoreKey(base, lang) { return base + ':' + lang; }
function _hintRead(base, lang) {
  const v = localStorage.getItem(_hintStoreKey(base, lang));
  return v !== null ? v : localStorage.getItem(base);
}
function _hintWrite(base, lang, value) {
  localStorage.setItem(_hintStoreKey(base, lang), value);
}
function _hintStageConfig(lang) {
  let saved;
  try { saved = JSON.parse(_hintRead('listenHintStages', lang)); } catch (_) { saved = null; }
  const result = [];
  if (Array.isArray(saved)) for (const item of saved) {
    if (item && _HINT_ORDER.includes(item.id) && !result.some(s => s.id === item.id))
      result.push({id: item.id, enabled: item.enabled !== false});
  }
  // #1369: a missing id goes right after its nearest predecessor in _HINT_ORDER
  // that is already present (else first), not at the end.
  _HINT_ORDER.forEach((id, i) => {
    if (result.some(s => s.id === id)) return;
    let at = 0;
    for (let j = i - 1; j >= 0; j--) {
      const pos = result.findIndex(s => s.id === _HINT_ORDER[j]);
      if (pos >= 0) { at = pos + 1; break; }
    }
    result.splice(at, 0, {id, enabled: true});
  });
  return result;
}
function _hintStageAvailable(id, lang) {
  if (id >= 3 && id <= 8) return lang === 'zh';
  if (id >= 10 && id <= 13) return lang === 'es' || lang === 'fr' || lang === 'en';
  return true;
}
function _hintEnabledStages() {
  const lang = currentCardLang();
  const ids = _hintStageConfig(lang).filter(s => s.enabled && _hintStageAvailable(s.id, lang)).map(s => s.id);
  return ids.length ? ids : [0];
}
function _hintSavedDefault() {
  const n = Number(_hintRead('listenHintState', currentCardLang()) ?? '1');
  const ids = _hintEnabledStages();
  return ids.includes(n) ? n : ids[0];
}
function _hintKeepWord(stage, word) {
  // Function words (#1311) were never in the all-words list before and so
  // stayed visible as "uncovered" positions; keep that.
  if (word.function_word) return true;
  if (stage >= 10 && stage <= 13) return word.cefr == null || word.cefr > stage - 9;
  const level = word.hint_hsk ?? word.hsk;
  return stage === 9 ? !word.word_id : level == null || level > stage - 2;
}
function _hintPreviousWordEnabled(lang = currentCardLang()) {
  return _hintRead('listenHintPreviousWord', lang) !== 'false';
}
function _hintPreviousWordPositions(zh, lang, targetPositions, isMaskable) {
  const positions = new Set();
  if (!targetPositions.size) return positions;
  let end = Math.min(...targetPositions);
  while (end > 0 && !isMaskable(zh[end - 1])) end--;
  const isZh = lang === 'zh';
  const hay = isZh ? zh : zh.toLowerCase();
  let best = 0;
  // Segmentation-only list (#1838) arrives long before the glossed one.
  const words = _allWordsSync(zh, lang) || _segWordsSync(zh, lang) || [];
  for (const w of words) {
    const needle = isZh ? (w.word || '') : (w.word || '').toLowerCase();
    const idx = end - needle.length;
    if (!needle || idx < 0 || needle.length <= best) continue;
    if (!hay.startsWith(needle, idx)) continue;
    if (!isZh && /[\p{L}\p{M}]/u.test(zh[idx - 1] || '')) continue;
    best = needle.length;
  }
  for (let i = end - best; i < end; i++) positions.add(i);
  if (best === 0) {
    // #1254: no word ends exactly at the target (jieba glued the previous
    // character to the target, e.g. 重新掌权, or the word list is missing).
    // Fall back so the hint is never silently empty.
    let bestStart = -1;
    for (const w of words) {
      const needle = isZh ? (w.word || '') : (w.word || '').toLowerCase();
      if (!needle) continue;
      for (let start = hay.indexOf(needle); start !== -1; start = hay.indexOf(needle, start + 1)) {
        if (start >= end || start + needle.length <= end) continue;
        if (!isZh && /[\p{L}\p{M}]/u.test(zh[start - 1] || '')) continue;
        if (bestStart === -1 || end - start > end - bestStart) bestStart = start;
      }
    }
    if (bestStart !== -1) {
      for (let i = bestStart; i < end; i++) positions.add(i);
    } else if (isZh) {
      if (end > 0 && isMaskable(zh[end - 1])) positions.add(end - 1);
    } else {
      let i = end - 1;
      while (i >= 0 && /[\p{L}\p{M}]/u.test(zh[i])) { positions.add(i); i--; }
    }
  }
  for (const i of [...positions]) if (targetPositions.has(i)) positions.delete(i);
  return positions;
}
function _hintWordSaved(word, lang, wordId) {
  for (const [key, words] of _allWordsResolved) {
    if (!key.startsWith(lang + '\n')) continue;
    for (const item of words) if (item.word === word) item.word_id = wordId;
  }
  const slider = document.getElementById('listen-hint-slider');
  if (slider && _hintCurrentStage() === 9) onListenHintSlider(slider.value);
}
function _hintCurrentStage() {
  return _hintEnabledStages()[Number(document.getElementById('listen-hint-slider').value)];
}
// The stage list lives on the Settings page (#1232), not on the card: it is
// set once, and on the card it pushed the sentence around. There is no card
// there, so it lists the stages of the language tab in use (#1372): HSK for
// Chinese, CEFR for Spanish and French. Each language tab now has its own stage list,
// order and settings (#1426); ↑/↓ jump over stages hidden for that language.
function _hintVisibleStageIds(lang = activeLang()) {
  return _hintStageConfig(lang).filter(s => _hintStageAvailable(s.id, lang)).map(s => s.id);
}
function _hintStageOptionsHtml(lang = activeLang()) {
  const visible = _hintVisibleStageIds(lang);
  const rows = _hintStageConfig(lang).filter(s => visible.includes(s.id));
  const enabled = rows.filter(s => s.enabled);
  const previousWord = `<div class="hint-stage-option"><label><input type="checkbox"
    ${_hintPreviousWordEnabled(lang) ? 'checked' : ''}
    onchange="changeHintPreviousWord(this.checked, '${lang}')"> Always show word before target</label></div>`;
  return previousWord + rows.map((s, i) =>
    `<div class="hint-stage-option"><label><input type="checkbox" ${s.enabled ? 'checked' : ''}
      ${enabled.length === 1 && enabled[0].id === s.id ? 'disabled' : ''}
      onchange="changeHintStage(${s.id}, this.checked, '${lang}')"> ${uiText(_HINT_LABELS[s.id])}</label>
      <button type="button" aria-label="Move ${uiText(_HINT_LABELS[s.id])} up" ${i === 0 ? 'disabled' : ''}
      onclick="moveHintStage(${s.id}, -1, '${lang}')">↑</button>
      <button type="button" aria-label="Move ${uiText(_HINT_LABELS[s.id])} down" ${i === rows.length - 1 ? 'disabled' : ''}
      onclick="moveHintStage(${s.id}, 1, '${lang}')">↓</button></div>`).join('');
}
function renderHintStageSettings() {
  const box = document.getElementById('hint-stage-options');
  if (box) box.innerHTML = _hintStageOptionsHtml((box.dataset && box.dataset.lang) || activeLang());
}
function _saveHintStages(config, lang) {
  _hintWrite('listenHintStages', lang, JSON.stringify(config));
  renderHintStageSettings();
}
function changeHintStage(id, enabled, lang = activeLang()) {
  const config = _hintStageConfig(lang);
  const visible = _hintVisibleStageIds(lang);
  if (!enabled && config.filter(s => s.enabled && visible.includes(s.id)).length === 1) return;
  config.find(s => s.id === id).enabled = enabled;
  _saveHintStages(config, lang);
}
function changeHintPreviousWord(enabled, lang = activeLang()) {
  _hintWrite('listenHintPreviousWord', lang, String(enabled));
  const slider = document.getElementById('listen-hint-slider');
  if (slider) onListenHintSlider(slider.value);
}
function moveHintStage(id, delta, lang = activeLang()) {
  const config = _hintStageConfig(lang);
  const visible = _hintVisibleStageIds(lang);
  const a = config.findIndex(s => s.id === id);
  let b = a + delta;
  while (b >= 0 && b < config.length && !visible.includes(config[b].id)) b += delta;
  if (a < 0 || b < 0 || b >= config.length) return;
  // Move, don't swap: a swap would drag the neighbour across the other
  // language's hidden stages and reorder that language too.
  const [item] = config.splice(a, 1);
  config.splice(b, 0, item);
  _saveHintStages(config, lang);
}

// The new words of the sentence currently on screen, keyed by lang+sentence so
// a stale response can never land on the next card. `words` stays null while
// the request is in flight; `error` is set when it fails and the label says so
// — the middle stop must never silently degrade into "hide all", which is
// exactly what an empty list would look like.
let _hintWords = { key: null, words: null, error: null };

function _hintKey(text, lang) { return lang + '\n' + text; }

async function _loadHintNewWords(text, lang) {
  const key = _hintKey(text, lang);
  if (_hintWords.key === key) return;
  _hintWords = { key, words: null, error: null };
  try {
    const r = await api('POST', '/api/new-words', { text, lang });
    if (_hintWords.key !== key) return;   // the card moved on while we waited
    _hintWords.words = r.words || [];
  } catch (e) {
    if (_hintWords.key !== key) return;
    _hintWords.words = [];
    _hintWords.error = e.message || uiText('unavailable');
  }
  const slider = document.getElementById('listen-hint-slider');
  if (slider) onListenHintSlider(slider.value);
}

function _hintLabelFor(level) {
  const label = uiText(_HINT_LABELS[level] ?? _HINT_LABELS[1]);
  if (level === 1 && _hintWords.error) return `${label} — ${uiText('unavailable')}`;
  if (level >= 3 && _allWordsErrors.has(_allWordsKey(_hintSentenceText(), currentCardLang())))
    return `${label} — ${uiText('unavailable')}`;
  return label;
}

function _updateHintStar(currentVal) {
  const btn = document.getElementById('hint-save-btn');
  if (!btn) return;
  const isSaved = currentVal === _hintSavedDefault();
  btn.innerHTML = uiIcon(isSaved ? 'pin-fill' : 'pin');
  btn.classList.toggle('saved', isSaved);
}

// The sentence this card's hint is about: story sentence, or the card itself
// for sentence notes (they are excluded from stories).
function _hintSentenceText() {
  const isSentenceNote = card?.note_type === 'sentence';
  return sentence?.sentence_zh || (isSentenceNote ? card?.word_zh : null) || '';
}

async function _initListenHint() {
  const slider = document.getElementById('listen-hint-slider');
  if (!slider) return;
  const saved = _hintSavedDefault();
  slider.max = _hintEnabledStages().length - 1;
  slider.value = _hintEnabledStages().indexOf(saved);
  document.getElementById('listen-hint-pct').textContent = _hintLabelFor(saved);
  _updateHintStar(saved);
  const zh = _hintSentenceText();
  const lang = currentCardLang();
  // #1838: the segmentation-only list answers fast; start it right away so the
  // word before the blank doesn't wait for the glossed list.
  if (zh && _allWordsSync(zh, lang) === undefined && _segWordsSync(zh, lang) === undefined) {
    _fetchSegWords(zh, lang).then(() => {
      const sl = document.getElementById('listen-hint-slider');
      if (_hintSentenceText() === zh && sl && _allWordsSync(zh, lang) === undefined) {
        onListenHintSlider(sl.value);
      }
    });
  }
  _renderListenHint(saved);
  // Fetched at every stop, not just at stop 1: the words that stay visible are
  // tappable (★ List / ✓ Known), which needs the list either way.
  if (zh) await _loadHintNewWords(zh, lang);
}

function saveListenHintDefault() {
  const val = _hintCurrentStage();
  _hintWrite('listenHintState', currentCardLang(), val);
  _updateHintStar(val);
}

// ── Word bank tile count slider ───────────────────────────────────────────────
function _wordBankTileDefault() {
  return parseInt(localStorage.getItem('wordBankTiles') ?? '0', 10);
}

function _updateWordBankStar(val) {
  const btn = document.getElementById('word-bank-save-btn');
  if (!btn) return;
  const isSaved = val === _wordBankTileDefault();
  btn.innerHTML = uiIcon(isSaved ? 'pin-fill' : 'pin');
  btn.classList.toggle('saved', isSaved);
}

function _initWordBankSlider() {
  const slider = document.getElementById('word-bank-slider');
  if (!slider) return;
  const saved = _wordBankTileDefault();
  slider.value = saved;
  document.getElementById('word-bank-slider-pct').textContent = saved;
  _updateWordBankStar(saved);
}

function onWordBankSlider(val) {
  const n = parseInt(val, 10);
  document.getElementById('word-bank-slider-pct').textContent = n;
  _updateWordBankStar(n);
  renderWordBankUI();
}

function saveWordBankDefault() {
  const val = parseInt(document.getElementById('word-bank-slider').value, 10);
  localStorage.setItem('wordBankTiles', val);
  _updateWordBankStar(val);
}

// Every position of the target word (and any co-occurring vocab word) in the
// sentence — always blanked, at every stop: it is what the card is asking for.
function _getTargetPositions(zh) {
  const targetWords = [];
  if (card?.word_zh) targetWords.push(card.word_zh);
  if (sentence?.words) {
    for (const w of sentence.words) {
      if (w.word_zh && !targetWords.includes(w.word_zh)) targetWords.push(w.word_zh);
    }
  }
  const positions = new Set();
  // #1369: non-Chinese targets show up as conjugated/inflected forms
  // (ser -> eres), which the literal search below never finds.
  const lang = currentCardLang();
  if (lang !== 'zh') {
    const addForms = (word, forms) => {
      if (!word) return;
      for (const [s, e] of resolveTargetSurfaces(zh, word, forms || [], lang))
        for (let k = s; k < e; k++) positions.add(k);
    };
    addForms(card?.word_zh, card?.word_forms);
    for (const w of (sentence?.words || [])) addForms(w.word_zh, w.word_forms);
  }
  for (const tw of targetWords) {
    // Separable words like "由...组成" — search each part independently
    const parts = _targetParts(tw);
    for (const part of parts) {
      let start = 0;
      while (true) {
        const idx = zh.indexOf(part, start);
        if (idx === -1) break;
        for (let k = 0; k < part.length; k++) positions.add(idx + k);
        start = idx + part.length;
      }
    }
  }
  return positions;
}

// Every position covered by any of `words` in `text`. Chinese matches
// literally; for the Romance languages the annotator hands back lowercased,
// elision-stripped cores, so match case-insensitively and only on whole words
// ("an" must not light up inside "manger").
function _markWordPositions(text, words, isZh) {
  const positions = new Set();
  const isLetter = ch => !!ch && /[\p{L}\p{M}]/u.test(ch);
  const hay = isZh ? text : text.toLowerCase();
  for (const raw of words) {
    const w = isZh ? raw : (raw || '').toLowerCase();
    if (!w) continue;
    let start = 0;
    while (true) {
      const idx = hay.indexOf(w, start);
      if (idx === -1) break;
      if (isZh || (!isLetter(text[idx - 1]) && !isLetter(text[idx + w.length]))) {
        for (let k = 0; k < w.length; k++) positions.add(idx + k);
      }
      start = idx + w.length;
    }
  }
  return positions;
}

function _renderListenHint(level) {
  const el = document.getElementById('listen-hint-sentence');
  if (!el) return;
  const zh = _hintSentenceText();
  if (!zh) { el.textContent = ''; return; }

  const lang = currentCardLang();
  const isZh = lang === 'zh';
  // What a blank can stand for: any letter or digit — a hanzi, but also the
  // Latin runs and numerals a Chinese sentence still carries ("Musk", "20").
  // #1012: those used to be unmaskable, so they stayed legible even at "Hide
  // all". They are ordinary words now — the prompt writes proper nouns in
  // Chinese, and whatever Latin is left behaves like the rest of the sentence.
  const isMaskable = isZh ? (ch => /[\p{L}\p{M}\p{Nd}]/u.test(ch))
                          : (ch => /[\p{L}\p{M}]/u.test(ch));

  // Sentence notes have no single target word to blank when there is no story.
  const isSentenceNote = card?.note_type === 'sentence';
  const targetPositions = isSentenceNote && !sentence ? new Set() : _getTargetPositions(zh);

  const loaded = _hintWords.key === _hintKey(zh, lang) ? _hintWords.words : null;
  // Positions to leave visible. null = leave everything visible.
  let keep = null;
  if (level === 2) {
    keep = new Set();
  } else if (level >= 3) { // HSK 3-8, Unsaved 9, CEFR 10-13 (#1369)
    const words = _allWordsSync(zh, lang);
    keep = _allWordsErrors.has(_allWordsKey(zh, lang)) ? null
      : _markWordPositions(zh, (words || []).filter(w => _hintKeepWord(level, w)).map(w => w.word), isZh);
    // The Chinese all-words endpoint segments CJK only. Uncovered Latin,
    // digits and other unlisted tokens are still unknown/unsaved hints.
    if (keep !== null && words !== undefined) {
      const covered = _markWordPositions(zh, words.map(w => w.word), isZh);
      for (let i = 0; i < zh.length; i++) if (!covered.has(i)) keep.add(i);
    }
  } else if (level === 1) {
    // While the words are still loading, blank everything rather than flash
    // the sentence he is supposed to be recalling. On a failure the label says
    // "unavailable" and the sentence stays readable — the honest degradation,
    // since a blanked sentence would look like a deliberate setting.
    keep = _hintWords.error ? null
         : loaded === null ? new Set()
         : _markWordPositions(zh, loaded.map(w => w.word || w.word_zh || ''), isZh);
  }

  // #1234: the word immediately before the target can anchor recall at every
  // masked stop. It is on by default and can be disabled in Stages settings.
  if (keep !== null && _hintPreviousWordEnabled()) {
    for (const i of _hintPreviousWordPositions(zh, lang, targetPositions, isMaskable)) keep.add(i);
  }

  // #1077: any masked non-target word (from the
  // server's all-words pass) is still tap-able — the blanks stay blanks, the
  // point is that the answer is *findable*, not given away. Only relevant
  // when something is actually hidden; "Show all" (keep === null) has nothing
  // to wrap, and the target word's own blank is handled separately above.
  const wordAt = new Map();   // start index -> { len, key }
  if (keep !== null) {
    const candidates = (_allWordsSync(zh, lang) || []).slice();
    // Longest first, mirroring _makeWordsTappable's rule above — a
    // multi-character word must claim its positions before one of its own
    // substrings can.
    candidates.sort((a, b) => (b.word || '').length - (a.word || '').length);
    const used = new Set();
    const isLetter = ch => !!ch && /[\p{L}\p{M}]/u.test(ch);
    const hay = isZh ? zh : zh.toLowerCase();
    for (const w of candidates) {
      const raw = (w.word || '').trim();
      if (!raw) continue;
      const needle = isZh ? raw : raw.toLowerCase();
      let start = 0;
      while (true) {
        const idx = hay.indexOf(needle, start);
        if (idx === -1) break;
        start = idx + needle.length;
        // Same word-boundary rule as _markWordPositions: "an" must not light
        // up inside "manger".
        if (!isZh && (isLetter(zh[idx - 1]) || isLetter(zh[idx + needle.length]))) continue;
        let ok = true;
        for (let k = 0; k < needle.length; k++) {
          const p = idx + k;
          // Every position must actually be a blank (not kept visible, not
          // the target's own blank, not already claimed by a longer word) or
          // this word does not count as a single tappable unit here.
          if (used.has(p) || keep.has(p) || targetPositions.has(p) || !isMaskable(zh[p])) { ok = false; break; }
        }
        if (!ok) continue;
        for (let k = 0; k < needle.length; k++) used.add(idx + k);
        const key = isZh ? raw : raw.toLowerCase();
        wordAt.set(idx, { len: needle.length, key });
        // The masked span has no visible text to match in the second pass.
        _glossWordIndex.set(key, w);
      }
    }
  }

  let html = '';
  for (let i = 0; i < zh.length; i++) {
    const ch = zh[i];
    if (targetPositions.has(i)) {
      // One soft field per run of target characters, one dash per character (#1979).
      let len = 1;
      while (targetPositions.has(i + len)) len++;
      html += '<span class="hint-target-run">' +
              '<span class="hint-blank hint-blank-target">_</span>'.repeat(len) +
              '</span>';
      i += len - 1;
    } else if (wordAt.has(i)) {
      const { len, key } = wordAt.get(i);
      html += `<span class="hint-blank-word known-word" data-gloss-key="${_escHtml(key)}">` +
              '<span class="hint-blank">_</span>'.repeat(len) +
              '</span>';
      i += len - 1;
    } else if (!isMaskable(ch) || keep === null || keep.has(i)) {
      html += _escHtml(ch);
    } else {
      html += `<span class="hint-blank">_</span>`;
    }
  }
  el.innerHTML = html;

  // #1077: bound unconditionally now — the masked words above are tappable at
  // every level, including "hide all", where there is no new-word list at all.
  setWordTable(level !== 2 && loaded ? loaded : [], lang);
  _makeWordsTappable(el, zh);   // zh, not the masked DOM text (see #1077)

  // The masked-word spans above need the all-words list synchronously. The
  // first render after a new sentence will not have it, so ask once and redo
  // the render when it lands. _allWordsResolved records failures too, so this
  // cannot loop.
  if (keep !== null && _allWordsSync(zh, lang) === undefined) {
    _fetchAllWords(zh, lang).then(() => {
      const slider = document.getElementById('listen-hint-slider');
      if (document.getElementById('listen-hint-sentence') === el &&
          _hintSentenceText() === zh &&
          slider && _hintCurrentStage() === level) {
        onListenHintSlider(slider.value);
      }
    });
  }
}

function onListenHintSlider(val) {
  const lvl = _hintEnabledStages()[Number(val)] ?? _hintSavedDefault();
  document.getElementById('listen-hint-pct').textContent = _hintLabelFor(lvl);
  _updateHintStar(lvl);
  _renderListenHint(lvl);
}

function _adjustListenHintSlider(delta) {
  const slider = document.getElementById('listen-hint-slider');
  if (!slider || document.getElementById('listen-hint-slider-wrap')?.style.display === 'none') return;
  const next = Math.max(_HINT_MIN, Math.min(_hintEnabledStages().length - 1, parseInt(slider.value, 10) + delta));
  slider.value = next;
  onListenHintSlider(next);
}

// ── Render sentence (with target word highlighted) ──────────────────────────
function renderSentence() {
  if (!sentence) {
    return `<span class="hl">${card.word_zh}</span>`;
  }
  const lang = currentCardLang();
  if (lang !== 'zh') {
    const text = sentence.sentence_zh;
    const highlights = resolveTargetSurfaces(text, card.word_zh, card.word_forms, lang)
      .map(([start, end]) => ({ start, end, cssClass: 'hl' }));
    for (const word of sentence.words || []) {
      if (word.word_id === card.word_id || !word.word_zh) continue;
      for (const [start, end] of resolveTargetSurfaces(text, word.word_zh, word.word_forms, lang)) {
        if (highlights.some(range => start < range.end && end > range.start)) continue;
        highlights.push({ start, end, cssClass: 'hl-secondary' });
      }
    }
    highlights.sort((a, b) => a.start - b.start);
    let html = '';
    let cursor = 0;
    for (const { start, end, cssClass } of highlights) {
      html += _escHtml(text.slice(cursor, start));
      html += `<span class="${cssClass}">${_escHtml(text.slice(start, end))}</span>`;
      cursor = end;
    }
    return `<span>${html}${_escHtml(text.slice(cursor))}</span>`;
  }
  let zh = sentence.sentence_zh;
  // Highlight co-occurring vocab words (secondary), then the current card's word (primary)
  const coWords = (sentence.words || []).filter(w => w.word_id !== card.word_id);
  for (const w of coWords) {
    zh = zh.replace(w.word_zh, `<span class="hl-secondary">${w.word_zh}</span>`);
  }
  const targetParts = _targetParts(card.word_zh);
  for (const part of targetParts) {
    zh = zh.replace(part, `<span class="hl">${part}</span>`);
  }
  return `<span>${zh}</span>`;
}

// ── Non-zh target matching: dictionary form vs. inflected surface form ─────
// Romance-language sentences rarely use the target's dictionary form verbatim
// (target "réduire" appears as "a réduit"; target "la bourse" appears as just
// "bourse" once the article is dropped/changed to fit the sentence). Chinese
// word forms never change, so this whole module is a no-op for lang==='zh' —
// callers keep using plain indexOf there (see resolveTargetSurfaces below).
// Issue #903.

// Leading articles/determiners a dictionary-form target may carry that the
// sentence's inflected instance can drop or swap out (mirrors the set the
// knowledge-mode sentence matcher accepts server-side, ai._ROMANCE_ARTICLE_PREFIXES,
// plus a couple of the AI is also allowed to use e.g. "l'"/"des").
const _ROMANCE_ARTICLE_PREFIXES = {
  fr: ["le ", "la ", "les ", "l'", "l’", "un ", "une ", "des ", "du ", "de la ", "de l'", "de l’"],
  es: ["el ", "la ", "los ", "las ", "un ", "una ", "unos ", "unas ", "del ", "al "],
};

function _stripLeadingArticle(word, lang) {
  const prefixes = _ROMANCE_ARTICLE_PREFIXES[lang] || [];
  const lower = word.toLowerCase();
  for (const p of prefixes) {
    if (lower.startsWith(p)) return word.slice(p.length);
  }
  return null;
}

// \b is unreliable on accented letters, so boundaries are hand-rolled:
// before the word only a letter/digit blocks the match, so French elision
// (l'ancien, d'or, j'aime) still finds the word after the apostrophe; after
// it a letter/digit/apostrophe blocks. Apostrophes inside the candidate match
// either style (' and ’). allowPlural mirrors the server (ai._word_in_sentence,
// issue #1839): an optional trailing s/es.
function _findWordBoundaryMatch(text, candidate, searchFrom, allowPlural = false) {
  if (!candidate) return null;
  const escaped = candidate
    .replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    .replace(/['’]/g, "['’]");
  const plural = allowPlural ? '(?:s|es)?' : '';
  const re = new RegExp(`(?<![\\p{L}\\p{N}])${escaped}${plural}(?![\\p{L}\\p{N}'’])`, 'giu');
  let m;
  while ((m = re.exec(text))) {
    if (m.index >= searchFrom) return [m.index, m.index + m[0].length];
    if (m[0].length === 0) re.lastIndex += 1; // guard against zero-width matches looping
  }
  return null;
}

// Locate one target part in `zh` starting at or after `searchFrom`, returning
// a [start, end) character range or null if nothing matched. zh is a plain,
// case-sensitive, no-boundary indexOf (identical to the pre-#903 behavior);
// other languages try the dictionary form and every stored inflected form
// (longest first, so a multi-word form wins over a bare headword prefix),
// each on a word boundary and case-insensitively, then — if none of those
// hit — strip a leading article from the dictionary form and try once more
// (covers sentences that dropped/changed the article without otherwise
// inflecting the word).
function _locateTargetPart(zh, part, forms, lang, searchFrom) {
  if (lang === 'zh') {
    const idx = zh.indexOf(part, searchFrom);
    return idx < 0 ? null : [idx, idx + part.length];
  }
  const candidates = [...new Set([part, ...(forms || [])])].sort((a, b) => b.length - a.length);
  for (const candidate of candidates) {
    const range = _findWordBoundaryMatch(zh, candidate, searchFrom);
    if (range) return range;
  }
  const pluralRange = _findWordBoundaryMatch(zh, part, searchFrom, true);
  if (pluralRange) return pluralRange;
  const stripped = _stripLeadingArticle(part, lang);
  if (stripped) {
    const range = _findWordBoundaryMatch(zh, stripped, searchFrom, true);
    if (range) return range;
  }
  return null;
}

// Separable / gapped targets: "由...组成" (zh) or "tanto ... como" (#1674).
// Parts are trimmed so the word-boundary matcher sees "tanto", not "tanto ".
function _targetParts(target) {
  const parts = (target || '').split(/\s*(?:\.\.\.|…)\s*/).map(p => p.trim()).filter(p => p.length > 0);
  return parts.length ? parts : [target];
}

// Resolve every separable part of `target` (see the "由...组成" handling
// below) to its actual character range in `zh`, in left-to-right order.
// Stops at the first part that can't be located, mirroring the original
// buildWordBankOrder loop it replaces — callers pad any remaining parts with
// blank targets. Pure function so tests can run it directly (issue #903).
function resolveTargetSurfaces(zh, target, forms, lang) {
  const targetParts = _targetParts(target);
  const ranges = [];
  let searchFrom = 0;
  for (const part of targetParts) {
    let partForms = forms;
    if (targetParts.length > 1 && lang !== 'zh') {
      // `forms` holds the forms of ALL parts of a gapped target (#1674); keep
      // only those that look like inflections of this part.
      const stem = part.toLowerCase().slice(0, 3);
      partForms = (forms || []).filter(f => !f.includes(' ') && f.toLowerCase().slice(0, 3) === stem);
    }
    const range = _locateTargetPart(zh, part, partForms, lang, searchFrom);
    if (!range) break;
    ranges.push(range);
    searchFrom = range[1];
  }
  return ranges;
}

// ── Word bank: locate the target word inside the sentence ──────────────────
// Pure function (no DOM/global access) so tests can run it directly — see
// tests/test_word_bank.py, which extracts this source and runs it in node.
//
// Returns the ordered token stream [{type:'char'|'target', char|word}, ...].
// The target is located by CHARACTER OFFSET in the raw sentence, not by token
// identity: the tokenizer regularly cuts straight through it (#699 — target
// 活下 in "TÜV在严格监管中活下来。" is tokenized as …中活/下来…, i.e. the
// suffix of one token plus the prefix of the next). Matching whole tokens
// left the target unblanked, printed in plain sight above its own answer box.
function buildWordBankOrder(zh, tokens, target, forms = [], lang = 'zh') {
  // Separable words like "由...组成" — each part is located independently
  const targetParts = _targetParts(target);

  // Token texts must rejoin into the exact sentence for offsets to line up;
  // anything else (malformed AI tokens) falls back to per-character tokens.
  let tokenTexts = (tokens && tokens.length) ? tokens.map(t => t[0]) : null;
  if (!tokenTexts || tokenTexts.join('') !== zh) tokenTexts = [...zh];

  // Character ranges of the target parts, searched left to right (issue #903:
  // non-zh matching also tries stored conjugated/inflected forms and a word
  // boundary, not just a bare indexOf of the dictionary form).
  const ranges = resolveTargetSurfaces(zh, target, forms, lang);

  // Slice the token stream at those ranges
  const order = [];
  let pos = 0;
  for (const text of tokenTexts) {
    const start = pos;
    const end = pos + text.length;
    pos = end;
    let cur = start;
    for (const [rs, re] of ranges) {
      if (re <= cur || rs >= end) continue;
      if (rs > cur) order.push({ type: 'char', char: zh.slice(cur, rs) });
      // A target spanning several tokens is emitted once, where it starts
      if (rs >= start) order.push({ type: 'target', word: zh.slice(rs, re) });
      cur = Math.min(re, end);
    }
    if (cur < end) order.push({ type: 'char', char: zh.slice(cur, end) });
  }

  // Target (or some of its parts) missing from the sentence — append a blank
  // for each one so the user is still asked for the word.
  for (let i = ranges.length; i < targetParts.length; i++) {
    order.push({ type: 'target', word: targetParts[i] });
  }
  return order;
}

// ── Word bank (creating mode, non-sentence notes) ─────────────────────────
async function _buildWordBank() {
  const zh = sentence?.sentence_zh;
  // No sentence for this card yet — clear stale state so the previous card's
  // word bank doesn't linger on screen (renderWordBankUI clears the DOM too).
  if (!zh || !card?.word_zh) { wordBankOrder = []; wordBankTokens = []; return; }
  const order = buildWordBankOrder(zh, sentence.tokens, card.word_zh, card.word_forms || [], currentCardLang());

  const MAX_TILES = parseInt(document.getElementById('word-bank-slider')?.value ?? _wordBankTileDefault(), 10);
  // Chinese: a "word" tile is any CJK character. French (space-separated tokens):
  // a tile is any non-whitespace token — whitespace-only tokens (preserved as
  // separate tokens by the tokenizer) must stay pre-placed, never become an
  // empty chip.
  const isWord = tok => currentCardLang() === 'zh'
    ? /[一-鿿㐀-䶿]/.test(tok.char)
    : tok.char.trim().length > 0;
  const allChars = order.filter(it => it.type === 'char');
  allChars.forEach(c => { if (!isWord(c)) c.type = 'pre'; });
  const wordTokens = allChars.filter(c => c.type === 'char');
  if (wordTokens.length > MAX_TILES) {
    const tileIdxSet = new Set();
    while (tileIdxSet.size < MAX_TILES) tileIdxSet.add(Math.floor(Math.random() * wordTokens.length));
    wordTokens.forEach((c, i) => { if (!tileIdxSet.has(i)) c.type = 'pre'; });
  }
  const tileChars = order.filter(it => it.type === 'char');
  const shuffled  = [...tileChars].sort(() => Math.random() - 0.5);

  shuffled.forEach((item, n) => { item.num = n + 1; });

  wordBankOrder  = order;
  wordBankTokens = shuffled;
}

// Split the word-bank input into two queues: digits (and punctuation that
// matches a tile) pick tiles, everything else is typed text for the target
// gap. Numbers never land in the gap and letters never land in a tile slot,
// regardless of where in the input they were typed ("2es31" → tiles 2,3,1 +
// target "es").
function _splitWordBankInput(text) {
  const tiles = [], texts = [];
  const chars = [...text];
  let buf = '';
  const flush = () => {
    const t = currentCardLang() === 'zh' ? buf.replace(/\s+/g, '') : buf.trim().replace(/\s+/g, ' ');
    if (t) texts.push(t);
    buf = '';
  };
  let i = 0;
  while (i < chars.length) {
    const ch = chars[i];
    if (/\d/.test(ch)) {
      flush();
      // Greedy 2-digit match if it's a valid tile number, else single digit
      if (i + 1 < chars.length && /\d/.test(chars[i + 1])) {
        const two = parseInt(ch + chars[i + 1], 10);
        if (wordBankTokens.some(t => t.num === two)) { tiles.push(String(two)); i += 2; continue; }
      }
      tiles.push(ch); i++;
    } else if (!/[\p{L}\s]/u.test(ch) && wordBankTokens.some(t => t.char === ch)) {
      // Punctuation that matches a tile char (e.g. ，。、)
      flush(); tiles.push(ch); i++;
    } else if (/\s/.test(ch) && !buf) {
      i++; // separator between numbers
    } else {
      buf += ch; i++;
    }
  }
  flush();
  return { tiles, texts };
}

// Walk wordBankOrder and resolve each slot: tile slots take the next tile
// pick, target slots the next typed text. Returns [{tok, value}] per token
// (value null = slot not filled yet).
function _resolveWordBankSlots(text) {
  const { tiles, texts } = _splitWordBankInput(text);
  let ti = 0, xi = 0;
  return wordBankOrder.map(tok => {
    if (tok.type === 'pre') return { tok, value: tok.char };
    if (tok.type === 'char') {
      if (ti >= tiles.length) return { tok, value: null };
      const part = tiles[ti++];
      const n = parseInt(part, 10);
      const tile = isNaN(n) ? null : wordBankTokens.find(t => t.num === n);
      return { tok, value: tile ? tile.char : part, num: tile?.num };
    }
    return { tok, value: xi < texts.length ? texts[xi++] : null };
  });
}

function _parseWordBankInput(text) {
  const slots = _resolveWordBankSlots(text);
  // Stop after the last filled slot: pre-placed tokens past what the user
  // typed don't count as part of the answer — unless every slot is filled:
  // then the sentence is complete and its pre-placed tail ("mar tranquilo.")
  // belongs to the answer too (otherwise a fully correct answer scores ~70%).
  const allFilled = slots.every(s => s.tok.type === 'pre' || s.value != null);
  if (allFilled) return slots.map(s => s.value);
  let last = -1;
  slots.forEach((s, i) => { if (s.tok.type !== 'pre' && s.value != null) last = i; });
  return slots.slice(0, last + 1).filter(s => s.value != null).map(s => s.value);
}

function updateWordBankPreview(text) {
  const usedNums = new Set();
  // Reset: empty target slot falls back to its faint German hint, others to ＿
  document.querySelectorAll('.wb-skel-blank[data-slot]').forEach(span => {
    if (span.dataset.de) { span.textContent = span.dataset.de; span.classList.add('wb-de-hint'); }
    else span.textContent = '＿';
  });

  let slotIdx = 0;
  for (const { tok, value, num } of _resolveWordBankSlots(text)) {
    if (tok.type === 'pre') continue;
    const span = document.querySelector(`.wb-skel-blank[data-slot="${slotIdx++}"]`);
    if (value == null || !span) continue;
    if (num != null) usedNums.add(num);
    span.textContent = value;
    // target word filled: replace faint German hint with the typed text
    if (tok.type !== 'char') span.classList.remove('wb-de-hint');
  }

  // Grey out used tile buttons
  document.querySelectorAll('.wb-token-btn').forEach(btn => {
    const num = parseInt(btn.querySelector('.wb-num').textContent, 10);
    btn.classList.toggle('wb-used', usedNums.has(num));
  });
}

function wordBankAddToken(num) {
  const inp = document.getElementById('word-bank-input');
  const cur = inp.value.trim();
  inp.value = cur ? cur + ' ' + num : String(num);
  updateWordBankPreview(inp.value);
  autoFocus(inp);
}

// #1569: a form card's headword "comprobar · Presente" shown as two fields:
// the infinitive as the word, the tense as a tag. The server sends
// form_lemma/form_tense (database.form_card_view); the regex is the fallback
// for objects that skipped that read path. Chinese grammar notes never split.
function formCardParts(c) {
  if (!c) return null;
  if (c.form_lemma && c.form_tense) return { word: c.form_lemma, tense: c.form_tense };
  if (c.note_type !== 'grammar') return null;
  if ((c.lang || c.word_lang || currentCardLang()) === 'zh') return null;
  const m = /^(.+?) · (\S.*)$/.exec(c.word_zh || '');
  return m ? { word: m[1], tense: m[2] } : null;
}

// #1569: write a headword into `el` and the tense tag into `tagEl` (if any).
function _setHeadword(el, tagEl, c, article) {
  const parts = formCardParts(c);
  if (el) el.textContent = parts ? parts.word : _withArticle(c?.word_zh || '', article);
  if (tagEl) {
    tagEl.hidden = !parts;
    tagEl.textContent = parts ? parts.tense : '';
  }
}

// #1442: form cards (#1296) keep the whole conjugation row in definition_de,
// so it must never be used as a front-side hint: it is the answer. Returns
// the infinitive for a form card ("estar · Presente" → "estar"), else ''.
function formCardLemma(c) {
  if (!c || c.note_type !== 'grammar') return '';
  const m = /^(\S+) · \S/.exec(c.word_zh || '');
  return m ? m[1] : '';
}

// #1444: German word for a form card's front hints. definition_de is the verb's
// meaning (the server swaps out the stored conjugation row); since #1569 the
// whole gloss ("probieren, kosten, schmecken"), not just the first sense —
// the first one alone often did not fit the sentence. The infinitive is the
// fallback. Returns '' for other cards.
function formCardHint(c) {
  const lemma = formCardLemma(c);
  if (!lemma) return '';
  if (c.conjugation_row === undefined) return lemma;
  return String(c.definition_de || '').trim() || lemma;
}

// #1976: the German person ("du", "er/sie/es") of a Spanish/French verb in the
// cloze sentence, shown in front of the German hint in the blank. Returns ''
// for anything that is no conjugated verb. Pure function (no DOM/global access).
function verbPersonHint(card, sentence, lang) {
  if (lang === 'zh' || !card?.form_persons || !Object.keys(card.form_persons).length) return '';
  const zh = sentence?.sentence_zh;
  if (!zh) return '';

  // subject pronoun -> [person code, German label]
  const pronouns = lang === 'es' ? {
    'yo': ['1s', 'ich'], 'tú': ['2s', 'du'], 'él': ['3s', 'er'], 'ella': ['3s', 'sie'],
    'usted': ['3s', 'Sie'], 'nosotros': ['1p', 'wir'], 'nosotras': ['1p', 'wir'],
    'vosotros': ['2p', 'ihr'], 'vosotras': ['2p', 'ihr'], 'ellos': ['3p', 'sie'],
    'ellas': ['3p', 'sie'], 'ustedes': ['3p', 'Sie'],
  } : {
    'je': ['1s', 'ich'], "j'": ['1s', 'ich'], 'tu': ['2s', 'du'], 'il': ['3s', 'er'],
    'elle': ['3s', 'sie'], 'on': ['3s', 'man'], 'nous': ['1p', 'wir'],
    'ils': ['3p', 'sie'], 'elles': ['3p', 'sie'],
  };
  // clitics and negation that may stand between the subject and the verb
  const clitics = new Set((lang === 'es'
    ? 'no me te se le les la lo las los nos os'
    : "ne n' me m' te t' se s' le la l' les lui leur y en nous vous").split(' '));

  // Where the verb form stands: the longest known form overlapping the target.
  const target = resolveTargetSurfaces(zh, card.word_zh, card.word_forms || [], lang)[0];
  let verbStart = null, verbEnd = null, matched = [];
  for (const key of Object.keys(card.form_persons).sort((a, b) => b.length - a.length)) {
    const escaped = key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/['’]/g, "['’]")
      // compound tenses may be split: "n'ai pas parlé", "ha ya hablado"
      .replace(/ /g, '\\s+(?:[\\p{L}\\p{M}]+\\s+){0,2}');
    // French participles agree: "sont souvenus" also finds "sont souvenues"
    const agree = lang === 'fr' && key.includes(' ') ? 'e?s?' : '';
    const re = new RegExp(`(?<![\\p{L}\\p{M}])${escaped.replace(agree ? /s$/ : /$^/, 's?')}${agree}(?![\\p{L}\\p{M}])`, 'giu');
    const hit = [...zh.matchAll(re)]
      .find(m => !target || (m.index < target[1] && m.index + m[0].length > target[0]));
    if (!hit) continue;
    verbStart = hit.index;
    verbEnd = hit.index + hit[0].length;
    matched = card.form_persons[key];
    break;
  }

  // Person codes: the sentence's own slot when it has a single target word,
  // otherwise whatever the matched form can be.
  let codes;
  if (sentence.verb_slot && (sentence.word_ids || []).length <= 1) {
    const [tense, person] = sentence.verb_slot.split(':');
    if (!person) return '';
    codes = [tense.startsWith('imp') ? 'i' + person : person];
    if (verbStart == null && target) [verbStart, verbEnd] = target;
  } else {
    codes = matched;
    const imp = codes.filter(c => c.startsWith('i'));
    const plain = codes.filter(c => !c.startsWith('i'));
    if (imp.length && plain.length) {
      const before = zh.slice(0, verbStart);
      codes = zh.includes('!') && (!before || /[¡¿,.!?:;«"“-]\s*$/.test(before)) ? imp : plain;
    }
  }
  if (!codes.length) return '';

  const de = sentence.sentence_de || '';
  // German polite address: a capitalised Sie/Ihnen that does not open a sentence
  const formal = /[^.!?…:"„“»«\s]\s+(Sie|Ihnen)\b/.test(de);
  const youPlural = () => {
    if (lang === 'es') return 'ihr';
    if (formal) return 'Sie';
    return /\bihr\b|\beuch\b/i.test(de) ? 'ihr' : 'ihr/Sie';
  };

  if (codes[0].startsWith('i')) {
    const imperative = { i2s: 'du', i3s: 'Sie', i1p: 'wir', i3p: 'Sie' };
    return [...new Set(codes.map(c => c === 'i2p' ? youPlural() : imperative[c]).filter(Boolean))].join('/');
  }

  // A subject pronoun in the sentence decides.
  const subject = word => {
    const entry = pronouns[word.toLowerCase().replace('’', "'")];
    return entry && codes.includes(entry[0]) ? entry[1] : '';
  };
  if (verbStart != null) {
    let before = zh.slice(0, verbStart);
    let m;
    while ((m = /([\p{L}\p{M}]+['’]?)\s*$/u.exec(before))) {
      const label = subject(m[1]);
      if (label) return label;
      if (!clitics.has(m[1].toLowerCase().replace('’', "'"))) break;
      before = before.slice(0, m.index);
    }
    // inversion: "parles-tu", "parle-t-il", "¿Habla usted…?"
    const inv = (lang === 'fr' ? /^-(?:t-)?([\p{L}\p{M}]+)/u : /^\s+([\p{L}\p{M}]+)/u).exec(zh.slice(verbEnd));
    const inverted = inv ? subject(inv[1]) : '';
    if (inverted) return inverted;
  }

  // No pronoun: narrow an ambiguous form down by the German sentence.
  if (codes.length > 1 && de) {
    const needs = { '1s': /\bich\b/i, '2s': /\bdu\b/i, '1p': /\bwir\b/i, '2p': /\bihr\b|\bSie\b/i };
    let kept = codes.filter(c => !needs[c] || needs[c].test(de));
    if (kept.includes('1s') && /\bich\b/i.test(de) && !/\b(er|sie|es)\b/i.test(de)) {
      kept = kept.filter(c => c !== '3s');
    }
    if (kept.length) codes = kept;
  }

  const polite = lang === 'es' && formal;
  const labelOf = {
    '1s': 'ich', '2s': 'du', '3s': polite ? 'Sie' : 'er/sie/es',
    '1p': 'wir', '2p': youPlural(), '3p': polite ? 'Sie' : 'sie',
  };
  return [...new Set(codes.map(c => labelOf[c]).filter(Boolean))].join('/');
}

async function renderWordBankUI() {
  await _buildWordBank();
  if (!wordBankOrder.length) {
    // Sentence not loaded / no match — clear any stale skeleton + tiles from the
    // previous card instead of leaving them on screen as a wrong sentence.
    document.getElementById('word-bank-skeleton')?.replaceChildren();
    document.getElementById('word-bank-tokens')?.replaceChildren();
    return;
  }

  // Sentence skeleton: pre-placed tokens shown as text, blanks for tiles/target (data-slot for live update)
  const skelEl = document.getElementById('word-bank-skeleton');
  if (skelEl) {
    // Negative letter-spacing suits single hanzi but squeezes Latin words (#1341)
    skelEl.classList.toggle('wb-latin', currentCardLang() !== 'zh');
    const escAttr = s => String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    // Hint shown faintly inside the target word's blank (first target only):
    // prefer the German definition, fall back to English when no German exists
    // (form cards: first German sense via formCardHint, #1444).
    let deHint = (formCardHint(card) || card.definition_de || card.definition || '').trim();
    // #1976: conjugated verbs name the person first, "(du) sprechen"
    const person = deHint ? verbPersonHint(card, sentence, currentCardLang()) : '';
    if (person) deHint = `(${person}) ${deHint}`;
    let deShown = false;
    let slotIdx = 0;
    skelEl.innerHTML = wordBankOrder.map(tok => {
      if (tok.type === 'pre') return `<span class="wb-skel-pre">${tok.char}</span>`;
      const slot = slotIdx++;
      if (tok.type === 'target' && deHint && !deShown) {
        deShown = true;
        return `<span class="wb-skel-blank wb-de-hint" data-slot="${slot}" data-de="${escAttr(deHint)}">${escAttr(deHint)}</span>`;
      }
      return `<span class="wb-skel-blank" data-slot="${slot}">＿</span>`;
    }).join('');
    // #1346: the pre-placed words are already given away, so they may be
    // looked up like on the back. Segment only their text — the German hint
    // and the blanks are not part of the sentence. setWordTable([]) first for
    // the same reason as on the back (stale list from the previous screen).
    const isZhCard = currentCardLang() === 'zh';
    const preText = wordBankOrder.filter(t => t.type === 'pre').map(t => t.char).join(isZhCard ? '' : ' ');
    setWordTable([], currentCardLang());
    _makeWordsTappable(skelEl, preText);
  }

  const tokensEl = document.getElementById('word-bank-tokens');
  tokensEl.innerHTML = wordBankTokens.map(tok =>
    `<button class="wb-token-btn" onmousedown="event.preventDefault()" onclick="wordBankAddToken(${tok.num})">`
    + `<span class="wb-num">${tok.num}</span>`
    + `<span class="wb-char">${tok.char}</span>`
    + `</button>`
  ).join('');

  if (_bankPinyinAvailable()) _renderBankPinyin();
  const inp = document.getElementById('word-bank-input');
  inp.value = '';
  userInput = '';
  setTimeout(() => autoFocus(inp), 80);
}

function _renderMultiRatingIfNeeded() {
  document.getElementById('rating-row').style.display = '';
  _renderConjRatingRow();
}

// ── Conjugation rating (verb slots → Musterkarten) ───────────────────
// null = no choice (nothing is sent), true = richtig, false = falsch.
// When the row is shown it starts at true (richtig), see _renderConjRatingRow.
let _conjChoice = null;
// A 1-4 rating pressed before richtig/falsch is remembered here and submitted
// as soon as the conjugation is rated, so the rating needs only one press.
let _conjPendingRating = null;

function _setConjPendingRating(rating) {
  _conjPendingRating = rating;
  document.querySelectorAll('.r-btn').forEach(b => {
    b.classList.toggle('r-pending', rating != null && b.getAttribute('onclick') === `rate(${rating})`);
  });
}

function _resetConjRating() {
  _conjChoice = null;
  _setConjPendingRating(null);
  const row = document.getElementById('conj-rating-row');
  if (row) row.style.display = 'none';
  _syncConjButtons();
}

function _syncConjButtons() {
  document.getElementById('conj-btn-ok')?.classList.toggle('active', _conjChoice === true);
  document.getElementById('conj-btn-fail')?.classList.toggle('active', _conjChoice === false);
}

// Form cards (tener · Indefinido) only drill the conjugation, so the rating row is
// redundant there: derive conj_ok from the card rating (Again = wrong, else right).
// Returns null when nothing should be reported.
function _derivedConjOk(c, s, rating) {
  if (!formCardLemma(c)) return null;
  if (!(s?.conj_rating && s?.conj_pattern && s?.id != null)) return null;
  return rating > 1 ? 1 : 0;
}

function _renderConjRatingRow() {
  const row = document.getElementById('conj-rating-row');
  if (!row) return;
  // Form cards: no manual row, the rating is derived in rate().
  const show = !!(sentence?.conj_rating && sentence?.conj_pattern && sentence?.id != null && !formCardLemma(card));
  row.style.display = show ? '' : 'none';
  row.classList.remove('conj-need');
  _setConjPendingRating(null);
  // Default = richtig: only a wrong conjugation needs an active click (✗ / i).
  _conjChoice = show ? true : null;
  const lbl = document.getElementById('conj-rating-pattern');
  if (lbl) lbl.textContent = show ? (sentence.conj_pattern_label || '') : '';
  _syncConjButtons();
}

function setConjChoice(ok) {
  const row = document.getElementById('conj-rating-row');
  if (!row || row.style.display === 'none') return;
  // richtig is the default: clicking the active ✗ goes back to ✓, never to "no choice".
  _conjChoice = (_conjChoice === ok && !ok) ? true : ok;
  row.classList.remove('conj-need');
  _syncConjButtons();
  if (_conjChoice !== null && _conjPendingRating != null) {
    const pending = _conjPendingRating;
    _setConjPendingRating(null);
    rate(pending);
  }
}

// ── Review operation identity (#1748, T21/T22) ──────────────────────────────
// Every rating carries a client-made op_id so the server can recognise a retry
// (lost response, double tap) and answer with the stored result instead of
// reviewing twice. The same rating of the same card keeps its op_id until the
// server answered it. client_session scopes Undo to this browser tab.
const _CLIENT_SESSION_KEY = 'bbm.clientSession';
let _clientSessionFallback = null;   // sessionStorage unavailable (private mode)
let _pendingOp = null;               // {cardId, rating, opId} of the unanswered rating
let _rateInFlight = null;            // card id whose rating request is running

function _newOpId() {
  if (window.crypto && typeof window.crypto.randomUUID === 'function') {
    return window.crypto.randomUUID();
  }
  let s = '';
  for (let i = 0; i < 32; i++) s += Math.floor(Math.random() * 16).toString(16);
  return s;
}

function _clientSession() {
  try {
    let s = sessionStorage.getItem(_CLIENT_SESSION_KEY);
    if (!s) {
      s = _newOpId();
      sessionStorage.setItem(_CLIENT_SESSION_KEY, s);
    }
    return s;
  } catch (e) {
    // Storage blocked: a per-page-load id still scopes Undo to this tab.
    if (!_clientSessionFallback) _clientSessionFallback = _newOpId();
    return _clientSessionFallback;
  }
}

function _opIdFor(cardId, rating) {
  if (!_pendingOp || _pendingOp.cardId !== cardId || _pendingOp.rating !== rating) {
    _pendingOp = { cardId, rating, opId: _newOpId() };
  }
  return _pendingOp.opId;
}

// POST /api/review. api() cannot be used: it drops the body of a 409, and the
// stale_card answer carries the card to show instead.
async function _postReview(url, opts = {}) {
  let r;
  try {
    r = await fetch(url, { method: 'POST', ...opts });
  } catch (netErr) {
    // No response at all (offline, dead connection): rate() retries with the same op_id.
    const err = new Error('Network unavailable');
    err.network = true;
    throw err;
  }
  if (r.status === 401) {
    location.href = '/login';
    throw new Error('POST /api/review → 401 (redirecting to login)');
  }
  let body = null;
  try { body = await r.json(); } catch (e) { /* error without a JSON body */ }
  if (r.status === 409 && body && body.detail === 'stale_card') {
    return { stale: true, card: body.card || null };
  }
  if (!r.ok) {
    const detail = body && typeof body.detail === 'string' ? body.detail : '';
    throw new Error(detail || `POST /api/review → ${r.status}`);
  }
  return body;
}

// ── "Good" preview and background rating (#1940) ────────────────────────────
// While a card is on screen the server is asked what would follow "Good"
// (/api/review/peek, nothing is stored). Pressing Good then shows that card at
// once and saves the rating in the background. Without a usable preview
// everything works as before.
let _goodPeek = null;      // {cardId, version, ctx, at, data}
let _peekBusy = false;     // one peek request at a time
let _peekAgain = false;    // asked while busy: run once more afterwards
let _peekTimer = null;
const _PEEK_REFRESH_MS = 20000;
const _PEEK_MAX_AGE_MS = 10 * 60 * 1000;
let _bgRating = null;      // {url, cardId, word, nextId, opId, attempt}

// Query parameters describing the current review session.
function _reviewCtxQuery() {
  let q = '';
  if (unfinishedMode) q += `&unfinished_mode=true&unfinished_scope=${_unfinishedScope}`;
  else if (rootDeckId) q += `&root_deck_id=${rootDeckId}`;
  else if (deckId) q += `&parent_deck_id=${deckId}`;
  return q + _langQP('&');
}

// One-shot prefetch of the JSON the next card will ask for: url → Promise<json|null>.
const _preFetched = new Map();
function _prefetchJson(url) {
  const p = fetch(url)
    .then(r => r.ok ? r.json() : null)
    .catch(e => { console.debug('prefetch failed, loadCard will fetch again', e); return null; });
  _preFetched.set(url, p);
  return p;
}
function _getJsonPrefetched(url) {
  const fresh = () => fetch(url).then(r => r.ok ? r.json() : null);
  const pre = _preFetched.get(url);
  if (!pre) return fresh();
  _preFetched.delete(url);
  return pre.then(d => d === null ? fresh() : d);
}

function _peekMatchesCard(p) {
  return !!p && !!card && p.cardId === card.id && p.version === card.version
    && p.ctx === _reviewCtxQuery();
}

async function _requestGoodPeek() {
  if (!card || !card.version || _currentView !== 'review' || _bgRating || _rateInFlight !== null) return;
  if (_peekBusy) { _peekAgain = true; return; }
  if (_peekMatchesCard(_goodPeek) && Date.now() - _goodPeek.at <= _PEEK_REFRESH_MS) return;
  const want = { cardId: card.id, version: card.version, ctx: _reviewCtxQuery() };
  _peekBusy = true;
  try {
    const r = await fetch(`/api/review/peek?card_id=${want.cardId}&rating=3${want.ctx}`
      + `&card_version=${encodeURIComponent(want.version)}`);
    // Only an optimisation: on any failure the normal rating path works as before.
    if (!r.ok) { console.debug('review peek not available', r.status); return; }
    const data = await r.json();
    if (!_peekMatchesCard(want)) return;
    _goodPeek = { ...want, at: Date.now(), data };
    _warmPeekedCard(data.next_card);
  } catch (e) {
    // Same as above: the preview is optional, rate() does not depend on it.
    console.debug('review peek failed', e);
  } finally {
    _peekBusy = false;
    if (_peekAgain) { _peekAgain = false; _requestGoodPeek(); }
  }
}

// Load what the previewed card needs: word details, sentence, audio.
function _warmPeekedCard(next) {
  _preFetched.clear();
  if (!next) return;
  _prefetchJson(`/api/word/${next.word_id}`);
  const known = quickMode ? null : next.again_sentence
    || story?.sentences?.find(s => s.word_ids?.includes(next.word_id))
    || null;
  const warm = s => _warmAudio(_ttsUrl(s?.sentence_zh || next.word_zh,
    (s?.sentence_zh && s.lang) || next.word_lang || currentCardLang()));
  if (!known && rootDeckId && !unfinishedMode && !quickMode) {
    _prefetchJson(`/api/sentence-for-word/${next.word_id}?card_id=${next.id}`)
      .then(d => warm(d?.sentence));
  } else {
    warm(known);
  }
}

// The preview that "Good" may use right now, or null.
function _usablePeek(rating) {
  const p = _goodPeek;
  if (rating !== 3 || _bgRating || _pendingOp) return null;
  if (!_peekMatchesCard(p) || Date.now() - p.at >= _PEEK_MAX_AGE_MS) return null;
  const next = p.data?.next_card;
  // A sibling card of the same word is changed by this very rating: wait for the server.
  if (!next || next.id === card.id || next.word_id === card.word_id) return null;
  return p.data;
}

// What follows every stored rating.
function _afterRatingSaved() {
  if (typeof invalidateHomeCalendar === 'function') invalidateHomeCalendar();
  if (typeof invalidateHomeEvolution === 'function') invalidateHomeEvolution();
  api('GET', `/api/retention?days=0${_langQP('&')}`).then(r => {
    _retentionData = r;
    _updateReviewRRBadge(deckId);
  }).catch(() => {});
}

// Send (or join the running send of) the background rating. Resolves to
// 'none' | 'saved' | 'network' | 'failed', never rejects. 'network' keeps the
// job, so the retry uses the same op_id.
function _attemptBackgroundRating() {
  const job = _bgRating;
  if (!job) return Promise.resolve('none');
  if (job.attempt) return job.attempt;
  const attempt = (async () => {
    try {
      const result = await _postReview(job.url, { keepalive: true });
      _bgRating = null;
      if (result.stale) {
        showNotice(typeof uiLanguage === 'function' && uiLanguage() === 'de'
          ? `Die Bewertung von „${job.word}“ wurde nicht gespeichert, weil die Karte an anderer Stelle geändert wurde. Wenn sie noch fällig ist, erscheint sie erneut.`
          : `The rating of "${job.word}" was not saved: the card was changed elsewhere. It will come back if it is still due.`);
        return 'failed';
      }
      _rateRetryAttempt = 0;
      _setOfflineNote(false);
      _afterRatingSaved();
      // The server may name another next card than the one on screen. Keep the
      // shown one: ratings are accepted in any order, so the other comes next.
      if (_currentView === 'review' && card?.id === job.nextId) _renderReviewCounts(result.counts);
      if (_rateInFlight === null) _requestGoodPeek();
      return 'saved';
    } catch (e) {
      if (e && e.network) {
        _setOfflineNote(true);
        _scheduleRateRetry();
        return 'network';
      }
      _bgRating = null;
      showError(typeof uiLanguage === 'function' && uiLanguage() === 'de'
        ? `Die Bewertung von „${job.word}“ wurde nicht gespeichert: ${e.message}`
        : `Rating of "${job.word}" was not saved: ${e.message}`);
      return 'failed';
    }
  })();
  job.attempt = attempt;
  window._ratingBarrier = attempt;   // api() waits for it (shared.js)
  attempt.finally(() => {
    job.attempt = null;
    if (window._ratingBarrier === attempt) window._ratingBarrier = null;
  });
  return attempt;
}

// Before an action that builds on the last rating: make sure it is stored.
function _settleBackgroundRating() {
  return _attemptBackgroundRating();
}

// ── Submit rating ───────────────────────────────────────────────────────────
async function rate(rating) {
  // The conjugation must be rated first: otherwise 1-4 rates the card and the
  // richtig/falsch choice is silently skipped.
  const _conjRowGate = document.getElementById('conj-rating-row');
  if (_conjRowGate && _conjRowGate.style.display !== 'none' && _conjChoice === null) {
    _setConjPendingRating(rating);
    _conjRowGate.classList.remove('conj-need');
    void _conjRowGate.offsetWidth;   // restart the animation on repeated presses
    _conjRowGate.classList.add('conj-need');
    return;
  }
  // Double tap / key repeat: ignore a second rating while one is in flight.
  if (_rateInFlight === card.id) return;
  _rateInFlight = card.id;
  _clearRateRetryTimer();
  document.querySelectorAll('.r-btn').forEach(b => b.disabled = true);
  const _ratingRow = document.getElementById('rating-row');
  if (_ratingRow) _ratingRow.setAttribute('aria-busy', 'true');   // CSS: pressed look while in flight
  let _cardMs = null;
  if (_timerStart) {
    // Cap at 40s: time spent past that likely isn't real study time.
    _cardMs = Math.min(Date.now() - _timerStart, _TIMER_CAP_MS);
    _sessionTotalMs += _cardMs;
    _sessionRatedCount++;
    _updateAvgTimeBadge();
  }
  try {
    let url = `/api/review?card_id=${card.id}&rating=${rating}`;
    if (_cardMs != null) url += `&duration_ms=${_cardMs}`;
    const noteInput = document.getElementById('next-note-input');
    if (noteInput) url += `&next_note=${encodeURIComponent(noteInput.value)}`;
    url += _reviewCtxQuery();
    const _convRow = document.getElementById('conj-rating-row');
    if (_conjChoice !== null && sentence?.id != null && _convRow && _convRow.style.display !== 'none') {
      url += `&conj_ok=${_conjChoice ? 1 : 0}&sentence_id=${sentence.id}`;
    }
    // Form cards hide the row (it would be redundant): derive conj_ok from the rating.
    // The row is hidden there, so the block above never fires - no double append.
    const _derived = _derivedConjOk(card, sentence, rating);
    if (_derived !== null) url += `&conj_ok=${_derived}&sentence_id=${sentence.id}`;
    const reviewedId = card.id;
    const peek = _usablePeek(rating);   // before _opIdFor(), which sets _pendingOp
    const opId = _opIdFor(reviewedId, rating);
    url += `&op_id=${encodeURIComponent(opId)}`;
    url += `&client_session=${encodeURIComponent(_clientSession())}`;
    if (card.version) url += `&card_version=${encodeURIComponent(card.version)}`;
    if (peek) {
      // #1940: show the previewed card at once, save the rating in the background.
      _pendingOp = null;
      _goodPeek = null;
      _bgRating = { url, cardId: reviewedId, word: card.word_zh, nextId: peek.next_card.id,
                    opId, attempt: null };
      _attemptBackgroundRating();   // starts the request before the next card loads
      _flashUndoChip();
      _sessionReviewedCount++;
      if (peek.transition?.changed) showStateChangeAnim(peek.transition);
      if (unfinishedMode || rootDeckId) category = peek.next_card.category;
      loadCard(peek.next_card, peek.counts);
      document.getElementById('undo-btn').disabled = false;
      return;   // the rating buttons come back with revealAnswer(), as usual
    }
    if (_bgRating) {
      // The previous rating goes first.
      if (await _settleBackgroundRating() === 'network') {
        const err = new Error('Network unavailable');
        err.network = true;
        throw err;
      }
    }
    const result = await _postReview(url);
    if (result.stale) {
      // The card was changed elsewhere (another tab or device): show its
      // current state instead of advancing blindly.
      _pendingOp = null;
      showNotice(uiText('This card was changed elsewhere. Showing its current state.'));
      if (result.card) {
        if (unfinishedMode || rootDeckId) category = result.card.category;
        loadCard(result.card, _lastCounts);
      }
      document.querySelectorAll('.r-btn').forEach(b => b.disabled = false);
      return;
    }
    _pendingOp = null;
    _rateRetryAttempt = 0;
    _setOfflineNote(false);
    _flashUndoChip();
    _sessionReviewedCount++;
    if (result.transition?.changed) showStateChangeAnim(result.transition);
    _afterRatingSaved();
    if (!result.next_card) {
      _lastCounts = result.counts || _lastCounts;
      rootDeckId = null;
      unfinishedMode = false;
      showView('done');
      return;
    }
    if (unfinishedMode || rootDeckId) category = result.next_card.category;
    loadCard(result.next_card, result.counts);
    document.getElementById('undo-btn').disabled = false;
  } catch (e) {
    // _pendingOp stays: tapping the same rating again retries with the same
    // op_id, so a response that was lost cannot rate the card twice.
    document.querySelectorAll('.r-btn').forEach(b => b.disabled = false);
    if (e && e.network && _pendingOp) {
      // Connection problem: a small notice and automatic retries, no error popup.
      _setOfflineNote(true);
      _scheduleRateRetry();
    } else {
      showError(uiText('Submit failed:') + ' ' + e.message);
    }
  } finally {
    _rateInFlight = null;
    if (_ratingRow) _ratingRow.removeAttribute('aria-busy');
  }
}

// ── Tap protection (T61, #1748) ─────────────────────────────────────────────
// Show Answer and the four ratings share one spot at the bottom of a phone, so
// a double tap on "Show answer" lands on "Good" and a double tap on "Good"
// flips the next card. Real touch/pen taps are ignored for a short moment after
// the card changes side. Keyboard activation (click.detail === 0) and mouse are
// never delayed; the in-flight guard in rate() covers every input.
const _RATING_GUARD_MS = 250;
const _REVEAL_GUARD_MS = 300;
let _ratingArmedAt = 0;
let _revealArmedAt = 0;
let _lastPointerType = 'mouse';
let _ratingArmTimer = null;

function _armRatingGuard() {
  _ratingArmedAt = performance.now() + _RATING_GUARD_MS;
  const row = document.getElementById('rating-row');
  if (!row || _lastPointerType === 'mouse') return;
  row.classList.add('r-arming');   // visible: the buttons fade in instead of silently ignoring taps
  clearTimeout(_ratingArmTimer);
  _ratingArmTimer = setTimeout(() => row.classList.remove('r-arming'), _RATING_GUARD_MS);
}
function _armRevealGuard() {
  _revealArmedAt = performance.now() + _REVEAL_GUARD_MS;
}
function _installTapGuards() {
  document.addEventListener('pointerdown', e => { _lastPointerType = e.pointerType || 'mouse'; }, true);
  const swallowEarlyTap = (armedAt, e) => {
    if (e.detail > 0 && _lastPointerType !== 'mouse' && performance.now() < armedAt()) {
      e.stopPropagation();
      e.preventDefault();
    }
  };
  const ratingRow = document.getElementById('rating-row');
  if (ratingRow) ratingRow.addEventListener('click', e => swallowEarlyTap(() => _ratingArmedAt, e), true);
  const revealBtn = document.getElementById('reveal-btn');
  if (revealBtn) revealBtn.addEventListener('click', e => swallowEarlyTap(() => _revealArmedAt, e), true);
}
_installTapGuards();

// ── Retry after a network failure (T61) ─────────────────────────────────────
// rate() keeps _pendingOp when the request got no answer; retrying sends the
// same op_id, so the server cannot rate the card twice.
let _rateRetryTimer = null;
let _rateRetryAttempt = 0;
const _RATE_RETRY_DELAYS_MS = [1000, 3000, 8000];

function _setOfflineNote(on) {
  const el = document.getElementById('review-offline-note');
  if (el) el.hidden = !on;
}
function _clearRateRetryTimer() {
  if (_rateRetryTimer) { clearTimeout(_rateRetryTimer); _rateRetryTimer = null; }
}
function _scheduleRateRetry() {
  _clearRateRetryTimer();
  // After the last attempt wait for the `online` event or the page coming back.
  if (_rateRetryAttempt >= _RATE_RETRY_DELAYS_MS.length) return;
  const delay = _RATE_RETRY_DELAYS_MS[_rateRetryAttempt++];
  _rateRetryTimer = setTimeout(_retryPendingRating, delay);
}
async function _retryPendingRating() {
  _clearRateRetryTimer();
  // #1940: an unsaved background rating goes first; on 'network' it has already
  // scheduled the next attempt.
  if (_bgRating && await _attemptBackgroundRating() === 'network') return;
  if (!_pendingOp || _rateInFlight !== null || !card || card.id !== _pendingOp.cardId) return;
  rate(_pendingOp.rating);
}
window.addEventListener('online', () => {
  if (!_pendingOp && !_bgRating) return;
  _rateRetryAttempt = 0;
  _retryPendingRating();
});

// ── Resume after an interruption (T61) ──────────────────────────────────────
// iOS drops background tabs and phones sleep mid-session. The session's
// coordinates live in sessionStorage (per tab, gone when the tab closes), so a
// reload or a wake-up brings the user back to the current card, not to home.
const _REVIEW_PTR_KEY = 'bbm.reviewResume';
const _REVIEW_PTR_MAX_AGE_MS = 12 * 3600 * 1000;

function _saveReviewPointer() {
  try {
    sessionStorage.setItem(_REVIEW_PTR_KEY, JSON.stringify({
      deckId, category, deckName, rootDeckId,
      unfinishedMode, unfinishedScope: _unfinishedScope,
      quick: !!quickMode, multi: !!_multiLangSession, existing: !!_existingSentencesSession,
      lang: activeLang(), ts: Date.now(),
    }));
  } catch (e) {
    console.warn('review resume pointer not saved', e);   // storage blocked: resume simply is not offered
  }
}
function _clearReviewPointer() {
  try { sessionStorage.removeItem(_REVIEW_PTR_KEY); } catch (e) { /* storage blocked: nothing to clear */ }
}
function _readReviewPointer() {
  try {
    const raw = sessionStorage.getItem(_REVIEW_PTR_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw);
    if (!p || typeof p.ts !== 'number' || Date.now() - p.ts > _REVIEW_PTR_MAX_AGE_MS) return null;
    if (p.deckId == null && !p.unfinishedMode && p.rootDeckId == null) return null;
    return p;
  } catch (e) {
    console.warn('review resume pointer unreadable', e);
    return null;
  }
}
// Read once at load: boot's showView('decks') clears the stored pointer.
const _reviewResumeAtLoad = _readReviewPointer();

// The card the server currently wants reviewed for this session.
function _fetchCurrentCardData() {
  if (unfinishedMode) return api('GET', `/api/today-unfinished?scope=${_unfinishedScope}${_langQP('&')}`);
  if (rootDeckId) return api('GET', `/api/today-mixed/${rootDeckId}${_langQP('?')}`);
  return api('GET', `/api/today/${deckId}/${category}${_langQP('?')}`);
}

// Called by boot.js after the deck list has loaded. Returns true when it
// put the user back into the session.
async function resumeReviewIfInterrupted() {
  const p = _reviewResumeAtLoad;
  if (!p) return false;
  deckId = p.deckId;
  category = p.category;
  deckName = p.deckName || deckName;
  rootDeckId = p.rootDeckId || null;
  unfinishedMode = !!p.unfinishedMode;
  if (p.unfinishedScope) _unfinishedScope = p.unfinishedScope;
  quickMode = !!p.quick || wordsOnlySession(p.multi, p.lang);
  _multiLangSession = !!p.multi;
  _existingSentencesSession = !quickMode && !!p.existing;
  if (!p.multi) _setLangQuiet(p.lang);
  story = null;
  try {
    const data = await _fetchCurrentCardData();
    if (!data || !data.card) {
      // Nothing left to review: the session ended while the page was away.
      rootDeckId = null; unfinishedMode = false; quickMode = false; _multiLangSession = false;
      _clearReviewPointer();
      return false;
    }
    if (!unfinishedMode && !rootDeckId && !quickMode) {
      // The sentence of today's story; without it the card still shows its word.
      try {
        // "Use today's sentences" session (#1817): the virtual story, not the stored one.
        story = _existingSentencesSession
          ? await api('GET', `/api/story/${deckId}/${category}/existing${_langQP('?')}`)
          : await api('GET', `/api/story/${deckId}/${category}?no_generate=true${_langQP('&')}`);
      } catch (e) { console.warn('resume: story not loaded', e); }
    } else if (_existingSentencesSession && rootDeckId) {
      try {
        story = await api('GET', `/api/story/${rootDeckId}/unified/existing${_langQP('?')}`);
      } catch (e) { console.warn('resume: existing sentences not loaded', e); }
    }
    if (unfinishedMode || rootDeckId) category = data.card.category;
    navPush('review');
    showView('review');
    loadCard(data.card, data.counts);
    return true;
  } catch (e) {
    rootDeckId = null; unfinishedMode = false; quickMode = false; _multiLangSession = false;
    _clearReviewPointer();
    showError(uiText('Could not resume your session:') + ' ' + e.message);
    return false;
  }
}

// Phone woke up or the tab came back: retry an unsent rating, and when the page
// was away for a while, fetch the current card (it may have been answered on
// another device).
let _reviewHiddenAt = 0;
document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState === 'hidden') { _reviewHiddenAt = Date.now(); return; }
  if (_currentView !== 'review') return;
  if (_pendingOp || _bgRating) {
    _rateRetryAttempt = 0;
    _retryPendingRating();
    return;
  }
  if (!_reviewHiddenAt || Date.now() - _reviewHiddenAt < 30000 || _rateInFlight !== null) return;
  _reviewHiddenAt = 0;
  const shownId = card && card.id;
  try {
    const data = await _fetchCurrentCardData();
    if (_currentView !== 'review' || _rateInFlight !== null || !card || card.id !== shownId) return;
    if (!data || !data.card) { rootDeckId = null; unfinishedMode = false; showView('done'); return; }
    if (data.card.id !== shownId) {
      if (unfinishedMode || rootDeckId) category = data.card.category;
      showNotice(uiText('This card was already answered. Showing the next one.'));
      loadCard(data.card, data.counts);
    }
  } catch (e) {
    console.warn('review refresh after wake-up failed', e);
  }
});

// ── "New sentence" — re-show this card soon with a freshly generated sentence ──
// Lives on the FRONT of the card: when the sentence reads badly, swap it before
// even flipping. Not a rating: scheduling (ease/interval/state/today's count) is
// untouched. The card is soft-requeued ~1 min out while a new sentence
// regenerates in the background, so the user reviews other cards meanwhile.
async function requeueNewSentence() {
  const btn = document.getElementById('new-sentence-btn');
  if (btn) btn.disabled = true;
  const saved = await _settleBackgroundRating();   // #1940
  if (saved === 'network' || saved === 'failed') {   // 'failed' already said why
    if (saved === 'network') showError(uiText('Connection problem: the last rating is not saved yet. Please try again.'));
    if (btn) btn.disabled = false;
    return;
  }
  try {
    let url = `/api/review/requeue?card_id=${card.id}`;
    if (unfinishedMode) url += `&unfinished_mode=true&unfinished_scope=${_unfinishedScope}`;
    else if (rootDeckId) url += `&root_deck_id=${rootDeckId}`;
    else if (deckId) url += `&parent_deck_id=${deckId}`;
    url += _langQP('&');
    const result = await api('POST', url);
    if (!result.next_card) {
      _lastCounts = result.counts || _lastCounts;
      rootDeckId = null;
      unfinishedMode = false;
      showView('done');
      return;
    }
    if (unfinishedMode || rootDeckId) category = result.next_card.category;
    loadCard(result.next_card, result.counts);
    if (btn) btn.disabled = false;
  } catch (e) {
    showError(uiText('Could not requeue:') + ' ' + e.message);
    if (btn) btn.disabled = false;
  }
}

// ── Undo last rating ─────────────────────────────────────────────────────────
async function undoReview() {
  // #1940: Undo must revert the last rating, not the one before it.
  const saved = await _settleBackgroundRating();
  if (saved === 'network') {
    showError(uiText('Connection problem: the last rating is not saved yet. Please try again.'));
    return;
  }
  if (saved === 'failed') return;   // the error is already shown
  try {
    const result = await api('POST',
      `/api/review/undo?client_session=${encodeURIComponent(_clientSession())}`);
    showView('review');
    loadCard(result.card, result.counts);
    // Show the back of the card so the user can re-rate
    revealAnswer();
    // Only disable when the stack is empty (allow multiple undos like Anki/Word)
    document.getElementById('undo-btn').disabled = result.stack_size === 0;
  } catch (e) {
    if (e && e.message === 'card_changed') {
      showError(uiText('Cannot undo: this card was reviewed again since.'));
    } else {
      showError(uiText('Nothing to undo'));
    }
  }
}

// ── Pinyin toggle ────────────────────────────────────────────────────────────
let pinyinCache = {};

// Like the translation toggle (#1844): the last choice made with the 拼音 button
// (or p) sticks for the following cards.
let _alwaysPinyin = localStorage.getItem('alwaysPinyin') === '1';

async function _loadPinyinRow(text) {
  const row = document.getElementById('pinyin-row');
  if (!text || row.dataset.loadedFor === text) return;
  if (!pinyinCache[text]) {
    try {
      const data = await api('GET', `/api/pinyin?text=${encodeURIComponent(text)}`);
      pinyinCache[text] = data.syllables;
    } catch (e) {
      if (text === (sentence?.sentence_zh || card?.word_zh)) {
        row.textContent = text === card?.word_zh && card.pinyin ? card.pinyin : uiText('Pinyin unavailable. Tap Pinyin again to retry.');
      }
      return;
    }
  }
  // A late answer must not overwrite the row of the next card.
  if (text !== (sentence?.sentence_zh || card?.word_zh)) return;
  const root = row.answer;
  if (!root || row.dataset.loadedFor === text) return;
  row.textContent = '';
  if (root.textContent !== text) {
    row.textContent = pinyinCache[text].join(' ');
    return;
  }
  _annotatePinyin(root, pinyinCache[text]);
  row.dataset.loadedFor = text;
}

// Keep the original text selectable and leave word-level tap handlers intact.
function _annotatePinyin(root, syllables, key = 'py') {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  let i = 0;
  for (const node of nodes) {
    const fragment = document.createDocumentFragment();
    for (const ch of node.nodeValue) {
      const py = syllables[i++];
      if (!py || !/\p{Script=Han}/u.test(ch) || py === ch) {
        fragment.append(ch);
        continue;
      }
      const span = document.createElement('span');
      span.dataset[key] = py;
      span.textContent = ch;
      fragment.append(span);
    }
    node.replaceWith(fragment);
  }
}

async function togglePinyin() {
  if (currentCardLang() !== 'zh') return; // no-op for non-Chinese decks
  const row = document.getElementById('pinyin-row');
  const text = sentence?.sentence_zh || card?.word_zh;
  // Back side only: on the front the row is invisible and must not be switched.
  if (!text || document.getElementById('side-back').style.display !== 'flex') return;
  await setPinyinPreference(!row.classList.contains('pinyin-revealed'));
}

async function setPinyinPreference(enabled) {
  _alwaysPinyin = enabled;
  localStorage.setItem('alwaysPinyin', _alwaysPinyin ? '1' : '0');
  const row = document.getElementById('pinyin-row');
  if (!row?.answer || currentCardLang() !== 'zh') return;
  const text = sentence?.sentence_zh || card?.word_zh;
  row.classList.toggle('pinyin-revealed', _alwaysPinyin);
  row.answer.classList?.toggle('show-pinyin', _alwaysPinyin);
  _syncCardToggleBar();
  if (enabled) await _loadPinyinRow(text);
}

// ── Back-side tap toggle bar (#535) ───────────────────────────────────────────
// Gives touch/mouse users the p (pinyin) and t (translation) shortcuts on the
// back of a card. Each button shows only when the card has that content and
// highlights while it's currently visible, so tapping and pressing the key stay
// in sync. Called on reveal and after every relevant toggle.
function _syncCardToggleBar() {
  const bar = document.getElementById('card-toggle-bar');
  if (!bar) return;
  const pinBtn   = document.getElementById('toggle-pinyin-btn');
  const transBtn = document.getElementById('toggle-trans-btn');

  // Pinyin: Chinese decks only (pypinyin garbles other scripts).
  const pinAvail = currentCardLang() === 'zh' && !!(sentence?.sentence_zh || card?.word_zh);
  pinBtn.style.display = pinAvail ? '' : 'none';
  pinBtn.classList.toggle('active',
    !!document.getElementById('pinyin-row')?.classList.contains('pinyin-revealed'));

  pinBtn.setAttribute('aria-pressed', String(pinBtn.classList.contains('active')));

  // Translation: only when this card carries fr/de text.
  const fr = document.getElementById('sentence-fr');
  const de = document.getElementById('sentence-de');
  const transAvail = !!(fr?.textContent || de?.textContent);
  transBtn.style.display = transAvail ? '' : 'none';
  const transVisible = (fr?.textContent && fr.style.display !== 'none') ||
                       (de?.textContent && de.style.display !== 'none');
  transBtn.classList.toggle('active', !!transVisible);

  // Star: only when this card actually shows a stored story sentence. A card
  // with no sentence (no story yet — renderSentence() falls back to the bare
  // word) has nothing to star, so the button stays hidden rather than failing.
  const starBtn = document.getElementById('toggle-star-btn');
  const starAvail = !!sentence?.id;
  if (starBtn) {
    starBtn.style.display = starAvail ? '' : 'none';
    _syncStarBtn();
  }

  // Flag: same availability rule as star — no stored sentence, nothing to flag.
  const flagBtn = document.getElementById('toggle-flag-btn');
  const flagAvail = !!sentence?.id;
  if (flagBtn) {
    flagBtn.style.display = flagAvail ? '' : 'none';
    _syncFlagBtn();
  }

  // "Why this tense?" (#1485/#1840): Romance decks only, needs a stored
  // sentence. With a stored reason it works offline too; without one it asks
  // the AI, which needs to be reachable.
  const tenseBtn = document.getElementById('toggle-tense-question-btn');
  const questionAvail = starAvail && currentCardLang() !== 'zh'
    && (!!(sentence?.tense_reason || '').trim() || !_offlineMode);
  if (tenseBtn) tenseBtn.style.display = questionAvail ? '' : 'none';
  // New card/sentence → note closed and cleared; re-syncs on the same card keep it.
  if (_tenseNoteKey() !== _tenseNote.key) _resetTenseNote();
  if (!questionAvail) _setTenseNoteOpen(false);

  bar.style.display = (pinAvail || transAvail || starAvail || flagAvail || questionAvail) ? '' : 'none';
}

// Front hints are independent of answer-side preferences. Never annotate
// hidden target slots or show a full-sentence fallback on the exercise.
let _bankPinyin = localStorage.getItem('bankPinyin') === '1';

function _bankPinyinAvailable() {
  return category === 'creating' && currentCardLang() === 'zh' && !quickMode
    && card?.note_type !== 'sentence' && !!sentence?.sentence_zh;
}

function toggleBankPinyin() {
  if (!_bankPinyinAvailable()) return;
  _bankPinyin = !_bankPinyin;
  localStorage.setItem('bankPinyin', _bankPinyin ? '1' : '0');
  _syncCardToggleBarFront();
  return _renderBankPinyin();
}

async function _renderBankPinyin() {
  const bank = document.getElementById('word-bank-wrap');
  bank.classList.toggle('show-pinyin', _bankPinyin);
  if (!_bankPinyin) return;
  const text = sentence.sentence_zh;
  const order = wordBankOrder;
  try {
    if (!pinyinCache[text]) {
      const result = await api('GET', '/api/pinyin?text=' + encodeURIComponent(text));
      pinyinCache[text] = result.syllables;
    }
  } catch (error) {
    if (order === wordBankOrder && _bankPinyin) quotaToast(uiText('Pinyin unavailable'));
    return;
  }
  if (!_bankPinyin || order !== wordBankOrder || text !== sentence?.sentence_zh) return;
  const slots = document.getElementById('word-bank-skeleton').children;
  const tiles = document.querySelectorAll('#word-bank-tokens .wb-char');
  let offset = 0;
  order.forEach((token, i) => {
    const length = [...(token.char ?? token.word)].length;
    const node = token.type === 'pre' ? slots[i] : token.type === 'char' ? tiles[token.num - 1] : null;
    if (node && node.textContent === token.char && !node.querySelector('[data-bank-py]')) {
      _annotatePinyin(node, pinyinCache[text].slice(offset, offset + length), 'bankPy');
    }
    offset += length;
  });
}

function _syncCardToggleBarFront() {
  const bar = document.getElementById('card-toggle-bar-front');
  if (!bar) return;
  if (category !== 'creating') { bar.style.display = 'none'; return; }

  const transAvail = !!document.getElementById('sentence-en-front')?.textContent;
  const starAvail = !!sentence?.id;
  const flagAvail = starAvail;

  const show = (id, avail) => {
    const el = document.getElementById(id);
    if (el) el.style.display = avail ? '' : 'none';
  };
  const pinAvail = _bankPinyinAvailable();
  show('toggle-pinyin-btn-front', pinAvail);
  const pin = document.getElementById('toggle-pinyin-btn-front');
  pin.classList.toggle('active', pinAvail && _bankPinyin);
  pin.setAttribute('aria-pressed', String(pinAvail && _bankPinyin));
  show('toggle-trans-btn-front', transAvail);
  show('toggle-star-btn-front', starAvail);
  show('toggle-flag-btn-front', flagAvail);
  _syncStarBtn();
  _syncFlagBtn();

  bar.style.display = (pinAvail || transAvail || starAvail || flagAvail) ? '' : 'none';
}

// ── Starred sentences (#692) ─────────────────────────────────────────────────
// While reviewing, a sentence is either good or it isn't — and that judgement is
// only available in the second you read it. Starring collects those good ones as
// positive examples for tuning the generation prompts later (Browse → ★).

function _syncStarBtn() {
  const on = !!sentence?.starred;
  for (const id of ['toggle-star-btn', 'toggle-star-btn-front']) {
    const btn = document.getElementById(id);
    if (!btn) continue;
    btn.innerHTML = uiIcon(on ? 'star-fill' : 'star');
    btn.classList.toggle('active', on);
    btn.title = on ? uiText('Starred — click to unstar (Shift+F)')
                   : uiText('Star this sentence as a good example (Shift+F)');
  }
}

async function toggleSentenceStar() {
  if (!sentence?.id) return;
  const next = !sentence.starred;
  // Optimistic: the star is a note to self, and a stalled button mid-review is
  // more disruptive than a star that turns out not to have saved.
  sentence.starred = next ? 1 : 0;
  _syncStarBtn();
  try {
    const r = await api('POST', `/api/story-sentence/${sentence.id}/star`, { starred: next });
    sentence.starred = r.starred;
    sentence.starred_at = r.starred_at;
  } catch (e) {
    sentence.starred = next ? 0 : 1;
    showError(uiText('Star failed:') + ' ' + e.message);
  }
  _syncStarBtn();
}

// ── Why this tense? (#1485, #1840) ───────────────────────────────────────────
// Was a multi-turn chat (#853/#1362); now one button that opens a short text
// under the toggle bar. No input field, so no keyboard and no page jump. The
// reason usually comes with the sentence (tense_reason); only when it's missing
// do we ask the AI once and keep the answer for this card.

let _tenseNote = { key: null, text: '', loading: false };

function _tenseNoteKey() {
  return `${card?.id}|${sentence?.sentence_zh}`;
}

function _setTenseNoteOpen(open) {
  const note = document.getElementById('tense-note');
  if (!note) return;
  note.hidden = !open;
  const btn = document.getElementById('toggle-tense-question-btn');
  if (btn) {
    btn.classList.toggle('active', open);
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
}

function _resetTenseNote() {
  _tenseNote = { key: _tenseNoteKey(), text: '', loading: false };
  const note = document.getElementById('tense-note');
  if (note) { note.replaceChildren(); note.classList.remove('tense-note-error', 'tense-note-pending'); }
  _setTenseNoteOpen(false);
}

function _renderTenseNote(text, kind) {
  const note = document.getElementById('tense-note');
  if (!note) return;
  note.classList.toggle('tense-note-error', kind === 'error');
  note.classList.toggle('tense-note-pending', kind === 'pending');
  // AI text is Markdown: renderMarkdown() escapes all HTML first, then adds
  // only its own tags — so model text can never inject markup.
  if (kind) note.textContent = text;
  else note.innerHTML = renderMarkdown(text);
}

const _TENSE_QUESTION = 'Warum wird in diesem Satz diese Zeitform benutzt? Antworte kurz.';

async function toggleTenseNote() {
  if (!sentence?.sentence_zh) return;
  const note = document.getElementById('tense-note');
  if (!note) return;
  if (!note.hidden) { _setTenseNoteOpen(false); return; }
  if (_tenseNoteKey() !== _tenseNote.key) _resetTenseNote();
  const state = _tenseNote;
  _setTenseNoteOpen(true);
  if (state.text) { _renderTenseNote(state.text); return; }

  const reason = (sentence.tense_reason || '').trim();
  if (reason) { state.text = reason; _renderTenseNote(reason); return; }

  if (state.loading) return;
  state.loading = true;
  _renderTenseNote('…', 'pending');
  try {
    // Raw fetch (not api()) so a 400/500 shows the server's actual reason.
    const res = await fetch('/api/sentence-question', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        sentence_zh: sentence.sentence_zh,
        messages: [{ role: 'user', content: _TENSE_QUESTION }],
        word_zh: card?.word_zh,
        lang: currentCardLang(),
      }),
    });
    if (res.status === 401) { location.href = '/login'; return; }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || res.statusText);
    if (_tenseNote !== state) return; // card changed while waiting
    state.text = data.answer || '';
    _renderTenseNote(state.text);
  } catch (e) {
    if (_tenseNote !== state) return;
    _renderTenseNote(uiText('Failed:') + ' ' + e.message, 'error');
  } finally {
    state.loading = false;
  }
}

// ── Flagged sentences (#854) ─────────────────────────────────────────────────
// Mirror of starring, for the other judgment: a sentence that reads badly
// (grammar mistake, awkward phrasing) — a negative example worth reading back
// when tuning the generation prompts (Browse → ⚑). Independent of the star —
// not a three-way toggle.

function _syncFlagBtn() {
  const on = !!sentence?.flagged;
  for (const id of ['toggle-flag-btn', 'toggle-flag-btn-front']) {
    const btn = document.getElementById(id);
    if (!btn) continue;
    btn.innerHTML = uiIcon(on ? 'flag-fill' : 'flag');
    btn.classList.toggle('active', on);
    btn.title = on ? uiText('Flagged — click to unflag (Shift+G)')
                   : uiText('Flag this sentence as a bad example (Shift+G)');
  }
}

async function toggleSentenceFlag() {
  if (!sentence?.id) return;
  const next = !sentence.flagged;
  // Optimistic, same reasoning as toggleSentenceStar(): a stuck button mid-review
  // is worse than an occasional flag that turns out not to have saved.
  sentence.flagged = next ? 1 : 0;
  _syncFlagBtn();
  try {
    const r = await api('POST', `/api/story-sentence/${sentence.id}/flag`, { flagged: next });
    sentence.flagged = r.flagged;
    sentence.flagged_at = r.flagged_at;
  } catch (e) {
    sentence.flagged = next ? 0 : 1;
    showError(uiText('Flag failed:') + ' ' + e.message);
  }
  _syncFlagBtn();
}

// ── Translation toggle (German/French sentence translation) ───────────────────
// Hidden by default to save space; press u to show/hide. Only elements that
// actually have text participate, and they toggle together as one group.
function toggleTranslation() {
  const fr = document.getElementById('sentence-fr');
  const de = document.getElementById('sentence-de');
  const anyVisible = (fr.textContent && fr.style.display !== 'none') ||
                     (de.textContent && de.style.display !== 'none');
  const show = !anyVisible;
  fr.style.display = (show && fr.textContent) ? '' : 'none';
  de.style.display = (show && de.textContent) ? '' : 'none';
  // The last choice is the default for the next cards (#1844, replaces the eye).
  _setAlwaysTranslation(show);
  _syncCardToggleBar();
}

// Persistent "show translation" preference (survives across sessions). Since
// #1844 there's no separate eye toggle: whatever the user last chose with the
// translation button (or t) sticks for the following cards.
let _alwaysTranslation = localStorage.getItem('alwaysTranslation') === '1';

function _setAlwaysTranslation(on) {
  _alwaysTranslation = !!on;
  localStorage.setItem('alwaysTranslation', _alwaysTranslation ? '1' : '0');
}

// ── Creating-mode front translation toggle (replaces the old blur-on-hover, #515) ──
// Same shortcut ('t') and persistent "always show" preference as the back-side
// toggle above — pressing t on the front (creating mode, card not flipped) or
// tapping 译文 in the front toolbar (mobile, no keyboard) shows/hides this element only.
function toggleCreatingFrontTranslation() {
  const front = document.getElementById('sentence-en-front');
  if (!front || !front.textContent) return;
  const show = front.style.display === 'none';
  front.style.display = show ? 'block' : 'none';
  _setAlwaysTranslation(show); // last choice sticks (mirrors toggleTranslation)
  _syncFrontTransToggle();
}

// The 译文 button (front toolbar) is the only way to reveal the translation on
// mobile; it highlights when the translation is showing and hides when the card
// has no translation text.
function _syncFrontTransToggle() {
  const front = document.getElementById('sentence-en-front');
  const btn   = document.getElementById('toggle-trans-btn-front');
  if (!btn) return;
  const visible = !!(front && front.textContent && front.style.display !== 'none');
  btn.style.display = (front && front.textContent) ? '' : 'none';
  btn.classList.toggle('active', visible);
  btn.setAttribute('aria-pressed', String(visible));
  _syncCardToggleBarFront();
}

// A story sentence without any translation asks the server to add the German
// one, at most once per session and sentence; a failed request may be retried.
const _translationRequested = new Set();

async function _ensureSentenceTranslation() {
  const s = sentence;
  if (!s?.id || _offlineMode || card?.note_type === 'sentence'
      || s.sentence_de || s.sentence_fr || s.sentence_en
      || _translationRequested.has(s.id)) return;
  _translationRequested.add(s.id);
  try {
    const r = await api('POST', `/api/story-sentence/${s.id}/translation`);
    s.sentence_de = r.sentence_de;
  } catch (e) {
    // Background repair: no popup, the next appearance of the card tries again.
    _translationRequested.delete(s.id);
    console.warn('sentence translation failed:', e.message);
    return;
  }
  if (sentence !== s) return; // the card changed meanwhile
  if (category === 'creating' && !quickMode) {
    const front = document.getElementById('sentence-en-front');
    front.textContent = s.sentence_de;
    front.style.display = _alwaysTranslation ? 'block' : 'none';
    _syncFrontTransToggle();
  }
  if (document.getElementById('side-back').style.display !== 'none') {
    const de = document.getElementById('sentence-de');
    de.textContent = s.sentence_de;
    de.style.display = (_alwaysTranslation && de.textContent) ? '' : 'none';
    _syncCardToggleBar();
  }
}

// ── Creating-mode translation hint toggle (🇬🇧/🇫🇷/🇩🇪) ───────────────────────
// The hint is hidden by default so the user recalls first; press k to peek, or
// click the eye icon to keep it always visible (persistent preference).
// Two placements exist (plain input vs word bank); only one holds content at a time.
const _WORDDEF_PLACEMENTS = [
  ['creating-word-def',    'creating-word-def-eye'],
  ['creating-word-def-wb', 'creating-word-def-wb-eye'],
];

function _activeWordDefHint() {
  return _WORDDEF_PLACEMENTS
    .map(([hintId]) => document.getElementById(hintId))
    .find(el => el && el.innerHTML.trim()) || null;
}

function toggleWordDef() {
  const hint = _activeWordDefHint();
  if (!hint) return;
  const show = hint.style.display === 'none';
  hint.style.display = show ? 'block' : 'none';
  // Hiding while "always show" is on turns the preference off.
  if (!show && _alwaysWordDef) {
    _alwaysWordDef = false;
    localStorage.setItem('alwaysWordDef', '0');
  }
  _syncWordDefEye();
}

// Persistent "always show creating-mode hint" preference (survives across sessions).
let _alwaysWordDef = localStorage.getItem('alwaysWordDef') === '1';

// The eye icon only appears while the hint is visible; highlighted when "always show" is on.
function _syncWordDefEye() {
  for (const [hintId, eyeId] of _WORDDEF_PLACEMENTS) {
    const hint = document.getElementById(hintId);
    const eye  = document.getElementById(eyeId);
    if (!hint || !eye) continue;
    const visible = hint.innerHTML.trim() && hint.style.display !== 'none';
    eye.style.display = visible ? '' : 'none';
    eye.classList.toggle('active', _alwaysWordDef);
  }
}

function toggleAlwaysWordDef() { setAlwaysWordDef(!_alwaysWordDef); }

function setAlwaysWordDef(on) {
  _alwaysWordDef = !!on;
  localStorage.setItem('alwaysWordDef', _alwaysWordDef ? '1' : '0');
  // Turning on reveals the hint immediately so the change is visible.
  if (_alwaysWordDef) {
    const hint = _activeWordDefHint();
    if (hint) hint.style.display = 'block';
  }
  _syncWordDefEye();
}


// Phones (T61, #1748): the floating Undo chip would cover the card whenever it
// scrolls, so it shows like a snackbar for a few seconds after each rating.
// Undo stays reachable any time from the card menu and with the Z key.
let _undoChipTimer = null;
function _flashUndoChip() {
  document.body.classList.add('undo-recent');
  clearTimeout(_undoChipTimer);
  _undoChipTimer = setTimeout(() => document.body.classList.remove('undo-recent'), 6000);
}
