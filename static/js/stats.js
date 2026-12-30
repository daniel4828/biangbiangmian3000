

// ===== Calendar heatmap (issue #307) — shown on the Progress page since #1764 =====
// ============================================================================
// Calendar heatmap (issue #307)
// Shows per-day study stats on the Progress page. Four metrics (retention /
// cards / time / future), two display modes (heatmap / graph), hover for a
// day summary, click a day for a full breakdown.
// ============================================================================

let _hcalData = null;          // cached /api/calendar-stats response
// Language filter shared by both home charts ('' = all languages).
let _statsLang = localStorage.getItem('statsLang') || '';
function _statsLangValid() {
  if (_statsLang && !_availableLangs.includes(_statsLang)) _statsLang = '';
  return _statsLang;
}
function _statsLangParam() { const l = _statsLangValid(); return l ? `&lang=${l}` : ''; }
// Sliding thumb (#1951) for every segmented control in a chart card; the card
// prefix keeps the two language switches apart.
function _statsTabThumbs(el, prefix) {
  el.querySelectorAll?.('.hcal-seg').forEach(seg => {
    const kind = ['metric', 'mode', 'lang'].find(k => seg.classList.contains(`hcal-seg-${k}`)) || 'view';
    motionTabs(seg, `${prefix}-${kind}`);
  });
}
// Flag buttons; hidden when only one language is enabled.
function _statsLangSegHtml() {
  if (_availableLangs.length < 2) return '';
  const cur = _statsLangValid();
  const opts = [['', '🌐', 'All languages'], ..._availableLangs.map(l => [l, _HS_FLAGS[l] || l, _LANG_TAB_LABELS[l] || l])];
  return `<div class="hcal-seg hcal-seg-lang">${opts.map(([k, lbl, title]) =>
    `<button class="hcal-seg-btn ${k === cur ? 'active' : ''}" title="${title}" aria-label="${title}"
             onclick="statsSetLang('${k}')">${lbl}</button>`).join('')}</div>`;
}
function statsSetLang(l) {
  _statsLang = l;
  try { localStorage.setItem('statsLang', l); } catch {}
  invalidateHomeCalendar(); invalidateHomeEvolution();
  initHomeCalendar(); initHomeEvolution();
}
let _hcalLoading = false;
let _hcalMetric = localStorage.getItem('calMetric') || 'retention';
let _hcalMode   = localStorage.getItem('calMode')   || 'heatmap';
let _hcalSelectedDay = null;   // 'YYYY-MM-DD' currently shown in the detail panel

const _HCAL_ALL_CATS = [
  { key: 'listening', zh: '听', en: 'Listening' },
  { key: 'reading',   zh: '读', en: 'Reading'   },
  { key: 'creating',  zh: '创', en: 'Creating'  },
];
// Rows for categories still switched on (#869) — a permanently-zero row for a
// disabled category is noise, not information.
function _hcalCats() {
  const on = _enabledCategories();
  return _HCAL_ALL_CATS.filter(c => on[c.key]);
}
const _HCAL_METRICS = [
  { key: 'retention', label: 'Retention' },
  { key: 'cards',     label: 'Cards'     },
  { key: 'time',      label: 'Time'      },
  { key: 'future',    label: 'Scheduled' },
];

// ── Date helpers (local, no timezone surprises) ─────────────────────────────
function _hcalYmd(d) {
  return d.getFullYear() + '-' +
    String(d.getMonth() + 1).padStart(2, '0') + '-' +
    String(d.getDate()).padStart(2, '0');
}
function _hcalParse(s) { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); }
function _hcalAddDays(d, n) { const r = new Date(d); r.setDate(r.getDate() + n); return r; }
function _hcalWeekday(d) { return (d.getDay() + 6) % 7; }   // Mon=0 … Sun=6

