
// ── Settings (customize review shortcuts) ────────────────────────────────────
let _capturingAction = null;
let _settingsMsg = '';
let _dayCutoffHour = 5;
let _settingsPage = null; // null = index; else 'appearance'|'review'|'stories'|'spanish'|'advanced'
let _settingsQuery = '';  // settings search box on the index page
let _settingsPages = {};  // last pages object built by renderSettings(), searched by settingsSearch()

// Extra search words per panel (by its <h2> text): German, English, Spanish,
// Chinese and paraphrases, so a panel is found without knowing its English name.
const SETTINGS_SEARCH_KEYWORDS = {
  'Home page': 'startseite start home hauptseite inicio portada pagina principal 首页 主页 vorschlage vorschlag empfehlungen sugerencias recomendaciones 推荐 建议 unfinished unvollstandig unfertig offen ubrig liegengeblieben tarjetas pendientes sin terminar 未完成 剩下 podcast 播客 早咖啡 entdecken',
  'Theme': 'design thema farbe farben dunkel hell nachtmodus darkmode aussehen dark light night tema modo oscuro claro color apariencia 主题 深色 浅色 夜间 暗色 外观 颜色',
  'Languages': 'sprachen sprache idiomas idioma lenguas 语言 中文 chinesisch spanisch franzosisch chinese spanish french espanol frances chino ausblenden deaktivieren abschalten ausschalten desactivar ocultar 关闭 隐藏',
  'Daily card target': 'tagesziel tagliches ziel karten pro tag neue karten anzahl menge auffullen nachfullen limit objetivo diario meta tarjetas por dia nuevas cantidad 每日 目标 每天 卡片 数量 新卡 补充 leech sternliste star list lista creating prozent porcentaje 比例',
  'Day boundary': 'tagesgrenze tageswechsel uhrzeit mitternacht neuer tag beginnt nachts limite del dia hora medianoche nuevo dia 日界 换日 几点 时间 凌晨 cutoff',
  'Stages': 'hinweis tipp hilfe stufen hsk cefr niveau horen listening schieberegler pista ayuda etapas niveles escuchar 提示 阶段 听力 滑块 slider a1 a2 b1 b2',
  'Section defaults': 'abschnitte aufklappen zuklappen offen geschlossen beispiele notizen konjugation etymologie secciones abrir cerrar ejemplos notas conjugacion 区块 展开 折叠 例句 变位 词源',
  'Again → new sentence': 'wiederholen nochmal falsch neuer satz neu generieren erneuern otra vez nueva frase regenerar 重新生成 新句子 再来 again ki kosten',
  'Morning pre-generation': 'morgens fruh vorab generieren automatisch geschichte story manana pregenerar automatico historia 早晨 早上 预生成 自动 故事',
  'Kontextsummary': 'kontext zusammenfassung briefing nachrichten resumen contexto noticias 上下文 总结 简报 新闻',
  'Irregular verb cards': 'unregelmassige verben konjugation verbformen gewichte zeitformen zeiten personen haufigkeit verbos irregulares conjugacion tiempos verbales pesos personas 不规则动词 变位 时态 权重 人称',
  'Ask AI prompt': 'ki fragen frage prompt chatgpt kunstliche intelligenz preguntar ia pregunta 问 ai 提问 提示词 人工智能',
  'Server logs': 'protokoll logs fehler debug fehlersuche registro errores depurar 日志 错误 调试',
};
function _settingsNorm(t) {
  return String(t || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/ß/g, 'ss');
}
// Matching panels of all settings pages, best first. Every word of the query
// must appear (in heading, text, labels or keywords); if no panel has them all,
// panels matching any word are shown, most matches first.
function _settingsSearchResults(q) {
  const words = _settingsNorm(q).split(/[\s,;]+/).filter(Boolean);
  if (!words.length) return [];
  const tmp = document.createElement('div');
  const hits = [];
  for (const [key, page] of Object.entries(_settingsPages)) {
    tmp.innerHTML = page.html;
    for (const panel of tmp.querySelectorAll('.keymap-panel')) {
      const head = panel.querySelector('.keymap-heading, summary');
      const title = head ? head.textContent.trim() : page.title;
      const hay = _settingsNorm([page.title, page.desc, panel.textContent,
        SETTINGS_SEARCH_KEYWORDS[title] || ''].join(' '));
      const n = words.filter(w => hay.includes(w)).length;
      if (n) hits.push({ key, page, html: panel.outerHTML, n, titleHit: _settingsNorm(title).includes(words[0]) });
    }
  }
  const all = hits.filter(h => h.n === words.length);
  const list = all.length ? all : hits;
  return list.sort((a, b) => (b.n - a.n) || (b.titleHit - a.titleHit));
}
function settingsSearch(q) {
  _settingsQuery = q;
  const box = document.getElementById('settings-search-results');
  const idx = document.querySelector('#view-settings-content .settings-index');
  if (!box) return;
  const query = q.trim();
  if (idx) idx.style.display = query ? 'none' : '';
  if (!query) { box.innerHTML = ''; return; }
  const res = _settingsSearchResults(query);
  box.innerHTML = res.length ? res.map(r => `
    <button class="settings-search-page" onclick="openSettingsPage('${r.key}')">${r.page.icon} ${r.page.title} ›</button>
    ${r.html}`).join('') : '<p class="keymap-hint">No setting found.</p>';
  if (box.querySelector('#pregen-config-body')) _loadPregenSettings();
}
function openSettingsPage(key) {
  _settingsPage = key;
  renderSettings();
  window.scrollTo(0, 0);
  const m = document.querySelector('main');
  if (m) m.scrollTop = 0;
}
function openSettings() {
  navPush('settings');
  _capturingAction = null; _settingsMsg = '';
  _settingsPage = null;
  _settingsQuery = '';
  showView('settings');
  renderSettings();
  _loadDayCutoffHour();
  _loadAgainRegenEnabled();
  _loadLangSettings();
  _loadDailyTarget();
  _loadEsSlotWeights();
  _loadTtsVoices();
  _loadEsConj();
  _loadEsTenseFocus();
  _loadSentencePrompt();
}

// ── Zeit des Tages: one Spanish tense per day (#1434) ───────────────────────
let _esTenseFocus = null;        // {settings, current, available} from /api/es/tense-focus
let _esTenseFocusError = '';
let _esTenseFocusBusy = false;

async function _loadEsTenseFocus() {
  try {
    _esTenseFocus = await api('GET', '/api/es/tense-focus');
    _esTenseFocusError = '';
  } catch (e) {
    _esTenseFocus = null;
    _esTenseFocusError = e.message;
  }
  renderSettings();
}

