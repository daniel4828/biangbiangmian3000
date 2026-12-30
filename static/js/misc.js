
// ── Navigation history (#1009) ───────────────────────────────────────────────
// The header's ← used to be a hard-wired "back to the deck list", and the
// browser's own back button left the site entirely (the app never wrote a
// single history entry). Both now walk the same in-app stack: ← goes to the
// LAST screen, the 邁 logo goes home.
//
// History entries carry only an index (`{navIdx}`); the restore closures live
// in `_navEntries`, parallel to the browser's stack. They cannot be
// serialised, so a page reload loses them — an entry we can't restore falls
// back to the deck list rather than pretending to navigate.
//
// The one rule that makes both directions work: **before leaving the current
// screen** (a push OR a popstate), snapshot where we are into
// `_navEntries[_navIdx]`. Backwards then finds the previous screen and
// forwards finds the one we just left.
let _navEntries = [];      // index -> {key, restore}
let _navIdx = 0;
let _navSuppress = false;  // true while a restore closure replays a screen

// A snapshot of the screen currently on display. Returns null for screens
// that are not a place you can come back to (loading, done).
function _navHere() {
  const view = _currentView;
  // browse and review are restored by simply showing the view again: their
  // state is still in memory, so the scroll position, filters and the current
  // card survive — reloading them would throw all of that away. Both guard on
  // that state, because going home clears it and the browser's Forward button
  // can still land here afterwards.
  if (view === 'browse') {
    return { key: 'browse', restore: () => browseWords.length ? showView('browse') : openBrowse() };
  }
  if (view === 'review') {
    return { key: 'review', restore: () => card ? showView('review') : _goHomeNow() };
  }
  // The detail pages re-fetch instead: they are a single rendered page, so
  // reloading costs one request and can never show a stale or empty shell.
  if (view === 'word-detail') {
    const id = _currentWordId;
    return { key: `word:${id}`, restore: () => openWordDetail(id) };
  }
  if (view === 'hanzi-detail') {
    const id = _currentHanziId;
    return { key: `hanzi:${id}`, restore: () => openHanziDetail(id) };
  }
  if (view === 'ask') return { key: 'ask', restore: () => openAsk({ keep: true }) };
  if (view === 'archive') {
    const id = _archiveState.storyId;
    if (id != null) return { key: `archive:story:${id}`, restore: () => openArchiveStory(id) };
    const t = _archiveState.tab;
    return { key: `archive:${t}`, restore: () => openArchive(t) };
  }
  if (view === 'stats')         return { key: 'stats', restore: () => openStats() };
  if (view === 'settings') {
    // A settings sub-page is its own history entry, so Back returns to the list.
    const page = _settingsPage;
    return page
      ? { key: `settings:${page}`, restore: () => { openSettings(); openSettingsPage(page); } }
      : { key: 'settings', restore: () => openSettings() };
  }
  if (view === 'decks')         return { key: 'decks', restore: () => _goHomeNow() };
  return null;
}

// Called at the top of every screen-opening function, BEFORE it changes any
// state: it records the screen being left, not the one being opened. Pass the
// key of the screen being opened so that re-entering the screen you are
// already on (a tab flip, a re-render after an edit) doesn't pile up history
// entries that all lead back to the same place.
function navPush(destKey) {
  if (_navSuppress) return;
  const here = _navHere();
  if (!here) return;
  _navEntries[_navIdx] = here;
  if (destKey && here.key === destKey) return;
  _navIdx += 1;
  _navEntries.length = _navIdx;   // a new branch drops any forward entries
  history.pushState({ navIdx: _navIdx }, '');
  _updateBackBtn();
}

function _navReplay(entry) {
  _navSuppress = true;
  try { entry.restore(); }
  // The restore closures push nothing before their first await, so clearing
  // the flag on the next macrotask is enough to cover their synchronous part.
  finally { setTimeout(() => { _navSuppress = false; }, 0); }
}

function _updateBackBtn() {
  const b = document.getElementById('back-btn');
  if (b) b.style.display = _navIdx > 0 ? 'block' : 'none';
}

window.addEventListener('popstate', e => {
  const target = (e.state && typeof e.state.navIdx === 'number') ? e.state.navIdx : 0;
  const here = _navHere();
  if (here) _navEntries[_navIdx] = here;   // so Forward can come back here
  _navIdx = target;
  const entry = _navEntries[target];
  _updateBackBtn();
  // No entry means the page was reloaded since that entry was written — the
  // closure is gone. Home is the honest answer; silently staying put would
  // look like a dead back button.
  if (entry) _navReplay(entry);
  else _goHomeNow();
});

// ── Back / home ──────────────────────────────────────────────────────────────
// ← walks the history so that the browser's own back button (and iOS's
// swipe-back) stay in step with it.
function goBack() {
  if (_navIdx > 0) { history.back(); return; }
  _goHomeNow();
}

// The 邁 logo: all the way home, unwinding the browser history with it so
// that "back" afterwards doesn't walk into screens we already left.
function goHome() {
  if (_navIdx > 0) { history.go(-_navIdx); return; }
  _goHomeNow();
}

function _goHomeNow() {
  viewTicket();   // going home invalidates pending view loads (#1775)
  card = null; story = null; sentence = null; wordDetails = null; userInput = '';
  rootDeckId = null; unfinishedMode = false; _sessionReviewedCount = 0;
  _multiLangSession = false;
  browseWords = []; _browseCacheLang = null; _browseSelected.clear();
  _browseSupersedeLoad();   // stop a still-streaming word list (#1775)
  loadDecks();
}

// ── Daily random words popup ─────────────────────────────────────────────────
// Opens a small separate browser window showing 10 random words to use today.
// Reusing the window name means a second click reloads it → a fresh set of words.
function openRandomWords() {
  window.open('/static/random-words.html', 'randomwords',
              'width=460,height=680,menubar=no,toolbar=no,location=no');
}

// ── Import modal ─────────────────────────────────────────────────────────────

let importResolutions = {};    // {word_zh: "keep"|"update"|"custom"}
let _previewEntries = [];      // full entry list from last preview (with raw_yaml)
let _cardConfigs = {};         // {word_zh: {include, deck_path, suspended:{reading,listening,creating}}}
let _importDeckOptions = [];   // flat list of deck paths for per-card dropdowns
let _conflictData = [];        // full conflict list from last preview
let _conflictEdits = {};       // {word_zh: {field: value}} custom edits
let _conflictSelections = {};  // {word_zh: "keep"|"update"}

// Default per-category suspension states (creating active, others suspended)
const IMPORT_DEFAULT_SUSPENDED = { reading: true, listening: false, creating: false };

const NOTE_TYPE_LABEL = { vocabulary: 'Word', sentence: 'Sentence', chengyu: '成语', expression: 'Expr' };
const STATUS_ICON  = { ok: '✓', duplicate: '!', invalid: '✕' };
const STATUS_COLOR = { ok: 'var(--clr-ok,#27ae60)', duplicate: '#e67e22', invalid: '#e74c3c' };