// ── Entry point (called from openStats, Progress page) ───────────────────────────────────
function initHomeCalendar() {
  const el = document.getElementById('home-calendar');
  if (!el) return;
  if (_hcalData) { _hcalRender(); return; }
  if (_hcalLoading) return;
  _hcalLoading = true;
  // Real controls (inert) plus a body as tall as the chart, so nothing jumps.
  el.innerHTML = `<div inert>${_hcalControlsHtml()}</div>
    <div class="hcal-body hcal-body-${_hcalMode} hcal-loading">${uiText("Loading calendar…")}</div>`;
  _statsTabThumbs(el, 'cal');
  api('GET', `/api/calendar-stats?days=365${_statsLangParam()}`)
    .then(d => { _hcalData = d; _hcalLoading = false; _hcalRender(); })
    .catch(err => {
      _hcalLoading = false;
      el.innerHTML = `<div class="hcal-loading">Calendar unavailable — ${
        (err && err.message) || 'failed to load stats'}. Restart the server?</div>`;
    });
}

// Force a refetch (e.g. after reviewing). Safe to call even if not mounted.
function invalidateHomeCalendar() { _hcalData = null; }

// ── Top-level render ────────────────────────────────────────────────────────
// Also used by the loading state, so it must not depend on _hcalData.
function _hcalControlsHtml() {
  const metricBtns = _HCAL_METRICS.map(m =>
    `<button class="hcal-seg-btn ${m.key === _hcalMetric ? 'active' : ''}"
             onclick="hcalSetMetric('${m.key}')">${uiText(m.label)}</button>`).join('');
  const modeBtns = [['heatmap', 'Heatmap'], ['graph', 'Graph']].map(([k, lbl]) =>
    `<button class="hcal-seg-btn ${k === _hcalMode ? 'active' : ''}"
             onclick="hcalSetMode('${k}')">${lbl}</button>`).join('');

  return `
    <div class="hcal-controls">
      <div class="hcal-seg hcal-seg-metric">${metricBtns}</div>
      <div class="hcal-seg hcal-seg-mode">${modeBtns}</div>
      ${_statsLangSegHtml()}
    </div>`;
}

function _hcalRender() {
  const el = document.getElementById('home-calendar');
  if (!el || !_hcalData) return;

  el.innerHTML = `
    ${_hcalControlsHtml()}
    <div class="hcal-body">${_hcalMode === 'heatmap' ? _hcalRenderHeatmap() : _hcalRenderGraph()}</div>
    <div class="hcal-detail" id="hcal-detail">${_hcalRenderDetail()}</div>`;
  _statsTabThumbs(el, 'cal');

  // Past metrics: newest data is at the right edge → scroll there. Future: keep left (today first).
  const wrap = el.querySelector('.hcal-heatmap-wrap, .hcal-graph-wrap');
  if (wrap) wrap.scrollLeft = (_hcalMetric === 'future') ? 0 : wrap.scrollWidth;
}

function hcalSetMetric(m) {
  _hcalMetric = m; localStorage.setItem('calMetric', m);
  _hcalSelectedDay = null; _hcalRender();
}
function hcalSetMode(m) {
  _hcalMode = m; localStorage.setItem('calMode', m); _hcalRender();
}

// ── Per-day value extraction ────────────────────────────────────────────────
// Returns {value, has} where value is null when there's nothing to show.
function _hcalDayValue(date) {
  if (_hcalMetric === 'future') {
    const f = _hcalData.future[date];
    return { value: f ? f.total : null, has: !!f };
  }
  const d = _hcalData.by_date[date];
  if (!d) return { value: null, has: false };
  if (_hcalMetric === 'retention') {
    // "Learned cards only" — count reviews in the review phase (state='review'),
    // matching the daily badge / Anki true retention. Learning steps excluded.
    const rv = d.review;
    return { value: rv.total > 0 ? rv.correct / rv.total : null, has: rv.total > 0 };
  }
  if (_hcalMetric === 'cards') {
    return { value: d.cards || 0, has: (d.cards || 0) > 0 };
  }
  if (_hcalMetric === 'time') {
    return { value: d.duration_ms || 0, has: (d.duration_ms || 0) > 0 };
  }
  return { value: null, has: false };
}

