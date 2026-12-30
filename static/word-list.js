// Standalone /dict page. Keep edits in memory until the user confirms.
(() => {
  const el = key => document.getElementById('list-' + key);
  const dialog = el('dialog'), next = el('next'), target = el('lang');
  const status = el('status'), all = el('all'), input = el('text');
  let preview, busy = false;

  function selected() {
    return preview.cards.filter((_, i) => el('cards').children[i].querySelector('input').checked);
  }

  function refresh() {
    el('entry').hidden = !!preview;
    el('review').hidden = el('day').hidden = el('back').hidden = !preview;
    for (const id of ['entry', 'review', 'day', 'back', 'close']) el(id).disabled = busy;
    const count = preview ? selected().length : 0;
    all.checked = !!preview && count === preview.cards.length;
    all.indeterminate = count > 0 && !all.checked;
    next.disabled = busy || (preview ? !count : !input.value.trim());
    next.textContent = preview ? uiText('Add') + ' (' + count + ')' : uiText('Analyze with AI');
  }

  function render() {
    const native = preview.native === 'de' ? 'Deutsch' : 'English';
    el('hint').textContent = LANG_LABELS[target.value] + ' → ' + native +
      ' · ' + uiText('Edit either side before adding. Existing entries will be skipped.');
    el('cards').replaceChildren(...preview.cards.map((card, i) => {
      const row = document.createElement('article');
      const label = document.createElement('label');
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = true;
      check.onchange = refresh;
      label.append(check, ' Card ' + (i + 1));
      row.append(label);
      for (const key of ['target', 'translation']) {
        const area = document.createElement('textarea');
        area.rows = card.sentence ? 2 : 1;
        area.maxLength = 500;
        area.value = card[key];
        area.lang = key === 'target' ? target.value : preview.native;
        area.setAttribute('aria-label', (key === 'target' ? LANG_LABELS[target.value] : native) + ' ' + (i + 1));
        area.oninput = () => {
          card[key] = area.value;
          if (key === 'target') card.pinyin = '';
        };
        row.append(area);
      }
      if (target.value === 'zh' && card.pinyin) {
        const hint = document.createElement('small');
        hint.textContent = card.pinyin;
        row.append(hint);
        row.querySelector('textarea').addEventListener('input', () => hint.remove());
      }
      return row;
    }));
  }

  el('open').onclick = () => {
    if (!target.options.length) {
      for (const code of learningLangs) target.add(new Option(LANG_LABELS[code] || code, code));
      target.value = lang;
      input.value = queryEl.value;
    }
    refresh();
    dialog.showModal();
  };
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  el('close').onclick = () => dialog.close();
  el('back').onclick = () => {
    preview = null;
    status.textContent = '';
    refresh();
    dialog.scrollTop = 0;
  };
  input.oninput = refresh;
  all.onchange = () => {
    for (const box of el('cards').querySelectorAll('input')) box.checked = all.checked;
    refresh();
  };
  next.onclick = async () => {
    if (busy) return;
    busy = true;
    refresh();
    status.textContent = uiText(preview ? 'Saving…' : 'Analyzing…');
    try {
      if (!preview) {
        preview = await api('POST', '/api/word-list/preview', {lang: target.value, text: input.value});
        render();
        status.textContent = '';
      } else {
        const cards = selected();
        if (cards.some(c => !c.target.trim() || !c.translation.trim())) {
          throw new Error(uiText('Fill in both sides of each selected card.'));
        }
        const result = await api('POST', '/api/word-list/save', {
          lang: target.value, native: preview.native, day: el('day').value, cards
        });
        status.textContent = uiLanguage() === 'de'
          ? `${result.added} hinzugefügt (${el('day').selectedOptions[0].text}) · ${result.skipped} Duplikate übersprungen`
          : result.added + ' added to ' + el('day').selectedOptions[0].text +
          ' · ' + result.skipped + ' duplicates skipped';
        preview = null;
        input.value = '';
        el('cards').replaceChildren();
      }
      dialog.scrollTop = 0;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = false;
      refresh();
    }
  };
})();
