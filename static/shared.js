// Shared by index.html (the full app) and add.html (the standalone /add page).
// Loaded as a plain script in both, so everything here lives on the global
// scope exactly like app.js does.

async function api(method, path, body) {
  const opts = { method };
  if (body !== undefined) {
    opts.headers = { 'Content-Type': 'application/json' };
    opts.body = JSON.stringify(body);
  }
  // #1940: a rating may still be on its way to the server (the next card is shown
  // already). Home counts, suspend etc. must see it saved, so wait for it (capped).
  // Without a rating in flight there is no await at all.
  if (typeof window !== 'undefined' && window._ratingBarrier) {
    await Promise.race([window._ratingBarrier, new Promise(r => setTimeout(r, 5000))]);
  }
  const r = await fetch(path, opts);
  // Session cookie expired or was cleared (#666): send the user to the login
  // form instead of letting every view fail with an unexplained error.
  if (r.status === 401) {
    location.href = '/login';
    throw new Error(`${method} ${path} → 401 (redirecting to login)`);
  }
  if (!r.ok) {
    // Carry the server's own explanation through (#937): "PATCH … → 400" tells
    // Daniel nothing, "published_at must be YYYY-MM-DD" tells him exactly what
    // to fix. Best-effort — an error body that isn't JSON just doesn't add one.
    // 429 from the cost limits (#1748, T43) is {code: "ai_budget_exceeded" |
    // "tts_limit_exceeded", detail}: the detail is the user-facing sentence and
    // the code stays on the error for callers that want to react to it.
    let detail = '', code = '';
    try {
      const body = await r.json();
      detail = body?.detail || '';
      code = body?.code || '';
    } catch (e) { /* not JSON */ }
    const err = new Error(detail || `${method} ${path} → ${r.status}`);
    err.status = r.status;
    if (code) err.code = code;
    throw err;
  }
  return r.json();
}

// #1943: keep a button's width while its label changes to a busy text.
function holdWidth(btn) {
  if (btn && btn.offsetWidth && btn.style) btn.style.minWidth = btn.offsetWidth + 'px';
}

// #1882: Codex fürs Wörterbuch vorwärmen, sobald ein Eingabefeld den Fokus bekommt (höchstens einmal pro Minute).
let _dictWarmAt = 0;
function dictWarm() {
  const now = Date.now();
  if (now - _dictWarmAt < 60000) return;
  _dictWarmAt = now;
  fetch('/api/dict/warm', { method: 'POST', credentials: 'same-origin' }).catch(() => {});
}
// ?.: die Node-Tests laden shared.js mit einem leeren document-Stub.
document.addEventListener?.('focusin', e => {
  const t = e.target;
  if (t && t.matches && t.matches('#header-search-input, #ask-input, textarea#query, textarea#input')) dictWarm();
});

