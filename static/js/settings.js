
// ── Settings (customize review shortcuts) ────────────────────────────────────
let _capturingAction = null;
let _settingsMsg = '';
let _dayCutoffHour = 5;
let _settingsPage = null; // null = index; else 'review'|'cards'|'languages'|'lang-zh'|'lang-es'|'lang-fr'|'stories'|'appearance'|'shortcuts'|'advanced'|'account'|'people'|'usage'|'aiaccess'
let _settingsQuery = '';  // settings search box on the index page
let _settingsPages = {};  // last pages object built by renderSettings(), searched by settingsSearch()

// ── Scope tags (T44): what a setting changes ────────────────────────────────
// Scope of each panel = where its save function writes:
//   device    localStorage of this browser
//   account   server, the signed-in account's own database
//   language  server, one value per language (the route or payload carries `lang`)
//   deck      deck presets (deck options dialog, not a settings page)
// Mapping used:
//   Review      Day boundary = account; Again → new sentence = account; Playback speed on cards = device
//   Cards       Section defaults = device
//   Languages   One sub-page per language (lang-zh/lang-es/lang-fr, #1761):
//               Language on/off = account; Voice, Daily card target, Card priority
//               per word = language; Hint stages = device (listenHintStages);
//               Spanish/French: Tense of the day, Conjugation pattern cards,
//               Irregular verb cards, Verb slot weights = language
//   Stories     Morning pre-generation, Ask AI prompt = account
//   AI access   GPT models, Codex subscription, API keys = account (owner only)
//   Appearance  Interface language = account; Theme = device; Home page = device
//   Shortcuts   Keyboard shortcuts = device
//   Account     all sections = account
//   Advanced    Server logs: server-wide, no tag
// The account is the normal case, so only the exception (this device only) is
// marked; the other kinds are known but render nothing.
const _SCOPE_TAGS = {
  device: 'This device',
  account: '',
  language: '',
  deck: '',
};
function _scopeTag(kind) {
  if (!Object.prototype.hasOwnProperty.call(_SCOPE_TAGS, kind)) throw new Error(`Unknown settings scope: ${kind}`);
  const label = _SCOPE_TAGS[kind];
  return label ? `<span class="scope-tag scope-${kind}">${_settingsText(label)}</span>` : '';
}

// Loading placeholder shaped like n settings rows (also used by usage.js and ai_access.js).
function _settingsSkeleton(n = 1) {
  const row = '<div class="keymap-row sk-row"><span class="sk-line sk-w40"></span><span class="sk-line sk-control"></span></div>';
  return `<div aria-busy="true" role="status" aria-label="${_settingsText("Loading")}">${row.repeat(n)}</div>`;
}

// Role-based visibility (T44). The server enforces it (route_policy.py); this
// only hides what would answer 403. No account = single-user mode = everything.
function _isOwnerAccount() {
  const a = window.BBM_ACCOUNT;
  return !a || !!a.is_owner;
}
function _canSeeGptModels() { return _isOwnerAccount(); }
function _canSeeServerLogs() {
  const a = window.BBM_ACCOUNT;
  return !a || !!a.is_admin;
}

// #1776：卡片上的语速按钮是可选项。所有者（单用户模式也算）默认显示，
// 其他成员默认隐藏，在 Settings → Review 打开。只存本设备。
function _reviewSpeedControlEnabled() {
  try {
    const v = localStorage.getItem('reviewSpeedControl');
    if (v === '1') return true;
    if (v === '0') return false;
  } catch (e) { /* localStorage 不可用 → 走默认值 */ }
  return !window.BBM_ACCOUNT || !!window.BBM_ACCOUNT.is_owner;
}

function setReviewSpeedControl(on) {
  try { localStorage.setItem('reviewSpeedControl', on ? '1' : '0'); }
  catch (e) { showError(_settingsText('Could not save setting:') + ' ' + e.message); }
  _setReviewRateVisible(_reviewAudioAvailable);
}

function _settingsText(source) {
  return typeof uiText === 'function' ? uiText(source) : source;
}

// The interface follows the account, even when the learner changes decks.
let _uiLanguage = 'de';
function uiLanguage() { return _uiLanguage; }

async function initUiLanguage() {
  try {
    const { language } = await api('GET', '/api/ui-language');
    _uiLanguage = language === 'en' ? 'en' : 'de';
  } catch (e) {
    console.warn('Could not load interface language', e);
  }
  document.documentElement.lang = uiLanguage();
}

async function changeUiLanguage(select) {
  if (select.value === uiLanguage()) return;
  select.disabled = true;
  try {
    await api('PUT', '/api/ui-language', { language: select.value });
  } catch (e) {
    select.value = uiLanguage();
    select.disabled = false;
    showError((uiLanguage() === 'de' ? 'Sprache konnte nicht gespeichert werden. ' :
      'Could not save interface language. ') + e.message);
    return;
  }
  window.location.reload();
}

