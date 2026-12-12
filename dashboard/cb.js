/* Adlevelify Avenger 1 — Phase 2 · Content Comparison & Competitor Benchmarking
   Title / Script / Thumbnail analysis vs competitor data (Phase 1), via the outside-AI
   copy-prompt / paste-answer bridge. Editorial scores out of 10 — never CTR/virality. */
const CB = { projects: [], cur: null, st: null, loaded: null };
const CB_AIKEY = { title: 'cbt', script: 'cbs', thumbnail: 'cbn' };
const CB_RUBRIC = {
  title: ['length', 'structure', 'trendingPatterns', 'performanceComparison', 'curiosityGap', 'emotionalTriggers', 'conflictPresentation', 'readability', 'audienceRelevance', 'originality', 'templateWeakness', 'contentAlignment'],
  script: ['openingHook', 'storyStructure', 'storyBeats', 'mainConflict', 'conflictEscalation', 'revealStrategy', 'pacing', 'narrationSpeed', 'writingStyle', 'englishComplexity', 'readability', 'retentionPotential', 'curiositySuspense', 'emotionalEngagement', 'repetitionFiller', 'dialogueQuality', 'transitions', 'realismLogic', 'climaxResolution', 'titleAlignment', 'nicheRelevance', 'originality'],
  thumbnail: ['trends', 'performanceComparison', 'visualComposition', 'mainConflict', 'curiosityGap', 'emotionalImpact', 'colorGrading', 'characterPresentation', 'typography', 'thumbnailText', 'visualHierarchy', 'mobileReadability', 'visualClutter', 'visualQuality', 'titleAlignment', 'scriptAlignment', 'hookAlignment', 'audienceRelevance', 'clickPotential', 'templateWeakness'],
};
const CB_LABEL = { length: 'Title length', structure: 'Title structure', trendingPatterns: 'Trending patterns', performanceComparison: 'Performance comparison', curiosityGap: 'Curiosity gap', emotionalTriggers: 'Emotional triggers', conflictPresentation: 'Conflict presentation', readability: 'Readability', audienceRelevance: 'Audience relevance', originality: 'Originality', templateWeakness: 'Template weaknesses', contentAlignment: 'Content alignment', openingHook: 'Opening hook', storyStructure: 'Story structure', storyBeats: 'Story beats', mainConflict: 'Main conflict', conflictEscalation: 'Conflict escalation', revealStrategy: 'Reveal strategy', pacing: 'Pacing', narrationSpeed: 'Narration speed (WPM)', writingStyle: 'Writing style', englishComplexity: 'English complexity', retentionPotential: 'Retention potential', curiositySuspense: 'Curiosity & suspense', emotionalEngagement: 'Emotional engagement', repetitionFiller: 'Repetition & filler', dialogueQuality: 'Dialogue quality', transitions: 'Transitions', realismLogic: 'Realism & logic', climaxResolution: 'Climax & resolution', titleAlignment: 'Title alignment', nicheRelevance: 'Niche & audience relevance', trends: 'Thumbnail trends', visualComposition: 'Visual composition', emotionalImpact: 'Emotional impact', colorGrading: 'Colour grading', characterPresentation: 'Character presentation', typography: 'Typography', thumbnailText: 'Thumbnail text', visualHierarchy: 'Visual hierarchy', mobileReadability: 'Mobile readability', visualClutter: 'Visual clutter', visualQuality: 'Visual quality', scriptAlignment: 'Script alignment', hookAlignment: 'Opening-hook alignment', clickPotential: 'Click potential (est.)' };

const cbV = () => view('cb');
async function cbLoadProjects() { CB.projects = await api('/api/cb/projects'); }
async function cbOpen(pid) {
  if (!pid) { CB.cur = null; CB.st = null; CB.loaded = null; return; }
  const r = await api(`/api/cb/projects/${pid}`); CB.cur = r.project; CB.st = r; CB.loaded = pid;
}
let cbSaveT;
function cbSave(now) {
  clearTimeout(cbSaveT);
  const go = async () => {
    const p = CB.cur; if (!p) return;
    const body = { id: p.id, name: p.name, niche: p.niche, audience: p.audience, refs: p.refs, title: p.title, titles: p.titles, script: p.script, scriptDepth: p.scriptDepth, scriptMode: p.scriptMode, scriptScope: p.scriptScope };
    try { const r = await api('/api/cb/projects', { method: 'POST', body }); p.updatedAt = r.updatedAt; const t = $('#cbSaved'); if (t) t.textContent = 'Saved'; } catch (e) { toast(e.message, true); }
  };
  const t = $('#cbSaved'); if (t) t.textContent = 'Saving…';
  if (now) return go();
  cbSaveT = setTimeout(go, 600);
}

// ---------------------------------------------------------------- shared shell
function cbPage(kind) {
  return async function () {
    const body = $('#pageBody');
    if (!S.channels.length) { try { await loadChannels(); } catch (e) {} }
    await cbLoadProjects();
    const v = cbV();
    if (v.pid && !CB.projects.some((p) => p.id === v.pid)) v.pid = null;
    if (!v.pid && CB.projects.length) v.pid = CB.projects[0].id;
    if (v.pid !== CB.loaded || (v.pid && !CB.cur)) await cbOpen(v.pid);
    if (!CB.cur) {
      body.innerHTML = `<div class="card"><h3><span class="d"></span>Start a comparison project</h3>
        <p class="sub">One project per video. Pick your competitor channels once (from Phase 1), then run the Title, Script and Thumbnail analysis on this video.</p>
        <div class="row"><input id="cbNew" placeholder="Project name, e.g. Ep 12 — The Lost Foundry" style="flex:1;min-width:240px"><button class="btn primary" id="cbNewBtn">Create project</button></div>
        ${CB.projects.length ? `<div class="lib mt">${CB.projects.map((p) => `<div class="lib-i" data-open="${p.id}"><div><div class="t">${esc(p.name || 'Untitled')}</div><div class="m">${p.refs} competitor channel(s) · ${esc(p.niche || 'no niche')}</div></div></div>`).join('')}</div>` : ''}</div>`;
      $('#cbNewBtn').onclick = cbCreate; $('#cbNew').onkeydown = (e) => { if (e.key === 'Enter') cbCreate(); };
      $$('[data-open]').forEach((el) => el.onclick = async () => { cbV().pid = el.dataset.open; await cbOpen(el.dataset.open); render(); });
      return;
    }
    const p = CB.cur, rep = (p.analyses || {})[kind];
    const smode = kind === 'script' ? cbScriptMode(p) : null;
    const batchMode = smode === 'batch';
    const ledgerMode = smode === 'ledger';
    const thumbLedger = kind === 'thumbnail' && cbThumbMode(p) === 'ledger';
    let rightCol;
    if (batchMode) rightCol = cbBatchBridge(p);
    else rightCol = (ledgerMode ? '<div id="cbLedger"></div>' : '') + (thumbLedger ? '<div id="cbThumbLedger"></div>' : '') + cbBridgeCard(kind, rep);
    body.innerHTML = `${cbProjectBar()}<div class="grid2"><div>${cbRefCard()}${cbInputCard(kind)}</div><div>${rightCol}<div id="cbReport"></div></div></div>`;
    cbBindProjectBar(kind); cbBindRef(kind); cbBindInput(kind);
    if (batchMode) cbBindBatchBridge(p); else cbBindBridge(kind);
    if (ledgerMode) cbLoadLedger(p);
    if (thumbLedger) cbLoadThumbLedger(p);
    if (rep) cbRenderReport(kind, rep);
  };
}
const pageCBTitle = cbPage('title');
const pageCBScript = cbPage('script');
const pageCBThumb = cbPage('thumbnail');

