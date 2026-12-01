
// ═══════════════════════════════════════════════════════════════════════════
// Book reader (#836)
//
// Upload a German/English EPUB or PDF, then read it page by page in whichever
// language is being studied. Each page is translated and annotated server-side
// on first view (knowledge/rendition.py's render_html — the same pipeline the
// knowledge base uses) and cached, so paging back is instant and paging
// forward is only slow the first time through.
//
// The reader deliberately prefetches the next page as soon as one is shown:
// the translation is free (Google Translate) and the wait is the only thing
// standing between Daniel and reading.
// ═══════════════════════════════════════════════════════════════════════════

const _bookState = { bookId: null, pageNo: 1, pageId: null, pageCount: 0, lang: 'zh', loading: false,
                     title: '', author: '' };  // #1082: for _raOwnerForBookPage's mini-player label
let _bookLangs = null;   // [{code, name}] from /api/langs?available=1

// Every registered language, not just the ones already in use: a book is a new
// thing, and filtering by "languages that have decks" would make the first
// book in a language unreadable (same reasoning as /add and /dict, #805).
async function _loadBookLangs() {
  if (_bookLangs) return _bookLangs;
  try {
    // /api/langs returns bare codes, e.g. ["zh", "fr", "es"].
    _bookLangs = await api('GET', '/api/langs?available=1') || ['zh'];
  } catch (e) {
    _bookLangs = ['zh'];
  }
  return _bookLangs;
}

async function openBooks() {
  navPush('books');
  _bookState.bookId = null;
  showView('books');
  document.getElementById('view-books-content').innerHTML =
    '<p class="keymap-hint">Loading…</p>';
  await _loadBookLangs();
  try {
    const data = await api('GET', '/api/books');
    _renderBookList(data.books || []);
  } catch (e) {
    document.getElementById('view-books-content').innerHTML =
      `<p class="keymap-hint">Could not load books: ${_escHtml(e.message || 'error')}</p>`;
  }
}

function _bookLangOptions(selected) {
  return (_bookLangs || []).map(l =>
    `<option value="${_escHtml(l)}"${l === selected ? ' selected' : ''}>${_escHtml(_LANG_TAB_LABELS[l] || l)}</option>`
  ).join('');
}

function _renderBookList(books) {
  const rows = books.map(b => {
    const progress = Object.entries(b.progress || {})
      .map(([lang, page]) => `${_escHtml(lang)} p.${page}`).join(' · ');
    const chaptersBtn = b.format === 'epub'
      ? `<button class="word-table-btn" onclick="openBookChapters(${b.id})" title="Chapter summaries">📖</button>`
      : '';
    return `<tr>
      <td><a href="#" onclick="event.preventDefault();openBook(${b.id})">${_escHtml(b.title)}</a></td>
      <td>${_escHtml(b.author || '')}</td>
      <td>${_escHtml(b.format)} · ${_escHtml(b.source_lang)}</td>
      <td>${b.page_count}</td>
      <td class="keymap-hint">${progress || '—'}</td>
      <td>${chaptersBtn}<button class="word-table-btn" onclick="editBook(${b.id})" title="Edit title / author / language">✏️</button><button class="word-table-btn" onclick="deleteBook(${b.id})" title="Delete this book">🗑</button></td>
    </tr>`;
  }).join('');

  document.getElementById('view-books-content').innerHTML = `
    <div class="keymap-panel">
      <h2 class="keymap-heading">Upload a book</h2>
      <p class="keymap-hint">EPUB or PDF in German, English or Chinese. It is
        split into reading pages once, then translated page by page into the
        language you pick when you open it (a Chinese book read in Chinese
        skips translation and is only annotated). Scanned PDFs (no text
        layer) cannot be read.</p>
      <div class="book-upload-row">
        <input type="file" id="book-file" accept=".epub,.pdf">
        <input type="text" id="book-title" placeholder="Title (optional)">
        <select id="book-source-lang">
          <option value="">Detect language</option>
          <option value="de">German</option>
          <option value="en">English</option>
          <option value="zh">Chinese</option>
        </select>
        <button class="btn-secondary" id="book-upload-btn" onclick="doBookUpload()">Upload</button>
      </div>
      <p class="keymap-hint" id="book-upload-status"></p>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">Your books</h2>
      ${rows
        ? `<div class="word-table-wrap"><table class="cost-table cost-table-compact">
             <thead><tr><th>Title</th><th>Author</th><th>Format</th><th>Pages</th><th>Progress</th><th></th></tr></thead>
             <tbody>${rows}</tbody></table></div>`
        : '<p class="keymap-hint">No books yet.</p>'}
    </div>`;
}

async function doBookUpload() {
  const fileInput = document.getElementById('book-file');
  const btn = document.getElementById('book-upload-btn');
  const status = document.getElementById('book-upload-status');
  const file = fileInput && fileInput.files && fileInput.files[0];
  if (!file) { showError('Pick an EPUB or PDF file first'); return; }

  const form = new FormData();
  form.append('file', file);
  const title = (document.getElementById('book-title').value || '').trim();
  if (title) form.append('title', title);
  const srcLang = document.getElementById('book-source-lang').value;
  if (srcLang) form.append('source_lang', srcLang);

  btn.disabled = true;
  status.textContent = 'Uploading…';
  let jobId;
  try {
    // Not api(): that helper sends JSON, and this is a multipart upload.
    const resp = await fetch('/api/books', { method: 'POST', body: form });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || `Upload failed (${resp.status})`);
    jobId = data.job_id;
  } catch (e) {
    btn.disabled = false;
    status.textContent = '';
    showError(e.message || 'Upload failed');
    return;
  }

  status.textContent = 'Reading the file…';
  const poll = async () => {
    let job;
    try {
      job = await api('GET', `/api/books/upload-progress/${jobId}`);
    } catch (e) {
      btn.disabled = false;
      status.textContent = '';
      showError(e.message || 'Lost track of the upload');
      return;
    }
    if (job.status === 'running') { setTimeout(poll, 1500); return; }
    btn.disabled = false;
    if (job.status === 'error') {
      status.textContent = '';
      // The server's reason is the whole point here — "no text layer",
      // "DRM-protected", "unsupported file type" all need saying out loud.
      showError(job.error || 'Could not read this file');
      return;
    }
    status.textContent = job.message || 'Done';
    fileInput.value = '';
    document.getElementById('book-title').value = '';
    openBooks();
  };
  setTimeout(poll, 1500);
}

// Three sequential single-field prompts rather than a custom modal (#882):
// this reuses the same showPrompt() every other rename flow in the app uses
// (see renameDeck), instead of one-off modal markup for three fields.
async function editBook(id) {
  let book;
  try {
    const data = await api('GET', '/api/books');
    book = (data.books || []).find(b => b.id === id);
  } catch (e) { /* fall through to the not-found check below */ }
  if (!book) { showError('Could not load this book'); return; }

  const title = await showPrompt('Title', book.title);
  if (title === null) return;
  if (!title.trim()) { showError('Title cannot be empty'); return; }

  const author = await showPrompt('Author (optional)', book.author || '');
  if (author === null) return;

  const sourceLang = await showPrompt('Source language: de, en, or zh', book.source_lang);
  if (sourceLang === null) return;
  if (!['de', 'en', 'zh'].includes(sourceLang.trim())) {
    showError('Source language must be "de", "en", or "zh"');
    return;
  }

  try {
    await api('PATCH', `/api/books/${id}`,
      { title: title.trim(), author: author.trim(), source_lang: sourceLang.trim() });
  } catch (e) {
    showError(e.message || 'Could not update book');
    return;
  }
  openBooks();
}

async function deleteBook(id) {
  if (!await showConfirm('Delete this book, its pages and all cached translations?')) return;
  try {
    await api('DELETE', `/api/books/${id}`);
    openBooks();
  } catch (e) {
    showError(e.message || 'Could not delete the book');
  }
}

// ── Reader ─────────────────────────────────────────────────────────────────

async function openBook(id, pageNo, lang) {
  navPush(`books:${id}`);
  _bookState.bookId = id;
  const langs = await _loadBookLangs();
  const wanted = lang || _bookState.lang || activeLang();
  _bookState.lang = langs.includes(wanted) ? wanted : (langs[0] || 'zh');
  showView('books');
  // No page given → continue where this book was left off in this language.
  if (pageNo == null) {
    try {
      const data = await api('GET', '/api/books');
      const book = (data.books || []).find(b => b.id === id);
      pageNo = (book && book.progress && book.progress[_bookState.lang]) || 1;
    } catch (e) {
      pageNo = 1;
    }
  }
  _showBookPage(pageNo);
}

