// These pages run without the settings and boot scripts of the main app.
function uiLanguage() { return document.documentElement.lang; }
const standaloneReady = localizeShell(fetch('/api/ui-language')
  .then(response => {
    if (!response.ok) throw new Error('HTTP ' + response.status);
    return response.json();
  })
  .then(({language}) => { document.documentElement.lang = language === 'en' ? 'en' : 'de'; })
  .catch(error => {
    console.warn('Could not load interface language', error);
    document.documentElement.lang = 'de';
  }));