async function cbCreate() {
  const name = ($('#cbNew')?.value || '').trim() || 'Untitled';
  const r = await api('/api/cb/projects', { method: 'POST', body: { name } });
  cbV().pid = r.id; await cbOpen(r.id); render();
}
function cbProjectBar() {
  const p = CB.cur;
  const opts = CB.projects.map((x) => `<option value="${x.id}" ${x.id === p.id ? 'selected' : ''}>${esc(x.name || 'Untitled')}</option>`).join('');
  return `<div class="card"><div class="row sp"><div class="row">
      <span class="lbl" style="margin:0">Project</span><select id="cbPid" style="min-width:240px">${opts}</select>
      <button class="btn sm" id="cbNew2">+ New</button><span class="dim" id="cbSaved"></span></div>
    <button class="btn sm danger" id="cbDel">Delete project</button></div>
    <div class="sys mt"><div><div class="lbl" style="margin-top:0">Project name</div><input class="full" id="cbName" value="${esc(p.name || '')}"></div>
      <div><div class="lbl" style="margin-top:0">Niche</div><input class="full" id="cbNiche" value="${esc(p.niche || '')}" placeholder="e.g. industrial history"></div>
      <div><div class="lbl" style="margin-top:0">Target audience</div><input class="full" id="cbAud" value="${esc(p.audience || '')}" placeholder="e.g. history buffs 25-45"></div></div></div>`;
}
function cbBindProjectBar(kind) {
  $('#cbPid').onchange = async (e) => { cbV().pid = e.target.value; await cbOpen(e.target.value); render(); };
  $('#cbNew2').onclick = async () => { const n = (prompt('New project name:') || '').trim(); if (!n) return; const r = await api('/api/cb/projects', { method: 'POST', body: { name: n } }); cbV().pid = r.id; await cbOpen(r.id); render(); };
  $('#cbDel').onclick = async () => { if (!confirm('Delete this comparison project?')) return; await api(`/api/cb/projects/${CB.cur.id}`, { method: 'DELETE' }); cbV().pid = null; CB.cur = null; CB.loaded = null; render(); };
  $('#cbName').oninput = (e) => { CB.cur.name = e.target.value; cbSave(); };
  $('#cbNiche').oninput = (e) => { CB.cur.niche = e.target.value; cbSave(); };
  $('#cbAud').oninput = (e) => { CB.cur.audience = e.target.value; cbSave(); };
}

// ---------------------------------------------------------------- reference (competitor) channels
function cbRefCard() {
  const p = CB.cur; const refs = p.refs || { mode: 'multi', keys: [] };
  const chans = S.channels || [];
  const single = refs.mode === 'single';
  const folders = [...new Set(chans.map((c) => c.folder).filter(Boolean))].sort();
  const chips = folders.length ? `<div class="row mb" style="flex-wrap:wrap;gap:6px"><span class="dim" style="align-self:center">Folders:</span>${folders.map((fd) => {
    const keys = chans.filter((c) => c.folder === fd).map((c) => c.key);
    const allSel = keys.length && keys.every((k) => (refs.keys || []).includes(k));
    return `<button class="fchip ${allSel ? 'on' : ''}" data-cbfolder="${esc(fd)}">📁 ${esc(fd)}<small>${keys.length}</small></button>`;
  }).join('')}${(refs.keys || []).length ? '<button class="fchip" data-cbfolder-clear>Clear</button>' : ''}</div>` : '';
  const rows = chans.map((c) => `<label class="lib-i ${(refs.keys || []).includes(c.key) ? 'sel' : ''}" style="cursor:pointer"><input type="${single ? 'radio' : 'checkbox'}" name="cbRef" value="${esc(c.key)}" ${(refs.keys || []).includes(c.key) ? 'checked' : ''}>
    <div><div class="t">${esc(c.title || c.key)}${c.folder ? ` <span class="chip">📁 ${esc(c.folder)}</span>` : ''}</div><div class="m">${num(c.stats?.videos)} videos · ${num(c.stats?.withTranscript)} transcripts</div></div></label>`).join('');
  return `<div class="card"><h3><span class="d"></span>Competitor channels <span class="dim">(Phase 1 packs)</span></h3>
    <p class="sub">Reverse-engineered as the evidence for every analysis on this video. Views are context only — never treated as CTR or retention.</p>
    <div class="row sp mb"><div class="seg"><button data-cbmode="single" class="${single ? 'on' : ''}">Single</button><button data-cbmode="multi" class="${single ? '' : 'on'}">Multiple</button></div>
      ${single ? '' : '<button class="btn sm" id="cbSelAll">Select all</button>'}<span class="dim">${(refs.keys || []).length} selected</span></div>
    ${chips}
    <div class="lib" style="max-height:230px">${rows || '<div class="empty">No channel packs yet — scrape competitors on the Channel JSON Scraper page.</div>'}</div></div>`;
}
function cbBindRef(kind) {
  const p = CB.cur; p.refs = p.refs || { mode: 'multi', keys: [] };
  $$('[data-cbmode]').forEach((b) => b.onclick = () => { p.refs.mode = b.dataset.cbmode; if (p.refs.mode === 'single') p.refs.keys = (p.refs.keys || []).slice(0, 1); cbSave(true).then(render); });
  $('#cbSelAll') && ($('#cbSelAll').onclick = () => { p.refs.keys = (S.channels || []).map((c) => c.key); cbSave(true).then(render); });
  $$('input[name=cbRef]').forEach((el) => el.onchange = () => { p.refs.keys = $$('input[name=cbRef]:checked').map((x) => x.value); cbSave(true).then(render); });
  $$('[data-cbfolder]').forEach((b) => b.onclick = () => {
    const keys = (S.channels || []).filter((c) => c.folder === b.dataset.cbfolder).map((c) => c.key);
    if (!keys.length) return; p.refs.mode = 'multi';
    const cur = new Set(p.refs.keys || []); const allSel = keys.every((k) => cur.has(k));
    keys.forEach((k) => allSel ? cur.delete(k) : cur.add(k)); p.refs.keys = [...cur]; cbSave(true).then(render);
  });
  $('[data-cbfolder-clear]') && ($('[data-cbfolder-clear]').onclick = () => { p.refs.keys = []; cbSave(true).then(render); });
}

// comparison mode for scripts: ledger (all, 1 paste) · quick (top N) · batched (deepest)
const cbScriptMode = (p) => ['quick', 'batch', 'ledger'].includes(p.scriptMode) ? p.scriptMode : 'ledger';
const cbThumbMode = (p) => ['quick', 'ledger'].includes(p.thumbMode) ? p.thumbMode : 'ledger';
function cbScriptModeCard(p) {
  const mode = cbScriptMode(p);
  const depth = (p.scriptDepth === undefined ? 8 : p.scriptDepth);
  const scope = p.scriptScope || 'all';
  return `<div class="lbl">Compare my script against competitors</div>
    <div class="seg mb"><button data-smode="ledger" class="${mode === 'ledger' ? 'on' : ''}">Ledger — all (1 paste)</button><button data-smode="quick" class="${mode === 'quick' ? 'on' : ''}">Quick (top N)</button><button data-smode="batch" class="${mode === 'batch' ? 'on' : ''}">Batched (deepest)</button></div>
    ${mode === 'ledger' ? `<div class="dim">Recommended. The tool measures EVERY competitor script (any count — 200, 2,000, whatever) into niche numbers plus a top sample, so a single paste covers them all. You get an instant metric comparison and an AI verdict grounded in the whole niche.</div>`
    : mode === 'quick' ? `<div class="row" style="gap:8px;align-items:center"><span class="dim">Depth</span><select id="cbDepth">${[3, 5, 8, 10, 15, 20, 30].map((n) => `<option value="${n}" ${+depth === n ? 'selected' : ''}>Top ${n} by views</option>`).join('')}</select>
        <span class="dim">Top N competitor full scripts in one prompt. Fast spot-check; 15+ usually needs Claude/Gemini.</span></div>`
    : `<div class="row" style="gap:8px;align-items:center"><span class="dim">Cover</span><select id="cbScope"><option value="20" ${scope == 20 ? 'selected' : ''}>Top 20 by views</option><option value="40" ${scope == 40 ? 'selected' : ''}>Top 40 by views</option><option value="all" ${scope === 'all' ? 'selected' : ''}>All with transcripts</option></select>
        <span class="dim">Sends FULL competitor scripts in batches you run one by one — deepest, but several runs. Use when you want the AI to read entire competitor scripts, not just the ledger numbers.</span></div>`}`;
}