async function _showBookPage(pageNo) {
  const id = _bookState.bookId;
  if (!id || _bookState.loading) return;
  _bookState.loading = true;
  // #1082: turning the page no longer stops audio that's actually playing —
  // same reasoning as closeKnowledgeDetail: a page turn just means THIS
  // container's DOM is about to be replaced, not that Daniel wants the
  // reading to stop (if the page currently playing is a different one than
  // the one being turned to, _raBarHtml renders a "Play this instead"
  // affordance for the new page rather than silently taking over). Only the
  // DOM-bound highlight is torn down here; _raAfterRender rebuilds it
  // against whichever page's container next becomes the active player's.
  if (window.CSS && CSS.highlights) CSS.highlights.delete('readalong');
  _raPlayer.map = null;
  _raPlayer.mapReason = '';
  document.getElementById('view-books-content').innerHTML =
    '<p class="keymap-hint">Translating this page…</p>';
  let page;
  try {
    page = await api('GET', `/api/books/${id}/page/${pageNo}?lang=${encodeURIComponent(_bookState.lang)}`);
  } catch (e) {
    _bookState.loading = false;
    document.getElementById('view-books-content').innerHTML = `
      <div class="keymap-panel">
        <p class="keymap-hint">Could not render page ${pageNo}: ${_escHtml(e.message || 'error')}</p>
        <button class="btn-secondary" onclick="openBooks()">← Back to books</button>
      </div>`;
    return;
  }
  _bookState.loading = false;
  if (_bookState.bookId !== id) return;   // navigated away while translating
  _bookState.pageNo = page.page_no;
  _bookState.pageCount = page.page_count;
  _renderBookPage(page);
  // Fire-and-forget: remembering the position must never block reading, and a
  // failed save just means resuming a page early next time.
  api('POST', `/api/books/${id}/progress`,
      { lang: _bookState.lang, page_no: page.page_no }).catch(() => {});
  _prefetchBookPage(page.page_no + 1);
}

// Render the page after this one into the server-side cache while Daniel
// reads. The response is thrown away — the point is the cached rendition.
// #1050: also warms next page's read-along audio track, but ONLY if this
// page already has a ready one — otherwise every page turn in a book Daniel
// isn't using read-along for would silently start paying for a TTS run
// nobody asked for.
function _prefetchBookPage(pageNo) {
  const id = _bookState.bookId;
  if (!id || pageNo > _bookState.pageCount) return;
  const wantAudio = !!_raTrackFor(_raOwnerForBookPage(_bookState.pageId, _bookState.lang));
  fetch(`/api/books/${id}/page/${pageNo}?lang=${encodeURIComponent(_bookState.lang)}`)
    .then(r => wantAudio && r.ok ? r.json() : null)
    .then(page => { if (page && page.page_id) _prefetchBookAudio(page.page_id, _bookState.lang); })
    .catch(() => {});
}

// Never synthesizes more than this one page ahead — a whole book is hours
// of server CPU. Failure is silent: this only saves Daniel a wait, it isn't
// the feature itself.
function _prefetchBookAudio(pageId, lang) {
  const owner = _raOwnerForBookPage(pageId, lang);
  api('POST', `/api/audio/track?owner_kind=${owner.kind}&owner_id=${owner.id}` +
    `&lang=${encodeURIComponent(owner.lang)}&variant=${encodeURIComponent(owner.variant)}`)
    .catch(() => {});
}

function _renderBookPage(page) {
  setWordTable(page.new_words || [], page.lang);
  const ref = page.ref_label ? ` · ${_escHtml(page.ref_label)}` : '';
  const atStart = page.page_no <= 1;
  const atEnd = page.page_no >= page.page_count;
  _bookState.pageId = page.page_id;
  // #1082: so _raOwnerForBookPage can label the mini player without having
  // to thread title/author through every call site that builds an owner.
  _bookState.title = page.title;
  _bookState.author = page.author || '';
  document.getElementById('view-books-content').innerHTML = `
    <div class="book-reader-head">
      <button class="btn-secondary" onclick="openBooks()">← Books</button>
      <span class="book-reader-title">${_escHtml(page.title)}${page.author ? ` · ${_escHtml(page.author)}` : ''}</span>
      <button class="btn-secondary" onclick="openBookChapters(${_bookState.bookId})" title="Chapter summaries">📖 Chapters</button>
      <select id="book-lang-select" onchange="changeBookLang(this.value)" title="Reading language">
        ${_bookLangOptions(page.lang)}
      </select>
    </div>
    <div id="book-readalong-bar">${_raBarHtml(_raOwnerForBookPage(page.page_id, page.lang))}</div>
    <div class="keymap-panel book-page" id="book-page-text">${_summaryZhHtml(page.text || '')}</div>
    <div class="book-reader-nav">
      <button class="btn-secondary" onclick="turnBookPage(-1)" ${atStart ? 'disabled' : ''}>← Prev</button>
      <span class="keymap-hint">
        <input type="number" id="book-jump" min="1" max="${page.page_count}"
               value="${page.page_no}" onchange="jumpToBookPage(this.value)"> / ${page.page_count}${ref}
      </span>
      <button class="btn-secondary" onclick="turnBookPage(1)" ${atEnd ? 'disabled' : ''}>Next →</button>
    </div>
    <div class="keymap-panel">
      <h2 class="keymap-heading">New words on this page</h2>
      ${wordTableHtml('Nothing above your level on this page.')}
    </div>`;
  _makeWordsTappable(document.querySelector('#view-books-content .book-page'));
  // #1050: must run AFTER _makeWordsTappable() — same ordering requirement
  // _renderKnowledgeDetail follows for the episode case (see its comment):
  // it inserts the .tap-word spans the read-along map has to walk around,
  // and the container needs to already be live DOM for the TreeWalker to
  // find anything.
  _raAfterRender(_raOwnerForBookPage(page.page_id, page.lang));
}

function turnBookPage(delta) {
  const next = _bookState.pageNo + delta;
  if (next < 1 || next > _bookState.pageCount) return;
  _showBookPage(next);
}

function jumpToBookPage(value) {
  const page = parseInt(value, 10);
  if (!page || page < 1 || page > _bookState.pageCount) {
    showError(`Enter a page between 1 and ${_bookState.pageCount}`);
    return;
  }
  _showBookPage(page);
}

// Refreshes just the read-along bar (and its highlight map) inside the
// currently displayed book page, without rebuilding the whole page — a full
// _renderBookPage() re-render on every track-generation callback would cost
// scroll position for nothing, same reasoning as _raUpdateBar() vs a full
// _renderKnowledgeDetail() on every playback tick.
function _refreshBookReadalongBar(pageId) {
  if (_bookState.pageId !== pageId) return;   // navigated away already
  const el = document.getElementById('book-readalong-bar');
  if (!el) return;
  const owner = _raOwnerForBookPage(pageId, _bookState.lang);
  el.innerHTML = _raBarHtml(owner);
  _raAfterRender(owner);
}

// Switching language re-reads the same page in the new one; each language
// keeps its own reading position, so the position is saved under the new
// language from here on.
function changeBookLang(lang) {
  _bookState.lang = lang;
  _showBookPage(_bookState.pageNo);
}

// ── Chapters (#864) ──────────────────────────────────────────────────────────
// Table of contents + per-chapter Chinese summary, generated on demand
// (Daniel clicks "Generate", nothing runs automatically — a chapter is a
// real AI call, unlike a page translation which is free Google Translate).
let _bookChaptersTitle = '';
let _bookChaptersFormat = '';

async function openBookChapters(bookId) {
  _bookState.bookId = bookId;
  // Same language the reader is showing this book in — falls back to the
  // active main-page language tab when chapters are opened straight from
  // the book list (reader never opened yet this session), matching openBook().
  const langs = await _loadBookLangs();
  const wanted = _bookState.lang || activeLang();
  _bookState.lang = langs.includes(wanted) ? wanted : (langs[0] || 'zh');
  showView('books');
  document.getElementById('view-books-content').innerHTML =
    '<p class="keymap-hint">Loading chapters…</p>';
  try {
    const data = await api('GET', '/api/books');
    const book = (data.books || []).find(b => b.id === bookId);
    _bookChaptersTitle = book ? book.title : '';
    _bookChaptersFormat = book ? book.format : '';
  } catch (e) { _bookChaptersTitle = ''; _bookChaptersFormat = ''; }

  let data;
  try {
    data = await api('GET', `/api/books/${bookId}/chapters?lang=${encodeURIComponent(_bookState.lang)}`);
  } catch (e) {
    document.getElementById('view-books-content').innerHTML = `
      <div class="keymap-panel">
        <p class="keymap-hint">Could not load chapters: ${_escHtml(e.message || 'error')}</p>
        <button class="btn-secondary" onclick="openBooks()">← Back to books</button>
      </div>`;
    return;
  }
  _renderBookChapters(bookId, data);
}

