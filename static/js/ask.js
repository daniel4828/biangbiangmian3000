// Ask tab (#1763): full-screen dictionary chat. Phones have no floating search
// composer any more; the "Ask" tab in the bottom bar (and "💬 Ask" in the side
// menu on desktop) opens this view, and every tap starts a NEW chat. Past chats
// are listed under "History" (shared with the Mac quick panel through
// /api/quick-chats). Logic mirrors static/quick.html: the server is stateless,
// the chat history lives here and is sent with every turn. All text (user and
// AI) enters the DOM through textContent only. Loaded after shell.js.

const _ASK_LANG_LABELS = { zh: '中文', es: 'Español', fr: 'Français', en: 'English' };
const _ASK_DAY_LABELS = { list: '★', today: 'Today', tomorrow: 'Tomorrow' };

// One conversation. A reply in flight keeps a reference to ITS chat object, so
// starting a new chat meanwhile neither loses nor mis-files that turn.
function _askNewChat(lang) {
  return { id: null, lang, turns: [], history: [], busy: false };
}

let _askLang = null;
let _askChat = null;       // the chat on screen
let _askHistoryOpen = false;
let _askAnchor = null;     // newest question: stays at the top while its answer grows
let _askSuggestSeq = 0;
let _askSuggestTimer = null;

