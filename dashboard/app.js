/* Adlevelify Avenger 1 — dashboard (Phase 1 pages + shells for later phases) */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (n) => (n == null || n === '' ? '—' : Number(n).toLocaleString());
const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

const PAGES = [
  { id: 'scraper', phase: 'Phase 1', title: 'Channel JSON Scraper', blurb: 'Send YouTube channel URLs to the browser extension, watch progress, and manage every channel JSON pack collected so far.' },
  { id: 'transcripts', phase: 'Phase 1', title: 'Title & Transcript Scraper', blurb: 'Titles, scripts and transcripts for every video, with full publish-date breakdown. Each channel is kept separate.' },
  { id: 'thumbnails', phase: 'Phase 1', title: 'Thumbnail Scraper', blurb: 'Every video thumbnail URL organised as a spreadsheet or visual grid, with bulk image download.' },
  { id: 'tags', phase: 'Phase 1', title: 'Backend Tags & Description Scraper', blurb: 'Backend tags, descriptions and hashtags, plus the most frequently used words across titles, thumbnail text, tags, descriptions and transcripts.' },
  { id: 'cbtitle', phase: 'Content Comparison', title: 'Title Analysis', blurb: 'Compare your title(s) against competitor titles from Phase 1: length, structure, trending patterns, curiosity, emotion, originality and content alignment. Editorial score out of 10, five optimized alternatives, the best recommended title, and a policy re-check. Never a CTR prediction.' },
  { id: 'cbscript', phase: 'Content Comparison', title: 'Script Analysis', blurb: 'Compare your script against competitor scripts from Phase 1: hook, structure, beats, conflict, pacing, writing, retention risks and originality. Per-criterion scores out of 10, section rewrites, a prioritised action plan, a final verdict and a policy re-check.' },
  { id: 'cbthumb', phase: 'Content Comparison', title: 'Thumbnail Analysis', blurb: 'Compare your thumbnail(s) against competitor thumbnails from Phase 1. Includes a Competitor Comparison Pack: grab the top 50 / 30 / all most-viewed competitor thumbnails as a Word doc (images + whole-niche numbers) plus a JSON prompt, then hand your thumbnail + the doc to any AI for a verdict. Doc stays under 50 MB. Editorial only — never CTR/viral predictions.' },
  { id: 'video', phase: 'Phase 2', title: 'Video Analyzer', blurb: 'Check a finished video before upload: repeated images, image timing, glitches, audio and voiceover, script vs narration, on-screen text, stock & reused footage, hook & pacing against your niche, and a policy review with official sources. Runs free on this PC.' },
  { id: 'thumbanalyzer', phase: 'Phase 2', title: 'Thumbnail Analyzer', blurb: 'Rank 1–10 thumbnail options for one video: clarity, colour, text and phone readability, alignment with the title and the finished video, what top performers in your niche do, text ideas and a policy review. Estimated assessment scores — never CTR predictions, and no forced winner.' },
  { id: 'description', phase: 'Phase 2', title: 'Description Analyzer', blurb: 'Grammar and spelling, opening lines, keywords, claims checked against the narration, competitor description patterns, verified chapter timestamps, policy review, truthful disclosures and a revised description ready to paste.' },
  { id: 'seo', phase: 'Phase 3', title: 'SEO Analyzer', blurb: 'Reverse-engineers your reference channels (per channel and across them) and builds the SEO package for this video: keywords grouped by intent with evidence, ranked titles, description, verified chapters, tags, hashtags, thumbnail text, file names, consistency checks and an upload checklist. No invented search volumes.' },
  { id: 'schedule', phase: 'Phase 4', title: 'Upload Schedule', blurb: 'When to publish: reverse-engineers when your reference channels upload and which days and times went with better performance — measured fairly against each channel\'s own typical video. Per channel and combined, cadence, crowded vs open slots, your own audience hours, and one clear verdict in Karachi time and UTC.' },
  { id: 'final', phase: 'Final Phase', title: 'Final Output', blurb: 'Everything in one place: what to use, what to fix, and what still needs your judgment. Readiness status with reasons, the upload package, one merged issue list, consolidated policy review, preview, history and exports (PDF, XLSX, CSV, JSON, TXT, SRT/VTT, ZIP).' },
];

const PLANS = {
  video: ['FFmpeg scene detection + perceptual hashing → repeated images & animations with timestamps, average image display time', 'Local Whisper (faster-whisper) transcription → script vs narration vs visuals alignment', 'Ollama vision model (e.g. Qwen2.5-VL / LLaVA) for glitches, distorted faces/limbs, character consistency', 'Audio checks: volume (EBU R128 loudness), silences, clipping, background music vs voice', 'Hook & pacing comparison against reference channels from Phase 1 JSON packs', 'Policy review module (5 review groups + statuses + official source URL and date checked)', 'Combined report: Production vs Policy assessments, coverage, prioritised checklist'],
  thumbanalyzer: ['Rank 1–10 thumbnail options with explained scores (labelled as assessment scores, not CTR)', 'Mobile-size readability, contrast, clutter and focal-point checks', 'OCR text review + stronger wording suggestions', 'Competitor pattern analysis using Thumbnail Scraper data', 'Thumbnail ↔ title ↔ video alignment using video frames', 'Policy flags with evidence; “none recommended” outcome supported'],
  description: ['Grammar, opening lines, keyword use, formatting, links, credits', 'Competitor description structure comparison (Tags & Description data)', 'Chapter timestamps from the transcript — never invented, flagged for verification when timing is unknown', 'Policy findings + truthful disclosures; revised description ready to paste'],
  seo: ['Competitor reverse-engineering per channel and across channels', 'Keyword list grouped by intent with evidence and placement (no invented search volumes)', 'Ranked titles, revised description, chapters, tags/hashtags, thumbnail text, filenames', 'Package consistency check + pre-upload checklist'],
  final: ['Loads every analyzer’s results for a project — no re-uploading', 'Readiness: Ready for Creator Review / Needs Revision / Needs Human Review / Analysis Incomplete', 'Upload package with copy/download buttons, combined issue list, consolidated policy review', 'Version history & recheck; exports PDF, XLSX, CSV, JSON, TXT, SRT/VTT, ZIP'],
};

const S = {
  page: location.hash.slice(1) || 'scraper',
  status: null,
  channels: [],
  docs: {},
  sel: {},       // page -> {mode, keys}
  view: {},      // page -> {tab, sort, q, type, grid, ...}
  hl: null,      // highlighted word (tags page)
  wf: null,      // last word-frequency result
  tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
  jobsSeen: new Set(),
};

// ---------------------------------------------------------------- utils
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts, body: opts.body && typeof opts.body !== 'string' ? JSON.stringify(opts.body) : opts.body });
  if (!r.ok) { let m = `HTTP ${r.status}`; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(m); }
  return r.headers.get('content-type')?.includes('json') ? r.json() : r;
}
function toast(msg, err = false) {
  const t = $('#toast'); t.textContent = msg; t.classList.toggle('err', err); t.classList.remove('hidden');
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.add('hidden'), 3800);
}
function sel(page) { return (S.sel[page] ||= { mode: 'single', keys: [] }); }
function view(page) { return (S.view[page] ||= { tab: null, sort: 'latest', q: '', type: 'all', grid: true, scope: 'all', wfChannel: null, top: 30, fields: ['titles', 'thumbnailText', 'tags', 'descriptions', 'transcripts'], show: 'words' }); }

function dateParts(iso) {
  if (!iso) return { date: '—', day: '—', month: '—', year: '—', time: '—', ts: null };
  if (iso.length === 10) {
    const d = new Date(iso + 'T12:00:00Z');
    const f = (o) => new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', ...o }).format(d);
    return { date: iso, day: f({ weekday: 'long' }), month: f({ month: 'long' }), year: iso.slice(0, 4), time: 'n/a', ts: d.getTime() };
  }
  const d = new Date(iso);
  if (isNaN(d)) return { date: iso, day: '—', month: '—', year: '—', time: '—', ts: null };
  const f = (o) => new Intl.DateTimeFormat('en-GB', { timeZone: S.tz, ...o }).format(d);
  return { date: new Intl.DateTimeFormat('en-CA', { timeZone: S.tz }).format(d), day: f({ weekday: 'long' }), month: f({ month: 'long' }), year: f({ year: 'numeric' }), time: f({ hour: '2-digit', minute: '2-digit', hour12: false }), ts: d.getTime() };
}
const dur = (s) => { if (s == null) return '—'; s = +s; const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60; return h ? `${h}:${String(m).padStart(2, '0')}:${String(x).padStart(2, '0')}` : `${m}:${String(x).padStart(2, '0')}`; };
const vtype = (v) => (v.isShort ? 'Short' : (v.isLive && (v.listing?.tab ?? 'streams') === 'streams') ? 'Live' : 'Video');
const ago = (t) => { const s = Math.round(Date.now() / 1000 - t); return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : `${Math.round(s / 3600)}h ago`; };

function sortVideos(videos, sort) {
  const idx = new Map(videos.map((v, i) => [v.videoId, i]));
  const t = (v) => dateParts(v.publishedAt).ts ?? -idx.get(v.videoId);
  const a = [...videos];
  if (sort === 'popular') return a.sort((x, y) => (y.viewCount ?? -1) - (x.viewCount ?? -1));
  if (sort === 'oldest') return a.sort((x, y) => t(x) - t(y));
  return a.sort((x, y) => t(y) - t(x));
}

async function getDoc(key, force = false) {
  if (!S.docs[key] || force) S.docs[key] = await api(`/api/channels/${encodeURIComponent(key)}`);
  return S.docs[key];
}
async function loadChannels() { S.channels = await api('/api/channels'); }

function wakeExtension() {
  const id = S.status?.extension?.id;
  try { if (id && window.chrome?.runtime?.sendMessage) chrome.runtime.sendMessage(id, { type: 'wake' }, () => void chrome.runtime.lastError); } catch (e) {}
}

