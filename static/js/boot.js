
// ── Boot ─────────────────────────────────────────────────────────────────────
// T42: the account check comes first, so nothing starts on another account's
// browser state (it may reload the page once after wiping that state).
(async () => {
await initAccountState();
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
// T61: after a reload or a phone wake-up, go back into the interrupted review session.
loadDecks().then(() => resumeReviewIfInterrupted());
_startTasksPolling();
_syncShortcutTitles();
initHeaderSearch();
})();