// ---------------------------------------------------------------- inputs (kind-specific)
function cbInputCard(kind) {
  const p = CB.cur;
  if (kind === 'title') {
    return `<div class="card"><h3><span class="d"></span>Your title(s)</h3>
      <p class="sub">Two ways to add titles — use either or both.</p>
      <div class="lbl">Single title</div><input class="full" id="cbTitle" value="${esc(p.title || '')}" placeholder="The title you plan to publish">
      <div class="lbl">Multiple titles (one per line)</div><textarea rows="5" id="cbTitles" placeholder="Paste several title options, one per line">${esc(p.titles || '')}</textarea></div>`;
  }
  if (kind === 'script') {
    const files = p.scripts || [];
    return `<div class="card"><h3><span class="d"></span>Your script(s)</h3>
      <div class="lbl" style="margin-top:0">Single video script</div><textarea rows="8" id="cbScript" placeholder="Paste the full script…">${esc(p.script || '')}</textarea>
      <div class="dim mt">${(p.script || '').split(/\s+/).filter(Boolean).length} words</div>
      ${cbScriptModeCard(p)}
      <div class="lbl">Multiple scripts — drop files (keeps each separate)</div>
      <label class="drop" id="cbScriptDrop">Drop .docx / .pdf / .txt files here or click<input type="file" id="cbScriptFiles" accept=".docx,.pdf,.txt,.md" multiple hidden></label>
      ${files.length ? `<div class="lib mt">${files.map((s, i) => `<div class="lib-i"><div><div class="t">${esc(s.name)}</div><div class="m">${s.text.split(/\s+/).filter(Boolean).length} words</div></div><div class="r"><button class="btn sm danger" data-rmscript="${i}">✕</button></div></div>`).join('')}<div class="row mt"><button class="btn sm" id="cbScriptClear">Clear all files</button></div></div>` : ''}</div>`;
  }
  // thumbnail
  const thumbs = p.thumbs || [];
  const tmode = cbThumbMode(p);
  return `<div class="card"><h3><span class="d"></span>Your thumbnail(s) <span class="dim">(1–10)</span></h3>
    <p class="sub">PNG / JPG / WEBP, ideally 1280×720. Your image is what the AI actually sees — attach it when you run the prompt.</p>
    <label class="drop" id="cbThumbDrop">Drop image(s) here or click<input type="file" id="cbThumbFiles" accept="image/png,image/jpeg,image/webp" multiple hidden></label>
    <div class="ta-grid mt">${thumbs.map((t) => `<div class="ta-opt"><img src="/api/cb/projects/${p.id}/thumb/${t.id}?t=${Math.round(t.addedAt || 0)}" alt=""><div class="row sp"><span class="dim" style="font-size:11px">${esc(t.id)} · ${t.w || '?'}×${t.h || '?'}</span><button class="btn sm danger" data-rmthumb="${t.id}">✕</button></div></div>`).join('') || '<div class="empty">No thumbnails yet.</div>'}</div>
    <div class="lbl">Compare against competitor thumbnails</div>
    <div class="seg"><button data-tmode="ledger" class="${tmode === 'ledger' ? 'on' : ''}">Ledger — all (1 paste)</button><button data-tmode="quick" class="${tmode === 'quick' ? 'on' : ''}">Quick (text + stats)</button></div>
    <div class="dim mt">${tmode === 'ledger'
      ? 'Recommended. The tool turns every competitor thumbnail into a visual fingerprint (brightness, contrast, colour, busyness, on-thumb text) and compares your thumbnail against the whole-niche numbers — one paste, any count.'
      : 'Sends competitor thumbnail text + titles + views only (no visual fingerprints). Faster, lighter.'}</div></div>
  <div class="card"><h3><span class="d"></span>Competitor comparison pack <span class="dim">(Word doc + JSON)</span></h3>
    <p class="sub">Grab the top most-viewed competitor thumbnails as a <b>Word document</b> (images + whole-niche numbers), then copy the <b>JSON prompt</b>. Give your own AI (ChatGPT / Claude / Gemini) <b>YOUR thumbnail + this doc + the prompt</b> → it compares yours against the competitors and gives a verdict. File stays under 50&nbsp;MB.</p>
    <div class="lbl" style="margin-top:0">How many competitor thumbnails?</div>
    <div class="seg">${[['50', 'Top 50'], ['30', 'Top 30'], ['all', 'All']].map(([v, t]) => `<button data-tpn="${v}" class="${(p.thumbDocN || '50') === v ? 'on' : ''}">${t}</button>`).join('')}</div>
    <div class="row mt" style="gap:8px;flex-wrap:wrap">
      <button class="btn primary" id="cbDocBtn">⤓ Download competitor Word doc</button>
      <button class="btn" id="cbCmpBtn">Copy JSON prompt</button>
      <span class="dim" id="cbCmpMsg"></span></div>
    <textarea id="cbCmpBox" rows="5" class="full mt" readonly style="display:none"></textarea>
    <div class="dim mt">Most-viewed first. "All" embeds up to 150 images (doc stays openable &amp; under 50&nbsp;MB); the niche numbers still cover every competitor. Editorial — never a CTR/viral prediction.</div></div>`;
}
function cbBindInput(kind) {
  const p = CB.cur;
  if (kind === 'title') {
    $('#cbTitle').oninput = (e) => { p.title = e.target.value; cbStale('title'); cbSave(); };
    $('#cbTitles').oninput = (e) => { p.titles = e.target.value; cbStale('title'); cbSave(); };
  }
  if (kind === 'script') {
    $('#cbScript').oninput = (e) => { p.script = e.target.value; cbStale('script'); cbSave(); };
    $('#cbDepth') && ($('#cbDepth').onchange = (e) => { p.scriptDepth = e.target.value === 'all' ? 'all' : +e.target.value; cbStale('script'); cbSave(true); });
    $$('[data-smode]').forEach((b) => b.onclick = () => { p.scriptMode = b.dataset.smode; cbSave(true).then(render); });
    $('#cbScope') && ($('#cbScope').onchange = (e) => { p.scriptScope = e.target.value; cbSave(true); });
    const drop = $('#cbScriptDrop'), file = $('#cbScriptFiles');
    drop.onclick = () => file.click();
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
    drop.ondragleave = () => drop.classList.remove('over');
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); cbUploadScripts([...e.dataTransfer.files]); };
    file.onchange = () => cbUploadScripts([...file.files]);
    $$('[data-rmscript]').forEach((b) => b.onclick = async () => { await api(`/api/cb/projects/${p.id}/script-remove`, { method: 'POST', body: { index: +b.dataset.rmscript } }); await cbOpen(p.id); render(); });
    $('#cbScriptClear') && ($('#cbScriptClear').onclick = async () => { await api(`/api/cb/projects/${p.id}/script-clear`, { method: 'POST' }); await cbOpen(p.id); render(); });
  }
  if (kind === 'thumbnail') {
    $$('[data-tmode]').forEach((b) => b.onclick = () => { p.thumbMode = b.dataset.tmode; cbSave(true).then(render); });
    $$('[data-tpn]').forEach((b) => b.onclick = () => { p.thumbDocN = b.dataset.tpn; cbSave(true).then(render); });
    const docN = () => { const v = p.thumbDocN || '50'; return v === 'all' ? 0 : +v; };
    const hasRefs = () => !!((p.refs || {}).keys || []).length;
    $('#cbDocBtn') && ($('#cbDocBtn').onclick = () => { if (!hasRefs()) return toast('Select competitor channels first', true); toast('Building Word doc…'); cbDownload(`/api/cb/projects/${p.id}/comp-thumbs-docx?n=${docN()}`); });
    $('#cbCmpBtn') && ($('#cbCmpBtn').onclick = async () => {
      if (!hasRefs()) return toast('Select competitor channels first', true);
      try {
        const r = await api(`/api/cb/projects/${p.id}/thumb-compare-prompt`, { method: 'POST', body: { n: docN() } });
        const box = $('#cbCmpBox'); box.value = r.prompt; const m = $('#cbCmpMsg'); if (m) m.textContent = `doc will hold ${r.nInDoc} of ${r.candidates} competitors`;
        try { await navigator.clipboard.writeText(r.prompt); toast('JSON prompt copied — paste it with your thumbnail + the Word doc'); }
        catch (e) { box.style.display = ''; box.select(); toast('Copy blocked — selected below', true); }
      } catch (e) { toast(e.message, true); }
    });
    const drop = $('#cbThumbDrop'), file = $('#cbThumbFiles');
    drop.onclick = () => file.click();
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
    drop.ondragleave = () => drop.classList.remove('over');
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); cbUploadThumbs([...e.dataTransfer.files]); };
    file.onchange = () => cbUploadThumbs([...file.files]);
    $$('[data-rmthumb]').forEach((b) => b.onclick = async () => { await api(`/api/cb/projects/${p.id}/thumb/${b.dataset.rmthumb}`, { method: 'DELETE' }); await cbOpen(p.id); render(); });
  }
}
function cbStale(kind) { const a = (CB.cur.analyses || {})[kind]; if (a) a.stale = true; }
async function cbUploadScripts(files) {
  const p = CB.cur;
  for (const f of files) {
    try { await fetch(`/api/cb/projects/${p.id}/script-file?name=${encodeURIComponent(f.name)}`, { method: 'POST', body: f }).then(async (r) => { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'upload failed'); }); }
    catch (e) { toast(e.message, true); }
  }
  await cbOpen(p.id); render();
}
async function cbUploadThumbs(files) {
  const p = CB.cur;
  const imgs = files.filter((f) => /image\/(png|jpe?g|webp)/.test(f.type) || /\.(png|jpe?g|webp)$/i.test(f.name));
  for (const f of imgs.slice(0, 10 - (p.thumbs || []).length)) {
    try { const r = await fetch(`/api/cb/projects/${p.id}/thumb?name=${encodeURIComponent(f.name)}`, { method: 'POST', body: f }); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'upload failed'); }
    catch (e) { toast(e.message, true); }
  }
  await cbOpen(p.id); render();
}