// Escape a value for use in an HTML attribute (prevents quote-breaking)
function _ea(str) { return String(str ?? '').replace(/&/g,'&amp;').replace(/"/g,'&quot;'); }

function openYamlEditFromBtn(btn) {
  const idx = btn.dataset.idx !== undefined ? parseInt(btn.dataset.idx) : -1;
  openYamlEdit(btn.dataset.word, btn.dataset.yaml, btn.dataset.deck, idx);
}

// ── Render the per-card import table ─────────────────────────────────────────

function _importRenderTable() {
  const tbody = document.getElementById('import-table-body');
  const globalDeck = document.getElementById('import-deck-path').value.trim();

  const deckOptHtml = `<option value="">${uiText("— default —")}</option>` +
    _importDeckOptions.map(p => `<option value="${_ea(p)}">${p}</option>`).join('');

  tbody.innerHTML = _previewEntries.map((e, idx) => {
    const cfg = _cardConfigs[e.simplified] || {};
    const include  = cfg.include ?? (e.status !== 'invalid');
    const susp     = cfg.suspended || IMPORT_DEFAULT_SUSPENDED;
    const deckVal  = cfg.deck_path || '';
    const isInvalid = e.status === 'invalid';
    const isB = deckVal === '__deckB__';

    const rowClass = isInvalid ? 'import-row-invalid' : (!include ? 'import-row-excluded' : '');

    const inclBtnCls = isInvalid ? 'import-toggle-btn inactive' :
                       (include ? 'import-toggle-btn active' : 'import-toggle-btn inactive');
    const inclLabel  = include ? '+' : '−';
    const inclDisabled = isInvalid ? 'disabled' : '';

    const suspBtn = (cat) => {
      const isSusp = susp[cat] ?? IMPORT_DEFAULT_SUSPENDED[cat];
      const cls = isSusp ? 'import-toggle-btn suspended' : 'import-toggle-btn unsuspended';
      const lbl = isSusp ? '✕' : '✓';
      const dis = (!include || isInvalid) ? 'disabled' : '';
      return `<button class="${cls}" ${dis}
        onclick="importToggleSuspended(${_ea(JSON.stringify(e.simplified))}, '${cat}')"
        title="${isSusp ? 'suspended — click to activate' : 'active — click to suspend'}">${lbl}</button>`;
    };

    const statusSpan = `<span style="color:${STATUS_COLOR[e.status]}">${STATUS_ICON[e.status]}</span>` +
      (e.reason ? ` <span style="font-size:10px;color:${STATUS_COLOR[e.status]}" title="${_ea(e.reason)}">!</span>` : '');

    const isDuplicate = e.status === 'duplicate';
    let midCols;
    if (isDuplicate) {
      const dupAction = cfg.duplicate_action || 'move_import';
      const moveTarget = cfg.move_target || '';
      const moveCats = cfg.move_categories || null; // null = all
      const catChecked = (cat) => (!moveCats || moveCats.includes(cat)) ? 'checked' : '';
      const catCheckboxes = `<span style="margin-left:4px;font-size:11px">
          <label title="${uiText("Listening")}"><input type="checkbox" ${catChecked('listening')}
            onchange="importToggleDupMoveCat(${_ea(JSON.stringify(e.simplified))}, 'listening', this.checked)">L</label>
          <label title="${uiText("Reading")}"><input type="checkbox" ${catChecked('reading')}
            onchange="importToggleDupMoveCat(${_ea(JSON.stringify(e.simplified))}, 'reading', this.checked)">R</label>
          <label title="${uiText("Creating")}"><input type="checkbox" ${catChecked('creating')}
            onchange="importToggleDupMoveCat(${_ea(JSON.stringify(e.simplified))}, 'creating', this.checked)">C</label>
        </span>`;
      const moveOpts = dupAction === 'move' ? `
        <input list="import-deck-datalist" class="dup-move-target" value="${_ea(moveTarget)}"
          placeholder="${uiText("deck path")}"
          oninput="importSetDupMoveTarget(${_ea(JSON.stringify(e.simplified))}, this.value)"
          style="width:120px;font-size:11px;margin-left:4px">
        ${catCheckboxes}` :
        dupAction === 'move_import' ? `
        <span style="margin-left:4px;font-size:11px;color:var(--clr-muted,#888)">${uiText("→ import deck")}</span>
        ${catCheckboxes}` : '';
      const currentDecksHtml = (e.current_decks && e.current_decks.length)
        ? `<span style="font-size:10px;color:var(--clr-muted,#888);margin-right:4px" title="Currently in: ${_ea(e.current_decks.join(', '))}">📂 ${_ea(e.current_decks.join(', '))}</span>`
        : '';
      midCols = `<td colspan="4" style="padding:2px 6px">
        <div style="display:flex;align-items:center;flex-wrap:wrap;gap:2px">
          ${currentDecksHtml}
          <select style="font-size:11px" onchange="importSetDupAction(${_ea(JSON.stringify(e.simplified))}, this.value)">
            <option value="skip"${dupAction==='skip'?' selected':''}>${uiText("Skip")}</option>
            <option value="reset"${dupAction==='reset'?' selected':''}>${uiText("Reset progress")}</option>
            <option value="move_import"${dupAction==='move_import'?' selected':''}>${uiText("Move to import deck")}</option>
            <option value="move"${dupAction==='move'?' selected':''}>${uiText("Move to deck…")}</option>
          </select>
          ${moveOpts}
        </div>
      </td>`;
    } else {
      midCols = `<td>${suspBtn('listening')}</td>
      <td>${suspBtn('reading')}</td>
      <td>${suspBtn('creating')}</td>
      <td>
        <div class="import-deck-cell">
          <button class="import-deck-b-badge${isB ? ' active' : ''}"
            onclick="event.stopPropagation();importToggleDeckB(${_ea(JSON.stringify(e.simplified))})"
            title="${isB ? 'Remove Deck B — use default' : 'Assign to Deck B'}"
            ${(!include || isInvalid || !_deckBPath) ? 'disabled' : ''}>B</button>
          <select class="import-row-deck-select"
            onchange="importSetCardDeck(${_ea(JSON.stringify(e.simplified))}, this.value)"
            ${(!include || isInvalid || isB) ? 'disabled' : ''}>
            ${deckOptHtml}
          </select>
        </div>
      </td>`;
    }

    return `<tr class="${rowClass}" id="import-row-${idx}">
      <td>
        <button class="${inclBtnCls}" ${inclDisabled}
          onclick="importToggleInclude(${_ea(JSON.stringify(e.simplified))})">${inclLabel}</button>
      </td>
      <td style="font-weight:500" title="${_ea(e.simplified)}">${e.simplified.length > 6 ? e.simplified.slice(0,4) + '…' : e.simplified}
        ${e.raw_yaml ? `<button class="edit-cancel-btn" style="font-size:10px;padding:1px 5px;margin-left:4px"
          data-word="${_ea(e.simplified)}" data-yaml="${_ea(e.raw_yaml)}" data-deck="" data-idx="${idx}"
          onclick="openYamlEditFromBtn(this)">${uiText("Edit")}</button>` : ''}
      </td>
      <td style="color:var(--clr-muted,#888);font-size:11px;max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${_ea(e.english || '')}">${e.english || ''}</td>
      ${midCols}
      <td style="color:var(--clr-muted,#888);font-size:11px">${NOTE_TYPE_LABEL[e.note_type] || e.note_type}</td>
      <td style="color:var(--clr-muted,#888);font-size:11px">${e.hsk || ''}</td>
      <td>${statusSpan}</td>
    </tr>`;
  }).join('');

  // Set selected deck value for each row's <select> (skip B-assigned rows)
  tbody.querySelectorAll('select.import-row-deck-select').forEach((sel, i) => {
    const e = _previewEntries[i];
    if (!e) return;
    const dp = (_cardConfigs[e.simplified] || {}).deck_path || '';
    sel.value = dp === '__deckB__' ? '' : dp;
  });
}

let _resizeHandlesInited = false;
function _initImportColResize() {
  if (_resizeHandlesInited) return;
  _resizeHandlesInited = true;
  // Remove any leftover handles from a previous open
  document.querySelectorAll('.import-table .col-resize-handle').forEach(h => h.remove());
  document.querySelectorAll('.import-table thead th').forEach(th => {
    const handle = document.createElement('div');
    handle.className = 'col-resize-handle';
    th.appendChild(handle);
    let startX, startW;
    handle.addEventListener('mousedown', e => {
      startX = e.pageX;
      startW = th.offsetWidth;
      handle.classList.add('resizing');
      const onMove = e2 => { th.style.minWidth = Math.max(30, startW + e2.pageX - startX) + 'px'; };
      const onUp = () => {
        handle.classList.remove('resizing');
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
      };
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
      e.preventDefault();
      e.stopPropagation();
    });
  });
}

function importToggleInclude(wordZh) {
  const cfg = _cardConfigs[wordZh] || {};
  _cardConfigs[wordZh] = { ...cfg, include: !(cfg.include ?? true) };
  _importRenderTable();
}

function importToggleSuspended(wordZh, category) {
  const cfg = _cardConfigs[wordZh] || {};
  const susp = { ...IMPORT_DEFAULT_SUSPENDED, ...(cfg.suspended || {}) };
  susp[category] = !susp[category];
  _cardConfigs[wordZh] = { ...cfg, suspended: susp };
  _importRenderTable();
}

function importSetCardDeck(wordZh, deckPath) {
  const cfg = _cardConfigs[wordZh] || {};
  _cardConfigs[wordZh] = { ...cfg, deck_path: deckPath || null };
}

function importSetDupAction(wordZh, action) {
  const cfg = _cardConfigs[wordZh] || {};
  _cardConfigs[wordZh] = { ...cfg, duplicate_action: action };
  _importRenderTable();
}

function importSetDupMoveTarget(wordZh, target) {
  const cfg = _cardConfigs[wordZh] || {};
  _cardConfigs[wordZh] = { ...cfg, move_target: target || null };
}

function importToggleDupMoveCat(wordZh, cat, checked) {
  const cfg = _cardConfigs[wordZh] || {};
  // null means all-categories; convert to explicit list on first toggle
  const allCats = ['listening', 'reading', 'creating'];
  let cats = cfg.move_categories ? [...cfg.move_categories] : [...allCats];
  if (checked) {
    if (!cats.includes(cat)) cats.push(cat);
  } else {
    cats = cats.filter(c => c !== cat);
  }
  // If all selected, store null (= all)
  _cardConfigs[wordZh] = { ...cfg, move_categories: cats.length === allCats.length ? null : cats };
}

function importSelectAll(include) {
  _previewEntries.forEach(e => {
    if (e.status === 'invalid') return;
    const cfg = _cardConfigs[e.simplified] || {};
    _cardConfigs[e.simplified] = { ...cfg, include };
  });
  _importRenderTable();
}

function importSetAllSuspended(category, suspended) {
  _previewEntries.forEach(e => {
    if (e.status === 'invalid') return;
    const cfg = _cardConfigs[e.simplified] || {};
    const susp = { ...IMPORT_DEFAULT_SUSPENDED, ...(cfg.suspended || {}) };
    susp[category] = suspended;
    _cardConfigs[e.simplified] = { ...cfg, suspended: susp };
  });
  _importRenderTable();
}

function selectDailyDeck() {
  const d = new Date();
  const mmdd = String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  deckPickerSelect('daily::' + mmdd);
  importApplyGlobalDeck();
}

function importApplyGlobalDeck() {
  // Keep datalist in sync so new deck names appear in the move-target autocomplete
  const importDeckPath = document.getElementById('import-deck-path').value.trim();
  if (importDeckPath && !_importDeckOptions.includes(importDeckPath)) {
    const dl = document.getElementById('import-deck-datalist');
    if (dl) dl.innerHTML = [..._importDeckOptions, importDeckPath].map(p => `<option value="${_ea(p)}">`).join('');
  }
  _importRenderTable();
}

let _importDecksPromise = null;

async function _loadImportDeckSuggestions() {
  const decks = await api('GET', '/api/decks');
  window._deckSuggestions = [];
  _importDeckOptions = [];
  function addDeckSuggestions(list, prefix) {
    for (const d of list) {
      if (d.virtual) {
        if (d.children && d.children.length) addDeckSuggestions(d.children, prefix);
        continue;
      }
      if (d.category) continue;
      const path = prefix ? `${prefix}::${d.name}` : d.name;
      window._deckSuggestions.push(path);
      _importDeckOptions.push(path);
      if (d.children && d.children.length) addDeckSuggestions(d.children, path);
    }
  }
  addDeckSuggestions(decks, '');

  // Populate datalist for duplicate move-target autocomplete
  const dl = document.getElementById('import-deck-datalist');
  if (dl) dl.innerHTML = _importDeckOptions.map(p => `<option value="${_ea(p)}">`).join('');
}

function openImportModal() {
  // Hide modal in case this is a "Try Again" from an error state
  document.getElementById('import-modal-overlay').style.display = 'none';
  document.getElementById('import-modal').style.display = 'none';

  importResolutions = {};
  _previewEntries = [];
  _cardConfigs = {};
  _conflictData = [];
  _conflictEdits = {};
  _conflictSelections = {};
  document.getElementById('import-file').value = '';
  document.getElementById('import-preview').style.display = 'none';
  document.getElementById('import-conflicts-section').style.display = 'none';
  document.getElementById('import-result').style.display = 'none';
  document.getElementById('import-submit-btn').style.display = '';
  document.getElementById('import-deck-path').value = '';
  document.getElementById('deck-picker-new-badge').style.display = 'none';
  document.getElementById('deck-picker-dropdown').style.display = 'none';

  // Open OS file picker immediately — .click() must stay synchronous within the
  // user gesture; awaiting the network first delayed the picker by seconds (#466)
  document.getElementById('import-file').click();

  // Deck suggestions load in parallel; previewImport awaits them before rendering
  _importDecksPromise = _loadImportDeckSuggestions();
}

function closeImportModal() {
  document.getElementById('import-modal-overlay').style.display = 'none';
  document.getElementById('import-modal').style.display = 'none';
  // Button and deck-B field are reset on open: they are visible while fading out.
  _resizeHandlesInited = false;
  _deckBPath = null;
  document.getElementById('deck-b-picker-dropdown').style.display = 'none';
}

function onImportFileChange() {
  const fileInput = document.getElementById('import-file');
  if (!fileInput.files.length) return;  // user cancelled picker

  importResolutions = {};
  _previewEntries = [];
  _cardConfigs = {};
  _conflictData = [];
  _conflictEdits = {};
  _conflictSelections = {};
  document.getElementById('import-preview').style.display = 'none';
  document.getElementById('import-conflicts-section').style.display = 'none';
  document.getElementById('import-result').style.display = 'none';
  document.getElementById('import-deck-section').style.display = 'none';
  document.getElementById('import-submit-btn').style.display = 'none';
  const btn = document.getElementById('import-submit-btn');
  btn.onclick = doImport;
  btn.disabled = false;
  btn.textContent = uiText('Import');
  document.getElementById('import-deck-b-path').value = '';
  document.getElementById('deck-b-new-badge').style.display = 'none';

  // Open modal now that a file has been chosen
  document.getElementById('import-modal-overlay').style.display = 'block';
  document.getElementById('import-modal').style.display = 'flex';

  // Auto-preview as soon as a file is selected
  previewImport();
}

async function previewImport(yamlContent) {
  const fileInput = document.getElementById('import-file');
  if (!yamlContent && !fileInput.files.length) { showError('Please select a YAML file.'); return; }

  const btn = document.getElementById('import-preview-btn');
  btn.disabled = true;
  holdWidth(btn);
  btn.textContent = uiText('Loading…');

  const form = new FormData();
  if (yamlContent) {
    form.append('file', new File([yamlContent], 'edited.yaml', { type: 'application/x-yaml' }));
  } else {
    form.append('file', fileInput.files[0]);
  }

  try {
    const res = await fetch('/api/import/preview', { method: 'POST', body: form });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    const data = await res.json();

    if (data.error) {
      const resultEl = document.getElementById('import-result');
      const d = data.error_detail || {};
      let msg = `<strong style="color:#e74c3c">${uiText("YAML parse error")}</strong>`;
      if (d.line) msg += ` at line ${d.line}${d.column ? `, column ${d.column}` : ''}`;
      msg += '<br>';
      const esc = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
      if (d.problem) msg += `<br><strong>Problem:</strong> ${esc(d.problem)}`;
      if (d.context) msg += `<br><strong>${uiText("Context:")}</strong> ${esc(d.context)}`;
      if (d.tip)     msg += `<br><br><span style="color:#f39c12">${esc(d.tip)}</span>`;
      if (!d.problem && !d.context) msg += `<br>${esc(data.error)}`;
      resultEl.innerHTML = `<div style="font-family:monospace;font-size:12px;background:rgba(231,76,60,.08);border-radius:4px;padding:10px;line-height:1.7">${msg}</div>`;
      resultEl.style.display = 'block';
      // Show "Try Again" button — no deck picker needed yet
      document.getElementById('import-deck-section').style.display = 'none';
      const submitBtn = document.getElementById('import-submit-btn');
      submitBtn.textContent = uiText('Try Again');
      submitBtn.onclick = openImportModal;
      submitBtn.style.display = '';
      btn.disabled = false;
      btn.textContent = uiText('Preview');
      return;
    }

    // Summary line
    const s = data.summary;
    const summaryEl = document.getElementById('import-summary');
    const parts = [];
    if (s.ok)           parts.push(`<span style="color:${STATUS_COLOR.ok}">${s.ok} ready</span>`);
    if (s.duplicate)    parts.push(`<span style="color:${STATUS_COLOR.duplicate}">${s.duplicate} duplicate</span>`);
    if (s.invalid)      parts.push(`<span style="color:${STATUS_COLOR.invalid}">${s.invalid} invalid</span>`);
    if (s.unknown_type) parts.push(`${s.unknown_type} unknown type`);
    summaryEl.innerHTML = parts.join(' · ') || 'No importable entries found.';

    // Initialize card configs with defaults
    _previewEntries = data.entries;
    const prevConfigs = { ..._cardConfigs };  // preserve any existing user changes
    _cardConfigs = {};
    data.entries.forEach(e => {
      if (prevConfigs[e.simplified]) {
        const prev = prevConfigs[e.simplified];
        // If status changed from invalid → ok/duplicate, reset include to true
        const wasInvalid = prev.include === false && e.status !== 'invalid';
        _cardConfigs[e.simplified] = wasInvalid
          ? { ...prev, include: true }
          : prev;
      } else {
        _cardConfigs[e.simplified] = {
          include: e.status !== 'invalid',
          deck_path: null,
          suspended: { ...IMPORT_DEFAULT_SUSPENDED },
          ...(e.status === 'duplicate' ? { duplicate_action: 'move_import' } : {}),
        };
      }
    });

    // Deck suggestions were kicked off in openImportModal; the table's per-card
    // deck dropdowns need them, so wait here (usually already resolved)
    if (_importDecksPromise) { try { await _importDecksPromise; } catch (e) { console.error('Deck suggestions failed to load:', e); } }

    _importRenderTable();
    document.getElementById('import-preview').style.display = 'block';
    _initImportColResize();

    // Conflict resolution
    if (data.conflicts && data.conflicts.length > 0) {
      importResolutions = {};
      _conflictData = data.conflicts;
      _conflictSelections = {};
      _conflictEdits = {};
      data.conflicts.forEach(c => { _conflictSelections[c.simplified] = 'keep'; });
      document.getElementById('import-conflicts-count').textContent =
        `${data.conflicts.length} word conflict${data.conflicts.length === 1 ? '' : 's'}`;
      document.getElementById('import-conflicts-section').style.display = 'block';
    } else {
      _conflictData = [];
      document.getElementById('import-conflicts-section').style.display = 'none';
    }

    // Show deck picker + Import button now that YAML is valid
    document.getElementById('import-deck-section').style.display = '';
    // Auto-select today's daily deck as the target, unless the user already chose one.
    if (!document.getElementById('import-deck-path').value.trim()) selectDailyDeck();
    const submitBtn = document.getElementById('import-submit-btn');
    submitBtn.textContent = uiText('Import');
    submitBtn.onclick = doImport;
    submitBtn.style.display = '';
    if (!yamlContent) btn.style.display = 'none';
    else { btn.disabled = false; btn.textContent = uiText('Preview'); }
  } catch (e) {
    showError('Preview failed: ' + e.message);
    btn.disabled = false;
    btn.textContent = uiText('Preview');
  }
}

async function doImport() {
  // If a file was loaded via the YAML editor preview flow, fall back to upload
  const fileInput = document.getElementById('import-file');
  if (fileInput.files.length) { return _doUploadImport(); }

  const deckPath  = document.getElementById('import-deck-path').value.trim();
  const resultEl  = document.getElementById('import-result');

  if (!deckPath) { showError('Please enter a target deck.'); return; }

  const btn = document.getElementById('import-submit-btn');
  btn.disabled = true;
  holdWidth(btn);
  btn.textContent = uiText('Importing…');
  resultEl.style.display = 'none';

  const form = new FormData();
  form.append('deck_path', deckPath);

  try {
    const res = await fetch('/api/import/directory', { method: 'POST', body: form });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || res.statusText);

    const hasErrors = data.errors && data.errors.length > 0;

    if (!hasErrors) {
      closeImportModal();
    }

    loadDecks();
    const parts = [`✓ Imported ${data.imported}`];
    if (data.skipped_duplicate) parts.push(`${data.skipped_duplicate} duplicates skipped`);
    if (data.skipped_invalid)   parts.push(`${data.skipped_invalid} invalid skipped`);
    if (hasErrors) parts.push(`${data.errors.length} file error(s)`);

    if (hasErrors) {
      // Show detailed errors inside the modal
      const errLines = data.errors.map(e => {
        let msg = `${e.file || 'unknown file'}`;
        if (e.line)    msg += `, line ${e.line}`;
        if (e.column)  msg += `, col ${e.column}`;
        msg += '\n';
        if (e.problem) msg += `  Problem: ${e.problem}\n`;
        if (e.context) msg += `  Context: ${e.context}\n`;
        if (e.tip)     msg += `  Tip: ${e.tip}\n`;
        return msg;
      }).join('\n');
      resultEl.innerHTML =
        `<div style="color:#27ae60;margin-bottom:6px">${parts.join(' · ')}</div>` +
        `<div style="color:#e74c3c;background:rgba(231,76,60,.08);border-radius:4px;padding:8px;font-family:monospace;font-size:12px">${errLines.replace(/</g,'&lt;').replace(/\n/g,'<br>')}</div>`;
      resultEl.style.display = 'block';
      btn.disabled = false;
      btn.textContent = uiText('Import');
    } else {
      const banner = document.getElementById('error-banner');
      banner.textContent = parts.join(' · ');
      banner.style.background = '#27ae60';
      banner.style.color = '#fff';
      banner.style.display = 'block';
      setTimeout(() => { banner.style.display = 'none'; banner.style.background = ''; banner.style.color = ''; }, 4000);
    }
  } catch (e) {
    resultEl.style.display = 'block';
    resultEl.innerHTML = `<span style="color:#e74c3c">Error: ${e.message}</span>`;
    btn.disabled = false;
    btn.textContent = uiText('Import');
  }
}

// Poll /api/import/progress/{jobId} until the background import thread
// finishes (issue #458 — upload no longer blocks the request). Resolves with
// the import summary dict, or throws on error/timeout.
async function _pollImportJob(jobId, { timeoutMs = 5 * 60 * 1000, intervalMs = 1000 } = {}) {
  const start = Date.now();
  while (true) {
    if (Date.now() - start > timeoutMs) throw new Error('Import timed out after 5 minutes.');
    const res = await fetch(`/api/import/progress/${jobId}`);
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    const job = await res.json();
    if (job.status === 'done') return job.summary;
    if (job.status === 'error') throw new Error(job.error || 'Import failed');
    await new Promise(r => setTimeout(r, intervalMs));
  }
}

function _showImportPollingSpinner(resultEl) {
  resultEl.style.display = 'block';
  resultEl.innerHTML = '<div style="display:flex;align-items:center;gap:10px;padding:4px 0">'
    + '<div class="spinner" style="width:18px;height:18px;border-width:2px;margin:0"></div>'
    + `<span>${uiText("Importing…")}</span></div>`;
}

async function _doUploadImport() {
  // Legacy flow: used when YAML editor previews a file via file input
  const fileInput = document.getElementById('import-file');
  const deckPath  = document.getElementById('import-deck-path').value.trim();
  const resultEl  = document.getElementById('import-result');

  if (!deckPath) { showError('Please enter a target deck.'); return; }

  const btn = document.getElementById('import-submit-btn');
  btn.disabled = true;
  holdWidth(btn);
  btn.textContent = uiText('Importing…');

  const cardConfigsMap = {};
  _previewEntries.forEach(e => {
    const cfg = _cardConfigs[e.simplified];
    if (cfg) {
      let resolved = {
        ...cfg,
        deck_path: cfg.deck_path === '__deckB__' ? (_deckBPath || null) : cfg.deck_path
      };
      if (resolved.duplicate_action === 'move_import') {
        resolved = { ...resolved, duplicate_action: 'move', move_target: deckPath || null };
      }
      cardConfigsMap[e.simplified] = resolved;
    }
  });

  const form = new FormData();
  form.append('file', fileInput.files[0]);
  form.append('deck_path', deckPath);
  if (Object.keys(importResolutions).length > 0) {
    form.append('resolutions', JSON.stringify(importResolutions));
  }
  form.append('card_configs', JSON.stringify(cardConfigsMap));
  const customFieldsMap = {};
  _conflictData.forEach(c => {
    if (importResolutions[c.simplified] === 'custom') {
      const sel = _conflictSelections[c.simplified] || 'keep';
      const base = sel === 'keep' ? c.existing : c.incoming;
      const edits = _conflictEdits[c.simplified] || {};
      customFieldsMap[c.simplified] = { ...base, ...edits };
    }
  });
  if (Object.keys(customFieldsMap).length > 0) {
    form.append('custom_fields', JSON.stringify(customFieldsMap));
  }

  try {
    const res = await fetch('/api/import/upload', { method: 'POST', body: form });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || res.statusText);
    }
    const { job_id } = await res.json();
    _showImportPollingSpinner(resultEl);
    const data = await _pollImportJob(job_id);
    resultEl.style.display = 'none';
    closeImportModal();
    loadDecks();

    const parts = [`✓ Imported ${data.imported}`];
    if (data.skipped_duplicate) parts.push(`${data.skipped_duplicate} duplicates skipped`);
    if (data.skipped_invalid)   parts.push(`${data.skipped_invalid} invalid skipped`);
    const banner = document.getElementById('error-banner');
    banner.textContent = parts.join(' · ');
    banner.style.background = data.skipped_invalid ? '#e67e22' : '#27ae60';
    banner.style.color = '#fff';
    banner.style.display = 'block';
    setTimeout(() => { banner.style.display = 'none'; banner.style.background = ''; banner.style.color = ''; }, 4000);
  } catch (e) {
    resultEl.style.display = 'block';
    resultEl.innerHTML = `<span style="color:#e74c3c">Error: ${e.message}</span>`;
    btn.disabled = false;
    btn.textContent = uiText('Import');
  }
}