function _renderBookChapters(bookId, data) {
  const head = `
    <div class="book-reader-head">
      <button class="btn-secondary" onclick="openBook(${bookId})">← Reader</button>
      <span class="book-reader-title">${_escHtml(_bookChaptersTitle)} — Chapters</span>
    </div>`;

  if (!data.available) {
    // Rescan (#881) only makes sense for EPUBs: a PDF's ref_label is its
    // real page number, not a chapter marker, so "no chapters" there is
    // permanent, not a stale pre-#881 upload.
    const rescanBtn = _bookChaptersFormat === 'epub'
      ? `<button class="btn-secondary" id="book-rescan-btn" onclick="doRescanBookChapters(${bookId})">↻ 重新识别章节</button>`
      : '';
    document.getElementById('view-books-content').innerHTML = head + `
      <div class="keymap-panel">
        <p class="keymap-hint">${_escHtml(data.reason || 'No chapters available for this book.')}</p>
        ${rescanBtn}
      </div>`;
    return;
  }

  const rows = data.chapters.map(ch => {
    const label = ch.title_zh || ch.ref_label || `第${ch.number}章`;
    const pages = `p.${ch.start_page}–${ch.end_page}`;
    let action;
    if (ch.status === 'summarized') {
      action = `<button class="word-table-btn" onclick="openBookChapterSummary(${bookId}, ${ch.number})">阅读摘要</button>`;
    } else if (ch.status === 'error') {
      action = `<button class="word-table-btn" id="ch-sum-btn-${ch.number}" onclick="doSummarizeChapter(${bookId}, ${ch.number})">↻ 重试</button>`;
    } else {
      action = `<button class="word-table-btn" id="ch-sum-btn-${ch.number}" onclick="doSummarizeChapter(${bookId}, ${ch.number})">✨ 生成摘要</button>`;
    }
    const errorRow = ch.status === 'error' && ch.error
      ? `<div class="keymap-hint book-chapter-error" id="ch-sum-err-${ch.number}">${_escHtml(ch.error)}</div>` : '';
    const conceptRow = ch.status === 'summarized' && ch.concept_zh
      ? `<div class="keymap-hint book-chapter-concept">${_escHtml(ch.concept_zh)}</div>` : '';
    // rendition_error (#894): the translation into the current reading
    // language failed — the row above still shows the Chinese fields, this
    // just explains why they're not in that language.
    const renditionErrorRow = ch.rendition_error
      ? `<div class="keymap-hint book-chapter-error">译文生成失败：${_escHtml(ch.rendition_error)}</div>` : '';
    return `<div class="book-chapter-row" id="ch-row-${ch.number}">
      <div class="book-chapter-main">
        <span class="book-chapter-number">${ch.number}.</span>
        <span class="book-chapter-title">${_escHtml(label)}</span>
        <span class="keymap-hint">${pages}</span>
        ${action}
      </div>
      ${conceptRow}
      ${errorRow}
      ${renditionErrorRow}
    </div>`;
  }).join('');

  document.getElementById('view-books-content').innerHTML = head + `
    <div class="keymap-panel">${rows}</div>`;
}

async function doRescanBookChapters(bookId) {
  const btn = document.getElementById('book-rescan-btn');
  if (btn) { btn.disabled = true; btn.textContent = '重新识别中…'; }
  try {
    await api('POST', `/api/books/${bookId}/rescan-chapters`);
  } catch (e) {
    if (btn) { btn.disabled = false; btn.textContent = '↻ 重新识别章节'; }
    showError(e.message || 'Could not rescan chapters');
    return;
  }
  openBookChapters(bookId);
}

async function doSummarizeChapter(bookId, number) {
  const btn = document.getElementById(`ch-sum-btn-${number}`);
  if (btn) { btn.disabled = true; btn.textContent = '生成中…'; }
  // A regenerate must not leave the popup showing the previous summary, in
  // any cached language — the server already cleared every rendition too
  // (database.save_chapter_summary → delete_chapter_renditions, #894).
  Object.keys(_bookChapterCache)
    .filter(k => k.startsWith(`${bookId}:${number}:`))
    .forEach(k => delete _bookChapterCache[k]);
  try {
    await api('POST', `/api/books/${bookId}/chapters/${number}/summarize`);
  } catch (e) {
    if (btn) { btn.disabled = false; btn.textContent = '✨ 生成摘要'; }
    showError(e.message || 'Could not start summarization');
    return;
  }
  _pollBookChapter(bookId, number);
}

async function _pollBookChapter(bookId, number, attempt) {
  attempt = attempt || 0;
  let chapter;
  try {
    chapter = await api('GET', `/api/books/${bookId}/chapters/${number}`);
  } catch (e) {
    // Lost track — reload the whole list rather than polling forever.
    openBookChapters(bookId);
    return;
  }
  if (chapter.status === 'pending' && attempt < 120) {
    setTimeout(() => _pollBookChapter(bookId, number, attempt + 1), 2000);
    return;
  }
  // Re-render just this row's data via a full reload — chapter lists are
  // short, and this keeps one source of truth for the row markup.
  try {
    const data = await api('GET', `/api/books/${bookId}/chapters?lang=${encodeURIComponent(_bookState.lang)}`);
    if (_bookState.bookId === bookId) _renderBookChapters(bookId, data);
  } catch (e) { /* the button will just stay in its loading state */ }
}

const _bookChapterCache = {}; // `${bookId}:${number}:${lang}` → full chapter (#894: keyed by
                               // language too, or switching languages would show a stale rendition)

async function openBookChapterSummary(bookId, number) {
  const overlay = document.getElementById('kahneman-examples-overlay');
  const modal   = document.getElementById('kahneman-examples-modal');
  const titleEl = document.getElementById('kahneman-examples-title');
  const bodyEl  = document.getElementById('kahneman-examples-body');
  titleEl.textContent = `第${number}章`;
  bodyEl.innerHTML = '<div class="kahneman-examples-loading">加载中…</div>';
  overlay.style.display = '';
  modal.style.display = '';

  const lang = _bookState.lang || 'zh';
  const key = `${bookId}:${number}:${lang}`;
  let chapter = _bookChapterCache[key];
  if (!chapter) {
    try {
      chapter = await api('GET', `/api/books/${bookId}/chapters/${number}?lang=${encodeURIComponent(lang)}`);
      _bookChapterCache[key] = chapter;
    } catch (e) {
      bodyEl.innerHTML = '';
      bodyEl.appendChild(document.createTextNode('加载失败：' + (e.message || 'error')));
      return;
    }
  }
  if (modal.style.display === 'none') return; // closed while loading

  titleEl.textContent = chapter.title_zh || `第${number}章`;
  bodyEl.innerHTML = '';
  if (chapter.rendition_error) {
    // Translation into the current reading language failed — everything
    // below is still the Chinese original, this just says why (#894).
    const warn = document.createElement('div');
    warn.className = 'keymap-hint book-chapter-error';
    warn.textContent = '译文生成失败，以下为中文原文：' + chapter.rendition_error;
    bodyEl.appendChild(warn);
  }
  if (chapter.title_en) {
    const en = document.createElement('div');
    en.className = 'kahneman-title-en';
    en.textContent = chapter.title_en;
    bodyEl.appendChild(en);
  }
  if (chapter.concept_zh) {
    const concept = document.createElement('div');
    concept.className = 'kahneman-summary';
    concept.textContent = chapter.concept_zh;
    bodyEl.appendChild(concept);
  }
  if (chapter.summary_zh) {
    const label = document.createElement('div');
    label.className = 'kahneman-examples-label';
    label.textContent = '本章摘要';
    bodyEl.appendChild(label);
    const detail = document.createElement('div');
    detail.className = 'kahneman-detail';
    detail.textContent = chapter.summary_zh;
    bodyEl.appendChild(detail);
  }
  if (chapter.examples_zh && chapter.examples_zh.length) {
    const label = document.createElement('div');
    label.className = 'kahneman-examples-label';
    label.textContent = '书中原句';
    bodyEl.appendChild(label);
    chapter.examples_zh.forEach(ex => {
      const p = document.createElement('p');
      p.className = 'kahneman-example';
      p.textContent = ex;
      bodyEl.appendChild(p);
    });
  } else {
    const empty = document.createElement('div');
    empty.className = 'kahneman-examples-loading';
    empty.textContent = '本章暂无原句摘录。';
    bodyEl.appendChild(empty);
  }
}