function _esTenseFocusHtml() {
  if (_esTenseFocusError) return `<div class="keymap-label">${_escHtml(_esTenseFocusError)}</div>`;
  if (!_esTenseFocus) return '<div class="keymap-label">Lädt…</div>';
  const { settings: s, current: cur, available } = _esTenseFocus;
  const dis = _esTenseFocusBusy ? 'disabled' : '';
  const today = cur
    ? `Heute: <b>${_escHtml(cur.label)}</b> (${Number(cur.index) + 1}/${Number(cur.count)}) · Wechsel am ${_escHtml(cur.next_change)}`
    : 'Aus';
  const boxes = available.map(t => `
    <label class="keymap-label" style="display:inline-flex;align-items:center;gap:6px;margin-right:12px">
      <input type="checkbox" ${s.tenses.includes(t.code) ? 'checked' : ''} ${dis}
             data-tense-code="${_escHtml(t.code)}" onchange="saveEsTenseFocusTenses()"
             style="width:18px;height:18px;cursor:pointer">${_escHtml(t.label)}
    </label>`).join('');
  return `
    <div class="keymap-row">
      <span class="keymap-label">Zeit des Tages aktiv</span>
      <label class="switch-wrap">
        <input type="checkbox" ${s.enabled ? 'checked' : ''} ${dis}
               onchange="saveEsTenseFocus({enabled: this.checked})" style="width:18px;height:18px;cursor:pointer">
      </label>
    </div>
    <div class="keymap-row">
      <span class="keymap-label">${today}</span>
      <span>
        <button class="keymap-reset-all" onclick="stepEsTenseFocus(-1)" ${dis}>← Zurück</button>
        <button class="keymap-reset-all" onclick="stepEsTenseFocus(1)" ${dis}>Weiter →</button>
      </span>
    </div>
    <div class="keymap-row">
      <span class="keymap-label" title="Personen so oft üben, wie sie im echten Spanisch vorkommen (Gewichte unter „Verb slot weights“). Aus = alle Personen gleich oft.">Personen nach Häufigkeit gewichten</span>
      <label class="switch-wrap">
        <input type="checkbox" ${s.weighted_persons !== false ? 'checked' : ''} ${dis}
               onchange="saveEsTenseFocus({weighted_persons: this.checked})" style="width:18px;height:18px;cursor:pointer">
      </label>
    </div>
    <div class="keymap-row">
      <span class="keymap-label">Tage pro Zeit</span>
      <input type="number" min="1" max="30" step="1" value="${_escHtml(String(s.days))}" style="width:80px" ${dis}
             onchange="saveEsTenseFocus({days: Number(this.value)})">
    </div>
    <div class="keymap-row" style="flex-wrap:wrap">${boxes}</div>
    ${_esVerbTensesHtml(s, available, dis)}`;
}

// Non-form-card verbs: own tense mix instead of today's tense (default off)
const ES_VERB_TENSES_DEFAULT = { ind_pret: 80, ind_impf: 20 };

function _esVerbTensesHtml(s, available, dis) {
  const mix = s.verb_tenses;
  const on = !!mix;
  const inputs = on ? available.map(t => `
    <label class="keymap-label" style="display:inline-flex;align-items:center;gap:6px;margin-right:12px">
      ${_escHtml(t.label)}
      <input type="number" min="0" max="1000" step="1" value="${_escHtml(String(mix[t.code] || 0))}" ${dis}
             data-verb-tense="${_escHtml(t.code)}" onchange="saveEsVerbTenses()" style="width:64px">
    </label>`).join('') : '';
  return `
    <div class="keymap-row">
      <span class="keymap-label" title="Formkarten folgen weiter der Zeit des Tages. Alle anderen Verben bekommen ihre Zeit nach diesen Gewichten (z. B. 80 Indefinido / 20 Imperfecto).">Andere Verben: eigene Zeiten statt Zeit des Tages</span>
      <label class="switch-wrap">
        <input type="checkbox" ${on ? 'checked' : ''} ${dis}
               onchange="saveEsTenseFocus({verb_tenses: this.checked ? ES_VERB_TENSES_DEFAULT : null})" style="width:18px;height:18px;cursor:pointer">
      </label>
    </div>
    ${on ? `<div class="keymap-row" style="flex-wrap:wrap">${inputs}</div>` : ''}`;
}

function saveEsVerbTenses() {
  const mix = {};
  document.querySelectorAll('input[data-verb-tense]').forEach(el => {
    const v = Number(el.value);
    if (v > 0) mix[el.dataset.verbTense] = v;
  });
  return saveEsTenseFocus({ verb_tenses: mix });
}

async function saveEsTenseFocus(partial) {
  if (_esTenseFocusBusy) return;
  _esTenseFocusBusy = true;
  try {
    _esTenseFocus = await api('PUT', '/api/es/tense-focus', partial);
  } catch (e) {
    showError('Zeit des Tages konnte nicht gespeichert werden: ' + e.message);
    try { _esTenseFocus = await api('GET', '/api/es/tense-focus'); } catch (_) { /* keep old */ }
  } finally {
    _esTenseFocusBusy = false;
    renderSettings();
  }
}

function saveEsTenseFocusTenses() {
  const tenses = [...document.querySelectorAll('input[data-tense-code]')]
    .filter(el => el.checked).map(el => el.dataset.tenseCode);
  return saveEsTenseFocus({ tenses });
}

async function stepEsTenseFocus(delta) {
  if (_esTenseFocusBusy) return;
  _esTenseFocusBusy = true;
  try {
    _esTenseFocus = await api('POST', '/api/es/tense-focus/step', { delta });
  } catch (e) {
    showError('Zeit konnte nicht gewechselt werden: ' + e.message);
  } finally {
    _esTenseFocusBusy = false;
    renderSettings();
  }
}

// ── Spanish conjugation pattern cards (Musterkarten, #1395) ─────────────────
let _esConjSettings = null;      // GET /api/es/conj-settings
let _esConjPatterns = null;      // GET /api/es/conj-patterns
let _esConjSettingsError = '';
let _esConjPatternsError = '';
let _esConjBusy = false;

async function _loadEsConj() {
  try {
    _esConjSettings = await api('GET', '/api/es/conj-settings');
    _esConjSettingsError = '';
  } catch (e) {
    _esConjSettings = null;
    _esConjSettingsError = e.message;
  }
  try {
    _esConjPatterns = await api('GET', '/api/es/conj-patterns');
    _esConjPatternsError = '';
  } catch (e) {
    _esConjPatterns = null;
    _esConjPatternsError = e.message;
  }
  renderSettings();
}

function _conjCellHtml(st) {
  if (!st) return '–';
  if (st.state === 'new') return '<span class="conj-st-new">neu</span>';
  const due = st.due_in_days != null && st.due_in_days <= 0;
  const main = due ? '<span class="conj-st-due">fällig</span>' : `in ${Number(st.due_in_days)} T`;
  const small = st.total ? ` <small>${Number(st.correct)}/${Number(st.total)} ✓${st.lapses > 0 ? ` · ${Number(st.lapses)} ✗` : ''}</small>` : '';
  return main + small;
}