const _CF_FIELD_LABELS = { pinyin: 'Pinyin', definition: 'Definition', traditional: 'Traditional' };

function openConflictModal() {
  _renderConflictModal();
  document.getElementById('conflict-modal-overlay').style.display = 'block';
  document.getElementById('conflict-modal').style.display = 'flex';
}

function closeConflictModal() {
  document.getElementById('conflict-modal-overlay').style.display = 'none';
  document.getElementById('conflict-modal').style.display = 'none';
}

function _renderConflictModal() {
  const body = document.getElementById('conflict-modal-body');
  body.innerHTML = _conflictData.map((c, idx) => {
    const sel = _conflictSelections[c.simplified] || 'keep';
    const edits = _conflictEdits[c.simplified] || {};

    const renderField = (f) => {
      const existingVal = c.existing[f] || '';
      const incomingVal = c.incoming[f] || '';
      const isEdited = edits[f] !== undefined;
      const isDiff = existingVal !== incomingVal;
      const currentVal = isEdited ? edits[f] : (sel === 'keep' ? existingVal : incomingVal);
      return `
        <div class="cf-field">
          <div class="cf-field-label">
            ${_CF_FIELD_LABELS[f]}
            <span id="cf-badge-${idx}-${f}" class="cf-edited-badge" style="${isEdited ? '' : 'display:none'}">${uiText("edited")}</span>
            ${isDiff && !isEdited ? `<span class="cf-diff-badge">${uiText("differs")}</span>` : ''}
          </div>
          <div class="cf-field-compare">
            <span class="cf-compare-val ${sel === 'keep' && !isEdited ? 'cf-active' : ''}"
              title="Existing: ${_ea(existingVal)}"
              onclick="conflictLoadField(${idx},'${f}','existing')">${existingVal || '—'}</span>
            <span style="color:var(--clr-muted,#888)">⇄</span>
            <span class="cf-compare-val ${sel === 'update' && !isEdited ? 'cf-active' : ''}"
              title="Incoming: ${_ea(incomingVal)}"
              onclick="conflictLoadField(${idx},'${f}','incoming')">${incomingVal || '—'}</span>
          </div>
          <input class="edit-input cf-field-input" value="${_ea(currentVal)}"
            oninput="conflictEditField(${idx},'${f}',this.value)">
        </div>`;
    };

    return `
      <div class="cf-card">
        <div class="cf-card-header">
          <span class="cf-word">${c.simplified}</span>
          <div class="cf-version-btns">
            <button class="cf-version-btn ${sel === 'keep' ? 'cf-version-selected' : ''}"
              onclick="conflictSelectVersion(${idx},'keep')">${uiText("✓ Existing")}</button>
            <button class="cf-version-btn ${sel === 'update' ? 'cf-version-selected' : ''}"
              onclick="conflictSelectVersion(${idx},'update')">${uiText("✓ Incoming")}</button>
          </div>
        </div>
        ${Object.keys(_CF_FIELD_LABELS).map(renderField).join('')}
      </div>`;
  }).join('');
}

