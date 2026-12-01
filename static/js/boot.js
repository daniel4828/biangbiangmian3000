
// ── Boot ─────────────────────────────────────────────────────────────────────
// Index 0 of the nav history (#1009). Without a state object on the entry the
// app starts from, the first popstate would arrive with `null` and we could
// not tell "back to the start" from "some other page's entry".
history.replaceState({ navIdx: 0 }, '');
_updateBackBtn();

// Hash direct-link (#480, feed layer #502, generalized to video/article #653):
// if the URL already points at a knowledge item (link from an email/Signal
// message) or feed, open it straight away instead of the deck list. The
// feed-id form must be checked first — it also matches the plain item-detail
// form's prefix. Both the legacy #podcast-* and new #knowledge-* hash shapes
// are recognized (see _openKnowledgeFromHash).
if (/^#(?:podcast|knowledge)-feed-\d+$/.test(location.hash)
    || /^#(?:podcast|knowledge)-\d+$/.test(location.hash)
    || /^#knowledge-(?:podcast|video|reel|article|newsletter|audiobook)$/.test(location.hash)) {
  _openKnowledgeFromHash();
  // Consume the hash: a direct link is a one-shot instruction to open one
  // thing, not a sticky location. Leaving it in the address bar made every
  // later reload land back in the knowledge base instead of the home screen
  // (#792) — the whole reason nothing in the app writes a hash any more.
  history.replaceState(history.state, '', location.pathname + location.search);
} else {
  loadDecks();
}
_startTasksPolling();
_syncShortcutTitles();
initHeaderSearch();
