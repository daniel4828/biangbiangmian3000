// ── Suggested words + most frequent mistakes (#1935, owner only) ─────────────
// The "Suggested" chip on the Words page: words and top mistakes the server
// derives once a day from what the Mac hook collects. Per language.
// Server text only reaches the page through _escHtml; inline handlers carry
// nothing but list indices and fixed strings.

const _le = {
  lang: null,          // language the state below belongs to
  data: null,          // GET /api/language-errors answer
  error: '',           // loading failed
  actionError: '',     // analyse / connect failed
  loading: false,
  seq: 0,              // newer load wins
  timer: null,         // poll while an analysis runs
  starting: false,     // POST analyze in flight
  connecting: false,
  command: '',         // Terminal command after "Connect Mac"
  copied: false,
  confirmReconnect: false,
  rows: {},            // lang|analyzed_at|word → {state, day, text}
  known: new Set(),    // lang|word marked "I know it"
};
const _LE_POLL_MS = 4000;
const _LE_DAYS = [['today', 'Today'], ['tomorrow', 'Tomorrow'], ['list', 'List']];

// The answer for the active language, or null.
function _leData() { return _le.lang === activeLang() ? _le.data : null; }
function _leWords() {
  const words = _leData()?.report?.words || [];
  return words.filter(w => !_le.known.has(`${_le.lang}|${w.word}`));
}
function _leActive() { return _browseCardStatus === 'suggested' && _browseMode !== 'hanzi'; }

function _leCountText() {
  const d = _leData();
  if (d) return String(_leWords().length);
  return _le.error && _le.lang === activeLang() ? '–' : '…';
}

function _leChipHtml() {
  if (!_isOwnerAccount()) return '';
  const on = _leActive() ? ' bc-on' : '';
  const count = _leCountText();
  return `<button class="browse-chip bc-suggested${on}${count === '0' ? ' bc-empty' : ''}"
    title="${uiText("Words you often miss, based on your mistakes")}" onclick="setBrowseStatusFilter('suggested')"
    ><span class="bc-icon">${uiIcon('bulb', 13)}</span><span class="bc-label">${uiText("Suggested")}</span><span class="bc-count">${count}</span></button>`;
}

// Only the count: a full chip render would show zeros while words still load.
function _leSyncChip() {
  const chip = document.querySelector('#browse-chips .bc-suggested');
  if (!chip) return;
  const count = _leCountText();
  chip.querySelector('.bc-count').textContent = count;
  chip.classList.toggle('bc-empty', count === '0');
}

function _leSyncBox() {
  const box = document.getElementById('browse-mistakes');
  if (box) box.hidden = !_leActive();
}

// Entering the view (chip click, language switch).
function renderSuggested() {
  _bwDisconnect();
  _le.confirmReconnect = false;
  _leSyncBox();
  _leLoad();
  _lePaint();
}

async function _leLoad() {
  if (!_isOwnerAccount()) return;
  const lang = activeLang();
  if (_le.lang !== lang) {
    clearTimeout(_le.timer);
    Object.assign(_le, { lang, data: null, error: '', actionError: '', loading: false,
      command: '', copied: false, confirmReconnect: false, starting: false, connecting: false });
  } else if (_le.loading) {
    return;
  }
  const seq = ++_le.seq;
  _le.loading = true;
  try {
    const data = await api('GET', `/api/language-errors?lang=${encodeURIComponent(lang)}`);
    if (seq !== _le.seq) return;
    // New mistakes arrived: the Mac is connected, the command has done its job.
    if (_le.data && data.last_received_at !== _le.data.last_received_at) _le.command = '';
    _le.data = data;
    _le.error = '';
  } catch (e) {
    if (seq !== _le.seq) return;
    _le.error = e.message;
  }
  _le.loading = false;
  _leSyncChip();
  _lePaint();
  _lePoll();
}

// Polls while an analysis runs and the Suggested view is open in this language.
function _lePoll() {
  clearTimeout(_le.timer);
  if (!_le.data?.running || !_leActive() || _le.lang !== activeLang()) return;
  _le.timer = setTimeout(() => {
    if (!_leActive() || _le.lang !== activeLang()) return;
    // Another page is on top (word detail): wait without asking the server.
    if (_currentView !== 'browse') { _lePoll(); return; }
    _leLoad();
  }, _LE_POLL_MS);
}

async function _leAnalyze() {
  const lang = _le.lang;
  if (_le.starting || lang !== activeLang()) return;
  _le.starting = true;
  _le.actionError = '';
  _lePaint();
  try {
    await api('POST', '/api/language-errors/analyze', { lang });
  } catch (e) {
    if (lang !== _le.lang) return;
    if (e.status !== 409) {   // 409 = already running: just follow it
      _le.starting = false;
      _le.actionError = 'Could not start the analysis: ' + e.message;
      _lePaint();
      return;
    }
  }
  if (lang !== _le.lang) return;
  _le.starting = false;
  _le.seq++;                  // an older GET must not say "not running"
  _le.loading = false;
  if (_le.data) Object.assign(_le.data, { running: true, last_error: null });
  _lePaint();
  _lePoll();
}