function _esConjSettingsHtml() {
  if (_esConjSettingsError) return `<div class="keymap-label">${_escHtml(_esConjSettingsError)}</div>`;
  if (!_esConjSettings) return '<div class="keymap-label">Lädt…</div>';
  const s = _esConjSettings;
  const dis = _esConjBusy ? 'disabled' : '';
  return `
    <div class="keymap-row">
      <span class="keymap-label">Konjugation zusätzlich bewerten</span>
      <label class="switch-wrap">
        <input type="checkbox" ${s.enabled ? 'checked' : ''} ${dis}
               onchange="saveEsConjSettings({enabled: this.checked})" style="width:18px;height:18px;cursor:pointer">
      </label>
    </div>
    <div class="keymap-row">
      <span class="keymap-label">Zeitform auf der Vorderseite verschwommen</span>
      <label class="switch-wrap">
        <input type="checkbox" ${_tenseBlurEnabled() ? 'checked' : ''}
               onchange="setTenseBlur(this.checked)" style="width:18px;height:18px;cursor:pointer">
      </label>
    </div>
    <div class="keymap-label" style="margin:-4px 0 8px 0;opacity:.7">Im Etikett „Imperfecto · 3. Sg.“ ist die Zeit unscharf, bis du drauftippst; die Person bleibt lesbar. Nur auf diesem Gerät gespeichert.</div>
    <div class="keymap-row">
      <span class="keymap-label">Zeitform-Signalwörter</span>
      <label class="switch-wrap">
        <input type="checkbox" ${s.tense_cues ? 'checked' : ''} ${dis}
               onchange="saveEsConjSettings({tense_cues: this.checked})" style="width:18px;height:18px;cursor:pointer">
      </label>
    </div>
    <div class="keymap-label" style="margin:-4px 0 8px 0;opacity:.7">Sätze mit Verb-Slot bekommen Kontext, der die Zeit eindeutig macht (ayer, siempre, esta semana …), und die deutsche Übersetzung macht die KI statt Google, mit Signalwörtern (gestern / früher immer / heute schon …). Aus = nur Google.</div>
    <div class="keymap-row">
      <span class="keymap-label">Ziel-Behaltensrate</span>
      <input type="number" min="0.80" max="0.97" step="0.01" value="${_escHtml(String(s.desired_retention))}" style="width:80px" ${dis}
             onchange="saveEsConjSettings({desired_retention: Number(this.value)})">
    </div>
    <div class="keymap-row">
      <span class="keymap-label">Vorgezogene Verbkarten pro Tag</span>
      <input type="number" min="0" max="50" step="1" value="${_escHtml(String(s.pull_per_day))}" style="width:80px" ${dis}
             onchange="saveEsConjSettings({pull_per_day: Number(this.value)})">
    </div>
    <div class="keymap-label" style="margin:-4px 0 8px 0;opacity:.7">Ist ein Muster fällig, aber keine passende Verbkarte, wird eine schon gelernte Verbkarte auf heute vorgezogen. 0 = aus.</div>
    <div class="keymap-row">
      <span class="keymap-label">Creating bei unregelmäßigen Verben nicht begraben</span>
      <label class="switch-wrap">
        <input type="checkbox" ${s.irregular_creating_unburied ? 'checked' : ''} ${dis}
               onchange="saveEsConjSettings({irregular_creating_unburied: this.checked})" style="width:18px;height:18px;cursor:pointer">
      </label>
    </div>
    <div class="keymap-row">
      <span class="keymap-label">Normale Creating-Karte bei unregelmäßigen Verben zeigen</span>
      <label class="switch-wrap">
        <input type="checkbox" ${s.irregular_vocab_creating_visible ? 'checked' : ''} ${dis}
               onchange="saveEsConjSettings({irregular_vocab_creating_visible: this.checked})" style="width:18px;height:18px;cursor:pointer">
      </label>
    </div>
    <div class="keymap-label" style="margin:-4px 0 8px 0;opacity:.7">Aus: Die Formkarten ersetzen sie. Lesen und Hören bleiben. Gilt nur für Verben mit Formkarten.</div>`;
}