// ── Chat about a knowledge item (#945) ──────────────────────────────────────
// Follow-up questions about the material, saved server-side so they are still
// there on the next visit. Every message is rendered with textContent — the
// answers are model-written text and never touch innerHTML (same rule /dict
// follows, #746).

// The model dropdown's options. static/index.html already carries two copies
// of this list for the story modals; this is deliberately a third *place* but
// the only one in JS — do not add a fourth by copying it into a template
// string somewhere else.
const KNOWLEDGE_CHAT_MODELS = [
  ['gpt-6-luna', 'GPT-6 Luna — OpenAI, default'],
  ['gpt-6-sol', 'GPT-6 Sol — OpenAI, balanced'],
  ['gpt-6.2-sol', 'GPT-6.2 Sol — OpenAI, balanced + newest'],
  ['gpt-6.1-sol', 'GPT-6.1 Sol — OpenAI, balanced'],
  ['gpt-6-astra', 'GPT-6 Astra — OpenAI flagship'],
  ['deepseek-v4-flash', 'DeepSeek V4 Flash — cheap, reliable'],
  ['deepseek-v4-pro', 'DeepSeek V4 Pro — higher quality'],
  ['glm-4.7', 'GLM-4.7 — Zhipu, best Chinese value'],
  ['glm-5', 'GLM-5 — Zhipu flagship'],
  ['glm-4.7-flash', 'GLM-4.7-Flash — Zhipu, free'],
  ['qwen-turbo', 'Qwen Turbo — Alibaba, cheap'],
  ['claude-haiku-4-5-20251001', 'Haiku — Anthropic fast'],
  ['claude-sonnet-4-6', 'Sonnet — Anthropic balanced'],
  ['claude-opus-4-6', 'Opus — Anthropic flagship'],
  ['gpt-5-mini', 'GPT-5 Mini — OpenAI, cheap'],
  ['gpt-5.6-luna', 'GPT-5.6 Luna — OpenAI, cheap + newest'],
  ['gpt-5.6-terra', 'GPT-5.6 Terra — OpenAI, balanced'],
  ['gpt-5.6-sol', 'GPT-5.6 Sol — OpenAI flagship'],
];

function _knowledgeChatModel() {
  const saved = localStorage.getItem('knowledgeChatModel');
  return KNOWLEDGE_CHAT_MODELS.some(m => m[0] === saved) ? saved : KNOWLEDGE_CHAT_MODELS[0][0];
}

// The chat panel's markup. Rendered only when the item actually has material
// to talk about — an input box that could only ever produce a 400 is worse
// than no box at all.
function _knowledgeChatHtml(ep) {
  const hasMaterial = !!((ep.transcript_zh || '').trim() || (ep.summary_de || '').trim());
  if (!hasMaterial) return '';
  const current = _knowledgeChatModel();
  const options = KNOWLEDGE_CHAT_MODELS
    .map(([value, label]) => `<option value="${_escHtml(value)}"${value === current ? ' selected' : ''}>${_escHtml(label)}</option>`)
    .join('');
  return `
    <div class="keymap-panel">
      <h2 class="keymap-heading">💬 Chat</h2>
      <div id="knowledge-chat-log" class="knowledge-chat-log"></div>
      <div class="knowledge-chat-input">
        <textarea id="knowledge-chat-text" class="edit-input" rows="2"
                  placeholder="Ask about this text… (Ctrl/⌘+Enter to send)"
                  onkeydown="_knowledgeChatKey(event)"></textarea>
        <div class="knowledge-chat-controls">
          <select id="knowledge-chat-model" class="edit-input" onchange="_knowledgeChatModelChanged(this)">${options}</select>
          <button id="knowledge-chat-send" class="btn-secondary" onclick="doKnowledgeChatSend()">Send</button>
          <button id="knowledge-chat-clear" class="btn-secondary" onclick="doKnowledgeChatClear()">🗑 Clear chat</button>
        </div>
      </div>
    </div>`;
}

function _knowledgeChatModelChanged(sel) {
  localStorage.setItem('knowledgeChatModel', sel.value);
}

function _knowledgeChatKey(ev) {
  if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) {
    ev.preventDefault();
    doKnowledgeChatSend();
  }
}

// Append one message bubble. textContent only, so a model that writes markup
// gets displayed, not executed.
function _appendKnowledgeChatMessage(msg) {
  const log = document.getElementById('knowledge-chat-log');
  if (!log) return;
  const empty = log.querySelector('.knowledge-chat-empty');
  if (empty) empty.remove();
  const row = document.createElement('div');
  row.className = 'knowledge-chat-msg knowledge-chat-' + (msg.role === 'assistant' ? 'ai' : 'me');
  const who = document.createElement('div');
  who.className = 'knowledge-chat-who';
  who.textContent = msg.role === 'assistant' ? (msg.model || 'AI') : 'You';
  const body = document.createElement('div');
  body.className = 'knowledge-chat-body';
  body.textContent = msg.content || '';
  row.appendChild(who);
  row.appendChild(body);
  log.appendChild(row);
  log.scrollTop = log.scrollHeight;
}

function _renderKnowledgeChatLog(messages) {
  const log = document.getElementById('knowledge-chat-log');
  if (!log) return;
  log.textContent = '';
  if (!messages.length) {
    const hint = document.createElement('p');
    hint.className = 'keymap-hint knowledge-chat-empty';
    hint.textContent = 'No questions asked about this item yet.';
    log.appendChild(hint);
    return;
  }
  messages.forEach(_appendKnowledgeChatMessage);
}

// Loaded after the detail view renders. A failed load shows why instead of an
// empty log that looks like "you never asked anything".
async function _loadKnowledgeChat(episodeId) {
  if (!document.getElementById('knowledge-chat-log')) return;
  try {
    const data = await api('GET', `/api/knowledge/${episodeId}/chat`);
    if (_podcastDetailEpisodeId !== episodeId) return; // navigated away
    _renderKnowledgeChatLog(data.messages || []);
  } catch (e) {
    const log = document.getElementById('knowledge-chat-log');
    if (log) log.textContent = 'Could not load the chat: ' + (e.message || 'error');
  }
}

async function doKnowledgeChatSend() {
  const box = document.getElementById('knowledge-chat-text');
  const btn = document.getElementById('knowledge-chat-send');
  const id = _podcastDetailEpisodeId;
  if (!box || !btn || !id) return;
  const message = box.value.trim();
  if (!message) return;
  const model = document.getElementById('knowledge-chat-model')?.value || undefined;
  btn.disabled = true;
  btn.textContent = 'Thinking…';
  try {
    const data = await api('POST', `/api/knowledge/${id}/chat`, { message, model });
    if (_podcastDetailEpisodeId !== id) return; // navigated away mid-answer
    (data.messages || []).forEach(_appendKnowledgeChatMessage);
    // Only clear the box once the turn is safely stored — a failed call must
    // leave his question where he can just press Send again.
    box.value = '';
  } catch (e) {
    showError(e.message || 'Chat failed');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Send';
  }
}

async function doKnowledgeChatClear() {
  const id = _podcastDetailEpisodeId;
  const log = document.getElementById('knowledge-chat-log');
  if (!id || !log) return;
  // Nothing stored yet: the DELETE would honestly 404 (the route refuses to
  // pretend), which as an error popup would just be confusing noise here.
  if (!log.querySelector('.knowledge-chat-msg')) return;
  if (!await showConfirm('Delete this conversation? This cannot be undone.')) return;
  try {
    await api('DELETE', `/api/knowledge/${id}/chat`);
  } catch (e) {
    showError(e.message || 'Could not clear the chat');
    return;
  }
  _renderKnowledgeChatLog([]);
}