// Colour for a heatmap cell given its value and the window max.
function _hcalColor(value, has, max) {
  if (!has || value == null) return 'var(--hcal-empty)';
  if (_hcalMetric === 'retention') {
    // Almost all of Daniel's days fall in 80–90%, so concentrate the entire
    // colour contrast there: 80%→90% sweeps the full red→amber→green spectrum,
    // while everything below 80% / above 90% is compressed into a tiny near-red /
    // near-green band (so those extremes look "almost the same", as requested).
    let h;
    if (value >= 0.90) {
      h = 110 + Math.min(1, (value - 0.90) / 0.10) * 10;   // 110→120 (near-green)
    } else if (value <= 0.80) {
      h = Math.max(0, (value - 0.50) / 0.30) * 10;          // 0→10  (near-red)
    } else {
      h = 10 + ((value - 0.80) / 0.10) * 100;               // 10→110 (full sweep)
    }
    const l = 36 + Math.round(h / 120 * 16);                // darker red → brighter green
    return `hsl(${Math.round(h)}, 70%, ${l}%)`;
  }
  // count-like metrics: 4 intensity buckets
  const palettes = {
    cards:  ['#9be9a8', '#40c463', '#30a14e', '#216e39'],
    time:   ['#9be9a8', '#40c463', '#30a14e', '#216e39'],
    future: ['#b3c7ff', '#7aa2ff', '#4d7cff', '#2952cc'],
  };
  const pal = palettes[_hcalMetric] || palettes.cards;
  if (max <= 0) return pal[0];
  const frac = value / max;
  const idx = value <= 0 ? -1 : Math.min(pal.length - 1, Math.floor(frac * pal.length - 1e-9));
  return idx < 0 ? 'var(--hcal-empty)' : pal[Math.max(0, idx)];
}

// Window of dates for the current metric.
function _hcalWindow() {
  const today = _hcalParse(_hcalData.today);
  if (_hcalMetric === 'future') {
    return { start: today, end: _hcalAddDays(today, 90) };
  }
  return { start: _hcalAddDays(today, -364), end: today };
}

// ── Heatmap rendering ───────────────────────────────────────────────────────
function _hcalRenderHeatmap() {
  const { start, end } = _hcalWindow();

  // Window max for count metrics
  let max = 0;
  for (let d = new Date(start); d <= end; d = _hcalAddDays(d, 1)) {
    const { value, has } = _hcalDayValue(_hcalYmd(d));
    if (has && _hcalMetric !== 'retention') max = Math.max(max, value);
  }

  // Build padded day list, then chunk into weekly columns
  const cells = [];
  for (let i = 0; i < _hcalWeekday(start); i++) cells.push(null);
  for (let d = new Date(start); d <= end; d = _hcalAddDays(d, 1)) cells.push(_hcalYmd(d));
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));

  const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  let lastMonth = -1;
  const monthLabels = weeks.map(w => {
    const firstReal = w.find(c => c);
    if (!firstReal) return '<span class="hcal-month"></span>';
    const m = _hcalParse(firstReal).getMonth();
    const dom = _hcalParse(firstReal).getDate();
    if (m !== lastMonth && dom <= 7) { lastMonth = m; return `<span class="hcal-month">${MONTHS[m]}</span>`; }
    return '<span class="hcal-month"></span>';
  }).join('');

  const weekCols = weeks.map(w => {
    const days = w.map(date => {
      if (!date) return '<span class="hcal-day hcal-pad"></span>';
      const { value, has } = _hcalDayValue(date);
      const color = _hcalColor(value, has, max);
      const sel = date === _hcalSelectedDay ? ' hcal-sel' : '';
      return `<span class="hcal-day${sel}" style="background:${color}"
                onmouseenter="hcalShowTip(event,'${date}')" onmouseleave="hcalHideTip()"
                onclick="hcalSelectDay('${date}')"></span>`;
    }).join('');
    return `<span class="hcal-week">${days}</span>`;
  }).join('');

  return `
    <div class="hcal-heatmap-wrap">
      <div class="hcal-months">${monthLabels}</div>
      <div class="hcal-grid">${weekCols}</div>
      ${_hcalLegend(max)}
    </div>`;
}

