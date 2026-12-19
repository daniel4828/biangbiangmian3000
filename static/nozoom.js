// Kein versehentliches Doppeltipp-Zoomen. Pinch-Zoom bleibt erlaubt
// (Barrierefreiheit, T60 / #1748): nur Doppeltipp-Zoom wird per touch-action
// abgeschaltet. Seiten, die noch user-scalable=no im Viewport-Meta tragen,
// bleiben davon unberührt, bis sie umgestellt sind.
(function () {
  document.documentElement.style.touchAction = 'manipulation';
})();