function conflictSelectVersion(idx, version) {
  const c = _conflictData[idx];
  if (!c) return;
  _conflictSelections[c.simplified] = version;
  delete _conflictEdits[c.simplified];
  _renderConflictModal();
}

function conflictLoadField(idx, field, source) {
  const c = _conflictData[idx];
  if (!c) return;
  const val = source === 'existing' ? (c.existing[field] || '') : (c.incoming[field] || '');
  _conflictEdits[c.simplified] = { ...(_conflictEdits[c.simplified] || {}), [field]: val };
  _renderConflictModal();
}

function conflictEditField(idx, field, value) {
  const c = _conflictData[idx];
  if (!c) return;
  const edits = { ...(_conflictEdits[c.simplified] || {}) };
  const sel = _conflictSelections[c.simplified] || 'keep';
  const baseVal = sel === 'keep' ? (c.existing[field] || '') : (c.incoming[field] || '');
  if (value !== baseVal) {
    edits[field] = value;
  } else {
    delete edits[field];
  }
  _conflictEdits[c.simplified] = Object.keys(edits).length ? edits : undefined;
  if (!_conflictEdits[c.simplified]) delete _conflictEdits[c.simplified];
  // Update just the badge without re-rendering (preserve focus)
  const badgeEl = document.getElementById(`cf-badge-${idx}-${field}`);
  if (badgeEl) {
    badgeEl.style.display = edits[field] !== undefined ? '' : 'none';
  }
}

function conflictAcceptAll(version) {
  _conflictData.forEach(c => {
    _conflictSelections[c.simplified] = version;
    delete _conflictEdits[c.simplified];
  });
  _renderConflictModal();
}

function conflictDone() {
  importResolutions = {};
  _conflictData.forEach(c => {
    const edits = _conflictEdits[c.simplified];
    if (edits && Object.keys(edits).length > 0) {
      importResolutions[c.simplified] = 'custom';
    } else {
      importResolutions[c.simplified] = _conflictSelections[c.simplified] || 'keep';
    }
  });
  closeConflictModal();
}

// ── Trash ────────────────────────────────────────────────────────────────────
let _trashData = null;
let _trashExpandedDecks = new Set();

function _trashDaysLeft(deleted_at) {
  const purgeDate = new Date(deleted_at + 'Z');
  purgeDate.setDate(purgeDate.getDate() + 30);
  return Math.ceil((purgeDate - Date.now()) / 86400000);
}

function _renderTrash() {
  const { decks, cards } = _trashData;
  const body = document.getElementById('trash-modal-body');
  const isEmpty = !decks.length && !cards.length;
  document.getElementById('trash-empty-all-btn').style.display = isEmpty ? 'none' : '';
  let html = '';

  if (decks.length) {
    html += `<div class="trash-section-header">${uiText("Decks")}</div>`;
    for (const d of decks) {
      const expanded = _trashExpandedDecks.has(d.id);
      const hasCards = d.cards && d.cards.length > 0;
      const info = `<span class="trash-row-info">
          <span class="trash-name">${d.name}</span>
          <span class="trash-meta">${hasCards ? d.cards.length + ' card' + (d.cards.length !== 1 ? 's' : '') : 'empty'} · ${_trashDaysLeft(d.deleted_at)}d left</span>
        </span>`;
      // The whole row toggles; the button's click only bubbles up to it.
      const main = hasCards
        ? `<button type="button" class="trash-row-main" data-deck="${d.id}" aria-expanded="${expanded}">
            <span class="trash-toggle" aria-hidden="true">${expanded ? '▾' : '▸'}</span>${info}
          </button>`
        : `<span class="trash-toggle-spacer"></span>${info}`;
      html += `<div class="trash-row${hasCards ? ' trash-row-toggle' : ''}" data-trash-deck="${d.id}"${hasCards ? ` onclick="toggleTrashDeck(${d.id})"` : ''}>
        ${main}
        <div class="trash-row-actions">
          <button class="trash-restore-btn" onclick="event.stopPropagation();restoreDeck(${d.id})">${uiText("Restore")}</button>
          <button class="trash-purge-btn" onclick="event.stopPropagation();purgeDeck(${d.id})">${uiText("Delete")}</button>
        </div>
      </div>`;
      if (expanded && hasCards) {
        html += `<div class="trash-deck-cards">
          <div class="trash-deck-cards-header">
            <button class="trash-purge-btn trash-purge-all-cards-btn" onclick="purgeAllCardsFromDeck(${d.id}, ${d.cards.length})">${uiText("Delete all cards")}</button>
          </div>`;
        for (const c of d.cards) {
          html += `<div class="trash-card-row" data-trash-card="${c.id}">
            <div class="trash-row-info">
              <span class="trash-name">${c.word_zh}</span>
              <span class="trash-meta">${c.category} · ${c.state}</span>
            </div>
            <button class="trash-purge-btn" onclick="purgeCardFromDeck(${d.id}, ${c.id})">${uiText("Delete")}</button>
          </div>`;
        }
        html += '</div>';
      }
    }
  }

  if (cards.length) {
    html += `<div class="trash-section-header">${uiText("Cards")}</div>`;
    html += cards.map(c => `<div class="trash-row" data-trash-card="${c.id}">
      <div class="trash-row-info">
        <span class="trash-name">${c.word_zh}</span>
        <span class="trash-meta">${c.category} · ${c.deck_path} · ${_trashDaysLeft(c.deleted_at)}d left</span>
      </div>
      <div class="trash-row-actions">
        <button class="trash-restore-btn" onclick="restoreCard(${c.id})">${uiText("Restore")}</button>
        <button class="trash-purge-btn" onclick="purgeCard(${c.id})">${uiText("Delete")}</button>
      </div>
    </div>`).join('');
  }

  body.innerHTML = html || `<div class="trash-empty">${uiText("Trash is empty")}</div>`;
}

async function _refreshTrash() {
  const body = document.getElementById('trash-modal-body');
  try {
    _trashData = await api('GET', '/api/trash');
    _renderTrash();
  } catch (e) {
    body.innerHTML = `<div class="trash-empty">Error: ${e.message}</div>`;
  }
}

async function openTrash() {
  document.getElementById('trash-modal-overlay').style.display = '';
  document.getElementById('trash-modal').style.display = '';
  document.getElementById('trash-modal-body').innerHTML =
    `<div class="sk-list" aria-busy="true" aria-label="${uiText("Loading")}">`
    + ('<div class="trash-row sk-row"><div class="trash-row-info">'
      + '<span class="sk-line sk-w40"></span><span class="sk-line sk-w60"></span></div></div>').repeat(3)
    + '</div>';
  await _refreshTrash();
}

function toggleTrashDeck(id) {
  if (_trashExpandedDecks.has(id)) _trashExpandedDecks.delete(id);
  else _trashExpandedDecks.add(id);
  _renderTrash();
  // The re-render replaced the row: keep keyboard focus on it.
  document.querySelector(`.trash-row-main[data-deck="${id}"]`)?.focus({ preventScroll: true });
}

function closeTrash() {
  document.getElementById('trash-modal-overlay').style.display = 'none';
  document.getElementById('trash-modal').style.display = 'none';
}
// Collapses a trash row (and an expanded deck's card block) before the redraw.
function _collapseTrashRow(selector) {
  const row = document.querySelector(`#trash-modal-body ${selector}`);
  const rows = [row];
  if (row?.nextElementSibling?.classList.contains('trash-deck-cards')) rows.push(row.nextElementSibling);
  return Promise.all(rows.map(r => collapseRow(r)));
}
async function restoreDeck(id) {
  await api('POST', `/api/trash/${id}/restore`);
  loadDecks();
  await _collapseTrashRow(`[data-trash-deck="${id}"]`);
  await _refreshTrash();
}
async function purgeDeck(id) {
  const ok = await showConfirm('Permanently delete this deck and all its cards?');
  if (!ok) return;
  await api('DELETE', `/api/trash/${id}`);
  _trashExpandedDecks.delete(id);
  await _collapseTrashRow(`[data-trash-deck="${id}"]`);
  await _refreshTrash();
  loadDecks();
}
async function restoreCard(id) {
  await api('POST', `/api/trash/cards/${id}/restore`);
  await _collapseTrashRow(`[data-trash-card="${id}"]`);
  await _refreshTrash();
}
async function purgeCard(id) {
  const ok = await showConfirm('Permanently delete this card?');
  if (!ok) return;
  await api('DELETE', `/api/trash/cards/${id}`);
  await _collapseTrashRow(`[data-trash-card="${id}"]`);
  await _refreshTrash();
}
async function purgeCardFromDeck(deckId, cardId) {
  const ok = await showConfirm('Permanently delete this card?');
  if (!ok) return;
  await api('DELETE', `/api/trash/${deckId}/cards/${cardId}`);
  await _collapseTrashRow(`[data-trash-card="${cardId}"]`);
  await _refreshTrash();
}
async function purgeAllCardsFromDeck(deckId, count) {
  const ok = await showConfirm(`Permanently delete all ${count} card${count !== 1 ? 's' : ''} in this deck?`);
  if (!ok) return;
  await api('DELETE', `/api/trash/${deckId}/cards`);
  await _refreshTrash();
}
async function emptyTrash() {
  const ok = await showConfirm('Permanently delete everything in trash? This cannot be undone.');
  if (!ok) return;
  await api('DELETE', '/api/trash');
  _trashExpandedDecks.clear();
  await _refreshTrash();
  loadDecks();
}
// ── YAML entry editor ────────────────────────────────────────────────────────

let _yamlEditDeckPath = '';
let _yamlEditEntryIdx = -1; // >=0 means opened from preview table → Save mode

function openYamlEdit(wordZh, rawYaml, deckPath, entryIdx) {
  _yamlEditDeckPath = deckPath || document.getElementById('import-deck-path').value.trim();
  _yamlEditEntryIdx = (entryIdx !== undefined && entryIdx >= 0) ? entryIdx : -1;
  document.getElementById('yaml-edit-title').textContent = wordZh;
  document.getElementById('yaml-edit-textarea').value = rawYaml;
  document.getElementById('yaml-edit-feedback').style.display = 'none';
  document.getElementById('yaml-edit-feedback').innerHTML = '';
  document.getElementById('yaml-edit-check-btn').disabled = false;
  const importBtn = document.getElementById('yaml-edit-import-btn');
  importBtn.disabled = false;
  if (_yamlEditEntryIdx >= 0) {
    importBtn.textContent = uiText('Save');
    importBtn.onclick = saveYamlEdit;
  } else {
    importBtn.textContent = uiText('Import');
    importBtn.onclick = importYamlEntry;
  }
  document.getElementById('yaml-edit-overlay').style.display = 'block';
  document.getElementById('yaml-edit-modal').style.display = 'flex';
}

function closeYamlEdit() {
  document.getElementById('yaml-edit-overlay').style.display = 'none';
  document.getElementById('yaml-edit-modal').style.display = 'none';
}

async function saveYamlEdit() {
  if (_yamlEditEntryIdx < 0 || !_previewEntries.length) return;
  const newYaml = document.getElementById('yaml-edit-textarea').value.trim();
  // Update the entry in our in-memory list
  _previewEntries[_yamlEditEntryIdx].raw_yaml = newYaml;
  // Reconstruct the full YAML from all entries that have raw_yaml
  const yamlContent = _previewEntries
    .filter(e => e.raw_yaml)
    .map(e => `- ${e.raw_yaml.replace(/\n/g, '\n  ')}`)
    .join('\n');
  closeYamlEdit();
  await previewImport(yamlContent);
}

