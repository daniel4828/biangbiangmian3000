/* #1271：在样式表加载前应用主题，避免深色页面先闪白。 */
(() => {
  const root = document.documentElement;
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  let choice = 'system';
  try {
    const saved = localStorage.getItem('theme');
    if (['system', 'light', 'dark'].includes(saved)) choice = saved;
  } catch (_) { /* 浏览器禁用存储时，当前页面仍然可以切换主题。 */ }
  // Stil (Paper/Classic/Jade/Bold): Gerätesetting, unabhängig von hell/dunkel.
  const STYLES = ['paper', 'classic', 'jade', 'bold'];
  const BAR_COLORS = {
    paper: ['#f6f1e7', '#1c1814'],
    classic: ['#f1f5f9', '#141b24'],
    jade: ['#ffffff', '#0f1815'],
    bold: ['#f3f0ff', '#16122b'],
  };
  let style = 'paper';
  try {
    const savedStyle = localStorage.getItem('uiStyle');
    if (STYLES.includes(savedStyle)) style = savedStyle;
  } catch (_) { /* Speicher gesperrt: Standardstil. */ }
  const apply = () => {
    const resolved = choice === 'system' ? (media.matches ? 'dark' : 'light') : choice;
    root.dataset.theme = resolved;
    root.dataset.style = style;
    root.style.colorScheme = resolved;
    // Fensterleiste (PWA/Browser) an die Seitenfarbe anpassen.
    let meta = document.querySelector('meta[name="theme-color"]:not([media])');
    if (!meta) {
      meta = document.createElement('meta');
      meta.name = 'theme-color';
      document.head.appendChild(meta);
    }
    meta.content = BAR_COLORS[style][resolved === 'dark' ? 1 : 0];
  };
  apply();
  const onSystemChange = () => { if (choice === 'system') apply(); };
  if (media.addEventListener) media.addEventListener('change', onSystemChange);
  else if (media.addListener) media.addListener(onSystemChange);
  // #1323：选择器搬到设置页（app.js 渲染），这里只暴露读写接口。
  window.getThemeChoice = () => choice;
  window.setThemeChoice = (value) => {
    choice = ['system', 'light', 'dark'].includes(value) ? value : 'system';
    try { localStorage.setItem('theme', choice); } catch (_) { /* 保留当前页面的选择。 */ }
    apply();
  };
  window.getStyleChoice = () => style;
  window.setStyleChoice = (value) => {
    style = STYLES.includes(value) ? value : 'paper';
    try { localStorage.setItem('uiStyle', style); } catch (_) { /* Auswahl bleibt für diese Seite. */ }
    apply();
  };
})();