async function download(path, body, fallbackName) {
  try {
    const r = await fetch(path, { method: body ? 'POST' : 'GET', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) { let m = `HTTP ${r.status}`; try { m = (await r.json()).detail; } catch (e) {} throw new Error(m); }
    const blob = await r.blob();
    const name = (r.headers.get('content-disposition') || '').match(/filename="([^"]+)"/)?.[1] || fallbackName;
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 8000);
    toast('Downloaded ' + name);
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- nav + routing
function renderNav() {
  let html = '', last = '';
  for (const p of PAGES) {
    if (p.phase !== last) { html += `<div class="ph">${p.phase}</div>`; last = p.phase; }
    html += `<a class="nav-i ${p.id === S.page ? 'active' : ''} ${p.locked ? 'locked' : ''}" href="#${p.id}">${esc(p.title)}${p.locked ? '<span class="tag">next</span>' : ''}</a>`;
  }
  $('#nav').innerHTML = html;
}
window.addEventListener('hashchange', () => { S.page = location.hash.slice(1) || 'scraper'; render(); });

const LITE_BLURB = {
  video: 'Lite mode: Gemini watches your finished video and finds the problems — repeated images, image timing, glitches, audio and voiceover, on-screen text, stock footage, hook & pacing, policy. The tool turns its answer into the full report and checks script vs narration, your niche and policy itself. Nothing heavy runs on this PC.',
  thumbanalyzer: 'Lite mode: this PC measures only light picture properties; ChatGPT or Claude reads the text, faces, phone readability and defects. The tool then ranks every option with the same rules — title match, niche patterns, policy. Estimated assessment scores, never CTR predictions, no forced winner.' };
function hero(p) {
  const blurb = (isLite() && LITE_BLURB[p.id]) || p.blurb || '';
  return `<div class="hero"><div><div class="k">${p.phase}</div><h1>${esc(p.title)}</h1><p>${esc(blurb)}</p></div></div>`;
}

async function render() {
  renderNav();
  const p = PAGES.find((x) => x.id === S.page) || PAGES[0];
  const main = $('#main');
  if (p.locked) { main.innerHTML = lockedPage(p); return; }
  main.innerHTML = hero(p) + '<div id="pageBody"></div>';
  await ({ scraper: pageScraper, transcripts: pageTranscripts, thumbnails: pageThumbs, tags: pageTags, cbtitle: pageCBTitle, cbscript: pageCBScript, cbthumb: pageCBThumb, video: pageVideo, thumbanalyzer: pageThumbAnalyzer, description: pageDescription, seo: pageSEO, schedule: pageSchedule, final: pageFinal }[p.id])();
}

// ---------------------------------------------------------------- shared cards
function connectionCard() {
  const st = S.status;
  if (st?.paired) {
    const e = st.extension;
    return `<div class="card" id="connCard"><h3><span class="d"></span>Extension Connection</h3>
      <div class="row sp"><span class="ok-badge">● Connected${e.version ? ' · v' + esc(e.version) : ''}</span>
      <span class="dim">${e.lastSeen ? 'last seen ' + ago(e.lastSeen) : ''}</span></div>
      <p class="dim mt">Jobs sent from this dashboard reach the extension instantly (or within 30 s if Chrome was idle). Scraped channels sync back automatically.</p>
      <button class="btn sm danger" id="unpairBtn">Disconnect</button></div>`;
  }
  return `<div class="card" id="connCard"><h3><span class="d"></span>Extension Connection</h3>
    <p class="sub">Pair once — it stays paired.</p>
    <ol class="dim" style="margin:0 0 12px 18px;padding:0">
      <li>Open the <b>Channel JSON Scraper</b> extension → <b>Pair</b> tab</li>
      <li>Click <b>Generate pairing code</b></li>
      <li>Enter the code below</li></ol>
    <div class="pair"><input id="pairCode" maxlength="7" placeholder="ABC-123" autocomplete="off"><button class="btn primary" id="pairBtn">Connect</button></div></div>`;
}
function bindConnection() {
  $('#pairBtn')?.addEventListener('click', async () => {
    try { await api('/api/pair/confirm', { method: 'POST', body: { code: $('#pairCode').value } }); toast('Extension connected'); await poll(); render(); }
    catch (e) { toast(e.message, true); }
  });
  $('#pairCode')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#pairBtn').click(); });
  $('#unpairBtn')?.addEventListener('click', async () => { if (!confirm('Disconnect the extension?')) return; await api('/api/pair/reset', { method: 'POST' }); await poll(); render(); });
}

function folderChips(page) {
  const v = view(page);
  const folders = S.status?.folders || [];
  if (!folders.length) return '';
  const count = (f) => S.channels.filter((c) => (f === '__none' ? !c.folder : c.folder === f)).length;
  const chip = (f, l) => `<button class="pill-btn ${(v.folder || '') === f ? 'on' : ''}" data-folder="${esc(f)}" style="padding:4px 12px;font-size:12.5px">${esc(l)} <span class="dim">${f === '' ? S.channels.length : count(f)}</span></button>`;
  return `<div class="pills mb">${chip('', 'All')}${folders.map((f) => chip(f, '📁 ' + f)).join('')}${chip('__none', 'Unsorted')}</div>`;
}
function visibleChannels(page) {
  const f = view(page).folder || '';
  return S.channels.filter((c) => !f || (f === '__none' ? !c.folder : c.folder === f));
}

function inputCard(page) {
  const s = sel(page);
  const multi = s.mode === 'multi';
  const list = visibleChannels(page).map((c) => `
    <div class="lib-i ${s.keys.includes(c.key) ? 'sel' : ''}" data-key="${esc(c.key)}">
      <input type="${multi ? 'checkbox' : 'radio'}" name="pick_${page}" ${s.keys.includes(c.key) ? 'checked' : ''} tabindex="-1">
      ${c.avatar ? `<img src="${esc(c.avatar)}" referrerpolicy="no-referrer" alt="">` : '<img alt="">'}
      <div><div class="t">${esc(c.title || c.key)}${c.folder ? ` <span class="chip">📁 ${esc(c.folder)}</span>` : ''}</div><div class="m">${num(c.stats.videos)} videos · ${num(c.stats.withTranscript)} transcripts · ${num(c.stats.withTags)} tagged · ${c.scrapedAt ? new Date(c.scrapedAt).toLocaleDateString() : ''}</div></div>
      <div class="r"><button class="btn sm danger" data-rm="${esc(c.key)}" title="Delete this channel from the library">✕</button></div>
    </div>`).join('');
  return `<div class="card"><h3><span class="d"></span>Input</h3>
    <div class="row sp mb"><div class="seg" id="modeSeg"><button data-m="single" class="${!multi ? 'on' : ''}">Single Channel</button><button data-m="multi" class="${multi ? 'on' : ''}">Multiple Channels</button></div>
    ${multi ? `<button class="btn sm" id="selAll">Select all${view(page).folder ? ' in folder' : ''}</button>` : ''}</div>
    ${folderChips(page)}
    <div class="lbl">Channel JSON packs ${multi ? '(pick several)' : '(pick one)'}</div>
    <div class="lib">${list || '<div class="empty">No channels here. Scrape one on the Channel JSON Scraper page, or upload / paste below.</div>'}</div>
    <div class="lbl">Upload or paste channel JSON</div>
    <div class="drop" id="drop">Drop JSON file${multi ? 's' : ''} here or <u>browse</u><input type="file" id="file" accept=".json,application/json" ${multi ? 'multiple' : ''} hidden></div>
    <details class="mt"><summary class="dim" style="cursor:pointer">Paste JSON instead</summary>
      <textarea id="paste" rows="6" class="mt" placeholder='{"channel": {...}, "videos": [...]}  — ${multi ? 'paste several channel objects as a JSON array' : 'one channel object'}'></textarea>
      <button class="btn sm mt" id="pasteBtn">Load pasted JSON</button></details>
  </div>`;
}
async function deleteChannel(key) {
  const c = S.channels.find((x) => x.key === key);
  if (!confirm(`Delete "${c?.title || key}" from the library?\n\nYou can undo this under “Recently deleted” on the Channel JSON Scraper page.`)) return false;
  await api(`/api/channels/${encodeURIComponent(key)}`, { method: 'DELETE' });
  delete S.docs[key];
  for (const pg of Object.keys(S.sel)) S.sel[pg].keys = S.sel[pg].keys.filter((k) => k !== key);
  await loadChannels();
  toast('Deleted');
  return true;
}
function bindInput(page, onChange) {
  const s = sel(page);
  $$('#modeSeg button').forEach((b) => b.onclick = () => { s.mode = b.dataset.m; if (s.mode === 'single') s.keys = s.keys.slice(0, 1); onChange(); });
  $('#selAll')?.addEventListener('click', () => { s.keys = visibleChannels(page).map((c) => c.key); onChange(); });
  $$('[data-folder]').forEach((b) => b.onclick = () => { view(page).folder = b.dataset.folder; onChange(); });
  $$('[data-rm]').forEach((b) => b.onclick = async (e) => { e.stopPropagation(); if (await deleteChannel(b.dataset.rm)) onChange(); });
  $$('.lib-i').forEach((el) => el.onclick = () => {
    const k = el.dataset.key;
    if (s.mode === 'single') s.keys = [k];
    else s.keys = s.keys.includes(k) ? s.keys.filter((x) => x !== k) : [...s.keys, k];
    view(page).tab = s.keys.includes(view(page).tab) ? view(page).tab : s.keys[0] || null;
    onChange();
  });
  const drop = $('#drop'), file = $('#file');
  drop.onclick = () => file.click();
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); importFiles([...e.dataTransfer.files], page, onChange); };
  file.onchange = () => importFiles([...file.files], page, onChange);
  $('#pasteBtn').onclick = () => importItems([{ name: 'pasted', text: $('#paste').value }], page, onChange);
}
async function importFiles(files, page, onChange) {
  const items = await Promise.all(files.map(async (f) => ({ name: f.name, text: await f.text() })));
  importItems(items, page, onChange);
}
async function importItems(items, page, onChange) {
  try {
    const r = await api('/api/import', { method: 'POST', body: { items } });
    if (r.errors.length) toast(r.errors.join(' · '), true); else toast(`Loaded ${r.saved.length} channel${r.saved.length === 1 ? '' : 's'}`);
    r.saved.forEach((k) => delete S.docs[k]);
    await loadChannels();
    const s = sel(page);
    if (r.saved.length) { s.keys = s.mode === 'single' ? [r.saved[r.saved.length - 1]] : [...new Set([...s.keys, ...r.saved])]; view(page).tab = r.saved[0]; }
    onChange();
  } catch (e) { toast(e.message, true); }
}