// The one way to add a word anywhere in the app (#643): the full DeepSeek
// pipeline behind /api/add-word-ai, which writes a complete de-zh-bot entry
// (examples, character breakdown, measure words, synonyms, etymology) through
// the ordinary importer. The old /api/quick-add-word only filled four fields
// and — worse — reported success even when cards has UNIQUE(word_id, category)
// silently dropped the insert for a word already studied elsewhere.
//
// Lives here rather than in app.js because /add (#668) is a standalone page
// that must not pull in the 9000-line app bundle: two copies of this polling
// logic would drift, and every fix would have to be made twice.
//
// Confirmation modal shown when /api/add-word-ai reports the word already
// exists and is about to move real cards (possibly wiping FSRS progress).
// Deliberately NOT app.js's showConfirm(): /add (#668) and /dict (#746) load
// shared.js WITHOUT app.js — being small is the whole point of those pages —
// so this has to be self-contained: plain DOM, inline styles, and colours read
// through var() fallback chains because the four pages name their theme
// variables differently (--fg vs --text, --line vs --border).
//
// info is the GET /api/word/{id} response (or null if that lookup failed —
// the confirmation still shows, just without the card overview). choices
// (#1923) are the resettable cards [{category, deck, repetitions}]. Resolves
// false (cancel) or {categories}: null when everything offered stays ticked (so
// hidden/disabled categories move along), else the ticked ones.
function confirmExistingWord(info, action, wordZh, previousDecks, deckPath, reviewsDiscarded, choices) {
  return new Promise((resolve) => {
    const overlay = document.createElement('div');
    overlay.className = 'confirm-word-overlay';   // dialog-steps.js
    overlay.style.cssText =
      'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:9999;' +
      'display:flex;align-items:center;justify-content:center;padding:1rem;';

    const box = document.createElement('div');
    box.style.cssText =
      'background:var(--card, #fff);color:var(--fg, var(--text, #1c1e21));' +
      'max-width:min(560px, 94vw);max-height:86vh;overflow:auto;' +
      'border-radius:12px;padding:1rem;box-shadow:0 10px 40px rgba(0,0,0,.3);' +
      'font-family:inherit;';

    const title = document.createElement('div');
    title.style.cssText = 'font-weight:600;font-size:1.05em;margin-bottom:.5rem;';
    title.textContent = `${wordZh} — already in your collection`;
    box.appendChild(title);

    const warnText = (decks, reviews) => ({
      reset: `↺ Reset to new: cards move from ${decks.join(', ')} → ${deckPath}. ` +
             `This discards all scheduling progress (${reviews} review${reviews === 1 ? '' : 's'}).`,
      listed: `★ Move to list: cards move from ${decks.join(', ')} → Saved and are suspended. ` +
              `Scheduling progress is kept.`,
      promoted: `✓ Promote: cards move from Saved → ${deckPath}.`,
    })[action] || `Cards move to ${deckPath}.`;
    const warn = document.createElement('div');
    warn.style.cssText = 'color:#c0392b;font-weight:500;margin-bottom:.75rem;';
    warn.textContent = warnText(previousDecks, reviewsDiscarded);
    box.appendChild(warn);

    const options = action !== 'listed' && choices && choices.length >= 2 ? choices : [];
    const checks = [];
    const ticked = () => options.filter((_, i) => checks[i].checked);
    if (options.length) {
      const group = document.createElement('fieldset');
      group.style.cssText =
        'border:1px solid var(--line, var(--border, #d7d9dd));border-radius:8px;' +
        'padding:.25rem .75rem;margin:0 0 .75rem;';
      const legend = document.createElement('legend');
      legend.style.cssText = 'font-weight:600;padding:0 .25rem;';
      legend.textContent = action === 'promoted'
        ? 'Which cards should be moved?' : 'Which cards should be reset?';
      group.appendChild(legend);
      for (const choice of options) {
        const label = document.createElement('label');
        label.style.cssText = 'display:flex;align-items:center;gap:.6rem;min-height:40px;cursor:pointer;';
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.checked = true;
        check.style.cssText = 'width:20px;height:20px;';
        checks.push(check);
        label.appendChild(check);
        label.appendChild(document.createTextNode(
          choice.category.charAt(0).toUpperCase() + choice.category.slice(1)));
        group.appendChild(label);
      }
      box.appendChild(group);
    }

    if (info) {
      const head = document.createElement('div');
      head.style.cssText = 'margin-bottom:.5rem;';
      const wordLine = document.createElement('div');
      wordLine.style.cssText = 'font-weight:600;';
      let wordText = info.word_zh || wordZh;
      if (info.pinyin) wordText += `  (${info.pinyin})`;
      wordLine.textContent = wordText;
      head.appendChild(wordLine);
      const def = info.definition_de || info.definition;
      if (def) {
        const defLine = document.createElement('div');
        defLine.style.cssText = 'color:var(--muted, #6b7075);font-size:.92em;';
        defLine.textContent = def;
        head.appendChild(defLine);
      }
      box.appendChild(head);

      const cards = Array.isArray(info.cards) ? info.cards : [];
      if (cards.length) {
        const table = document.createElement('table');
        table.style.cssText = 'width:100%;border-collapse:collapse;font-size:.85em;';
        const cols = [
          ['category', 'category'], ['deck_path', 'deck'], ['state', 'state'],
          ['due', 'due'], ['interval', 'interval (d)'], ['lapses', 'lapses'],
          ['repetitions', 'reps'],
        ];
        const thead = document.createElement('tr');
        for (const [, label] of cols) {
          const th = document.createElement('th');
          th.style.cssText =
            'text-align:left;border-bottom:1px solid var(--line, var(--border, #d7d9dd));' +
            'padding:.25rem .4rem;font-weight:600;';
          th.textContent = label;
          thead.appendChild(th);
        }
        table.appendChild(thead);
        for (const card of cards) {
          const tr = document.createElement('tr');
          for (const [key] of cols) {
            const td = document.createElement('td');
            td.style.cssText =
              'padding:.25rem .4rem;border-bottom:1px solid var(--line, var(--border, #d7d9dd));';
            const v = card[key];
            td.textContent = (v === null || v === undefined || v === '') ? '–' : String(v);
            tr.appendChild(td);
          }
          table.appendChild(tr);
        }
        // Seven columns: scroll on a phone instead of squashing.
        const scroller = document.createElement('div');
        scroller.style.cssText = 'overflow-x:auto;margin-bottom:.75rem;';
        scroller.appendChild(table);
        box.appendChild(scroller);
      }
    }

    const btnRow = document.createElement('div');
    btnRow.style.cssText = 'display:flex;justify-content:flex-end;gap:.5rem;margin-top:.5rem;';

    const cancelBtn = document.createElement('button');
    cancelBtn.textContent = 'Cancel';
    cancelBtn.style.cssText =
      'padding:.5rem 1rem;border-radius:8px;border:1px solid var(--line, var(--border, #d7d9dd));' +
      'background:transparent;color:inherit;cursor:pointer;';

    const okBtn = document.createElement('button');
    okBtn.textContent = action === 'reset' ? 'Reset anyway' : 'Continue';
    okBtn.style.cssText = action === 'reset'
      ? 'padding:.5rem 1rem;border-radius:8px;border:none;background:#c0392b;color:#fff;cursor:pointer;'
      : 'padding:.5rem 1rem;border-radius:8px;border:none;background:var(--fg, var(--text, #1c1e21));' +
        'color:var(--card, #fff);cursor:pointer;';

    btnRow.appendChild(cancelBtn);
    btnRow.appendChild(okBtn);
    box.appendChild(btnRow);
    overlay.appendChild(box);
    document.body.appendChild(overlay);

    const onTick = () => {
      const sel = ticked();
      const all = sel.length === options.length;
      const decks = all ? previousDecks : [...new Set(sel.map(c => c.deck))];
      const reviews = all ? reviewsDiscarded : sel.reduce((n, c) => n + c.repetitions, 0);
      warn.textContent = !sel.length ? 'Select at least one card.'
        : warnText(decks, reviews) + (all ? '' : ' The other cards stay as they are.');
      okBtn.disabled = !sel.length;
      okBtn.style.opacity = sel.length ? '1' : '.4';
    };
    checks.forEach(c => c.addEventListener('change', onTick));

    const cleanup = (result) => {
      document.removeEventListener('keydown', onKeydown);
      // motion.js is not on every page that loads shared.js.
      if (typeof motionRemove === 'function') motionRemove(overlay);
      else overlay.remove();
      resolve(result);
    };
    const onKeydown = (e) => { if (e.key === 'Escape') cleanup(false); };
    document.addEventListener('keydown', onKeydown);
    overlay.addEventListener('click', (e) => { if (e.target === overlay) cleanup(false); });
    cancelBtn.addEventListener('click', () => cleanup(false));
    okBtn.addEventListener('click', () => {
      const sel = ticked();
      cleanup({ categories: sel.length === options.length ? null : sel.map(c => c.category) });
    });
  });
}