function _esConjPatternsHtml() {
  if (_esConjPatternsError) return `<div class="keymap-label">${_escHtml(_esConjPatternsError)}</div>`;
  if (!_esConjPatterns) return '<div class="keymap-label">Lädt…</div>';
  const pats = _esConjPatterns.patterns || [];
  if (!pats.length) return '<div class="keymap-label">Keine Muster.</div>';
  let rows = '';
  let lastTense = null;
  for (const p of pats) {
    if (p.tense !== lastTense) {
      lastTense = p.tense;
      rows += `<tr class="conj-pat-tense"><td colspan="3">${_escHtml(String(p.tense || ''))}</td></tr>`;
    }
    rows += `<tr>
      <td>${_escHtml(p.label)}</td>
      <td>${_conjCellHtml(p.recog)}</td>
      <td>${_conjCellHtml(p.prod)}</td>
    </tr>`;
  }
  return `<table class="conj-pat-table">
    <thead><tr><th>Muster</th><th>Erkennen</th><th>Bilden</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

async function saveEsConjSettings(partial) {
  if (_esConjBusy) return;
  _esConjBusy = true;
  try {
    _esConjSettings = await api('PUT', '/api/es/conj-settings', partial);
  } catch (e) {
    showError('Konjugations-Einstellung konnte nicht gespeichert werden: ' + e.message);
    try { _esConjSettings = await api('GET', '/api/es/conj-settings'); } catch (_) { /* keep old */ }
  } finally {
    _esConjBusy = false;
    renderSettings();
  }
}

// ── TTS-Stimmen je Sprache ──────────────────────────────────────────────────
let _ttsVoices = null;
let _ttsVoicesFailed = false;

async function _loadTtsVoices() {
  try {
    _ttsVoices = await api('GET', '/api/tts-voices');
    _ttsVoicesFailed = false;
  } catch (e) {
    _ttsVoices = null;
    _ttsVoicesFailed = true;
  }
  renderSettings();
}

function _ttsVoiceHtml(lang) {
  if (_ttsVoicesFailed) return '<div class="keymap-label">Could not load</div>';
  if (!_ttsVoices) return '<div class="keymap-label">Loading…</div>';
  const cfg = _ttsVoices.langs[lang];
  if (!cfg) return '';
  const opts = cfg.options.map(o =>
    `<option value="${_escHtml(o.voice)}"${o.voice === cfg.current ? ' selected' : ''}>${_escHtml(o.label)}${o.voice === cfg.default ? ' (Standard)' : ''}</option>`).join('');
  return `<div class="keymap-row">
      <span class="keymap-label">Stimme</span>
      <select onchange="setTtsVoice('${lang}', this.value)">${opts}</select>
    </div>`;
}

// Stimme direkt im Story-Setup wählen: speichert dieselbe Einstellung wie
// Einstellungen → Voices, also gilt die zuletzt gewählte auch beim nächsten Mal.
async function _renderSetupVoice() {
  const box = document.getElementById('setup-voice-section');
  if (!box) return;
  if (!_ttsVoices) {
    try { _ttsVoices = await api('GET', '/api/tts-voices'); } catch (_) { box.innerHTML = ''; return; }
  }
  const lang = setupLang();
  const langs = lang === 'multi' ? Object.keys(_ttsVoices.langs) : [lang];
  const names = { zh: 'Chinesisch', es: 'Spanisch' };
  box.innerHTML = langs.filter(l => _ttsVoices.langs[l]).map(l => {
    const cfg = _ttsVoices.langs[l];
    const opts = cfg.options.map(o =>
      `<option value="${_escHtml(o.voice)}"${o.voice === cfg.current ? ' selected' : ''}>${_escHtml(o.label)}</option>`).join('');
    return `<label class="edit-label">Stimme${langs.length > 1 ? ' ' + names[l] : ''}
      <select class="edit-input" onchange="setTtsVoice('${l}', this.value)">${opts}</select></label>`;
  }).join('');
}

async function setTtsVoice(lang, voice) {
  try {
    _ttsVoices = await api('PUT', '/api/tts-voices', { lang, voice });
  } catch (e) {
    showError('Voice could not be saved: ' + e.message);
  }
  renderSettings();
}

// ── Spanish verb slot weights (issue #1306) ─────────────────────────────────
let _esSlotWeights = null;      // GET /api/es/verb-slot-weights; null = not loaded
let _esSlotWeightsFailed = false;
let _esSlotWeightsBusy = false;
let _esSlotDraft = null;        // typed-but-unsaved values, survives re-renders

async function _loadEsSlotWeights() {
  try {
    _esSlotWeights = await api('GET', '/api/es/verb-slot-weights');
    _esSlotWeightsFailed = false;
    _esSlotDraft = null;
  } catch (e) {
    _esSlotWeights = null;
    _esSlotWeightsFailed = true;
  }
  renderSettings();
}

function _esSlotWeightsHtml() {
  if (_esSlotWeightsFailed) return '<div class="keymap-label">Could not load</div>';
  if (!_esSlotWeights) return '<div class="keymap-label">Loading…</div>';
  const group = (part, title) => {
    const rows = Object.keys(_esSlotWeights.labels[part]).map(code => {
      const v = _esSlotDraft?.[part]?.[code] ?? _esSlotWeights.weights[part][code];
      return `<div class="keymap-row">
        <span class="keymap-label">${_escHtml(_esSlotWeights.labels[part][code])}</span>
        <input type="number" min="0" step="any" value="${_escHtml(String(v))}" style="width:80px"
          data-slot-part="${part}" data-slot-code="${_escHtml(code)}"
          oninput="_esSlotWeightInput(this)" ${_esSlotWeightsBusy ? 'disabled' : ''}>
      </div>`;
    }).join('');
    return `<div class="keymap-label"><b>${title}</b></div>${rows}`;
  };
  return `${group('tenses', 'Tenses')}${group('persons', 'Persons')}
    <div class="keymap-row">
      <button class="keymap-reset-all" onclick="saveEsSlotWeights()" ${_esSlotWeightsBusy ? 'disabled' : ''}>Save</button>
      <button class="keymap-reset-all" onclick="resetEsSlotWeights()" ${_esSlotWeightsBusy ? 'disabled' : ''}>Reset to defaults</button>
    </div>`;
}

function _esSlotWeightInput(el) {
  if (!_esSlotDraft) _esSlotDraft = { tenses: {}, persons: {} };
  _esSlotDraft[el.dataset.slotPart][el.dataset.slotCode] = el.value;
}

async function saveEsSlotWeights() {
  if (!_esSlotWeights || _esSlotWeightsBusy) return;
  const body = { tenses: {}, persons: {} };
  document.querySelectorAll('input[data-slot-part]').forEach(el => {
    const raw = el.value.trim();
    body[el.dataset.slotPart][el.dataset.slotCode] = raw === '' ? NaN : Number(raw);
  });
  for (const part of ['tenses', 'persons']) {
    for (const [code, v] of Object.entries(body[part])) {
      if (!Number.isFinite(v)) {
        showError(`Weight for ${_esSlotWeights.labels[part][code]} must be a number`);
        return;
      }
    }
  }
  _esSlotWeightsBusy = true;
  renderSettings();
  try {
    _esSlotWeights = await api('PUT', '/api/es/verb-slot-weights', body);
    _esSlotDraft = null;
  } catch (e) {
    showError('Verb slot weights could not be saved: ' + e.message);
  } finally {
    _esSlotWeightsBusy = false;
    renderSettings();
  }
}

async function resetEsSlotWeights() {
  if (!_esSlotWeights || _esSlotWeightsBusy) return;
  _esSlotWeightsBusy = true;
  renderSettings();
  try {
    _esSlotWeights = await api('DELETE', '/api/es/verb-slot-weights');
    _esSlotDraft = null;
  } catch (e) {
    showError('Verb slot weights could not be reset: ' + e.message);
  } finally {
    _esSlotWeightsBusy = false;
    renderSettings();
  }
}

// ── Ask-AI prompt template (issue #1362) ────────────────────────────────────
let _sentencePrompt = null;       // GET /api/sentence-question/prompt; null = not loaded
let _sentencePromptFailed = false;
let _sentencePromptBusy = false;
let _sentencePromptDraft = null;  // typed-but-unsaved template, survives re-renders
let _sentenceTest = { sentence: 'Ayer fui al cine con mi hermana.', lang: 'es', question: '',
                      answer: '', error: false, busy: false };

async function _loadSentencePrompt() {
  try {
    _sentencePrompt = await api('GET', '/api/sentence-question/prompt');
    _sentencePromptFailed = false;
    _sentencePromptDraft = null;
  } catch (e) {
    _sentencePrompt = null;
    _sentencePromptFailed = true;
  }
  renderSettings();
}

function _sentencePromptHtml() {
  if (_sentencePromptFailed) return '<div class="keymap-label">Could not load</div>';
  if (!_sentencePrompt) return '<div class="keymap-label">Loading…</div>';
  const text = _sentencePromptDraft ?? _sentencePrompt.template;
  const busy = _sentencePromptBusy ? 'disabled' : '';
  const t = _sentenceTest;
  const langOpts = [['zh', 'Chinesisch (zh)'], ['es', 'Spanisch (es)'], ['fr', 'Französisch (fr)']]
    .map(([v, l]) => `<option value="${v}" ${t.lang === v ? 'selected' : ''}>${l}</option>`).join('');
  return `
    <p class="keymap-hint">Template for the first message of the chat (the ？ button on a card back). Your question is appended after a blank line. Variables: ${
      _sentencePrompt.variables.map(v => `<code>${_escHtml(v)}</code>`).join(', ')}.
      ${_sentencePrompt.is_custom ? '<b>Custom template active.</b>' : 'Using the default.'}</p>
    <textarea class="sentence-prompt-textarea" rows="8" oninput="_sentencePromptInput(this)" ${busy}>${_escHtml(text)}</textarea>
    <div class="keymap-row">
      <button class="keymap-reset-all" onclick="saveSentencePrompt()" ${busy}>Save</button>
      <button class="keymap-reset-all" onclick="resetSentencePrompt()" ${busy}>Reset to default</button>
    </div>
    <h3 class="keymap-heading">Test</h3>
    <p class="keymap-hint">Uses the text above as it is now (unsaved is fine).</p>
    <div class="keymap-row">
      <input type="text" class="sentence-test-input" placeholder="Sample sentence" value="${_escHtml(t.sentence)}"
             oninput="_sentenceTest.sentence = this.value">
      <select onchange="_sentenceTest.lang = this.value">${langOpts}</select>
    </div>
    <div class="keymap-row">
      <input type="text" class="sentence-test-input" placeholder="Question" value="${_escHtml(t.question)}"
             oninput="_sentenceTest.question = this.value"
             onkeydown="if (event.key === 'Enter') runSentencePromptTest()">
      <button class="keymap-reset-all" onclick="runSentencePromptTest()" ${t.busy ? 'disabled' : ''}>Test</button>
    </div>
    <div class="sentence-test-answer ${t.error ? 'sq-error' : ''}" id="sentence-test-answer">${t.busy ? '…' : (t.error ? _escHtml(t.answer) : renderMarkdown(t.answer))}</div>`;
}

function _sentencePromptInput(el) {
  _sentencePromptDraft = el.value;
}

async function saveSentencePrompt() {
  if (!_sentencePrompt || _sentencePromptBusy) return;
  const text = _sentencePromptDraft ?? _sentencePrompt.template;
  if (!text.trim()) { showError('Template must not be empty (use Reset to default)'); return; }
  _sentencePromptBusy = true;
  renderSettings();
  try {
    _sentencePrompt = await api('PUT', '/api/sentence-question/prompt', { template: text });
    _sentencePromptDraft = null;
  } catch (e) {
    showError('Prompt could not be saved: ' + e.message);
  } finally {
    _sentencePromptBusy = false;
    renderSettings();
  }
}

async function resetSentencePrompt() {
  if (!_sentencePrompt || _sentencePromptBusy) return;
  if (!await showConfirm('Reset the Ask-AI prompt to the default?', 'Reset')) return;
  _sentencePromptBusy = true;
  renderSettings();
  try {
    _sentencePrompt = await api('DELETE', '/api/sentence-question/prompt');
    _sentencePromptDraft = null;
  } catch (e) {
    showError('Prompt could not be reset: ' + e.message);
  } finally {
    _sentencePromptBusy = false;
    renderSettings();
  }
}

async function runSentencePromptTest() {
  const t = _sentenceTest;
  if (!_sentencePrompt || t.busy) return;
  if (!t.sentence.trim() || !t.question.trim()) {
    showError('Sample sentence and question are required');
    return;
  }
  t.busy = true; t.error = false; t.answer = '';
  renderSettings();
  try {
    const res = await fetch('/api/sentence-question', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        sentence_zh: t.sentence, question: t.question, lang: t.lang,
        template: _sentencePromptDraft ?? _sentencePrompt.template,
      }),
    });
    if (res.status === 401) { location.href = '/login'; return; }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || res.statusText);
    t.answer = data.answer;
  } catch (e) {
    t.error = true;
    t.answer = 'Failed: ' + e.message;
  } finally {
    t.busy = false;
    renderSettings();
  }
}

// ── Daily card target (issue #1281) ─────────────────────────────────────────
const _DAILY_TARGET_LANGS = { zh: 'Chinese', es: 'Spanish' };
let _dailyTargets = { zh: null, es: null };
let _dailyTargetFailed = { zh: false, es: false };
let _dailyTargetSaving = { zh: false, es: false };

async function _loadDailyTarget() {
  await Promise.all(Object.keys(_DAILY_TARGET_LANGS).map(async lang => {
    try {
      _dailyTargets[lang] = await api('GET', `/api/daily-target?lang=${lang}`);
      _dailyTargetFailed[lang] = false;
    } catch (e) {
      _dailyTargets[lang] = null;
      _dailyTargetFailed[lang] = true;
    }
  }));
  renderSettings();
}

function _dailyTargetRowHtml(lang) {
  const state = _dailyTargets[lang];
  const disabled = !state || _dailyTargetSaving[lang];
  return `<div class="keymap-row">
    <span class="keymap-label">Fill up to
      <input type="number" min="1" max="500" step="1" value="${state ? state.target : 50}" ${disabled ? 'disabled' : ''}
        onchange="setDailyTargetCount('${lang}', this.value)" style="width:4.5em">
      ${_DAILY_TARGET_LANGS[lang]} cards per day, Creating
      <input type="number" min="0" max="100" step="1" placeholder="any"
        value="${state && state.creating_pct != null ? state.creating_pct : ''}" ${disabled ? 'disabled' : ''}
        onchange="setDailyTargetCreatingPct('${lang}', this.value)" style="width:4em">%</span>
    <label class="switch-wrap">
      <input type="checkbox" ${state?.enabled ? 'checked' : ''} ${disabled ? 'disabled' : ''}
        onchange="setDailyTargetEnabled('${lang}', this.checked)" style="width:18px;height:18px;cursor:pointer">
      <span>${_dailyTargetFailed[lang] ? 'Could not load' : !state ? 'Loading…' : state.enabled ? 'On' : 'Off'}</span>
    </label>
  </div>`;
}

function _dailyTargetHtml() {
  return Object.keys(_DAILY_TARGET_LANGS).map(_dailyTargetRowHtml).join('');
}

async function setDailyTargetCount(lang, raw) {
  const target = Number(raw);
  if (!Number.isInteger(target) || target < 1 || target > 500) {
    showError('Daily target must be a whole number from 1 to 500');
    renderSettings();
    return;
  }
  await _saveDailyTarget(lang, { target });
}

// Share of filled cards that go to Creating (#1390); empty = no balancing.
async function setDailyTargetCreatingPct(lang, raw) {
  const text = String(raw).trim();
  const pct = text === '' ? null : Number(text);
  if (pct !== null && (!Number.isInteger(pct) || pct < 0 || pct > 100)) {
    showError('Creating share must be a whole number from 0 to 100, or empty');
    renderSettings();
    return;
  }
  await _saveDailyTarget(lang, { creating_pct: pct });
}

async function setDailyTargetEnabled(lang, enabled) {
  await _saveDailyTarget(lang, { enabled });
}

async function _saveDailyTarget(lang, fields) {
  if (!_dailyTargets[lang] || _dailyTargetSaving[lang]) return;
  const previous = _dailyTargets[lang];
  _dailyTargetSaving[lang] = true;
  renderSettings();
  try {
    _dailyTargets[lang] = await api('PUT', '/api/daily-target', { ...fields, lang });
  } catch (e) {
    _dailyTargets[lang] = previous;
    showError('Daily target could not be saved: ' + e.message);
  } finally {
    _dailyTargetSaving[lang] = false;
    renderSettings();
  }
}

// ── Spanish irregular verb form cards (issue #1296) ─────────────────────────
async function createEsIrregularFormCards() {
  const btn = document.getElementById('es-irregular-btn');
  const msg = document.getElementById('es-irregular-msg');
  if (!btn || !msg) return;
  btn.disabled = true;
  msg.textContent = 'Creating…';
  try {
    const r = await api('POST', '/api/es/irregular-form-cards');
    let text = `Created ${r.created.length}, skipped ${r.skipped.length}`;
    if (r.errors && r.errors.length) text += `, ${r.errors.length} errors: ${r.errors.join('; ')}`;
    msg.textContent = text;
  } catch (e) {
    msg.textContent = '';
    showError('Could not create the cards: ' + e.message);
  } finally {
    btn.disabled = false;
  }
}

// ── Languages on/off (issue #1252) ──────────────────────────────────────────
let _langSettings = null;       // GET /api/lang-settings; null = not loaded (or failed)
let _langSettingsFailed = false;

async function _loadLangSettings() {
  try {
    _langSettings = await api('GET', '/api/lang-settings');
    _langSettingsFailed = false;
  } catch (e) {
    _langSettings = null;
    _langSettingsFailed = true;
  }
  renderSettings();
}

function _langSettingsRowsHtml() {
  if (!_langSettings) return `<div class="keymap-hint">${_langSettingsFailed ? 'Could not load' : 'Loading…'}</div>`;
  return _langSettings.langs.map(l => {
    const label = _LANG_TAB_LABELS[l.code] || l.code;
    const isZh = l.code === 'zh';
    const note = l.in_use ? '' : ' <span class="keymap-hint">(no decks yet)</span>';
    return `<div class="keymap-row">
        <span class="keymap-label">${_escHtml(label)}${note}</span>
        <label class="switch-wrap">
          <input type="checkbox" ${l.enabled ? 'checked' : ''} ${isZh ? 'disabled' : ''}
                 onchange="setLangEnabled('${l.code}', this.checked)" style="width:18px;height:18px;cursor:pointer">
          <span>${l.enabled ? 'On' : 'Off'}</span>
        </label>
      </div>`;
  }).join('');
}

async function setLangEnabled(code, enabled) {
  try {
    _langSettings = await api('PUT', '/api/lang-settings', { lang: code, enabled });
  } catch (e) {
    showError('Could not save: ' + e.message);
    renderSettings();
    return;
  }
  renderSettings();
  loadDecks({ keepView: true });
}

// ── Again → new sentence switch (issue #714) ────────────────────────────────
// Server-side setting, not localStorage: the regeneration runs on the server, so
// a browser-local preference would have the phone doing the opposite.
let _againRegenEnabled = true;

async function _loadAgainRegenEnabled() {
  try {
    const res = await api('GET', '/api/again-regen-enabled');
    _againRegenEnabled = res?.enabled !== false;
    renderSettings();
  } catch (e) { /* keep default (on) */ }
}

async function setAgainRegenEnabled(enabled) {
  const prev = _againRegenEnabled;
  _againRegenEnabled = enabled;
  try {
    const res = await api('PUT', '/api/again-regen-enabled', { enabled });
    _againRegenEnabled = res?.enabled !== false && enabled;
  } catch (e) {
    _againRegenEnabled = prev;
    showError('Could not save: ' + e.message);
  }
  renderSettings();
}

async function _loadDayCutoffHour() {
  try {
    const res = await api('GET', '/api/day-cutoff-hour');
    if (res && Number.isInteger(res.hour)) {
      _dayCutoffHour = res.hour;
      renderSettings();
    }
  } catch (e) { /* keep default */ }
}

async function saveDayCutoffHour() {
  const input = document.getElementById('day-cutoff-hour-input');
  const msg = document.getElementById('day-cutoff-msg');
  if (!input) return;
  const hour = parseInt(input.value, 10);
  if (!Number.isInteger(hour) || hour < 0 || hour > 23) {
    if (msg) msg.textContent = 'Enter 0–23';
    return;
  }
  try {
    const res = await api('PUT', '/api/day-cutoff-hour', { hour });
    _dayCutoffHour = res.hour;
    if (msg) msg.textContent = 'Saved ✓';
  } catch (e) {
    if (msg) msg.textContent = 'Failed: ' + e.message;
  }
}
function _keymapRowHtml(a) {
  const capturing = _capturingAction === a.id;
  const keyTxt = capturing ? 'Press a key…' : _keyLabel(_keymap[a.id]);
  const isDefault = _keymap[a.id] === KEYMAP_DEFAULTS[a.id];
  const isUnbound = _keymap[a.id] == null;
  return `<div class="keymap-row">
      <span class="keymap-label">${a.label}</span>
      <button class="keymap-key${capturing ? ' capturing' : ''}${isUnbound ? ' unbound' : ''}" onclick="startKeyCapture('${a.id}')">${keyTxt}</button>
      <button class="keymap-clear" onclick="clearKeymapAction('${a.id}')" ${isUnbound ? 'disabled' : ''} title="Remove shortcut">✕</button>
      <button class="keymap-reset" onclick="resetKeymapAction('${a.id}')" ${isDefault ? 'disabled' : ''} title="Reset to default">↺</button>
    </div>`;
}
function renderSettings() {
  const groups = KEYMAP_SCOPE_GROUPS.map(g => {
    const actions = KEYMAP_ACTIONS.filter(a => a.scope === g.scope);
    if (!actions.length) return '';
    return `<div class="keymap-group">
      <h3 class="keymap-subheading">${g.name}</h3>
      ${actions.map(_keymapRowHtml).join('')}
    </div>`;
  }).join('');
  const msg = _settingsMsg ? `<div class="keymap-msg">${_settingsMsg}</div>` : '';
  const nfZh = _newsflowLang === 'zh';
  const themeChoice = window.getThemeChoice ? window.getThemeChoice() : 'system';
  const pages = {};
  // Shortcuts get their own top-level page (#1395): no detour via Review,
  // no collapsed <details> — every shortcut is visible and editable at once.
  pages.shortcuts = { title: 'Shortcuts', icon: '⌨️', desc: 'All keyboard shortcuts', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Keyboard shortcuts</h2>
      <p class="keymap-hint">Click a key, then press the new key — Shift is allowed (e.g. Shift+F), Ctrl/Cmd/Alt combos are not. Press Backspace or ✕ to remove a shortcut. Rating keys 1–4 and Esc are fixed, as are ⌥⇧D (delete card) and ⌘S (suspend card) during review.</p>
      ${msg}
      ${groups}
      <button class="keymap-reset-all" onclick="resetKeymapAll()">Reset all to defaults</button>
    </div>` };
  pages.appearance = { title: 'Appearance', icon: '🎨', desc: 'Theme, languages', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Home page</h2>
      <p class="keymap-hint">Daily suggestions: today's 声动早咖啡 episode and knowledge-base picks at the top of the home page. Unfinished Cards: the virtual deck with every card left over from earlier days. Both off by default. Saved in this browser only.</p>
      <div class="keymap-row">
        <span class="keymap-label">Daily suggestions</span>
        <label class="switch-wrap"><input type="checkbox" ${homeDiscoveryEnabled() ? 'checked' : ''}
          onchange="setHomeDiscoveryEnabled(this.checked)" style="width:18px;height:18px;cursor:pointer"></label>
      </div>
      <div class="keymap-row">
        <span class="keymap-label">Unfinished Cards deck</span>
        <label class="switch-wrap"><input type="checkbox" ${homeUnfinishedEnabled() ? 'checked' : ''}
          onchange="setHomeUnfinishedEnabled(this.checked)" style="width:18px;height:18px;cursor:pointer"></label>
      </div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Theme</h2>
      <p class="keymap-hint">System follows your device's light/dark setting. Saved in this browser only.</p>
      <div class="keymap-row">
        <span class="keymap-label">Color theme</span>
        <select class="opt-input" id="theme-select" aria-label="Color theme" onchange="setThemeChoice(this.value)">
          ${[['system', 'System'], ['light', 'Light'], ['dark', 'Dark']].map(([v, l]) =>
            `<option value="${v}" ${v === themeChoice ? 'selected' : ''}>${l}</option>`).join('')}
        </select>
      </div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Languages</h2>
      <p class="keymap-hint">A language that is switched off does not appear in the language tab bar and its cards stay out of the current review. Words and progress are kept — switch it back on any time. Chinese cannot be switched off.</p>
      ${_langSettingsRowsHtml()}
    </div>` };
  pages.review = { title: 'Review', icon: '🃏', desc: 'Daily target, day boundary, hint stages', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Daily card target</h2>
      <p class="keymap-hint">When fewer different cards of a language than the daily target (you set the number, 1–500) are scheduled for the day, add new cards alternately from Leeches and the Star List, most common words first. Set per language: Chinese is on by default, Spanish is off by default (Spanish is ranked by lemma frequency). Creating % splits the filled cards between Creating and the other categories (Spanish default 50, Chinese default empty = no split); changing it also swaps today's untouched filled cards. Leech cards restart as new. Repeat answers on the same card count once. Turning this off stops future additions; cards already added stay scheduled.</p>
      ${_dailyTargetHtml()}
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Day boundary</h2>
      <p class="keymap-hint">Hour a new day starts. Cards due the next day stay out of the stack until this time, so late-night reviews still count as the previous day. Default 5.</p>
      <div class="keymap-row">
        <span class="keymap-label">New day starts at</span>
        <input class="opt-input" id="day-cutoff-hour-input" type="number" min="0" max="23"
               value="${_dayCutoffHour}" style="width:64px">
        <span class="keymap-label">:00</span>
        <button class="keymap-reset-all" onclick="saveDayCutoffHour()">Save</button>
        <span id="day-cutoff-msg" class="keymap-label"></span>
      </div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Stages</h2>
      <p class="keymap-hint">Stops of the <b>Hint</b> slider on listening cards: tick the ones you want and set their order. Shows the stages of the current language tab: HSK N (Chinese) or A1–B2 (Spanish) hides that level and below.</p>
      <div id="hint-stage-options">${_hintStageOptionsHtml()}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Section defaults</h2>
      <p class="keymap-hint">Initial state when a card or word page opens. Saved in this browser.</p>
      ${(() => { const cur = _loadSectionDefaults(); return SECTION_SETTING_LABELS.map(([k, l]) => `
      <div class="keymap-row">
        <span class="keymap-label">${l}</span>
        <select class="opt-input" aria-label="${l} initial state" onchange="_saveSectionDefault('${k}', this.value)">
          ${[['open', 'Open'], ['peek', 'Peek'], ['closed', 'Closed']].map(([v, vl]) =>
            `<option value="${v}" ${v === cur[k] ? 'selected' : ''}>${vl}</option>`).join('')}
        </select>
      </div>`).join(''); })()}
      <div class="keymap-row">
        <span class="keymap-label">Peek on phone</span>
        <input type="checkbox" aria-label="Peek on phone" ${(() => { try { return localStorage.getItem('sectionPeekMobile') === '1' ? 'checked' : ''; } catch (e) { return ''; } })()} onchange="_setSectionPeekMobile(this.checked)">
      </div>
      <button class="keymap-reset-all" onclick="resetSectionDefaults()">Reset</button>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Again → new sentence</h2>
      <p class="keymap-hint">Rating a card <b>Again</b> regenerates its sentence in the background, so it looks different when the card comes back. <b>Off</b> = the card keeps its original sentence (and costs no AI call) — better when the sentence was fine and only the recall failed. The <b>New sentence</b> button (${_keyLabel(_key('new-sentence'))}) always regenerates, switch or not.</p>
      <div class="keymap-row">
        <span class="keymap-label">Regenerate after Again</span>
        <label class="switch-wrap">
          <input type="checkbox" id="again-regen-switch" ${_againRegenEnabled ? 'checked' : ''}
                 onchange="setAgainRegenEnabled(this.checked)" style="width:18px;height:18px;cursor:pointer">
          <span>${_againRegenEnabled ? 'On' : 'Off'}</span>
        </label>
      </div>
    </div>` };
  pages.stories = { title: 'Stories', icon: '📖', desc: 'Morning pre-generation, Kontextsummary', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Morning pre-generation</h2>
      <p class="keymap-hint">Story type generated automatically each morning, per category. Independent of the style you pick when regenerating during the day. <b>Off</b> = repeat whatever you last generated manually.</p>
      <div id="pregen-config-body">Loading…</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Kontextsummary</h2>
      <p class="keymap-hint">Language of the context and source titles on Kontextsummary cards. Publisher names stay as-is. Toggle during review with <b>g</b>.</p>
      <div class="keymap-row">
        <span class="keymap-label">Context &amp; titles in Chinese</span>
        <label class="switch-wrap">
          <input type="checkbox" id="newsflow-lang-switch" ${nfZh ? 'checked' : ''}
                 onchange="setNewsflowLangFromSwitch(this.checked)" style="width:18px;height:18px;cursor:pointer">
          <span id="newsflow-lang-value">${nfZh ? '中文' : 'Original (DE)'}</span>
        </label>
      </div>
    </div>` };
  pages.voices = { title: 'Voices', icon: '🔊', desc: 'Stimme für Chinesisch und Spanisch', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Chinesisch</h2>
      ${_ttsVoiceHtml('zh')}
      <h2 class="keymap-heading">Spanisch</h2>
      ${_ttsVoiceHtml('es')}
      <p class="keymap-hint">Gilt für neu erzeugtes Audio; schon erzeugte Audios behalten ihre Stimme.</p>
    </div>` };
  pages.spanish = { title: 'Spanish', icon: '🇪🇸', desc: 'Irregular verb cards, verb slot weights', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Stimme</h2>
      ${_ttsVoiceHtml('es')}
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Zeit des Tages</h2>
      <p class="keymap-hint">Pro Tag genau eine Zeit; darin laufen die Personen in fester Reihenfolge (yo, tú, él, nosotros, vosotros, ellos).</p>
      ${_esTenseFocusHtml()}
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Konjugations-Musterkarten</h2>
      <p class="keymap-hint">Bei Verben mit Konjugations-Slot bewertest du nach dem Aufdecken zusätzlich die Konjugation (✓/✗, Tasten u/i). Geplant werden Muster, nicht Verben: Ein falsches Muster kommt in ein paar Tagen mit einem anderen Verb wieder. Erkennen (Reading + Listening) und Bilden (Creating) werden getrennt geplant – Listening beeinflusst Creating nicht.</p>
      ${_esConjSettingsHtml()}
      <h3 class="keymap-subheading">Tasten</h3>
      ${KEYMAP_ACTIONS.filter(a => a.id === 'conj-ok' || a.id === 'conj-fail').map(_keymapRowHtml).join('')}
      ${_esConjPatternsHtml()}
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Irregular verb cards</h2>
      <p class="keymap-hint">One card per irregular verb × tense, ~60 cards, no AI cost; they land in Español ★ List — promote them from Browse.</p>
      <div class="keymap-row">
        <button class="keymap-reset-all" id="es-irregular-btn" onclick="createEsIrregularFormCards()">Create irregular verb cards (★ List)</button>
        <span id="es-irregular-msg" class="keymap-label"></span>
      </div>
      <h3 class="keymap-heading">Verb slot weights</h3>
      <p class="keymap-hint">Higher = appears more often. 0 = never. Defaults from subtitle corpus frequencies. Gewichte bestimmen auch, in welcher Reihenfolge neue Muster eingeführt werden (höheres Gewicht zuerst).</p>
      ${_esSlotWeightsHtml()}
    </div>` };
  pages.askai = { title: 'Ask AI', icon: '💬', desc: 'Prompt for questions about review sentences', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Ask AI prompt</h2>
      ${_sentencePromptHtml()}
    </div>` };
  pages.ai = { title: 'AI', icon: '🤖', desc: 'GPT via API or Codex subscription', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">GPT models</h2>
      <p class="keymap-hint">Where GPT models (gpt-6-luna …) run. <b>API</b> = OpenAI API, paid per token (default). <b>Codex subscription</b> = your ChatGPT/Codex plan on the server, no API cost; uses the same model, never the expensive Codex default. If the subscription call fails, it falls back to the API. DeepSeek, GLM, Qwen and Claude are not affected.</p>
      <div id="ai-backend-body">Loading…</div>
    </div>` };
  pages.advanced = { title: 'Advanced', icon: '🛠', desc: 'Server logs', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Server logs</h2>
      <p class="keymap-hint">View the last lines of the server log (helpful for debugging story generation, TTS, etc). Shortcut: Option+L (Alt+L).</p>
      <button class="keymap-reset-all" onclick="openLogsViewer()">Open logs</button>
    </div>` };
  _settingsPages = pages;
  const page = pages[_settingsPage];
  const root = document.getElementById('view-settings-content');
  if (!page) {
    const hadFocus = document.activeElement && document.activeElement.id === 'settings-search';
    root.innerHTML = `<input type="search" id="settings-search" class="opt-input settings-search"
        placeholder="Search settings – any language (e.g. Startseite, idioma, 主题)"
        aria-label="Search settings" value="${_escHtml(_settingsQuery)}" oninput="settingsSearch(this.value)">
    <div id="settings-search-results"></div>
    <div class="settings-index">${Object.entries(pages).map(([key, p]) => `
      <button class="settings-index-row" onclick="openSettingsPage('${key}')">
        <span class="settings-index-icon">${p.icon}</span>
        <span class="settings-index-text"><span class="settings-index-title">${p.title}</span><span class="settings-index-desc">${p.desc}</span></span>
        <span class="settings-index-chevron">›</span>
      </button>`).join('')}
    </div>`;
    if (_settingsQuery.trim()) settingsSearch(_settingsQuery);
    if (hadFocus) {
      const inp = document.getElementById('settings-search');
      inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length);
    }
    return;
  }
  root.innerHTML = `
    <div class="settings-page-head">
      <button class="settings-back" onclick="openSettingsPage(null)">‹ Settings</button>
      <h2 class="settings-page-title">${page.title}</h2>
    </div>
    ${page.html}`;
  if (_settingsPage === 'stories') _loadPregenSettings();
  if (_settingsPage === 'ai') _loadAiBackend();
}