function channelTabs(page, docs) {
  if (docs.length < 2) return '';
  const v = view(page);
  const total = docs.reduce((n, d) => n + d.doc.videos.length, 0);
  const allOn = v.tab === '__all__';
  const allBtn = `<button data-k="__all__" class="${allOn ? 'on' : ''}" title="Combined data for every selected channel">All channels<small>${total}</small></button>`;
  return `<div class="ctabs">${allBtn}${docs.map((d) => `<button data-k="${esc(d.key)}" class="${v.tab === d.key ? 'on' : ''}">${esc(d.doc.channel.title || d.key)}<small>${d.doc.videos.length}</small></button>`).join('')}</div>`;
}
// Returns the channel doc for the active tab, or a synthetic combined doc when "All channels" is picked.
function curDoc(page, docs) {
  const v = view(page);
  if (v.tab === '__all__' && docs.length > 1) {
    const videos = docs.flatMap((d) => d.doc.videos.map((x) => ({ ...x, _chan: d.doc.channel.title || d.key, _chanKey: d.key })));
    const channel = { title: 'All channels', subscriberCount: docs.reduce((n, d) => n + (d.doc.channel.subscriberCount || 0), 0) };
    return { key: '__all__', all: true, doc: { channel, videos } };
  }
  return docs.find((d) => d.key === v.tab) || docs[0];
}
function bindChannelTabs(page, rerender) { $$('.ctabs button').forEach((b) => b.onclick = () => { view(page).tab = b.dataset.k; rerender(); }); }

function sortBar(page) {
  const v = view(page);
  return `<div class="seg" id="sortSeg">${[['latest', 'Latest'], ['popular', 'Most Popular'], ['oldest', 'Oldest']].map(([k, l]) => `<button data-s="${k}" class="${v.sort === k ? 'on' : ''}">${l}</button>`).join('')}</div>`;
}
function filterBar(page) {
  const v = view(page);
  return `<input id="q" placeholder="Search titles…" value="${esc(v.q)}" style="width:220px">
    <select id="typeSel">${['all', 'Video', 'Short', 'Live'].map((t) => `<option value="${t}" ${v.type === t ? 'selected' : ''}>${t === 'all' ? 'All types' : t + 's'}</option>`).join('')}</select>`;
}
function bindSortFilter(page, rerender) {
  const v = view(page);
  $$('#sortSeg button').forEach((b) => b.onclick = () => { v.sort = b.dataset.s; rerender(); });
  const q = $('#q');
  if (q) q.oninput = () => { v.q = q.value; clearTimeout(q.t); q.t = setTimeout(() => { rerender(); const n = $('#q'); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }, 250); };
  const t = $('#typeSel'); if (t) t.onchange = () => { v.type = t.value; rerender(); };
}
function filtered(page, videos) {
  const v = view(page);
  let a = sortVideos(videos, v.sort);
  if (v.type !== 'all') a = a.filter((x) => vtype(x) === v.type);
  if (v.q) { const q = v.q.toLowerCase(); a = a.filter((x) => (x.title || '').toLowerCase().includes(q)); }
  return a;
}

function exportCard(page, formats, advice) {
  const labels = { json: 'JSON', xlsx: 'XLSX', csv: 'CSV', docx: 'Word (.docx)', wordfreq_csv: 'Word frequency CSV' };
  return `<div class="card"><h3><span class="d"></span>Export</h3>
    <div class="exp">${formats.map((f, i) => `<button class="btn ${i === 0 ? 'primary' : ''}" data-fmt="${f}">${labels[f]}</button>`).join('')}
    <span class="dim">Exports the selected channel${sel(page).keys.length > 1 ? 's (each kept separate)' : ''}, in the current sort order · times in ${esc(S.tz)}</span></div>
    <div class="advice">${advice}</div></div>`;
}
function bindExport(page, extra = {}) {
  $$('[data-fmt]').forEach((b) => b.onclick = () => {
    const keys = sel(page).keys;
    if (!keys.length) return toast('Select a channel first', true);
    download('/api/export', { page, format: b.dataset.fmt, keys, sort: view(page).sort, tz: S.tz, ...extra }, `export.${b.dataset.fmt}`);
  });
}

async function selectedDocs(page) {
  const keys = sel(page).keys.filter((k) => S.channels.some((c) => c.key === k));
  sel(page).keys = keys;
  const docs = [];
  for (const k of keys) docs.push({ key: k, doc: await getDoc(k) });
  const v = view(page);
  if (v.tab !== '__all__' && !keys.includes(v.tab)) v.tab = keys[0] || null;
  if (v.tab === '__all__' && keys.length < 2) v.tab = keys[0] || null;
  return docs;
}

function tiles(items) { return `<div class="tiles">${items.map(([k, v]) => `<div class="tile"><div class="v">${v}</div><div class="k">${k}</div></div>`).join('')}</div>`; }

// ---------------------------------------------------------------- PAGE 1: Channel JSON Scraper
const MODES = {
  extension: { label: 'Extension', tag: 'no API key', desc: 'Everything through your Chrome extension and your logged-in YouTube session. Tags come from the video page. Transcripts use 5 methods in a row: Android client, transcript-panel API, web caption link, this dashboard\'s server, then the real YouTube player. Dates without a time show "n/a".' },
  api: { label: 'YouTube API', tag: 'needs key · no extension', desc: 'The dashboard calls the YouTube Data API directly — exact publish date & time, exact views/likes/comments, backend tags, all videos via the uploads playlist. Transcripts are fetched by this server (Android client). Extension not needed.' },
  hybrid: { label: 'Hybrid', tag: 'recommended', desc: 'API for complete, exact data and tags + server transcripts, then any transcript the server could not get is handed to the extension, which opens it in the real player. Most complete result.' },
};

async function pageScraper() {
  const v = view('scraper');
  v.mode ||= 'single';
  v.scrapeMode ||= (S.status?.settings?.apiKey ? 'hybrid' : 'extension');
  const body = $('#pageBody');
  const multi = v.mode === 'multi';
  const folders = S.status?.folders || [];
  const hasKey = !!S.status?.settings?.apiKey;
  const m = MODES[v.scrapeMode];
  body.innerHTML = `
  <div class="grid2">
    <div class="card"><h3><span class="d"></span>Scrape channels</h3>
      <div class="lbl" style="margin-top:0">How to scrape</div>
      <div class="seg mb" id="scrapeMode">${Object.entries(MODES).map(([k, x]) => `<button data-sm="${k}" class="${v.scrapeMode === k ? 'on' : ''}">${x.label}</button>`).join('')}</div>
      <div class="advice" style="margin:0 0 12px"><b>${m.label}</b> <span class="dim">(${m.tag})</span> — ${m.desc}
        ${v.scrapeMode !== 'extension' && !hasKey ? '<br><b style="color:var(--amber)">No API key saved yet</b> — open <u id="openSys" style="cursor:pointer">System check</u> and paste your key.' : ''}</div>
      <div class="seg mb" id="scMode"><button data-m="single" class="${!multi ? 'on' : ''}">Single Channel</button><button data-m="multi" class="${multi ? 'on' : ''}">Multiple Channels</button></div>
      ${multi ? `<textarea id="urls" rows="5" placeholder="One channel URL per line&#10;https://www.youtube.com/@channelOne&#10;https://www.youtube.com/channel/UC…">${esc(v.urls || '')}</textarea>`
              : `<input id="urls" class="full" placeholder="https://www.youtube.com/@channel" value="${esc(v.urls || '')}">`}
      <div class="lbl">Include</div>
      ${['videos', 'shorts', 'streams'].map((t) => `<label class="chk"><input type="checkbox" class="tabchk" value="${t}" ${(v.optTabs || ['videos']).includes(t) ? 'checked' : ''}> ${{ videos: 'Videos', shorts: 'Shorts', streams: 'Live streams' }[t]}</label>`).join('')}
      <div class="row mt"><label class="chk"><input type="checkbox" id="optT" ${v.optT === false ? '' : 'checked'}> Transcripts &amp; scripts</label>
      <label class="chk">Max videos <input id="optMax" type="number" min="0" value="${v.optMax || 0}" style="width:80px;margin-left:6px"> <span class="dim">(0 = all)</span></label></div>
      <div class="row mt"><label class="chk">Save into folder
        <select id="optFolder" style="margin-left:6px"><option value="">— none —</option>${folders.map((f) => `<option ${v.folder === f ? 'selected' : ''}>${esc(f)}</option>`).join('')}</select></label>
        <button class="btn sm" id="newFolderBtn">+ New folder</button></div>
      <div class="row mt"><button class="btn primary" id="sendBtn">${v.scrapeMode === 'extension' ? 'Send to extension →' : 'Start scraping →'}</button><span class="dim" id="sendNote"></span></div>
    </div>
    <div>${connectionCard()}<div class="card" id="jobsCard"></div></div>
  </div>
  <div class="card"><h3><span class="d"></span>Channel library</h3>
    <p class="sub">One JSON pack per channel. Organise channels into niche folders — later phases load a whole folder as reference channels.</p>
    <div class="row mb" id="folderBar"></div>
    <div id="libTable"></div>
    <div class="lbl">Add JSON you already have</div>
    <div class="drop" id="drop2">Drop channel JSON files here or <u>browse</u><input type="file" id="file2" accept=".json" multiple hidden></div>
  </div>
  <div class="card"><h3><span class="d"></span>Save &amp; history</h3>
    <p class="sub">Back up everything (all channels, older versions, folders, your page settings) to one .zip, restore it on any PC, or clean up. Your API key is never put in the backup.</p>
    <div class="exp">
      <button class="btn primary" id="bkSave">Save full backup (.zip)</button>
      <button class="btn" id="bkLoad">Restore backup…</button><input type="file" id="bkFile" accept=".zip" hidden>
      <span class="dim" style="margin:0 6px">|</span>
      <button class="btn" id="clrJobs">Clear finished jobs</button>
      <button class="btn" id="clrVers">Clear old versions &amp; recently deleted</button>
      <button class="btn danger" id="clrAll">Delete ALL channels &amp; history…</button>
    </div>
    <p class="dim mt">The tool also remembers where you left off — page, scrape mode (Extension / API / Hybrid), selected channels, folders and form options — and reopens exactly there.</p>
  </div>
  <div class="card"><h3><span class="d"></span>Which export formats to use</h3>
    <div class="advice"><b>JSON</b> stays the master format — complete, re-importable, and what Phases 2–3 will read.</div>
    <div class="advice"><b>XLSX — recommended for reviewing.</b> One sheet per channel, filters, frozen headers, embedded thumbnails.</div>
    <div class="advice"><b>CSV</b> — only for other tools. <b>Word</b> — only for reading scripts like a document.</div>
  </div>`;
  $$('#scrapeMode button').forEach((b) => b.onclick = () => { v.urls = $('#urls').value; v.scrapeMode = b.dataset.sm; pageScraper(); });
  $('#openSys')?.addEventListener('click', () => $('#sysBtn').click());
  $$('#scMode button').forEach((b) => b.onclick = () => { v.urls = $('#urls').value; v.mode = b.dataset.m; pageScraper(); });
  $('#urls').oninput = () => { v.urls = $('#urls').value; };
  $('#optFolder').onchange = (e) => { v.folder = e.target.value; };
  $$('.tabchk').forEach((c) => c.onchange = () => { v.optTabs = $$('.tabchk').filter((x) => x.checked).map((x) => x.value); });
  $('#optT').onchange = (e) => { v.optT = e.target.checked; };
  $('#optMax').oninput = (e) => { v.optMax = +e.target.value || 0; };
  $('#newFolderBtn').onclick = async () => { const n = await newFolder(); if (n) { v.folder = n; v.urls = $('#urls').value; pageScraper(); } };
  $('#sendBtn').onclick = async () => {
    const urls = [...new Set($('#urls').value.split(/[\n,]+/).map((x) => x.trim()).filter(Boolean))];
    if (!urls.length) return toast('Paste a channel URL first', true);
    const tabs = $$('.tabchk').filter((c) => c.checked).map((c) => c.value);
    try {
      const r = await api('/api/jobs', { method: 'POST', body: { type: 'scrape_channels', urls, options: { mode: v.scrapeMode, folder: $('#optFolder').value, tabs: tabs.length ? tabs : ['videos'], transcripts: $('#optT').checked, maxVideos: +$('#optMax').value || 0 } } });
      if (v.scrapeMode === 'extension') wakeExtension();
      $('#sendNote').textContent = r.job.note || `Started ${urls.length} channel${urls.length > 1 ? 's' : ''} — progress shows on the right.`;
      await poll();
    } catch (e) { toast(e.message, true); }
  };
  bindConnection();
  renderJobs();
  renderLibrary();
  bindHistory();
  const drop = $('#drop2'), file = $('#file2');
  drop.onclick = () => file.click();
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = (e) => { e.preventDefault(); importFiles([...e.dataTransfer.files], 'scraper', renderLibrary); };
  file.onchange = () => importFiles([...file.files], 'scraper', renderLibrary);
}