// ---------------------------------------------------------------- AI bridge
function cbBridgeCard(kind, rep) {
  const key = CB_AIKEY[kind];
  const A = aiName(key);
  const label = { title: 'titles', script: 'script', thumbnail: 'thumbnails' }[kind];
  return `<div class="card"><h3><span class="d"></span>Analyse with your AI</h3>
    <p class="sub">The tool builds a prompt from your ${label} and the competitor data, you run it in your own AI account, then paste the answer back. Editorial scores out of 10 — no CTR or virality prediction.</p>
    ${aiBar(key)}
    ${kind === 'thumbnail' ? `<div class="advice">After copying, <b>attach your thumbnail image(s)</b> in ${esc(A)} so it can see them. Without the images it can only judge text, not the visuals.</div>` : ''}
    <div class="va-steps mt">
      <div><b>1 · Copy the prompt</b><div class="dim">Has your ${label}, niche and the competitor evidence, plus the exact answer format.</div>
        <div class="row mt"><button class="btn sm primary" id="cbCopy">Copy prompt</button><button class="btn sm" id="cbShow">Show</button><span class="dim" id="cbSize"></span></div>
        <textarea id="cbPrompt" rows="7" class="full mt" readonly style="display:none"></textarea></div>
      <div><b>2 · Run it in ${esc(A)}</b><div class="dim">Open ${esc(A)}, pick its strongest model, ${kind === 'thumbnail' ? 'attach the thumbnail(s), ' : ''}paste the prompt, send. Wait for the whole answer.</div></div>
      <div><b>3 · Paste ${esc(A)}'s answer</b><div class="dim">Copy the whole reply (or just its JSON).</div>
        <input id="cbModel" class="full mt" placeholder="Model you used (optional)">
        <textarea id="cbAnswer" rows="6" class="full mt" placeholder="Paste here…"></textarea>
        <div class="row mt"><button class="btn sm primary" id="cbImport">Build the report</button>${rep ? '<button class="btn sm danger" id="cbClear">Remove analysis</button>' : ''}</div>
        <div id="cbImpMsg"></div></div></div></div>`;
}
function cbBindBridge(kind) {
  const p = CB.cur, key = CB_AIKEY[kind];
  bindAiBar(() => render());
  const getPrompt = async () => {
    await cbSave(true);
    const r = await api(`/api/cb/projects/${p.id}/prompt`, { method: 'POST', body: { kind, ai: aiName(key) } });
    $('#cbPrompt').value = r.prompt;
    const sz = $('#cbSize');
    if (sz) { const k = Math.round(r.chars / 1000), tok = r.approxTokens; const big = tok > 110000, warn = tok > 60000;
      sz.innerHTML = `~${k.toLocaleString()}k chars · ~${tok.toLocaleString()} tokens ${big ? '<span class="no">— too long for most chats; lower competitor depth or use a long-context model</span>' : warn ? '<span class="dim" style="color:var(--amber)">— large; use GPT-4o / Claude (long context)</span>' : '<span class="yes">— fits a normal chat</span>'}`; }
    return r.prompt;
  };
  $('#cbCopy').onclick = async () => {
    try { const t = await getPrompt(); await navigator.clipboard.writeText(t); toast(`Prompt copied (${t.length.toLocaleString()} characters)`); }
    catch (e) { if (String(e.message || '').includes('competitor') || String(e.message || '').includes('first')) return toast(e.message, true); const b = $('#cbPrompt'); if (b.value) { b.style.display = ''; b.select(); toast('Copy blocked — prompt selected below, press Ctrl+C', true); } else toast(e.message, true); }
  };
  $('#cbShow').onclick = async () => { try { await getPrompt(); const b = $('#cbPrompt'); b.style.display = b.style.display === 'none' ? '' : 'none'; } catch (e) { toast(e.message, true); } };
  $('#cbImport').onclick = async () => {
    try {
      await cbSave(true);
      const rep = await api(`/api/cb/projects/${p.id}/import`, { method: 'POST', body: { kind, text: $('#cbAnswer').value, ai: aiName(key), model: $('#cbModel').value } });
      p.analyses = p.analyses || {}; p.analyses[kind] = rep;
      toast(`Report built — overall ${rep.overall ?? '—'}/10`); render();
    } catch (e) { $('#cbImpMsg').innerHTML = `<div class="advice" style="border-color:var(--red)">${esc(e.message)}</div>`; }
  };
  $('#cbClear') && ($('#cbClear').onclick = async () => { await api(`/api/cb/projects/${p.id}/clear`, { method: 'POST', body: { kind } }); delete p.analyses[kind]; render(); });
}

