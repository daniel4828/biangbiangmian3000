
// ── Hand-editing an item's metadata (#937) ─────────────────────────────────
// Title/author/platform/date come from RSS, yt-dlp or an AI extraction, and
// all three get it wrong regularly. Everything saved here is recorded server
// side in manual_fields, so no later AI pass overwrites it.
let _knowledgeEditOpen = false;

function toggleKnowledgeEdit() {
  _knowledgeEditOpen = !_knowledgeEditOpen;
  if (_knowledgeDetailEpisode) _renderKnowledgeDetail(_knowledgeDetailEpisode);
}

// Disk usage line (#1054): an audiobook's downloaded mp3 is 300-500 MB and
// the whole server disk is 55 GB (CLAUDE.md) — worth a glance, not a
// separate screen. Omitted entirely when there's nothing on disk (an
// ordinary article/podcast episode with no local audio file at all).
function _knowledgeDiskUsageLabel(ep) {
  const bytes = ep.disk_bytes;
  if (!bytes) return '';
  const mb = bytes / (1024 * 1024);
  const text = mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb.toFixed(0)} MB`;
  return `💾 ${text} on disk`;
}

function _knowledgePlatformLabel(ep) {
  return ep.platform ? (KNOWLEDGE_PLATFORM_LABEL[ep.platform] || ep.platform) : '';
}

function _knowledgeTagRowHtml(ep) {
  const tags = ep.tags || [];
  if (!tags.length) return '';
  return `<div class="knowledge-tag-row" style="margin:6px 0">${tags.map(t =>
    `<span class="knowledge-tag ${t.source === 'ai' ? 'knowledge-tag-ai' : ''}">${_escHtml(t.name)}</span>`
  ).join('')}</div>`;
}

function _knowledgeEditFormHtml(ep) {
  // Every platform the app knows about, plus whatever this row already has —
  // a value typed in by hand or invented by a future ingest path must not
  // silently disappear from its own dropdown.
  const platforms = [...Object.keys(KNOWLEDGE_PLATFORM_LABEL)];
  if (ep.platform && !platforms.includes(ep.platform)) platforms.push(ep.platform);
  const platformOpts = ['<option value="">—</option>'].concat(platforms.map(pl =>
    `<option value="${_escHtml(pl)}" ${ep.platform === pl ? 'selected' : ''}>${_escHtml(KNOWLEDGE_PLATFORM_LABEL[pl] || pl)}</option>`
  )).join('');
  const tagValue = (ep.tags || []).map(t => t.name).join(', ');
  return `<div class="knowledge-edit-form">
    <label class="knowledge-edit-row"><span>Title</span>
      <input type="text" class="edit-input" id="kedit-title" value="${_escHtml(ep.title || '')}"></label>
    <label class="knowledge-edit-row"><span>Author</span>
      <input type="text" class="edit-input" id="kedit-author" value="${_escHtml(ep.author || '')}"></label>
    <label class="knowledge-edit-row"><span>Platform</span>
      <select class="opt-input" id="kedit-platform">${platformOpts}</select></label>
    <label class="knowledge-edit-row"><span>Published</span>
      <input type="text" class="edit-input" id="kedit-published" placeholder="YYYY-MM-DD"
             value="${_escHtml(ep.published_at ? String(ep.published_at).slice(0, 10) : '')}"></label>
    <label class="knowledge-edit-row"><span>Link</span>
      <input type="text" class="edit-input" id="kedit-url" value="${_escHtml(ep.youtube_url || '')}"></label>
    <label class="knowledge-edit-row"><span>Tags</span>
      <input type="text" class="edit-input" id="kedit-tags" list="kedit-tag-options"
             placeholder="comma separated" value="${_escHtml(tagValue)}"></label>
    <datalist id="kedit-tag-options">${
      (_knowledgeFacets?.tags || []).map(t => `<option value="${_escHtml(t.name)}"></option>`).join('')
    }</datalist>
    <div class="knowledge-edit-row">
      <span></span>
      <span style="display:flex;gap:8px;align-items:center">
        <button class="btn-secondary" onclick="saveKnowledgeEdit()">Save</button>
        <span id="kedit-msg" style="font-size:12px;color:var(--muted)"></span>
      </span>
    </div>
    <p class="keymap-hint" style="margin:2px 0 0">Anything you change here is yours — later AI passes leave it alone. Tags saved here are never removed by re-tagging.</p>
  </div>`;
}

async function saveKnowledgeEdit() {
  const ep = _knowledgeDetailEpisode;
  if (!ep) return;
  const msg = document.getElementById('kedit-msg');
  const val = (id) => (document.getElementById(id)?.value || '').trim();
  const payload = {
    title: val('kedit-title'),
    author: val('kedit-author'),
    platform: val('kedit-platform'),
    published_at: val('kedit-published'),
    youtube_url: val('kedit-url'),
    tags: val('kedit-tags').split(',').map(t => t.trim()).filter(Boolean),
  };
  if (msg) msg.textContent = 'Saving…';
  try {
    const updated = await api('PATCH', `/api/podcast/episodes/${ep.id}`, payload);
    // Re-fetch rather than trusting the PATCH response: the detail view also
    // needs the per-language rendition, which the PATCH endpoint knows nothing
    // about (it would come back missing and the summary would blank out).
    _knowledgeEditOpen = false;
    // The facet lists just changed (a new author, a new tag), so drop the
    // cached copy — the filter bar rebuilds from the server on next open.
    _knowledgeFacets = null;
    await openKnowledgeItem(updated?.id || ep.id);
  } catch (e) {
    if (msg) msg.textContent = 'Error: ' + e.message;
  }
}

function _togglePodcastTranscript() {
  const body = document.getElementById('podcast-transcript-body');
  if (!body) return;
  body.style.display = body.style.display === 'none' ? 'block' : 'none';
}

// ── One-click copy of a knowledge item's summary / transcript (#943) ─────────
// The summary is <p>/<b> markup and the transcript is a two-column bilingual
// layout: selecting either by hand is painful, so both get a button that puts
// plain text on the clipboard.

// Plain text out of the summary markup. Everything is pushed through
// _summaryZhHtml first (escape, then whitelist <p>/<b>/<em>/<i>/<br>), so the
// detached div below can never be handed model-written markup verbatim.
function _htmlToPlainText(html) {
  const div = document.createElement('div');
  div.innerHTML = String(html || '').replace(/<br\s*\/?>/gi, '\n');
  const paras = div.querySelectorAll('p');
  if (paras.length) {
    return Array.from(paras).map(p => p.textContent.trim()).filter(Boolean).join('\n\n');
  }
  return div.textContent.trim();
}

// Mirrors _knowledgeSummaryHtml's language split: zh copies both the Chinese
// and the German summary, every other language copies its rendition.
function _knowledgeSummaryText(ep) {
  if (!ep) return '';
  if (activeLang() === 'zh') {
    return [ep.summary_zh, ep.summary_de]
      .map(t => _htmlToPlainText(_summaryZhHtml(t)))
      .filter(Boolean).join('\n\n');
  }
  return ep.rendition ? _htmlToPlainText(_summaryZhHtml(ep.rendition.summary || '')) : '';
}

// transcript_zh stores the source language, regardless of the column name.
// Never rebuild the original from bilingual pairs: those may be translated.
function _knowledgeOriginalTranscriptText(ep) {
  return String((ep && ep.transcript_zh) || '').trim();
}

// Bilingual transcripts (#772) copy as "<Chinese line>\n<other line>" per
// segment; single-language transcripts copy as they are.
function _knowledgeTranscriptText(ep) {
  if (!ep) return '';
  const pairs = Array.isArray(ep.transcript_de) ? ep.transcript_de : [];
  if (pairs.length) {
    return pairs.map(p => [p.zh || '', p.de || ''].map(t => String(t).trim()).filter(Boolean).join('\n'))
                .filter(Boolean).join('\n\n');
  }
  return String(ep.transcript_zh || '').trim();
}

// navigator.clipboard only exists in a secure context — the local/offline
// instance runs on plain http, so keep the old execCommand path as a fallback
// rather than letting the button do nothing there.
function _copyTextFallback(text) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.setAttribute('readonly', '');
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  document.body.removeChild(ta);
  return ok;
}

async function _copyToClipboard(text, btn) {
  if (!text) { showError('Nothing to copy'); return; }
  let ok = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      ok = true;
    }
  } catch (e) { ok = false; }
  if (!ok) ok = _copyTextFallback(text);
  if (!ok) { showError('Could not copy to clipboard'); return; }
  if (!btn) return;
  const original = btn.textContent;
  btn.textContent = '\u2713 Copied';
  setTimeout(() => { btn.textContent = original; }, 1500);
}

function doKnowledgeCopySummary(btn) {
  _copyToClipboard(_knowledgeSummaryText(_knowledgeDetailEpisode), btn);
}

function doKnowledgeCopyOriginalTranscript(btn) {
  _copyToClipboard(_knowledgeOriginalTranscriptText(_knowledgeDetailEpisode), btn);
}

function doKnowledgeCopyTranscript(btn) {
  _copyToClipboard(_knowledgeTranscriptText(_knowledgeDetailEpisode), btn);
}

// Episode id for the currently rendered podcast detail — used by
// doPodcastNotify (#530) so the Send to Signal/Email buttons don't need to
// embed the id in their onclick attribute.
let _podcastDetailEpisodeId = null;

// The full episode object behind the detail view (#943) — the copy buttons
// need summary/transcript text, not just the id.
let _knowledgeDetailEpisode = null;

// Regenerate the summary of the currently shown episode (#567): POST kicks
// off a background thread on the server, then poll the detail endpoint until
// the overlaid status leaves 'processing' and re-render with the new summary.
// A NotebookLM round can take ~10 min, so polling is deliberately patient.
let _podcastRegenTimer = null;

// ↻ Retag (#938): replace this item's machine-guessed tags. Synchronous — one
// cheap call over the summary, not a transcription. Tags Daniel typed himself
// are untouched (the server only replaces source='ai' rows).
async function doKnowledgeRetag() {
  const btn = document.getElementById('knowledge-retag');
  const id = _podcastDetailEpisodeId;
  if (id == null) return;
  if (btn) { btn.disabled = true; btn.textContent = '↻ Tagging…'; }
  try {
    await api('POST', `/api/podcast/episodes/${id}/retag`);
    _knowledgeFacets = null;   // new tags may have entered the vocabulary
    await openKnowledgeItem(id);
  } catch (e) {
    showError('Retag failed: ' + e.message);
    if (btn) { btn.disabled = false; btn.textContent = '↻ Retag'; }
  }
}

async function doPodcastRegenerateSummary() {
  const btn = document.getElementById('podcast-regen-summary');
  const id = _podcastDetailEpisodeId;
  if (!btn || !id) return;
  btn.disabled = true;
  btn.textContent = 'Regenerating…';
  try {
    await api('POST', `/api/podcast/episodes/${id}/regenerate-summary`);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = 'Regenerate summary';
    showError(e.message || 'Failed to start regeneration');
    return;
  }
  const poll = async () => {
    if (_podcastDetailEpisodeId !== id) return; // user navigated away
    try {
      const ep = await api('GET', `/api/podcast/episodes/${id}`);
      if (ep.status !== 'processing') {
        _renderKnowledgeDetail(ep);
        return;
      }
    } catch (e) { /* transient error — keep polling */ }
    _podcastRegenTimer = setTimeout(poll, 5000);
  };
  _podcastRegenTimer = setTimeout(poll, 5000);
}

async function doPodcastNotify(channel) {
  const btnId = channel === 'signal' ? 'podcast-notify-signal' : 'podcast-notify-email';
  const label = channel === 'signal' ? 'Send to Signal' : 'Send Email';
  const btn = document.getElementById(btnId);
  if (!btn || !_podcastDetailEpisodeId) return;
  btn.disabled = true;
  btn.textContent = '…';
  try {
    const result = await api('POST', `/api/podcast/episodes/${_podcastDetailEpisodeId}/notify`, { channel });
    if (result.sent) {
      btn.textContent = '✓ sent';
      setTimeout(() => { btn.disabled = false; btn.textContent = label; }, 2000);
    } else {
      btn.disabled = false;
      btn.textContent = label;
      showError(result.detail || `Failed to send via ${channel}`);
    }
  } catch (e) {
    btn.disabled = false;
    btn.textContent = label;
    showError(e.message || `Failed to send via ${channel}`);
  }
}

// The word table, tappable words, glosses and the word popup that used to
// follow here moved to word-tools.js, and the key capture code to
// key-capture.js (#1748, T07).

// Hash direct-link support: pre-#653 podcast emails/Signal messages link to
// /#podcast-<id> (episode detail) — that form must keep working forever.
// New links (video/article, or anything generated after #653) use
// /#knowledge-<id> and /#knowledge-feed-<id>. Called once at boot, after the
// deck list has loaded, so the knowledge view replaces it. The feed-id form
// must be checked *before* the plain item-detail form — otherwise the
// item-detail regex below never gets a chance to reject it, since both start
// with the same prefix ("#podcast-"/"#knowledge-").
function _openKnowledgeFromHash() {
  const feedMatch = /^#(?:podcast|knowledge)-feed-(\d+)$/.exec(location.hash);
  if (feedMatch) { openPodcastFeed(parseInt(feedMatch[1])); return; }
  const m = /^#(?:podcast|knowledge)-(\d+)$/.exec(location.hash);
  if (m) { openKnowledgeItem(parseInt(m[1])); return; }
  // Tab link (#704): #knowledge-video etc. — the letters-only form, which the
  // digits-only patterns above can never match. This is what the server's
  // /knowledge/videos redirect lands on; nothing in the frontend writes it.
  const tabMatch = /^#knowledge-(podcast|video|reel|article|newsletter|audiobook)$/.exec(location.hash);
  if (tabMatch) openKnowledge(tabMatch[1]);
}