function bindHistory() {
  $('#bkSave').onclick = () => download('/api/backup', null, 'avenger_backup.zip');
  $('#bkLoad').onclick = () => $('#bkFile').click();
  $('#bkFile').onchange = async () => {
    const f = $('#bkFile').files[0]; if (!f) return;
    const buf = new Uint8Array(await f.arrayBuffer());
    let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    try {
      const r = await api('/api/backup/restore', { method: 'POST', body: { b64: btoa(bin) } });
      S.docs = {}; await poll(); await loadChannels(); renderLibrary();
      toast(`Restored ${r.channels} channel${r.channels === 1 ? '' : 's'}`);
    } catch (e) { toast(e.message, true); }
    $('#bkFile').value = '';
  };
  $('#clrJobs').onclick = async () => { const r = await api('/api/history/clear', { method: 'POST', body: { what: 'jobs' } }); await poll(); renderJobs(); toast(`Cleared ${r.removed} finished job${r.removed === 1 ? '' : 's'}`); };
  $('#clrVers').onclick = async () => {
    if (!confirm('Remove every older version and the “Recently deleted” list?\n\nYour current channels stay. Tip: Save full backup first if you might need them.')) return;
    const r = await api('/api/history/clear', { method: 'POST', body: { what: 'versions' } }); renderLibrary(); toast(`Removed ${r.removed} old version file${r.removed === 1 ? '' : 's'}`);
  };
  $('#clrAll').onclick = async () => {
    const t = prompt('This deletes ALL channels, all versions and all folders. Settings, API key and pairing stay.\n\nSave a backup first if unsure.\n\nType DELETE to confirm:');
    if (t !== 'DELETE') { if (t !== null) toast('Not deleted — you must type DELETE', true); return; }
    try {
      const r = await api('/api/history/clear', { method: 'POST', body: { what: 'all', confirm: 'DELETE' } });
      S.docs = {}; for (const k of Object.keys(S.sel)) S.sel[k].keys = [];
      await poll(); await loadChannels(); renderLibrary(); toast(`Deleted everything (${r.removed} files)`);
    } catch (e) { toast(e.message, true); }
  };
}

async function newFolder() {
  const name = (prompt('New niche folder name (e.g. Aviation, Industrial history):') || '').trim();
  if (!name) return null;
  try { await api('/api/library/folder', { method: 'POST', body: { action: 'add', name } }); await poll(); toast('Folder created'); return name; }
  catch (e) { toast(e.message, true); return null; }
}

function renderLibrary() {
  const el = $('#libTable');
  if (!el) return;
  const v = view('scraper');
  const folders = S.status?.folders || [];
  const bar = $('#folderBar');
  if (bar) {
    bar.innerHTML = folderChips('scraper').replace('class="pills mb"', 'class="pills"') +
      `<button class="btn sm" id="nf2">+ New folder</button>` +
      (v.folder && v.folder !== '__none' ? `<button class="btn sm" id="renF">Rename “${esc(v.folder)}”</button><button class="btn sm danger" id="delF">Remove folder</button>` : '');
    $$('[data-folder]', bar).forEach((b) => b.onclick = () => { v.folder = b.dataset.folder; renderLibrary(); });
    $('#nf2').onclick = async () => { if (await newFolder()) renderLibrary(); };
    $('#renF')?.addEventListener('click', async () => {
      const n = (prompt('New name:', v.folder) || '').trim(); if (!n) return;
      try { await api('/api/library/folder', { method: 'POST', body: { action: 'rename', name: v.folder, newName: n } }); } catch (e) { return toast(e.message, true); }
      v.folder = n; await poll(); await loadChannels(); renderLibrary();
    });
    $('#delF')?.addEventListener('click', async () => {
      if (!confirm(`Remove folder “${v.folder}”? Channels inside are NOT deleted — they become Unsorted.`)) return;
      await api('/api/library/folder', { method: 'POST', body: { action: 'remove', name: v.folder } }); v.folder = ''; await poll(); await loadChannels(); renderLibrary();
    });
  }
  const list = visibleChannels('scraper');
  renderDeleted();
  if (!list.length) { el.innerHTML = `<div class="empty">${S.channels.length ? 'No channels in this folder.' : 'Nothing yet. Scrape a channel above.'}</div>`; return; }
  el.innerHTML = `<div class="tbl-wrap"><table><thead><tr><th>Channel</th><th>Folder</th><th>Videos</th><th>Transcripts</th><th>Tagged</th><th>Thumb text</th><th>Source</th><th>Scraped</th></tr></thead><tbody>
    ${list.map((c) => `<tr>
      <td class="title">${esc(c.title || c.key)}<div class="dim">${esc(c.handle || c.id || '')}${c.subscriberCount ? ' · ' + num(c.subscriberCount) + ' subs' : ''}</div>
        <div class="row" style="gap:6px;margin-top:6px"><button class="btn sm primary" data-upd="${esc(c.key)}" title="Fetch only new uploads and add them — never re-pulls old videos">↻ Latest Data</button><button class="btn sm" data-dl="${esc(c.key)}">JSON</button><button class="btn sm" data-open="${esc(c.key)}">Open →</button><button class="btn sm" data-ver="${esc(c.key)}">Versions</button><button class="btn sm danger" data-del="${esc(c.key)}">Delete</button></div></td>
      <td><select data-mv="${esc(c.key)}"><option value="">Unsorted</option>${folders.map((f) => `<option ${c.folder === f ? 'selected' : ''}>${esc(f)}</option>`).join('')}</select></td>
      <td class="n">${num(c.stats.videos)}</td>
      <td class="n">${num(c.stats.withTranscript)}</td><td class="n">${num(c.stats.withTags)}</td><td class="n">${num(c.stats.withThumbnailText)}</td>
      <td class="dim">${esc(c.method || '')}</td><td class="nowrap">${c.scrapedAt ? new Date(c.scrapedAt).toLocaleString() : ''}</td></tr>`).join('')}
  </tbody></table></div>`;
  $$('[data-mv]').forEach((sl) => sl.onchange = async () => { await api('/api/library/assign', { method: 'POST', body: { keys: [sl.dataset.mv], folder: sl.value } }); await loadChannels(); toast(sl.value ? `Moved to ${sl.value}` : 'Moved to Unsorted'); renderLibrary(); });
  $$('[data-upd]').forEach((b) => b.onclick = async () => {
    b.disabled = true; b.textContent = '↻ Updating…';
    try { const r = await api(`/api/channels/${encodeURIComponent(b.dataset.upd)}/update`, { method: 'POST', body: {} });
      if (r.job && r.job.status === 'pending') { wakeExtension(); toast('Latest Data sent to the extension — progress shows in Jobs'); }
      else toast('Fetching latest uploads — see Jobs'); await poll(); renderLibrary(); }
    catch (e) { toast(e.message, true); b.disabled = false; b.textContent = '↻ Latest Data'; }
  });
  $$('[data-dl]').forEach((b) => b.onclick = () => download(`/api/channels/${encodeURIComponent(b.dataset.dl)}/raw`, null, 'channel.json'));
  $$('[data-open]').forEach((b) => b.onclick = () => { const s = sel('transcripts'); s.keys = [b.dataset.open]; s.mode = 'single'; location.hash = 'transcripts'; });
  $$('[data-del]').forEach((b) => b.onclick = async () => { if (await deleteChannel(b.dataset.del)) renderLibrary(); });
  $$('[data-ver]').forEach((b) => b.onclick = () => showVersions(b.dataset.ver));
}

