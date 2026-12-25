// Only one dialog visible at a time (#1943, "never nest modals"). The open/close
// functions stay as they are (style.display, or class `open` on #modal-overlay);
// this file watches the overlays and hides every dialog but the newest one:
// .dialog-parent (hidden by CSS) on the ones below, .dialog-child on the top one.

// [overlay id, box id]
const DIALOG_REGISTRY = [
  ['modal-overlay', 'modal-overlay'],
  ['edit-modal-overlay', 'edit-modal'],
  ['setup-modal-overlay', 'setup-modal'],
  ['all-start-modal-overlay', 'all-start-modal'],
  ['story-choice-modal-overlay', 'story-choice-modal'],
  ['unfinished-modal-overlay', 'unfinished-modal'],
  ['cost-modal-overlay', 'cost-modal'],
  ['wd-popup-overlay', 'view-word-detail'],   // the box is also a normal page
  ['logs-modal-overlay', 'logs-modal'],
  ['sync-modal-overlay', 'sync-modal'],
  ['add-word-overlay', 'add-word-modal'],
  ['dict-result-overlay', 'dict-result-modal'],
  ['import-modal-overlay', 'import-modal'],
  ['conflict-modal-overlay', 'conflict-modal'],
  ['yaml-edit-overlay', 'yaml-edit-modal'],
  ['prompt-modal-overlay', 'prompt-modal'],
  ['kahneman-examples-overlay', 'kahneman-examples-modal'],
  ['reasoning-overlay', 'reasoning-modal'],
  ['hanzi-regen-modal-overlay', 'hanzi-regen-modal'],
  ['hanzi-edit-modal-overlay', 'hanzi-edit-modal'],
  ['trash-modal-overlay', 'trash-modal'],
  ['story-error-overlay', 'story-error-modal'],
  ['story-modal-overlay', 'story-modal'],
  ['add-to-deck-modal-overlay', 'add-to-deck-modal'],
  ['fsrs-inspector-overlay', 'fsrs-inspector-overlay'],
];
// Overlays created at runtime and appended to <body> (box = the overlay).
const DIALOG_DYNAMIC = '.cost-prompt-overlay, .regen-preview-overlay, .sheet-scrim, .confirm-word-overlay';

// Pure: closed entries drop out (anywhere in the stack), new ones go on top.
function dialogStackSync(prevStack, openIds) {
  const open = new Set(openIds);
  const stack = prevStack.filter(id => open.has(id));
  for (const id of openIds) if (!stack.includes(id)) stack.push(id);
  return stack;
}

// Pure: which classes the entry `id` gets in this stack.
function dialogStackRole(stack, id) {
  const i = stack.indexOf(id);
  return {
    parent: i >= 0 && i < stack.length - 1,
    child: i > 0 && i === stack.length - 1,
  };
}

const _dlgEntries = [];       // { overlay, boxId, opener }
let _dlgStack = [];           // entries, newest last
let _dlgObserver = null;
let _dlgFocusFrom = null;     // element focus came from, last time it moved

function _dlgBox(entry) {
  return entry.boxId ? document.getElementById(entry.boxId) : entry.overlay;
}

function _dlgSetClass(el, name, on) {
  // Compare first: every class write would re-trigger the observer.
  if (el && el.classList.contains(name) !== on) el.classList.toggle(name, on);
}

function _dlgIsShown(el) {
  if (!el || !el.getClientRects().length || getComputedStyle(el).visibility === 'hidden') return false;
  // Inside a dialog that is fading out (#1951) it still has a box, but is gone.
  for (let n = el; n; n = n.parentElement) {
    if (n.style?.display === 'none' || n.classList?.contains('is-leaving')) return false;
    if (n.id === 'modal-overlay' && !n.classList.contains('open')) return false;
  }
  return true;
}

function _dlgRestoreFocus(opener) {
  const active = document.activeElement;
  // Leave it alone if some code already focused something visible.
  if (active && active !== document.body && _dlgIsShown(active)) return;
  // Keys must not reach a control of the dialog that is still fading out.
  if (active && active !== document.body) active.blur?.();
  if (!opener || opener === document.body || !opener.isConnected || !_dlgIsShown(opener)) return;
  // Outside any dialog, don't refocus a text field: on phones that pops the keyboard.
  if (!_dlgStack.length && opener.matches('textarea, input:not([type=checkbox]):not([type=radio])')) return;
  opener.focus({ preventScroll: true });
}