function _hcalLegend(max) {
  if (_hcalMetric === 'retention') {
    return `<div class="hcal-legend">
      <span>≤80%</span>
      <span class="hcal-leg-sw" style="background:${_hcalColor(0.80, true, 1)}"></span>
      <span class="hcal-leg-sw" style="background:${_hcalColor(0.825, true, 1)}"></span>
      <span class="hcal-leg-sw" style="background:${_hcalColor(0.85, true, 1)}"></span>
      <span class="hcal-leg-sw" style="background:${_hcalColor(0.875, true, 1)}"></span>
      <span class="hcal-leg-sw" style="background:${_hcalColor(0.90, true, 1)}"></span>
      <span>90%+</span></div>`;
  }
  const unit = _hcalMetric === 'time' ? 'min' : _hcalMetric === 'future' ? 'due' : 'cards';
  return `<div class="hcal-legend"><span>${uiText("less")}</span>
    <span class="hcal-leg-sw" style="background:${_hcalColor(max * 0.1, true, max)}"></span>
    <span class="hcal-leg-sw" style="background:${_hcalColor(max * 0.4, true, max)}"></span>
    <span class="hcal-leg-sw" style="background:${_hcalColor(max * 0.7, true, max)}"></span>
    <span class="hcal-leg-sw" style="background:${_hcalColor(max, true, max)}"></span>
    <span>more (${unit})</span></div>`;
}

// ── Graph rendering (vertical bars, x = time along the long axis) ────────────
function _hcalRenderGraph() {
  const { end } = _hcalWindow();
  const span = _hcalMetric === 'future' ? 45 : 45;
  const start = _hcalMetric === 'future' ? _hcalParse(_hcalData.today) : _hcalAddDays(end, -(span - 1));
  const last  = _hcalMetric === 'future' ? _hcalAddDays(start, span - 1) : end;

  const items = [];
  let max = 0;
  for (let d = new Date(start); d <= last; d = _hcalAddDays(d, 1)) {
    const date = _hcalYmd(d);
    const { value, has } = _hcalDayValue(date);
    let v = 0;
    if (has) v = _hcalMetric === 'retention' ? value : value;
    if (_hcalMetric !== 'retention') max = Math.max(max, v);
    items.push({ date, value: v, has });
  }
  if (_hcalMetric === 'retention') max = 1;
  if (max <= 0) max = 1;

  const bars = items.map(it => {
    const h = it.has ? Math.max(2, Math.round(it.value / max * 100)) : 0;
    const color = it.has ? _hcalColor(it.value, it.has,
      _hcalMetric === 'retention' ? 1 : max) : 'var(--hcal-empty)';
    const sel = it.date === _hcalSelectedDay ? ' hcal-sel' : '';
    return `<span class="hcal-bar-col${sel}" onmouseenter="hcalShowTip(event,'${it.date}')"
              onmouseleave="hcalHideTip()" onclick="hcalSelectDay('${it.date}')">
              <span class="hcal-bar" style="height:${h}%;background:${color}"></span>
            </span>`;
  }).join('');

  const fmt = x => `${x.getMonth() + 1}/${x.getDate()}`;
  return `
    <div class="hcal-graph-wrap">
      <div class="hcal-graph">${bars}</div>
      <div class="hcal-graph-axis"><span>${fmt(start)}</span><span>${fmt(last)}</span></div>
    </div>`;
}