async function checkYamlEntry() {
  const yamlText = document.getElementById('yaml-edit-textarea').value.trim();
  const feedbackEl = document.getElementById('yaml-edit-feedback');
  const btn = document.getElementById('yaml-edit-check-btn');
  btn.disabled = true;
  holdWidth(btn);
  btn.textContent = uiText('Checking…');

  try {
    const blob = new Blob([`- ${yamlText.replace(/\n/g, '\n  ')}`], { type: 'application/x-yaml' });
    const form = new FormData();
    form.append('file', new File([blob], 'entry.yaml'));
    const res = await fetch('/api/import/preview', { method: 'POST', body: form });
    const data = await res.json();

    feedbackEl.style.display = 'block';
    if (data.error) {
      feedbackEl.innerHTML = `<span style="color:#e74c3c">YAML error: ${data.error}</span>`;
    } else if (!data.entries.length) {
      feedbackEl.innerHTML = `<span style="color:#e74c3c">${uiText("No entry found — check the YAML structure.")}</span>`;
    } else {
      const e = data.entries[0];
      const color = STATUS_COLOR[e.status] || '#888';
      feedbackEl.innerHTML = `<span style="color:${color}">${STATUS_ICON[e.status]} ${e.simplified}</span>`
        + (e.reason ? ` <span style="color:#e74c3c;font-size:12px">${e.reason}</span>` : '')
        + (e.status === 'ok' ? ` <span style="color:var(--clr-muted,#888);font-size:12px">${uiText("— ready to import")}</span>` : '');
    }
  } catch (err) {
    feedbackEl.style.display = 'block';
    feedbackEl.innerHTML = `<span style="color:#e74c3c">Check failed: ${err.message}</span>`;
  } finally {
    btn.disabled = false;
    btn.textContent = uiText('Check');
  }
}

async function importYamlEntry() {
  const yamlText = document.getElementById('yaml-edit-textarea').value.trim();
  const feedbackEl = document.getElementById('yaml-edit-feedback');
  const btn = document.getElementById('yaml-edit-import-btn');

  if (!_yamlEditDeckPath) {
    feedbackEl.style.display = 'block';
    feedbackEl.innerHTML = `<span style="color:#e74c3c">${uiText("No target deck — go back and set one.")}</span>`;
    return;
  }

  btn.disabled = true;
  holdWidth(btn);
  btn.textContent = uiText('Importing…');

  try {
    // Wrap the entry dict as a YAML list item
    const blob = new Blob([`- ${yamlText.replace(/\n/g, '\n  ')}`], { type: 'application/x-yaml' });
    const form = new FormData();
    form.append('file', new File([blob], 'entry.yaml'));
    form.append('deck_path', _yamlEditDeckPath);
    const res = await fetch('/api/import/upload', { method: 'POST', body: form });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    const { job_id } = await res.json();
    feedbackEl.style.display = 'block';
    feedbackEl.innerHTML = '<div style="display:flex;align-items:center;gap:8px">'
      + '<div class="spinner" style="width:16px;height:16px;border-width:2px;margin:0"></div>'
      + `<span>${uiText("Importing…")}</span></div>`;
    const data = await _pollImportJob(job_id);

    feedbackEl.style.display = 'block';
    if (data.imported > 0) {
      feedbackEl.innerHTML = `<span style="color:${STATUS_COLOR.ok}">${uiText("Imported successfully.")}</span>`;
      btn.textContent = uiText('Done');
      btn.onclick = closeYamlEdit;
      btn.disabled = false;
      loadDecks();
    } else if (data.skipped_duplicate > 0) {
      feedbackEl.innerHTML = `<span style="color:#e67e22">${uiText("Already in deck — nothing imported.")}</span>`;
      btn.disabled = false;
      btn.textContent = uiText('Import');
    } else {
      const reason = data.skipped_entries?.[0]?.reason || 'unknown reason';
      feedbackEl.innerHTML = `<span style="color:#e74c3c">Still invalid: ${reason}</span>`;
      btn.disabled = false;
      btn.textContent = uiText('Import');
    }
  } catch (err) {
    feedbackEl.style.display = 'block';
    feedbackEl.innerHTML = `<span style="color:#e74c3c">Import failed: ${err.message}</span>`;
    btn.disabled = false;
    btn.textContent = uiText('Import');
  }
}


function _isVisible(id) {
  return dialogIsOpen(document.getElementById(id));
}

function _isEditableFocusTarget(el) {
  if (!el) return false;
  const tag = el.tagName;
  // Non-text input controls (range slider, checkbox, etc.) don't capture
  // typing, so they must NOT block review/global shortcuts. Otherwise, e.g.
  // focusing the listening Hint slider would swallow keys 1–5 and Space.
  if (tag === 'INPUT') {
    const NON_TEXT = ['range', 'checkbox', 'radio', 'button', 'submit', 'reset', 'file', 'color'];
    if (NON_TEXT.includes((el.type || '').toLowerCase())) return false;
  }
  const editable = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
  if (!editable) return false;
  const style = getComputedStyle(el);
  return style.display !== 'none' && style.visibility !== 'hidden';
}

function _hasOpenModal() {
  const modalIds = [
    'modal-overlay',
    'edit-modal-overlay',
    'story-modal-overlay',
    'import-modal-overlay',
    'yaml-edit-overlay',
    'prompt-modal-overlay',
    'trash-modal-overlay',
    'story-error-overlay',
    'hanzi-regen-modal-overlay',
    'hanzi-edit-modal-overlay',
    'conflict-modal-overlay',
    'kahneman-examples-overlay',
    'logs-modal-overlay',
    'wd-popup-overlay',
  ];
  return modalIds.some(_isVisible);
}

// ── FSRS scheduler inspector (Shift+S) ──────────────────────────────────────
const _RATING_NAMES = { 1: 'Again', 2: 'Hard', 3: 'Good', 4: 'Easy' };

function _fsrsInspectorOpen() {
  const ov = document.getElementById('fsrs-inspector-overlay');
  return ov && ov.style.display !== 'none' && ov.style.display !== '';
}
function toggleFsrsInspector() {
  if (_fsrsInspectorOpen()) closeFsrsInspector();
  else openFsrsInspector();
}
function openFsrsInspector() {
  const ov = document.getElementById('fsrs-inspector-overlay');
  if (!ov) return;
  renderFsrsInspector();
  ov.style.display = 'flex';
}
function closeFsrsInspector() {
  const ov = document.getElementById('fsrs-inspector-overlay');
  if (ov) ov.style.display = 'none';
}

function _fsrsFmtIvl(d) {
  if (d == null) return '—';
  if (d < 1) return '<1d';
  if (d < 31) return d + 'd';
  if (d < 365) { const m = Math.floor(d / 30), r = d % 30; return r ? `${m}mo ${r}d` : `${m}mo`; }
  return (d / 365).toFixed(1).replace(/\.0$/, '') + 'y';
}
function _fsrsParam(k, v, title) {
  const t = title ? ` title="${title}"` : '';
  return `<div class="fsrs-param"${t}><span class="k">${k}</span><span class="v">${v}</span></div>`;
}

function renderFsrsInspector() {
  const body = document.getElementById('fsrs-insp-body');
  if (!body) return;
  if (!card) { body.innerHTML = `<div class="fsrs-note">${uiText("No card is being reviewed.")}</div>`; return; }
  const f = card.fsrs;
  if (!f) { body.innerHTML = `<div class="fsrs-note">${uiText("This card has no FSRS data.")}</div>`; return; }

  const word = card.word_zh ? `「${card.word_zh}」` : '';
  const S = f.stability, D = f.difficulty, R = f.retrievability;
  let html = '';

  if (!f.enabled) html += `<div class="fsrs-note">${uiText("FSRS is not enabled for this deck (still using legacy SM-2).")}</div>`;

  html += `<div class="fsrs-section-label">Current parameters ${word} · ${f.state}</div>`;
  html += '<div class="fsrs-params">';
  html += _fsrsParam('Stability', S != null ? S.toFixed(2) + ' d' : '—', 'How many days memory lasts (decays to 90%)');
  html += _fsrsParam('Difficulty', D != null ? D.toFixed(2) + ' /10' : '—', '1–10, higher is harder; reverts toward the mean each time');
  html += _fsrsParam('Elapsed', f.elapsed_days + ' d', 'Days since the last review');
  html += _fsrsParam('Desired R', Math.round(f.desired_retention * 100) + '%', 'Target recall rate; determines all intervals');
  if (R != null) {
    html += `<div class="fsrs-param full"><span class="k">${uiText("Retrievability")}</span><span class="v">${(R * 100).toFixed(1)}%</span></div>`;
    html += `<div class="fsrs-param full" style="background:transparent;padding:0"><div class="fsrs-bar"><i style="width:${Math.round(R * 100)}%"></i></div></div>`;
  }
  html += '</div>';

  if (f.ratings && Object.keys(f.ratings).length) {
    html += `<div class="fsrs-section-label">${uiText("What each rating does")}</div>`;
    html += `<table class="fsrs-table"><thead><tr><th>${uiText("Rating")}</th><th>${uiText("New S")}</th><th>${uiText("New D")}</th><th>${uiText("Next interval")}</th></tr></thead><tbody>`;
    [1, 2, 3, 4].forEach(r => {
      const e = f.ratings[String(r)];
      if (!e) return;
      const note = r === 1 ? ` <span style="color:var(--muted);font-weight:400">${uiText("(enters relearning first)")}</span>` : '';
      html += `<tr class="r-row-${r}"><td class="rate-cell">${_RATING_NAMES[r]}</td><td>${e.stability}</td><td>${e.difficulty}</td><td class="ivl">${_fsrsFmtIvl(e.interval)}${note}</td></tr>`;
    });
    html += '</tbody></table>';
  } else {
    html += `<div class="fsrs-note">This card is still in the learning/relearning phase; button intervals are set by minute-level steps and it has not yet entered the FSRS memory model.</div>`;
  }

  html += `<details class="fsrs-formulas"><summary class="fsrs-section-label">${uiText("Formulas")}</summary><div class="fsrs-formula">
    <b>${uiText("1. Retrievability")}</b> R = (1 + 19/81 · t/S)<sup>−0.5</sup>, t=${f.elapsed_days}, S=${S != null ? S.toFixed(1) : '—'} → R=${R != null ? (R * 100).toFixed(1) + '%' : '—'}<br>
    <b>${uiText("2. Correct →")}</b> ${uiText("stability grows,")} <code>${uiText("the longer you wait (lower R) and the lower the difficulty, the bigger the boost")}</code>${uiText("; Hard is discounted, Easy gets a bonus.")}<br>
    <b>${uiText("3. Wrong (Again) →")}</b> ${uiText("stability drops gently (not halved), difficulty rises.")}<br>
    <b>${uiText("4. Next interval")}</b> = the number of days for R to decay to the target ${Math.round(f.desired_retention * 100)}% ≈ the new S.<br>
    <b>${uiText("5. Difficulty")}</b> reverts toward the mean every time → never gets permanently stuck (no ease hell).
  </div></details>`;
  html += `<div class="fsrs-note">${uiText("Intervals are forced monotonic: Again")} < Hard ≤ Good < Easy.</div>`;

  body.innerHTML = html;
}