// The confirm step shared by addWordViaAi and moveWordToDay: card overview,
// then the dialog.
async function _confirmWordMove(result) {
  const info = await api('GET', `/api/word/${result.entry_id}`).catch(() => null);
  return confirmExistingWord(
    info, result.action, result.word_zh, result.previous_decks,
    result.deck_path, result.reviews_discarded, result.choices,
  );
}

// The deck list only exists in the full app; /add has nothing to refresh.
// keepView (#695): generation finishes ~30s later, quite possibly mid-review
// — refresh the due counts, never switch the view out from under the user.
function _refreshDecksAfterAdd() {
  if (typeof loadDecks === 'function') loadDecks({ keepView: true });
}

// Report a finished (no AI job) result for a known word, then refresh the decks.
function _finishWordMove(result, onUpdate) {
  if (result.status === 'already_listed') {
    onUpdate('done', '★ already on your list', result.deck_path);
  } else if (result.status === 'listed') {
    // Parked from a real deck: suspended, so it stops coming up for review.
    onUpdate('done', `★ moved to list from ${result.previous_decks.join(', ')}`,
             result.deck_path);
  } else if (result.status === 'reset') {
    // The cards were moved here from somewhere they had real progress
    // (#675). That progress is gone for good, so name what was thrown away
    // instead of reporting a bland success.
    const from = result.previous_decks.join(', ');
    const lost = result.reviews_discarded
      ? `, ${result.reviews_discarded} review${result.reviews_discarded === 1 ? '' : 's'} discarded`
      : '';
    onUpdate('done', `↺ reset from ${from} → ${result.deck_path}${lost}`, result.deck_path);
  } else if (result.status === 'added') {
    // The word existed without any card (#1923).
    onUpdate('done', `✓ ${result.deck_path}`, result.deck_path);
  } else {
    onUpdate('done', `✓ moved from Saved → ${result.deck_path}`, result.deck_path);
  }
  _refreshDecksAfterAdd();
}