async function renderDeleted() {
  let box = $('#deletedBox');
  if (!box) { box = document.createElement('div'); box.id = 'deletedBox'; $('#libTable').after(box); }
  let del = [];
  try { del = await api('/api/deleted'); } catch (e) { return; }
  box.innerHTML = del.length ? `<details class="mt"><summary class="dim" style="cursor:pointer">Recently deleted (${del.length}) — restore</summary>
    ${del.map((d) => `<div class="row mt"><span>${esc(d.title)}</span><span class="dim">${num(d.versions[0].stats.videos)} videos · ${d.versions[0].scrapedAt ? new Date(d.versions[0].scrapedAt).toLocaleString() : ''}</span>
      <button class="btn sm" data-undel="${esc(d.key)}" data-uver="${d.versions[0].version}">Restore</button></div>`).join('')}</details>` : '';
  $$('[data-undel]', box).forEach((b) => b.onclick = async () => {
    await api(`/api/channels/${encodeURIComponent(b.dataset.undel)}/restore`, { method: 'POST', body: { version: b.dataset.uver } });
    await loadChannels(); toast('Channel restored'); renderLibrary();
  });
}

async function showVersions(key) {
  const c = S.channels.find((x) => x.key === key);
  const vs = await api(`/api/channels/${encodeURIComponent(key)}/versions`);
  $('#drawerBody').innerHTML = `<h2 style="font:800 24px Urbanist;margin-top:0">Versions — ${esc(c?.title || key)}</h2>
    <p class="dim">Every re-scrape keeps the previous pack. Restoring makes that version current (the current one is kept as a version too).</p>
    ${vs.length ? `<div class="tbl-wrap"><table><thead><tr><th>Scraped</th><th>Videos</th><th>Transcripts</th><th>Tagged</th><th></th></tr></thead><tbody>
      ${vs.map((x) => `<tr><td>${x.scrapedAt ? new Date(x.scrapedAt).toLocaleString() : x.version}</td><td class="n">${num(x.stats.videos)}</td><td class="n">${num(x.stats.withTranscript)}</td><td class="n">${num(x.stats.withTags)}</td>
      <td><button class="btn sm" data-restore="${x.version}">Restore</button></td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">No older versions yet.</div>'}`;
  $('#drawer').classList.remove('hidden');
  $$('[data-restore]').forEach((b) => b.onclick = async () => {
    await api(`/api/channels/${encodeURIComponent(key)}/restore`, { method: 'POST', body: { version: b.dataset.restore } });
    delete S.docs[key]; await loadChannels(); toast('Version restored'); $('#drawer').classList.add('hidden'); renderLibrary();
  });
}

function renderJobs() {
  const el = $('#jobsCard');
  if (!el) return;
  const jobs = (S.status?.jobs || []).slice(0, 6);
  const sig = JSON.stringify(jobs);
  if (el.dataset.sig === sig && el.innerHTML) return;   // unchanged → don't rebuild (keeps buttons clickable)
  el.dataset.sig = sig;
  const label = { scrape_channels: 'Scrape channels (extension)', api_scrape: 'Scrape channels (API / Hybrid)', api_update: 'Latest Data (API)', fill_videos: 'Fill missing data (extension)', server_fill: 'Server transcripts', ocr: 'Thumbnail text (OCR)', ytdlp: 'yt-dlp transcripts', video_analyze: 'Video analysis', ollama_pull: 'Download AI model', gemini_proxy: 'Smaller copy for Gemini', stats_refresh: 'Update competitor views', thumb_analyze: 'Thumbnail analysis', desc_analyze: 'Description analysis', seo_analyze: 'SEO analysis', schedule_analyze: 'Upload schedule analysis', final_recheck: 'Re-check (Final Output)' };
  el.innerHTML = `<h3><span class="d"></span>Jobs</h3>` + (jobs.length ? jobs.map((j) => {
    const prog = Object.entries(j.progress || {});
    return `<div class="job"><div class="row sp"><span class="t">${label[j.type] || j.type}${j.name ? ' · ' + esc(j.name) : j.model ? ' · ' + esc(j.model) : ''}</span><span class="st ${j.status === 'done' ? 'ok' : j.status === 'pending' ? 'no' : 'bad'}">${j.status}</span></div>
      ${j.urls ? `<div class="dim">${j.urls.map(esc).join('<br>')}</div>` : ''}
      ${j.note && j.status === 'pending' ? `<div class="dim">${esc(j.note)}</div>` : ''}
      ${prog.map(([k, p]) => `<div class="dim mt">${esc(p.stage || '')}${p.total ? ` · ${p.done}/${p.total}` : ''}${p.error ? ' — ' + esc(p.error) : ''}</div>${p.total ? `<div class="bar"><i style="width:${Math.round((p.done / p.total) * 100)}%"></i></div>` : ''}`).join('')}
      ${(j.errors || []).slice(0, 3).map((e) => `<div class="dim" style="color:var(--amber)">${esc(e)}</div>`).join('')}
      ${(j.notes || []).map((e) => `<div class="dim">${esc(e)}</div>`).join('')}
      ${j.quotaUnits ? `<div class="dim">API quota used: ${j.quotaUnits} units</div>` : ''}
      ${j.status === 'pending' || j.status === 'running' ? `<button class="btn sm mt" data-cancel="${j.id}">Cancel</button>` : ''}</div>`;
  }).join('') : '<div class="dim">No jobs yet.</div>');
  $$('[data-cancel]', el).forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }); poll(); });
}

// ---------------------------------------------------------------- PAGE 2: Title & Transcript Scraper
async function pageTranscripts() {
  const page = 'transcripts';
  const body = $('#pageBody');
  const docs = await selectedDocs(page);
  body.innerHTML = `<div class="grid2">${inputCard(page)}<div>${connectionCard()}<div class="card" id="jobsCard"></div></div></div><div id="results"></div>`;
  bindInput(page, pageTranscripts);
  bindConnection();
  renderJobs();
  if (!docs.length) return;
  const cur = curDoc(page, docs);
  const vids = cur.doc.videos;
  const ok = vids.filter((v) => v.transcript?.status === 'ok');
  const missing = vids.filter((v) => !['ok', 'none'].includes(v.transcript?.status));
  const words = ok.reduce((n, v) => n + (v.transcript.wordCount || 0), 0);
  const rows = filtered(page, vids);
  const rerender = () => pageTranscripts();
  $('#results').innerHTML = `<div class="card">${channelTabs(page, docs)}
    ${tiles([['Videos', num(vids.length)], ['Transcripts', num(ok.length)], ['No captions', num(vids.filter((v) => v.transcript?.status === 'none').length)], ['Missing / failed', num(missing.length)], ['Videos with errors', num(vids.filter((v) => v.errors?.length).length)], ['Total script words', num(words)]])}
    ${vids.some((v) => v.errors?.length) ? `<div class="advice" style="border-left-color:var(--amber);margin:-4px 0 12px"><b style="color:var(--amber)">Some videos failed.</b> First error: ${esc(vids.find((v) => v.errors?.length).errors.slice(-1)[0])} — hover a status chip for every method tried, then use “Fetch missing”.</div>` : ''}
    <div class="row sp mb"><div class="row">${sortBar(page)}${filterBar(page)}</div>
    <div class="row"><button class="btn sm" id="fillBtn" ${missing.length && !cur.all ? '' : 'disabled'} ${cur.all ? 'title="Pick a single channel to fetch missing"' : ''}>Fetch ${missing.length} missing via extension</button>
    <button class="btn sm" id="ytdlpBtn" ${missing.length && !cur.all ? '' : 'disabled'} title="This PC's server fetches them (Android client, then yt-dlp)">Server fallback</button></div></div>
    <div class="tbl-wrap"><table><thead><tr><th>#</th><th>Title</th><th>Published</th><th>Day</th><th>Month</th><th>Year</th><th>Time</th><th>Type</th><th>Length</th><th>Views</th><th>Likes</th><th>Comments</th><th>Transcript</th><th>Words</th><th>Script preview</th></tr></thead><tbody>
    ${rows.map((v, i) => { const d = dateParts(v.publishedAt); const t = v.transcript || {}; return `<tr>
      <td class="n">${i + 1}</td><td class="title"><a href="${esc(v.url)}" target="_blank" rel="noreferrer">${esc(v.title || v.videoId)}</a>${v._chan ? `<div class="dim" style="font-size:11px">${esc(v._chan)}</div>` : ''}</td>
      <td class="nowrap">${d.date}</td><td>${d.day}</td><td>${d.month}</td><td>${d.year}</td><td class="nowrap">${d.time}</td>
      <td>${vtype(v)}</td><td class="n">${dur(v.durationSeconds)}</td><td class="n">${num(v.viewCount)}</td><td class="n">${num(v.likeCount)}</td><td class="n">${num(v.commentCount)}</td>
      <td>${tStatus(t)}</td><td class="n">${t.status === 'ok' ? num(t.wordCount) : '—'}</td>
      <td class="clip">${t.status === 'ok' ? `<div class="clamp">${esc(t.preview || '')}…</div><span class="more" data-tr="${esc(v.videoId)}">read full script →</span>` : esc(t.note || '') + (t.attempts?.length ? `<div class="dim" style="font-size:11px;margin-top:3px">Tried: ${esc(t.attempts.join(' · '))}</div>` : '')}</td></tr>`; }).join('')}
    </tbody></table></div><div class="dim mt">${rows.length} of ${vids.length} videos · times shown in ${esc(S.tz)} · "n/a" time = YouTube only exposed the date for that video (add an API key in the extension for exact times).</div></div>
    ${exportCard(page, ['json', 'xlsx', 'csv', 'docx'], '<b>Suggested:</b> XLSX to review and sort everything (transcript in its own column); <b>Word</b> if you want to <i>read</i> scripts back-to-back like a document; CSV only for other tools.')}`;
  bindChannelTabs(page, rerender);
  bindSortFilter(page, rerender);
  bindExport(page);
  $$('[data-tr]').forEach((s) => s.onclick = () => { const vd = vids.find((v) => v.videoId === s.dataset.tr); openTranscript(vd._chanKey || cur.key, vd); });
  $('#fillBtn').onclick = async () => {
    try { const r = await api('/api/jobs', { method: 'POST', body: { type: 'fill_videos', channelKey: cur.key, want: ['transcript'] } }); wakeExtension(); toast(r.job ? (r.job.note || 'Sent to extension') : r.message); poll(); }
    catch (e) { toast(e.message, true); }
  };
  $('#ytdlpBtn').onclick = async () => {
    try { const r = await api('/api/fill/server', { method: 'POST', body: { channelKey: cur.key } }); toast(r.job ? 'Server is fetching transcripts — progress in Jobs' : r.message); poll(); }
    catch (e) { toast(e.message, true); }
  };
}
const SRC = { 'live-page': 'live page (team method)', 'server-android': 'server · Android', 'server-android-sdkless': 'server · Android', 'server-embedded': 'server · embedded', 'server-web': 'server · web', 'server-watchpage': 'server · watch page', 'android-client': 'Android client', 'transcript-panel-api': 'transcript panel', 'web-caption': 'web captions', 'server-android': 'server', 'real-player': 'real player', 'transcript-panel-page': 'page panel', 'yt-dlp': 'yt-dlp', 'transcript-panel': 'transcript panel', 'caption-track': 'web captions' };
function tStatus(t) {
  const s = t?.status;
  const tip = esc([t?.source ? 'via ' + (SRC[t.source] || t.source) : '', ...(t?.attempts || [])].filter(Boolean).join('\n'));
  if (s === 'ok') return `<span class="st ok" title="${tip}">${t.auto ? 'auto' : 'ok'}${t.language ? ' · ' + esc(String(t.language).slice(0, 14)) : ''}</span><div class="dim" style="font-size:11px">${esc(SRC[t.source] || t.source || '')}</div>`;
  if (s === 'none') return '<span class="st no">no captions</span>';
  if (s === 'blocked' || s === 'error' || s === 'rate-limited') return `<span class="st bad" title="${tip}">${s}</span>`;
  return '<span class="st no">not fetched</span>';
}
async function openTranscript(key, v) {
  const t = await api(`/api/channels/${encodeURIComponent(key)}/videos/${v.videoId}/transcript`);
  const fmt = (s) => { s = Math.floor(s); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = String(s % 60).padStart(2, '0'); return h ? `${h}:${String(m).padStart(2, '0')}:${x}` : `${m}:${x}`; };
  let showTs = true;
  const draw = () => {
    $('#drawerBody').innerHTML = `<div class="k dim">${esc(v.channelTitle || '')}</div><h2 style="font:800 24px Urbanist;margin:4px 0 6px">${esc(v.title)}</h2>
      <div class="dim mb">${dateParts(v.publishedAt).day}, ${dateParts(v.publishedAt).date} · ${num(t.wordCount)} words · via ${esc(SRC[t.source] || t.source || '?')} ${t.auto ? '· auto-generated' : ''}</div>
      <div class="row mb"><div class="seg"><button id="tsOn" class="${showTs ? 'on' : ''}">Timestamped</button><button id="tsOff" class="${!showTs ? 'on' : ''}">Plain script</button></div><button class="btn sm" id="copyT">Copy script</button></div>
      ${showTs && t.segments?.length ? t.segments.map((s) => `<div class="seg-line"><a class="ts" href="${esc(v.url)}&t=${Math.floor(s.start)}s" target="_blank" rel="noreferrer">${fmt(s.start)}</a><span>${esc(s.text)}</span></div>`).join('') : `<p style="white-space:pre-wrap;line-height:1.7">${esc(t.script || t.text || 'No transcript.')}</p>`}`;
    $('#tsOn').onclick = () => { showTs = true; draw(); };
    $('#tsOff').onclick = () => { showTs = false; draw(); };
    $('#copyT').onclick = () => { navigator.clipboard.writeText(t.script || t.text || ''); toast('Script copied'); };
  };
  draw();
  $('#drawer').classList.remove('hidden');
}
$('#drawerX').onclick = () => $('#drawer').classList.add('hidden');
$('#drawer').onclick = (e) => { if (e.target.id === 'drawer') $('#drawer').classList.add('hidden'); };