// ── Floating tooltip ────────────────────────────────────────────────────────
function _hcalTip() {
  let t = document.getElementById('hcal-tip');
  if (!t) { t = document.createElement('div'); t.id = 'hcal-tip'; t.className = 'hcal-tip'; document.body.appendChild(t); }
  return t;
}
// True only where a pointer can actually hover (mouse / trackpad). On a phone
// iOS synthesises mouseenter on tap but fires mouseleave only when some *other*
// element is tapped — and the tap itself rebuilds the grid (hcalSelectDay →
// _hcalRender), so the element that would have fired it no longer exists. The
// tooltip then hangs on <body> forever, over every view, and `pointer-events:
// none` means it cannot even be tapped away (#1137). Touch gets the click-
// through detail panel instead, which is the better answer there anyway.
function _hcalHoverCapable() {
  return !window.matchMedia || window.matchMedia('(hover: hover)').matches;
}

function hcalShowTip(ev, date) {
  if (!_hcalHoverCapable()) return;
  const t = _hcalTip();
  t.innerHTML = _hcalTipHtml(date);
  t.style.display = 'block';
  const r = ev.target.getBoundingClientRect();
  const tw = t.offsetWidth, th = t.offsetHeight;
  let left = r.left + r.width / 2 - tw / 2 + window.scrollX;
  left = Math.max(6, Math.min(left, window.innerWidth - tw - 6 + window.scrollX));
  let top = r.top + window.scrollY - th - 8;
  if (top < window.scrollY + 4) top = r.bottom + window.scrollY + 8;
  t.style.left = left + 'px';
  t.style.top = top + 'px';
}
function hcalHideTip() { const t = document.getElementById('hcal-tip'); if (t) t.style.display = 'none'; }

function _hcalFmtTime(ms) {
  const s = Math.round(ms / 1000);
  if (s < 60) return `${s}s`;
  return `${Math.floor(s / 60)}m${String(s % 60).padStart(2, '0')}s`;
}
function _hcalFmtRR(c, tot) { return tot > 0 ? Math.round(c / tot * 100) + '%' : '—'; }

function _hcalTipHtml(date) {
  const nice = _hcalParse(date).toLocaleDateString(undefined,
    { weekday: 'short', month: 'short', day: 'numeric' });

  if (_hcalMetric === 'future') {
    const f = _hcalData.future[date];
    if (!f) return `<div class="hcal-tip-date">${nice}</div><div class="hcal-tip-empty">${uiText("nothing scheduled")}</div>`;
    const cats = _hcalCats().map(c => `${c.zh} ${f.by_cat[c.key] || 0}`).join(' · ');
    return `<div class="hcal-tip-date">${nice}</div>
            <div class="hcal-tip-big">${f.total} scheduled</div>
            <div class="hcal-tip-cats">${cats}</div>`;
  }

  const d = _hcalData.by_date[date];
  if (!d || d.total === 0) return `<div class="hcal-tip-date">${nice}</div><div class="hcal-tip-empty">${uiText("no reviews")}</div>`;

  const head = `<div class="hcal-tip-big">${d.cards} cards · ${_hcalFmtRR(d.review.correct, d.review.total)} retention</div>`;
  const time = d.timed_count > 0
    ? `<div class="hcal-tip-sub">${_hcalFmtTime(d.duration_ms)} total · ${_hcalFmtTime(d.duration_ms / d.timed_count)}/card</div>`
    : '';
  const rows = _hcalCats().filter(c => d.by_cat[c.key]).map(c => {
    const cd = d.by_cat[c.key];
    const ph = `learning ${_hcalFmtRR(cd.learning.correct, cd.learning.total)}`;
    return `<div class="hcal-tip-row"><b>${c.zh}</b> ${cd.cards}c · ${_hcalFmtRR(cd.review.correct, cd.review.total)} <span class="hcal-tip-dim">(${ph})</span></div>`;
  }).join('');
  return `<div class="hcal-tip-date">${nice}</div>${head}${time}<div class="hcal-tip-rows">${rows}</div>`;
}

// ── Click → detail panel ────────────────────────────────────────────────────
function hcalSelectDay(date) {
  _hcalSelectedDay = (_hcalSelectedDay === date) ? null : date;
  _hcalRender();
}

