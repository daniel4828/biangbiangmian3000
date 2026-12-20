// No zoom anywhere in the app (#1777, Daniel: "jeglichen Zoom deaktivieren").
// The viewport meta carries user-scalable=no, but iOS Safari ignores it for
// pinch, so pinch gestures are cancelled here too; touch-action: manipulation
// switches off double-tap zoom.
(function () {
  document.documentElement.style.touchAction = 'manipulation';
  const stop = e => e.preventDefault();
  // iOS: pinch fires gesturestart/gesturechange (Safari-only events).
  document.addEventListener('gesturestart', stop, { passive: false });
  document.addEventListener('gesturechange', stop, { passive: false });
  // Everyone else: two fingers on the screen = pinch.
  document.addEventListener('touchmove', e => { if (e.touches.length > 1) e.preventDefault(); }, { passive: false });
  // Desktop trackpad pinch arrives as ctrl+wheel.
  document.addEventListener('wheel', e => { if (e.ctrlKey) e.preventDefault(); }, { passive: false });
})();