// ---------------------------------------------------------------- PAGE 3: Thumbnail Scraper
async function pageThumbs() {
  const page = 'thumbnails';
  const body = $('#pageBody');
  const docs = await selectedDocs(page);
  body.innerHTML = `<div class="grid2">${inputCard(page)}<div>${connectionCard()}<div class="card" id="jobsCard"></div></div></div><div id="results"></div>`;
  bindInput(page, pageThumbs);
  bindConnection();
  renderJobs();
  if (!docs.length) return;
  const v = view(page);
  const cur = curDoc(page, docs);
  const vids = cur.doc.videos;
  const rows = filtered(page, vids);
  const rerender = () => pageThumbs();
  const img = (x) => `https://i.ytimg.com/vi/${x.videoId}/mqdefault.jpg`;
  const grid = rows.map((x, i) => { const d = dateParts(x.publishedAt); return `<div class="tcard"><a href="${esc(x.thumbnails?.maxres || img(x))}" target="_blank" rel="noreferrer"><img loading="lazy" src="${img(x)}" alt=""></a>
    <div class="b"><div class="t">${i + 1}. ${esc(x.title || x.videoId)}</div><div class="m">${d.day}, ${d.date} · ${d.time} · ${num(x.viewCount)} views · ${dur(x.durationSeconds)}${x._chan ? ' · ' + esc(x._chan) : ''}</div>
    ${x.thumbnailText ? `<div class="ocr">Text: ${esc(x.thumbnailText)}</div>` : ''}</div></div>`; }).join('');
  const table = `<div class="tbl-wrap"><table><thead><tr><th>#</th><th>Thumbnail</th><th>Title</th><th>Published</th><th>Day</th><th>Month</th><th>Year</th><th>Time</th><th>Views</th><th>Likes</th><th>Type</th><th>Max-res URL</th><th>HQ URL</th><th>Thumbnail text</th></tr></thead><tbody>
    ${rows.map((x, i) => { const d = dateParts(x.publishedAt); return `<tr><td class="n">${i + 1}</td><td><img class="thumb-mini" loading="lazy" src="${img(x)}" alt=""></td>
      <td class="title"><a href="${esc(x.url)}" target="_blank" rel="noreferrer">${esc(x.title || x.videoId)}</a>${x._chan ? `<div class="dim" style="font-size:11px">${esc(x._chan)}</div>` : ''}</td><td class="nowrap">${d.date}</td><td>${d.day}</td><td>${d.month}</td><td>${d.year}</td><td>${d.time}</td>
      <td class="n">${num(x.viewCount)}</td><td class="n">${num(x.likeCount)}</td><td>${vtype(x)}</td>
      <td class="nowrap"><a href="${esc(x.thumbnails?.maxres)}" target="_blank" rel="noreferrer">maxresdefault.jpg</a></td><td class="nowrap"><a href="${esc(x.thumbnails?.high)}" target="_blank" rel="noreferrer">hqdefault.jpg</a></td>
      <td class="clip">${x.thumbnailText == null ? '<span class="dim">not scanned</span>' : esc(x.thumbnailText)}</td></tr>`; }).join('')}</tbody></table></div>`;
  $('#results').innerHTML = `<div class="card">${channelTabs(page, docs)}
    ${tiles([['Thumbnails', num(vids.length)], ['Text scanned', num(vids.filter((x) => x.thumbnailText != null).length)], ['Channel', esc(cur.doc.channel.title || '')]])}
    <div class="row sp mb"><div class="row">${sortBar(page)}${filterBar(page)}<div class="seg" id="viewSeg"><button data-g="1" class="${v.grid ? 'on' : ''}">Grid</button><button data-g="0" class="${!v.grid ? 'on' : ''}">Spreadsheet</button></div></div>
    <div class="row"><button class="btn sm" id="zipBtn">Download images (ZIP)</button><button class="btn sm" id="ocrBtn">Read thumbnail text (OCR)</button></div></div>
    ${v.grid ? `<div class="tgrid">${grid}</div>` : table}
    <div class="dim mt">${rows.length} of ${vids.length} · images load straight from YouTube's image server (i.ytimg.com). Max-res exists for most HD uploads; older videos fall back to HQ.</div></div>
    ${exportCard(page, ['xlsx', 'csv', 'json'], '<b>Suggested: XLSX</b> — it embeds each thumbnail image next to its title, date, views and URLs, so you can scan visually and still sort/filter. Use the ZIP for the full-size image files. Word is not offered here: it can\'t sort or filter, so it adds nothing for thumbnails.')}`;
  bindChannelTabs(page, rerender);
  bindSortFilter(page, rerender);
  bindExport(page, { includeImages: true });
  $$('#viewSeg button').forEach((b) => b.onclick = () => { v.grid = b.dataset.g === '1'; rerender(); });
  $('#zipBtn').onclick = () => { toast('Collecting images — large channels take a minute…'); download('/api/thumbs/zip', { keys: sel(page).keys, sort: v.sort, quality: 'best' }, 'thumbnails.zip'); };
  $('#ocrBtn').onclick = () => startOcr(sel(page).keys);
}
async function startOcr(keys) {
  try { await api('/api/thumbs/ocr', { method: 'POST', body: { keys } }); toast('Reading thumbnail text — progress in Jobs'); poll(); }
  catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- PAGE 4: Backend Tags & Description Scraper
const WF_FIELDS = [['titles', 'Video titles'], ['thumbnailText', 'Thumbnail text'], ['tags', 'Backend tags'], ['descriptions', 'Descriptions'], ['transcripts', 'Scripts & transcripts']];

async function pageTags() {
  const page = 'tags';
  const body = $('#pageBody');
  const docs = await selectedDocs(page);
  body.innerHTML = `<div class="grid2">${inputCard(page)}<div>${connectionCard()}<div class="card" id="jobsCard"></div>
    <div class="card"><h3><span class="d"></span>Check one video's tags</h3>
      <p class="sub">Paste any video link to see what each source returns — compare it with Tag Extractor.</p>
      <div class="row"><input id="tcUrl" class="full" style="flex:1" placeholder="https://www.youtube.com/watch?v=…" value="${esc(view(page).tcUrl || '')}"><button class="btn primary" id="tcBtn">Check</button></div>
      <div id="tcOut" class="mt"></div></div></div></div><div id="wfCard"></div><div id="results"></div>`;
  bindInput(page, () => { S.wf = null; pageTags(); });
  $('#tcUrl').oninput = (e) => { view(page).tcUrl = e.target.value; };
  $('#tcBtn').onclick = async () => {
    $('#tcOut').innerHTML = '<div class="dim">Checking…</div>';
    try {
      const r = await api('/api/tags/check', { method: 'POST', body: { url: $('#tcUrl').value } });
      $('#tcOut').innerHTML = `${r.title ? `<div class="t" style="font:700 14px Urbanist">${esc(r.title)}</div>` : ''}
        ${r.sources.map((x) => `<div class="mt"><div class="lbl" style="margin:0 0 4px">${esc(x.source)}</div>
          ${x.tags == null ? `<span class="st bad">couldn't check</span>` : x.tags.length ? x.tags.map((t) => `<span class="chip">${esc(t)}</span>`).join('') : '<span class="st no">no tags</span>'}
          ${x.note ? `<div class="dim" style="font-size:12px">${esc(x.note)}</div>` : ''}</div>`).join('')}
        <div class="advice">${esc(r.verdict)}</div>`;
    } catch (e) { $('#tcOut').innerHTML = `<div class="dim" style="color:var(--amber)">${esc(e.message)}</div>`; }
  };
  bindConnection();
  renderJobs();
  if (!docs.length) return;
  await renderWordFreq(docs);
  renderTagsTable(docs);
}

async function renderWordFreq(docs) {
  const page = 'tags', v = view(page);
  const keys = sel(page).keys;
  if (!S.wf || S.wf.sig !== keys.join('|') + v.top) {
    const r = await api('/api/wordfreq', { method: 'POST', body: { keys, top: v.top } });
    S.wf = { sig: keys.join('|') + v.top, data: r };
  }
  const data = S.wf.data;
  if (!v.wfChannel || !keys.includes(v.wfChannel)) v.wfChannel = keys[0];
  const block = v.scope === 'all' ? data.combined : data.perChannel[v.wfChannel];
  const boxes = WF_FIELDS.filter(([f]) => v.fields.includes(f)).map(([f, label]) => {
    const res = block[f];
    let items = v.show === 'phrases' ? res.phrases.map((x) => ({ w: x.phrase, c: x.count })) : v.show === 'tags' && res.wholeTags ? res.wholeTags.map((x) => ({ w: x.tag, c: x.count })) : res.words.map((x) => ({ w: x.word, c: x.count, n: x.videos }));
    const max = items[0]?.c || 1;
    const ocrJob = (S.status?.jobs || []).find((j) => j.type === 'ocr' && keys.some((k) => (j.channelKeys || []).includes(k)));
    const ocrRunning = ocrJob && ['pending', 'running'].includes(ocrJob.status);
    const ocrMsg = ocrRunning ? `Reading thumbnail text… ${ocrJob.progress?.ocr ? `${ocrJob.progress.ocr.done} of ${ocrJob.progress.ocr.total}` : ''} (results appear when it finishes)`
      : ocrJob && ocrJob.status === 'error' ? `Thumbnail OCR failed: ${(ocrJob.errors || [])[0] || 'see Jobs'}`
      : 'Not available — click “Read thumbnail text (OCR)” first.';
    const empty = !res.videosAnalysed ? (f === 'thumbnailText' ? ocrMsg : f === 'transcripts' ? 'Not available — no transcripts fetched yet.' : 'Not available.')
      : f === 'thumbnailText' ? 'No repeated words in thumbnail text (most thumbnails have little or no text).' : 'No repeated words.';
    return `<div class="wf-box"><h4>${label}</h4><div class="dim mb">${res.videosAnalysed} of ${res.videosTotal} videos analysed</div>
      ${items.length ? items.map((x, i) => `<div class="wf-row ${S.hl === x.w ? 'hl' : ''}" data-w="${esc(x.w)}" title="${x.n != null ? `appears in ${x.n} videos` : ''}"><span class="r">${i + 1}</span><span class="w"><i style="width:${Math.max(4, (x.c / max) * 100)}%"></i>${esc(x.w)}</span><span class="c">${num(x.c)}</span></div>`).join('') : `<div class="dim">${empty}</div>`}</div>`;
  }).join('');
  const multi = keys.length > 1;
  $('#wfCard').innerHTML = `<div class="card"><h3><span class="d"></span>Most frequently used words</h3>
    <div class="row sp mb"><div class="row">
      <div class="seg" id="scopeSeg"><button data-s="all" class="${v.scope === 'all' ? 'on' : ''}">Across All Channels</button><button data-s="one" class="${v.scope === 'one' ? 'on' : ''}">Individual Channel</button></div>
      ${v.scope === 'one' && multi ? `<select id="wfCh">${keys.map((k) => `<option value="${esc(k)}" ${k === v.wfChannel ? 'selected' : ''}>${esc(data.channels[k] || k)}</option>`).join('')}</select>` : ''}
      <div class="seg" id="showSeg"><button data-s="words" class="${v.show === 'words' ? 'on' : ''}">Words</button><button data-s="phrases" class="${v.show === 'phrases' ? 'on' : ''}">2-word phrases</button><button data-s="tags" class="${v.show === 'tags' ? 'on' : ''}">Whole tags</button></div>
      <select id="topSel">${[20, 30, 50, 100].map((n) => `<option ${v.top === n ? 'selected' : ''} value="${n}">Top ${n}</option>`).join('')}</select></div>
      <button class="btn sm" id="ocrBtn2">Read thumbnail text (OCR)</button></div>
    <div class="mb">${WF_FIELDS.map(([f, l]) => `<label class="chk"><input type="checkbox" class="wff" value="${f}" ${v.fields.includes(f) ? 'checked' : ''}> ${l}</label>`).join('')}</div>
    <div class="wf">${boxes}</div>
    <div class="dim mt">Common English words (the, and, you…) and YouTube boilerplate (subscribe, video, link…) are excluded. Click a word to highlight it in the table below. ${S.hl ? `Highlighting <mark>${esc(S.hl)}</mark> — <span class="more" id="clearHl" style="color:var(--mint);cursor:pointer">clear</span>` : ''}</div></div>`;
  const re = () => renderWordFreq(docs).then(() => renderTagsTable(docs));
  $$('#scopeSeg button').forEach((b) => b.onclick = () => { v.scope = b.dataset.s; re(); });
  $$('#showSeg button').forEach((b) => b.onclick = () => { v.show = b.dataset.s; re(); });
  $('#wfCh') && ($('#wfCh').onchange = (e) => { v.wfChannel = e.target.value; re(); });
  $('#topSel').onchange = (e) => { v.top = +e.target.value; re(); };
  $$('.wff').forEach((c) => c.onchange = () => { v.fields = $$('.wff').filter((x) => x.checked).map((x) => x.value); re(); });
  $$('.wf-row').forEach((r) => r.onclick = () => { S.hl = S.hl === r.dataset.w ? null : r.dataset.w; re(); });
  $('#clearHl') && ($('#clearHl').onclick = () => { S.hl = null; re(); });
  $('#ocrBtn2').onclick = () => startOcr(keys);
}

function hlText(s) {
  s = esc(s || '');
  if (!S.hl) return s;
  return s.replace(new RegExp(`(^|[^\\p{L}\\p{N}])(${reEsc(esc(S.hl))})(?=[^\\p{L}\\p{N}]|$)`, 'giu'), '$1<mark>$2</mark>');
}

function renderTagsTable(docs) {
  const page = 'tags', v = view(page);
  const cur = curDoc(page, docs);
  const vids = cur.doc.videos;
  let rows = filtered(page, vids);
  const hlOnly = v.hlOnly && S.hl;
  if (hlOnly) {
    const re = new RegExp(`(^|[^\\p{L}\\p{N}])${reEsc(S.hl)}([^\\p{L}\\p{N}]|$)`, 'iu');
    rows = rows.filter((x) => re.test([x.title, x.description, (x.tags || []).join(' '), x.thumbnailText].join(' ')));
  }
  const tagged = vids.filter((x) => x.tags?.length);
  const avgTags = tagged.length ? (tagged.reduce((n, x) => n + x.tags.length, 0) / tagged.length).toFixed(1) : '—';
  const avgDesc = vids.length ? Math.round(vids.reduce((n, x) => n + (x.description || '').length, 0) / vids.length) : 0;
  $('#results').innerHTML = `<div class="card">${channelTabs(page, docs)}
    ${tiles([['Videos', num(vids.length)], ['With backend tags', num(tagged.length)], ['Avg tags / video', avgTags], ['Avg description length', num(avgDesc) + ' chars'], ['Using hashtags', num(vids.filter((x) => x.hashtags?.length).length)], ['Subscribers', num(cur.doc.channel.subscriberCount)]])}
    <div class="row sp mb"><div class="row">${sortBar(page)}${filterBar(page)}${S.hl ? `<label class="chk"><input type="checkbox" id="hlOnly" ${v.hlOnly ? 'checked' : ''}> Only videos containing “${esc(S.hl)}”</label>` : ''}</div>
    <button class="btn sm" id="fillTags" ${cur.all ? 'disabled title="Pick a single channel to fetch missing"' : ''}>Fetch missing tags/descriptions</button></div>
    <div class="tbl-wrap"><table><thead><tr><th>#</th><th>Title</th><th>Published</th><th>Day</th><th>Month</th><th>Year</th><th>Time</th><th>Views</th><th>Type</th><th>Category</th><th>Backend tags</th><th>Hashtags</th><th>Description</th><th>Thumbnail text</th></tr></thead><tbody>
    ${rows.map((x, i) => { const d = dateParts(x.publishedAt); const desc = x.description || ''; return `<tr><td class="n">${i + 1}</td>
      <td class="title"><a href="${esc(x.url)}" target="_blank" rel="noreferrer">${hlText(x.title || x.videoId)}</a>${x._chan ? `<div class="dim" style="font-size:11px">${esc(x._chan)}</div>` : ''}</td>
      <td class="nowrap">${d.date}</td><td>${d.day}</td><td>${d.month}</td><td>${d.year}</td><td>${d.time}</td><td class="n">${num(x.viewCount)}</td><td>${vtype(x)}</td><td>${esc(x.category || '')}</td>
      <td style="min-width:240px">${(x.tags || []).length ? x.tags.map((t) => `<span class="chip">${hlText(t)}</span>`).join('') : `<span class="dim">${x.tagsStatus === 'creator-added-none' || x.fetched?.details ? 'creator added no tags' : 'not fetched'}</span>`}</td>
      <td>${(x.hashtags || []).map(esc).join(' ')}</td>
      <td class="clip"><div class="clamp" style="white-space:pre-wrap">${hlText(desc.slice(0, 400))}</div><span class="more" data-desc="${esc(x.videoId)}">full description →</span></td>
      <td class="clip">${x.thumbnailText == null ? '<span class="dim">not scanned</span>' : hlText(x.thumbnailText)}</td></tr>`; }).join('')}
    </tbody></table></div><div class="dim mt">${rows.length} of ${vids.length} videos</div></div>
    ${exportCard(page, ['xlsx', 'json', 'csv', 'wordfreq_csv', 'docx'], '<b>Suggested: XLSX</b> — one sheet per channel with tags and descriptions, plus word-frequency sheets (all channels combined and per channel) for every content type. <b>Word</b> is handy for reading descriptions in full; CSV only for other tools.')}`;
  const rerender = () => renderTagsTable(docs);
  bindChannelTabs(page, rerender);
  bindSortFilter(page, rerender);
  bindExport(page, { includeWordFreq: true, top: v.top });
  $('#hlOnly') && ($('#hlOnly').onchange = (e) => { v.hlOnly = e.target.checked; rerender(); });
  $$('[data-desc]').forEach((s) => s.onclick = () => {
    const x = vids.find((y) => y.videoId === s.dataset.desc);
    $('#drawerBody').innerHTML = `<h2 style="font:800 22px Urbanist">${esc(x.title)}</h2><div class="lbl">Backend tags</div><div>${(x.tags || []).map((t) => `<span class="chip">${esc(t)}</span>`).join('') || 'none'}</div><div class="lbl">Description</div><p style="white-space:pre-wrap">${hlText(x.description)}</p>`;
    $('#drawer').classList.remove('hidden');
  });
  $('#fillTags').onclick = async () => {
    try { const r = await api('/api/jobs', { method: 'POST', body: { type: 'fill_videos', channelKey: cur.key, want: ['tags', 'description'] } }); wakeExtension(); toast(r.job ? (r.job.note || 'Sent to extension') : r.message); poll(); }
    catch (e) { toast(e.message, true); }
  };
}

// ---------------------------------------------------------------- Lite mode (low-spec PCs: outside AI does the analysis)
function isLite() { return !!S.status?.lite; }
function liteBadge() {
  const el = $('.funnel');
  if (el && isLite() && !$('#liteBadge')) el.insertAdjacentHTML('afterend', '<div id="liteBadge" class="lite-badge" title="Lite mode: no local AI models run on this PC — your ChatGPT / Claude / Gemini does the analysis">Lite · outside AI</div>');
}

// ---------------------------------------------------------------- locked pages
function lockedPage(p) {
  const sys = S.status?.system || {};
  const item = (ok, name, hint) => `<div><b class="${ok ? 'yes' : 'no'}">${ok ? '✓' : '✗'} ${name}</b><div class="dim">${hint}</div></div>`;
  return `${hero({ ...p, blurb: 'Specified in the brief — this page is built in the next stage, after Phase 1 is confirmed working on your PC.' })}
  <div class="card"><h3><span class="d"></span>What this page will do</h3><ul class="plan">${(PLANS[p.id] || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>
  <div class="card"><h3><span class="d"></span>Readiness on this PC</h3><div class="sys">
    ${item(sys.ffmpeg, 'FFmpeg', 'frames, audio, scene cuts')}
    ${item(sys.ollama, 'Ollama', sys.ollamaModels?.length ? sys.ollamaModels.slice(0, 4).join(', ') : 'local AI models')}
    ${item(sys.tesseract, 'Tesseract OCR', 'text in thumbnails / frames')}
    ${item(sys.ytdlp, 'yt-dlp', 'reference media download')}
    ${item(S.status?.settings?.apiKey, 'YouTube API key', 'set it in System check')}
    ${item(S.channels.length > 0, 'Reference JSON packs', `${S.channels.length} channel(s) collected`)}</div></div>`;
}

// ---------------------------------------------------------------- system drawer
$('#sysBtn').onclick = async () => {
  const sys = S.status?.system || {};
  const yn = (b) => `<b class="${b ? 'yes' : 'no'}">${b ? 'installed' : 'not found'}</b>`;
  let licHtml = '';
  try {
    const L = await api('/api/license/status');
    if (L && L.enabled) licHtml = `<div class="lbl">Access</div><div class="advice"><div class="row sp"><div>
      <b class="yes">Activated</b>${L.label ? ' — ' + esc(L.label) : ''}${L.expires ? `<div class="dim">valid until ${new Date(L.expires * 1000).toLocaleDateString()}</div>` : ''}
      ${L.offline ? '<div class="dim">offline — will re-check when back online</div>' : ''}</div>
      <button class="btn sm" id="licOut">Sign out / change code</button></div></div>`;
  } catch (e) { /* locked pages never reach here */ }
  $('#drawerBody').innerHTML = `<h2 style="font:800 26px Urbanist;margin-top:0">System check &amp; settings</h2>
    ${licHtml}
    ${isLite() ? `<div class="advice"><b>Lite mode</b> — made for low-spec PCs. Nothing heavy runs on this computer: no Whisper, no Ollama, no text reader (OCR), no face model, no frame-by-frame video scan.
      Your own outside AI does the analysis (Gemini for the video, ChatGPT / Claude for thumbnails, description and SEO). FFmpeg is optional (only reads the video's length).</div>` : ''}
    <div class="sys">
      <div>Python<br><b class="yes">${esc(sys.python || '?')}</b></div>
      <div>FFmpeg<br>${yn(sys.ffmpeg)}<div class="dim">Phase 2+</div></div>
      <div>Ollama<br>${yn(sys.ollama)}<div class="dim">${esc((sys.ollamaModels || []).join(', ') || 'Phase 2+')}</div></div>
      <div>Tesseract OCR<br>${yn(sys.tesseract)}<div class="dim">thumbnail text</div></div>
      <div>yt-dlp<br>${yn(sys.ytdlp)}<div class="dim">transcript fallback</div></div></div>
    <div class="lbl">Timezone for dates &amp; times</div>
    <input id="tzIn" class="full" value="${esc(S.tz)}" placeholder="e.g. Asia/Karachi">
    <div class="lbl">YouTube Data API key (optional, free)</div>
    <input id="keyIn" class="full" type="password" placeholder="${S.status?.settings?.apiKey ? 'saved — type to replace' : 'AIza…'}">
    <p class="dim">Shared with the paired extension. It gives exact publish times, likes and comment counts. Google gives each project 10,000 free quota units a day; a 1,000-video channel uses about 45.</p>
    <button class="btn primary mt" id="saveSet">Save</button>`;
  $('#drawer').classList.remove('hidden');
  $('#licOut') && ($('#licOut').onclick = async () => {
    if (!confirm('Sign out on this computer? You\'ll need your access code to use the tool again.')) return;
    await api('/api/license/logout', { method: 'POST' }); location.href = '/activate';
  });
  $('#saveSet').onclick = async () => {
    const tz = $('#tzIn').value.trim();
    try { new Intl.DateTimeFormat('en', { timeZone: tz }); } catch (e) { return toast('Unknown timezone', true); }
    const body = { timezone: tz };
    if ($('#keyIn').value.trim()) body.apiKey = $('#keyIn').value.trim();
    await api('/api/settings', { method: 'POST', body });
    S.tz = tz; toast('Saved'); $('#drawer').classList.add('hidden'); await poll(); render();
  };
};

// ---------------------------------------------------------------- polling
async function poll() {
  try { S.status = await api('/api/status'); } catch (e) { return; }
  liteBadge();
  const st = S.status;
  const pill = $('#connPill');
  pill.className = 'conn ' + (st.paired ? (st.extension.online ? 'on' : 'idle') : 'off');
  pill.querySelector('span').textContent = st.paired ? (st.extension.online ? 'Extension connected' : 'Paired · extension idle') : 'Extension not paired';
  renderJobs();
  if (typeof vaTick === 'function') vaTick();
  if (typeof taTickAll === 'function') taTickAll();
  if (typeof seoTickAll === 'function') seoTickAll();
  if (typeof schedTick === 'function') schedTick();
  // refresh data when a job finishes
  let changed = false;
  for (const j of st.jobs) {
    const sig = `${j.id}:${j.status}:${(j.results || []).length}`;
    if (!S.jobsSeen.has(sig)) { S.jobsSeen.add(sig); if (j.status === 'done' || (j.results || []).length) changed = true; }
  }
  if (changed && poll.ready) {
    await loadChannels();
    for (const j of st.jobs) for (const k of [...(j.results || []), j.channelKey, ...(j.channelKeys || [])]) if (k) delete S.docs[k];
    S.wf = null;                       // word counts must be recomputed (e.g. thumbnail OCR just finished)
    if (S.page === 'scraper') renderLibrary();
    else if (['video', 'thumbanalyzer', 'description', 'seo', 'schedule', 'final'].includes(S.page)) {}   // Phase 2 pages refresh themselves (vaTick / taTick)
    else S.pendingRender = true;
  }
  // re-render once the user isn't typing / reading a drawer, so finished jobs always show up
  if (S.pendingRender && !['video', 'thumbanalyzer', 'description', 'seo', 'schedule', 'final', 'scraper'].includes(S.page) && $('#drawer').classList.contains('hidden')
      && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) { S.pendingRender = false; render(); }
  poll.ready = true;
}

// ---------------------------------------------------------------- remember where you left off
function uiSnapshot() {
  return JSON.stringify({ page: S.page, sel: S.sel, view: S.view, hl: S.hl });
}
let lastUi = '';
function saveUi() {
  const snap = uiSnapshot();
  if (snap === lastUi) return;
  lastUi = snap;
  fetch('/api/ui', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: snap }).catch(() => {});
}
async function loadUi() {
  try {
    const u = await api('/api/ui');
    if (u && typeof u === 'object') {
      if (u.sel) S.sel = u.sel;
      if (u.view) S.view = u.view;
      if (u.hl) S.hl = u.hl;
      if (!location.hash && u.page && PAGES.some((p) => p.id === u.page)) { S.page = u.page; history.replaceState(null, '', '#' + u.page); }
    }
  } catch (e) { /* first run */ }
  lastUi = uiSnapshot();
}
window.addEventListener('beforeunload', saveUi);

(async () => {
  await loadUi();
  await poll();
  if (S.status?.settings?.timezone) S.tz = S.status.settings.timezone;
  else if (S.status) api('/api/settings', { method: 'POST', body: { timezone: S.tz } }).catch(() => {});
  await loadChannels();
  render();
  setInterval(poll, 2500);
  setInterval(saveUi, 1500);
})();
