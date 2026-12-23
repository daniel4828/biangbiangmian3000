package eu.danielschreiber.biang

/** Injected after every page load; the window flag makes it idempotent. */
const val PAGE_SCRIPT = """
(function () {
  var app = window.BiangNative;
  if (!app || window.__biangApp) return;
  window.__biangApp = true;

  // Pull-to-refresh only for a one-finger swipe on the page itself, scrolled to the top.
  document.addEventListener('touchstart', function (e) {
    var allowed = e.touches.length === 1;
    var el = e.target;
    while (allowed && el && el !== document.body && el !== document.documentElement) {
      if (el.nodeType === 1) {
        var style = getComputedStyle(el);
        var tag = el.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable ||
            style.position === 'fixed' ||
            ((style.overflowY === 'auto' || style.overflowY === 'scroll') &&
             el.scrollHeight > el.clientHeight)) {
          allowed = false;
        }
      }
      el = el.parentNode;
    }
    var root = document.scrollingElement;
    if (root && root.scrollTop > 0) allowed = false;
    app.setPull(allowed);
  }, { capture: true, passive: true });

  // System bars follow the theme colour (static/theme.js keeps it current).
  var meta = document.querySelector('meta[name="theme-color"]:not([media])');
  if (meta) {
    var send = function () { app.setBar(meta.getAttribute('content') || ''); };
    send();
    new MutationObserver(send).observe(meta, { attributes: true, attributeFilter: ['content'] });
  }

  // The page plays through off-DOM Audio objects, so watch play() itself.
  var proto = HTMLMediaElement.prototype;
  var play = proto.play;
  proto.play = function () {
    var el = this;
    window.__biangAudio = el;
    if (!el.__biangWatched) {
      el.__biangWatched = true;
      el.addEventListener('playing', function () { app.setPlaying(true); });
      ['pause', 'ended', 'emptied', 'error'].forEach(function (name) {
        el.addEventListener(name, function () { app.setPlaying(false); });
      });
    }
    return play.apply(el, arguments);
  };
})();
"""