// ---------------------------------------------------------------------------
// 📬 Mailbox (#960)
//
// Daniel subscribes to newsletters with his Gmail address and picks what is
// worth reading here — the same "process" button a podcast episode has. The
// list is a live IMAP view, never a mirror: every render re-fetches, so it
// can't go stale against the real inbox, and nothing about his mail is
// stored on the server unless he presses Process on it.
// ---------------------------------------------------------------------------

const _MAILBOX_PAGE = 50;

const _mailboxState = {
  offset: 0,
  query: '',
  total: 0,
  uidvalidity: '',
  messages: [],
  busy: null,     // uid currently being processed — one at a time, see below
  notice: null,   // {text, error} shown under the toolbar
  range: 'week',  // 'week' | 'month' | 'all' (#968) — this week by default
  hidden: 0,      // mails from blocked senders left out of this page
  senders: null,  // aggregated sender list, loaded on first switch
  sendersBusy: null,
};

// This page has no toast mechanism to borrow (the rest of the app reports
// per-row results in the button itself), so results land in one line under
// the toolbar. Cleared on every navigation so a stale "Processing…" can't
// outlive the page it belonged to.
function _mailboxNotice(text, error) {
  _mailboxState.notice = text ? { text, error: !!error } : null;
  // The same senders are reachable from two screens (#988): the ⚡ button on
  // an inbox row and the Subscriptions list. Re-render whichever is on screen
  // — repainting the inbox over the Subscriptions screen would swap the page
  // out from under the click that caused it.
  if (_knowledgeScreen === 'subs') _renderKnowledgeSubs();
  else _renderMailbox();
}

async function openMailbox() {
  navPush('knowledge:mailbox');
  _mailboxState.offset = 0;
  _mailboxState.query = '';
  _mailboxState.notice = null;
  _clearPodcastPoll();
  _podcastCurrentFeedId = null;
  _knowledgeScreen = 'mailbox';
  showView('knowledge');
  await _loadMailbox();
}

async function _loadMailbox() {
  _mailboxState.notice = null;
  const el = document.getElementById('view-knowledge-content');
  if (!el) return;
  // Keep the chrome around the placeholder: a slow or failing mailbox must
  // still say which screen it is.
  el.innerHTML = `${_mailboxTabs()}<p class="keymap-hint">Loading inbox…</p>`;
  try {
    const params = new URLSearchParams({
      offset: _mailboxState.offset,
      limit: _MAILBOX_PAGE,
      range: _mailboxState.range,
    });
    if (_mailboxState.query) params.set('q', _mailboxState.query);
    const data = await api('GET', `/api/mailbox?${params}`);
    _mailboxState.total = data.total || 0;
    _mailboxState.uidvalidity = data.uidvalidity || '';
    _mailboxState.messages = data.messages || [];
    _mailboxState.hidden = data.hidden || 0;
    _renderMailbox();
  } catch (e) {
    // The server's message says which of the two it is — mailbox
    // unreachable vs. credentials missing — so it is shown verbatim
    // rather than replaced by a generic "could not load".
    el.innerHTML = `${_mailboxTabs()}<p class="keymap-hint">Could not load the inbox: ${_escHtml(e.message || 'error')}</p>`;
  }
}

function _mailboxDate(raw) {
  const d = new Date(raw);
  if (isNaN(d)) return _escHtml(raw || '');
  return d.toLocaleDateString(undefined, { day: '2-digit', month: '2-digit', year: '2-digit' });
}

const _MAILBOX_RANGES = [['week', 'This week'], ['month', '4 weeks'], ['all', 'All']];

function _mailboxRangePicker() {
  return `<select class="opt-input mailbox-range" onchange="setMailboxRange(this.value)">
    ${_MAILBOX_RANGES.map(([v, label]) =>
      `<option value="${v}"${_mailboxState.range === v ? ' selected' : ''}>${label}</option>`).join('')}
  </select>`;
}

function setMailboxRange(range) {
  _mailboxState.range = range;
  _mailboxState.offset = 0;
  // The sender counts are per range, so a cached scan for the old range
  // must not be shown under the new one's label.
  _mailboxState.senders = null;
  if (_knowledgeScreen === 'subs') _loadMailboxSenders();
  else _loadMailbox();
}

// The inbox screen's chrome. Subscribing/unsubscribing is deliberately NOT a
// tab here any more (#988) — it lives on the Subscriptions screen, so that
// "where do I manage what I get" has exactly one answer.
function _mailboxTabs() {
  return `
    <div class="knowledge-header">
      <h2 class="keymap-heading" style="margin:0">Inbox</h2>
      <span style="flex:1"></span>
      <button class="btn-secondary" onclick="openKnowledgeSubs('newsletters')"
              title="Manage which senders are processed automatically">📡 Subscriptions</button>
    </div>`;
}

async function _loadMailboxSenders(refresh) {
  const el = document.getElementById('view-knowledge-content');
  if (el) el.innerHTML = `${_subsTabsHtml()}<p class="keymap-hint">Scanning the mailbox…</p>`;
  try {
    const data = await api('GET',
      `/api/mailbox/senders?range=${_mailboxState.range}${refresh ? '&refresh=1' : ''}`);
    _mailboxState.senders = data.senders || [];
    // A scan failure still returns the configured senders, so unsubscribing
    // works even while IMAP is down — but say so rather than showing a list
    // that silently lost everyone Daniel never subscribed to.
    _mailboxState.notice = data.error
      ? { text: `Could not read the mailbox (${data.error}) — showing subscribed senders only.`, error: true }
      : null;
    _renderMailboxSenders();
  } catch (e) {
    if (el) el.innerHTML = `${_subsTabsHtml()}<p class="keymap-hint">Could not load senders: ${_escHtml(e.message || 'error')}</p>`;
  }
}

function _renderMailboxSenders() {
  if (_knowledgeScreen !== 'subs') return;
  _renderKnowledgeSubs();
}

function _mailboxSendersBodyHtml() {
  const st = _mailboxState;
  const rows = (st.senders || []).map(sn => {
    const busy = st.sendersBusy === sn.address;
    return `
      <div class="mailbox-row${sn.auto_process ? ' mailbox-row-sub' : ''}${sn.blocked ? ' mailbox-row-blocked' : ''}">
        <div class="mailbox-meta">
          <span class="mailbox-from" title="${_escHtml(sn.address)}">${_escHtml(sn.address)}</span>
          <span class="mailbox-date">${sn.count} mail${sn.count === 1 ? '' : 's'}${sn.last_date ? ' · ' + _mailboxDate(sn.last_date) : ''}</span>
        </div>
        <div class="mailbox-subject">${_escHtml(sn.name)}</div>
        <div class="mailbox-actions">
          <button class="btn-secondary mailbox-btn" onclick="filterMailboxBySender('${_escHtml(sn.address)}')" title="Show this sender's mail">📥</button>
          <button class="mailbox-auto${sn.auto_process ? ' on' : ''}"${busy || sn.blocked ? ' disabled' : ''}
                  onclick="toggleMailSender('${_escHtml(sn.address)}', ${sn.auto_process ? 'false' : 'true'}, '${_escHtml(sn.name)}')">
            ${sn.auto_process ? '⚡ Subscribed' : 'Subscribe'}
          </button>
          <button class="mailbox-block${sn.blocked ? ' on' : ''}"
                  title="${sn.blocked ? 'Show this sender again' : 'Hide this sender from the list and never process it'}"
                  onclick="blockMailSender('${_escHtml(sn.address)}', ${sn.blocked ? 'false' : 'true'}, '${_escHtml(sn.name)}')">
            ${sn.blocked ? 'Unblock' : '🚫'}
          </button>
        </div>
      </div>`;
  }).join('');

  return `
    <div class="mailbox-toolbar">
      <span class="keymap-hint" style="flex:1">
        Counts are for the selected period. Subscribing processes every <em>future</em>
        mail from that sender automatically — it does not go back over old ones.
      </span>
      ${_mailboxRangePicker()}
      <button class="btn-secondary" onclick="_loadMailboxSenders(true)" title="Rescan the mailbox">⟳</button>
    </div>
    ${st.notice ? `<p class="mailbox-notice${st.notice.error ? ' error' : ''}">${_escHtml(st.notice.text)}</p>` : ''}
    ${rows || '<p class="keymap-hint">No senders found.</p>'}`;
}

function filterMailboxBySender(address) {
  _mailboxState.query = address;
  _mailboxState.offset = 0;
  _knowledgeScreen = 'mailbox';
  _loadMailbox();
}