// onUpdate(state, text) is called with 'running' | 'done' | 'error' | 'idle'.
// 'idle' (#888) means the user cancelled a confirmation and nothing happened
// at all — callers must reset any "Generating…" UI back to its start state.
// lang (#726) picks the language's prompt and deck tree; omitted means Chinese,
// so every pre-#726 call site keeps behaving exactly as before. A word already
// in the database ignores it and moves inside its own language's tree.
async function addWordViaAi(wordZh, day, onUpdate, lang) {
  const post = (confirm, categories) => {
    const body = { word_zh: wordZh, day };
    if (lang) body.lang = lang;
    if (confirm) body.confirm = true;
    if (categories) body.categories = categories;
    return api('POST', '/api/add-word-ai', body);
  };

  // T62/T43: the daily AI budget is used up -> the "Daily limit reached" sheet
  // (onboarding.js, full app only; /add has no such sheet and keeps the message).
  const noteLimit = (e) => {
    if (e && e.code === 'ai_budget_exceeded' && typeof showLimitReached === 'function') {
      showLimitReached();
    } else if (e && e.code === 'codex_quota' && typeof showCodexQuotaSheet === 'function') {
      showCodexQuotaSheet();   // T66: daily share of the Codex subscription used up
    }
  };

  // T63: the queue row says so in one short line instead of the server sentence.
  const failText = (e) => (e && e.status === 429 && e.code === 'ai_budget_exceeded')
    ? 'Daily limit reached. You can still study.'
    : (e && e.status === 429 && e.code === 'codex_quota')
      ? 'Daily AI share used up. You can still study.'
      : ((e && e.message) || 'Failed to add word');

  let result;
  try {
    result = await post(false);
  } catch (e) {
    noteLimit(e);
    onUpdate('error', failText(e));
    return;
  }

  if (result.status === 'needs_confirmation') {
    const choice = await _confirmWordMove(result);
    if (!choice) {
      onUpdate('idle', '');
      return;
    }
    try {
      result = await post(true, choice.categories);
    } catch (e) {
      noteLimit(e);
      onUpdate('error', failText(e));
      return;
    }
  }

  // Known words come back finished — no AI call, no job to poll.
  if (!result.job_id) {
    _finishWordMove(result, onUpdate);
    return;
  }

  onUpdate('running', 'Generating…');
  const poll = async () => {
    const job = await api('GET', `/api/add-word-ai/progress/${result.job_id}`).catch(() => null);
    if (!job || job.status === 'running') {
      setTimeout(poll, 1500);
      return;
    }
    if (job.status === 'error') {
      onUpdate('error', job.error || 'Failed to add word');
      return;
    }
    // A "done" job that imported nothing means the AI produced an entry the
    // importer rejected — say so instead of claiming success.
    if (!job.summary || !job.summary.imported) {
      onUpdate('error', 'could not be imported — check the logs');
      return;
    }
    // 4th arg (#1149): the new entry's id, so a caller can open it right away.
    onUpdate('done', day === 'list' ? '★ added to your list' : `✓ ${result.deck_path}`,
             result.deck_path, job.summary.word_id);
    _refreshDecksAfterAdd();
  };
  setTimeout(poll, 1500);
}

// Same move for a word we already have the id of (#1923): word detail page and
// tap panel. By id, so an inflected form never triggers a paid generation.
// onUpdate(state, text, deckPath) with 'done' | 'error' | 'idle'.
async function moveWordToDay(wordId, day, onUpdate) {
  const path = `/api/words/${wordId}/to-day`;
  let result;
  try {
    result = await api('POST', path, { day });
    if (result.status === 'needs_confirmation') {
      const choice = await _confirmWordMove(result);
      if (!choice) {
        onUpdate('idle', '');
        return;
      }
      const body = { day, confirm: true };
      if (choice.categories) body.categories = choice.categories;
      result = await api('POST', path, body);
    }
  } catch (e) {
    onUpdate('error', e.message || 'Failed to move word');
    return;
  }
  _finishWordMove(result, onUpdate);
}

// Mark a word as already known (#710) so zh_annotate stops flagging it in
// future summaries. Shared by the HSK word table and the in-text word menu
// (#711) for the same reason as addWordViaAi above: one client-side path.
//
// Deliberately NOT a card: this is the "I know this, stop showing it to me"
// action, the opposite of adding it to a deck. Fire-and-await — the caller
// updates its own UI optimistically and reports a rejected promise as an
// error rather than silently leaving a wrong ✓ on screen.
//
// lang (#804) keys known_words per language, same reasoning as addWordViaAi's
// lang param — omitted means Chinese, so every pre-#804 call site is unaffected.
async function markWordKnown(word, lang) {
  return api('POST', '/api/known-words', lang ? { word, lang } : { word });
}