// ── GPT backend: API or Codex subscription (#1582) ──────────────────────────
// #1586: with the subscription backend, gpt-* options must not show API prices.
let _gptBackend = 'api';
function _applyGptBackendLabels(root) {
  (root || document).querySelectorAll('option').forEach(opt => {
    if (!String(opt.value).startsWith('gpt-')) return;
    if (!opt.dataset.apiLabel) opt.dataset.apiLabel = opt.textContent;
    if (_gptBackend === 'subscription') {
      opt.textContent = opt.dataset.apiLabel.split(' — ')[0] + ' — Codex subscription';
    } else {
      opt.textContent = opt.dataset.apiLabel;
    }
  });
}
// Dynamically rendered dropdowns: relabel right before they open.
['focusin', 'mousedown'].forEach(ev => document.addEventListener(ev, e => {
  const sel = e.target && e.target.closest ? e.target.closest('select') : null;
  if (sel) _applyGptBackendLabels(sel);
}, true));
// Startup: fetch the current backend once (fire-and-forget).
api('GET', '/api/ai-backend').then(d => {
  _gptBackend = (d && d.gpt_backend) || 'api';
  _applyGptBackendLabels();
}).catch(e => console.warn('ai-backend load failed', e));

function _renderAiBackend(data, errMsg) {
  _gptBackend = data.gpt_backend || 'api';
  _applyGptBackendLabels();
  const el = document.getElementById('ai-backend-body');
  if (!el) return;
  const codex = data.codex || {};
  let status;
  if (!codex.installed) status = 'Codex CLI not installed on the server';
  else if (codex.logged_in) status = '✓ Codex logged in';
  else status = '✗ Codex not logged in — subscription calls will fall back to the API'
    + (codex.detail ? ' (' + _escHtml(codex.detail) + ')' : '');
  const opts = [['api', 'API (pay per token)'], ['subscription', 'Codex subscription']]
    .map(([v, l]) => `<option value="${v}" ${data.gpt_backend === v ? 'selected' : ''}>${l}</option>`).join('');
  el.innerHTML = `
    <div class="keymap-row"><span>GPT via</span>
      <select class="opt-input" id="ai-backend-select" onchange="saveAiBackend(this.value)">${opts}</select></div>
    <div class="keymap-row"><span id="ai-backend-status">${status}</span></div>
    <div class="keymap-row"><span id="ai-backend-error"></span></div>`;
  if (errMsg) document.getElementById('ai-backend-error').textContent = errMsg;
}