function _renderMailbox() {
  if (_knowledgeScreen !== 'mailbox') return;
  const st = _mailboxState;
  const from = st.total === 0 ? 0 : st.offset + 1;
  const to = Math.min(st.offset + _MAILBOX_PAGE, st.total);

  const rows = st.messages.map(m => {
    const busy = st.busy === m.uid;
    // An already-processed mail links to its entry instead of offering to
    // spend the AI call a second time.
    const action = m.processed
      ? `<a class="btn-secondary mailbox-btn" href="#knowledge-${m.episode_id}" onclick="openKnowledgeItem(${m.episode_id});return false;">✓ Open</a>`
      : `<button class="btn-secondary mailbox-btn" onclick="processMail('${_escHtml(m.uid)}')"${busy ? ' disabled' : ''}>${busy ? '…' : 'Process'}</button>`;
    const autoTitle = m.auto_process
      ? 'Every new mail from this sender is processed automatically — click to stop that'
      : 'Process every future mail from this sender automatically';
    return `
      <div class="mailbox-row${m.processed ? ' mailbox-row-done' : ''}">
        <div class="mailbox-meta">
          <span class="mailbox-from" title="${_escHtml(m.from)}">${_escHtml(m.from_name)}</span>
          <span class="mailbox-date">${_mailboxDate(m.date)}</span>
        </div>
        <div class="mailbox-subject">${_escHtml(m.subject)}</div>
        <div class="mailbox-actions">
          <button class="mailbox-auto${m.auto_process ? ' on' : ''}"
                  title="${autoTitle}"
                  onclick="toggleMailSender('${_escHtml(m.from)}', ${m.auto_process ? 'false' : 'true'}, '${_escHtml(m.from_name)}')">
            ${m.auto_process ? '⚡ Auto' : '⚡'}
          </button>
          ${action}
          <button class="mailbox-del" title="Move to the Gmail trash"
                  onclick="deleteMail('${_escHtml(m.uid)}')">🗑</button>
        </div>
      </div>`;
  }).join('');

  document.getElementById('view-knowledge-content').innerHTML = `
    ${_mailboxTabs()}
    <div class="mailbox-toolbar">
      <input id="mailbox-search" class="opt-input" placeholder="Search sender or subject…"
             value="${_escHtml(st.query)}" onkeydown="if(event.key==='Enter')searchMailbox()">
      <button class="btn-secondary" onclick="searchMailbox()">Search</button>
      ${_mailboxRangePicker()}
      <button class="btn-secondary" onclick="_loadMailbox()" title="Refetch from Gmail">⟳</button>
    </div>
    <p class="keymap-hint" style="margin:8px 0 12px">
      ${st.total ? `${from}–${to} of ${st.total}` : 'No mail found'}
      ${st.hidden ? `· ${st.hidden} hidden (blocked sender)` : ''}
      · ⚡ = process every future mail from that sender automatically
    </p>
    ${st.notice ? `<p class="mailbox-notice${st.notice.error ? ' error' : ''}">${_escHtml(st.notice.text)}</p>` : ''}
    ${rows || ''}
    <div class="mailbox-pager">
      <button class="btn-secondary" onclick="pageMailbox(-1)"${st.offset === 0 ? ' disabled' : ''}>← Newer</button>
      <button class="btn-secondary" onclick="pageMailbox(1)"${to >= st.total ? ' disabled' : ''}>Older →</button>
    </div>`;
}

function searchMailbox() {
  _mailboxState.query = (document.getElementById('mailbox-search').value || '').trim();
  _mailboxState.offset = 0;
  _loadMailbox();
}

function pageMailbox(direction) {
  const next = _mailboxState.offset + direction * _MAILBOX_PAGE;
  if (next < 0 || next >= _mailboxState.total) return;
  _mailboxState.offset = next;
  _loadMailbox();
}

async function processMail(uid) {
  // One at a time: each Process is an AI call, and a double tap on a phone
  // would otherwise fire two of them before the first response lands.
  if (_mailboxState.busy) return;
  _mailboxState.busy = uid;
  _renderMailbox();
  try {
    const params = _mailboxState.uidvalidity
      ? `?uidvalidity=${encodeURIComponent(_mailboxState.uidvalidity)}` : '';
    const res = await api('POST', `/api/mailbox/${encodeURIComponent(uid)}/process${params}`);
    const msg = _mailboxState.messages.find(m => m.uid === uid);
    if (msg) {
      msg.processed = true;
      msg.episode_id = res.episode_id;
    }
    _mailboxState.notice = res.status === 'already_exists'
      ? { text: 'Already in the knowledge base — opened from the ✓ button.', error: false }
      // Summarising runs in the background (it can take minutes); the entry
      // exists already, so the row turns into a link right away and the
      // top-bar task indicator reports the rest.
      : { text: 'Processing — the summary will appear under 🧠 Knowledge.', error: false };
  } catch (e) {
    _mailboxState.notice = { text: `Could not process: ${e.message || 'error'}`, error: true };
  } finally {
    _mailboxState.busy = null;
    _renderMailbox();
  }
}

async function toggleMailSender(address, auto, name) {
  try {
    await api('PUT', '/api/mailbox/senders', { address, auto, name });
    // Every row from this sender flips, not just the one clicked — the
    // switch is per sender, and showing two rows of the same sender in
    // different states would be a lie.
    _mailboxState.messages.forEach(m => {
      if (m.from === address) m.auto_process = auto;
    });
    (_mailboxState.senders || []).forEach(sn => {
      if (sn.address === address) {
        sn.auto_process = auto;
        // Subscribing lifts a block server-side (#968) — the row must say so.
        if (auto) sn.blocked = false;
      }
    });
    _mailboxNotice(auto
      ? `Mail from ${address} is now processed automatically.`
      : `Automatic processing for ${address} is off.`);
  } catch (e) {
    _mailboxNotice(`Could not change the setting: ${e.message || 'error'}`, true);
  }
}

async function deleteMail(uid) {
  const msg = _mailboxState.messages.find(m => m.uid === uid);
  const what = msg ? `“${msg.subject}”` : 'this mail';
  // Recoverable for 30 days in Gmail — the confirmation says so, because a
  // dialog that reads like a permanent deletion trains people to hesitate
  // over something that is in fact undoable.
  if (!await showConfirm(`Move ${what} to the Gmail trash? You can restore it there for 30 days.`)) return;
  try {
    const params = _mailboxState.uidvalidity
      ? `?uidvalidity=${encodeURIComponent(_mailboxState.uidvalidity)}` : '';
    await api('DELETE', `/api/mailbox/${encodeURIComponent(uid)}${params}`);
    _mailboxState.messages = _mailboxState.messages.filter(m => m.uid !== uid);
    _mailboxState.total = Math.max(0, _mailboxState.total - 1);
    _mailboxState.notice = { text: 'Moved to the Gmail trash.', error: false };
    _renderMailbox();
  } catch (e) {
    _mailboxNotice(`Could not delete: ${e.message || 'error'}`, true);
  }
}

async function blockMailSender(address, blocked, name) {
  if (blocked && !await showConfirm(
      `Block ${address}? Their mail disappears from this list and is never processed. No mail is deleted.`)) return;
  try {
    await api('PUT', '/api/mailbox/senders/block', { address, blocked, name });
    (_mailboxState.senders || []).forEach(sn => {
      if (sn.address === address) {
        sn.blocked = blocked;
        // Blocking clears the subscription server-side; showing it still on
        // here would be the client telling a different story than the row.
        if (blocked) sn.auto_process = false;
      }
    });
    _mailboxState.notice = { text: blocked
      ? `${address} is blocked — their mail is hidden and never processed.`
      : `${address} is unblocked.`, error: false };
    _renderMailboxSenders();
  } catch (e) {
    _mailboxNotice(`Could not change the setting: ${e.message || 'error'}`, true);
  }
}

// ── Archive (#1023) ──────────────────────────────────────────────────────────
// The app produced two things it never let him read back: every story it wrote,
// and every session he sat through. Both are already in the database (stories /
// review_log) — this view is the reader. It is deliberately NOT part of Browse:
// Browse is the chest of words he owns, this is the record of what happened.
const _ARCHIVE_TABS = [
  { key: 'stories',  icon: '\u{1F4D6}', label: 'Stories'  },
  { key: 'sessions', icon: '\u{1F551}', label: 'Sessions' },
];
const _CAT_ICON = { listening: '\u{1F3A7}', reading: '\u{1F4D6}', creating: '✍️', unified: '\u{1F500}' };
const _RATING_LABEL = { 1: 'Again', 2: 'Hard', 3: 'Good', 4: 'Easy' };

