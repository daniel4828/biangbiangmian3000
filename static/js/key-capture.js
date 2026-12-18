
// Key capture for the settings screen (settings.js renders the buttons that call
// these). Moved verbatim out of knowledge-detail.js (#1748, T07).
// State (_capturingAction, _settingsMsg) lives in settings.js; the keymap itself
// (_keymap, KEYMAP_*, _saveKeymap, _keyLabel, _scopeSet, _scopeDisplayName) in app.js.
function startKeyCapture(id) {
  _capturingAction = id; _settingsMsg = ''; renderSettings();
}
function resetKeymapAction(id) {
  _keymap[id] = KEYMAP_DEFAULTS[id]; _saveKeymap();
  _capturingAction = null; _settingsMsg = ''; renderSettings();
}
function clearKeymapAction(id) {
  _keymap[id] = null; _saveKeymap();
  _capturingAction = null; _settingsMsg = ''; renderSettings();
}
function resetKeymapAll() {
  _keymap = { ...KEYMAP_DEFAULTS }; _saveKeymap();
  _capturingAction = null; _settingsMsg = ''; renderSettings();
}
// Capture-phase listener: grabs the next keypress while rebinding,
// before the global review handler can act on it.
function _settingsKeydown(e) {
  if (!_capturingAction) return;
  e.preventDefault(); e.stopPropagation();
  const id = _capturingAction;
  // A modifier pressed on its own fires its own keydown first (#885): holding
  // Shift to type 'W' sends {key:'Shift'} before {key:'W'}. Taking that first
  // event as the binding ended the capture before the real key ever arrived —
  // Shift+X combos were simply unbindable. Ignore them and keep capturing.
  if (KEYMAP_MODIFIER_KEYS.includes(e.key)) return;
  if (e.key === 'Escape') { _capturingAction = null; _settingsMsg = ''; renderSettings(); return; }
  if (e.key === 'Backspace' || e.key === 'Delete') {
    _keymap[id] = null; _saveKeymap();
    _capturingAction = null; _settingsMsg = ''; renderSettings(); return;
  }
  // Shift is allowed (it's how you type 'D', 'C', 'F', etc.) — only Ctrl/Cmd/Alt
  // combos are rejected, since those are reserved for fixed app-wide shortcuts.
  if (e.ctrlKey || e.metaKey || e.altKey) {
    _settingsMsg = 'Press a key without Ctrl, Cmd or Alt.'; renderSettings(); return;
  }
  const key = e.key;
  if (KEYMAP_RESERVED.includes(key)) {
    _settingsMsg = `"${_keyLabel(key)}" is reserved and can't be reassigned.`; renderSettings(); return;
  }
  const action = KEYMAP_ACTIONS.find(a => a.id === id);
  const mySet = _scopeSet(action ? action.scope : id);
  const clash = KEYMAP_ACTIONS.find(a => {
    if (a.id === id || _keymap[a.id] !== key) return false;
    const otherSet = _scopeSet(a.scope);
    for (const v of mySet) if (otherSet.has(v)) return true;
    return false;
  });
  if (clash) {
    _settingsMsg = `"${_keyLabel(key)}" is already used by "${clash.label}" (${_scopeDisplayName(clash.scope)}).`;
    renderSettings(); return;
  }
  _keymap[id] = key; _saveKeymap();
  _capturingAction = null; _settingsMsg = ''; renderSettings();
}
document.addEventListener('keydown', _settingsKeydown, true);