async function _loadAiBackend() {
  try {
    _renderAiBackend(await api('GET', '/api/ai-backend'));
  } catch (e) {
    const el = document.getElementById('ai-backend-body');
    if (el) el.textContent = 'Failed to load: ' + e.message;
  }
}

async function saveAiBackend(v) {
  try {
    _renderAiBackend(await api('PUT', '/api/ai-backend', { gpt_backend: v }));
  } catch (e) {
    const err = document.getElementById('ai-backend-error');
    if (err) err.textContent = 'Failed to save: ' + e.message;
  }
}

// ── Morning pre-generation config (issue #473) ──────────────────────────────
const PREGEN_MODE_OPTIONS = [
  ['', 'Off (repeat last manual)'],
  ['story', 'Story'],
  ['kahneman', 'Kahneman'],
];
let _pregenDecks = [];
let _pregenEntries = [];
let _pregenDeckId = null;
let _pregenEnabled = true;

async function _loadPregenSettings() {
  try {
    const [cfg, decks] = await Promise.all([
      api('GET', '/api/pregen-config'),
      api('GET', '/api/decks'),
    ]);
    _pregenEntries = cfg.entries || [];
    _pregenEnabled = cfg.enabled !== false;
    _pregenDecks = [];
    const walk = (nodes, depth) => (nodes || []).forEach(d => {
      _pregenDecks.push({ id: d.id, name: '  '.repeat(depth) + d.name });
      walk(d.children, depth + 1);
    });
    walk(decks, 0);
    if (_pregenDeckId == null || !_pregenDecks.some(d => d.id === _pregenDeckId)) {
      _pregenDeckId = _pregenEntries[0]?.deck_id ?? _pregenDecks[0]?.id ?? null;
    }
    _renderPregenPanel();
  } catch (e) {
    const el = document.getElementById('pregen-config-body');
    if (el) el.textContent = 'Failed to load: ' + e.message;
  }
}