// ---------------------------------------------------------------------------
// Dictionary result rendering (#746, extracted for #1055).
//
// Originally lived only in dict.html — the header search box now needs the
// exact same rendering (candidate options, the ★ add button, the sentence
// card, ↻ Repeat), and this repo's rule is one implementation per feature
// (#643/#668): two copies would drift, and a fix to how an option renders
// would only land in whichever page someone happened to touch.
//
// Styling lives in dict-result.css under the .dr-root/.dr-* classes; the
// caller's page must load that stylesheet and give `container` the dr-root
// class (renderDictResult does this itself, defensively).

// ★ button: adds a candidate's zh to the ★ List via the one shared add-word
// pipeline (#643). Each button tracks its own state so several can be
// "running" (~30s each) at once without blocking one another — addWordViaAi
// already polls its own job, we just need to not share state.
// day: 'list' (★ List) | 'today' | 'tomorrow' — the same three targets the
// add-word endpoint already accepts (#636/#677).
const _DICT_ADD_TARGETS = {
  list:     { icon: '★', title: 'to your ★ List' },
  today:    { icon: 'T', title: "to today's deck" },
  tomorrow: { icon: 'T+1', title: "to tomorrow's deck" },
};

function _dictStarButton(zh, wordLang, day) {
  day = day || 'list';
  const target = _DICT_ADD_TARGETS[day];
  const btn = document.createElement('button');
  btn.className = 'dr-star' + (day === 'list' ? '' : ' dr-day');
  btn.type = 'button';
  btn.textContent = target.icon;
  btn.title = `Add "${zh}" ${target.title}`;
  const errMsg = document.createElement('div');
  errMsg.className = 'dr-star-err-msg';
  errMsg.style.display = 'none';

  btn.onclick = () => {
    btn.disabled = true;
    btn.classList.add('dr-running');
    btn.textContent = '…';
    errMsg.style.display = 'none';
    addWordViaAi(zh, day, (state, text) => {
      if (state === 'running') {
        btn.classList.add('dr-running');
        btn.textContent = '…';
      } else if (state === 'done') {
        btn.classList.remove('dr-running');
        btn.classList.add('dr-done');
        btn.textContent = '✓';
        btn.title = text || 'Added';
      } else if (state === 'error') {
        btn.classList.remove('dr-running');
        btn.classList.add('dr-error');
        btn.textContent = '!';
        btn.disabled = false;
        errMsg.textContent = text || 'Failed to add';
        errMsg.style.display = '';
      } else if (state === 'idle') {
        // Cancelled the "already in your collection" confirmation (#888) —
        // nothing happened, so put the button back to its start state.
        btn.classList.remove('dr-running');
        btn.textContent = target.icon;
        btn.disabled = false;
      }
    }, wordLang);
  };

  const wrap = document.createElement('div');
  wrap.style.flexShrink = '0';
  wrap.append(btn, errMsg);
  return wrap;
}

// ★ List / today / tomorrow side by side — each its own independent button.
function _dictAddButtons(zh, wordLang) {
  const col = document.createElement('div');
  col.className = 'dr-add-btns';
  for (const day of ['list', 'today', 'tomorrow']) col.append(_dictStarButton(zh, wordLang, day));
  return col;
}

function _dictTextEl(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text != null) el.textContent = text;
  return el;
}