// ---------------------------------------------------------------- batched (full-coverage) script bridge
function cbBatchBridge(p) {
  const key = 'cbs', A = aiName(key);
  const sb = p.scriptBatch, scope = p.scriptScope || 'all';
  const total = sb && sb.batches ? sb.batches.length : 0;
  const done = sb && sb.results ? Object.keys(sb.results).length : 0;
  const list = total ? sb.batches.map((b, i) => {
    const isDone = sb.results && sb.results[String(i)];
    return `<div class="card" style="margin:0 0 8px;padding:12px">
      <div class="row sp"><b>Batch ${i + 1} / ${total} <span class="dim">· ${b.length} competitor script(s)</span></b>${isDone ? '<span class="st ok">imported ✓</span>' : '<span class="st warn" style="color:var(--amber)">pending</span>'}</div>
      <div class="row mt"><button class="btn sm primary" data-bprompt="${i}">Copy prompt</button><span class="dim" data-bsize="${i}"></span></div>
      <textarea rows="4" class="full mt" data-banswer="${i}" placeholder="Paste ${esc(A)}'s answer for batch ${i + 1}…"></textarea>
      <button class="btn sm mt" data-bimport="${i}">Import batch ${i + 1}</button></div>`;
  }).join('') : '';
  return `<div class="card"><h3><span class="d"></span>Full-coverage comparison (batched)</h3>
    <p class="sub">Your script is compared against EVERY selected competitor script, split into batches that each fit one AI prompt. Run each batch in ${esc(A)}, paste its answer, and the combined verdict below covers them all — just like the title analyzer covers every title.</p>
    ${aiBar(key)}
    <div class="row mt"><button class="btn primary" id="cbPlan">${total ? 'Re-plan' : 'Plan'} batches (${scope === 'all' ? 'all' : 'top ' + scope})</button>${total ? '<button class="btn sm danger" id="cbBatchReset">Reset</button>' : ''}</div>
    ${total ? `<div class="advice mt">${done} of ${total} batch(es) imported${sb.candidateCount ? ` · ${sb.candidateCount} competitor script(s) have transcripts` : ''}. The combined verdict below updates as you import each batch — you don't have to finish all at once.</div>` : '<div class="dim mt">Click “Plan batches” to split the competitor scripts. Fewer, bigger batches with Claude/Gemini (long context); more, smaller batches with ChatGPT.</div>'}
    <div class="mt">${list}</div></div>`;
}
function cbBindBatchBridge(p) {
  const key = 'cbs';
  bindAiBar(() => render());
  $('#cbPlan').onclick = async () => {
    await cbSave(true);
    try { const r = await api(`/api/cb/projects/${p.id}/script-batches`, { method: 'POST', body: { scope: p.scriptScope || 'all' } }); await cbOpen(p.id); toast(`Planned ${r.total} batch(es) covering ${r.comparedTarget} competitor script(s)`); render(); }
    catch (e) { toast(e.message, true); }
  };
  $('#cbBatchReset') && ($('#cbBatchReset').onclick = async () => { if (!confirm('Reset all batches and the combined script verdict?')) return; await api(`/api/cb/projects/${p.id}/script-batch-reset`, { method: 'POST' }); await cbOpen(p.id); render(); });
  $$('[data-bprompt]').forEach((b) => b.onclick = async () => {
    const i = +b.dataset.bprompt;
    try { const r = await api(`/api/cb/projects/${p.id}/script-batch-prompt`, { method: 'POST', body: { index: i } }); await navigator.clipboard.writeText(r.prompt);
      const sz = $(`[data-bsize="${i}"]`); if (sz) { const big = r.approxTokens > 130000; sz.innerHTML = `~${Math.round(r.chars / 1000)}k chars · ~${r.approxTokens.toLocaleString()} tokens ${big ? '<span class="no">— use Claude/Gemini or re-plan smaller</span>' : '<span class="yes">✓</span>'}`; }
      toast(`Batch ${i + 1} prompt copied`); }
    catch (e) { toast(e.message, true); }
  });
  $$('[data-bimport]').forEach((b) => b.onclick = async () => {
    const i = +b.dataset.bimport, ta = $(`[data-banswer="${i}"]`);
    try { const r = await api(`/api/cb/projects/${p.id}/script-batch-import`, { method: 'POST', body: { index: i, text: ta.value, ai: aiName(key) } }); await cbOpen(p.id); toast(`Batch ${i + 1} imported — ${r.done}/${r.total} done · ${r.compared} script(s) covered`); render(); }
    catch (e) { toast(e.message, true); }
  });
}

// ---------------------------------------------------------------- ledger: instant whole-niche comparison (no AI)
async function cbLoadLedger(p) {
  const el = $('#cbLedger'); if (!el) return;
  const hasScript = (p.script || '').trim() || (p.scripts || []).length;
  const hasRefs = ((p.refs || {}).keys || []).length;
  if (!hasScript || !hasRefs) {
    el.innerHTML = `<div class="card"><h3><span class="d"></span>Niche comparison <span class="dim">(instant, no AI)</span></h3><div class="dim">${!hasRefs ? 'Select your competitor channels' : 'Add your script'} to see how it measures up against the whole niche — instantly, no AI needed.</div></div>`;
    return;
  }
  el.innerHTML = `<div class="card"><h3><span class="d"></span>Niche comparison <span class="dim">(instant, no AI)</span></h3><div class="dim">Measuring every competitor script…</div></div>`;
  let r;
  try { r = await api(`/api/cb/projects/${p.id}/ledger`, { method: 'POST' }); }
  catch (e) { el.innerHTML = `<div class="card"><h3><span class="d"></span>Niche comparison</h3><div class="advice" style="border-left-color:var(--amber)">${esc(e.message)}</div></div>`; return; }
  const fmt = (v) => v == null ? '—' : (typeof v === 'number' ? (Number.isInteger(v) ? v.toLocaleString() : v) : v);
  const rows = r.compare.map((c) => `<tr><td>${esc(c.label)}</td><td class="n">${fmt(c.you)}</td><td class="n dim">${fmt(c.nicheMedian)}</td><td class="n dim">${fmt(c.topAvg)}</td><td class="dim">${esc(c.note || '')}</td></tr>`).join('');
  el.innerHTML = `<div class="card"><h3><span class="d"></span>Niche comparison <span class="dim">(instant, no AI)</span></h3>
    <p class="sub">Your script measured against <b>${r.ledger.count.toLocaleString()}</b> competitor script(s) — the whole niche, whatever the count. Top-performers column = the top ${r.ledger.topPerformerCount} by views.</p>
    <div class="tbl-wrap" style="max-height:none"><table><tr><th>Metric</th><th>You</th><th>Niche median</th><th>Top performers</th><th>Read</th></tr>${rows}</table></div>
    <div class="advice mt">These are objective measurements, not an editorial verdict. For the craft verdict (hook, structure, climax, originality) grounded in these same whole-niche numbers, copy the prompt and run it in your AI — one paste covers all ${r.ledger.count.toLocaleString()}.</div></div>`;
}

// ---------------------------------------------------------------- thumbnail ledger: visual fingerprints of all competitors
async function cbLoadThumbLedger(p) {
  const el = $('#cbThumbLedger'); if (!el) return;
  const hasRefs = ((p.refs || {}).keys || []).length;
  if (!hasRefs) { el.innerHTML = `<div class="card"><h3><span class="d"></span>Competitor thumbnail ledger</h3><div class="dim">Select your competitor channels to measure their thumbnails.</div></div>`; return; }
  let r;
  try { r = await api(`/api/cb/projects/${p.id}/thumb-ledger`); } catch (e) { el.innerHTML = `<div class="card"><h3><span class="d"></span>Thumbnail ledger</h3><div class="advice" style="border-left-color:var(--amber)">${esc(e.message)}</div></div>`; return; }
  if (r.status === 'building') {
    const pct = r.total ? Math.round(r.done / r.total * 100) : 0;
    el.innerHTML = `<div class="card"><h3><span class="d"></span>Building thumbnail ledger…</h3>
      <div class="dim mb">Measuring competitor thumbnails: ${r.done} / ${r.total}</div>
      <div class="bar"><i style="width:${pct}%;background:var(--mint)"></i></div></div>`;
    setTimeout(() => { if ($('#cbThumbLedger')) cbLoadThumbLedger(p); }, 1500);
    return;
  }
  if (r.status === 'none' || r.status === 'error') {
    el.innerHTML = `<div class="card"><h3><span class="d"></span>Competitor thumbnail ledger</h3>
      <p class="sub">Turn every competitor thumbnail into a visual fingerprint (brightness, contrast, colour, busyness, on-thumb text) so one paste compares your thumbnail against the whole niche — any count.</p>
      ${r.status === 'error' ? `<div class="advice" style="border-left-color:var(--amber)">${esc(r.error || 'Build failed')}</div>` : ''}
      <button class="btn primary" id="cbThumbBuild">↻ Build visual ledger</button>
      <div class="dim mt">Runs on your machine — downloads and measures the thumbnails once (cached). Bigger niches take longer.</div></div>`;
    $('#cbThumbBuild').onclick = async () => { try { const b = await api(`/api/cb/projects/${p.id}/thumb-ledger-build`, { method: 'POST' }); toast(`Measuring ${b.total} competitor thumbnail(s)…`); cbLoadThumbLedger(p); } catch (e) { toast(e.message, true); } };
    return;
  }
  // ready
  const led = r.ledger;
  const fmt = (v) => v == null ? '—' : v;
  const rows = (r.compare || []).map((c) => `<tr><td>${esc(c.label)}</td><td class="n">${fmt(c.you)}</td><td class="n dim">${fmt(c.nicheMedian)}</td><td class="dim">${esc(c.note || '')}</td></tr>`).join('');
  el.innerHTML = `<div class="card"><h3><span class="d"></span>Competitor thumbnail ledger <span class="dim">(${led.count} measured)</span></h3>
    <p class="sub">Your thumbnail vs <b>${led.count}</b> competitor thumbnail(s)${led.candidates > led.count ? ` (top ${led.count} of ${led.candidates} by views)` : ''}. ${led.textUsageRate}% of rivals put text on the thumbnail.</p>
    ${r.own && r.own.length ? `<div class="tbl-wrap" style="max-height:none"><table><tr><th>Visual metric</th><th>You (${esc(r.own[0].id)})</th><th>Niche median</th><th>Read</th></tr>${rows}</table></div>` : '<div class="advice">Upload your thumbnail above to see the instant side-by-side.</div>'}
    ${led.commonWords && led.commonWords.length ? `<div class="lbl">Most common words on competitor thumbnails</div><div class="dim">${led.commonWords.slice(0, 18).map(esc).join(' · ')}</div>` : ''}
    <div class="row mt"><button class="btn sm" id="cbThumbRebuild">↻ Rebuild</button></div>
    <div class="advice mt">Objective measurements, not the verdict. For the craft verdict, copy the prompt below and attach your thumbnail image(s) in your AI — it compares your image against all ${led.count}.</div></div>`;
  $('#cbThumbRebuild').onclick = async () => { try { await api(`/api/cb/projects/${p.id}/thumb-ledger-build`, { method: 'POST' }); toast('Rebuilding…'); cbLoadThumbLedger(p); } catch (e) { toast(e.message, true); } };
}

// ---------------------------------------------------------------- report
function cbScoreRow(k, val) {
  return `<tr><td style="width:190px">${esc(CB_LABEL[k] || k)}</td><td style="width:140px">${scoreBar(val)}</td><td class="n" style="width:42px;color:${scoreCol(val)}">${sc10(val)}</td></tr>`;
}
function cbPolicyTable(rows) {
  const cls = { yes: 'bad', no: 'ok', unsure: 'warn' };
  return `<div class="tbl-wrap" style="max-height:none"><table><tr><th>Re-check condition</th><th>Applies?</th><th>Rejection type</th><th>Fix</th></tr>
    ${rows.map((r) => `<tr${r.applies === 'yes' ? ' style="background:rgba(255,143,143,.07)"' : ''}><td>${esc(r.condition)}</td>
      <td><span class="st ${cls[r.applies] || 'no'}">${r.applies === 'yes' ? '⚠ yes' : r.applies === 'unsure' ? 'unsure' : 'no'}</span>${r.evidence ? `<div class="dim">${esc(r.evidence)}</div>` : ''}</td>
      <td class="dim">${esc(r.type)}</td><td class="dim">${esc(r.fix)}</td></tr>`).join('')}</table></div>`;
}
function cbList(title, arr, cls) { return (arr && arr.length) ? `<div class="lbl">${esc(title)}</div>${arr.map((x) => `<div class="${cls || 'dim'}">${cls === 'yes' ? '+ ' : cls === 'no' ? '– ' : '• '}${esc(x)}</div>`).join('')}` : ''; }

function cbRenderReport(kind, rep) {
  const el = $('#cbReport'); if (!el) return;
  const stale = rep.stale ? '<span class="st bad" style="color:var(--amber)">stale — inputs changed, re-run</span>' : '';
  const head = `<div class="card"><h3><span class="d"></span>Result ${stale}</h3>
    <div class="row sp"><div><div style="font:800 46px Urbanist;color:${scoreCol(rep.overall)}">${sc10(rep.overall)}<span style="font-size:20px;color:var(--dim)"> / 10</span></div>
      <div class="dim">${esc(rep.verdictBand || '')}</div></div>
      <div class="dim" style="text-align:right">from ${esc(rep.ai || 'AI')}${rep.model ? ' · ' + esc(rep.model) : ''}<br>${rep.policyFlags ? `<span class="no">⚠ ${rep.policyFlags} policy flag(s)</span>` : '<span class="yes">no policy flags</span>'}</div></div>
    ${(rep.warnings || []).map((w) => `<div class="advice" style="border-left-color:var(--amber)">${esc(w)}</div>`).join('')}
    ${rep.batched && rep.coverage ? `<div class="advice" style="border-left-color:var(--mint)"><b>Full-coverage verdict</b> — merged across <b>${rep.coverage.batchesDone}/${rep.coverage.batchesTotal}</b> batch(es), comparing your script against <b>${rep.coverage.comparedScripts}</b> competitor script(s). Import the remaining batches to widen coverage.</div>` : ''}
    <div class="advice">Editorial assessment from your competitor data — not a prediction of views, CTR or retention.</div></div>`;

  let mid = '';
  if (kind === 'thumbnail') {
    const byId = Object.fromEntries((CB.cur.thumbs || []).map((t) => [t.id, t]));
    mid = `<div class="card"><h3><span class="d"></span>Per-thumbnail ranking</h3>
      ${(rep.ranking || []).length ? `<div class="dim mb">Ranked strongest → weakest: ${rep.ranking.map((id) => esc(id)).join(' › ')}</div>` : ''}
      ${(rep.perThumbnail || []).map((t) => `<div class="card" style="margin:0 0 10px;padding:12px"><div class="row sp">
        <div class="row">${byId[t.id] ? `<img src="/api/cb/projects/${CB.cur.id}/thumb/${t.id}" style="width:120px;aspect-ratio:16/9;object-fit:cover;border-radius:6px">` : ''}
          <div><b>${esc(t.id)}${rep.best && rep.best.id === t.id ? ' <span class="st ok">best pick</span>' : ''}</b><div class="dim">${esc(t.verdict || '')}</div></div></div>
        <div style="font:800 24px Urbanist;color:${scoreCol(t.score)}">${sc10(t.score)}<span style="font-size:13px;color:var(--dim)">/10</span></div></div>
        ${Object.keys(t.scores || {}).length ? `<table class="full mt"><tbody>${Object.entries(t.scores).map(([k, v]) => cbScoreRow(k, v)).join('')}</tbody></table>` : ''}
        ${cbList('Strengths', t.strengths, 'yes')}${cbList('Weaknesses', t.weaknesses, 'no')}</div>`).join('') || '<div class="empty">No per-thumbnail scores returned.</div>'}
      ${rep.best ? `<div class="advice">Best: <b>${esc(rep.best.id || '')}</b> — ${esc(rep.best.why || '')}${(rep.best.improvements || []).length ? '<div class="lbl">Improve before approval</div>' + rep.best.improvements.map((x) => `<div>• ${esc(x)}</div>`).join('') : ''}</div>` : ''}
      ${(rep.textIdeas || []).length ? `<div class="lbl">Thumbnail text ideas</div>${rep.textIdeas.map((t) => `<div>• <b>${esc(t.text)}</b> <span class="dim">${esc(t.why || '')}</span></div>`).join('')}` : ''}
      ${rep.improvementPrompt ? `<div class="lbl">Prompt to regenerate / edit the winner</div><div class="advice">${esc(rep.improvementPrompt)}</div>` : ''}</div>`;
  } else {
    mid = `<div class="card"><h3><span class="d"></span>Scores</h3>
      <table class="full"><tbody>${CB_RUBRIC[kind].map((k) => cbScoreRow(k, (rep.scores || {})[k])).join('')}</tbody></table></div>`;
  }

  let extra = '';
  if (kind === 'title') {
    extra = `<div class="card"><h3><span class="d"></span>Comparison & recommendations</h3>
      ${cbList('Strengths', rep.strengths, 'yes')}${cbList('Weaknesses', rep.weaknesses, 'no')}
      ${cbList('Vs competitor titles', rep.competitorComparison)}${cbList('Current trends', rep.trends)}${cbList('Title template improvements', rep.templateImprovements)}
      ${(rep.alternatives || []).length ? `<div class="lbl">Five optimized alternatives</div>${rep.alternatives.map((a, i) => `<div style="margin-bottom:6px"><b>${i + 1}. ${esc(a.title)}</b>${a.why ? `<div class="dim">${esc(a.why)}</div>` : ''}</div>`).join('')}` : ''}
      ${rep.bestTitle && rep.bestTitle.title ? `<div class="advice"><b>Best recommended title:</b> ${esc(rep.bestTitle.title)}<div class="dim mt">${esc(rep.bestTitle.why || '')}</div></div>` : ''}</div>`;
  } else if (kind === 'script') {
    extra = `<div class="card"><h3><span class="d"></span>Comparison & action plan</h3>
      ${rep.finalVerdict ? `<div class="advice"><b>Final verdict:</b> ${esc(rep.finalVerdict)}</div>` : ''}
      ${cbList('Strengths', rep.strengths, 'yes')}${cbList('Weaknesses', rep.weaknesses, 'no')}
      ${cbList('Where competitors do better', rep.competitorBetter)}${cbList('Where your script is stronger', rep.scriptBetter, 'yes')}
      ${(rep.sections || []).length ? `<div class="lbl">Section-by-section</div><div class="tbl-wrap"><table><tr><th>Section</th><th>Score</th><th>Issue & recommended rewrite</th></tr>
        ${rep.sections.map((s) => `<tr><td>${esc(s.section)}</td><td class="n" style="color:${scoreCol(s.score)}">${sc10(s.score)}</td><td>${esc(s.issue)}${s.rewrite ? `<div class="dim mt">↳ ${esc(s.rewrite)}</div>` : ''}</td></tr>`).join('')}</table></div>` : ''}
      ${(rep.retentionRisks || []).length ? `<div class="lbl">Retention risks</div>${rep.retentionRisks.map((r) => `<div class="no">– ${esc(r.where)}: ${esc(r.why)}</div>`).join('')}` : ''}
      ${cbList('Script template improvements', rep.templateImprovements)}
      ${(rep.actionPlan || []).length ? `<div class="lbl">Prioritised action plan</div>${rep.actionPlan.map((x, i) => `<div>${i + 1}. ${esc(x)}</div>`).join('')}` : ''}</div>`;
  } else {
    extra = `<div class="card"><h3><span class="d"></span>Trends & competitor patterns</h3>
      ${cbList('Vs competitor thumbnails', rep.competitorComparison)}${cbList('Current trends', rep.trends)}${cbList('Thumbnail template improvements', rep.templateImprovements)}</div>`;
  }

  const policy = `<div class="card"><h3><span class="d"></span>Policy re-check — YouTube monetization</h3>
    <p class="sub">Each condition from the brief, re-checked against your content. A flag is a warning to review — not a YouTube decision.</p>${cbPolicyTable(rep.policyRecheck || [])}</div>`;
  const exp = `<div class="card"><h3><span class="d"></span>Export</h3><div class="exp"><button class="btn primary" data-cbexp="json">JSON</button><button class="btn" data-cbexp="md">Markdown</button></div></div>`;
  el.innerHTML = head + mid + extra + policy + exp;
  $$('[data-cbexp]').forEach((b) => b.onclick = () => download(`/api/cb/projects/${CB.cur.id}/export?kind=${kind}&fmt=${b.dataset.cbexp}`, null, `${kind}.${b.dataset.cbexp}`));
}

/* ---------------------------------------------------------------- Thumbnail Text section (AI reads real images; no local OCR) */
function cbDownload(url) { const a = document.createElement('a'); a.href = url; a.download = ''; document.body.appendChild(a); a.click(); a.remove(); }

async function pageCBThumbText() {
  const body = $('#pageBody');
  if (!S.channels.length) { try { await loadChannels(); } catch (e) {} }
  await cbLoadProjects();
  const v = cbV();
  if (v.pid && !CB.projects.some((p) => p.id === v.pid)) v.pid = null;
  if (!v.pid && CB.projects.length) v.pid = CB.projects[0].id;
  if (v.pid !== CB.loaded || (v.pid && !CB.cur)) await cbOpen(v.pid);
  if (!CB.cur) {
    body.innerHTML = `<div class="card"><h3><span class="d"></span>Start a comparison project</h3>
      <p class="sub">One project per video (shared with the other analyzers). Pick competitors once, then work on title / script / thumbnail / thumbnail text.</p>
      <div class="row"><input id="cbNew" placeholder="Project name" style="flex:1;min-width:240px"><button class="btn primary" id="cbNewBtn">Create project</button></div>
      ${CB.projects.length ? `<div class="lib mt">${CB.projects.map((p) => `<div class="lib-i" data-open="${p.id}"><div><div class="t">${esc(p.name || 'Untitled')}</div><div class="m">${p.refs} competitor channel(s)</div></div></div>`).join('')}</div>` : ''}</div>`;
    $('#cbNewBtn').onclick = cbCreate; $('#cbNew').onkeydown = (e) => { if (e.key === 'Enter') cbCreate(); };
    $$('[data-open]').forEach((el) => el.onclick = async () => { cbV().pid = el.dataset.open; await cbOpen(el.dataset.open); render(); });
    return;
  }
  const p = CB.cur, rep = (p.analyses || {}).thumbtext;
  const n = v.ttN || 12;
  body.innerHTML = `${cbProjectBar()}<div class="grid2">
    <div>${cbRefCard()}${cbTTUploadCard(p)}</div>
    <div>${cbTTWorkflow(p, n)}<div id="cbTTReport"></div></div></div>`;
  cbBindProjectBar('thumbnail'); cbBindRef('thumbnail'); cbBindTTUpload(p); cbBindTT(p);
  if (rep) cbRenderThumbText(rep);
}

function cbTTUploadCard(p) {
  const thumbs = p.thumbs || [];
  return `<div class="card"><h3><span class="d"></span>Your thumbnail</h3>
    <p class="sub">Upload the thumbnail you're working on — the AI reads it alongside the competitor images.</p>
    <label class="drop" id="ttDrop">Drop image(s) here or click<input type="file" id="ttFiles" accept="image/png,image/jpeg,image/webp" multiple hidden></label>
    <div class="ta-grid mt">${thumbs.map((t) => `<div class="ta-opt"><img src="/api/cb/projects/${p.id}/thumb/${t.id}?t=${Math.round(t.addedAt || 0)}" alt=""><div class="row sp"><span class="dim" style="font-size:11px">${esc(t.id)}</span><button class="btn sm danger" data-ttrm="${t.id}">✕</button></div></div>`).join('') || '<div class="empty">No thumbnail yet.</div>'}</div></div>`;
}
function cbBindTTUpload(p) {
  const drop = $('#ttDrop'), file = $('#ttFiles');
  drop.onclick = () => file.click();
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); cbUploadThumbs([...e.dataTransfer.files]); };
  file.onchange = () => cbUploadThumbs([...file.files]);
  $$('[data-ttrm]').forEach((b) => b.onclick = async () => { await api(`/api/cb/projects/${p.id}/thumb/${b.dataset.ttrm}`, { method: 'DELETE' }); await cbOpen(p.id); render(); });
}

function cbTTWorkflow(p, n) {
  const key = 'cbn', A = aiName(key);
  return `<div class="card"><h3><span class="d"></span>Best thumbnail text — your AI reads the real images</h3>
    <p class="sub">The local OCR is unreliable, so we let your AI read the actual thumbnails. It studies the top competitor images + yours and recommends the words, CAPS, colour, placement and size that high performers use. Whole-niche colour patterns come from the visual ledger (all competitors).</p>
    ${aiBar(key)}
    <div class="va-steps mt">
      <div><b>1 · Download the top competitor thumbnails</b><div class="dim">Highest-view thumbnails, as image files to attach. (AIs accept only a handful of images, so this is the top set — niche-wide colour/text patterns still come from the ledger.)</div>
        <div class="row mt"><span class="dim">How many</span><select id="ttN">${[6, 8, 10, 12, 15, 20].map((x) => `<option ${x === n ? 'selected' : ''}>${x}</option>`).join('')}</select><button class="btn sm primary" id="ttZip">⤓ Download top <span id="ttNlbl">${n}</span></button></div></div>
      <div><b>2 · Get the text recommendation</b><div class="dim">Copy this prompt, open ${esc(A)}, attach YOUR thumbnail + the downloaded competitor images, paste, send.</div>
        <div class="row mt"><button class="btn sm primary" id="ttPrompt">Copy text prompt</button><button class="btn sm" id="ttShow">Show</button><span class="dim" id="ttSize"></span></div>
        <textarea id="ttPromptBox" rows="6" class="full mt" readonly style="display:none"></textarea>
        <div class="lbl">Paste the answer</div><textarea id="ttAnswer" rows="5" class="full" placeholder="Paste the AI's reply…"></textarea>
        <button class="btn sm primary mt" id="ttImport">Show recommendation</button><div id="ttMsg"></div></div>
      <div><b>3 · Find the exact font (optional, Gemini)</b><div class="dim">To copy a specific look: attach the thumbnail whose font you like and run this in Gemini. It names the font (or closest free fonts) + colour + placement.</div>
        <div class="row mt"><button class="btn sm" id="ttFont">Copy font-finder prompt</button></div>
        <textarea id="ttFontBox" rows="5" class="full mt" readonly style="display:none"></textarea></div>
    </div></div>`;
}
function cbBindTT(p) {
  const key = 'cbn';
  bindAiBar(() => render());
  $('#ttN').onchange = (e) => { cbV().ttN = +e.target.value; $('#ttNlbl').textContent = e.target.value; };
  $('#ttZip').onclick = () => { const nn = cbV().ttN || 12; if (!((p.refs || {}).keys || []).length) return toast('Select competitor channels first', true); toast('Preparing competitor thumbnails…'); cbDownload(`/api/cb/projects/${p.id}/comp-thumbs-zip?n=${nn}`); };
  const getTT = async () => { const r = await api(`/api/cb/projects/${p.id}/thumb-text-prompt`, { method: 'POST', body: { n: cbV().ttN || 12 } }); $('#ttPromptBox').value = r.prompt; const s = $('#ttSize'); if (s) s.textContent = `attach ${r.attach} competitor image(s) + yours · ~${r.approxTokens.toLocaleString()} tokens`; return r.prompt; };
  $('#ttPrompt').onclick = async () => { try { const t = await getTT(); await navigator.clipboard.writeText(t); toast('Text prompt copied — attach the images in your AI'); } catch (e) { const b = $('#ttPromptBox'); if (b.value) { b.style.display = ''; b.select(); toast('Copy blocked — selected below', true); } else toast(e.message, true); } };
  $('#ttShow').onclick = async () => { try { await getTT(); const b = $('#ttPromptBox'); b.style.display = b.style.display === 'none' ? '' : 'none'; } catch (e) { toast(e.message, true); } };
  $('#ttImport').onclick = async () => { try { const rep = await api(`/api/cb/projects/${p.id}/thumb-text-import`, { method: 'POST', body: { text: $('#ttAnswer').value, ai: aiName(key) } }); p.analyses = p.analyses || {}; p.analyses.thumbtext = rep; toast('Recommendation ready'); render(); } catch (e) { $('#ttMsg').innerHTML = `<div class="advice" style="border-color:var(--red)">${esc(e.message)}</div>`; } };
  $('#ttFont').onclick = async () => { try { const rec = (p.analyses && p.analyses.thumbtext && p.analyses.thumbtext.data && (p.analyses.thumbtext.data.recommendedText || [])[0]) || null; const r = await api(`/api/cb/projects/${p.id}/font-finder-prompt`, { method: 'POST', body: { recommendedText: rec ? rec.text : '' } }); $('#ttFontBox').value = r.prompt; $('#ttFontBox').style.display = ''; await navigator.clipboard.writeText(r.prompt).then(() => toast('Font-finder prompt copied')).catch(() => toast('Shown below — copy it', true)); } catch (e) { toast(e.message, true); } };
}
function cbRenderThumbText(rep) {
  const el = $('#cbTTReport'); if (!el) return;
  if (!rep.parsed) { el.innerHTML = `<div class="card"><h3><span class="d"></span>Recommendation</h3><div class="dim mb">From ${esc(rep.ai || 'AI')}</div><pre style="white-space:pre-wrap;font:13px/1.5 Roboto">${esc(rep.raw || '')}</pre></div>`; return; }
  const d = rep.data || {};
  const st = d.style || {};
  const colors = (st.colors || []).map((c) => `<span class="chip">${esc(c.role || '')}: ${esc(c.name || '')} <code>${esc(c.hex || '')}</code></span>`).join(' ');
  el.innerHTML = `<div class="card"><h3><span class="d"></span>Recommended text</h3>
    <div class="dim mb">From ${esc(rep.ai || 'AI')} — reading the real competitor thumbnails</div>
    ${(d.recommendedText || []).map((t, i) => `<div class="card" style="margin:0 0 8px;padding:12px"><b style="font:800 18px Urbanist">${i + 1}. ${esc(t.text || '')}</b>${t.why ? `<div class="dim mt">${esc(t.why)}</div>` : ''}</div>`).join('') || '<div class="empty">No text returned.</div>'}
    <div class="lbl">Style</div>
    <div class="row" style="flex-wrap:wrap;gap:6px">${st.case ? `<span class="chip">Case: ${esc(st.case)}</span>` : ''}${st.weight ? `<span class="chip">Weight: ${esc(st.weight)}</span>` : ''}${st.placement ? `<span class="chip">Placement: ${esc(st.placement)}</span>` : ''}${st.size ? `<span class="chip">Size: ${esc(st.size)}</span>` : ''}${st.lines ? `<span class="chip">${esc(st.lines)} line(s)</span>` : ''}${st.outline ? '<span class="chip">Outline</span>' : ''}</div>
    ${colors ? `<div class="lbl">Colours</div><div class="row" style="flex-wrap:wrap;gap:6px">${colors}</div>` : ''}
    ${(d.patternsAcrossCompetitors || []).length ? `<div class="lbl">What top thumbnails do</div>${d.patternsAcrossCompetitors.map((x) => `<div class="dim">• ${esc(x)}</div>`).join('')}` : ''}
    ${(d.avoid || []).length ? `<div class="lbl">Avoid</div>${d.avoid.map((x) => `<div class="no">– ${esc(x)}</div>`).join('')}` : ''}
    ${d.fontGuidance ? `<div class="advice mt"><b>Font:</b> ${esc(d.fontGuidance)}<div class="dim mt">For the exact font of a look you like, use the Gemini font-finder prompt (step 3).</div></div>` : ''}</div>`;
}
