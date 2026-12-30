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

  // System bars take the colours at the top and bottom edge of the page, so a bottom bar
  // reaches the edge of the screen. Only the page and fixed or sticky parts count: content
  // scrolling past the edge must not change the bars. Translucent layers are blended.
  var pen = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  var counts = function (el) {
    if (el === document.body || el === document.documentElement) return true;
    for (; el; el = el.parentElement) {
      var position = getComputedStyle(el).position;
      if (position === 'fixed' || position === 'sticky') return true;
    }
    return false;
  };
  var colorAt = function (y, fraction = 0.5) {
    var hit = document.elementsFromPoint(innerWidth * fraction, y);
    pen.clearRect(0, 0, 1, 1);
    for (var i = hit.length - 1; i >= 0; i--) {
      if (!counts(hit[i])) continue;
      pen.fillStyle = getComputedStyle(hit[i]).backgroundColor;
      pen.fillRect(0, 0, 1, 1);
    }
    var c = pen.getImageData(0, 0, 1, 1).data;
    if (c[3] !== 255) return '';
    return '#' + [c[0], c[1], c[2]].map(function (n) { return n.toString(16).padStart(2, '0'); }).join('');
  };
  var last = '';
  var timer = 0;
  var report = function () {
    timer = 0;
    if (document.hidden) return;
    var top = colorAt(1);
    // Ignore a single button at the centre of the bottom edge.
    var bottom = colorAt(innerHeight - 1);
    var left = colorAt(innerHeight - 1, 0.25);
    if (left && left !== bottom && left === colorAt(innerHeight - 1, 0.75)) bottom = left;
    if (!top || !bottom || top + bottom === last) return;
    last = top + bottom;
    app.setBars(top, bottom);
  };
  var soon = function () { timer = timer || setTimeout(report, 60); };
  new MutationObserver(soon).observe(document.documentElement, {
    subtree: true, childList: true, attributes: true,
    attributeFilter: ['class', 'style', 'hidden', 'data-theme', 'data-style', 'data-view'],
  });
  ['resize', 'visibilitychange', 'transitionend', 'animationend'].forEach(function (name) { addEventListener(name, soon, true); });
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', soon);
  report();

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