document.addEventListener('keydown', async e => {
  const inInput = _isEditableFocusTarget(document.activeElement);

  if (e.key === 'Escape') {
    // #1943: with one dialog on top of another, close only the top one.
    if (typeof dialogCloseTopChild === 'function' && dialogCloseTopChild()) {
      e.preventDefault();
      return;
    }
    if (_fsrsInspectorOpen()) {
      e.preventDefault();
      closeFsrsInspector();
      return;
    }
    // Deck options had no Esc of its own (#1951).
    if (_isVisible('modal-overlay')) {
      e.preventDefault();
      closeModal();
      return;
    }
    // #1077: the word detail popup floats over whatever review card was
    // showing — Esc must close only the popup, not fall through to whatever
    // Escape does on the card underneath.
    const wdPopup = document.getElementById('wd-popup-overlay');
    if (wdPopup && wdPopup.style.display !== 'none') {
      e.preventDefault();
      closeWordDetailPopup();
      return;
    }
    // The header-search dictionary popup (#1055/#1321): Esc closes it wherever
    // focus is. When the search input itself has focus, onHeaderSearchKey
    // already handled this Esc (closing the suggestion panel first) — don't
    // also close the popup on the same keypress.
    if (document.body.classList.contains('dict-result-open') &&
        e.target !== _headerSearchInput()) {
      e.preventDefault();
      closeDictResultModal();
      return;
    }
    const kahnemanOverlay = document.getElementById('kahneman-examples-overlay');
    if (kahnemanOverlay && kahnemanOverlay.style.display !== 'none') {
      e.preventDefault();
      closeKahnemanExamples();
      return;
    }
    const storyOverlay = document.getElementById('story-modal-overlay');
    if (storyOverlay && storyOverlay.style.display !== 'none') {
      e.preventDefault();
      closeStoryModal();
      return;
    }
    const reasoningModal = document.getElementById('reasoning-modal');
    if (reasoningModal && reasoningModal.style.display !== 'none') {
      e.preventDefault();
      closeReasoning();
      return;
    }
    const logsOverlay = document.getElementById('logs-modal-overlay');
    if (logsOverlay && logsOverlay.style.display !== 'none') {
      e.preventDefault();
      closeLogsViewer();
      return;
    }
    // Esc closes the add-word modal (its input has focus, so this must come
    // before the blur branch below). Running jobs keep going server-side.
    const addWordModal = document.getElementById('add-word-modal');
    if (addWordModal && addWordModal.style.display !== 'none') {
      e.preventDefault();
      closeAddWordModal();
      return;
    }
    // Blur input fields in review view so space bar can flip the card
    if (inInput) {
      const reviewView = document.getElementById('view-review');
      if (reviewView && reviewView.style.display !== 'none') {
        document.activeElement.blur();
        return;
      }
    }
  }

  if (!inInput) {
    const storyOverlay = document.getElementById('story-modal-overlay');
    if (storyOverlay && storyOverlay.style.display !== 'none' && !e.metaKey && !e.ctrlKey && !e.altKey) {
      if (e.key === _key('story-play')) { e.preventDefault(); toggleFullStory(); return; }
      if (e.key === _key('story-prev')) { e.preventDefault(); storySkipPrev(); return; }
      if (e.key === _key('story-repeat')) { e.preventDefault(); storyRepeat(); return; }
      if (e.key === _key('story-next')) { e.preventDefault(); storySkipNext(); return; }
    }
  }

  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
    const editModal = document.getElementById('edit-modal');
    if (editModal && editModal.style.display !== 'none') {
      e.preventDefault();
      saveEditCard();
      return;
    }
  }

  if (e.key === _key('restart-server') && !e.ctrlKey && !e.metaKey) {
    if (!inInput) { e.preventDefault(); _restartServer(); }
    return;
  }

  // Stars/unstars the sentence on the current card (#692)
  if (e.key === _key('star-sentence') && !e.ctrlKey && !e.metaKey) {
    if (!inInput) { e.preventDefault(); toggleSentenceStar(); }
    return;
  }

  // Conjugation rating (Musterkarten): only while the row is visible
  if ((e.key === _key('conj-ok') || e.key === _key('conj-fail')) && !e.ctrlKey && !e.metaKey && !e.altKey) {
    const conjRow = document.getElementById('conj-rating-row');
    if (!inInput && conjRow && conjRow.style.display !== 'none') {
      e.preventDefault();
      setConjChoice(e.key === _key('conj-ok'));
      return;
    }
  }

  // Flags/unflags the sentence on the current card (#854, mirror of star-sentence)
  if (e.key === _key('flag-sentence') && !e.ctrlKey && !e.metaKey) {
    if (!inInput) { e.preventDefault(); toggleSentenceFlag(); }
    return;
  }

  // Cmd+K (Ctrl+K) focuses the header search box (#1055). Deliberately NOT
  // guarded by inInput like the shortcuts below: reaching the search box from
  // another text field is exactly when it is useful, and nothing else claims
  // this chord. No single-key binding — B and the optional keys from #927
  // already own the bare letters.
  if (e.code === 'KeyK' && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey) {
    const hsInput = _headerSearchInput();
    if (hsInput) { e.preventDefault(); setSearchComposerHidden(false); hsInput.focus(); hsInput.select(); }
    return;
  }

  // Cmd+B (Ctrl+B) folds the side menu (#1393) away. Not inside rich-text
  // editors, where ⌘B means bold.
  if (e.code === 'KeyB' && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey
      && !(e.target && e.target.isContentEditable)) {
    e.preventDefault();
    toggleSideMenuCollapsed();
    return;
  }

  // Cmd+A (Ctrl+A on Windows/Linux) opens (or closes) the add-word modal (#788).
  // Use e.code, not e.key: with Cmd held macOS may report a different e.key.
  // Inside inputs we let the browser's select-all through untouched.
  if (e.code === 'KeyA' && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey) {
    if (!inInput) { e.preventDefault(); toggleAddWordModal(); }
    return;
  }

  // Optional single-key binding for the same action (#927). Unbound by default,
  // so this branch is inert until the user assigns a key in Settings — ⌘A above
  // stays the always-available way in.
  if (_key('add-word') != null && e.key === _key('add-word') && !e.ctrlKey && !e.metaKey) {
    if (!inInput) { e.preventDefault(); toggleAddWordModal(); }
    return;
  }

  // Toggles the FSRS scheduler inspector
  if (e.key === _key('fsrs-inspector') && !e.ctrlKey && !e.metaKey) {
    if (!inInput) { e.preventDefault(); toggleFsrsInspector(); }
    return;
  }

  // Alt+L (Option+L) toggles the logs viewer. Use e.code, not e.key: on macOS
  // Option+L produces the character '¬', so e.key wouldn't be 'L'.
  // T44: server logs are admin-only (single user: always).
  if (e.code === 'KeyL' && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
    if (!inInput && _canSeeServerLogs()) {
      e.preventDefault();
      const overlay = document.getElementById('logs-modal-overlay');
      if (overlay && overlay.style.display !== 'none') closeLogsViewer();
      else openLogsViewer();
    }
    return;
  }

  // Option+Shift+D deletes the current review card (#1601). Fixed combo, next
  // to the rebindable D / 7 keys. e.code again: on macOS Option+Shift+D
  // produces 'Î', so e.key wouldn't be 'D'.
  if (e.code === 'KeyD' && e.altKey && e.shiftKey && !e.ctrlKey && !e.metaKey) {
    const _rv = document.getElementById('view-review');
    if (!inInput && _rv && _rv.style.display !== 'none' && !_hasOpenModal()) {
      e.preventDefault();
      reviewCardAction('delete');
    }
    return;
  }

  // Cmd+S (Ctrl+S) suspends the current review card (#1603), same as the
  // card menu's "Suspend". Only in review, so ⌘S elsewhere (e.g. the prompt
  // editor's save, which handles it on its own overlay) is untouched.
  if (e.code === 'KeyS' && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey) {
    const _rv = document.getElementById('view-review');
    if (!inInput && _rv && _rv.style.display !== 'none' && !_hasOpenModal()) {
      e.preventDefault();
      reviewCardAction('suspend');
      return;
    }
  }

  // Enter in word-detail → back to review (if opened from review)
  if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey && !e.altKey && !inInput && !_hasOpenModal()) {
    if (document.getElementById('view-word-detail')?.style.display !== 'none' && _prevView === 'review') {
      e.preventDefault();
      goBack();
      return;
    }
  }

  if (!inInput && !_hasOpenModal()) {
    const code = e.code;

    if ((e.metaKey || e.ctrlKey) && code === 'KeyI' && !e.altKey) {
      e.preventDefault();
      openImportModal();
      return;
    }

    // In the review view, let configured shortcut keys fall through to the
    // review handler below instead of firing global nav (Back/Browse/Add Card).
    // Only actions whose scope actually includes 'review' count here — home/
    // word-detail/story bindings must not block review's own shortcuts, and
    // the global-nav actions themselves are excluded (checking a key against
    // its own action would trivially always match).
    const _reviewActive = document.getElementById('view-review')?.style.display !== 'none';
    const _reviewBoundKeys = new Set(
      KEYMAP_ACTIONS
        .filter(a => a.scope !== 'global' && _scopeSet(a.scope).has('review'))
        .map(a => _keymap[a.id])
        .filter(k => k != null)
    );
    const _mappedInReview = _reviewActive && _reviewBoundKeys.has(e.key);
    if (!e.metaKey && !e.ctrlKey && !e.altKey && !_mappedInReview) {
      if (e.key === _key('nav-back')) {
        e.preventDefault();
        goBack();
        return;
      }
      if (e.key === _key('nav-browse')) {
        e.preventDefault();
        openBrowse();
        return;
      }
      if (e.key === _key('nav-add-card')) {
        e.preventDefault();
        openQuickAddCard();
        return;
      }
      // On the home (decks) view: home-listening → All deck Listening, home-creating → All deck Creating.
      const _decksActive = document.getElementById('view-decks')?.style.display !== 'none';
      if (_decksActive) {
        if (e.key === _key('home-listening')) {
          e.preventDefault();
          _startAllDeckCategory('listening');
          return;
        }
        if (e.key === _key('home-creating')) {
          e.preventDefault();
          _startAllDeckCategory('creating');
          return;
        }
      }
    }
  }

  if (!inInput && e.code === 'Space' && !e.ctrlKey && !e.metaKey && !e.altKey) {
    const reviewView = document.getElementById('view-review');
    if (reviewView && reviewView.style.display !== 'none') {
      const backVisible = document.getElementById('side-back')?.style.display === 'flex';
      if (!backVisible) { e.preventDefault(); revealAnswer(); return; }
    }
  }

  if (inInput || e.ctrlKey || e.metaKey || e.altKey) return;


  const _toggleAndScroll = (bodyId, containerId, block = 'nearest') => {
    toggleSection(bodyId);
    if (document.getElementById(bodyId)?.style.display !== 'none')
      document.getElementById(containerId)?.scrollIntoView({ behavior: 'smooth', block });
  };

  // The 'word analysis' key serves whichever renderer owns that panel slot for
  // the current entry: Word Analysis (zh) or Etymology (Romance) — #906.
  const _toggleAnalysisSlot = (prefix) => {
    const id = document.getElementById(prefix + 'word-analysis-section')?.innerHTML
      ? prefix + 'word-analysis-section'
      : prefix + 'etymology-section';
    _toggleAndScroll(id + '-body', id, 'end');
  };

  // Review shortcuts
  const reviewView = document.getElementById('view-review');
  if (reviewView && reviewView.style.display !== 'none') {
    const backVisible = document.getElementById('side-back')?.style.display === 'flex';
    // Note: 'restart-server' (default 'R') is handled by the top-level branch
    // above, which always intercepts and returns before this block runs —
    // branch order is unchanged from before #856, just now keymap-driven.
    if (e.key === _key('replay')) {
      e.preventDefault(); playSentence();
    } else if (e.key === _key('pinyin')) {
      e.preventDefault();
      if (!backVisible && _bankPinyinAvailable()) toggleBankPinyin();
      else togglePinyin();
    } else if (e.key === _key('translation')) {
      e.preventDefault();
      // Front side of a creating-mode card: toggle the front translation hint
      // instead of the back-side sentence-fr/sentence-de pair (#515).
      if (!backVisible && category === 'creating') toggleCreatingFrontTranslation();
      else toggleTranslation();
    } else if (e.key === _key('worddef')) {
      e.preventDefault(); toggleWordDef();
    } else if (e.key === _key('reveal')) {
      e.preventDefault(); if (!backVisible) revealAnswer();
    } else if (['1','2','3','4'].includes(e.key) && backVisible) {
      e.preventDefault();
      const btns = document.querySelectorAll('.r-btn');
      if (btns.length && !btns[0].disabled) rate(Number(e.key));
    } else if (e.key === _key('new-sentence') && !backVisible) {
      // New sentence: regenerate a fresh sentence and requeue this card (front only)
      // #1804: the button lives in the ⋯ menu now (hidden most of the time),
      // so no visibility check; this block already runs only in review.
      const nsBtn = document.getElementById('new-sentence-btn');
      if (nsBtn && !nsBtn.disabled) {
        e.preventDefault(); requeueNewSentence();
      }
    } else if (e.key === _key('undo')) {
      const undoBtn = document.getElementById('undo-btn');
      if (undoBtn && !undoBtn.disabled) { e.preventDefault(); undoReview(); }
    } else if (backVisible && e.key === _key('examples')) {
      e.preventDefault(); _toggleAndScroll('examples-section-body', 'examples-section');
    } else if (backVisible && e.key === _key('notes')) {
      e.preventDefault(); _toggleAndScroll('notes-section-body', 'notes-section');
    } else if (backVisible && e.key === _key('conjugation')) {
      e.preventDefault();
      // Chinese words have no conjugation section — nothing to toggle (#1356).
      if (document.getElementById('conjugation-section-body'))
        _toggleAndScroll('conjugation-section-body', 'conjugation-section');
    } else if (backVisible && e.key === _key('word-analysis')) {
      e.preventDefault(); _toggleAnalysisSlot('');
    } else if (e.key === _key('hint-minus')) {
      e.preventDefault(); _adjustListenHintSlider(-1);
    } else if (e.key === _key('hint-plus')) {
      e.preventDefault(); _adjustListenHintSlider(1);
    } else if (e.key === _key('rate-minus')) {
      e.preventDefault(); nudgeReviewTtsRate(-REVIEW_RATE_STEP);
    } else if (e.key === _key('rate-plus')) {
      e.preventDefault(); nudgeReviewTtsRate(REVIEW_RATE_STEP);
    } else if (e.key === _key('story-modal')) {
      e.preventDefault();
      const _storyOpen = document.getElementById('story-modal-overlay')?.style.display !== 'none';
      if (_storyOpen) closeStoryModal(); else openStoryModal();
    } else if (e.key === _key('suspend-reading')) {
      e.preventDefault(); _toggleSuspendCat('reading');
    } else if (e.key === _key('suspend-listening')) {
      e.preventDefault(); _toggleSuspendCat('listening');
    } else if (e.key === _key('suspend-creating')) {
      e.preventDefault(); _toggleSuspendCat('creating');
    } else if (e.key === _key('regen-all')) {
      e.preventDefault(); regenAllFieldsFromReview();
    } else if (e.key === _key('delete-card') || e.key === _key('delete-card-alt')) {
      e.preventDefault();
      reviewCardAction('delete');
    } else if (e.key === _key('leech')) {
      e.preventDefault();
      reviewCardAction('leech');
    } else if (e.key === _key('deck-options')) {
      e.preventDefault();
      if (deckId) openOptions(deckId, (card && card.category) || null);
    } else if (e.key === _key('reasoning')) {
      e.preventDefault();
      // Kahneman cards keep g for the reasoning popup; everything else uses g to
      // flip the news-flow display language (original DE ↔ Chinese, issue #452).
      // Knowledge mode's front-side lamp (#1197) counts too — g must work
      // before the flip there, not only on the back.
      const _lampVisible = document.getElementById('sentence-reasoning-btn')?.style.display !== 'none'
        && (document.getElementById('sentence-concept-row')?.style.display !== 'none'
            || document.getElementById('sentence-concept-row-front')?.style.display !== 'none');
      if (_lampVisible) {
        const _rOpen = document.getElementById('reasoning-modal')?.style.display !== 'none';
        if (_rOpen) closeReasoning(); else openReasoning();
      } else {
        toggleNewsflowLang();
      }
    }
    return;
  }

  // Word-detail shortcuts
  const wdView = document.getElementById('view-word-detail');
  if (wdView && wdView.style.display !== 'none') {
    if (e.key === _key('examples')) {
      e.preventDefault(); _toggleAndScroll('wd-examples-section-body', 'wd-examples-section');
    } else if (e.key === _key('notes')) {
      e.preventDefault(); _toggleAndScroll('wd-notes-section-body', 'wd-notes-section');
    } else if (e.key === _key('conjugation')) {
      e.preventDefault();
      if (document.getElementById('wd-conjugation-section-body'))
        _toggleAndScroll('wd-conjugation-section-body', 'wd-conjugation-section');
    } else if (e.key === _key('word-analysis')) {
      e.preventDefault(); _toggleAnalysisSlot('wd-');
    } else if (e.key === _key('regen-all')) {
      e.preventDefault(); if (_currentWordId) regenAllFields(_currentWordId);
    } else if (e.key === _key('relations')) {
      e.preventDefault(); _toggleAndScroll('wd-relations-body', 'wd-relations-section');
    }
  }
});