let _archiveState = { tab: 'stories', stories: null, sessions: null, storyId: null, openSession: null };

function _fmtDur(ms) {
  const s = Math.round((ms || 0) / 1000);
  if (s < 60) return `${s}s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)}h ${m % 60}m`;
}

function _fmtClock(ts) { return (ts || '').slice(11, 16); }
function _fmtDay(ts)   { return (ts || '').slice(0, 10); }

async function openArchive(tab = 'stories') {
  navPush(`archive:${tab}`);
  _archiveState.tab = tab;
  _archiveState.storyId = null;
  showView('archive');
  _renderArchive();
  // Each tab loads once per visit to this view; switching back is instant.
  try {
    if (tab === 'stories' && !_archiveState.stories) {
      const r = await api('GET', `/api/stories${_langQP('?')}`);
      _archiveState.stories = r.stories;
    } else if (tab === 'sessions' && !_archiveState.sessions) {
      const r = await api('GET', `/api/sessions${_langQP('?')}`);
      _archiveState.sessions = r.sessions;
    }
  } catch (e) {
    _archiveState.error = e.message;
  }
  if (_currentView === 'archive') _renderArchive();
}

function _archiveShell(body) {
  const tabs = _ARCHIVE_TABS.map(t =>
    `<button class="arch-tab${_archiveState.tab === t.key ? ' arch-tab-on' : ''}"
             onclick="openArchive('${t.key}')">${t.icon} ${t.label}</button>`).join('');
  return `<div class="arch-head">
      <div class="arch-title"><h2>\u{1F4DC} Archive</h2>
        <span class="arch-sub">Everything the app wrote, and every session you sat through</span></div>
      <div class="arch-tabs">${tabs}</div>
    </div>${body}`;
}

function _renderArchive() {
  const box = document.getElementById('view-archive-content');
  if (!box) return;
  if (_archiveState.error) {
    box.innerHTML = _archiveShell(`<div class="browse-empty">Could not load: ${_escHtml(_archiveState.error)}</div>`);
    _archiveState.error = null;
    return;
  }
  if (_archiveState.storyId != null) { box.innerHTML = _archiveStoryHtml(); return; }
  const data = _archiveState.tab === 'stories' ? _archiveState.stories : _archiveState.sessions;
  if (!data) { box.innerHTML = _archiveShell('<div class="browse-empty">Loading…</div>'); return; }
  box.innerHTML = _archiveShell(
    _archiveState.tab === 'stories' ? _archiveStoriesHtml(data) : _archiveSessionsHtml(data));
}

// ── Stories tab ──────────────────────────────────────────────────────────────
function _archiveStoriesHtml(stories) {
  if (!stories.length) return '<div class="browse-empty">No stories generated yet.</div>';
  let html = '', lastDay = null;
  for (const s of stories) {
    if (s.date !== lastDay) { html += `<div class="browse-section-label">${_escHtml(s.date)}</div>`; lastDay = s.date; }
    const meta = [
      s.deck_name, `${s.sentence_count} sentences`, s.mode,
      s.model, _fmtClock(s.generated_at),
    ].filter(Boolean).map(x => `<span>${_escHtml(String(x))}</span>`).join('<span class="ss-dot">·</span>');
    html += `<div class="bw-row arch-row" onclick="openArchiveStory(${s.id})">
      <div class="arch-cat" title="${_escHtml(s.category)}">${_CAT_ICON[s.category] || '\u{1F4C4}'}</div>
      <div class="ss-main">
        <div class="arch-row-title">${_escHtml(s.topic || s.category)}</div>
        <div class="ss-meta">${meta}</div>
      </div>
    </div>`;
  }
  return `<div class="bw-list">${html}</div>`;
}

async function openArchiveStory(storyId) {
  navPush(`archive:story:${storyId}`);
  _archiveState.storyId = storyId;
  _archiveState.story = null;
  showView('archive');
  _renderArchive();
  try {
    _archiveState.story = await api('GET', `/api/stories/${storyId}`);
  } catch (e) {
    _archiveState.storyId = null;
    _archiveState.error = e.message;
  }
  if (_currentView === 'archive') _renderArchive();
}

function closeArchiveStory() {
  _archiveState.storyId = null;
  _archiveState.story = null;
  _renderArchive();
}

function _archiveStoryHtml() {
  const st = _archiveState.story;
  const back = `<button class="btn-secondary arch-back" onclick="closeArchiveStory()">← Stories</button>`;
  if (!st) return `${back}<div class="browse-empty">Loading…</div>`;
  const meta = [st.date, st.deck_name, st.category, st.mode, st.model, st.topic]
    .filter(Boolean).map(x => `<span>${_escHtml(String(x))}</span>`).join('<span class="ss-dot">·</span>');
  const prompt = st.has_prompt
    ? `<button class="ss-prompt-btn" onclick="showStoryPrompt(${st.id})">\u{1F4DD} Prompt</button>`
    : `<button class="ss-prompt-btn" disabled title="No prompt stored for this story">\u{1F4DD} Prompt</button>`;
  const rows = (st.sentences || []).map(s => {
    const trans = s.sentence_de || s.sentence_fr || s.sentence_en || '';
    // The target words are what makes an archived story worth reading back:
    // each one opens its entry.
    const words = (s.words || []).map(w =>
      `<button class="arch-word" onclick="openWordDetail(${w.word_id})">${_escHtml(w.word_zh)}</button>`).join('');
    return `<div class="arch-sent">
      <div class="arch-sent-zh">${_escHtml(s.sentence_zh)}</div>
      ${trans ? `<div class="arch-sent-tr">${_escHtml(trans)}</div>` : ''}
      ${words ? `<div class="arch-sent-words">${words}</div>` : ''}
    </div>`;
  }).join('');
  return `${back}
    <div class="arch-story-head">
      <h2>${_escHtml(st.topic || st.category)}</h2>
      <div class="ss-meta">${meta}</div>
      <div class="arch-story-actions">${prompt}</div>
    </div>
    <div class="arch-sentences">${rows || '<div class="browse-empty">This story has no sentences.</div>'}</div>`;
}

// ── Sessions tab ─────────────────────────────────────────────────────────────
function _archiveSessionsHtml(sessions) {
  if (!sessions.length) return '<div class="browse-empty">No reviews logged yet.</div>';
  let html = '', lastDay = null;
  for (const s of sessions) {
    const day = _fmtDay(s.started_at);
    if (day !== lastDay) { html += `<div class="browse-section-label">${_escHtml(day)}</div>`; lastDay = day; }
    const open = _archiveState.openSession === s.started_at;
    // The rating split as one bar: how a session went is a shape, not four numbers.
    const bar = [1, 2, 3, 4].map(r => {
      const n = s.ratings[String(r)] || 0;
      if (!n) return '';
      return `<span class="arch-bar-seg arch-r${r}" style="flex:${n}" title="${_RATING_LABEL[r]}: ${n}"></span>`;
    }).join('');
    const meta = [
      `${_fmtClock(s.started_at)}–${_fmtClock(s.ended_at)}`,
      `${s.count} reviews`,
      `${s.unique_cards} cards`,
      _fmtDur(s.duration_ms || s.elapsed_ms),
      s.retention != null ? `${s.retention}% retention` : null,
      Object.keys(s.categories || {}).map(c => _CAT_ICON[c] || c).join(' '),
    ].filter(Boolean).map(x => `<span>${_escHtml(String(x))}</span>`).join('<span class="ss-dot">·</span>');
    html += `<div class="bw-row arch-row" onclick="toggleArchiveSession('${s.started_at}')">
      <div class="ss-main">
        <div class="ss-meta">${meta}</div>
        <div class="arch-bar">${bar}</div>
      </div>
      <div class="arch-chev">${open ? '▾' : '▸'}</div>
    </div>`;
    if (open) {
      const words = (s.words || []).map(w =>
        `<button class="arch-word arch-r${w.rating}-tint" title="${_RATING_LABEL[w.rating]}"
                 onclick="event.stopPropagation();openWordDetail(${w.word_id})">${_escHtml(w.word_zh)}</button>`).join('');
      html += `<div class="arch-session-words">${words || '<span class="arch-sub">No words recorded.</span>'}</div>`;
    }
  }
  return `<div class="bw-list">${html}</div>`;
}

