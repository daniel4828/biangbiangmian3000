// ── Inline view loader (#1775) ───────────────────────────────────────────────
// Instead of the full-screen loading page (which also flips the tab bar to
// "Learn"), a view is shown at once and an overlay inside it says WHAT is
// loading and, when known, how far along it is. The rest of the app stays
// clickable.

// Navigation tickets: every open* function takes one at its start. A later
// open* call invalidates the earlier ones, so a slow load never yanks the user
// back to a screen they have already left.
let _viewTicket = 0;
function viewTicket() { return ++_viewTicket; }
function viewTicketLive(t) { return t === _viewTicket; }

function _fmtNum(n) { return Number(n).toLocaleString('en-US'); }

// Clickable rows are divs with data-row: Enter/Space on the row itself clicks it.
// Capture + stopPropagation so the global shortcuts don't fire as well (#1943).
if (typeof document !== 'undefined' && document.addEventListener) {
  document.addEventListener('keydown', e => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (!e.target?.hasAttribute?.('data-row')) return;
    e.preventDefault();
    e.stopPropagation();
    if (!e.repeat) e.target.click();
  }, true);
}

// Returns a token {label(text), progress(done,total,unit), error(msg,retry), done()}.
// A newer viewLoaderShow() on the same view replaces the token: the older one's
// done()/error() then do nothing, so an abandoned load can't tear down the
// overlay of the load that superseded it.
function viewLoaderShow(viewName, label) {
  const view = document.getElementById(`view-${viewName}`);
  if (!view) throw new Error(`viewLoaderShow: no view "${viewName}"`);
  let el = view.querySelector(':scope > .view-loader');
  if (!el) {
    el = document.createElement('div');
    el.className = 'view-loader';
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.innerHTML =
      '<div class="spinner"></div>' +
      '<div class="vl-label"></div>' +
      '<div class="vl-bar" style="display:none"><div class="vl-bar-fill"></div></div>' +
      '<div class="vl-sub"></div>' +
      `<button class="vl-retry" style="display:none">${uiText("Retry")}</button>`;
    view.appendChild(el);
  }
  view.classList.add('view-loading-on');
  const $ = sel => el.querySelector(sel);
  $('.spinner').style.display = '';
  $('.vl-bar').style.display = 'none';
  $('.vl-sub').textContent = '';
  $('.vl-retry').style.display = 'none';
  $('.vl-label').textContent = label || 'Loading…';
  el.classList.remove('vl-error');
  const tok = {
    label(text) { if (view._vlTok === tok) $('.vl-label').textContent = text; },
    progress(done, total, unit) {
      if (view._vlTok !== tok) return;
      const pct = total > 0 ? Math.min(100, Math.round(done / total * 100)) : 0;
      $('.vl-bar').style.display = '';
      $('.vl-bar-fill').style.width = pct + '%';
      $('.vl-sub').textContent = `${_fmtNum(done)} / ${_fmtNum(total)}${unit ? ' ' + unit : ''}`;
    },
    // Keep the overlay up, but say what failed and offer a retry.
    error(msg, retry) {
      if (view._vlTok !== tok) return;
      el.classList.add('vl-error');
      $('.spinner').style.display = 'none';
      $('.vl-bar').style.display = 'none';
      $('.vl-sub').textContent = '';
      $('.vl-label').textContent = msg;
      const btn = $('.vl-retry');
      btn.style.display = '';
      btn.onclick = () => retry();
    },
    done() {
      if (view._vlTok !== tok) return;
      view._vlTok = null;
      view.classList.remove('view-loading-on');
      el.remove();
    },
  };
  view._vlTok = tok;
  return tok;
}