function _pregenSelectDeck(id) {
  _pregenDeckId = parseInt(id);
  _renderPregenPanel();
}

function _renderPregenPanel() {
  const el = document.getElementById('pregen-config-body');
  if (!el) return;
  const deckOpts = _pregenDecks.map(d =>
    `<option value="${d.id}" ${d.id === _pregenDeckId ? 'selected' : ''}>${d.name}</option>`).join('');
  const rows = ['listening', 'creating', 'reading'].map(cat => {
    const e = _pregenEntries.find(x => x.deck_id === _pregenDeckId && x.category === cat);
    const modeOpts = PREGEN_MODE_OPTIONS.map(([v, label]) =>
      `<option value="${v}" ${(e?.mode || '') === v ? 'selected' : ''}>${label}</option>`).join('');
    return `<div class="keymap-row">
      <span class="keymap-label">${cat[0].toUpperCase() + cat.slice(1)}</span>
      <select class="opt-input" id="pregen-mode-${cat}" style="flex:1">${modeOpts}</select>
      <span style="font-size:12px;color:var(--muted);white-space:nowrap" title="Max HSK level for background vocabulary in the generated story">HSK&nbsp;≤</span>
      <input class="opt-input" id="pregen-hsk-${cat}" type="number" min="1" max="6"
             value="${e?.max_hsk ?? 3}" title="Max HSK level for background vocabulary in the generated story" style="width:56px">
    </div>`;
  }).join('');
  const dimmed = _pregenEnabled ? '' : 'opacity:0.4;pointer-events:none';
  el.innerHTML = `
    <div class="keymap-row">
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer">
        <input type="checkbox" id="pregen-enabled-switch" ${_pregenEnabled ? 'checked' : ''}
               onchange="setPregenEnabled(this.checked)" style="width:18px;height:18px;cursor:pointer">
        <span class="keymap-label">Enable morning pre-generation</span>
      </label>
    </div>
    ${_pregenEnabled ? '' :
      '<p class="keymap-hint" style="margin:2px 0 8px">Off — the server generates nothing in the morning; open a category during the day to generate on demand.</p>'}
    <div style="${dimmed}">
      <div class="keymap-row">
        <span class="keymap-label">Deck</span>
        <select class="opt-input" id="pregen-deck-select" style="flex:1" onchange="_pregenSelectDeck(this.value)">${deckOpts}</select>
      </div>
      ${rows}
      <div class="keymap-row">
        <button class="keymap-reset-all" onclick="savePregenConfig()">Save morning settings</button>
        <span id="pregen-save-msg" class="keymap-label"></span>
      </div>
    </div>`;
}

async function setPregenEnabled(enabled) {
  try {
    const res = await api('PUT', '/api/pregen-enabled', { enabled });
    _pregenEnabled = res?.enabled !== false && enabled;
  } catch (e) {
    _pregenEnabled = !enabled; // revert optimistic state on failure
  }
  _renderPregenPanel();
}

async function savePregenConfig() {
  const entries = [];
  for (const cat of ['listening', 'creating', 'reading']) {
    const mode = document.getElementById(`pregen-mode-${cat}`)?.value;
    if (!mode) continue; // Off → no row for this category
    const hsk = parseInt(document.getElementById(`pregen-hsk-${cat}`)?.value) || 3;
    entries.push({ category: cat, mode, max_hsk: hsk });
  }
  const msg = document.getElementById('pregen-save-msg');
  try {
    const res = await api('PUT', '/api/pregen-config', { deck_id: _pregenDeckId, entries });
    if (res?.ok) {
      _pregenEntries = res.entries || [];
      if (msg) msg.textContent = '✓ Saved';
    } else if (msg) {
      msg.textContent = 'Error: ' + (res?.reason || 'save failed');
    }
  } catch (e) {
    if (msg) msg.textContent = 'Error: ' + e.message;
  }
}