// ── Word-detail deck picker ───────────────────────────────────────────────────

let _wdPickerActiveInput = null;
let _wdPickerActiveIdx = -1;
let _wdDeckSuggestions = []; // [{path, id}]

function _wdBuildSuggestions() {
  const result = [];
  function walk(nodes, prefix) {
    for (const d of nodes) {
      if (d.virtual || d.category) { if (d.children) walk(d.children, prefix); continue; }
      const path = prefix ? `${prefix}::${d.name}` : d.name;
      result.push({ path, id: d.id });
      if (d.children) walk(d.children, path);
    }
  }
  walk(_browseDeckTree, '');
  return result;
}

function _wdRenderDropdown(suggestions, query) {
  const dd = document.getElementById('wd-deck-picker-dd');
  if (!dd) return;
  const isNew = !!query && !suggestions.some(s => s.path.toLowerCase() === query.toLowerCase());
  _wdPickerActiveIdx = -1;
  let html = suggestions.map((s, i) =>
    `<div class="deck-picker-option" data-idx="${i}" onclick="wdPickerSelect('${s.path.replace(/'/g, "\\'")}',${s.id})">${_deckPathHtml(s.path)}</div>`
  ).join('');
  if (!html && !isNew) html = `<div class="deck-picker-empty">${uiText("No existing decks")}</div>`;
  if (isNew && query) {
    html += `<div class="deck-picker-create" onclick="wdPickerSelect('${query.replace(/'/g, "\\'")}',null)">+ Create ${_deckPathHtml(query)}</div>`;
  }
  dd.innerHTML = html;
  _wdPositionDropdown();
  dd.style.display = '';
}

function _wdPositionDropdown() {
  const inp = _wdPickerActiveInput;
  const dd = document.getElementById('wd-deck-picker-dd');
  if (!inp || !dd) return;
  const r = inp.getBoundingClientRect();
  dd.style.width = r.width + 'px';
  dd.style.left = r.left + 'px';
  const ddH = Math.min(220, dd.scrollHeight || 220);
  if (r.bottom + ddH + 4 > window.innerHeight && r.top - ddH - 4 > 0) {
    dd.style.bottom = (window.innerHeight - r.top + 4) + 'px';
    dd.style.top = 'auto';
  } else {
    dd.style.top = (r.bottom + 4) + 'px';
    dd.style.bottom = 'auto';
  }
}

function wdPickerOpen(inp) {
  _wdPickerActiveInput = inp;
  _wdDeckSuggestions = _wdBuildSuggestions();
  const q = inp.value.trim();
  const filtered = _wdDeckSuggestions.filter(s => !q || s.path.toLowerCase().includes(q.toLowerCase()));
  _wdRenderDropdown(filtered, q);
}

function wdPickerFilter(inp) {
  _wdPickerActiveInput = inp;
  if (!_wdDeckSuggestions.length) _wdDeckSuggestions = _wdBuildSuggestions();
  const q = inp.value.trim();
  const filtered = _wdDeckSuggestions.filter(s => !q || s.path.toLowerCase().includes(q.toLowerCase()));
  _wdRenderDropdown(filtered, q);
}

function wdPickerSelect(path, id) {
  if (_wdPickerActiveInput) _wdPickerActiveInput.value = path;
  if (id !== null) _wdPickerActiveInput.dataset.deckId = id;
  else delete _wdPickerActiveInput.dataset.deckId;
  document.getElementById('wd-deck-picker-dd').style.display = 'none';
}

function wdPickerClose() {
  const dd = document.getElementById('wd-deck-picker-dd');
  if (dd) dd.style.display = 'none';
  _wdPickerActiveInput = null;
}

function wdPickerKey(e, inp) {
  const dd = document.getElementById('wd-deck-picker-dd');
  if (!dd || dd.style.display === 'none') {
    if (e.key === 'ArrowDown') { e.preventDefault(); wdPickerOpen(inp); }
    return;
  }
  const opts = dd.querySelectorAll('.deck-picker-option, .deck-picker-create');
  if (e.key === 'Escape') { dd.style.display = 'none'; return; }
  if (e.key === 'ArrowDown') { e.preventDefault(); _wdPickerActiveIdx = Math.min(_wdPickerActiveIdx + 1, opts.length - 1); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); _wdPickerActiveIdx = Math.max(_wdPickerActiveIdx - 1, -1); }
  else if (e.key === 'Enter' && _wdPickerActiveIdx >= 0) { e.preventDefault(); opts[_wdPickerActiveIdx].click(); return; }
  else { return; }
  opts.forEach((o, i) => o.classList.toggle('active', i === _wdPickerActiveIdx));
  if (_wdPickerActiveIdx >= 0) opts[_wdPickerActiveIdx].scrollIntoView({ block: 'nearest' });
}

async function _wdResolveDeck(path) {
  // Try to find existing deck by path match
  if (!_wdDeckSuggestions.length) _wdDeckSuggestions = _wdBuildSuggestions();
  const found = _wdDeckSuggestions.find(s => s.path.toLowerCase() === path.toLowerCase());
  if (found) return found.id;
  // Create new deck via API (supports :: hierarchy)
  const deck = await api('POST', `/api/decks?name=${encodeURIComponent(path)}`);
  // Refresh deck data so future operations work
  const deckTree = await api('GET', '/api/decks');
  _browseDecks = _flattenDecks(deckTree);
  const allRoot = deckTree.find(d => d.virtual && d.id !== 'unfinished');
  _browseDeckTree = allRoot ? (allRoot.children || []) : deckTree.filter(d => !d.virtual);
  _wdDeckSuggestions = _wdBuildSuggestions();
  return deck.id;
}

document.addEventListener('click', e => {
  const dd = document.getElementById('wd-deck-picker-dd');
  if (!dd || dd.style.display === 'none') return;
  if (_wdPickerActiveInput && !_wdPickerActiveInput.contains(e.target) && !dd.contains(e.target)) {
    dd.style.display = 'none';
  }
});

// ── Deck picker ───────────────────────────────────────────────────────────────

let _deckPickerActiveIdx = -1;
let _deckBPickerActiveIdx = -1;
let _deckBPath = null;

function _deckPathHtml(path) {
  return path.split('::').map(s => `<span>${s}</span>`).join('<span class="deck-picker-sep"> :: </span>');
}

function _renderDeckDropdown(suggestions, query) {
  const dd = document.getElementById('deck-picker-dropdown');
  if (!dd) return;
  const isNew = !!query && !suggestions.some(s => s.toLowerCase() === query.toLowerCase());
  document.getElementById('deck-picker-new-badge').style.display = (isNew && query) ? '' : 'none';
  _deckPickerActiveIdx = -1;

  let html = suggestions.map((s, i) =>
    `<div class="deck-picker-option" data-idx="${i}" onclick="deckPickerSelect('${s.replace(/'/g, "\\'")}')">${_deckPathHtml(s)}</div>`
  ).join('');

  if (!html && !isNew) html = `<div class="deck-picker-empty">${uiText("No existing decks")}</div>`;

  if (isNew && query) {
    html += `<div class="deck-picker-create" onclick="deckPickerSelect('${query.replace(/'/g, "\\'")}')">+ Create ${_deckPathHtml(query)}</div>`;
  }

  dd.innerHTML = html;
  const show = !!(suggestions.length || isNew || !query);
  dd.style.display = show ? 'block' : 'none';
  if (show) _positionDeckDropdown();
}

