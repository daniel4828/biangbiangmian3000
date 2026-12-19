
// ═══════════════════════════════════════════════════════════════════════════
// Book reader (#836)
//
// Upload a German/English EPUB or PDF, then read it page by page in whichever
// language is being studied. Each page is translated and annotated server-side
// on first view and cached, so paging back is instant and paging
// forward is only slow the first time through.
//
// The reader deliberately prefetches the next page as soon as one is shown:
// the translation is free (Google Translate) and the wait is the only thing
// standing between Daniel and reading.
// ═══════════════════════════════════════════════════════════════════════════

const _bookState = { bookId: null, pageNo: 1, pageId: null, pageCount: 0, lang: 'zh', loading: false,
                     title: '', author: '' };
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
function _prefetchBookPage(pageNo) {
  const id = _bookState.bookId;
  if (!id || pageNo > _bookState.pageCount) return;
  fetch(`/api/books/${id}/page/${pageNo}?lang=${encodeURIComponent(_bookState.lang)}`)
    .catch(() => {});
}

function _renderBookPage(page) {
  setWordTable(page.new_words || [], page.lang);
  const ref = page.ref_label ? ` · ${_escHtml(page.ref_label)}` : '';
  const atStart = page.page_no <= 1;
  const atEnd = page.page_no >= page.page_count;
  _bookState.pageId = page.page_id;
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

// The model dropdown's options, used by the header-search composer (review.js).
// static/index.html already carries two copies of this list for the story
// modals; this is deliberately a third *place* but the only one in JS — do not
// add a fourth by copying it into a template string somewhere else.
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