async function _leConnect() {
  const lang = _le.lang;
  if (_le.connecting || lang !== activeLang()) return;
  _le.connecting = true;
  _le.actionError = '';
  _lePaint();
  try {
    const r = await api('POST', '/api/language-errors/token');
    if (lang !== _le.lang) return;
    const q = s => `'${String(s).replace(/'/g, `'\\''`)}'`;
    _le.command = 'git -C ~/Documents/languages pull --rebase --autostash && ' +
      `python3 ~/Documents/languages/conectar.py ${q(r.ingest_url)} ${q(r.token)}`;
    _le.copied = false;
    _le.confirmReconnect = false;
  } catch (e) {
    if (lang !== _le.lang) return;
    _le.actionError = 'Could not connect: ' + e.message;
  }
  _le.connecting = false;
  _lePaint();
}

function _leConfirmReconnect(on) {
  _le.confirmReconnect = on;
  _lePaint();
}

async function _leCopy() {
  const el = document.getElementById('le-command');
  try {
    if (!navigator.clipboard?.writeText) throw new Error('no clipboard');
    await navigator.clipboard.writeText(_le.command);
    _le.copied = true;
    _lePaint();
  } catch (e) {
    el?.select();   // fallback: selected, copy by hand
  }
}

// ── Rows ─────────────────────────────────────────────────────────────────────
function _leRowKey(w) { return `${_le.lang}|${_le.data.report.analyzed_at}|${w.word}`; }

// The word behind a button index, only while the list on screen is current.
function _leWordAt(i) { return _le.lang === activeLang() ? _leWords()[i] : null; }

function _leOpenWord(i) {
  const w = _leWordAt(i);
  if (w?.word_id) openWordDetail(w.word_id);
}

function _leAdd(i, day) {
  const w = _leWordAt(i);
  if (!w) return;
  const key = _leRowKey(w);
  const state = _le.rows[key]?.state;
  if (state === 'running' || state === 'done') return;
  // Keyed by language and word: a late answer can't land in another list.
  const set = (s, text) => {
    if (s === 'idle') delete _le.rows[key];
    else _le.rows[key] = { state: s, day, text };
    _lePaint();
  };
  set('running', w.word_id ? '…' : 'Generating…');
  const run = w.word_id
    ? moveWordToDay(w.word_id, day, set)
    : addWordViaAi(w.word, day, set, _le.lang);
  return run.catch(e => set('error', e.message || 'Failed to add word'));
}

async function _leKnown(i) {
  const w = _leWordAt(i);
  if (!w) return;
  const lang = _le.lang;
  const key = _leRowKey(w);
  const state = _le.rows[key]?.state;
  if (state === 'running' || state === 'done') return;
  _le.rows[key] = { state: 'running', day: 'known', text: '…' };
  _lePaint();
  try {
    await markWordKnown(w.word, lang);
    _le.known.add(`${lang}|${w.word}`);
    delete _le.rows[key];
    _leSyncChip();
  } catch (e) {
    _le.rows[key] = { state: 'error', day: 'known', text: e.message };
  }
  _lePaint();
}

// ── Rendering ────────────────────────────────────────────────────────────────
function _leWhen(iso) {
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return '';
  const min = Math.floor((Date.now() - t.getTime()) / 60000);
  if (min < 1) return 'just now';
  if (min < 60) return `${min} min ago`;
  if (min < 24 * 60) return `${Math.floor(min / 60)} h ago`;
  return 'on ' + t.toLocaleDateString('en', { day: 'numeric', month: 'short' });
}

function _leTopErrorsHtml(errors) {
  if (!errors.length) return '';
  return `<ol class="le-errors">${errors.slice(0, 5).map(e => `<li class="le-error">
    <div class="le-error-head"><span class="le-error-title">${_escHtml(e.title)}</span><span class="le-error-count">${Number(e.count) || 0}×</span></div>
    <div class="le-explain">${_escHtml(e.explanation)}</div>
    ${(e.examples || []).map(x => `<div class="le-example"><s class="le-wrong">${_escHtml(x.wrong)}</s> → <span class="le-right">${_escHtml(x.correct)}</span></div>`).join('')}
  </li>`).join('')}</ol>`;
}

function _leConnectHtml() {
  if (!_le.command) return '';
  return `<div class="le-connect">
    <textarea id="le-command" class="le-command" readonly rows="4" spellcheck="false" onclick="this.select()">${_escHtml(_le.command)}</textarea>
    <button class="le-btn" onclick="_leCopy()">${_le.copied ? 'Copied' : 'Copy'}</button>
    <div class="le-muted">${uiText("Paste this into Terminal on your Mac, once.")}</div>
  </div>`;
}

function _leReconnectHtml() {
  if (_le.confirmReconnect) {
    return `<div class="le-confirm">The old connection stops working.
      <button class="le-btn" onclick="_leConnect()"${_le.connecting ? ' disabled' : ''}>${uiText("Reconnect")}</button>
      <button class="le-link" onclick="_leConfirmReconnect(false)">${uiText("Cancel")}</button></div>`;
  }
  return `<button class="le-link" onclick="_leConfirmReconnect(true)">${uiText("Reconnect Mac")}</button>`;
}

function _leBoxHtml() {
  const head = `<h3 class="le-title">${uiText("Your most frequent mistakes")}</h3>`;
  const d = _leData();
  const err = msg => msg ? `<div class="le-err" role="alert">${_escHtml(msg)}</div>` : '';
  if (!d) {
    const body = _le.error
      ? err('Could not load your mistakes: ' + _le.error) + `<button class="le-btn" onclick="_leLoad()">${uiText("Retry")}</button>`
      : `<div class="le-muted">${uiText("Loading…")}</div>`;
    return `<div class="le-card">${head}${body}</div>`;
  }
  const busy = d.running || _le.starting;
  const failed = !busy && d.last_error ? err('The last analysis failed: ' + d.last_error) : '';
  const errors = err(_le.error && 'Could not refresh: ' + _le.error) + failed + err(_le.actionError);
  if (!d.connected) {
    return `<div class="le-card">${head}<div>${uiText("Connect your Mac to collect your mistakes.")}</div>${errors}
      ${_le.command ? _leConnectHtml()
        : `<button class="le-btn le-primary" onclick="_leConnect()"${_le.connecting ? ' disabled' : ''}>${uiText("Connect Mac")}</button>`}</div>`;
  }
  let body, footer = '';
  const r = d.report;
  if (r) {
    body = `${r.summary ? `<p class="le-summary">${_escHtml(r.summary)}</p>` : ''}${_leTopErrorsHtml(r.top_errors || [])}`;
    const when = _leWhen(r.analyzed_at);
    const n = Number(r.errors_analyzed) || 0;
    footer = `<span class="le-muted">Updated${when ? ' ' + when : ''} · based on ${n} mistake${n === 1 ? '' : 's'}</span>
      ${busy ? `<span class="le-muted" role="status">${uiText("Analysing…")}</span>`
             : `<button class="le-link" onclick="_leAnalyze()">${uiText("Update now")}</button>`}`;
  } else if (!d.count) {
    body = `<div>${uiText("No mistakes collected in this language yet.")}</div>`;
  } else {
    const n = Number(d.count) || 0;
    body = `<div>${n} mistake${n === 1 ? '' : 's'} collected. The first analysis runs automatically.</div>
      ${busy ? `<div class="le-muted" role="status">${uiText("Analysing…")}</div>`
             : `<button class="le-btn le-primary" onclick="_leAnalyze()">${uiText("Analyse now")}</button>`}`;
  }
  return `<div class="le-card">${head}${body}${errors}
    <div class="le-foot">${footer}${_leReconnectHtml()}</div>${_leConnectHtml()}</div>`;
}

function _leRowHtml(w, i) {
  const row = _le.rows[_leRowKey(w)];
  const locked = row?.state === 'running' || row?.state === 'done';
  const off = locked ? ' disabled' : '';
  const label = (key, text) => _escHtml(row && row.day === key && locked ? row.text : text);
  const days = w.word_id ? _LE_DAYS.filter(([day]) => day !== 'list') : _LE_DAYS;
  const word = w.word_id
    ? `<button class="le-word le-word-link" onclick="_leOpenWord(${i})">${_escHtml(w.word)}</button>`
    : `<span class="le-word">${_escHtml(w.word)}</span>`;
  return `<div class="le-row">
    <div class="le-row-main">
      <div class="le-head">${word}<span class="le-pinyin">${_escHtml(w.pinyin || '')}</span></div>
      <div class="le-meaning">${_escHtml(w.meaning || '')}</div>
      <div class="le-muted">${_escHtml(w.reason || '')}</div>
      ${w.word_id ? `<div class="le-muted le-owned">${uiText("In your collection")}</div>` : ''}
      ${row?.state === 'error' ? `<div class="le-err" role="alert">${_escHtml(row.text)}</div>` : ''}
    </div>
    <div class="le-actions">
      ${days.map(([day, text]) => `<button class="le-btn" onclick="_leAdd(${i},'${day}')"${off}>${label(day, text)}</button>`).join('')}
      <button class="le-btn" onclick="_leKnown(${i})"${off}>${label('known', 'I know it')}</button>
    </div>
  </div>`;
}

function _leListHtml() {
  const d = _leData();
  if (!d?.report) return '';
  const words = _leWords();
  if (!words.length) return `<div class="browse-empty">${uiText("No suggestions right now.")}</div>`;
  return `<div class="bw-list">${words.map(_leRowHtml).join('')}</div>`;
}

// Does nothing unless the Suggested view is showing the loaded language.
function _lePaint() {
  if (!_leActive() || _le.lang !== activeLang()) return;
  const box = document.getElementById('browse-mistakes');
  const list = document.getElementById('browse-list');
  if (!box || !list) return;
  box.innerHTML = _leBoxHtml();
  list.innerHTML = _leListHtml();
}