function _positionDeckDropdown() {
  const input = document.getElementById('import-deck-path');
  const dd = document.getElementById('deck-picker-dropdown');
  if (!input || !dd) return;
  const r = input.getBoundingClientRect();
  const ddH = Math.min(220, dd.scrollHeight);
  const spaceAbove = r.top;
  const spaceBelow = window.innerHeight - r.bottom;
  dd.style.width = r.width + 'px';
  dd.style.left = r.left + 'px';
  if (spaceAbove >= ddH + 8 || spaceAbove > spaceBelow) {
    dd.style.bottom = (window.innerHeight - r.top + 4) + 'px';
    dd.style.top = 'auto';
  } else {
    dd.style.top = (r.bottom + 4) + 'px';
    dd.style.bottom = 'auto';
  }
}

function deckPickerOpen() {
  const q = document.getElementById('import-deck-path').value.trim();
  const filtered = (window._deckSuggestions || []).filter(s => !q || s.toLowerCase().includes(q.toLowerCase()));
  _renderDeckDropdown(filtered, q);
}

function deckPickerFilter() {
  const q = document.getElementById('import-deck-path').value.trim();
  const filtered = (window._deckSuggestions || []).filter(s => !q || s.toLowerCase().includes(q.toLowerCase()));
  _renderDeckDropdown(filtered, q);
}

function deckPickerSelect(path) {
  document.getElementById('import-deck-path').value = path;
  document.getElementById('deck-picker-dropdown').style.display = 'none';
  const isNew = !(window._deckSuggestions || []).some(s => s.toLowerCase() === path.toLowerCase());
  document.getElementById('deck-picker-new-badge').style.display = (isNew && path) ? '' : 'none';
}

function deckPickerKey(e) {
  const dd = document.getElementById('deck-picker-dropdown');
  if (!dd) return;
  if (dd.style.display === 'none') {
    if (e.key === 'ArrowDown') { e.preventDefault(); deckPickerOpen(); }
    return;
  }
  const opts = dd.querySelectorAll('.deck-picker-option, .deck-picker-create');
  if (e.key === 'Escape') { dd.style.display = 'none'; return; }
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    _deckPickerActiveIdx = Math.min(_deckPickerActiveIdx + 1, opts.length - 1);
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    _deckPickerActiveIdx = Math.max(_deckPickerActiveIdx - 1, -1);
  } else if (e.key === 'Enter' && _deckPickerActiveIdx >= 0) {
    e.preventDefault();
    opts[_deckPickerActiveIdx].click();
    return;
  } else { return; }
  opts.forEach((o, i) => o.classList.toggle('active', i === _deckPickerActiveIdx));
  if (_deckPickerActiveIdx >= 0) opts[_deckPickerActiveIdx].scrollIntoView({ block: 'nearest' });
}

document.addEventListener('click', e => {
  const picker = document.getElementById('deck-picker');
  const dd = document.getElementById('deck-picker-dropdown');
  if (picker && dd && !picker.contains(e.target) && !dd.contains(e.target)) {
    dd.style.display = 'none';
  }
  const pickerB = document.getElementById('deck-b-picker');
  const ddB = document.getElementById('deck-b-picker-dropdown');
  if (pickerB && ddB && !pickerB.contains(e.target) && !ddB.contains(e.target)) {
    ddB.style.display = 'none';
  }
});

// ── Deck B picker ─────────────────────────────────────────────────────────────

function _renderDeckBDropdown(suggestions, query) {
  const dd = document.getElementById('deck-b-picker-dropdown');
  if (!dd) return;
  const isNew = !!query && !suggestions.some(s => s.toLowerCase() === query.toLowerCase());
  document.getElementById('deck-b-new-badge').style.display = (isNew && query) ? '' : 'none';
  _deckBPickerActiveIdx = -1;
  let html = suggestions.map((s, i) =>
    `<div class="deck-picker-option" data-idx="${i}" onclick="deckBPickerSelect('${s.replace(/'/g, "\\'")}')">${_deckPathHtml(s)}</div>`
  ).join('');
  if (!html && !isNew) html = `<div class="deck-picker-empty">${uiText("No existing decks")}</div>`;
  if (isNew && query) {
    html += `<div class="deck-picker-create" onclick="deckBPickerSelect('${query.replace(/'/g, "\\'")}')">+ Create ${_deckPathHtml(query)}</div>`;
  }
  dd.innerHTML = html;
  const show = !!(suggestions.length || isNew || !query);
  dd.style.display = show ? 'block' : 'none';
  if (show) _positionDeckBDropdown();
}

function _positionDeckBDropdown() {
  const input = document.getElementById('import-deck-b-path');
  const dd = document.getElementById('deck-b-picker-dropdown');
  if (!input || !dd) return;
  const r = input.getBoundingClientRect();
  const ddH = Math.min(220, dd.scrollHeight);
  const spaceAbove = r.top;
  const spaceBelow = window.innerHeight - r.bottom;
  dd.style.width = r.width + 'px';
  dd.style.left = r.left + 'px';
  if (spaceAbove >= ddH + 8 || spaceAbove > spaceBelow) {
    dd.style.bottom = (window.innerHeight - r.top + 4) + 'px';
    dd.style.top = 'auto';
  } else {
    dd.style.top = (r.bottom + 4) + 'px';
    dd.style.bottom = 'auto';
  }
}

function deckBPickerOpen() {
  const q = document.getElementById('import-deck-b-path').value.trim();
  const filtered = (window._deckSuggestions || []).filter(s => !q || s.toLowerCase().includes(q.toLowerCase()));
  _renderDeckBDropdown(filtered, q);
}

function deckBPickerFilter() {
  const q = document.getElementById('import-deck-b-path').value.trim();
  const filtered = (window._deckSuggestions || []).filter(s => !q || s.toLowerCase().includes(q.toLowerCase()));
  _renderDeckBDropdown(filtered, q);
}

function deckBPickerSelect(path) {
  document.getElementById('import-deck-b-path').value = path;
  document.getElementById('deck-b-picker-dropdown').style.display = 'none';
  const isNew = !(window._deckSuggestions || []).some(s => s.toLowerCase() === path.toLowerCase());
  document.getElementById('deck-b-new-badge').style.display = (isNew && path) ? '' : 'none';
  _deckBPath = path || null;
  _importRenderTable();
}

function deckBPickerKey(e) {
  const dd = document.getElementById('deck-b-picker-dropdown');
  if (!dd) return;
  if (dd.style.display === 'none') {
    if (e.key === 'ArrowDown') { e.preventDefault(); deckBPickerOpen(); }
    return;
  }
  const opts = dd.querySelectorAll('.deck-picker-option, .deck-picker-create');
  if (e.key === 'Escape') { dd.style.display = 'none'; return; }
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    _deckBPickerActiveIdx = Math.min(_deckBPickerActiveIdx + 1, opts.length - 1);
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    _deckBPickerActiveIdx = Math.max(_deckBPickerActiveIdx - 1, -1);
  } else if (e.key === 'Enter' && _deckBPickerActiveIdx >= 0) {
    e.preventDefault();
    opts[_deckBPickerActiveIdx].click();
    return;
  } else { return; }
  opts.forEach((o, i) => o.classList.toggle('active', i === _deckBPickerActiveIdx));
  if (_deckBPickerActiveIdx >= 0) opts[_deckBPickerActiveIdx].scrollIntoView({ block: 'nearest' });
}

function importApplyDeckB() {
  _deckBPath = document.getElementById('import-deck-b-path').value.trim() || null;
  _importRenderTable();
}

function importToggleDeckB(wordZh) {
  const cfg = _cardConfigs[wordZh] || {};
  const isB = cfg.deck_path === '__deckB__';
  _cardConfigs[wordZh] = { ...cfg, deck_path: isB ? null : '__deckB__' };
  _importRenderTable();
}

// ── UI Click Logger ───────────────────────────────────────────────────────────
const _UI_ACTION_MAP = {
  startReviewMixed:         '开始复习牌组',
  startReviewUnfinished:    '开始复习未完成卡片',
  openBrowse:               '打开浏览',
  openBrowseForDeck:        '浏览牌组卡片',
  openStats:                '打开统计',
  openCostModal:            '打开 API 费用',
  openImportModal:          '打开导入',
  openQuickAddCard:         '快速添加卡片',
  createDeck:               '新建牌组',
  openTrash:                '打开垃圾桶',
  toggleDeckAllSuspension:  '切换暂停所有卡片',
  toggleDeckMenu:           '打开牌组菜单',
  renameDeck:               '重命名牌组',
  deleteDeck:               '删除牌组',
  clearDeckCards:           '清空牌组卡片',
  openOptions:              '打开牌组选项',
  openCardDeckOptions:      '打开当前卡片所在牌组的选项',
  toggleDeck:               '折叠/展开牌组',
  openWordDetail:           '查看词语详情',
  openHanziDetail:          '查看汉字详情',
  onBrowseRowClick:         '点击浏览行',
  openAddToDeckModal:       '添加到牌组',
  setBrowseDeckFilter:      '筛选牌组',
  cardAction:               '卡片操作',
  toggleCardMenu:           '卡片菜单',
  openHanziRegenModal:      '汉字重新生成',
  openWordEditModal:        '编辑词语',
  openHanziEditModal:       '编辑汉字',
  toggleSection:            '折叠/展开区块',
  toggleReviewCat:          '切换复习类别',
  _moveCatOrder:            '调整类别顺序',
  confirmPromptModal:       '确认对话框',
  cancelPromptModal:        '取消对话框',
  closeDeckMenu:            '关闭牌组菜单',
};

document.addEventListener('click', function(e) {
  const el = e.target.closest('[onclick], button, a');
  if (!el) return;

  const onclickAttr = el.getAttribute('onclick') || '';
  const fnMatch = onclickAttr.match(/^(?:event\.stopPropagation\(\);)?(\w+)/);
  const fnName = fnMatch ? fnMatch[1] : '';

  // Never the element text (#1748, T71): on a word list or a card it is the
  // learner's own content. Function name, element id or tag only.
  const label = _UI_ACTION_MAP[fnName] || fnName || (el.id ? `#${el.id}` : '') || el.tagName;

  const extra = fnName && !_UI_ACTION_MAP[fnName] ? '' : fnName ? ` [${fnName}]` : '';
  const action = `${label}${extra}`;
  fetch('/api/log', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action }),
  }).catch(() => {});
}, true);

// ── Confetti (100% score) ─────────────────────────────────────────────────────
function triggerApplause() {
  const colors = ['#16a34a', '#2563eb', '#d97706', '#dc2626', '#0891b2', '#9333ea'];
  const count = 48;
  for (let i = 0; i < count; i++) {
    const el = document.createElement('div');
    el.className = 'confetti-piece';
    el.style.left = Math.random() * 100 + 'vw';
    el.style.backgroundColor = colors[Math.floor(Math.random() * colors.length)];
    el.style.animationDuration = (1.0 + Math.random() * 1.2) + 's';
    el.style.animationDelay = (Math.random() * 0.4) + 's';
    el.style.borderRadius = Math.random() > 0.5 ? '50%' : '2px';
    document.body.appendChild(el);
    el.addEventListener('animationend', () => el.remove());
  }
}

// ── Server restart (Shift+R, no button) ──────────────────────────────────────
async function _restartServer() {
  try { await fetch('/api/restart', { method: 'POST' }); } catch (_) {}
  const poll = async () => {
    try { const r = await fetch('/api/decks'); if (r.ok) { location.reload(); return; } } catch (_) {}
    setTimeout(poll, 400);
  };
  setTimeout(poll, 600);
}

// Zahlenfelder: iOS zeigt bei type="number" ohne inputmode teils die volle
// Buchstabentastatur, und der Browser lässt dort außer „e“ keine Buchstaben zu
// (Feld wirkt „eingefroren“). Beim Fokus die passende Zifferntastatur setzen.
document.addEventListener('focusin', (e) => {
  const el = e.target;
  if (!el || el.tagName !== 'INPUT' || el.type !== 'number' || el.inputMode) return;
  const step = el.getAttribute('step');
  el.inputMode = (step && step !== '1' && !/^\d+$/.test(step)) ? 'decimal' : 'numeric';
});