function _dictOption(opt, wordLang, pending) {
  const row = document.createElement('div');
  row.className = 'dr-option' + (opt.recommended ? ' dr-recommended' : '');

  row.append(_dictTextEl('div', 'dr-key', opt.key || ''));

  const body = document.createElement('div');
  body.className = 'dr-body';

  const zhRow = _dictTextEl('div', 'dr-zh-row');
  zhRow.append(_dictTextEl('span', 'dr-zh', opt.zh || ''));
  if (opt.pinyin) zhRow.append(_dictTextEl('span', 'dr-pinyin', opt.pinyin));
  if (opt.recommended) zhRow.append(_dictTextEl('span', 'dr-star-mark', '⭐'));
  if (opt.register) zhRow.append(_dictTextEl('span', 'dr-register', opt.register));
  body.append(zhRow);

  if (opt.de) {
    const t = _dictTextEl('div', 'dr-trans');
    t.append(_dictTextEl('span', 'dr-lbl', 'de: '), document.createTextNode(opt.de));
    body.append(t);
  }
  if (opt.fr) {
    const t = _dictTextEl('div', 'dr-trans');
    t.append(_dictTextEl('span', 'dr-lbl', 'fr: '), document.createTextNode(opt.fr));
    body.append(t);
  }
  if (opt.usage) body.append(_dictTextEl('div', 'dr-usage', opt.usage));

  const senses = Array.isArray(opt.senses)
    ? opt.senses.filter(s => s && typeof s === 'object')  // partial stream
    : [];
  // Examples live in the senses list when there are 2+ meanings; with exactly
  // one sense (old stored records duplicated the option's own meaning there)
  // show it once, as the option-level example.
  let exSrc = null;
  if (senses.length < 2) exSrc = opt.example_zh ? opt : (senses[0] && senses[0].example_zh ? senses[0] : null);
  if (exSrc) {
    const ex = document.createElement('div');
    ex.className = 'dr-example';
    ex.append(_dictTextEl('div', 'dr-ex-zh', exSrc.example_zh));
    if (exSrc.example_pinyin) ex.append(_dictTextEl('div', 'dr-ex-pinyin', exSrc.example_pinyin));
    if (exSrc.example_de) ex.append(_dictTextEl('div', 'dr-ex-de', exSrc.example_de));
    body.append(ex);
  }

  // One word = one entry (#1510): all meanings of a word live in one option as
  // a numbered senses list, each with its own example.
  if (senses.length >= 2) {
    const list = document.createElement('ol');
    list.className = 'dr-senses';
    for (const s of senses) {
      const li = document.createElement('li');
      li.className = 'dr-sense';
      if (s.de) li.append(_dictTextEl('div', 'dr-sense-de', s.de));
      if (s.example_zh) {
        const ex = document.createElement('div');
        ex.className = 'dr-example';
        ex.append(_dictTextEl('div', 'dr-ex-zh', s.example_zh));
        if (s.example_pinyin) ex.append(_dictTextEl('div', 'dr-ex-pinyin', s.example_pinyin));
        if (s.example_de) ex.append(_dictTextEl('div', 'dr-ex-de', s.example_de));
        li.append(ex);
      }
      list.append(li);
    }
    body.append(list);
  }

  row.append(body);
  // While streaming (pending) `zh` may be cut off mid-word — never addable.
  if (opt.zh && !pending) row.append(_dictAddButtons(opt.zh, wordLang));
  return row;
}

// Renders one {id, created_at, query, lang, result} record — the exact
// response shape of POST /api/dict/lookup and GET /api/dict/history/{id} —
// into `container`. Everything from the AI is untrusted text: textContent
// and createElement only, never innerHTML, all the way through this
// function and its helpers above.
//
// opts.onRepeat(record), if given, renders a ↻ Repeat button that re-asks
// the exact same query and is expected to overwrite this stored answer
// (replace_id, #777) — omit it where "ask again" doesn't make sense.
// opts.addLang picks the language the ★ button adds the word in when the
// record itself doesn't already say (record.lang wins when present, same
// as dict.html's old `wordLang || lang` fallback).
function renderDictResult(container, record, opts) {
  opts = opts || {};
  container.classList.add('dr-root');
  container.replaceChildren();

  const r = record.result || {};
  // The record's own lang (the language this answer was given in) wins —
  // exactly dict.html's pre-extraction `wordLang || lang` behaviour, where
  // wordLang was always record.lang and `lang` was the page-level picker
  // variable. opts.addLang plays that page-level fallback role now, for
  // records that (e.g. pre-#805) don't carry a lang at all.
  const wordLang = record.lang || opts.addLang || 'zh';

  const head = document.createElement('div');
  const hrow = _dictTextEl('div', 'dr-headline-row');
  hrow.append(_dictTextEl('span', 'dr-headline', r.headline || record.query));
  if (r.headline_pinyin) hrow.append(_dictTextEl('span', 'dr-headline-pinyin', r.headline_pinyin));
  if (opts.onRepeat && !opts.pending) {
    const repeat = document.createElement('button');
    repeat.className = 'dr-repeat';
    repeat.type = 'button';
    repeat.textContent = '↻ Repeat';
    repeat.title = 'Ask again — this stored answer is replaced';
    repeat.onclick = () => opts.onRepeat(record);
    hrow.append(repeat);
  }
  head.append(hrow);
  if (r.headline_de && r.kind !== 'question') head.append(_dictTextEl('div', 'dr-headline-de', r.headline_de));
  if (r.kind === 'question' && r.answer) head.append(_dictTextEl('div', 'dr-answer', r.answer));
  if (r.notes) head.append(_dictTextEl('div', 'dr-notes', r.notes));
  container.append(head);

  if (r.kind === 'sentence' && r.sentence) {
    const card = document.createElement('div');
    card.className = 'dr-sentence-card';
    const text = document.createElement('div');
    text.className = 'dr-sentence-text';
    text.append(_dictTextEl('div', 'dr-sent-zh', r.sentence.zh || ''));
    if (r.sentence.pinyin) text.append(_dictTextEl('div', 'dr-sent-pinyin', r.sentence.pinyin));
    if (r.sentence.de) text.append(_dictTextEl('div', 'dr-sent-de', r.sentence.de));
    card.append(text);
    if (r.sentence.zh && !opts.pending) card.append(_dictAddButtons(r.sentence.zh, wordLang));
    container.append(card);
  }

  for (const group of (Array.isArray(r.groups) ? r.groups : [])) {
    if (!group || typeof group !== 'object') continue;  // partial stream
    const g = document.createElement('div');
    g.className = 'dr-group';
    if (group.label) g.append(_dictTextEl('div', 'dr-group-label', group.label));
    for (const opt of (group.options || [])) {
      if (!opt || typeof opt !== 'object') continue;  // partial stream
      g.append(_dictOption(opt, wordLang, opts.pending));
    }
    container.append(g);
  }
  if (!opts.pending) {
    container.querySelectorAll?.('.dr-ex-zh,.dr-sent-zh,.dr-zh,.dr-answer,.dr-notes,.dr-usage').forEach(
      node => bindWordTranslation(node, () => wordLang));
  }
}