function dialogSync() {
  const open = _dlgEntries.filter(e => e.overlay.isConnected && dialogIsOpen(e.overlay));
  const prev = _dlgStack;
  const next = dialogStackSync(prev, open);
  const removed = prev.filter(e => !next.includes(e));
  const added = next.filter(e => !prev.includes(e));
  if (!removed.length && !added.length) return;
  _dlgStack = next;

  const closedTop = prev.length && removed.includes(prev[prev.length - 1]) ? prev[prev.length - 1] : null;
  for (const entry of added) {
    let opener = document.activeElement;
    if (opener && (entry.overlay.contains(opener) || _dlgBox(entry)?.contains(opener))) opener = _dlgFocusFrom;
    // One dialog replaced another in the same step: keep the original opener.
    entry.opener = closedTop ? closedTop.opener : opener;
  }
  for (const entry of [...removed, ...next]) {
    const role = dialogStackRole(next, entry);
    for (const el of [entry.overlay, _dlgBox(entry)]) {
      _dlgSetClass(el, 'dialog-parent', role.parent);
      _dlgSetClass(el, 'dialog-child', role.child);
    }
  }
  if (closedTop && !added.length) _dlgRestoreFocus(closedTop.opener);
}

// Overlay id of the top dialog, or null.
function dialogTopId() {
  dialogSync();
  const top = _dlgStack[_dlgStack.length - 1];
  return top?.overlay.id || null;
}

// Esc with stacked dialogs: close only the top one. Returns true if the key is
// used up (also for overlays that have their own Esc listener).
function dialogCloseTopChild() {
  dialogSync();
  if (_dlgStack.length < 2) return false;
  const close = {
    'modal-overlay': () => closeModal(),
    'edit-modal-overlay': () => closeEditCard(),
    'setup-modal-overlay': () => cancelStorySetup(),
    'all-start-modal-overlay': () => closeAllStartChoice(),
    'story-choice-modal-overlay': () => _storyChoiceCancel(),
    'unfinished-modal-overlay': () => closeUnfinishedModal(),
    'cost-modal-overlay': () => closeCostModal(),
    'wd-popup-overlay': () => closeWordDetailPopup(),
    'logs-modal-overlay': () => closeLogsViewer(),
    'sync-modal-overlay': () => closeSyncPopup(),
    'add-word-overlay': () => closeAddWordModal(),
    'dict-result-overlay': () => closeDictResultModal(),
    'import-modal-overlay': () => closeImportModal(),
    'conflict-modal-overlay': () => closeConflictModal(),
    'yaml-edit-overlay': () => closeYamlEdit(),
    'prompt-modal-overlay': () => cancelPromptModal(),
    'kahneman-examples-overlay': () => closeKahnemanExamples(),
    'reasoning-overlay': () => closeReasoning(),
    'hanzi-regen-modal-overlay': () => closeHanziRegenModal(),
    'hanzi-edit-modal-overlay': () => closeHanziEditModal(),
    'trash-modal-overlay': () => closeTrash(),
    'story-modal-overlay': () => closeStoryModal(),
    'add-to-deck-modal-overlay': () => closeAddToDeckModal(),
    'fsrs-inspector-overlay': () => closeFsrsInspector(),
    'cost-prompt-overlay': () => closeCostPrompt(),
    'prompt-editor-overlay': () => closePromptEditor(),
    'regen-preview-overlay': () => _closeRegenPreviewModal(),
  }[_dlgStack[_dlgStack.length - 1].overlay.id];
  // No closer (story error, sheets, word confirm): never close the hidden parent.
  if (close) close();
  return true;
}

function _dlgRegister(overlay, boxId) {
  _dlgEntries.push({ overlay, boxId: boxId === overlay.id ? null : boxId, opener: null });
  _dlgObserver.observe(overlay, { attributes: true, attributeFilter: ['style', 'class'] });
}

function _dlgInit() {
  _dlgObserver = new MutationObserver(dialogSync);
  for (const [overlayId, boxId] of DIALOG_REGISTRY) {
    const overlay = document.getElementById(overlayId);
    if (!overlay) continue;
    _dlgRegister(overlay, boxId);
    // Enter/leave styles (motion.css). The word-detail box is also a normal
    // page, so it is animated under body.wd-popup instead.
    overlay.classList.add('dlg-overlay');
    if (boxId !== overlayId && boxId !== 'view-word-detail') document.getElementById(boxId)?.classList.add('dlg-box');
  }
  const isDialog = node => node.nodeType === 1 && node.matches(DIALOG_DYNAMIC);
  new MutationObserver(records => {
    for (const record of records) {
      for (const node of record.addedNodes) if (isDialog(node)) _dlgRegister(node, null);
      for (const node of record.removedNodes) {
        const i = _dlgEntries.findIndex(e => e.overlay === node);
        if (i >= 0) _dlgEntries.splice(i, 1);
      }
    }
    dialogSync();
  }).observe(document.body, { childList: true });
  document.addEventListener('focusin', e => { _dlgFocusFrom = e.relatedTarget; }, true);
  dialogSync();
}

// Dialog markup partly follows the script tags, so wait for the whole page.
if (typeof document !== 'undefined') document.addEventListener('DOMContentLoaded', _dlgInit);