function toggleArchiveSession(startedAt) {
  _archiveState.openSession = _archiveState.openSession === startedAt ? null : startedAt;
  _renderArchive();
}

// ── Listening shelf (#1085) ──────────────────────────────────────────────────
// "What am I listening to right now" — every item with a read-along track,
// in one screen, instead of buried inside the several-hundred-row knowledge
// list. Deliberately thin: the actual playback (and the navigation to reach
// it) is 100% reused from the existing read-along machinery (_raOpenOwner) —
// this view's only job is to list rows and point at them.
let _listeningInitialSort = 'recent';
try { _listeningInitialSort = localStorage.getItem('listeningSort') || 'recent'; } catch (e) {}
const _listeningState = { status: 'listening', sort: _listeningInitialSort, items: null, error: null };
const _LISTENING_TABS = [
  { key: 'listening', label: 'Listening' },
  { key: 'finished',  label: 'Finished' },
  { key: 'all',       label: 'All' },
];
// Sort options shared by all three tabs above (#1157) — Daniel wants to
// browse the whole shelf by publish date, not just "recently listened".
const _LISTENING_SORTS = [
  { key: 'recent', label: 'Recent' },
  { key: 'date',   label: 'Date' },
  { key: 'title',  label: 'Title' },
];

async function openListeningShelf(status) {
  if (status) _listeningState.status = status;
  navPush(`listening:${_listeningState.status}`);
  showView('listening');
  _listeningState.items = null;
  _listeningState.error = null;
  _renderListeningShelf();
  try {
    const r = await api('GET', `/api/audio/library?status=${_listeningState.status}&sort=${_listeningState.sort}`);
    _listeningState.items = r.items;
  } catch (e) {
    _listeningState.error = e.message;
  }
  if (_currentView === 'listening') _renderListeningShelf();
}

// Sort choice is shared across all three tabs, so switching it just
// re-opens the current tab rather than resetting to 'listening'.
function setListeningSort(key) {
  _listeningState.sort = key;
  try { localStorage.setItem('listeningSort', key); } catch (e) {}
  openListeningShelf();
}

// mm:ss under an hour, h:mm:ss past it — "已听 42:13 / 1:47:20".
function _fmtHMS(ms) {
  const total = Math.max(0, Math.round((ms || 0) / 1000));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60;
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m);
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

function _renderListeningShelf() {
  const box = document.getElementById('view-listening-content');
  if (!box) return;
  const tabs = _LISTENING_TABS.map(t =>
    `<button class="arch-tab${_listeningState.status === t.key ? ' arch-tab-on' : ''}"
             onclick="openListeningShelf('${t.key}')">${t.label}</button>`).join('');
  const sortOptions = _LISTENING_SORTS.map(s =>
    `<option value="${s.key}"${_listeningState.sort === s.key ? ' selected' : ''}>${s.label}</option>`).join('');
  const head = `<div class="arch-head">
      <div class="arch-title"><h2>\u{1F3A7} Listening</h2>
        <span class="arch-sub">Everything with a read-along track</span></div>
      <div class="arch-tabs">${tabs}
        <select class="listening-sort" onchange="setListeningSort(this.value)">${sortOptions}</select>
      </div>
    </div>`;
  if (_listeningState.error) {
    box.innerHTML = head + `<div class="browse-empty">Could not load: ${_escHtml(_listeningState.error)}</div>`;
    _listeningState.error = null;
    return;
  }
  const items = _listeningState.items;
  if (!items) { box.innerHTML = head + '<div class="browse-empty">Loading…</div>'; return; }
  if (!items.length) {
    box.innerHTML = head + `<div class="browse-empty">
      Nothing here yet. Generate a read-along version from a knowledge item or
      a book page ("Generate read-along" / "\u{1F3A7} Listen") and it will show up here.
    </div>`;
    return;
  }
  const rows = items.map((item, idx) => _listeningRowHtml(item, idx)).join('');
  box.innerHTML = head + `<div class="bw-list">${rows}</div>`;
}

function _listeningRowHtml(item, idx) {
  const owner = _raShelfOwner(item);
  const playing = _raIsActive(owner) && _raPlayer.playing;
  const glyph = playing ? '⏸' : (item.finished ? '✓' : '▶');
  const playTitle = playing ? 'Pause'
    : item.finished ? 'Play again from the start'
    : `Continue from ${_fmtHMS(item.position_ms)}`;
  const pct = item.duration_ms > 0
    ? Math.min(100, Math.max(0, item.position_ms / item.duration_ms * 100)) : 0;
  const time = item.duration_ms > 0
    ? `${_fmtHMS(item.position_ms)} / ${_fmtHMS(item.duration_ms)}`
    : _fmtHMS(item.position_ms);
  const dateSpan = item.published_at
    ? `<span>${_escHtml(String(item.published_at).slice(0, 10))}</span>` : '';
  // The variant rides along for episodes (#1085): a 'fulltext' track opened
  // on the summary tab would show a "generate read-along" button for a track
  // that already exists — a click that looks like it did nothing.
  const nav = item.owner_kind === 'book_page'
    ? `'book_page',${item.owner_id},${item.book_id},${item.page_no},'${item.lang}'`
    : `'episode',${item.owner_id},null,null,'${item.lang}','${item.variant}'`;
  return `<div class="bw-row arch-row${item.finished ? ' listening-row-done' : ''}"
               onclick="_openListeningItem(${nav})">
    <button class="btn-secondary listening-row-play-btn" title="${_escHtml(playTitle)}"
            onclick="event.stopPropagation(); raPlayFromShelf(${idx})">${glyph}</button>
    <div class="ss-main">
      <div class="arch-row-title">${_escHtml(item.title)}</div>
      <div class="listening-row-bar"><div class="listening-row-fill" style="width:${pct}%"></div></div>
      <div class="ss-meta"><span>${_escHtml(time)}</span>${dateSpan}</div>
    </div>
    <button class="btn-secondary listening-row-queue-btn"
            onclick="event.stopPropagation(); raQueueAddFromShelf(${idx})"
            title="Add to play queue">+ Queue</button>
  </div>`;
}

// The only bit of navigation logic this view owns: turning one /api/audio/library
// row back into the `nav` shape _raOpenOwner already knows how to open — the
// exact same descriptor the mini player's "jump back to it" button uses.
// No second copy of "how do I get to an episode / book page" is written here.
function _openListeningItem(ownerKind, ownerId, bookId, pageNo, lang, variant) {
  if (ownerKind === 'episode') {
    _raOpenOwner({ kind: 'episode', id: ownerId, variant });
  } else if (ownerKind === 'book_page' && bookId != null) {
    _raOpenOwner({ kind: 'book_page', bookId, pageNo, lang });
  }
}

// Antwortfeld beim Tippen direkt über der Tastatur halten: iOS scrollt das
// fokussierte Feld sonst weit nach oben, sodass der deutsche Satz und das
// Zeit-/Personen-Etikett darüber verschwinden. Wir richten die Unterkante des
// Feldes an der Unterkante des sichtbaren Bereichs (visualViewport) aus.
(function _keepAnswerInputAboveKeyboard() {
  const vv = window.visualViewport;
  if (!vv) return;
  const IDS = new Set(['creating-input', 'word-bank-input']);
  let active = null;
  let timers = [];
  function align() {
    if (!active || document.activeElement !== active) return;
    // Tastatur noch nicht offen → nichts tun (Desktop / Hardware-Tastatur).
    if (vv.height >= window.innerHeight - 60) return;
    // Unterkante = „Check Answer“ (liegt unter dem Feld), sonst das Feld selbst.
    const btn = document.getElementById('reveal-btn');
    const anchor = (btn && btn.offsetParent) ? btn : active;
    const r = anchor.getBoundingClientRect();
    const delta = r.bottom - vv.offsetTop - vv.height + 8;
    if (Math.abs(delta) > 2) window.scrollBy(0, delta);
  }
  function schedule() {
    timers.forEach(clearTimeout);
    timers = [50, 200, 400, 700].map(ms => setTimeout(align, ms));
  }
  document.addEventListener('focusin', e => {
    if (!e.target || !IDS.has(e.target.id)) return;
    active = e.target;
    schedule();
  });
  document.addEventListener('focusout', e => {
    if (e.target === active) { active = null; timers.forEach(clearTimeout); }
  });
  vv.addEventListener('resize', () => { if (active) schedule(); });
})();