// Tolerant parser for a JSON object that is still being streamed (#1381).
// Returns the best parse of the text so far, or null if nothing usable yet.
// Strategy: (A) close an open string and all open brackets; if that isn't
// valid (dangling key, half a literal ...) (B) cut back to the last structural
// character outside a string, drop a trailing comma and close the brackets.
function parsePartialJson(text) {
  if (typeof text !== 'string') return null;
  let s = text.replace(/^\s*```(?:json)?[ \t]*\n?/, '').replace(/\n?```\s*$/, '');
  if (!s.trim()) return null;

  let inStr = false, esc = false, escStart = -1;
  const stack = [];
  let lastGood = -1, lastStack = [];
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (inStr) {
      if (esc) esc = false;
      else if (c === '\\') { esc = true; escStart = i; }
      else if (c === '"') inStr = false;
      continue;
    }
    if (c === '"') { inStr = true; continue; }
    if (c === '{') stack.push('}');
    else if (c === '[') stack.push(']');
    else if (c === '}' || c === ']') stack.pop();
    else if (c !== ',') continue;
    lastGood = i + 1;
    lastStack = stack.slice();
  }
  const closers = st => st.slice().reverse().join('');

  let a = s;
  if (inStr) {
    // Drop an incomplete escape sequence (lone backslash, short \uXXXX) at the end.
    if (escStart >= 0) {
      const need = s[escStart + 1] === 'u' ? 6 : 2;
      if (s.length - escStart < need && escStart >= s.length - need) a = s.slice(0, escStart);
    }
    a += '"';
  }
  try { return JSON.parse(a + closers(stack)); } catch (e) { /* try B */ }

  if (lastGood < 0) return null;
  const b = s.slice(0, lastGood).replace(/[,\s]+$/, '') + closers(lastStack);
  try { return JSON.parse(b); } catch (e) { return null; }
}

// POST /api/dict/lookup-stream (#1381): reads the SSE stream, calls
// onPartial(obj) (at most once per animation frame) with the best parse of the
// answer so far, and resolves with the stored record once the server has
// validated and saved the full answer. Rejects on an error event, a broken
// stream, or a stream that ends without a final event.
function dictLookupStream(body, onPartial) {
  return _dictSseStream('/api/dict/lookup-stream', body, onPartial, ev => ev.record);
}

// POST /api/dict/chat-stream (#1524): same stream protocol; resolves with the
// body /api/dict/chat would return ({reply, entry, add, id, history_text}).
function dictChatStream(body, onPartial) {
  return _dictSseStream('/api/dict/chat-stream', body, onPartial, ev => ev.data);
}