// Extra search words per panel (by its <h2> text): German, English, Spanish,
// Chinese and paraphrases, so a panel is found without knowing its English name.
const SETTINGS_SEARCH_KEYWORDS = {
  'Home page': 'startseite start home hauptseite inicio portada pagina principal 首页 主页 unfinished unvollstandig unfertig offen ubrig liegengeblieben tarjetas pendientes sin terminar 未完成 剩下 all auswahl merken remember choice recordar eleccion 记住 选择 新故事 现有句子',
  'Interface language': 'sprache app-sprache appsprache oberflache benutzeroberflache menüsprache deutsch englisch german',
  'Theme': 'design thema farbe farben dunkel hell nachtmodus darkmode aussehen dark light night tema modo oscuro claro color apariencia 主题 深色 浅色 夜间 暗色 外观 颜色',
  'Language': 'sprachen sprache idiomas idioma lenguas 语言 中文 chinesisch spanisch franzosisch chinese spanish french espanol frances chino ausblenden deaktivieren abschalten ausschalten desactivar ocultar 关闭 隐藏',
  'Daily card target': 'tagesziel tagliches ziel karten pro tag neue karten anzahl menge auffullen nachfullen limit objetivo diario meta tarjetas por dia nuevas cantidad 每日 目标 每天 卡片 数量 新卡 补充 leech sternliste star list lista creating prozent porcentaje 比例',
  'Day boundary': 'tagesgrenze tageswechsel uhrzeit mitternacht neuer tag beginnt nachts limite del dia hora medianoche nuevo dia 日界 换日 几点 时间 凌晨 cutoff',
  'Notification': 'benachrichtigung erinnerung mitteilung karten fallig notificacion aviso 通知 提醒 reminder',
  'Playback speed': 'geschwindigkeit tempo langsam schnell audio vorlesen anhoren velocidad lento rapido 语速 速度 播放 speed rate on cards',
  'Voice': 'stimme stimmen sprachausgabe vorlesen voz voces 语音 声音 朗读 tts',
  'Tense of the day': 'zeit des tages zeitform tiempo del dia tiempo verbal 时态 今日',
  'Conjugation pattern cards': 'konjugation muster musterkarten conjugacion patrones 变位 模式',
  'Verb slot weights': 'gewichte pesos 权重 personen tiempos',
  'GPT models': 'gpt codex abo api openai suscripcion 订阅 模型',
  'Codex subscription': 'codex chatgpt abo abonnement anmelden anmeldung einloggen code zugang suscripcion iniciar sesion acceso 订阅 登录 验证码 授权',
  'API keys': 'api key schlussel zugang openai deepseek zhipu qwen anthropic claude ersetzen claves clave acceso reemplazar 密钥 接口 更换',
  'Hint stages': 'hinweis tipp hilfe stufen hsk cefr niveau horen listening schieberegler pista ayuda etapas niveles escuchar 提示 阶段 听力 滑块 slider a1 a2 b1 b2',
  'Sections when a card opens': 'abschnitte aufklappen zuklappen offen geschlossen beispiele notizen konjugation etymologie secciones abrir cerrar ejemplos notas conjugacion 区块 展开 折叠 例句 变位 词源 section defaults',
  'New sentence after Again': 'wiederholen nochmal falsch neuer satz neu generieren erneuern otra vez nueva frase regenerar 重新生成 新句子 再来 again ki kosten regenerate',
  'Morning pre-generation': 'morgens fruh vorab generieren automatisch geschichte story manana pregenerar automatico historia 早晨 早上 预生成 自动 故事',
  'Irregular verb cards': 'unregelmassige verben konjugation verbformen gewichte zeitformen zeiten personen haufigkeit verbos irregulares conjugacion tiempos verbales pesos personas 不规则动词 变位 时态 权重 人称',
  'Ask AI prompt': 'ki fragen frage prompt chatgpt kunstliche intelligenz preguntar ia pregunta 问 ai 提问 提示词 人工智能',
  'Server logs': 'protokoll logs fehler debug fehlersuche registro errores depurar 日志 错误 调试',
  'Subscription now': 'verbrauch token tokens limit 5 stunden prozent abo abonnement codex kosten consumo suscripcion porcentaje limite 用量 订阅 额度 百分比',
  'People': 'verbrauch pro person nutzer benutzer konto token kosten limit prozent consumo usuarios personas limite 用量 用户 账号 额度',
  'Limits for everyone': 'limits grenzen kontingent tageslimit verbrauch token prozent kosten budget limite cuota 限额 额度 用量 预算',
  'By action': 'verbrauch pro aktion token kosten prozent consumo por accion coste 用量 操作 花费',
  'By model': 'verbrauch pro modell token kosten prozent consumo por modelo coste 用量 模型 花费',
  'AI assistants': 'mcp connector konnektor verbinden verbindung chat sprachchat conectar conexion conector 连接 连接器 聊天 语音 claude chatgpt token schlussel key api clave 令牌 密钥 助手 assistent asistente',
  'Latest actions': 'letzte aktionen verlauf einzeln aufruf verbrauch token kosten ultimas acciones historial consumo 最近 记录 调用 用量',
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
  const keywords = new Map(Object.entries(SETTINGS_SEARCH_KEYWORDS)
    .map(([heading, words]) => [_settingsText(heading), heading + ' ' + words]));
  for (const [key, page] of Object.entries(_settingsPages)) {
    tmp.innerHTML = page.html;
    for (const panel of tmp.querySelectorAll('.keymap-panel')) {
      const head = panel.querySelector('.keymap-heading, summary');
      // The scope tag is part of the heading: leave it out of the title lookup.
      const title = head
        ? [...head.childNodes].filter(n => !(n.classList && n.classList.contains('scope-tag')))
            .map(n => n.textContent).join('').trim()
        : page.title;
      const hay = _settingsNorm([page.title, page.desc, panel.textContent,
        keywords.get(title) || ''].join(' '));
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
  const idxs = document.querySelectorAll('#view-settings-content .settings-index');
  if (!box) return;
  const query = q.trim();
  idxs.forEach(el => { el.style.display = query ? 'none' : ''; });
  if (!query) { box.innerHTML = ''; return; }
  const res = _settingsSearchResults(query);
  box.innerHTML = res.length ? res.map(r => `
    <button class="settings-search-page" onclick="openSettingsPage('${r.key}')">${r.page.icon ? r.page.icon + ' ' : ''}${r.page.title} ›</button>
    ${r.html}`).join('') : `<p class="keymap-hint">${_settingsText("No setting found.")}</p>`;
  if (box.querySelector('#pregen-config-body')) _loadPregenSettings();
  if (box.querySelector('#ai-backend-body')) _loadAiBackend();
  if (box.querySelector('[id^="usage-"]')) _showUsageInSearch();  // usage.js (#1859)
  if (box.querySelector('[id^="aia-"]')) _showAiAccessInSearch();  // ai_access.js (#1911)
}
function openSettingsPage(key) {
  // Record the screen being left (list or another page) so Back walks to it.
  navPush(key ? `settings:${key}` : 'settings');
  _settingsPage = key;
  renderSettings();
  if (key === 'account') _loadAccountPage();  // fills its own containers, no re-render
  if (key === 'people') _loadPeoplePage();
  if (key === 'usage') _loadUsagePage();
  if (key === 'aiaccess') _loadAiAccessPage();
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
  _loadSiblingPriority();
  _loadTtsVoices();
  for (const lang of Object.keys(VERB_LANGS)) {
    _loadConj(lang);
    _loadSlotWeights(lang);
  }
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
  if (!_esTenseFocus) return _settingsSkeleton(5);
  const { settings: s, current: cur, available } = _esTenseFocus;
  const dis = _esTenseFocusBusy ? 'disabled' : '';
  const today = cur
    ? `${_settingsText("Today:")} <b>${_escHtml(cur.label)}</b> (${Number(cur.index) + 1}/${Number(cur.count)}) · ${_settingsText("changes on")} ${_escHtml(cur.next_change)}`
    : _settingsText('Off');
  const boxes = available.map(t => `
    <label class="settings-chip">
      <input type="checkbox" ${s.tenses.includes(t.code) ? 'checked' : ''} ${dis}
             data-tense-code="${_escHtml(t.code)}" onchange="saveEsTenseFocusTenses()">${_escHtml(t.label)}
    </label>`).join('');
  return `
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label">${_settingsText("Tense of the day on")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${s.enabled ? 'checked' : ''} ${dis}
               onchange="saveEsTenseFocus({enabled: this.checked})">
      </span>
    </label>
    <div class="keymap-row">
      <span class="keymap-label">${today}</span>
      <span>
        <button class="keymap-reset-all" onclick="stepEsTenseFocus(-1)" ${dis}>${_settingsText("← Back")}</button>
        <button class="keymap-reset-all" onclick="stepEsTenseFocus(1)" ${dis}>${_settingsText("Next →")}</button>
      </span>
    </div>
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label" title="${_settingsText("Practice persons as often as they occur in real Spanish (weights under “Verb slot weights”). Off = all persons equally often.")}">${_settingsText("Weight persons by frequency")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${s.weighted_persons !== false ? 'checked' : ''} ${dis}
               onchange="saveEsTenseFocus({weighted_persons: this.checked})">
      </span>
    </label>
    <label class="keymap-row">
      <span class="keymap-label">${_settingsText("Days per tense")}</span>
      <input type="number" class="settings-num" min="1" max="30" step="1" value="${_escHtml(String(s.days))}" ${dis}
             onchange="saveEsTenseFocus({days: Number(this.value)})">
    </label>
    <div class="settings-chips">${boxes}</div>
    ${_esVerbTensesHtml(s, available, dis)}`;
}

// Non-form-card verbs: own tense mix instead of today's tense (default off)
const ES_VERB_TENSES_DEFAULT = { ind_pret: 80, ind_impf: 20 };

function _esVerbTensesHtml(s, available, dis) {
  const mix = s.verb_tenses;
  const on = !!mix;
  const inputs = on ? available.map(t => `
    <label class="settings-chip">
      ${_escHtml(t.label)}
      <input type="number" class="settings-num-sm" min="0" max="1000" step="1" value="${_escHtml(String(mix[t.code] || 0))}" ${dis}
             data-verb-tense="${_escHtml(t.code)}" onchange="saveEsVerbTenses()">
    </label>`).join('') : '';
  return `
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label" title="${_settingsText("Form cards keep following the tense of the day. All other verbs get their tense by these weights (e.g. 80 Indefinido / 20 Imperfecto).")}">${_settingsText("Other verbs: own tenses instead of tense of the day")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${on ? 'checked' : ''} ${dis}
               onchange="saveEsTenseFocus({verb_tenses: this.checked ? ES_VERB_TENSES_DEFAULT : null})">
      </span>
    </label>
    ${on ? `<div class="settings-chips">${inputs}</div>` : ''}`;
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
    showError(_settingsText('Tense of the day could not be saved:') + ' ' + e.message);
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
    showError(_settingsText('Tense could not be changed:') + ' ' + e.message);
  } finally {
    _esTenseFocusBusy = false;
    renderSettings();
  }
}

// ── Verb languages: one settings page each, same blocks (#1395, #1717) ──────
// A language appears here when the server has a verb grammar for it
// (verb_grammar/). `examples` = signal words named in the hint text.
const VERB_LANGS = {
  es: { name: 'Spanish', icon: '🇪🇸', list: 'Español', blur: 'Imperfecto', signals: 'ayer, siempre, esta semana …' },
  fr: { name: 'French', icon: '🇫🇷', list: 'Français', blur: 'Imparfait', signals: 'hier, toujours, cette semaine …' },
};
// Every language with its own settings page (Settings → Languages, #1761).
const SETTINGS_LANGS = { zh: { name: 'Chinese', icon: '🇨🇳' }, es: { name: 'Spanish', icon: '🇪🇸' }, fr: { name: 'French', icon: '🇫🇷' }, en: { name: 'English', icon: '🇬🇧' } };
const _perVerbLang = value => Object.fromEntries(Object.keys(VERB_LANGS).map(l => [l, value]));

// ── Conjugation pattern cards (Musterkarten, #1395) ─────────────────────────
const _conjSettings = _perVerbLang(null);      // GET /api/{lang}/conj-settings
const _conjPatterns = _perVerbLang(null);      // GET /api/{lang}/conj-patterns
const _conjSettingsError = _perVerbLang('');
const _conjPatternsError = _perVerbLang('');
let _conjBusy = false;

async function _loadConj(lang) {
  try {
    _conjSettings[lang] = await api('GET', `/api/${lang}/conj-settings`);
    _conjSettingsError[lang] = '';
  } catch (e) {
    _conjSettings[lang] = null;
    _conjSettingsError[lang] = e.message;
  }
  try {
    _conjPatterns[lang] = await api('GET', `/api/${lang}/conj-patterns`);
    _conjPatternsError[lang] = '';
  } catch (e) {
    _conjPatterns[lang] = null;
    _conjPatternsError[lang] = e.message;
  }
  renderSettings();
}

function _conjCellHtml(st) {
  if (!st) return '–';
  if (st.state === 'new') return `<span class="conj-st-new">${_settingsText("new")}</span>`;
  const due = st.due_in_days != null && st.due_in_days <= 0;
  const main = due ? `<span class="conj-st-due">${_settingsText("due")}</span>` : `in ${Number(st.due_in_days)} d`;
  const small = st.total ? ` <small>${Number(st.correct)}/${Number(st.total)} ✓${st.lapses > 0 ? ` · ${Number(st.lapses)} ✗` : ''}</small>` : '';
  return main + small;
}

function _conjSettingsHtml(lang) {
  if (_conjSettingsError[lang]) return `<div class="keymap-label">${_escHtml(_conjSettingsError[lang])}</div>`;
  if (!_conjSettings[lang]) return _settingsSkeleton(7);
  const s = _conjSettings[lang];
  const dis = _conjBusy ? 'disabled' : '';
  return `
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label">${_settingsText("Also rate the conjugation")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${s.enabled ? 'checked' : ''} ${dis}
               onchange="saveConjSettings('${lang}', {enabled: this.checked})">
      </span>
    </label>
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label">${_settingsText("Blur the tense on the front")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${_tenseBlurEnabled() ? 'checked' : ''}
               onchange="setTenseBlur(this.checked)">
      </span>
    </label>
    <p class="keymap-hint settings-row-hint">${_settingsText("Tap the blurred tense in “{tense} · 3. Sg.” to show it. This device only.").replace("{tense}", VERB_LANGS[lang].blur)}</p>
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label">${_settingsText("Tense signal words")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${s.tense_cues ? 'checked' : ''} ${dis}
               onchange="saveConjSettings('${lang}', {tense_cues: this.checked})">
      </span>
    </label>
    <p class="keymap-hint settings-row-hint">${_settingsText("Sentences show the tense through signal words ({signals}), translated by AI instead of Google.").replace("{signals}", VERB_LANGS[lang].signals)}</p>
    <label class="keymap-row">
      <span class="keymap-label">${_settingsText("Target retention")}</span>
      <input type="number" class="settings-num" min="0.80" max="0.97" step="0.01" value="${_escHtml(String(s.desired_retention))}" ${dis}
             onchange="saveConjSettings('${lang}', {desired_retention: Number(this.value)})">
    </label>
    <label class="keymap-row">
      <span class="keymap-label">${_settingsText("Verb cards pulled forward per day")}</span>
      <input type="number" class="settings-num" min="0" max="50" step="1" value="${_escHtml(String(s.pull_per_day))}" ${dis}
             onchange="saveConjSettings('${lang}', {pull_per_day: Number(this.value)})">
    </label>
    <p class="keymap-hint settings-row-hint">${_settingsText("Pulls a learned verb card to today when a due pattern has none. 0 = off.")}</p>
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label">${_settingsText("Don't bury Creating for irregular verbs")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${s.irregular_creating_unburied ? 'checked' : ''} ${dis}
               onchange="saveConjSettings('${lang}', {irregular_creating_unburied: this.checked})">
      </span>
    </label>
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label">${_settingsText("Show the normal Creating card for irregular verbs")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${s.irregular_vocab_creating_visible ? 'checked' : ''} ${dis}
               onchange="saveConjSettings('${lang}', {irregular_vocab_creating_visible: this.checked})">
      </span>
    </label>
    <p class="keymap-hint settings-row-hint">${_settingsText("Off: form cards replace only the Creating card of verbs that have them.")}</p>`;
}

function _conjPatternsHtml(lang) {
  if (_conjPatternsError[lang]) return `<div class="keymap-label">${_escHtml(_conjPatternsError[lang])}</div>`;
  if (!_conjPatterns[lang]) return _settingsSkeleton(6);
  const pats = _conjPatterns[lang].patterns || [];
  if (!pats.length) return `<div class="keymap-label">${_settingsText("No patterns.")}</div>`;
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
    <thead><tr><th>${_settingsText("Pattern")}</th><th>${_settingsText("Recognition")}</th><th>${_settingsText("Production")}</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

async function saveConjSettings(lang, partial) {
  if (_conjBusy) return;
  _conjBusy = true;
  try {
    _conjSettings[lang] = await api('PUT', `/api/${lang}/conj-settings`, partial);
  } catch (e) {
    showError(_settingsText('Conjugation setting could not be saved:') + ' ' + e.message);
    try { _conjSettings[lang] = await api('GET', `/api/${lang}/conj-settings`); } catch (_) { /* keep old */ }
  } finally {
    _conjBusy = false;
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
  if (_ttsVoicesFailed) return `<div class="keymap-label">${_settingsText("Could not load")}</div>`;
  if (!_ttsVoices) return _settingsSkeleton(1);
  const cfg = _ttsVoices.langs[lang];
  if (!cfg) return '';
  const opts = cfg.options.map(o =>
    `<option value="${_escHtml(o.voice)}"${o.voice === cfg.current ? ' selected' : ''}>${_escHtml(o.label)}${o.voice === cfg.default ? ' (default)' : ''}</option>`).join('');
  return `<label class="keymap-row">
      <span class="keymap-label">${_settingsText("Voice")}</span>
      <select onchange="setTtsVoice('${lang}', this.value)">${opts}</select>
    </label>`;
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
  const langs = lang === 'multi' ? _availableLangs : [lang];
  const names = { zh: 'Chinesisch', es: 'Spanisch', fr: 'Französisch', en: 'Englisch' };
  box.innerHTML = langs.filter(l => _ttsVoices.langs[l]).map(l => {
    const cfg = _ttsVoices.langs[l];
    const opts = cfg.options.map(o =>
      `<option value="${_escHtml(o.voice)}"${o.voice === cfg.current ? ' selected' : ''}>${_escHtml(o.label)}</option>`).join('');
    return `<label class="edit-label">${_settingsText("Voice")}${langs.length > 1 ? ' ' + names[l] : ''}
      <select class="edit-input" onchange="setTtsVoice('${l}', this.value)">${opts}</select></label>`;
  }).join('');
  for (const select of box.querySelectorAll('select')) {
    _setupHelp(select, 'voice', _settingsText('Choose the voice you hear during review. This choice is saved for this language.'));
  }
}

async function setTtsVoice(lang, voice) {
  try {
    _ttsVoices = await api('PUT', '/api/tts-voices', { lang, voice });
  } catch (e) {
    showError(_settingsText('Voice could not be saved:') + ' ' + e.message);
  }
  renderSettings();
}

// ── Verb slot weights (issue #1306) ─────────────────────────────────────────
const _slotWeights = _perVerbLang(null);  // GET /api/{lang}/verb-slot-weights; null = not loaded
const _slotWeightsFailed = _perVerbLang(false);
let _slotWeightsBusy = false;
const _slotDraft = _perVerbLang(null);    // typed-but-unsaved values, survives re-renders

async function _loadSlotWeights(lang) {
  try {
    _slotWeights[lang] = await api('GET', `/api/${lang}/verb-slot-weights`);
    _slotWeightsFailed[lang] = false;
    _slotDraft[lang] = null;
  } catch (e) {
    _slotWeights[lang] = null;
    _slotWeightsFailed[lang] = true;
  }
  renderSettings();
}

function _slotWeightsHtml(lang) {
  if (_slotWeightsFailed[lang]) return `<div class="keymap-label">${_settingsText("Could not load")}</div>`;
  if (!_slotWeights[lang]) return _settingsSkeleton(12);
  const group = (part, title) => {
    const rows = Object.keys(_slotWeights[lang].labels[part]).map(code => {
      const v = _slotDraft[lang]?.[part]?.[code] ?? _slotWeights[lang].weights[part][code];
      return `<label class="keymap-row">
        <span class="keymap-label">${_escHtml(_slotWeights[lang].labels[part][code])}</span>
        <input type="number" class="settings-num" min="0" step="any" value="${_escHtml(String(v))}"
          data-slot-part="${part}" data-slot-code="${_escHtml(code)}" data-slot-lang="${lang}"
          oninput="_slotWeightInput('${lang}', this)" onchange="saveSlotWeights('${lang}')" ${_slotWeightsBusy ? 'disabled' : ''}>
      </label>`;
    }).join('');
    return `<div class="keymap-label"><b>${_settingsText(title)}</b></div>${rows}`;
  };
  const imp = _slotWeights[lang].labels.imp_persons ? group('imp_persons', 'Persons (Imperativo)') : '';
  return `${group('tenses', 'Tenses')}${group('persons', 'Persons')}${imp}
    <div class="keymap-row">
      <button class="keymap-reset-all" onclick="resetSlotWeights('${lang}')" ${_slotWeightsBusy ? 'disabled' : ''}>${_settingsText("Reset to defaults")}</button>
    </div>`;
}

function _slotWeightInput(lang, el) {
  if (!_slotDraft[lang]) _slotDraft[lang] = { tenses: {}, persons: {}, imp_persons: {} };
  _slotDraft[lang][el.dataset.slotPart][el.dataset.slotCode] = el.value;
}

async function saveSlotWeights(lang) {
  if (!_slotWeights[lang] || _slotWeightsBusy) return;
  const body = { tenses: {}, persons: {}, imp_persons: {} };
  document.querySelectorAll(`input[data-slot-part][data-slot-lang="${lang}"]`).forEach(el => {
    const raw = el.value.trim();
    body[el.dataset.slotPart][el.dataset.slotCode] = raw === '' ? NaN : Number(raw);
  });
  if (!_slotWeights[lang].labels.imp_persons) delete body.imp_persons;
  for (const part of Object.keys(body)) {
    for (const [code, v] of Object.entries(body[part])) {
      if (!Number.isFinite(v)) {
        showError(`Weight for ${_slotWeights[lang].labels[part][code]} must be a number`);
        return;
      }
    }
  }
  _slotWeightsBusy = true;
  renderSettings();
  try {
    _slotWeights[lang] = await api('PUT', `/api/${lang}/verb-slot-weights`, body);
    _slotDraft[lang] = null;
  } catch (e) {
    showError(_settingsText('Verb slot weights could not be saved:') + ' ' + e.message);
  } finally {
    _slotWeightsBusy = false;
    renderSettings();
  }
}

async function resetSlotWeights(lang) {
  if (!_slotWeights[lang] || _slotWeightsBusy) return;
  _slotWeightsBusy = true;
  renderSettings();
  try {
    _slotWeights[lang] = await api('DELETE', `/api/${lang}/verb-slot-weights`);
    _slotDraft[lang] = null;
  } catch (e) {
    showError(_settingsText('Verb slot weights could not be reset:') + ' ' + e.message);
  } finally {
    _slotWeightsBusy = false;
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
  if (_sentencePromptFailed) return `<div class="keymap-label">${_settingsText("Could not load")}</div>`;
  if (!_sentencePrompt) return _settingsSkeleton(5);
  const text = _sentencePromptDraft ?? _sentencePrompt.template;
  const busy = _sentencePromptBusy ? 'disabled' : '';
  const t = _sentenceTest;
  const langOpts = [['zh', 'Chinese (zh)'], ['es', 'Spanish (es)'], ['fr', 'French (fr)'], ['en', 'English (en)']]
    .map(([v, l]) => `<option value="${v}" ${t.lang === v ? 'selected' : ''}>${_settingsText(l)}</option>`).join('');
  return `
    <p class="keymap-hint">${_settingsText("First message of the Ask AI chat. Variables:")} ${
      _sentencePrompt.variables.map(v => `<code>${_escHtml(v)}</code>`).join(', ')}.
      ${_sentencePrompt.is_custom ? `<b>${_settingsText("Custom template active.")}</b>` : _settingsText('Using the default.')}</p>
    <textarea class="sentence-prompt-textarea" rows="8" oninput="_sentencePromptInput(this)" onchange="saveSentencePrompt()" ${busy}>${_escHtml(text)}</textarea>
    <div class="keymap-row">
      <button class="keymap-reset-all" onclick="resetSentencePrompt()" ${busy}>${_settingsText("Reset to default")}</button>
    </div>
    <h3 class="keymap-heading">Test</h3>
    <p class="keymap-hint">${_settingsText("Uses the text above as it is now (unsaved is fine).")}</p>
    <div class="keymap-row">
      <input type="text" class="sentence-test-input" placeholder="${_settingsText("Sample sentence")}" value="${_escHtml(t.sentence)}"
             oninput="_sentenceTest.sentence = this.value">
      <select onchange="_sentenceTest.lang = this.value">${langOpts}</select>
    </div>
    <div class="keymap-row">
      <input type="text" class="sentence-test-input" placeholder="${_settingsText("Question")}" value="${_escHtml(t.question)}"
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
  if (text === _sentencePrompt.template) return;  // nothing changed
  if (!text.trim()) { showError(_settingsText('Template must not be empty (use Reset to default)')); return; }
  _sentencePromptBusy = true;
  renderSettings();
  try {
    _sentencePrompt = await api('PUT', '/api/sentence-question/prompt', { template: text });
    _sentencePromptDraft = null;
  } catch (e) {
    showError(_settingsText('Prompt could not be saved:') + ' ' + e.message);
  } finally {
    _sentencePromptBusy = false;
    renderSettings();
  }
}

async function resetSentencePrompt() {
  if (!_sentencePrompt || _sentencePromptBusy) return;
  if (!await showConfirm(_settingsText('Reset the Ask-AI prompt to the default?'), _settingsText('Reset'))) return;
  _sentencePromptBusy = true;
  renderSettings();
  try {
    _sentencePrompt = await api('DELETE', '/api/sentence-question/prompt');
    _sentencePromptDraft = null;
  } catch (e) {
    showError(_settingsText('Prompt could not be reset:') + ' ' + e.message);
  } finally {
    _sentencePromptBusy = false;
    renderSettings();
  }
}

async function runSentencePromptTest() {
  const t = _sentenceTest;
  if (!_sentencePrompt || t.busy) return;
  if (!t.sentence.trim() || !t.question.trim()) {
    showError(_settingsText('Sample sentence and question are required'));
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
    t.answer = _settingsText('Failed:') + ' ' + e.message;
  } finally {
    t.busy = false;
    renderSettings();
  }
}

// ── Daily card target (issue #1281) ─────────────────────────────────────────
const _DAILY_TARGET_LANGS = { zh: 'Chinese', es: 'Spanish', fr: 'French', en: 'English' };
let _dailyTargets = { zh: null, es: null, fr: null, en: null };
let _dailyTargetFailed = { zh: false, es: false, fr: false, en: false };
let _dailyTargetSaving = { zh: false, es: false, fr: false, en: false };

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
  if (!state && !_dailyTargetFailed[lang]) return _settingsSkeleton(3);
  const disabled = !state || _dailyTargetSaving[lang];
  const loadMsg = _dailyTargetFailed[lang] ? _settingsText('Could not load') : '';
  return `<label class="keymap-row keymap-row-toggle">
    <span class="keymap-label">${_settingsText("Fill up automatically")}</span>
    <span class="switch-wrap">
      <input type="checkbox" class="settings-switch" ${state?.enabled ? 'checked' : ''} ${disabled ? 'disabled' : ''}
        onchange="setDailyTargetEnabled('${lang}', this.checked)">
      ${loadMsg ? `<span>${loadMsg}</span>` : ''}
    </span>
  </label>
  <label class="keymap-row">
    <span class="keymap-label">${_settingsText("Cards per day")}</span>
    <input type="number" class="settings-num" min="1" max="500" step="1" value="${state ? state.target : 50}" ${disabled ? 'disabled' : ''}
      onchange="setDailyTargetCount('${lang}', this.value)">
  </label>
  <label class="keymap-row">
    <span class="keymap-label">${_settingsText("Creating share (%)")}</span>
    <input type="number" class="settings-num" min="0" max="100" step="1" placeholder="${_settingsText("any")}"
      title="${_settingsText("Share of added cards that are Creating (empty = no split)")}"
      value="${state && state.creating_pct != null ? state.creating_pct : ''}" ${disabled ? 'disabled' : ''}
      onchange="setDailyTargetCreatingPct('${lang}', this.value)">
  </label>`;
}

async function setDailyTargetCount(lang, raw) {
  const target = Number(raw);
  if (!Number.isInteger(target) || target < 1 || target > 500) {
    showError(_settingsText('Daily target must be a whole number from 1 to 500'));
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
    showError(_settingsText('Creating share must be a whole number from 0 to 100, or empty'));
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
    showError(_settingsText('Daily target could not be saved:') + ' ' + e.message);
  } finally {
    _dailyTargetSaving[lang] = false;
    renderSettings();
  }
}

// ── Sibling priority: which card of a word keeps its day ───────────────────
// When a word has several cards due on the same day (e.g. Creating and
// Listening), only one is shown; the others move to tomorrow. Per language.
const _SIBLING_ORDERS = [
  'creating,listening,reading', 'creating,reading,listening',
  'listening,creating,reading', 'listening,reading,creating',
  'reading,creating,listening', 'reading,listening,creating',
];
const _SIBLING_CAT_LABEL = { creating: 'Creating', listening: 'Listening', reading: 'Reading' };
let _siblingPriority = null;
let _siblingPriorityFailed = false;

async function _loadSiblingPriority() {
  try {
    _siblingPriority = await api('GET', '/api/sibling-priority');
    _siblingPriorityFailed = false;
  } catch (e) {
    _siblingPriority = null;
    _siblingPriorityFailed = true;
  }
  renderSettings();
}

function _siblingPriorityRowHtml(lang) {
  if (!_siblingPriority) {
    return _siblingPriorityFailed ? `<p class="keymap-hint">${_settingsText("Could not load")}</p>` : _settingsSkeleton(1);
  }
  const cur = (_siblingPriority.orders[lang] || _siblingPriority.default).join(',');
  const opts = _SIBLING_ORDERS.map(o => `<option value="${o}" ${o === cur ? 'selected' : ''}>${
    o.split(',').map(c => _settingsText(_SIBLING_CAT_LABEL[c])).join(' → ')}</option>`).join('');
  return `<label class="keymap-row">
    <span class="keymap-label">${_settingsText("Order")}</span>
    <select onchange="setSiblingPriority('${lang}', this.value)">${opts}</select>
  </label>`;
}

async function setSiblingPriority(lang, value) {
  const previous = _siblingPriority;
  try {
    _siblingPriority = await api('PUT', '/api/sibling-priority', { lang, order: value.split(',') });
    // #1765: the same order sets left-to-right of the category pills and counts.
    if (typeof loadDecks === 'function') {
      _catOrder = _siblingPriority;
      loadDecks({ keepView: true });
    }
  } catch (e) {
    _siblingPriority = previous;
    showError(_settingsText('Priority could not be saved:') + ' ' + e.message);
  }
  renderSettings();
}

// ── Irregular verb form cards (issue #1296) ─────────────────────────────────
async function createIrregularFormCards(lang) {
  const btn = document.getElementById(`${lang}-irregular-btn`);
  const msg = document.getElementById(`${lang}-irregular-msg`);
  if (!btn || !msg) return;
  btn.disabled = true;
  msg.textContent = _settingsText('Creating…');
  try {
    const r = await api('POST', `/api/${lang}/irregular-form-cards`);
    let text = `${_settingsText("Created")} ${r.created.length}, ${_settingsText("skipped")} ${r.skipped.length}`;
    if (r.errors && r.errors.length) text += `, ${r.errors.length} ${_settingsText("errors:")} ${r.errors.join('; ')}`;
    msg.textContent = text;
  } catch (e) {
    msg.textContent = '';
    showError(_settingsText('Could not create the cards:') + ' ' + e.message);
  } finally {
    btn.disabled = false;
  }
}

// Settings blocks every verb language has (Spanish and French page).
function _verbLangPanelsHtml(lang) {
  const { list } = VERB_LANGS[lang];
  return `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Conjugation pattern cards")} ${_scopeTag('language')}</h2>
      <p class="keymap-hint">${_settingsText("After a verb card you also rate the conjugation. A missed pattern returns in a few days with another verb.")}</p>
      ${_conjSettingsHtml(lang)}
      <div class="keymap-hint">${_settingsText("Keys:")} <b>${_keyLabel(_key('conj-ok'))}</b> ✓ / <b>${_keyLabel(_key('conj-fail'))}</b> ✗ — <button class="keymap-reset-all" onclick="openSettingsPage('shortcuts')">${_settingsText("Change in Shortcuts")}</button></div>
      ${_conjPatternsHtml(lang)}
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Irregular verb cards")} ${_scopeTag('language')}</h2>
      <p class="keymap-hint">${_settingsText("One card per irregular verb and tense, no AI cost. Verbs in the {list} ★ List stay there.").replace("{list}", list)}</p>
      <div class="keymap-row">
        <button class="keymap-reset-all" id="${lang}-irregular-btn" onclick="createIrregularFormCards('${lang}')">${_settingsText("Create missing irregular verb cards")}</button>
        <span id="${lang}-irregular-msg" class="keymap-label"></span>
      </div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Verb slot weights")} ${_scopeTag('language')}</h2>
      <p class="keymap-hint">${_settingsText("Higher = more often, 0 = never. Also the order in which new patterns start.")}</p>
      ${_slotWeightsHtml(lang)}
    </div>`;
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

// The "Use <language>" row of a language page.
function _langEnabledRowHtml(lang) {
  if (!_langSettings) return _langSettingsFailed ? `<div class="keymap-hint">${_settingsText("Could not load")}</div>` : _settingsSkeleton(1);
  const l = _langSettings.langs.find(x => x.code === lang);
  if (!l) return '';
  const last = l.enabled && _langSettings.langs.filter(x => x.enabled).length === 1;
  const note = l.in_use ? '' : ` <span class="keymap-hint">${_settingsText("(no decks yet)")}</span>`;
  return `<label class="keymap-row keymap-row-toggle">
      <span class="keymap-label">${_settingsText("Use {language}").replace("{language}", _settingsText(SETTINGS_LANGS[lang].name))}${note}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" ${l.enabled ? 'checked' : ''} ${last ? 'disabled' : ''}
               onchange="setLangEnabled('${lang}', this.checked)">
      </span>
    </label>${last ? `<p class="keymap-hint settings-row-hint">${_settingsText("Keep at least one language enabled.")}</p>` : ''}`;
}

function wordsOnlyEnabled(lang) {
  try { return localStorage.getItem('wordsOnly:' + lang) === '1'; }
  catch { return false; }
}

// A multilingual story would include every participating language.
function wordsOnlySession(multi, lang = activeLang()) {
  return multi ? _availableLangs.some(wordsOnlyEnabled) : wordsOnlyEnabled(lang);
}

function setWordsOnly(lang, input) {
  try {
    localStorage.setItem('wordsOnly:' + lang, input.checked ? '1' : '0');
  } catch (e) {
    input.checked = !input.checked;
    showError(_settingsText('Could not save review mode:') + ' ' + e.message);
  }
}

// One page per language (#1761): everything that is set for that language only.
function _langPageHtml(lang) {
  const dailyHint = 'If fewer cards are due, words from Leeches and the ★ List are added, most common first. Cards already added stay when you switch this off.';
  const panels = `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Language")} ${_scopeTag('account')}</h2>
      ${_langEnabledRowHtml(lang)}
      ${lang === 'zh' ? `<label class="keymap-row keymap-row-toggle">
        <span class="keymap-label">${_settingsText("Show Pinyin on answers")} ${_scopeTag('device')}</span>
        <span class="switch-wrap"><input type="checkbox" class="settings-switch"
          ${typeof _alwaysPinyin !== 'undefined' && _alwaysPinyin ? 'checked' : ''}
          onchange="setPinyinPreference(this.checked)"></span>
      </label>` : ''}
      <label class="keymap-row keymap-row-toggle">
        <span class="keymap-label">${_settingsText("Always review words only")} ${_scopeTag('device')}</span>
        <span class="switch-wrap"><input type="checkbox" class="settings-switch"
          ${wordsOnlyEnabled(lang) ? 'checked' : ''} onchange="setWordsOnly('${lang}', this)"></span>
      </label>
      <p class="keymap-hint settings-row-hint">${_settingsText("Skip stories and sentences for {language}. This also applies to All when it includes this language.").replace("{language}", _settingsText(SETTINGS_LANGS[lang].name))}</p>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Voice")} ${_scopeTag('language')}</h2>
      ${_ttsVoiceHtml(lang)}
      <p class="keymap-hint">${_settingsText("Applies to new audio only.")}</p>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Daily card target")} ${_scopeTag('language')}</h2>
      <p class="keymap-hint">${_settingsText(dailyHint)}</p>
      ${_dailyTargetRowHtml(lang)}
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Card priority per word")} ${_scopeTag('language')}</h2>
      <p class="keymap-hint">${_settingsText("If a word has several cards due on one day, the first category is shown and the others move to tomorrow. Also sets the order of the categories in the app.")}</p>
      ${_siblingPriorityRowHtml(lang)}
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Hint stages")} ${_scopeTag('device')}</h2>
      <p class="keymap-hint">${_settingsText("Stops of the Hint slider on listening cards.")}</p>
      <div id="hint-stage-options" data-lang="${lang}">${_hintStageOptionsHtml(lang)}</div>
    </div>`;
  if (!VERB_LANGS[lang]) return panels;  // Kontextsummary removed (#1781): its story mode is retired
  if (lang === 'es') {
    return panels + `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Tense of the day")} ${_scopeTag('language')}</h2>
      <p class="keymap-hint">${_settingsText("One tense per day, all persons in turn.")}</p>
      ${_esTenseFocusHtml()}
    </div>${_verbLangPanelsHtml('es')}`;
  }
  return panels + _verbLangPanelsHtml(lang);
}

function _langPageDesc(lang, base) {
  const l = _langSettings && _langSettings.langs.find(x => x.code === lang);
  return l && l.enabled === false ? `${base} · ${_settingsText("Off")}` : base;
}

async function setLangEnabled(code, enabled) {
  try {
    _langSettings = await api('PUT', '/api/lang-settings', { lang: code, enabled });
  } catch (e) {
    showError(_settingsText('Could not save:') + ' ' + e.message);
    renderSettings();
    return;
  }
  // A tab opened immediately after saving must see the new selection.
  _availableLangs = _langSettings.langs.filter(l => l.enabled).map(l => l.code).sort();
  _langsInUse = _langSettings.in_use.length ? _langSettings.in_use : _availableLangs.slice();
  _renderHeaderSearchLang();
  renderSettings();
  await loadDecks({ keepView: true });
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
    showError(_settingsText('Could not save:') + ' ' + e.message);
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
    if (msg) msg.textContent = _settingsText('Enter 0–23');
    return;
  }
  try {
    const res = await api('PUT', '/api/day-cutoff-hour', { hour });
    _dayCutoffHour = res.hour;
    if (msg) msg.textContent = _settingsText('Saved ✓');
  } catch (e) {
    if (msg) msg.textContent = _settingsText('Failed:') + ' ' + e.message;
  }
}
function _keymapRowHtml(a) {
  const capturing = _capturingAction === a.id;
  const keyTxt = capturing ? _settingsText('Press a key…') : _keyLabel(_keymap[a.id]);
  const isDefault = _keymap[a.id] === KEYMAP_DEFAULTS[a.id];
  const isUnbound = _keymap[a.id] == null;
  return `<div class="keymap-row">
      <span class="keymap-label">${_settingsText(a.label)}</span>
      <button class="keymap-key${capturing ? ' capturing' : ''}${isUnbound ? ' unbound' : ''}" onclick="startKeyCapture('${a.id}')">${keyTxt}</button>
      <button class="keymap-clear" onclick="clearKeymapAction('${a.id}')" ${isUnbound ? 'disabled' : ''} title="${_settingsText("Remove shortcut")}">✕</button>
      <button class="keymap-reset" onclick="resetKeymapAction('${a.id}')" ${isDefault ? 'disabled' : ''} title="${_settingsText("Reset to default")}">↺</button>
    </div>`;
}
function renderSettings() {
  const groups = KEYMAP_SCOPE_GROUPS.map(g => {
    const actions = KEYMAP_ACTIONS.filter(a => a.scope === g.scope);
    if (!actions.length) return '';
    return `<div class="keymap-group">
      <h3 class="keymap-subheading">${_settingsText(g.name)}</h3>
      ${actions.map(_keymapRowHtml).join('')}
    </div>`;
  }).join('');
  const msg = _settingsMsg ? `<div class="keymap-msg">${_settingsMsg}</div>` : '';
  const themeChoice = window.getThemeChoice ? window.getThemeChoice() : 'system';
  const styleChoice = window.getStyleChoice ? window.getStyleChoice() : 'paper';
  const pages = {};
  // Account first (T42): sign-in, password and devices are what a member looks for here.
  if (window.BBM_ACCOUNT) pages.account = _accountPage();
  // Invitations and accounts: admins only (the server enforces it too).
  if (window.BBM_ACCOUNT && window.BBM_ACCOUNT.is_admin) pages.people = _peoplePage();
  if (window.BBM_ACCOUNT && window.BBM_ACCOUNT.is_admin && typeof _usagePage === 'function') pages.usage = _usagePage();
  if (_isOwnerAccount() && typeof _aiAccessPage === 'function') pages.aiaccess = _aiAccessPage();
  // Shortcuts get their own top-level page (#1395): no detour via Review,
  // no collapsed <details> — every shortcut is visible and editable at once.
  const shortcutsPage = { title: 'Shortcuts', icon: '', desc: 'All keyboard shortcuts', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Keyboard shortcuts")} ${_scopeTag('device')}</h2>
      <p class="keymap-hint">${_settingsText("Click a key, then press the new one. Backspace removes it. Fixed: 1–4, Esc, ⌥⇧D (delete card), ⌘S (suspend card). Shift is allowed, Ctrl/Cmd/Alt are not.")}</p>
      ${msg}
      ${groups}
      <button class="keymap-reset-all" onclick="resetKeymapAll()">${_settingsText("Reset all to defaults")}</button>
    </div>` };
  pages.review = { title: 'Review', icon: '', desc: 'Day start, Again, speed', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Day boundary")} ${_scopeTag('account')}</h2>
      <p class="keymap-hint">${_settingsText("Reviews before this hour count as the previous day.")}</p>
      <label class="keymap-row">
        <span class="keymap-label">${_settingsText("New day starts at")}</span>
        <input id="day-cutoff-hour-input" class="settings-num-sm" type="number" min="0" max="23"
               value="${_dayCutoffHour}" onchange="saveDayCutoffHour()">
        <span>:00</span>
        <span id="day-cutoff-msg"></span>
      </label>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("New sentence after Again")} ${_scopeTag('account')}</h2>
      <p class="keymap-hint">${_settingsText("One AI call per Again.")}</p>
      <label class="keymap-row keymap-row-toggle">
        <span class="keymap-label">${_settingsText("Write a new sentence")}</span>
        <span class="switch-wrap">
          <input type="checkbox" class="settings-switch" id="again-regen-switch" ${_againRegenEnabled ? 'checked' : ''}
                 onchange="setAgainRegenEnabled(this.checked)">
        </span>
      </label>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Playback speed")} ${_scopeTag('device')}</h2>
      <label class="keymap-row keymap-row-toggle"><span class="keymap-label">${_settingsText("Show playback speed in the card menu")}</span>
        <span class="switch-wrap"><input type="checkbox" class="settings-switch" ${_reviewSpeedControlEnabled() ? 'checked' : ''} onchange="setReviewSpeedControl(this.checked)"></span></label>
    </div>
    ${window.BiangNative?.dueReminder ? `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Notification")} ${_scopeTag('device')}</h2>
      <label class="keymap-row keymap-row-toggle">
        <span class="keymap-label">${_settingsText("When all cards are due again")}</span>
        <span class="switch-wrap">
          <input type="checkbox" class="settings-switch" ${dueReminderOn() ? 'checked' : ''}
                 onchange="localStorage.setItem('dueReminder', this.checked ? '1' : '0'); syncDueReminder('settings')">
        </span>
      </label>
    </div>` : ''}
  ` };
  pages.cards = { title: 'Cards', icon: '', desc: 'Open sections', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Sections when a card opens")} ${_scopeTag('device')}</h2>
      ${(() => { const cur = _loadSectionDefaults(); return SECTION_SETTING_LABELS.map(([k, l]) => `
      <div class="keymap-row">
        <span class="keymap-label">${_settingsText(l)}</span>
        <select class="opt-input" aria-label="${_settingsText(l)} ${_settingsText("initial state")}" onchange="_saveSectionDefault('${k}', this.value)">
          ${[['open', 'Open'], ['peek', 'Peek'], ['closed', 'Closed']].map(([v, vl]) =>
            `<option value="${v}" ${v === cur[k] ? 'selected' : ''}>${_settingsText(vl)}</option>`).join('')}
        </select>
      </div>`).join(''); })()}
      <label class="keymap-row keymap-row-toggle">
        <span class="keymap-label">${_settingsText("Peek on phone")}</span>
        <input type="checkbox" class="settings-switch" aria-label="${_settingsText("Peek on phone")}" ${(() => { try { return localStorage.getItem('sectionPeekMobile') === '1' ? 'checked' : ''; } catch (e) { return ''; } })()} onchange="_setSectionPeekMobile(this.checked)">
      </label>
      <button class="keymap-reset-all" onclick="resetSectionDefaults()">${_settingsText("Reset")}</button>
    </div>
  ` };
  const langDescs = {
    zh: 'Voice, daily target, HSK hint stages',
    es: 'Voice, daily target, tense of the day, verbs',
    fr: 'Voice, daily target, verbs',
    en: 'Voice, daily target, CEFR hint stages',
  };
  pages.languages = { title: 'Languages', icon: '', desc: 'Chinese, Spanish, French, English: voices, daily target, verbs', html: `
    <label>${_settingsText("Native language for Dictionary imports")}
      <select id="native-language" disabled><option value="de">Deutsch</option><option value="en">English</option></select>
    </label><span id="native-status" role="status"></span>
    <p class="keymap-hint">${_settingsText("Cards of a language that is off are not reviewed. Words and progress are kept.")}</p>
    <div class="settings-index">${Object.entries(SETTINGS_LANGS).map(([lang, l]) => `
      <button class="settings-index-row" onclick="openSettingsPage('lang-${lang}')">
        <span class="settings-index-icon">${l.icon}</span>
        <span class="settings-index-text"><span class="settings-index-title">${_settingsText(l.name)}</span><span class="settings-index-desc">${_langPageDesc(lang, _settingsText(langDescs[lang]))}</span></span>
        <span class="settings-index-chevron">›</span>
      </button>`).join('')}
    </div>` };
  for (const [lang, l] of Object.entries(SETTINGS_LANGS)) {
    pages[`lang-${lang}`] = { title: l.name, icon: l.icon, desc: langDescs[lang], parent: 'languages', html: _langPageHtml(lang) };
  }
  pages.stories = { title: 'Stories & AI', icon: '', desc: 'Morning stories, Ask AI', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Morning pre-generation")} ${_scopeTag('account')}</h2>
      <p class="keymap-hint">${_settingsText("Off = the type you last generated by hand.")}</p>
      <div id="pregen-config-body">${_settingsSkeleton(5)}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Ask AI prompt")} ${_scopeTag('account')}</h2>
      ${_sentencePromptHtml()}
    </div>` };
  pages.appearance = { title: 'Appearance', icon: '', desc: 'Language, theme, style, home page', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading"><label for="ui-language-select">${_settingsText("Interface language")}</label> ${_scopeTag('account')}</h2>
      <select class="opt-input" id="ui-language-select" onchange="changeUiLanguage(this)" translate="no">
        <option value="de" lang="de" ${uiLanguage() === 'de' ? 'selected' : ''}>Deutsch</option>
        <option value="en" lang="en" ${uiLanguage() === 'en' ? 'selected' : ''}>English</option>
      </select>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Theme")} ${_scopeTag('device')}</h2>
      <label class="keymap-row">
        <span class="keymap-label">${_settingsText("Color theme")}</span>
        <select class="opt-input" id="theme-select" aria-label="${_settingsText("Color theme")}" onchange="setThemeChoice(this.value)">
          ${[['system', 'System'], ['light', 'Light'], ['dark', 'Dark']].map(([v, l]) =>
            `<option value="${v}" ${v === themeChoice ? 'selected' : ''}>${_settingsText(l)}</option>`).join('')}
        </select>
      </label>
      <label class="keymap-row">
        <span class="keymap-label">${_settingsText("Style")}</span>
        <select class="opt-input" id="style-select" aria-label="${_settingsText("Style")}" onchange="setStyleChoice(this.value)">
          ${[['paper', 'Paper (default)'], ['classic', 'Classic'], ['jade', 'Jade'], ['bold', 'Bold']].map(([v, l]) =>
            `<option value="${v}" ${v === styleChoice ? 'selected' : ''}>${_settingsText(l)}</option>`).join('')}
        </select>
      </label>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Home page")} ${_scopeTag('device')}</h2>
      <label class="keymap-row keymap-row-toggle">
        <span class="keymap-label">${_settingsText("Show Unfinished cards deck")}</span>
        <span class="switch-wrap"><input type="checkbox" class="settings-switch" ${homeUnfinishedEnabled() ? 'checked' : ''}
          onchange="setHomeUnfinishedEnabled(this.checked)"></span>
      </label>
      <label class="keymap-row keymap-row-toggle">
        <span class="keymap-label">${_settingsText("Start All the same way for the rest of the day")}</span>
        <span class="switch-wrap"><input type="checkbox" class="settings-switch" ${allStartRememberEnabled() ? 'checked' : ''}
          onchange="setAllStartRememberEnabled(this.checked)"></span>
      </label>
    </div>` };
  pages.shortcuts = shortcutsPage;
  // T44: server logs are admin-only; without them the Advanced page would be empty.
  if (_canSeeServerLogs()) {
    pages.advanced = { title: 'Advanced', icon: '', desc: 'Server logs', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Server logs")}</h2>
      <button class="keymap-reset-all" title="${_settingsText("Shortcut: Option+L (Alt+L)")}" onclick="openLogsViewer()">${_settingsText("Open logs")}</button>
    </div>` };
  }
  // T42: multi-user only (window.BBM_ACCOUNT is set at boot by account.js).
  for (const p of Object.values(pages)) {
    p.title = _settingsText(p.title);
    p.desc = _settingsText(p.desc);
  }
  _settingsPages = pages;
  const page = pages[_settingsPage];
  const root = document.getElementById('view-settings-content');
  if (!page) {
    const hadFocus = document.activeElement && document.activeElement.id === 'settings-search';
    root.innerHTML = `<input type="search" id="settings-search" class="opt-input settings-search"
        placeholder="${_settingsText("Search settings")}"
        aria-label="${_settingsText("Search settings")}" value="${_escHtml(_settingsQuery)}" oninput="settingsSearch(this.value)">
    <div id="settings-search-results"></div>
    <div class="settings-index">${Object.entries(pages).filter(([, p]) => !p.parent).map(([key, p]) => `
      <button class="settings-index-row" onclick="openSettingsPage('${key}')">
        ${p.icon ? `<span class="settings-index-icon">${p.icon}</span>` : ''}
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
      ${page.parent
        ? `<button class="settings-back" onclick="openSettingsPage('${page.parent}')">‹ ${pages[page.parent].title}</button>`
        : `<button class="settings-back" onclick="openSettingsPage(null)">${_settingsText("‹ Settings")}</button>`}
      <h2 class="settings-page-title">${page.title}</h2>
    </div>
    ${page.html}`;
  if (_settingsPage === 'languages') loadNativeLanguage();
  if (_settingsPage === 'stories') _loadPregenSettings();
  if (_settingsPage === 'aiaccess') {
    if (_canSeeGptModels()) _loadAiBackend();
    _aiaAfterRender();
  }
}

// ── Account page (T42, multi-user only) ─────────────────────────────────────
let _acctSessions = null;   // GET /api/account/sessions → list; null = not loaded
let _acctLimits = null;     // GET /api/account/limits
let _acctLoadError = { sessions: '', limits: '' };
let _acctConnections = null;       // GET /api/account/connections → {mcp_url, connections}; null = not loaded (#1864)
let _acctConnectionsError = '';
let _acctNewToken = '';            // fixed token just created, shown only once (#1957)

const _escAttr = s => _escHtml(s).replace(/"/g, '&quot;');

function _acctRoleLabel(a) {
  return a.is_owner ? _settingsText('Owner') : a.is_admin ? 'Admin' : _settingsText('Member');
}

function _acctTime(epoch) {
  const n = Number(epoch);
  return Number.isFinite(n) && n > 0 ? new Date(n * 1000).toLocaleString() : '–';
}

// Short device label from a user-agent string, e.g. "Chrome on Android".
function _uaLabel(ua) {
  const s = String(ua || '');
  if (!s) return _settingsText('Unknown device');
  // Order matters: Edge/Samsung/Opera UAs also contain "Chrome", Chrome's contains "Safari".
  let browser = _settingsText('Other browser');
  if (/SamsungBrowser/i.test(s)) browser = 'Samsung Internet';
  else if (/Edg(e|A|iOS)?\//.test(s)) browser = 'Edge';
  else if (/Firefox\/|FxiOS\//.test(s)) browser = 'Firefox';
  else if (/Chrome\/|CriOS\//.test(s)) browser = 'Chrome';
  else if (/Safari\//.test(s)) browser = 'Safari';
  let os = 'other OS';
  if (/Android/i.test(s)) os = 'Android';
  else if (/iPad/.test(s)) os = 'iPadOS';
  else if (/iPhone|iPod/.test(s)) os = 'iOS';
  else if (/Windows/i.test(s)) os = 'Windows';
  else if (/Macintosh|Mac OS X/.test(s)) os = 'macOS';
  else if (/Linux|X11/.test(s)) os = 'Linux';
  return `${browser} on ${os}`;
}

function _acctSessionsHtml() {
  if (_acctLoadError.sessions) return `<div class="keymap-label">${_escHtml(_acctLoadError.sessions)}</div>`;
  if (!_acctSessions) return _settingsSkeleton(2);
  const rows = _acctSessions.map(s => `
    <div class="acct-session">
      <div class="acct-session-text">
        <div title="${_escAttr(String(s.user_agent || '').slice(0, 300))}">${_escHtml(_uaLabel(s.user_agent))}${s.current ? ` <b>${_settingsText("(this device)")}</b>` : ''}</div>
        <div class="keymap-hint" style="margin:0">${_settingsText("Last active")} ${_escHtml(_acctTime(s.last_seen_at))}</div>
      </div>
      ${s.current ? '' : `<button type="button" class="acct-btn" data-id="${_escAttr(s.id)}"
        onclick="revokeAccountSession(this.dataset.id)">${_settingsText("Sign out")}</button>`}
    </div>`).join('');
  const others = _acctSessions.some(s => !s.current);
  return rows + (others
    ? `<button type="button" class="acct-btn" onclick="revokeOtherAccountSessions()">${_settingsText("Sign out other devices")}</button>`
    : '');
}

// #1864: chat apps connected through the MCP server.
function _acctConnectionName(c) {
  const host = String(c.redirect_host || '');
  // A fixed token (#1957): the name is the one the user typed.
  if (host === 'token') return c.client_name || _settingsText('Unknown app');
  if (host === 'claude.ai' || host === 'claude.com') return 'Claude';
  if (host === 'chatgpt.com') return 'ChatGPT';
  if (host === 'heinzel.danielschreiber.eu') return 'Heinzel';
  // Registration is open, so the client name is only a claim: show the host too.
  return `${c.client_name || _settingsText('Unknown app')} (${host})`;
}

function _acctConnectionsHtml() {
  if (_acctConnectionsError) return `<div class="keymap-label">${_escHtml(_acctConnectionsError)}</div>`;
  if (!_acctConnections) return _settingsSkeleton(2);
  const { mcp_url, connections } = _acctConnections;
  const rows = connections.length ? connections.map(c => `
    <div class="acct-session">
      <div class="acct-session-text">
        <div>${_escHtml(_acctConnectionName(c))}</div>
        <div class="keymap-hint" style="margin:0">${_settingsText("Connected")} ${_escHtml(_acctTime(c.created_at))} · ${_settingsText("Last used")} ${_escHtml(_acctTime(c.last_used_at))}</div>
      </div>
      <button type="button" class="acct-btn" data-id="${_escAttr(c.id)}"
        onclick="revokeAccountConnection(this.dataset.id)">${_settingsText("Disconnect")}</button>
    </div>`).join('') : `<div class="keymap-label">${_settingsText("Nothing connected yet.")}</div>`;
  const newToken = _acctNewToken ? `<div class="keymap-label">${_settingsText("New token, shown only once")}</div>
    <div class="people-link">
      <textarea id="acct-new-token" class="people-note" rows="2" readonly aria-label="${_settingsText("New token")}"
        onfocus="this.select()">${_escHtml(_acctNewToken)}</textarea>
      <button type="button" class="acct-btn" data-input="acct-new-token" onclick="copyPeopleLink(this.dataset.input)">${_settingsText("Copy")}</button>
    </div>` : '';
  // A textarea, not an input: the address has to wrap on a narrow phone.
  return `<div class="people-link">
      <textarea id="acct-mcp-url" class="people-note" rows="2" readonly aria-label="${_settingsText("Connector address")}"
        onfocus="this.select()">${_escHtml(mcp_url)}</textarea>
      <button type="button" class="acct-btn" data-input="acct-mcp-url" onclick="copyPeopleLink(this.dataset.input)">${_settingsText("Copy")}</button>
    </div>${rows}${newToken}
    <form class="acct-form" onsubmit="createAccountToken(event)">
      <label class="keymap-label" for="acct-token-name">${_settingsText("Token name")}</label>
      <input type="text" id="acct-token-name" maxlength="80" autocomplete="off" required>
      <button type="submit" class="acct-btn">${_settingsText("Create token")}</button>
    </form>`;
}

function _renderAcctConnections() {
  const el = document.getElementById('acct-connections-body');
  if (el) el.innerHTML = _acctConnectionsHtml();
}

async function createAccountToken(ev) {
  ev.preventDefault();
  const input = document.getElementById('acct-token-name');
  const name = input ? input.value.trim() : '';
  if (!name) return;
  const btn = ev.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  let r;
  try {
    r = await api('POST', '/api/account/connections', { name });
  } catch (e) {
    showError(_settingsText('Could not create token:') + ' ' + e.message);
    if (btn) btn.disabled = false;
    return;
  }
  _acctNewToken = r.token;
  _acctConnections.connections = r.connections;
  _renderAcctConnections();
}

async function _loadAcctConnections() {
  try {
    _acctConnections = await api('GET', '/api/account/connections');
    _acctConnectionsError = '';
  } catch (e) {
    _acctConnections = null;
    _acctConnectionsError = _settingsText('Could not load:') + ' ' + e.message;
  }
  _renderAcctConnections();
}

async function revokeAccountConnection(id) {
  try {
    await api('DELETE', `/api/account/connections/${encodeURIComponent(id)}`);
    _acctNewToken = '';  // it may be the one just disconnected
    await _collapseSettingsRow('#acct-connections-body', id, '.acct-session');
  } catch (e) {
    showError(_settingsText('Could not disconnect:') + ' ' + e.message);
  }
  _loadAcctConnections();
}

function _acctLimitsHtml() {
  if (_acctLoadError.limits) return `<div class="keymap-label">${_escHtml(_acctLoadError.limits)}</div>`;
  if (!_acctLimits) return _settingsSkeleton(2);
  const { ai, tts } = _acctLimits;
  const aiText = ai.unlimited
    ? `${_settingsText("AI:")} $${Number(ai.spent_usd).toFixed(2)} ${_settingsText("used · Unlimited")}`
    : `${_settingsText("AI:")} $${Number(ai.spent_usd).toFixed(2)} ${_settingsText("of")} $${Number(ai.budget_usd).toFixed(2)}`;
  const ttsText = tts.unlimited
    ? `${_settingsText("Speech:")} ${Number(tts.used_chars)} ${_settingsText("characters")} ${_settingsText("used · Unlimited")}`
    : `${_settingsText("Speech:")} ${Number(tts.used_chars)} ${_settingsText("of")} ${Number(tts.limit_chars)} ${_settingsText("characters")}`;
  return `<div class="keymap-label">${_escHtml(aiText)}</div><div class="keymap-label">${_escHtml(ttsText)}</div>`
    + _acctCodexHtml(_acctLimits.codex);
}

// T66: daily share of the owner's Codex subscription (members only; codex.enabled).
function _acctCodexHtml(codex) {
  if (!codex || !codex.enabled) return '';
  const share = Number(codex.share_pct) || 0;
  const allowed = Number(codex.allowed_pct) || 0;
  const fill = allowed > 0 ? Math.min(100, Math.round(share / allowed * 100)) : 100;
  const req = codex.request;
  const st = req && req.status;
  const line = st === 'pending' ? _settingsText('Request sent. You can continue when Daniel says yes.')
    : st === 'approved' ? _settingsText('Daniel said yes: more AI for today.')
    : st === 'denied' ? _settingsText('Daniel said no for today.') : '';
  const canAsk = share >= allowed && (!req || st === 'expired');
  return `<div class="keymap-label">${_settingsText("AI share:")} ${_escHtml(share.toFixed(1))} % ${_settingsText("of")} ${_escHtml(allowed.toFixed(1))} %</div>
    <div class="quota-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${fill}"><div class="quota-bar-fill" style="width:${fill}%"></div></div>
    ${line ? `<div class="keymap-hint" role="status">${_escHtml(line)}</div>` : ''}
    ${canAsk ? `<button type="button" class="acct-btn" onclick="askAccountQuota()">${_settingsText("Ask Daniel for more")}</button>` : ''}`;
}

async function askAccountQuota() {
  try {
    await api('POST', '/api/account/quota-request');
  } catch (e) {
    showError(_settingsText('Could not send the request:') + ' ' + e.message);
    return;
  }
  if (typeof startQuotaPolling === 'function') startQuotaPolling();
  _loadAccountPage();
}

function _accountPage() {
  const a = window.BBM_ACCOUNT;
  const name = a.display_name || a.username;
  return { title: 'Account', icon: '', desc: 'Sign-in, password, devices', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Signed in")} ${_scopeTag('account')}</h2>
      <div class="keymap-row"><span class="keymap-label">${_escHtml(name)}</span><span>${_acctRoleLabel(a)}</span></div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Change password")} ${_scopeTag('account')}</h2>
      <form class="acct-form" onsubmit="changeAccountPassword(event)">
        <input type="text" autocomplete="username" value="${_escAttr(a.username)}" hidden readonly>
        <input type="password" id="acct-pw-current" autocomplete="current-password" placeholder="${_settingsText("Current password")}" required>
        <input type="password" id="acct-pw-new" autocomplete="new-password" placeholder="${_settingsText("New password")}" required>
        <input type="password" id="acct-pw-repeat" autocomplete="new-password" placeholder="${_settingsText("Repeat new password")}" required>
        <button type="submit" class="acct-btn">${_settingsText("Change password")}</button>
        <div id="acct-pw-msg" class="acct-msg" role="status"></div>
      </form>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Devices")} ${_scopeTag('account')}</h2>
      <div id="acct-sessions-body">${_acctSessionsHtml()}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("AI assistants")} ${_scopeTag('account')}</h2>
      <div id="acct-connections-body">${_acctConnectionsHtml()}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Today's limits")} ${_scopeTag('account')}</h2>
      <div id="acct-limits-body">${_acctLimitsHtml()}</div>
    </div>
    <button type="button" class="acct-btn acct-signout" onclick="logout()">${_settingsText("Sign out")}</button>` };
}

function _renderAcctSessions() {
  const el = document.getElementById('acct-sessions-body');
  if (el) el.innerHTML = _acctSessionsHtml();
}

async function _loadAccountPage() {
  if (_acctNewToken) {  // a token is shown only until the page is opened again
    _acctNewToken = '';
    _renderAcctConnections();
  }
  const connections = _loadAcctConnections();  // own error state; runs beside the rest
  try {
    _acctSessions = (await api('GET', '/api/account/sessions')).sessions;
    _acctLoadError.sessions = '';
  } catch (e) {
    _acctSessions = null;
    _acctLoadError.sessions = _settingsText('Could not load:') + ' ' + e.message;
  }
  _renderAcctSessions();
  try {
    _acctLimits = await api('GET', '/api/account/limits');
    _acctLoadError.limits = '';
  } catch (e) {
    _acctLimits = null;
    _acctLoadError.limits = _settingsText('Could not load:') + ' ' + e.message;
  }
  const el = document.getElementById('acct-limits-body');
  if (el) el.innerHTML = _acctLimitsHtml();
  const rq = _acctLimits && _acctLimits.codex && _acctLimits.codex.request;
  if (rq && rq.status === 'pending' && typeof startQuotaPolling === 'function') startQuotaPolling();
  await connections;
}

async function changeAccountPassword(ev) {
  ev.preventDefault();
  const msg = document.getElementById('acct-pw-msg');
  const cur = document.getElementById('acct-pw-current');
  const nw = document.getElementById('acct-pw-new');
  const rep = document.getElementById('acct-pw-repeat');
  const say = (text, isErr) => {
    if (!msg) return;
    msg.textContent = text;
    msg.className = 'acct-msg' + (isErr ? ' err' : '');
  };
  if (nw.value !== rep.value) { say(_settingsText('The two new passwords do not match.'), true); return; }
  try {
    await api('POST', '/api/account/password', { current: cur.value, new: nw.value });
  } catch (e) {
    say(e.message, true);
    return;
  }
  cur.value = nw.value = rep.value = '';
  say(_settingsText('Password changed'), false);
  _loadAccountPage();  // other sessions were signed out
}

async function revokeAccountSession(id) {
  try {
    await api('DELETE', `/api/account/sessions/${encodeURIComponent(id)}`);
    await _collapseSettingsRow('#acct-sessions-body', id, '.acct-session');
  } catch (e) {
    showError(_settingsText('Could not sign out the device:') + ' ' + e.message);
  }
  _loadAccountPage();
}

async function revokeOtherAccountSessions() {
  try {
    await api('POST', '/api/account/sessions/revoke-others');
  } catch (e) {
    showError(_settingsText('Could not sign out the other devices:') + ' ' + e.message);
  }
  _loadAccountPage();
}

// ── People page (T64, admins only): invitations and accounts ────────────────
// Endpoints: /api/admin/accounts, /api/admin/invitations, and per account
// /disable, /enable, /recovery. No promote/demote UI on purpose.
const _people = {
  invitations: null, accounts: null, quota: null,   // quota = GET /api/admin/quota (T66)
  err: { create: '', invite: '', invitations: '', accounts: '', quota: '' },
  inviteLink: '', inviteExpires: 0,
  recovery: null,   // { id, link }
  // #1858 create account: typed values survive re-renders; password null = suggest one
  newName: '', newPassword: null,
  created: null,    // { username, link }
  creating: false,
};

function _peoplePage() {
  return { title: 'People', icon: '', desc: 'Invitations and accounts', html: `
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Create account")} ${_scopeTag('account')}</h2>
      <div id="people-create-body">${_peopleCreateHtml()}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Invite someone")} ${_scopeTag('account')}</h2>
      <div id="people-invite-body">${_peopleInviteHtml()}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Invitations")} ${_scopeTag('account')}</h2>
      <div id="people-inv-body">${_peopleInvitationsHtml()}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("Accounts")} ${_scopeTag('account')}</h2>
      <div id="people-acct-body">${_peopleAccountsHtml()}</div>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">${_settingsText("AI share today")} ${_scopeTag('account')}</h2>
      <div id="people-quota-body">${_peopleQuotaHtml()}</div>
      <button type="button" class="settings-inline-link usage-link" onclick="openSettingsPage('usage')">${_settingsText("All usage and limits ›")}</button>
    </div>` };
}

// T66: members' daily share of the owner's Codex subscription, switch, requests.
function _peopleQuotaHtml() {
  if (_people.err.quota) return _peopleErr(_people.err.quota);
  const q = _people.quota;
  if (!q) return _settingsSkeleton(3);
  const isOwner = !!(window.BBM_ACCOUNT && window.BBM_ACCOUNT.is_owner);
  const sw = `<label class="quota-switch"><input type="checkbox" ${q.members_use_subscription ? 'checked' : ''}
    ${isOwner ? '' : 'disabled'} onchange="setMembersUseSubscription(this.checked)"> ${_settingsText("Members use my Codex subscription")}</label>`;
  const members = q.members || [];
  const rows = members.length ? members.map(m => {
    const req = m.request;
    const pending = req && req.status === 'pending';
    // approve/deny is owner-only on the server (an admin must not grant themselves more)
    const acts = pending && isOwner ? `<div class="people-actions">
        <button type="button" class="acct-btn" data-id="${_escAttr(req.id)}" onclick="decidePeopleQuota(this.dataset.id, 'approve')">${_settingsText("Approve")}</button>
        <button type="button" class="acct-btn" data-id="${_escAttr(req.id)}" onclick="decidePeopleQuota(this.dataset.id, 'deny')">${_settingsText("Deny")}</button>
      </div>` : '';
    const st = req && !pending ? ` · ${_escHtml(req.status)}` : '';
    return `<div class="people-row">
      <div class="people-text">
        <div>${_escHtml(m.display_name || m.username)}${pending ? `<span class="people-badge">${_settingsText("Asking")}</span>` : ''}</div>
        <div class="keymap-hint" style="margin:0">${_escHtml((Number(m.share_pct) || 0).toFixed(1))} % ${_settingsText("of")} ${_escHtml((Number(m.allowed_pct) || 0).toFixed(1))} %${st}</div>
      </div>${acts}
    </div>`;
  }).join('') : `<div class="keymap-label">${_settingsText("No members yet.")}</div>`;
  const factor = Number(q.tokens_per_percent);
  const factorLine = factor > 0
    ? `<div class="keymap-hint quota-factor" style="margin:0">1 % ≈ ${_escHtml(Math.round(factor).toLocaleString('en-US'))} tokens</div>`
    : '';
  return sw + factorLine + rows;
}

async function _loadPeopleQuota() {
  try {
    _people.quota = await api('GET', '/api/admin/quota');
    _people.err.quota = '';
  } catch (e) {
    _people.quota = null;
    _people.err.quota = _settingsText('Could not load:') + ' ' + e.message;
  }
  _renderPeople('quota');
}

async function setMembersUseSubscription(enabled) {
  try {
    await api('PUT', '/api/admin/settings/members-use-subscription', { enabled: !!enabled });
    _people.err.quota = '';
  } catch (e) {
    _people.err.quota = e.message;
    _renderPeople('quota');
    return;
  }
  _loadPeopleQuota();
}

async function decidePeopleQuota(id, action) {
  try {
    await api('POST', `/api/admin/quota-requests/${encodeURIComponent(id)}/${action === 'approve' ? 'approve' : 'deny'}`);
    _people.err.quota = '';
  } catch (e) {
    _people.err.quota = e.message;
    _renderPeople('quota');
    return;
  }
  _loadPeopleQuota();
}

function _peopleLinkHtml(inputId, link) {
  const share = (typeof navigator !== 'undefined' && navigator.share)
    ? `<button type="button" class="acct-btn" data-input="${_escAttr(inputId)}" onclick="sharePeopleLink(this.dataset.input)">${_settingsText("Share")}</button>` : '';
  return `<div class="people-link">
    <input type="text" id="${_escAttr(inputId)}" value="${_escAttr(link)}" readonly onfocus="this.select()">
    <button type="button" class="acct-btn" data-input="${_escAttr(inputId)}" onclick="copyPeopleLink(this.dataset.input)">${_settingsText("Copy")}</button>${share}
  </div>`;
}

function _peopleErr(text) {
  return text ? `<div class="people-err" role="alert">${_escHtml(text)}</div>` : '';
}

// 12 random characters without look-alikes. The alphabet has exactly 32 entries,
// so `& 31` picks each one with the same probability.
function _generatePassword() {
  const alphabet = 'abcdefghjkmnpqrstuvwxyz23456789K';
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), b => alphabet[b & 31]).join('');
}

function _peopleCreateHtml() {
  if (_people.newPassword === null) _people.newPassword = _generatePassword();
  const attrs = 'class="people-note" autocomplete="off" autocapitalize="none" spellcheck="false"';
  const link = _people.created
    ? _peopleLinkHtml('people-created-link', _people.created.link)
      + `<div class="keymap-hint">${_settingsText("Link for")} ${_escHtml(_people.created.username)}. ${_settingsText("It contains the password and is shown only now, so send it only to them.")}</div>`
    : '';
  return `<input type="text" id="people-new-name" ${attrs} maxlength="32" placeholder="Name"
      value="${_escAttr(_people.newName)}" oninput="_people.newName = this.value">
    <input type="text" id="people-new-password" ${attrs} maxlength="256" placeholder="${_settingsText("Password (at least 10 characters)")}"
      value="${_escAttr(_people.newPassword)}" oninput="_people.newPassword = this.value">
    <div class="keymap-hint">${_settingsText("They can sign in right away. Names: letters, digits, dot, dash, underscore.")}</div>
    <button type="button" class="acct-btn" onclick="createPeopleAccount()">${_settingsText("Create account and link")}</button>
    ${_peopleErr(_people.err.create)}${link}`;
}

async function createPeopleAccount() {
  if (_people.creating) return;  // double tap: the second request would answer "name taken"
  _people.creating = true;
  try {
    const r = await api('POST', '/api/admin/accounts',
      { username: _people.newName.trim(), password: _people.newPassword || '' });
    _people.created = { username: r.account.username, link: r.link };
    _people.newName = '';
    _people.newPassword = null;
    _people.err.create = '';
  } catch (e) {
    // The link of an earlier account stays visible: it is shown only once.
    _people.err.create = e.message;
    _renderPeople('create');
    return;
  } finally {
    _people.creating = false;
  }
  _renderPeople('create');
  _loadPeopleAccounts();
}

function _peopleInviteHtml() {
  let link = '';
  if (_people.inviteLink) {
    const days = _people.inviteExpires
      ? Math.max(1, Math.ceil((_people.inviteExpires - Date.now() / 1000) / 86400)) : 0;
    link = _peopleLinkHtml('people-invite-link', _people.inviteLink)
      + `<div class="keymap-hint">${_settingsText("The link works once")}${days ? ` ${_settingsText("and expires in")} ${days} ${_settingsText(days === 1 ? 'day' : 'days')}` : ' ' + _settingsText('and expires')}.</div>`;
  }
  return `<div class="keymap-hint">${_settingsText("They choose their own name and password.")}</div>
    <input type="text" class="people-note" id="people-invite-note" maxlength="200" placeholder="${_settingsText("Note (optional)")}" autocomplete="off">
    <button type="button" class="acct-btn" onclick="createPeopleInvitation()">${_settingsText("Create invitation")}</button>
    ${_peopleErr(_people.err.invite)}${link}`;
}

function _peopleInvitationsHtml() {
  if (_people.err.invitations) return _peopleErr(_people.err.invitations);
  if (!_people.invitations) return _settingsSkeleton(2);
  if (!_people.invitations.length) return `<div class="keymap-label">${_settingsText("No invitations yet.")}</div>`;
  return _people.invitations.map(i => `
    <div class="people-row">
      <div class="people-text">
        <div>${_escHtml(i.note || '(no note)')}</div>
        <div class="keymap-hint" style="margin:0">${_escHtml(i.status)} · ${_escHtml(_acctTime(i.created_at))}</div>
      </div>
      ${i.status === 'pending' ? `<div class="people-actions"><button type="button" class="acct-btn" data-id="${_escAttr(i.id)}"
        onclick="revokePeopleInvitation(this.dataset.id)">${_settingsText("Revoke")}</button></div>` : ''}
    </div>`).join('');
}

function _peopleAccountsHtml() {
  if (_people.err.accounts) return _peopleErr(_people.err.accounts);
  if (!_people.accounts) return _settingsSkeleton(3);
  const me = window.BBM_ACCOUNT || {};
  return _people.accounts.map(a => {
    // Owner / Admin are normal states (plain text); only Disabled is highlighted.
    const badges = a.disabled ? `<span class="people-badge">${_settingsText("Disabled")}</span>` : '';
    const sub = [a.is_owner ? _settingsText('Owner') : '', a.is_admin ? 'Admin' : '',
      a.display_name ? _escHtml(a.username) : '',
      `${_settingsText("Last login")} ${a.last_login_at ? _escHtml(_acctTime(a.last_login_at)) : _settingsText('never')}`]
      .filter(Boolean).join(' · ');
    const mine = (me.id && a.id === me.id) || (!me.id && a.username === me.username);
    const acts = (a.is_owner || mine) ? '' : `<div class="people-actions">
        <button type="button" class="acct-btn" data-id="${_escAttr(a.id)}" data-disabled="${a.disabled ? '1' : '0'}"
          onclick="togglePeopleAccount(this.dataset.id, this.dataset.disabled !== '1')">${a.disabled ? 'Enable' : 'Disable'}</button>
        <button type="button" class="acct-btn" data-id="${_escAttr(a.id)}"
          onclick="recoverPeopleAccount(this.dataset.id)">${_settingsText("Recovery link")}</button>
      </div>`;
    const rec = (_people.recovery && _people.recovery.id === a.id)
      ? `<div style="flex:1 1 100%">${_peopleLinkHtml('people-recovery-link', _people.recovery.link)}
          <div class="keymap-hint">${_settingsText("Anyone with this link can set a new password for this account. Their sessions end.")}</div></div>` : '';
    return `<div class="people-row">
      <div class="people-text">
        <div>${_escHtml(a.display_name || a.username)}${badges}</div>
        <div class="keymap-hint" style="margin:0">${sub}</div>
      </div>
      ${acts}${rec}
    </div>`;
  }).join('');
}

function _renderPeople(which) {
  const map = { create: ['people-create-body', _peopleCreateHtml],
    invite: ['people-invite-body', _peopleInviteHtml],
    invitations: ['people-inv-body', _peopleInvitationsHtml],
    accounts: ['people-acct-body', _peopleAccountsHtml],
    quota: ['people-quota-body', _peopleQuotaHtml] };
  for (const k of (which ? [which] : Object.keys(map))) {
    const el = document.getElementById(map[k][0]);
    if (el) el.innerHTML = map[k][1]();
  }
}

async function _loadPeopleInvitations() {
  try {
    _people.invitations = (await api('GET', '/api/admin/invitations')).invitations;
    _people.err.invitations = '';
  } catch (e) {
    _people.invitations = null;
    _people.err.invitations = _settingsText('Could not load:') + ' ' + e.message;
  }
  _renderPeople('invitations');
}

async function _loadPeopleAccounts() {
  try {
    _people.accounts = (await api('GET', '/api/admin/accounts')).accounts;
    _people.err.accounts = '';
  } catch (e) {
    _people.accounts = null;
    _people.err.accounts = _settingsText('Could not load:') + ' ' + e.message;
  }
  _renderPeople('accounts');
}

async function _loadPeoplePage() {
  await Promise.all([_loadPeopleInvitations(), _loadPeopleAccounts(), _loadPeopleQuota()]);
}

async function createPeopleInvitation() {
  const noteEl = document.getElementById('people-invite-note');
  const note = noteEl ? noteEl.value.trim() : '';
  try {
    const r = await api('POST', '/api/admin/invitations', { note });
    _people.inviteLink = r.link;
    _people.inviteExpires = (r.invitation && r.invitation.expires_at) || 0;
    _people.err.invite = '';
  } catch (e) {
    _people.inviteLink = '';
    _people.err.invite = e.message;
  }
  _renderPeople('invite');
  _loadPeopleInvitations();
}

async function revokePeopleInvitation(id) {
  if (!await showConfirm(_settingsText('Revoke this invitation?'), _settingsText('Revoke'))) return;
  try {
    await api('DELETE', `/api/admin/invitations/${encodeURIComponent(id)}`);
    _people.err.invitations = '';
  } catch (e) {
    _people.err.invitations = e.message;
    _renderPeople('invitations');
    return;
  }
  await _collapseSettingsRow('#people-inv-body', id, '.people-row');
  _loadPeopleInvitations();
}

// The list row holding the button with data-id, collapsed before the reload.
async function _collapseSettingsRow(body, id, rowSelector) {
  const btn = Array.from(document.querySelectorAll(`${body} [data-id]`))
    .find(b => b.dataset.id === String(id));
  if (btn) await collapseRow(btn.closest(rowSelector));
}

async function togglePeopleAccount(id, disable) {
  const ok = disable
    ? await showConfirm(_settingsText('Disable this account? They are signed out.'), _settingsText('Disable'))
    : await showConfirm(_settingsText('Enable this account again?'), _settingsText('Enable'), 'var(--primary)');
  if (!ok) return;
  try {
    await api('POST', `/api/admin/accounts/${encodeURIComponent(id)}/${disable ? 'disable' : 'enable'}`);
    _people.err.accounts = '';
  } catch (e) {
    _people.err.accounts = e.message;
    _renderPeople('accounts');
    return;
  }
  _loadPeopleAccounts();
}

async function recoverPeopleAccount(id) {
  if (!await showConfirm(_settingsText('Create a recovery link? Their current sessions end.'), _settingsText('Create link'), 'var(--primary)')) return;
  try {
    const r = await api('POST', `/api/admin/accounts/${encodeURIComponent(id)}/recovery`);
    _people.recovery = { id, link: r.link };
    _people.err.accounts = '';
  } catch (e) {
    _people.recovery = null;
    _people.err.accounts = e.message;
    _renderPeople('accounts');
    return;
  }
  _loadPeopleAccounts();
}

async function copyPeopleLink(inputId) {
  const el = document.getElementById(inputId);
  if (!el) return;
  try {
    if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error('no clipboard');
    await navigator.clipboard.writeText(el.value);
  } catch (e) {
    el.select();  // fallback: the link is selected, copy by hand
  }
}

async function sharePeopleLink(inputId) {
  const el = document.getElementById(inputId);
  if (!el || !navigator.share) return;
  try {
    await navigator.share({ title: 'Invitation', url: el.value });
  } catch (e) { /* share sheet dismissed */ }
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
  const opts = [['api', 'API (pay per token)'], ['subscription', 'Codex subscription']]
    .map(([v, l]) => `<option value="${v}" ${data.gpt_backend === v ? 'selected' : ''}>${_settingsText(l)}</option>`).join('');
  el.innerHTML = `
    <label class="keymap-row"><span>${_settingsText("GPT via")}</span>
      <select class="opt-input" id="ai-backend-select" onchange="saveAiBackend(this.value)">${opts}</select></label>
    <div class="people-err" id="ai-backend-error" role="alert"></div>`;
  if (errMsg) document.getElementById('ai-backend-error').textContent = errMsg;
  if (typeof _aiaRenderCodex === 'function') _aiaRenderCodex();  // its "paid API" hint
}

async function _loadAiBackend() {
  try {
    _renderAiBackend(await api('GET', '/api/ai-backend'));
  } catch (e) {
    const el = document.getElementById('ai-backend-body');
    if (el) el.textContent = _settingsText('Failed to load:') + ' ' + e.message;
  }
}

async function saveAiBackend(v) {
  try {
    _renderAiBackend(await api('PUT', '/api/ai-backend', { gpt_backend: v }));
  } catch (e) {
    const err = document.getElementById('ai-backend-error');
    if (err) err.textContent = _settingsText('Failed to save:') + ' ' + e.message;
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
    if (el) el.textContent = _settingsText('Failed to load:') + ' ' + e.message;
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
      `<option value="${v}" ${(e?.mode || '') === v ? 'selected' : ''}>${_settingsText(label)}</option>`).join('');
    return `<div class="pregen-cat">
      <div class="pregen-cat-name">${_settingsText(cat[0].toUpperCase() + cat.slice(1))}</div>
      <div class="pregen-cat-row">
        <select id="pregen-mode-${cat}" aria-label="${cat} story type" onchange="savePregenConfig()">${modeOpts}</select>
        <span class="pregen-hsk-label" title="${_settingsText("Max HSK level for background vocabulary in the generated story")}">HSK ≤</span>
        <input class="settings-num-sm" id="pregen-hsk-${cat}" type="number" min="1" max="6" aria-label="${cat} max HSK level"
               value="${e?.max_hsk ?? 3}" title="${_settingsText("Max HSK level for background vocabulary in the generated story")}"
               onchange="savePregenConfig()">
      </div>
    </div>`;
  }).join('');
  el.innerHTML = `
    <label class="keymap-row keymap-row-toggle">
      <span class="keymap-label">${_settingsText("Enable morning pre-generation")}</span>
      <span class="switch-wrap">
        <input type="checkbox" class="settings-switch" id="pregen-enabled-switch" ${_pregenEnabled ? 'checked' : ''}
               onchange="setPregenEnabled(this.checked)">
      </span>
    </label>
    ${_pregenEnabled ? '' :
      `<p class="keymap-hint settings-row-hint">${_settingsText("Off — the server generates nothing in the morning; open a category during the day to generate on demand.")}</p>`}
    <div class="${_pregenEnabled ? '' : 'pregen-dimmed'}">
      <label class="keymap-row">
        <span class="keymap-label">${_settingsText("Deck")}</span>
        <select id="pregen-deck-select" aria-label="Deck" onchange="_pregenSelectDeck(this.value)">${deckOpts}</select>
      </label>
      ${rows}
      <div class="keymap-row"><span id="pregen-save-msg" class="keymap-label"></span></div>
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
      msg.textContent = _settingsText('Error:') + ' ' + (res?.reason || _settingsText('save failed'));
    }
  } catch (e) {
    if (msg) msg.textContent = _settingsText('Error:') + ' ' + e.message;
  }
}

async function loadNativeLanguage() {
  const select = document.getElementById('native-language');
  const status = document.getElementById('native-status');
  let current;
  async function sync(method, body) {
    select.disabled = true;
    status.textContent = '';
    try {
      current = (await api(method, '/api/native-language', body)).native;
    } catch (error) {
      status.textContent = error.message;
    }
    select.value = current || '';
    select.disabled = !current;
  }
  select.onchange = () => sync('PUT', {native: select.value});
  await sync('GET');
}