function _hcalRenderDetail() {
  if (!_hcalSelectedDay) return '';
  const date = _hcalSelectedDay;
  const nice = _hcalParse(date).toLocaleDateString(undefined,
    { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' });

  if (_hcalMetric === 'future') {
    const f = _hcalData.future[date];
    const body = !f ? `<div class="hcal-tip-empty">${uiText("Nothing scheduled.")}</div>`
      : `<table class="hcal-tbl"><tr><th></th><th>${uiText("Scheduled")}</th></tr>${
          _hcalCats().map(c => `<tr><td>${c.zh} ${uiText(c.en)}</td><td>${f.by_cat[c.key] || 0}</td></tr>`).join('')
        }<tr class="hcal-tbl-total"><td>${uiText("Total")}</td><td>${f.total}</td></tr></table>`;
    return `<div class="hcal-detail-head">${nice}</div>${body}`;
  }

  const d = _hcalData.by_date[date];
  if (!d || d.total === 0) return `<div class="hcal-detail-head">${nice}</div><div class="hcal-tip-empty">${uiText("No reviews this day.")}</div>`;

  const catRows = _hcalCats().map(c => {
    const cd = d.by_cat[c.key];
    if (!cd) return `<tr><td>${c.zh} ${uiText(c.en)}</td><td>0</td><td>—</td><td>—</td><td>—</td></tr>`;
    const avg = cd.timed_count > 0 ? _hcalFmtTime(cd.duration_ms / cd.timed_count) : '—';
    const tot = cd.timed_count > 0 ? _hcalFmtTime(cd.duration_ms) : '—';
    return `<tr>
      <td>${c.zh} ${uiText(c.en)}</td>
      <td>${cd.cards}</td>
      <td>${_hcalFmtRR(cd.review.correct, cd.review.total)}</td>
      <td>${_hcalFmtRR(cd.learning.correct, cd.learning.total)}</td>
      <td>${avg} <span class="hcal-tip-dim">/ ${tot}</span></td>
    </tr>`;
  }).join('');

  const totAvg = d.timed_count > 0 ? _hcalFmtTime(d.duration_ms / d.timed_count) : '—';
  const totTot = d.timed_count > 0 ? _hcalFmtTime(d.duration_ms) : '—';
  return `
    <div class="hcal-detail-head">${nice}</div>
    <table class="hcal-tbl">
      <tr><th>${uiText("Category")}</th><th>${uiText("Cards")}</th><th>${uiText("Retention")}</th><th>${uiText("Learn")}</th><th>${uiText("Avg / Total")}</th></tr>
      ${catRows}
      <tr class="hcal-tbl-total">
        <td>${uiText("All")}</td><td>${d.cards}</td><td>${_hcalFmtRR(d.review.correct, d.review.total)}</td>
        <td>${_hcalFmtRR(d.learning.correct, d.learning.total)}</td>
        <td>${totAvg} <span class="hcal-tip-dim">/ ${totTot}</span></td>
      </tr>
    </table>`;
}

// ============================================================================
// Progress-page card-evolution chart (issue #321)
// Stacked area chart of card-state counts over time (New / Learning /
// Learnt / Relearn), with Listening / Creating / All views.
// ============================================================================

let _evoData = null;           // cached /api/card-evolution response
let _evoLoading = false;
let _evoView = localStorage.getItem('evoView') || 'all';
let _evoCalc = null;           // per-render geometry cache for tooltips

// Stack order: bottom → top. Colors from the shared colorblind-safe palette.
const _EVO_STATES = [
  { key: 'review',   label: 'Learnt',   color: _STATE_COLOR.review   },
  { key: 'relearn',  label: 'Relearn',  color: _STATE_COLOR.relearn  },
  { key: 'learning', label: 'Learning', color: _STATE_COLOR.learning },
  { key: 'new',      label: 'New',      color: _STATE_COLOR.new      },
];
const _EVO_ALL_VIEWS = [['listening', 'Listening'], ['reading', 'Reading'],
                        ['creating', 'Creating'], ['all', 'All']];
// Tabs for categories still switched on, plus All (#869). If the stored view
// points at a category that has since been disabled, fall back to 'all' —
// otherwise the chart stays permanently blank with no hint why.
function _evoViews() {
  const on = _enabledCategories();
  const views = _EVO_ALL_VIEWS.filter(([k]) => k === 'all' || on[k]);
  if (!views.some(([k]) => k === _evoView)) _evoView = 'all';
  return views;
}

function initHomeEvolution() {
  const el = document.getElementById('home-evolution');
  if (!el) return;
  if (_evoData) { _evoRender(); return; }
  if (_evoLoading) return;
  _evoLoading = true;
  el.innerHTML = `<div class="hcal-controls" inert><div class="hcal-seg">${
      _evoViews().map(([k, lbl]) => `<button class="hcal-seg-btn ${k === _evoView ? 'active' : ''}">${lbl}</button>`).join('')
    }</div>${_statsLangSegHtml()}<div class="evo-legend">${_evoLegendHtml()}</div></div>
    <div class="evo-chart-wrap hcal-loading">${uiText("Loading card evolution…")}</div>`;
  _statsTabThumbs(el, 'evo');
  api('GET', `/api/card-evolution?days=365${_statsLangParam()}`)
    .then(d => { _evoData = d; _evoLoading = false; _evoRender(); })
    .catch(err => {
      _evoLoading = false;
      el.innerHTML = `<div class="hcal-loading">Card evolution unavailable — ${
        (err && err.message) || 'failed to load stats'}.</div>`;
    });
}

// Force a refetch (e.g. after reviewing). Safe to call even if not mounted.
function invalidateHomeEvolution() { _evoData = null; }

function evoSetView(v) {
  _evoView = v; localStorage.setItem('evoView', v); _evoRender();
}

function _evoLegendHtml() {
  return _EVO_STATES.slice().reverse().map(s =>
    `<span class="evo-leg"><span class="hcal-leg-sw" style="background:${s.color}"></span>${uiText(s.label)}</span>`).join('');
}

// Sum the requested categories into one {state: [counts]} object.
function _evoSeries() {
  const n = _evoData.dates.length;
  const out = {};
  for (const s of _EVO_STATES) out[s.key] = new Array(n).fill(0);
  const cats = _evoView === 'all' ? Object.keys(_evoData.series) : [_evoView];
  for (const cat of cats) {
    const sr = _evoData.series[cat];
    if (!sr) continue;
    for (const s of _EVO_STATES) {
      const arr = sr[s.key] || [];
      for (let i = 0; i < n; i++) out[s.key][i] += arr[i] || 0;
    }
  }
  return out;
}

function _evoRender() {
  const el = document.getElementById('home-evolution');
  if (!el || !_evoData) return;

  // Resolve the tab list first: it also repairs a stored _evoView pointing at a
  // now-disabled category, and _evoSeries() below reads _evoView (#869).
  const views = _evoViews();
  const sr = _evoSeries();
  const allDates = _evoData.dates;
  const totalsAll = allDates.map((_, i) =>
    _EVO_STATES.reduce((a, s) => a + sr[s.key][i], 0));

  // Trim leading days before the first card existed (young collections)
  let first = totalsAll.findIndex(t => t > 0);
  if (first < 0) first = 0;
  first = Math.max(0, first - 1);
  const dates = allDates.slice(first);
  const series = {};
  for (const s of _EVO_STATES) series[s.key] = sr[s.key].slice(first);
  const n = dates.length;

  const W = 730, H = 190, PAD_T = 10, PAD_B = 2;
  let ymax = Math.max(1, ...totalsAll);
  const step = ymax > 200 ? 100 : ymax > 50 ? 25 : 10;
  ymax = Math.ceil(ymax / step) * step;

  const x = i => (i / Math.max(1, n - 1)) * W;
  const y = v => PAD_T + (1 - v / ymax) * (H - PAD_T - PAD_B);

  let lower = new Array(n).fill(0);
  const layers = _EVO_STATES.map(s => {
    const upper = lower.map((v, i) => v + series[s.key][i]);
    const top = upper.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
    const bot = lower.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).reverse();
    const pts = `${top.join(' ')} ${bot.join(' ')}`;
    lower = upper;
    return `<polygon points="${pts}" fill="${s.color}" fill-opacity="0.8"/>`;
  }).join('');

  const grid = [0.25, 0.5, 0.75, 1].map(f =>
    `<line x1="0" y1="${y(ymax * f).toFixed(1)}" x2="${W}" y2="${y(ymax * f).toFixed(1)}"
           stroke="var(--border)" stroke-width="0.6"/>`).join('');
  const ylabels = [0.5, 1].map(f =>
    `<span class="evo-ylabel" style="top:${(y(ymax * f) / H * 100).toFixed(2)}%">${
      Math.round(ymax * f)}</span>`).join('');

  const viewBtns = views.map(([k, lbl]) =>
    `<button class="hcal-seg-btn ${k === _evoView ? 'active' : ''}"
             onclick="evoSetView('${k}')">${lbl}</button>`).join('');
  const legend = _evoLegendHtml();

  const fmt = d => { const [, m, dd] = d.split('-'); return `${+m}/${+dd}`; };

  _evoCalc = { dates, series, n };

  el.innerHTML = `
    <div class="hcal-controls">
      <div class="hcal-seg">${viewBtns}</div>
      ${_statsLangSegHtml()}
      <div class="evo-legend">${legend}</div>
    </div>
    <div class="evo-chart-wrap">
      ${ylabels}
      <svg class="evo-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"
           onmousemove="evoMove(event)" onmouseleave="evoLeave()">
        ${grid}${layers}
        <line id="evo-cursor" x1="0" y1="0" x2="0" y2="${H}"
              stroke="var(--text)" stroke-width="0.8" style="display:none"/>
      </svg>
      <div class="hcal-graph-axis"><span>${fmt(dates[0])}</span><span>${fmt(dates[n - 1])}</span></div>
    </div>`;
  _statsTabThumbs(el, 'evo');
}

function evoMove(ev) {
  if (!_evoCalc || !_hcalHoverCapable()) return;
  const svg = ev.currentTarget;
  const r = svg.getBoundingClientRect();
  const { dates, series, n } = _evoCalc;
  const i = Math.max(0, Math.min(n - 1,
    Math.round((ev.clientX - r.left) / r.width * (n - 1))));

  const cursor = svg.querySelector('#evo-cursor');
  if (cursor) {
    const cx = (i / Math.max(1, n - 1)) * 730;
    cursor.setAttribute('x1', cx); cursor.setAttribute('x2', cx);
    cursor.style.display = '';
  }

  const nice = _hcalParse(dates[i]).toLocaleDateString(undefined,
    { weekday: 'short', month: 'short', day: 'numeric' });
  let total = 0;
  const rows = _EVO_STATES.slice().reverse().map(s => {
    const v = series[s.key][i];
    total += v;
    return `<div class="hcal-tip-row"><span class="hcal-leg-sw" style="background:${
      s.color};margin-right:5px"></span>${uiText(s.label)}: <b>${v}</b></div>`;
  }).join('');

  const t = _hcalTip();
  t.innerHTML = `<div class="hcal-tip-date">${nice}</div>
                 <div class="hcal-tip-big">${total} cards</div>${rows}`;
  t.style.display = 'block';
  let left = ev.pageX - t.offsetWidth / 2;
  left = Math.max(6, Math.min(left, window.scrollX + window.innerWidth - t.offsetWidth - 6));
  let top = ev.pageY - t.offsetHeight - 14;
  if (top < window.scrollY + 4) top = ev.pageY + 14;
  t.style.left = left + 'px';
  t.style.top = top + 'px';
}

function evoLeave() {
  hcalHideTip();
  const cursor = document.getElementById('evo-cursor');
  if (cursor) cursor.style.display = 'none';
}