async function _dictSseStream(path, body, onPartial, pickFinal) {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    credentials: 'same-origin',
  });
  if (res.status === 401) {
    location.href = '/login';
    throw new Error(`POST ${path} → 401 (redirecting to login)`);
  }
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json())?.detail || ''; } catch (e) { /* not JSON */ }
    throw new Error(detail || `POST ${path} → ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buf = '';
  let acc = '';
  let record = null;
  let scheduled = false;
  let finished = false;

  const flush = () => {
    scheduled = false;
    if (finished) return;
    const partial = parsePartialJson(acc);
    if (partial !== null && typeof partial === 'object') onPartial(partial);
  };
  const schedule = () => {
    if (scheduled) return;
    scheduled = true;
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(flush);
    else flush();
  };

  const handle = (rawEvent) => {
    for (const line of rawEvent.split('\n')) {
      if (!line.startsWith('data:')) continue;
      const ev = JSON.parse(line.slice(5).trim());
      if (ev.type === 'delta') {
        acc += ev.text;
        schedule();
      } else if (ev.type === 'done') {
        record = pickFinal(ev);
      } else if (ev.type === 'error') {
        // T66: the daily share of the Codex subscription is used up -> the same sheet as elsewhere
        if (ev.code === 'codex_quota') {
          if (typeof showCodexQuotaSheet === 'function') showCodexQuotaSheet();
          throw new Error("Today's AI share is used up.");
        }
        throw new Error(ev.detail || 'Lookup failed');
      }
    }
  };

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) !== -1) {
        const rawEvent = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        handle(rawEvent);
      }
    }
    buf += decoder.decode();
    if (buf.trim()) handle(buf);
  } finally {
    finished = true;  // a late animation frame must not paint over the final render
  }
  if (!record) throw new Error('Lookup interrupted — no answer received');
  return record;
}

// Resolve only the tapped word. Keep editable text, Markdown and selections intact.
function bindWordTranslation(root, language, translate = (text, source, target) =>
  api('POST', '/api/translate', { text, source, target })) {
  if (!root || !Intl.Segmenter) return;
  root.addEventListener('click', event => {
    if (event.defaultPrevented || event.target.closest('button,a,.gloss-word,.tap-word') ||
        !window.getSelection()?.isCollapsed) return;
    const { clientX: x, clientY: y } = event;
    const pos = document.caretPositionFromPoint?.(x, y);
    const caret = pos || document.caretRangeFromPoint?.(x, y);
    const node = caret?.offsetNode || caret?.startContainer;
    if (node?.nodeType !== Node.TEXT_NODE || !root.contains(node)) return;
    const source = language() || 'auto';
    const segments = new Intl.Segmenter(source === 'auto' ? undefined : source,
      { granularity: 'word' }).segment(node.data);
    // The caret on the right half of the last letter is after the word.
    const offset = caret.offset ?? caret.startOffset;
    const range = document.createRange();
    for (const index of [offset, offset - 1]) {
      const part = segments.containing(index);
      if (!part?.isWordLike) continue;
      range.setStart(node, part.index);
      range.setEnd(node, part.index + part.segment.length);
      const rect = [...range.getClientRects()].find(r =>
        x >= r.left && x <= r.right && y >= r.top && y <= r.bottom);
      if (!rect) continue;
      event.stopPropagation();
      const target = 'de';
      showWordTranslation(part.segment, rect, () => translate(part.segment, source, target));
      return;
    }
  });
}

let dismissWordTranslation;
async function showWordTranslation(word, rect, lookup) {
  dismissWordTranslation?.();
  const tip = document.createElement('div');
  tip.setAttribute('role', 'status');
  tip.style.cssText = 'position:fixed;z-index:2147483647;max-width:min(22rem,90vw);overflow-wrap:anywhere;padding:10px 14px;border-radius:10px;background:var(--card,#fff);color:var(--fg,var(--text,#222));box-shadow:0 2px 18px #0004;cursor:pointer';
  document.body.append(tip);
  const events = new AbortController();
  const close = () => {
    events.abort();
    tip.remove();
    dismissWordTranslation = null;
  };
  dismissWordTranslation = close;
  for (const type of ['pointerdown', 'scroll', 'keydown', 'input', 'resize'])
    window.addEventListener(type, close, { capture: true, signal: events.signal });
  function render(value) {
    tip.textContent = word + ' · ' + value;
    tip.style.left = Math.max(6, Math.min(rect.left, innerWidth - tip.offsetWidth - 6)) + 'px';
    const above = rect.top - tip.offsetHeight - 8;
    tip.style.top = (above >= 6 ? above : rect.bottom + 8) + 'px';
  }
  render('…');
  try {
    const result = await lookup();
    if (tip.isConnected) render(result.text || 'Keine Übersetzung');
  } catch (error) {
    if (tip.isConnected) render('Übersetzung fehlgeschlagen');
  }
}
