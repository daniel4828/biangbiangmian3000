
// ── Boot ─────────────────────────────────────────────────────────────────────
// T42: the account check comes first, so nothing starts on another account's
// browser state (it may reload the page once after wiping that state).
(async () => {
await initAccountState();
// #1826: service worker (static + audio cache), fire-and-forget: never blocks boot.
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(e => console.warn('service worker not registered', e));
if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
// #1821: show the last deck list right away (account state is settled now);
// loadDecks() below refreshes it in place.
try { showHomeFromCache(); } catch (e) { console.warn('cached home not shown', e); }
// Index 0 of the nav history (#1009). Without a state object on the entry the
// app starts from, the first popstate would arrive with `null` and we could
// not tell "back to the start" from "some other page's entry".
history.replaceState({ navIdx: 0 }, '');
_updateBackBtn();

// Old bookmarks / mail links (#podcast-*, #knowledge-*) point at screens that
// were removed (#1748): drop the stale hash and land on the home screen.
if (/^#(?:podcast|knowledge)-/.test(location.hash)) {
  history.replaceState(history.state, '', location.pathname + location.search);
}
// T62: a new member's empty account starts with the 3-step onboarding instead of the
// home screen (the owner and single-user mode never get it, the server decides).
let onboarding = false;
try {
  onboarding = await maybeStartOnboarding();
} catch (e) {
  // Not knowing is not a reason to block the app: show the home screen.
  console.error('onboarding check failed', e);
}
// T61: after a reload or a phone wake-up, go back into the interrupted review session.
if (!onboarding) loadDecks().then(() => resumeReviewIfInterrupted());
_startTasksPolling();
_syncShortcutTitles();
initHeaderSearch();
})();