function _askEl(id) { return document.getElementById(id); }
function _askMk(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function _askCurrentLang() {
  if (_askLang && _availableLangs.includes(_askLang)) return _askLang;
  let stored = null;
  try { stored = localStorage.getItem('askLang'); } catch (e) { /* storage unavailable */ }
  if (stored && _availableLangs.includes(stored)) return stored;
  const def = typeof _headerSearchLang === 'function' ? _headerSearchLang() : 'zh';
  return _availableLangs.includes(def) ? def : _availableLangs[0];
}

function _askSetLang(l) {
  _askLang = l;
  try { localStorage.setItem('askLang', l); } catch (e) { /* ignore */ }
  const sel = _askEl('ask-lang');
  if (sel) sel.value = l;
  if (_askChat && !_askChat.turns.length) _askChat.lang = l;
  if (_askEl('ask-input').value.trim()) _askRefreshSuggest();
}

function _askRenderLangOptions() {
  const sel = _askEl('ask-lang');
  sel.replaceChildren(..._availableLangs.map(l => new Option(_ASK_LANG_LABELS[l] || l, l)));
  sel.hidden = _availableLangs.length <= 1;
  _askLang = _askCurrentLang();
  sel.value = _askLang;
}

// ── Scrolling ────────────────────────────────────────────────────────────────
// The newest question stays at the top of the scroller while its answer grows
// below it, so a long answer is read from its start. If everything fits, the
// clamp makes this the same as the bottom.
function _askStickToBottom() {
  const scroller = _askEl('ask-scroll');
  if (_askAnchor && _askAnchor.isConnected) {
    scroller.scrollTop += _askAnchor.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
  } else {
    scroller.scrollTop = scroller.scrollHeight;
  }
}

function _askSyncEmpty() {
  const log = _askEl('ask-log');
  _askEl('ask-empty').hidden = _askHistoryOpen || log.children.length > 0;
}

function _askScrollToNewest() {
  _askSyncEmpty();
  _askStickToBottom();
}

// ── Input ────────────────────────────────────────────────────────────────────
function _askAutosize() {
  const input = _askEl('ask-input');
  input.style.height = 'auto';
  const cs = getComputedStyle(input);
  const line = parseFloat(cs.lineHeight) || 22;
  const pad = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
  input.style.height = Math.min(input.scrollHeight, line * 6 + pad) + 'px';
  _askEl('ask-send').disabled = !input.value.trim() || _askChat.busy;
}

// ── Suggestions (#1686 in the quick panel): vocabulary hits while typing ─────
function _askClearSuggest() {
  clearTimeout(_askSuggestTimer);
  _askSuggestSeq++;  // invalidates any reply still in flight
  const box = _askEl('ask-suggest');
  box.replaceChildren();
  box.style.display = 'none';
}

function _askRenderSuggest(q, words) {
  const box = _askEl('ask-suggest');
  const rows = words.slice(0, 5).map(w => {
    const row = _askMk('div', 'ask-srow');
    row.append(_askMk('span', 'w', w.word_zh || ''), _askMk('span', 'p', w.pinyin || ''),
               _askMk('span', 'd', w.definition_de || w.definition || w.definition_zh || ''));
    row.addEventListener('click', () => openWordDetail(w.id));
    return row;
  });
  if (!rows.length) rows.push(_askMk('div', 'ask-snone', uiText('Not in your vocabulary')));
  const act = _askMk('div', 'ask-sact');
  act.append(_askMk('span', 'lbl', `Add “${q}”:`));
  for (const day of ['list', 'today', 'tomorrow']) {
    const b = _askMk('button', null, day === 'list' ? '★ List' : _ASK_DAY_LABELS[day]);
    b.type = 'button';
    // Keep focus (and the typed text) in the textarea.
    b.addEventListener('mousedown', e => e.preventDefault());
    b.addEventListener('click', () => _askAddDirect(day));
    act.append(b);
  }
  box.replaceChildren(...rows, act);
  box.style.display = 'block';
}

function _askRefreshSuggest() {
  clearTimeout(_askSuggestTimer);
  const input = _askEl('ask-input');
  const q = input.value.trim();
  if (!q || /[\r\n]/.test(q) || q.length > 60 || _askChat.busy || _askHistoryOpen) {
    _askClearSuggest();
    return;
  }
  const lang = _askCurrentLang();
  _askSuggestTimer = setTimeout(async () => {
    const seq = ++_askSuggestSeq;
    try {
      const res = await api('GET', '/api/word-search?q=' + encodeURIComponent(q)
                                  + '&lang=' + encodeURIComponent(lang) + '&limit=5');
      // Stale, or the input changed/cleared while waiting.
      if (seq !== _askSuggestSeq || input.value.trim() !== q || _askChat.busy || _askHistoryOpen) return;
      _askRenderSuggest(q, res.words || []);
    } catch (e) {
      if (seq !== _askSuggestSeq) return;
      _askClearSuggest();  // suggestions are optional; never block typing
    }
  }, 250);
}

// ── Rendering ────────────────────────────────────────────────────────────────
function _askAddWordStatus(container, word, wlang, day = 'list') {
  const mark = _ASK_DAY_LABELS[day] || '★';
  const line = _askMk('div', 'run', `${mark} ${word} …`);
  container.append(line);
  addWordViaAi(word, day, (state, text) => {
    if (state === 'running') { line.className = 'run'; line.textContent = `${mark} ${word} … ${text || ''}`; }
    else if (state === 'done') { line.className = 'ok'; line.textContent = `✓ ${word} ${uiText('added')}${text ? ' — ' + text : ''}`; }
    else if (state === 'error') { line.className = 'err'; line.textContent = `✕ ${word}: ${text}`; }
    else if (state === 'idle') { line.className = 'run'; line.textContent = `${word}: ${uiText('cancelled')}`; }
    _askScrollToNewest();
  }, wlang);
}

// One finished turn -> [user bubble, assistant block]. `live` = a fresh turn:
// start the add-word jobs; restored turns (live=false) only list what was added.
function _askRenderTurn(turn, live) {
  const userMsg = _askMk('div', 'ask-msg user');
  userMsg.append(_askMk('div', 'ask-bubble', turn.user));
  const done = _askMk('div', 'ask-msg assistant');
  done.append(_askMk('div', 'ask-reply', turn.reply || ''));
  if (turn.entry) {
    const box = _askMk('div', 'ask-entry');
    renderDictResult(box, { id: turn.entry_id, query: turn.user, lang: turn.lang, result: turn.entry },
                     { addLang: turn.lang });
    done.append(box);
  }
  if (Array.isArray(turn.add) && turn.add.length) {
    const adds = _askMk('div', 'ask-adds');
    done.append(adds);
    for (const w of turn.add) {
      if (live) _askAddWordStatus(adds, w, turn.lang);
      else adds.append(_askMk('div', 'ok', `★ ${w}`));
    }
  }
  return [userMsg, done];
}

// ── Saving ───────────────────────────────────────────────────────────────────
// Persist the whole conversation; a failure must never interrupt the chat.
async function _askSaveChat(chat) {
  try {
    const res = await api('PUT', '/api/quick-chats', { id: chat.id, lang: chat.lang, turns: chat.turns });
    chat.id = res.id;
  } catch (e) {
    _askEl('ask-err').textContent = uiText('History not saved:') + ' ' + (e.message || e);
  }
}

// ── History ──────────────────────────────────────────────────────────────────
function _askCloseHistory() {
  _askHistoryOpen = false;
  _askEl('ask-history').style.display = 'none';
  _askEl('ask-history').replaceChildren();
  _askEl('ask-log').style.display = '';
  _askSyncEmpty();
  _askStickToBottom();
}

async function _askOpenHistory() {
  const hist = _askEl('ask-history');
  _askHistoryOpen = true;
  _askClearSuggest();
  _askEl('ask-log').style.display = 'none';
  _askEl('ask-empty').hidden = true;
  hist.style.display = 'block';
  hist.replaceChildren(_askMk('div', 'ask-empty-line', '…'));
  try {
    const res = await api('GET', '/api/quick-chats');
    if (!_askHistoryOpen) return;
    const items = res.items || [];
    if (!items.length) {
      hist.replaceChildren(_askMk('div', 'ask-empty-line', uiText('No chats yet')));
      return;
    }
    hist.replaceChildren(...items.map(it => {
      const row = _askMk('div', 'ask-hist-row');
      row.append(_askMk('span', 't', it.title || uiText('(untitled)')),
                 _askMk('span', 'm', `${_ASK_LANG_LABELS[it.lang] || it.lang} · ${(it.updated_at || '').slice(5, 16)}`));
      const del = _askMk('button', 'del', '✕');
      del.type = 'button';
      del.setAttribute('aria-label', uiText('Delete chat'));
      del.onclick = async e => {
        e.stopPropagation();
        try {
          await api('DELETE', `/api/quick-chats/${it.id}`);
          await collapseRow(row);
          row.remove();
          if (it.id === _askChat.id) _askChat.id = null;
          if (!hist.children.length) hist.replaceChildren(_askMk('div', 'ask-empty-line', uiText('No chats yet')));
        } catch (err) {
          _askEl('ask-err').textContent = err.message || uiText('Error');
        }
      };
      row.append(del);
      row.onclick = () => _askRestoreChat(it.id);
      return row;
    }));
  } catch (e) {
    hist.replaceChildren(_askMk('div', 'ask-empty-line', 'Error: ' + (e.message || e)));
  }
}

async function _askRestoreChat(id) {
  try {
    const data = await api('GET', `/api/quick-chats/${id}`);
    const turns = Array.isArray(data.turns) ? data.turns : [];
    const chat = {
      id: data.id, lang: data.lang, turns, busy: false,
      history: turns.flatMap(t => [
        { role: 'user', content: t.user },
        { role: 'assistant', content: t.history_text || t.reply || '' },
      ]),
    };
    _askChat = chat;
    if (_availableLangs.includes(chat.lang)) _askSetLang(chat.lang);
    const log = _askEl('ask-log');
    log.replaceChildren();
    _askAnchor = null;
    for (const t of turns) {
      const [u, a] = _askRenderTurn(t, false);
      log.append(u, a);
      _askAnchor = u;
    }
    _askEl('ask-err').textContent = '';
    _askCloseHistory();
    _askClearSuggest();
    _askAutosize();
    autoFocus(_askEl('ask-input'));
  } catch (e) {
    _askEl('ask-err').textContent = e.message || uiText('Error');
  }
}

// ── Sending ──────────────────────────────────────────────────────────────────
async function _askSend() {
  const input = _askEl('ask-input');
  const text = input.value.trim();
  const chat = _askChat;  // captured: a new chat may replace _askChat while we wait
  if (!text || chat.busy) return;
  if (_askHistoryOpen) _askCloseHistory();
  chat.busy = true;
  _askClearSuggest();
  _askEl('ask-err').textContent = '';
  const turnLang = _askCurrentLang();
  chat.lang = chat.turns.length ? chat.lang : turnLang;

  const log = _askEl('ask-log');
  const userMsg = _askMk('div', 'ask-msg user');
  userMsg.append(_askMk('div', 'ask-bubble', text));
  const pending = _askMk('div', 'ask-msg assistant pending');
  pending.append(_askMk('div', 'ask-reply', '…'));
  log.append(userMsg, pending);
  _askAnchor = userMsg;
  _askScrollToNewest();
  input.value = '';
  _askAutosize();

  // Streamed: the reply text and a pending entry paint as they arrive; the
  // final render below replaces them with the validated, stored answer.
  const liveReply = pending.querySelector('.ask-reply');
  const liveEntry = _askMk('div', 'ask-entry');
  pending.append(liveEntry);
  const onPartial = partial => {
    if (typeof partial.reply === 'string' && partial.reply) {
      pending.classList.remove('pending');
      liveReply.textContent = partial.reply;
    }
    if (partial.entry && typeof partial.entry === 'object') {
      pending.classList.remove('pending');
      if (liveReply.textContent === '…') liveReply.textContent = '';
      renderDictResult(liveEntry, { query: text, lang: turnLang, result: partial.entry },
                       { addLang: turnLang, pending: true });
    }
    if (chat === _askChat) _askScrollToNewest();
  };

  try {
    const body = { messages: [...chat.history, { role: 'user', content: text }], lang: turnLang };
    const model = typeof _hsModel === 'function' ? _hsModel() : '';
    if (model) body.model = model;
    const data = await dictChatStream(body, onPartial);
    const turn = {
      user: text, reply: data.reply || '', entry: data.entry || null,
      entry_id: data.id || null, add: data.add || [],
      history_text: data.history_text || data.reply || '', lang: turnLang,
    };
    chat.history.push({ role: 'user', content: text });
    chat.history.push({ role: 'assistant', content: turn.history_text });
    chat.turns.push(turn);
    // Only paint when this chat is still on screen; otherwise the elements are
    // detached and the turn is just saved into its own chat.
    if (chat === _askChat) pending.replaceWith(_askRenderTurn(turn, true)[1]);
    await _askSaveChat(chat);
  } catch (e) {
    if (chat === _askChat) {
      // Keep any follow-up draft, and show which question failed.
      const hasDraft = input.value.length > 0;
      if (!hasDraft) input.value = text;
      _askAutosize();
      _askAnchor = null;
      userMsg.remove();
      pending.remove();
      const error = e.message || uiText('Error');
      _askEl('ask-err').textContent = hasDraft ? `${error}\n${uiText('Not sent:')} ${text}` : error;
    }
  } finally {
    chat.busy = false;
    if (chat === _askChat) { _askAutosize(); _askScrollToNewest(); }
  }
}

// Add without looking up: same pipeline as the ★ List flow (#643).
// `day`: 'list' | 'today' | 'tomorrow'.
function _askAddDirect(day = 'list') {
  if (typeof day !== 'string') day = 'list';  // called as a click handler
  const input = _askEl('ask-input');
  const text = input.value.trim();
  if (!text || _askChat.busy) return;
  if (_askHistoryOpen) _askCloseHistory();
  _askClearSuggest();
  _askEl('ask-err').textContent = '';
  const words = text.split(/[\n,，、]+/).map(w => w.trim()).filter(Boolean).slice(0, 20);
  const userMsg = _askMk('div', 'ask-msg user');
  userMsg.append(_askMk('div', 'ask-bubble', (_ASK_DAY_LABELS[day] || '★') + ' ' + words.join(', ')));
  const box = _askMk('div', 'ask-msg assistant');
  const adds = _askMk('div', 'ask-adds');
  box.append(adds);
  _askEl('ask-log').append(userMsg, box);
  _askAnchor = userMsg;
  for (const w of words) _askAddWordStatus(adds, w, _askCurrentLang(), day);
  input.value = '';
  _askAutosize();
  input.focus();
  _askScrollToNewest();
}

// ── Opening ──────────────────────────────────────────────────────────────────
// A reply still in flight is not blocked: it finishes into its own chat object.
function _askStartNewChat() {
  _askChat = _askNewChat(_askCurrentLang());
  _askClearSuggest();
  _askAnchor = null;
  _askEl('ask-log').replaceChildren();
  _askEl('ask-err').textContent = '';
  _askEl('ask-input').value = '';
  if (_askHistoryOpen) _askCloseHistory();
  _askSyncEmpty();
  _askAutosize();
}

// opts.keep: come back to the chat as it is (browser Back from a word page).
function openAsk(opts = {}) {
  navPush('ask');
  showView('ask');
  _askRenderLangOptions();
  if (!opts.keep || !_askChat) _askStartNewChat();
  else { _askSyncEmpty(); _askAutosize(); }
  _askEl('ask-input').focus();
  _askStickToBottom();
}

// ── Wiring ───────────────────────────────────────────────────────────────────
(function _askInit() {
  _askChat = _askNewChat('zh');
  const input = _askEl('ask-input');
  input.addEventListener('input', () => { _askAutosize(); _askRefreshSuggest(); });
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      _askSend();
    }
  });
  _askEl('ask-send').addEventListener('click', () => { _askSend(); input.focus(); });
  _askEl('ask-new-btn').addEventListener('click', () => { _askStartNewChat(); input.focus(); });
  _askEl('ask-hist-btn').addEventListener('click', () => {
    if (_askHistoryOpen) _askCloseHistory();
    else _askOpenHistory();
  });
  _askEl('ask-lang').addEventListener('change', () => {
    _askSetLang(_askEl('ask-lang').value);
    input.focus();
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || _currentView !== 'ask') return;
    if (_askEl('ask-suggest').style.display !== 'none') _askClearSuggest();
    else if (_askHistoryOpen) _askCloseHistory();
  });
})();
