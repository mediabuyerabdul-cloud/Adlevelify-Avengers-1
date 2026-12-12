/* Adlevelify Avenger 1 — Phase 2 · Video Analyzer page */
const VA = { projects: [], cur: null, sys: null, report: null, reports: [], saveT: null, loadedPid: null, sysAt: 0, gemini: null };
const VA_TABS = [['summary', 'Summary'], ['bench', 'Benchmark & potential'], ['timeline', 'All findings'], ['visuals', 'Visuals'], ['audio', 'Audio & voice'], ['script', 'Script vs narration'],
  ['text', 'On-screen text'], ['sources', 'Stock & reuse'], ['ai', 'AI checks'], ['gemini', 'Outside AI'], ['hook', 'Hook & pacing'], ['policy', 'Policy review'], ['checklist', 'Checklist'], ['export', 'Export']];
const MOD_LABEL = { visuals: 'Visuals', audio: 'Audio', voice: 'Voiceover', script: 'Script', text: 'On-screen text', sources: 'Sources', ai: 'AI check', hook: 'Hook', pacing: 'Pacing', gemini: 'Outside AI' };
const ST_CLASS = { 'YouTube-Confirmed Violation': 'pv', 'Potential Violation': 'pv', 'Needs Human Review': 'hr', 'No Issue Detected': 'ok', 'Not Assessed': 'na' };
const fmtTs = (t) => { t = Math.max(0, +t || 0); const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = (t % 60).toFixed(1).padStart(4, '0'); return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`; };
const span = (f) => fmtTs(f.start) + (f.end && f.end - f.start > 0.5 ? '–' + fmtTs(f.end) : '');
const vaV = () => view('video');
const frameUrl = (p) => `/api/va/projects/${VA.cur.id}/file?p=${encodeURIComponent(p)}`;

async function vaLoadSys(force) {
  if (!force && VA.sys && Date.now() - VA.sysAt < 20000) return VA.sys;
  try { VA.sys = await api('/api/va/system'); VA.sysAt = Date.now(); } catch (e) { VA.sys = VA.sys || null; }
  return VA.sys;
}
async function vaLoadProjects() { VA.projects = await api('/api/va/projects'); }
async function vaOpen(pid) {
  if (!pid) { VA.cur = null; VA.report = null; VA.loadedPid = null; return; }
  const r = await api(`/api/va/projects/${pid}`);
  VA.cur = r.project; VA.loadedPid = pid;
  VA.reports = await api(`/api/va/projects/${pid}/reports`);
  try { VA.gemini = await api(`/api/va/projects/${pid}/gemini`); } catch (e) { VA.gemini = null; }
  const v = vaV();
  VA.report = null;
  if (VA.reports.length) {
    const ver = VA.reports.some((x) => x.version === v.ver) ? v.ver : VA.reports[0].version;
    try { VA.report = await api(`/api/va/projects/${pid}/report?version=${ver}`); } catch (e) { VA.report = null; }
  }
}
function vaSave(now) {
  clearTimeout(VA.saveT);
  const go = async () => {
    // keep the local copy (edits made while this save is in flight must not be overwritten)
    try { const r = await api('/api/va/projects', { method: 'POST', body: VA.cur }); VA.cur.updatedAt = r.updatedAt; $('#vaSaved') && ($('#vaSaved').textContent = 'Saved'); }
    catch (e) { toast(e.message, true); }
  };
  if ($('#vaSaved')) $('#vaSaved').textContent = 'Saving…';
  if (now) return go();
  VA.saveT = setTimeout(go, 700);
}
const getPath = (o, p) => p.split('.').reduce((a, k) => (a == null ? undefined : a[k]), o);
function setPath(o, p, val) { const ks = p.split('.'); let a = o; ks.slice(0, -1).forEach((k) => { a = (a[k] ??= {}); }); a[ks.at(-1)] = val; }
const tri = (v) => (v === true ? 'yes' : v === false ? 'no' : '');
const untri = (s) => (s === 'yes' ? true : s === 'no' ? false : null);

// ---------------------------------------------------------------- page
async function pageVideo() {
  const v = vaV();
  const body = $('#pageBody');
  await Promise.all([vaLoadProjects(), vaLoadSys()]);
  if (v.pid && !VA.projects.some((p) => p.id === v.pid)) v.pid = null;
  if (v.pid !== VA.loadedPid || (v.pid && !VA.cur)) await vaOpen(v.pid);
  if (!VA.cur) {
    body.innerHTML = `<div class="grid2"><div>${vaProjectsCard()}</div><div>${vaSystemCard()}<div class="card" id="jobsCard"></div></div></div>`;
    renderJobs(); vaBindProjects(); vaBindSystem();
    return;
  }
  const mode = v.mode === 'report' && VA.report ? 'report' : 'setup';
  body.innerHTML = `${vaHeader(mode)}<div id="vaBody"></div>`;
  vaBindHeader();
  if (mode === 'setup') vaSetup(); else vaReport();
}

function vaProjectsCard() {
  const items = VA.projects.map((p) => `<div class="lib-i" data-open="${p.id}"><div><div class="t">${esc(p.name || 'Untitled')}</div>
    <div class="m">${esc(p.title || 'no title yet')} · ${p.reports} report${p.reports === 1 ? '' : 's'}${p.last ? ` · <span class="${p.last.verdicts?.policy?.startsWith('Potential') ? 'no' : 'yes'}">${esc(p.last.verdicts?.production)} / ${esc(p.last.verdicts?.policy)}</span>` : ''}</div></div>
    <div class="r"><button class="btn sm danger" data-delp="${p.id}" title="Delete project">Delete</button></div></div>`).join('');
  return `<div class="card"><h3><span class="d"></span>Video projects</h3>
    <p class="sub">One project per video. Inputs, settings and every report version are saved on this PC.</p>
    <div class="row mb"><input id="vaNewName" placeholder="Project name, e.g. Ep 12 — Steam mills" style="flex:1;min-width:220px"><button class="btn primary" id="vaNew">New project</button></div>
    <div class="lib">${items || '<div class="empty">No projects yet — create one to analyse a finished video.</div>'}</div></div>`;
}
function vaBindProjects() {
  $('#vaNew') && ($('#vaNew').onclick = async () => {
    const p = await api('/api/va/projects', { method: 'POST', body: { name: $('#vaNewName').value.trim() || 'Untitled project' } });
    vaV().pid = p.id; vaV().mode = 'setup'; await vaOpen(p.id); pageVideo();
  });
  $$('[data-open]').forEach((el) => el.onclick = async (e) => {
    if (e.target.closest('[data-delp]')) return;
    vaV().pid = el.dataset.open; vaV().mode = 'report'; pageVideo();
  });
  $$('[data-delp]').forEach((b) => b.onclick = async () => {
    if (!confirm('Delete this project? Its reports move to data/history/projects.')) return;
    await api(`/api/va/projects/${b.dataset.delp}`, { method: 'DELETE' });
    if (vaV().pid === b.dataset.delp) vaV().pid = null;
    toast('Project deleted'); pageVideo();
  });
}

// Ollama lists a model pulled without a tag as "name:latest" — treat "moondream" and "moondream:latest" as the same
const vaModelKey = (m) => String(m || '').toLowerCase().replace(/:latest$/, '');
const vaHasModel = (list, m) => (list || []).some((x) => vaModelKey(x) === vaModelKey(m));
function vaSystemCard() {
  if (isLite()) return `<div class="card"><h3><span class="d"></span>Lite mode</h3><p>This version runs no AI models on your PC. Each analyzer gives you a prompt for your own
    <b>Gemini</b> (video) or <b>ChatGPT / Claude</b> (thumbnails, description, SEO); you paste the answer back and the tool builds the report and checks it.</p>
    <div class="dim">${VA.sys?.ffmpeg ? 'FFmpeg found — used only to read the video length.' : 'FFmpeg not needed — Gemini tells the tool the video length.'}</div></div>`;
  const s = VA.sys || {};
  const hw = s.hardware || {};
  const item = (ok, name, hint, opt) => `<div><b class="${ok ? 'yes' : opt ? 'dim' : 'no'}">${ok ? '✓' : opt ? '○' : '✗'} ${name}</b><div class="dim">${hint}</div></div>`;
  const gpu = (hw.gpus || []).map((g) => `${esc(g.name)} (${g.vramGB} GB)`).join(', ') || 'no NVIDIA GPU found (CPU mode)';
  const rec = (hw.options || []).map((o) => `<div class="row sp mt"><span>${esc(o.model)}${o.recommended ? ' <span class="st ok">best for this PC</span>' : ''} <span class="dim">— ${esc(o.note)}${o.fits ? '' : ' (may be slow on this PC)'}</span></span>
    ${vaHasModel(s.models, o.model) ? '<span class="st ok">installed</span>' : `<button class="btn sm" data-pull="${esc(o.model)}" ${s.ollama ? '' : 'disabled'}>Download</button>`}</div>`).join('');
  return `<div class="card"><h3><span class="d"></span>This PC</h3><div class="sys">
    ${item(s.ffmpeg, 'FFmpeg', 'required — picture & sound checks')}
    ${item(s.whisper, 'faster-whisper', s.whisper ? 'local speech-to-text' : 'pip install faster-whisper (or supply an SRT)', true)}
    ${item(s.tesseract, 'Text reader (OCR)', s.ocrEngine === 'rapidocr' ? 'RapidOCR — thumbnails, captions, on-screen text' : s.ocrEngine === 'tesseract' ? 'Tesseract (basic) — RapidOCR installs with start-windows' : 'installs with start-windows (RapidOCR)', true)}
    ${item(s.ollama, 'Ollama', s.ollama ? `${(s.visionModels || []).length} vision model(s): ${esc((s.visionModels || []).join(', ') || 'none yet')}` : 'install from ollama.com for AI checks', true)}
    <div><b>RAM ${hw.ramGB ?? '?'} GB · ${hw.cpuCores ?? '?'} cores</b><div class="dim">${gpu}</div></div></div>
    <div class="lbl">Local AI vision models (free)</div>${rec || '<div class="dim">Start Ollama to see options.</div>'}
    <p class="dim mt">Speech models download automatically on first use (once, needs internet): ${esc((s.whisperCached || []).join(', ') || 'none cached yet')}.</p></div>`;
}
function vaBindSystem() {
  $$('[data-pull]').forEach((b) => b.onclick = async () => {
    try { await api('/api/va/pull', { method: 'POST', body: { model: b.dataset.pull } }); toast('Downloading ' + b.dataset.pull + ' — see Jobs'); poll(); }
    catch (e) { toast(e.message, true); }
  });
}

function vaHeader(mode) {
  const p = VA.cur;
  const job = vaJob();
  const vers = VA.reports.map((r) => `<option value="${r.version}" ${VA.report?.versionId === r.version ? 'selected' : ''}>${r.version.replace(/(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)/, '$1-$2-$3 $4:$5')} · ${esc(r.verdicts?.production || '')}</option>`).join('');
  return `<div class="card"><div class="row sp"><div class="row"><button class="btn sm" id="vaBack">← Projects</button>
      <input id="vaName" value="${esc(p.name || '')}" style="font:800 18px Urbanist;min-width:260px"><span class="dim" id="vaSaved"></span></div>
    <div class="row"><div class="seg"><button data-mode="setup" class="${mode === 'setup' ? 'on' : ''}">Inputs & settings</button><button data-mode="report" class="${mode === 'report' ? 'on' : ''}" ${VA.report ? '' : 'disabled title="Run the analysis first"'}>Report</button></div>
    ${vers ? `<select id="vaVer" title="Report version">${vers}</select>` : ''}
    <button class="btn primary" id="vaRun" ${job ? 'disabled' : ''}>${isLite() ? (VA.report ? 'Re-analyse with AI' : 'Analyse with AI') : VA.report ? 'Re-check' : 'Run analysis'}</button></div></div>
    <div id="vaProg">${vaProgHtml(job)}</div></div>`;
}
function vaJob() { return (S.status?.jobs || []).find((j) => j.type === 'video_analyze' && j.projectId === VA.cur?.id && ['pending', 'running'].includes(j.status)); }
function vaProgHtml(job) {
  if (!job) {
    const last = (S.status?.jobs || []).find((j) => j.type === 'video_analyze' && j.projectId === VA.cur?.id);
    if (last && last.status === 'error') return `<div class="advice" style="border-color:var(--red)"><b>Analysis stopped:</b> ${esc((last.errors || []).join(' '))}</div>`;
    if (last && last.status === 'cancelled') return `<div class="dim mt">Last run was cancelled. ${esc((last.notes || []).join(' '))}</div>`;
    return '';
  }
  const p = job.va || {}, pr = job.progress?.analysis || {};
  return `<div class="mt"><div class="row sp"><span>${esc(p.label || pr.stage || 'Starting')}</span><span class="dim">${Math.round(p.pct || 0)}% · ${dur(p.elapsed || 0)} elapsed
    <button class="btn sm" data-cancel="${job.id}">Cancel</button></span></div><div class="bar"><i style="width:${p.pct || 0}%"></i></div></div>`;
}
let vaWasRunning = false;
let vaProxySig = '';
let vaStatsSig = '';
async function vaTick() {
  if (S.page !== 'video' || !VA.cur) return;
  const pj = (S.status?.jobs || []).find((j) => j.type === 'gemini_proxy' && j.projectId === VA.cur.id);
  const psig = pj ? `${pj.id}:${pj.status}:${pj.progress?.proxy?.done}` : '';
  if (psig !== vaProxySig) { vaProxySig = psig; if (vaV().mode === 'report' && vaV().tab === 'gemini' && $('#gmProxy') && !$('#gmAnswer')?.value) vaGemini(); }
  const sj = (S.status?.jobs || []).find((j) => j.type === 'stats_refresh' && j.projectId === VA.cur.id);
  const ssig = sj ? `${sj.id}:${sj.status}` : '';
  if (ssig !== vaStatsSig) { const was = vaStatsSig; vaStatsSig = ssig; if (was && vaV().mode === 'report' && vaV().tab === 'bench' && $('#bmRefresh')) vaBench(); }
  const job = vaJob();
  const el = $('#vaProg');
  if (el) { el.innerHTML = vaProgHtml(job); $$('[data-cancel]', el).forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }); poll(); }); }
  if ($('#vaRun')) $('#vaRun').disabled = !!job;
  if (vaWasRunning && !job) {
    const last = (S.status?.jobs || []).find((j) => j.type === 'video_analyze' && j.projectId === VA.cur.id);
    vaWasRunning = false;
    if (last?.status === 'done') { toast('Analysis finished'); vaV().mode = 'report'; vaV().ver = last.reportVersion; await vaOpen(VA.cur.id); pageVideo(); }
  }
  if (job) vaWasRunning = true;
}
function vaBindHeader() {
  $('#vaBack').onclick = () => { vaV().pid = null; VA.cur = null; VA.loadedPid = null; pageVideo(); };
  $('#vaName').oninput = (e) => { VA.cur.name = e.target.value; vaSave(); };
  $$('[data-mode]').forEach((b) => b.onclick = () => { vaV().mode = b.dataset.mode; pageVideo(); });
  $('#vaVer') && ($('#vaVer').onchange = async (e) => { vaV().ver = e.target.value; VA.report = await api(`/api/va/projects/${VA.cur.id}/report?version=${e.target.value}`); vaV().mode = 'report'; pageVideo(); });
  $('#vaRun').onclick = () => {
    if (!isLite()) return vaRun(false);
    vaV().mode = 'setup'; pageVideo().then(() => $('#vaLite')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  };
  $$('#vaProg [data-cancel]').forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }); poll(); });
  if (vaJob()) vaWasRunning = true;
}
async function vaRun(fresh) {
  await vaSave(true);
  if (!VA.cur.video?.path) return toast('Add the video first (path on this PC, or upload).', true);
  try { const r = await api(`/api/va/projects/${VA.cur.id}/run`, { method: 'POST', body: { fresh } }); toast(r.message || 'Analysis started'); vaWasRunning = true; await poll(); vaTick(); }
  catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- setup
function vaSetup() {
  const p = VA.cur;
  const s = VA.sys || {};
  const vi = p.video?.info;
  const chans = S.channels || [];
  const refs = p.refs || { mode: 'single', keys: [] };
  const single = refs.mode !== 'multi';
  const chanRows = chans.map((c) => `<label class="lib-i ${refs.keys?.includes(c.key) ? 'sel' : ''}" style="cursor:pointer"><input type="${single ? 'radio' : 'checkbox'}" name="vaRef" value="${esc(c.key)}" ${refs.keys?.includes(c.key) ? 'checked' : ''}>
    <div><div class="t">${esc(c.title || c.key)}</div><div class="m">${num(c.stats?.videos)} videos · ${num(c.stats?.withTranscript)} transcripts${c.folder ? " · 📁 " + esc(c.folder) : ""}</div></div></label>`).join('');
  const folders = [...new Set(chans.map((c) => c.folder).filter(Boolean))].sort();
  const folderChips = folders.length ? `<div class="row mb" style="flex-wrap:wrap;gap:6px"><span class="dim" style="align-self:center">Folders:</span>${folders.map((fd) => {
    const keys = chans.filter((c) => c.folder === fd).map((c) => c.key);
    const allSel = keys.length > 0 && keys.every((k) => refs.keys?.includes(k));
    return `<button class="fchip ${allSel ? 'on' : ''}" data-folder="${esc(fd)}" title="Select every channel in this folder">📁 ${esc(fd)}<small>${keys.length}</small></button>`;
  }).join('')}${refs.keys?.length ? '<button class="fchip" data-folder-clear>Clear</button>' : ''}</div>` : '';
  const sel = (f, opts, cur) => `<select data-f="${f}">${opts.map(([v, l]) => `<option value="${v}" ${String(cur ?? '') === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  const ctx = p.ctx || {};
  const dec = ctx.decisions || {};
  const set = p.settings || {};
  const folder = (k, label, hint) => `<div class="lbl">${label}</div><div class="row"><input class="full" style="flex:1" data-f="folders.${k}" data-check="folder" value="${esc(p.folders?.[k] || '')}" placeholder="${hint}"><button class="btn sm" data-chk="folders.${k}">Check</button></div><div class="dim" id="chk_folders_${k}"></div>`;
  $('#vaBody').innerHTML = `<div class="grid2"><div>
    <div class="card"><h3><span class="d"></span>1 · Finished video</h3>
      <p class="sub">${isLite() ? 'Paste the file’s path on this PC (nothing is copied or scanned — it’s only used to play the video beside the report). You attach the same file in Gemini yourself.' : '15–90 min, up to 5 GB. Paste the file\'s path on this PC (fastest — nothing is copied) or upload it.'}</p>
      <div class="row"><input id="vaPath" class="full" style="flex:1" value="${esc(p.video?.uploaded ? '' : p.video?.path || '')}" placeholder="e.g. D:\\Videos\\Episode 12 final.mp4"><button class="btn" id="vaPathChk">Use this file</button></div>
      <div class="row mt"><label class="btn sm">Upload instead<input type="file" id="vaUp" accept="video/*,.mkv,.mov" hidden></label><span class="dim" id="vaUpMsg"></span></div>
      <div id="vaVidInfo" class="mt">${vi ? vaVidInfo(p.video) : '<div class="dim">No video yet.</div>'}</div></div>
    <div class="card"><h3><span class="d"></span>2 · Title, script & package</h3>
      <div class="lbl">Title</div><input class="full" data-f="title" value="${esc(p.title || '')}" placeholder="The title you plan to use">
      <div class="lbl">Script (what the narration should say)</div><textarea rows="8" data-f="script" placeholder="Paste the final script…">${esc(p.script || '')}</textarea>
      <div class="row mt"><label class="btn sm">Load .txt / .docx<input type="file" id="vaScriptUp" accept=".txt,.md,.docx" hidden></label><span class="dim">${(p.script || '').split(/\s+/).filter(Boolean).length} words</span></div>
      <div class="lbl">Description</div><textarea rows="4" data-f="description">${esc(p.description || '')}</textarea>
      <div class="lbl">Tags (comma separated)</div><input class="full" data-f="tags" value="${esc((p.tags || []).join(', '))}">
      <div class="lbl">Thumbnail</div><div class="row"><label class="btn sm">Choose image<input type="file" id="vaThumbUp" accept="image/*" hidden></label>
        ${p.thumbnail ? `<img src="${frameUrl(p.thumbnail)}" style="height:54px;border-radius:6px">` : '<span class="dim">optional — used to check the thumbnail promise against the video</span>'}</div>
      <div class="lbl">Subtitles / transcript file (optional)</div><div class="row"><label class="btn sm">Load .srt / .vtt<input type="file" id="vaSubUp" accept=".srt,.vtt,.txt" hidden></label>
        <span class="dim">${p.subtitles ? `loaded (${p.subtitles.split('-->').length - 1} cues) — used instead of speech recognition <button class="linkish" id="vaSubClr">remove</button>` : (isLite() ? 'optional — if empty, Gemini writes the transcript' : 'leave empty to transcribe locally with Whisper')}</span></div>
    </div></div><div>
    <div class="card"><h3><span class="d"></span>3 · Reference channels (Phase 1 JSON packs)</h3>
      <div class="row mb"><div class="seg"><button data-refmode="single" class="${single ? 'on' : ''}">Single channel</button><button data-refmode="multi" class="${single ? '' : 'on'}">Multiple channels</button></div>
        <span class="dim">${refs.keys?.length || 0} selected</span></div>
      ${folderChips}
      <div class="lib" style="max-height:220px">${chanRows || '<div class="empty">No channel packs yet — scrape niche channels on the Channel JSON Scraper page.</div>'}</div>
      <div class="lbl">Your own channel (for channel-level checks)</div>${sel('ownKey', [['', '— not selected —'], ...chans.map((c) => [c.key, c.title || c.key])], p.ownKey)}
      <p class="dim">JSON packs give titles, transcripts and timing. Visual & audio comparison needs reference media files (below).</p></div>
    <div class="card"><h3><span class="d"></span>4 · Media folders (optional, on this PC)</h3>
      ${folder('assets', 'Your sources / licensed assets', 'folder with the stock clips, photos and footage you licensed or own')}
      ${folder('reference', 'Reference media (competitor videos)', 'folder with downloaded videos from reference channels')}
      ${folder('own', 'Your earlier uploads', 'folder with your previously published videos')}</div>
    <div class="card"><h3><span class="d"></span>5 · About this video</h3>
      <div class="sys">
        <div>Made for kids?<br>${sel('ctx.madeForKids', [['', 'Not sure'], ['no', 'No'], ['yes', 'Yes']], tri(ctx.madeForKids))}</div>
        <div>AI-generated presenter / persona?<br>${sel('ctx.aiPersona', [['', 'Not sure'], ['no', 'No'], ['yes', 'Yes']], tri(ctx.aiPersona))}</div>
        <div>…presented as a real human expert?<br>${sel('ctx.personaAsExpert', [['', 'Not sure'], ['no', 'No'], ['yes', 'Yes']], tri(ctx.personaAsExpert))}</div>
        <div>AI visuals<br>${sel('ctx.aiVisuals', [['', 'Not sure'], ['none', 'None'], ['stylised', 'Stylised / clearly not real'], ['realistic', 'Realistic-looking']], ctx.aiVisuals)}</div>
        <div>AI voice<br>${sel('ctx.aiVoice', [['', 'Not sure'], ['no', 'No'], ['yes', 'Yes']], tri(ctx.aiVoice))}</div></div>
      <div class="lbl">Decisions already received from YouTube (only these make a status “YouTube-Confirmed”)</div>
      <div class="sys" style="grid-template-columns:1fr">
        <div>YPP application<br>${sel('ctx.decisions.ypp', [['', 'No decision / not applied'], ['reused', 'Rejected — reused content'], ['inauthentic', 'Rejected — inauthentic / repetitive'], ['other', 'Rejected — other reason']], dec.ypp)}</div>
        <div><label class="chk"><input type="checkbox" data-fb="ctx.decisions.limitedAds" ${dec.limitedAds ? 'checked' : ''}> Limited / no ads on this video</label>
        <label class="chk"><input type="checkbox" data-fb="ctx.decisions.claim" ${dec.claim ? 'checked' : ''}> Copyright claim</label>
        <label class="chk"><input type="checkbox" data-fb="ctx.decisions.strike" ${dec.strike ? 'checked' : ''}> Copyright strike</label></div></div></div>
    ${isLite() ? `<div class="card" id="vaLite"><h3><span class="d"></span>6 · Analyse with your outside AI</h3><div id="vaLiteBody"></div></div>` : `    <div class="card"><h3><span class="d"></span>6 · Analysis settings</h3>
      <div class="lbl">Depth</div><div class="seg">${[['quick', 'Quick'], ['standard', 'Standard'], ['deep', 'Deep']].map(([k, l]) => `<button data-depth="${k}" class="${(set.depth || 'standard') === k ? 'on' : ''}">${l}</button>`).join('')}</div>
      <div class="dim">Quick: frame every 4 s · Standard: every 2 s · Deep: every 1 s and more AI frames. Every cut is always checked.</div>
      <div class="sys mt"><div>Speech model<br>${sel('settings.whisper', [['auto', 'Auto (by PC & length)'], ...(s.whisperModels || ['tiny', 'base', 'small', 'medium', 'large-v3']).map((m) => [m, m])], set.whisper || 'auto')}</div>
        <div>Narration language<br><input data-f="settings.language" value="${esc(set.language || '')}" placeholder="auto (e.g. en, ur, hi)" style="width:100%"></div>
        <div>Local AI checks<br><label class="chk"><input type="checkbox" data-fb="settings.ai.enabled" ${set.ai?.enabled !== false ? 'checked' : ''}> Use Ollama</label></div>
        <div>Vision model<br>${sel('settings.ai.vision', [['', 'Auto'], ...(s.visionModels || []).map((m) => [m, m])], set.ai?.vision || '')}</div>
        <div>Text model<br>${sel('settings.ai.text', [['', 'Auto'], ...(s.models || []).map((m) => [m, m])], set.ai?.text || '')}</div></div>
      <div class="row mt"><button class="btn primary" id="vaRun2" ${vaJob() ? 'disabled' : ''}>Run analysis</button><button class="btn sm" id="vaFresh">Run from scratch (ignore cache)</button></div></div>
`}
    ${isLite() ? '' : vaSystemCard()}</div></div>`;
  vaBindSetup();
  if (isLite()) vaLitePanel('#vaLiteBody');
  vaBindSystem();
}
function vaVidInfo(v) {
  const i = v.info || {};
  return `<div class="tiles"><div class="tile"><div class="v">${dur(Math.round(i.duration || 0))}</div><div class="k">duration</div></div>
    <div class="tile"><div class="v">${i.width}×${i.height}</div><div class="k">${i.fps} fps · ${esc(i.vcodec || '')}</div></div>
    <div class="tile"><div class="v">${((i.size || 0) / 1e9).toFixed(2)} GB</div><div class="k">${i.audio ? esc(i.audio.codec) + ' audio' : 'no audio!'}</div></div></div>
    <div class="dim">${esc(v.uploaded ? 'Uploaded: ' + (v.name || '') : v.path)}</div>${(i.duration || 0) > 0 && (i.duration < 600 || i.duration > 5400) ? `<div class="advice">The brief targets 15–90 min videos; this one is ${dur(Math.round(i.duration))}. It will still be analysed.</div>` : ''}`;
}
function vaBindSetup() {
  const p = VA.cur;
  $$('[data-f]').forEach((el) => {
    const f = el.dataset.f;
    el[el.tagName === 'SELECT' ? 'onchange' : 'oninput'] = () => {
      let val = el.value;
      if (f === 'tags') val = val.split(',').map((t) => t.trim()).filter(Boolean);
      else if (['ctx.madeForKids', 'ctx.aiPersona', 'ctx.personaAsExpert', 'ctx.aiVoice'].includes(f)) val = untri(val);
      else if (val === '' && f !== 'title' && f !== 'script' && f !== 'description') val = null;
      setPath(p, f, val);
      vaSave();
    };
  });
  $$('[data-fb]').forEach((el) => el.onchange = () => { setPath(p, el.dataset.fb, el.checked); vaSave(); });
  $$('[data-refmode]').forEach((b) => b.onclick = () => {
    p.refs = p.refs || { keys: [] }; p.refs.mode = b.dataset.refmode;
    if (p.refs.mode === 'single') p.refs.keys = (p.refs.keys || []).slice(0, 1);
    vaSave(); vaSetup();
  });
  $$('input[name=vaRef]').forEach((el) => el.onchange = () => {
    p.refs = p.refs || { mode: 'single', keys: [] };
    p.refs.keys = $$('input[name=vaRef]:checked').map((x) => x.value);
    vaSave(); vaSetup();
  });
  $$('[data-folder]').forEach((b) => b.onclick = () => {
    const keys = (S.channels || []).filter((c) => c.folder === b.dataset.folder).map((c) => c.key);
    if (!keys.length) return;
    p.refs = p.refs || { mode: 'single', keys: [] };
    p.refs.mode = 'multi';                                   // one click → switch to multiple-channel mode
    const cur = new Set(p.refs.keys || []);
    const allSel = keys.every((k) => cur.has(k));
    keys.forEach((k) => allSel ? cur.delete(k) : cur.add(k)); // toggle the whole folder
    p.refs.keys = [...cur];
    vaSave(); vaSetup();
  });
  $('[data-folder-clear]') && ($('[data-folder-clear]').onclick = () => {
    p.refs = p.refs || { mode: 'multi', keys: [] }; p.refs.keys = [];
    vaSave(); vaSetup();
  });
  $$('[data-depth]').forEach((b) => b.onclick = () => { setPath(p, 'settings.depth', b.dataset.depth); vaSave(); vaSetup(); });
  $$('[data-chk]').forEach((b) => b.onclick = async () => {
    const f = b.dataset.chk, val = getPath(p, f) || '';
    const out = $('#chk_' + f.replace('.', '_'));
    if (!val) { out.textContent = ''; return; }
    const r = await api('/api/va/check-path', { method: 'POST', body: { path: val, kind: 'folder' } });
    out.innerHTML = r.ok ? `<span class="yes">✓ ${num(r.images)} images, ${num(r.videos)} videos</span>` : `<span class="no">${esc(r.error)}</span>`;
  });
  $('#vaPathChk').onclick = async () => {
    const path = $('#vaPath').value.trim().replace(/^"|"$/g, '');
    if (!path) return toast('Paste the video path first', true);
    $('#vaVidInfo').innerHTML = '<div class="dim">Reading file…</div>';
    const r = await api('/api/va/check-path', { method: 'POST', body: { path, kind: 'video' } });
    if (!r.ok) { $('#vaVidInfo').innerHTML = `<div class="no">${esc(r.error)}</div>`; return; }
    p.video = { path: r.path, info: r.info };
    await vaSave(true);
    $('#vaVidInfo').innerHTML = vaVidInfo(p.video);
  };
  $('#vaUp').onchange = (e) => vaUpload(e.target.files[0], 'video');
  $('#vaThumbUp').onchange = (e) => vaUpload(e.target.files[0], 'thumbnail');
  $('#vaSubUp').onchange = (e) => vaUpload(e.target.files[0], 'subtitles');
  $('#vaScriptUp').onchange = (e) => vaUpload(e.target.files[0], 'script');
  $('#vaSubClr') && ($('#vaSubClr').onclick = () => { p.subtitles = ''; vaSave(true).then(vaSetup); });
  $('#vaRun2') && ($('#vaRun2').onclick = () => vaRun(false));
  $('#vaFresh') && ($('#vaFresh').onclick = () => vaRun(true));
}
async function vaUpload(file, kind) {
  if (!file) return;
  await vaSave(true);                     // flush pending edits first so the upload response can't undo them
  const msg = $('#vaUpMsg');
  const xhr = new XMLHttpRequest();
  xhr.open('POST', `/api/va/projects/${VA.cur.id}/upload?kind=${kind}&name=${encodeURIComponent(file.name)}`);
  xhr.upload.onprogress = (e) => { if (kind === 'video' && msg && e.lengthComputable) msg.textContent = `Uploading ${Math.round((e.loaded / e.total) * 100)}%…`; };
  xhr.onload = async () => {
    let r = {}; try { r = JSON.parse(xhr.responseText); } catch (e) {}
    if (xhr.status !== 200) { toast(r.detail || 'Upload failed', true); if (msg) msg.textContent = ''; return; }
    const field = { video: 'video', thumbnail: 'thumbnail', subtitles: 'subtitles', script: 'script' }[kind];
    VA.cur[field] = r.project[field]; toast('Loaded ' + file.name); vaSetup();
  };
  xhr.onerror = () => toast('Upload failed', true);
  xhr.send(file);
}

// ---------------------------------------------------------------- report
function vaReport() {
  const v = vaV();
  const tab = VA_TABS.some(([k]) => k === v.tab) ? v.tab : 'summary';
  const R = VA.report;
  $('#vaBody').innerHTML = `<div class="va-layout ${['policy', 'hook', 'script', 'checklist'].includes(tab) ? 'wide' : ''}"><div class="card va-player"><video id="vaVideo" controls preload="metadata" src="/api/va/projects/${VA.cur.id}/video"></video>
      <div class="dim" id="vaVidErr">Click any time stamp to jump there.</div>${vaTimeline(R)}</div>
    <div class="card"><div class="ctabs">${VA_TABS.map(([k, l]) => `<button data-tab="${k}" class="${k === tab ? 'on' : ''}">${l}${k === 'timeline' ? `<small>${vaAllFindings().length}</small>` : k === 'gemini' && VA.gemini && !VA.report?.lite ? `<small>${VA.gemini.findings.length}</small>` : ''}</button>`).join('')}</div><div id="vaTab"></div></div></div>`;
  $$('[data-tab]').forEach((b) => b.onclick = () => { v.tab = b.dataset.tab; VA.limit = 150; vaReport(); });
  $('#vaVideo').onerror = () => { $('#vaVidErr').textContent = 'This browser can’t play the file format directly (time stamps still match your editor).'; };
  ({ summary: vaSummary, bench: vaBench, timeline: () => vaFindings(vaAllFindings(), true), visuals: vaVisuals, gemini: vaGemini, audio: vaAudio, script: vaScript, text: vaText, sources: vaSources, ai: vaAi, hook: vaHook, policy: vaPolicy, checklist: vaChecklist, export: vaExport }[tab])();
  vaBindSeek();
}
document.addEventListener('click', (e) => {
  if (!e.target.closest('[data-more]') || S.page !== 'video') return;
  VA.limit = (VA.limit || 150) + 150; vaReport();
});
function vaBindSeek() {
  $$('[data-seek]').forEach((el) => el.onclick = (e) => {
    e.preventDefault();
    const vid = $('#vaVideo'); if (!vid) return;
    vid.currentTime = +el.dataset.seek; vid.play().catch(() => {});
    vid.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });
}
const seek = (t, label) => `<a href="#" class="ts" data-seek="${(+t || 0).toFixed(2)}">${label || fmtTs(t)}</a>`;
function vaTimeline(R) {
  const d = R.info.duration || 1;
  const col = { high: 'var(--red)', medium: 'var(--amber)', low: 'var(--grey)' };
  const marks = R.findings.filter((f) => f.end - f.start < d * 0.9).map((f) => `<i data-seek="${f.start}" title="${esc(span(f) + ' · ' + f.title)}" style="left:${(100 * f.start) / d}%;width:${Math.max(0.4, (100 * (f.end - f.start)) / d)}%;background:${col[f.severity]}"></i>`).join('');
  return `<div class="va-tl" title="Findings across the video (red = high, amber = medium, grey = low)">${marks}</div><div class="row sp dim"><span>0:00</span><span>${fmtTs(d)}</span></div>`;
}
function vaVerdict(label, val) {
  const bad = /Needs revision|Potential/.test(val), mid = /Insufficient/.test(val);
  return `<div class="tile"><div class="k">${label}</div><div class="v" style="font-size:18px;color:${bad ? 'var(--red)' : mid ? 'var(--amber)' : 'var(--mint)'}">${esc(val)}</div></div>`;
}
function vaSummary() {
  const R = VA.report, v = R.verdicts, st = R.stats;
  const t = (val, k) => `<div class="tile"><div class="v">${val ?? '—'}</div><div class="k">${k}</div></div>`;
  const pct = (x) => (x == null ? '—' : Math.round(x * 100) + '%');
  $('#vaTab').innerHTML = `<div class="tiles">${vaVerdict('Production', v.production)}${vaVerdict('Policy', v.policy)}
      ${t(v.needsReview, 'items need human review')}${t(`${v.productionCounts.high}/${v.productionCounts.medium}/${v.productionCounts.low}`, 'production issues high/med/low')}</div>
    <p class="dim">Policy statuses are assessments from the checks that ran. Only YouTube can confirm a violation. ${esc(R.policy.heuristicNote || '')}</p>
    <div class="tiles">${t(st.visual.shots, 'shots')}${t((st.visual.avgImageSeconds ?? '—') + ' s', 'average image time')}${t(pct(st.visual.repeatedShare), 'runtime re-showing images')}
      ${t(st.speech.wpm ? Math.round(st.speech.wpm) : '—', 'narration words / min')}${t(st.audio.integratedLUFS != null ? st.audio.integratedLUFS + ' LUFS' : '—', 'loudness')}${t(pct(st.script.scriptCoverage), 'of script narrated')}</div>
    <div class="lbl">Top fixes</div>${vaCheckRows(R.checklist.slice(0, 8))}
    <div class="lbl">Policy at a glance</div>${vaPolicyTable([...R.policy.rows, ...R.policy.adRows, ...R.policy.copyrightRows], true)}
    <div class="lbl">Coverage — what was and wasn't checked</div>
    <div class="tbl-wrap"><table><tr><th>Check</th><th>Status</th><th>Detail</th></tr>${R.coverage.map((c) => `<tr><td>${esc(c.module)}</td><td><span class="st ${c.status === 'complete' ? 'ok' : c.status === 'partial' ? 'bad' : 'no'}">${esc(c.status)}</span></td><td class="dim">${esc(c.detail)}</td></tr>`).join('')}</table></div>
    <p class="dim">${R.lite ? `Lite mode · analysis by ${esc(R.lite.ai)}${R.lite.model ? ' ' + esc(R.lite.model) : ''} · data checks by the tool · transcript: ${esc(R.transcriptEngine || 'none')}` : `Analysed in ${dur(R.seconds)} · ${esc(R.transcriptEngine || 'no transcript')} · depth ${esc(R.settings?.depth || 'standard')}`}</p>`;
  vaBindChecks();
}
function vaFindings(list, filters, empty) {
  const v = vaV();
  let rows = list;
  const mods = [...new Set(list.map((f) => f.module))];
  if (filters) {
    if (v.fmod && mods.includes(v.fmod)) rows = rows.filter((f) => f.module === v.fmod);
    if (v.fsev) rows = rows.filter((f) => f.severity === v.fsev);
  }
  const html = `${filters ? `<div class="row mb"><select id="vaFmod"><option value="">All areas</option>${mods.map((m) => `<option value="${m}" ${v.fmod === m ? 'selected' : ''}>${MOD_LABEL[m] || m}</option>`).join('')}</select>
      <select id="vaFsev"><option value="">All severities</option>${['high', 'medium', 'low'].map((s) => `<option ${v.fsev === s ? 'selected' : ''}>${s}</option>`).join('')}</select><span class="dim">${rows.length} findings</span></div>` : ''}
    ${rows.length ? rows.slice(0, VA.limit || 150).map(vaFindingHtml).join('') : `<div class="empty">${empty || 'Nothing found here.'}</div>`}
    ${rows.length > (VA.limit || 150) ? `<div class="row mt"><button class="btn" data-more>Show ${Math.min(150, rows.length - (VA.limit || 150))} more (${rows.length - (VA.limit || 150)} hidden)</button></div>` : ''}`;
  if (filters) {
    $('#vaTab').innerHTML = html;
    $('#vaFmod').onchange = (e) => { v.fmod = e.target.value; vaFindings(list, true); vaBindSeek(); };
    $('#vaFsev').onchange = (e) => { v.fsev = e.target.value; vaFindings(list, true); vaBindSeek(); };
    vaBindSeek();
  }
  return html;
}
function vaFindingHtml(f) {
  const fr = (f.evidence?.frames || [])[0];
  return `<div class="va-f sev-${f.severity}">${fr ? `<img loading="lazy" src="${frameUrl(fr)}" data-seek="${f.start}" title="${f.evidence?.frameIsContext ? 'frame at this moment' : 'evidence frame'}">` : '<div></div>'}
    <div><div class="row"><b>${seek(f.start, span(f))}</b><span class="st ${f.severity === 'high' ? 'bad' : f.severity === 'medium' ? 'bad' : 'no'}">${f.severity}</span><span class="dim">${MOD_LABEL[f.module] || f.module} · confidence ${f.confidence}${f.category === 'editorial' ? ' · editorial' : ''}${f.source ? ` · by ${esc(f.source)}` : ''}</span></div>
    <div class="t">${esc(f.title)}${f.check ? ` <span class="pst ${f.check === 'verified' || f.check.startsWith('also') ? 'ok' : f.check.startsWith('time') ? 'pv' : 'na'}">${esc(f.check)}</span>` : ''}</div>
    <div class="muted">${esc(f.explanation || '')}</div>${f.checkNotes?.length ? `<div class="dim">${esc(f.checkNotes.join(' · '))}</div>` : ''}${f.suggestion ? `<div class="dim">Fix: ${esc(f.suggestion)}</div>` : ''}
    ${(f.evidence?.frames || []).length > 1 ? `<div class="row mt">${f.evidence.frames.slice(1, 6).map((x) => `<img class="thumb-mini" loading="lazy" src="${frameUrl(x)}">`).join('')}</div>` : ''}
    ${f.occurrences ? `<div class="dim">At: ${f.occurrences.map((o) => seek(o.start)).join(', ')}</div>` : ''}${f.times ? `<div class="dim">At: ${f.times.slice(0, 15).map((x) => seek(x)).join(', ')}</div>` : ''}</div></div>`;
}
const byMod = (...m) => VA.report.findings.filter((f) => m.includes(f.module));
function vaVisuals() {
  const R = VA.report, s = R.stats.visual;
  const strip = R.lite ? '' : R.shots.filter((x) => !x.blank).slice(0, 400).map((x) => `<img class="thumb-mini" loading="lazy" src="${frameUrl(x.key)}" data-seek="${x.start}" title="Shot ${x.i + 1} · ${fmtTs(x.start)} · ${x.dur}s">`).join('');
  $('#vaTab').innerHTML = `<div class="tiles"><div class="tile"><div class="v">${s.shots}</div><div class="k">shots (${s.cutsPerMinute}/min)</div></div><div class="tile"><div class="v">${s.avgImageSeconds}s</div><div class="k">average image time (median ${s.medianImageSeconds}s)</div></div>
    <div class="tile"><div class="v">${s.repeatedImageGroups}</div><div class="k">images used more than once</div></div><div class="tile"><div class="v">${s.repeatedSeconds}s</div><div class="k">re-shown runtime</div></div></div>
    ${R.lite ? `<div class="lbl">Every shot (from ${esc(R.lite.ai)})</div><div class="shot-list">${R.shots.map((x) => `<div>${seek(x.start)}<span class="dim">${x.dur}s</span><span>${esc(x.desc || '')}</span></div>`).join('')}</div>`
      : `<div class="lbl">Every shot</div><div class="row" style="gap:6px;max-height:240px;overflow:auto">${strip}</div>`}
    <div class="lbl">Findings</div>${vaFindings(byMod('visuals'), false, 'No visual problems found.')}`;
}
function vaAudio() {
  const R = VA.report, a = R.stats.audio, sp = R.stats.speech;
  if (R.lite) {
    $('#vaTab').innerHTML = `<div class="tiles"><div class="tile"><div class="v" style="font-size:18px">${esc(a.loudness || '—')}</div><div class="k">loudness (${esc(R.lite.ai)}'s listening)</div></div>
      <div class="tile"><div class="v" style="font-size:18px">${esc(a.voiceOverMusic || '—')}</div><div class="k">voice over music</div></div>
      <div class="tile"><div class="v">${sp.wpm ? Math.round(sp.wpm) : '—'}</div><div class="k">words / minute</div></div></div>
      <p class="dim">Lite mode has no loudness meter on this PC — these are ${esc(R.lite.ai)}'s judgements, not LUFS measurements.</p>
      ${vaFindings(byMod('audio', 'voice'), false, 'No audio or voiceover problems found.')}`;
    return;
  }
  $('#vaTab').innerHTML = `${R.notAssessed.speech ? `<div class="advice"><b>Voiceover not assessed:</b> ${esc(R.notAssessed.speech)}</div>` : ''}
    <div class="tiles"><div class="tile"><div class="v">${a.integratedLUFS ?? '—'}</div><div class="k">integrated LUFS</div></div><div class="tile"><div class="v">${a.truePeak ?? '—'}</div><div class="k">true peak dBFS</div></div>
    <div class="tile"><div class="v">${a.loudnessRange ?? '—'}</div><div class="k">loudness range LU</div></div><div class="tile"><div class="v">${sp.wpm ? Math.round(sp.wpm) : '—'}</div><div class="k">words / minute</div></div>
    <div class="tile"><div class="v">${sp.pitch ? '±' + sp.pitch.pitchSpreadSemitones : '—'}</div><div class="k">pitch variation (semitones)</div></div>
    <div class="tile"><div class="v">${a.background ? a.background.speechLevel - a.background.pauseLevelMedian + ' dB' : '—'}</div><div class="k">voice above background</div></div></div>
    ${vaFindings(byMod('audio', 'voice'), false, 'No audio or voiceover problems found.')}`;
}
function vaScript() {
  const R = VA.report, s = R.stats.script;
  const rows = (R.sentences || []).map((x) => `<tr><td class="n">${x.i + 1}</td><td class="nowrap">${seek(x.start)}</td><td class="n" style="color:${x.coverage < 0.5 ? 'var(--red)' : x.coverage < 0.85 ? 'var(--amber)' : 'var(--mint)'}">${Math.round(x.coverage * 100)}%</td><td>${esc(x.text)}</td></tr>`).join('');
  $('#vaTab').innerHTML = R.notAssessed.script ? `<div class="advice"><b>Not assessed:</b> ${esc(R.notAssessed.script)}</div>` : `
    <div class="tiles"><div class="tile"><div class="v">${Math.round((s.scriptCoverage || 0) * 100)}%</div><div class="k">of script words heard</div></div><div class="tile"><div class="v">${s.sentencesMissing}</div><div class="k">sentences not narrated</div></div>
    <div class="tile"><div class="v">${s.extraNarrationWords}</div><div class="k">narrated words not in script</div></div></div>
    <p class="dim">Speech recognition makes small mistakes (names, numbers); the comparison allows for close matches. ${esc(R.transcriptEngine || '')}</p>
    ${vaFindings(byMod('script'), false, 'Narration matches the script.')}
    <div class="lbl">Sentence by sentence</div><div class="tbl-wrap"><table><tr><th>#</th><th>Time</th><th>Heard</th><th>Script</th></tr>${rows}</table></div>
    <div class="lbl">Transcript</div><div style="max-height:320px;overflow:auto">${(R.transcript || []).map((x) => `<div class="seg-line"><span class="ts" data-seek="${x.start}">${fmtTs(x.start)}</span><span>${esc(x.text)}</span></div>`).join('')}</div>`;
}
function vaText() {
  const R = VA.report;
  $('#vaTab').innerHTML = R.notAssessed.text ? `<div class="advice"><b>Not assessed:</b> ${esc(R.notAssessed.text)}</div>` : `
    ${vaFindings(byMod('text'), false, 'No text problems found.')}
    <div class="lbl">All text read from the video (${(R.overlays || []).length})</div>
    <div class="tbl-wrap"><table><tr><th>Time</th><th>Text</th><th>Size</th></tr>${(R.overlays || []).map((o) => `<tr><td class="nowrap">${seek(o.start)}</td><td>${esc(o.text)}</td><td class="n">${o.heightPct}%</td></tr>`).join('')}</table></div>`;
}
function vaSources() {
  const R = VA.report, s = R.stats.sources || {};
  const kinds = { assets: 'Your sources', reference: 'Reference media', own: 'Your earlier uploads' };
  $('#vaTab').innerHTML = `<div class="tiles">${Object.entries(kinds).map(([k, l]) => `<div class="tile"><div class="v">${s[k] ? s[k].matchedSeconds + 's' : '—'}</div><div class="k">${l}${s[k] ? ` · ${s[k].matches} match(es) in ${s[k].files} files` : ' · not supplied'}</div></div>`).join('')}</div>
    <p class="dim">“Matches your supplied source” = confirmed against your own folder. “Looks like footage from a reference video” = suspected reuse — a visual match, not proof.</p>
    ${vaFindings(R.findings.filter((f) => f.module === 'sources' || f.type === 'stock_watermark'), false, 'No matches found (or no folders supplied).')}`;
}
function vaAi() {
  const R = VA.report, a = R.stats.ai || {};
  if (R.lite) {
    $('#vaTab').innerHTML = `<div class="tiles"><div class="tile"><div class="v" style="font-size:18px">${esc(R.lite.ai)}</div><div class="k">watched the whole video</div></div>
      <div class="tile"><div class="v" style="font-size:18px">${esc(a.aiVisuals || '—')}</div><div class="k">AI-generated visuals</div></div></div>
      <p class="dim">Glitches, character/prop continuity and picture-vs-narration contradictions found by ${esc(R.lite.ai)}. Check each one by eye.</p>${vaFindings(byMod('ai'), false, 'Nothing flagged.')}`;
    return;
  }
  $('#vaTab').innerHTML = R.notAssessed.ai ? `<div class="advice"><b>Not assessed:</b> ${esc(R.notAssessed.ai)}</div>` : `
    <div class="tiles"><div class="tile"><div class="v">${a.answered}/${a.framesChecked}</div><div class="k">frames checked (${esc(a.vision || '')})</div></div>
    <div class="tile"><div class="v">${a.aiLookingFrames ?? 0}</div><div class="k">frames that look AI-generated</div></div><div class="tile"><div class="v">${a.realisticAiFrames ?? 0}</div><div class="k">realistic AI frames</div></div></div>
    <p class="dim">Local AI answers are hints to check by eye, not verdicts.</p>${vaFindings(byMod('ai'), false, 'The AI check found nothing to flag.')}`;
}
function vaHook() {
  const R = VA.report, c = R.compare || {}, m = c.mine || {}, n = c.niche || {};
  const row = (k, a, b, u = '') => `<tr><td>${k}</td><td class="n">${a ?? '—'}${a != null ? u : ''}</td><td class="n">${b ?? '—'}${b != null ? u : ''}</td></tr>`;
  const h = c.aiHook && !c.aiHook.error ? `<div class="advice"><b>AI editorial read of the opening:</b> ${esc(c.aiHook.summary || '')}<br>Title promise addressed: ${esc(c.aiHook.title_promise_addressed || '?')}
      ${(c.aiHook.weaknesses || []).map((x) => `<div>– ${esc(x)}</div>`).join('')}${(c.aiHook.suggestions || []).map((x) => `<div>→ ${esc(x)}</div>`).join('')}</div>` : '';
  const own = c.own ? `<div class="lbl">Your channel (${esc(c.own.channel || '')}) — closest earlier scripts</div><div class="tbl-wrap"><table><tr><th>Video</th><th>Script overlap</th><th>Title overlap</th></tr>
      ${(c.own.closest || []).map((x) => `<tr><td>${esc(x.title)}</td><td class="n">${Math.round(x.scriptOverlap * 100)}%</td><td class="n">${Math.round(x.titleOverlap * 100)}%</td></tr>`).join('')}</table></div>` : '';
  $('#vaTab').innerHTML = `<p class="dim">Editorial comparison. Reference views are context only — never a target.</p>
    <div class="tbl-wrap"><table><tr><th>Measure</th><th>This video</th><th>Reference median (${n.videos || 0} videos)</th></tr>
      ${row('Narration starts at', m.firstWordAt, n.medianFirstWordAt, ' s')}${row('Words in first 30 s', m.hookWords, n.medianHookWords)}${row('Title words heard in first 30 s', m.titleEcho != null ? Math.round(m.titleEcho * 100) : null, n.medianTitleEcho != null ? Math.round(n.medianTitleEcho * 100) : null, '%')}
      ${row('Narration pace (wpm)', m.wpm, n.medianWpm)}${row('Visual changes per minute', m.cutsPerMinute, n.medianCutsPerMinute)}${row('Cuts in first 30 s', m.cutsFirst30s, n.medianCutsFirst30s)}${row('Length (min)', m.duration != null ? Math.round(m.duration / 6) / 10 : null, n.medianDurationMin)}</table></div>
    ${(c.table || []).length ? `<div class="lbl">Per reference channel</div><div class="tbl-wrap"><table><tr><th>Channel</th><th>Videos</th><th>wpm</th><th>Hook words</th><th>Starts at</th><th>Length</th><th>Median views (context)</th></tr>
      ${c.table.map((x) => `<tr><td>${esc(x.channel)}</td><td class="n">${x.videos}</td><td class="n">${x.medianWpm ?? '—'}</td><td class="n">${x.medianHookWords ?? '—'}</td><td class="n">${x.medianFirstWordAt ?? '—'}s</td><td class="n">${x.medianDurationMin ?? '—'} min</td><td class="n">${num(x.medianViews)}</td></tr>`).join('')}</table></div>` : '<div class="advice">Select reference channels in Inputs to compare with your niche.</div>'}
    ${h}${own}<div class="lbl">Findings</div>${vaFindings(byMod('hook', 'pacing'), false, 'Nothing to flag on hook and pacing.')}`;
}
function vaPolicyTable(rows, compact) {
  return `<div class="tbl-wrap" ${compact ? '' : 'style="max-height:none"'}><table><tr><th>Area</th><th>Status</th>${compact ? '' : '<th>Explanation, evidence & sources</th><th>Corrections / missing info</th>'}</tr>
    ${rows.map((r) => `<tr><td><b>${esc(r.group)}</b><div class="dim">${esc(r.title)}</div></td><td><span class="pst ${ST_CLASS[r.status]}">${esc(r.status)}</span>${r.severity !== '—' && !compact ? `<div class="dim">severity ${esc(r.severity)} · confidence ${esc(r.confidence)}</div>` : ''}</td>
    ${compact ? '' : `<td>${esc(r.explanation)}${r.note ? `<div class="dim">${esc(r.note)}</div>` : ''}
      ${r.evidence.slice(0, 8).map((e) => `<div class="dim">${e.findingId != null ? seek(VA.report.findings[e.findingId]?.start || 0, e.time) : esc(e.time)}: ${esc(e.text || '')}</div>`).join('')}
      ${(r.subChecks || []).map((s) => `<div class="mt">↳ <b>${esc(s.title)}</b> <span class="pst ${ST_CLASS[s.status]}">${esc(s.status)}</span><div class="dim">${esc(s.explanation)}</div></div>`).join('')}
      <div class="mt">${r.sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)}</a> <span class="dim">(checked ${esc(s.checked)})</span>`).join('<br>')}</div></td>
      <td>${r.corrections.map((c) => `<div>• ${esc(c)}</div>`).join('')}${r.missing.map((m) => `<div class="dim">Missing: ${esc(m)}</div>`).join('')}</td>`}</tr>`).join('')}</table></div>`;
}
function vaPolicy() {
  const P = VA.report.policy;
  $('#vaTab').innerHTML = `<p class="dim">Production problems, YPP risk, ad suitability and copyright are kept separate. ${esc(P.heuristicNote || '')}</p>
    <div class="lbl">YouTube Partner Program — five review groups</div>${vaPolicyTable(P.rows)}
    <div class="lbl">Ad suitability (separate from YPP)</div>${vaPolicyTable(P.adRows)}
    <div class="lbl">Copyright (separate from YPP and ads)</div>${vaPolicyTable(P.copyrightRows)}
    <div class="lbl">Appeal or reapply</div><div class="advice">${P.appeal.points.map((x) => `<div>• ${esc(x)}</div>`).join('')}<div class="mt">${P.appeal.sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)}</a> <span class="dim">(checked ${esc(s.checked)})</span>`).join(' · ')}</div></div>
    ${P.guardrails.length ? `<div class="lbl">Advice removed by the safety filter</div>${P.guardrails.map((g) => `<div class="dim">✗ “${esc(String(g.removed))}” — ${esc(g.reason)}</div>`).join('')}` : ''}`;
  vaBindSeek();
}
function vaCheckRows(items) {
  const done = VA.cur.checked || {};
  return items.map((it) => `<label class="va-chk ${done[it.text] ? 'done' : ''}"><input type="checkbox" data-ck="${esc(it.text)}" ${done[it.text] ? 'checked' : ''}>
    <span class="p p${it.status ? (it.status === 'Needs Human Review' ? 2 : 0) : Math.min(it.priority, 4)}">${it.status ? (it.status === 'Needs Human Review' ? 'Review' : 'Policy') : ['Policy', 'High', 'Medium', 'Low', 'Editorial'][Math.min(it.priority, 4)]}</span>${it.time != null ? seek(it.time) : '<span class="dim">—</span>'}<span>${esc(it.text)}</span></label>`).join('') || '<div class="empty">Nothing to fix.</div>';
}
function vaChecklist() {
  const items = VA.report.checklist;
  const done = VA.cur.checked || {};
  $('#vaTab').innerHTML = `<div class="row sp mb"><span class="dim">${items.filter((i) => done[i.text]).length} of ${items.length} done — ticks are saved with the project</span></div>${vaCheckRows(items)}`;
  vaBindChecks();
}
function vaBindChecks() {
  $$('[data-ck]').forEach((el) => el.onchange = () => {
    VA.cur.checked = VA.cur.checked || {};
    if (el.checked) VA.cur.checked[el.dataset.ck] = true; else delete VA.cur.checked[el.dataset.ck];
    el.closest('.va-chk').classList.toggle('done', el.checked);
    vaSave();
  });
}
function vaExport() {
  const id = VA.cur.id, ver = VA.report.versionId;
  const b = (fmt, l, d) => `<div class="row sp mt"><div><b>${l}</b><div class="dim">${d}</div></div><button class="btn" data-exp="${fmt}">Download</button></div>`;
  $('#vaTab').innerHTML = `${b('html', 'Report (HTML)', 'Self-contained page with frames — open it and use Print → Save as PDF for a PDF.')}
    ${b('xlsx', 'Excel workbook', 'Summary, findings with frames, policy review, checklist, script vs narration, transcript, shots.')}
    ${b('csv', 'Findings (CSV)', 'One row per finding with time stamps.')}${b('json', 'Full data (JSON)', 'Everything, for the Final Output page or other tools.')}
    ${VA.report.transcript?.length ? b('srt', 'Narration subtitles (SRT)', 'From the transcript used in this analysis.') + b('vtt', 'Narration subtitles (VTT)', '') : ''}`;
  $$('[data-exp]').forEach((x) => x.onclick = () => download(`/api/va/projects/${id}/export?fmt=${x.dataset.exp}&version=${ver}`, null, `video_analysis.${x.dataset.exp}`));
}

function vaAllFindings() {
  const g = VA.gemini?.findings || [];
  return [...VA.report.findings, ...g].sort((a, b) => (a.start || 0) - (b.start || 0));
}
// ---------------------------------------------------------------- Lite mode: the outside AI analyses the whole video
function vaLitePanel(sel) {
  const id = VA.cur.id, A = aiName('va'), canWatch = A === 'Gemini', hasSubs = !!(VA.cur.subtitles || '').trim();
  const L = VA.report?.lite;
  $(sel).innerHTML = `<div class="advice">Lite mode: nothing heavy runs on this PC. ${esc(A)} watches the video and returns the transcript, every shot, the on-screen text
    and every problem; the tool then builds the full report — and does the data checks itself (script vs narration word by word, hook & pacing against your
    reference channels, policy review, times inside the video, banned advice removed).</div>
    ${aiBar('va')}
    ${canWatch ? '' : `<div class="advice" style="border-color:var(--amber)">${esc(A)} can't watch a video file. ${hasSubs ? 'It will work from your subtitle file and script only — visuals, sound and on-screen text stay empty.' : '<b>Load a subtitle file (.srt/.vtt) in step 2 first</b> — without the video or subtitles it has nothing to analyse. For a full analysis use Gemini.'}</div>`}
    <div class="va-steps mt">
      <div><b>1 · Copy the prompt</b><div class="dim">Has your title, script${hasSubs ? ', subtitles' : ''} and niche numbers, plus the exact answer format.</div>
        <div class="row mt"><button class="btn sm primary" id="lvCopy">Copy prompt</button><button class="btn sm" id="lvShow">Show</button></div>
        <textarea id="lvPrompt" rows="8" class="full mt" readonly style="display:none"></textarea></div>
      <div><b>2 · Run it in ${esc(A)}</b><div class="dim">Open ${esc(A)}, choose its strongest model (e.g. 2.5 Pro), ${canWatch ? '<b>attach the video file</b>, ' : ''}paste the prompt, send. Long videos take a few minutes — wait for the whole answer.
        ${canWatch ? '<br>If the file is too big for Gemini, export a smaller 720p copy from your video editor.' : ''}</div></div>
      <div><b>3 · Paste ${esc(A)}'s answer</b><div class="dim">Copy the whole reply (or just its JSON block).</div>
        <input id="lvModel" class="full mt" placeholder="Model you used (optional)">
        <textarea id="lvAnswer" rows="6" class="full mt" placeholder="Paste here…"></textarea>
        <div class="row mt"><button class="btn sm primary" id="lvImport">Build the report</button></div></div></div>
    ${L ? `<div class="dim mt">Current report: from ${esc(L.ai)}${L.model ? ' ' + esc(L.model) : ''} · ${new Date(L.importedAt * 1000).toLocaleString()}</div>${(L.warnings || []).map((w) => `<div class="dim">⚠ ${esc(w)}</div>`).join('')}` : ''}`;
  bindAiBar(() => vaLitePanel(sel));
  const getP = async () => { const r = await api(`/api/va/projects/${id}/lite/prompt?ai=${aiName('va')}`); $('#lvPrompt').value = r.prompt; return r.prompt; };
  $('#lvCopy').onclick = async () => {
    await vaSave(true);
    try { const p = await getP(); await navigator.clipboard.writeText(p); toast(`Prompt copied (${p.length.toLocaleString()} characters)`); }
    catch (e) { $('#lvPrompt').style.display = ''; $('#lvPrompt').select(); toast('Copy blocked by the browser — the prompt is selected below, press Ctrl+C', true); }
  };
  $('#lvShow').onclick = async () => { await vaSave(true); await getP(); $('#lvPrompt').style.display = $('#lvPrompt').style.display === 'none' ? '' : 'none'; };
  $('#lvImport').onclick = async () => {
    try {
      await vaSave(true);
      const r = await api(`/api/va/projects/${id}/lite/import`, { method: 'POST', body: { text: $('#lvAnswer').value, model: $('#lvModel').value, ai: aiName('va') } });
      VA.report = r.report; VA.gemini = r.gemini;
      try { VA.reports = await api(`/api/va/projects/${id}/reports`); } catch (e) { /* keep */ }
      toast(`Report built from ${aiName('va')}'s answer — ${r.report.findings.length} findings`);
      vaV().mode = 'report'; vaV().tab = 'summary'; pageVideo();
    } catch (e) { toast(e.message, true); }
  };
}

function vaGemini() {
  if (isLite()) return vaGeminiLite();
  const G = VA.gemini, id = VA.cur.id;
  const proxyJob = (S.status?.jobs || []).find((j) => j.type === 'gemini_proxy' && j.projectId === id);
  const proxyState = proxyJob?.status === 'running' ? `<span class="dim">Making it… ${proxyJob.progress?.proxy?.done ?? 0}%</span>`
    : proxyJob?.status === 'done' ? `<a class="btn sm" href="/api/va/projects/${id}/gemini/proxy.mp4">Download the smaller copy</a>`
    : proxyJob?.status === 'error' ? `<span class="no">${esc((proxyJob.errors || [])[0] || 'failed')}</span>` : '';
  const st = G?.stats || {};
  const A = aiName('va'), GA = aiOf(G, 'va'), canWatch = A === 'Gemini';
  $('#vaTab').innerHTML = `<div class="advice">A second, stronger review from your own AI account (ChatGPT, Claude or Gemini) — no API key, nothing automated on your account.
    The tool writes the prompt with this video's transcript, shot list and captions, then checks the AI's answer against its own data.</div>
    ${aiBar('va')}
    ${canWatch ? '' : `<div class="advice" style="border-color:var(--amber)">${esc(A)} can't watch a full video file — it will review the transcript, shot list and captions in the prompt only. Visual findings (glitches, repeated images, on-screen text) need Gemini.</div>`}
    <div class="va-steps mt">
      <div><b>1 · Video file${canWatch ? ' for Gemini' : ' (Gemini only)'}</b><div class="dim">${canWatch ? 'Upload your original file in Gemini. If it is too large, make a smaller 540p copy here.' : 'Not needed for ' + esc(A) + ' — skip to step 2.'}</div>
        <div class="row mt"><button class="btn sm" id="gmProxy" ${proxyJob?.status === 'running' ? 'disabled' : ''}>Make a smaller copy</button>${proxyState}</div></div>
      <div><b>2 · Copy the prompt</b><div class="dim">Includes the brief's checks and the strict answer format the tool can read.</div>
        <div class="row mt"><button class="btn sm primary" id="gmCopy">Copy prompt</button><button class="btn sm" id="gmShow">Show</button></div>
        <textarea id="gmPrompt" rows="8" class="full mt" readonly style="display:none"></textarea></div>
      <div><b>3 · Run it in ${esc(A)}</b><div class="dim">Open ${esc(A)}, pick your model, ${canWatch ? 'attach the video, ' : ''}paste the prompt, send. Wait for the full answer.</div></div>
      <div><b>4 · Paste ${esc(A)}'s answer</b><div class="dim">Copy the whole reply (or just its JSON block) and import it.</div>
        <input id="gmModel" class="full mt" placeholder="Model you used (optional)">
        <textarea id="gmAnswer" rows="6" class="full mt" placeholder="Paste here…"></textarea>
        <div class="row mt"><button class="btn sm primary" id="gmImport">Import answer</button>${G ? '<button class="btn sm danger" id="gmDel">Remove imported answer</button>' : ''}</div></div>
    </div>
    ${G ? `<div class="lbl">Imported from ${esc(GA)}${G.model ? ' ' + esc(G.model) : ''} · ${new Date(G.importedAt * 1000).toLocaleString()}</div>
      <div class="tiles"><div class="tile"><div class="v">${st.items || 0}</div><div class="k">findings imported</div></div>
        <div class="tile"><div class="v">${st.verified || 0}</div><div class="k">verified against captions</div></div>
        <div class="tile"><div class="v">${st.corroborated || 0}</div><div class="k">also found by local checks</div></div>
        <div class="tile"><div class="v">${st.outOfRange || 0}</div><div class="k">time outside the video (ignore)</div></div>
        ${st.shotsGemini ? `<div class="tile"><div class="v">${st.shotsGemini} / ${st.shotsLocal}</div><div class="k">shots: ${esc(GA)} / local</div></div>` : ''}</div>
      ${(G.warnings || []).map((w) => `<div class="dim">⚠ ${esc(w)}</div>`).join('')}
      ${(G.guardrails || []).map((g) => `<div class="dim">✗ removed advice: “${esc(g.removed)}” — ${esc(g.reason)}</div>`).join('')}
      ${G.policy?.length ? `<div class="lbl">${esc(GA)}'s policy view (second opinion — the tool's own policy review stays separate)</div>
        <div class="tbl-wrap"><table><tr><th>Area</th><th>Status</th><th>Explanation</th></tr>${G.policy.map((p) => `<tr><td>${esc(p.group)}</td><td><span class="pst ${ST_CLASS[p.status]}">${esc(p.status)}</span></td><td>${esc(p.explanation)}</td></tr>`).join('')}</table></div>` : ''}
      ${G.summary?.topFixes?.length ? `<div class="lbl">${esc(GA)}'s top fixes</div>${G.summary.topFixes.map((x) => `<div>• ${esc(x)}</div>`).join('')}` : ''}
      <div class="lbl">${esc(GA)} findings</div>${vaFindings(G.findings, false, 'No findings in the imported answer.')}` : ''}`;
  bindAiBar(vaGemini);
  $('#gmProxy').onclick = async () => { try { await api(`/api/va/projects/${id}/gemini/proxy`, { method: 'POST' }); toast('Making a smaller copy — see Jobs'); await poll(); vaGemini(); } catch (e) { toast(e.message, true); } };
  const getPrompt = async () => { const r = await api(`/api/va/projects/${id}/gemini/prompt?version=${VA.report.versionId}&ai=${aiName('va')}`); $('#gmPrompt').value = r.prompt; return r.prompt; };
  $('#gmCopy').onclick = async () => {
    try { const p = await getPrompt(); await navigator.clipboard.writeText(p); toast(`Prompt copied (${p.length.toLocaleString()} characters)`); }
    catch (e) { $('#gmPrompt').style.display = ''; $('#gmPrompt').select(); toast('Copy blocked by the browser — the prompt is selected below, press Ctrl+C', true); }
  };
  $('#gmShow').onclick = async () => { await getPrompt(); $('#gmPrompt').style.display = $('#gmPrompt').style.display === 'none' ? '' : 'none'; };
  $('#gmImport').onclick = async () => {
    try {
      VA.gemini = await api(`/api/va/projects/${id}/gemini/import`, { method: 'POST', body: { text: $('#gmAnswer').value, model: $('#gmModel').value, version: VA.report.versionId, ai: aiName('va') } });
      toast(`Imported ${VA.gemini.findings.length} findings from ${aiName('va')}`); vaReport();
    } catch (e) { toast(e.message, true); }
  };
  $('#gmDel') && ($('#gmDel').onclick = async () => { await api(`/api/va/projects/${id}/gemini`, { method: 'DELETE' }); VA.gemini = null; vaReport(); });
  vaBindSeek();
}

function vaGeminiLite() {
  const G = VA.gemini, GA = aiOf(G, 'va');
  $('#vaTab').innerHTML = `<div id="vaLiteRe"></div>
    ${G ? `${G.policy?.length ? `<div class="lbl">${esc(GA)}'s policy view (beside the tool's own policy review)</div>
        <div class="tbl-wrap"><table><tr><th>Area</th><th>Status</th><th>Explanation</th></tr>${G.policy.map((p) => `<tr><td>${esc(p.group)}</td><td><span class="pst ${ST_CLASS[p.status]}">${esc(p.status)}</span></td><td>${esc(p.explanation)}</td></tr>`).join('')}</table></div>` : ''}
      ${G.summary?.hook ? `<div class="lbl">${esc(GA)} on the opening</div><div>${esc(G.summary.hook)}</div>` : ''}
      ${G.summary?.strengths?.length ? `<div class="lbl">Strengths</div>${G.summary.strengths.map((x) => `<div class="yes">+ ${esc(x)}</div>`).join('')}` : ''}
      ${G.summary?.topFixes?.length ? `<div class="lbl">${esc(GA)}'s top fixes</div>${G.summary.topFixes.map((x) => `<div>• ${esc(x)}</div>`).join('')}` : ''}
      ${(G.guardrails || []).map((g) => `<div class="dim">✗ removed advice: “${esc(g.removed)}” — ${esc(g.reason)}</div>`).join('')}` : ''}`;
  vaLitePanel('#vaLiteRe');
}

const scoreCol = (s) => (s == null ? 'var(--grey)' : s >= 7.5 ? 'var(--mint)' : s >= 5 ? 'var(--amber)' : 'var(--red)');
const scoreBar = (s) => `<div class="bar" style="margin-top:6px"><i style="width:${s == null ? 0 : s * 10}%;background:${scoreCol(s)}"></i></div>`;
async function vaBench() {
  const id = VA.cur.id;
  $('#vaTab').innerHTML = '<div class="dim">Comparing with your competitor data…</div>';
  let B;
  try { B = await api(`/api/va/projects/${id}/benchmark?version=${VA.report.versionId}`); }
  catch (e) { $('#vaTab').innerHTML = `<div class="advice">${esc(e.message)}</div>`; return; }
  const job = (S.status?.jobs || []).find((j) => j.type === 'stats_refresh' && j.projectId === id);
  const upd = Object.values(B.statsUpdated || {}).filter(Boolean);
  const pct = (x) => (x == null ? '—' : Math.round(x * 100) + '%');
  const E = B.estimate;
  const gr = B.geminiRatings || {};
  const gmap = { title: 'title', hook: 'hook', script: 'script', visuals: 'visuals', voice: 'voiceover', production: null };
  const dimCard = ([k, d]) => `<div class="tile"><div class="k">${esc(d.label)}</div>
      <div class="v" style="color:${scoreCol(d.score)}">${d.score == null ? '—' : d.score.toFixed(1)}<small style="font-size:13px;color:var(--dim)"> / 10</small></div>
      ${scoreBar(d.score)}<div class="dim" style="margin-top:6px;font-size:12px">${esc(d.basis)}</div>
      ${gmap[k] && gr[gmap[k]] != null ? `<div class="dim" style="font-size:12px">${esc(aiOf(VA.gemini, 'va'))}: ${gr[gmap[k]]}/10</div>` : ''}</div>`;
  $('#vaTab').innerHTML = `<div class="advice">${esc(B.note)}</div>
    ${B.notAssessed ? `<div class="advice" style="border-color:var(--amber)">${esc(B.notAssessed)}</div>` : ''}
    ${B.policyGate?.length ? `<div class="advice" style="border-color:var(--red)"><b>Policy first:</b> ${B.policyGate.map(esc).join(' · ')}. A good package score doesn't outweigh these.</div>` : ''}
    <div class="row sp mt"><div><div class="k dim">Package score (estimated)</div>
        <div style="font:800 46px Urbanist;color:${scoreCol(B.overall)}">${B.overall == null ? '—' : B.overall.toFixed(1)}<span style="font-size:20px;color:var(--dim)"> / 10</span></div>
        <div class="dim">${B.competitorVideos} competitor videos from ${B.channels} channel(s): ${esc((B.referenceChannels || []).join(', ') || 'none selected')}</div></div>
      <div style="text-align:right"><button class="btn sm" id="bmRefresh" ${job && job.status === 'running' ? 'disabled' : ''}>Update competitor views (YouTube API)</button>
        <div class="dim" style="font-size:12px;margin-top:4px">${job && job.status === 'running' ? `Updating… ${job.progress?.stats?.done || 0}/${job.progress?.stats?.total || '?'}` : job?.status === 'error' ? esc((job.errors || [])[0] || '') : upd.length ? 'Views updated ' + new Date(Math.min(...upd) * 1000).toLocaleString() : 'Views as scraped in Phase 1'}</div></div></div>
    <div class="tiles mt">${Object.entries(B.dimensions).map(dimCard).join('')}</div>
    ${E ? `<div class="lbl">Niche potential — similar videos in your niche (estimate)</div>
      <div class="tiles"><div class="tile"><div class="v">${E.medianOutlier}×</div><div class="k">typical result of the ${E.neighbours} most similar competitor videos, vs their channel's median views (middle half: ${E.q1}×–${E.q3}×)</div></div>
        <div class="tile"><div class="v">${pct(E.beatsTypical)}</div><div class="k">of them beat their channel's typical views (niche average ${pct(E.baseBeatsTypical)})</div></div>
        <div class="tile"><div class="v">${pct(E.strongOutlier)}</div><div class="k">reached 2× or more (niche average ${pct(E.baseStrongOutlier)})</div></div>
        <div class="tile"><div class="v" style="font-size:18px">${esc(E.confidence)}</div><div class="k">confidence of this comparison</div></div></div>
      <div class="dim">An estimated assessment from title, hook, length and pacing only — not a probability of going viral. Thumbnail, timing and the algorithm aren't in the data.</div>` : ''}
    ${B.recommendations?.length ? `<div class="lbl">What to improve</div>${B.recommendations.map((r) => `<div>• ${esc(r)}</div>`).join('')}` : ''}
    ${B.nicheSignals?.length ? `<div class="lbl">What goes with higher views in this niche</div>
      <div class="tbl-wrap"><table><tr><th>Measure</th><th>Link with views</th><th>Top performers</th></tr>${B.nicheSignals.map((s) => `<tr><td>${esc(s.label)}</td>
        <td class="n" style="color:${s.correlation > 0 ? 'var(--mint)' : 'var(--red)'}">${s.correlation > 0 ? 'more → better' : 'more → worse'} (${s.correlation})</td>
        <td class="dim">${s.top ? (s.unit === 'yes/no' ? `${pct(s.top.topShare)} use it` : `${s.top.q1}–${s.top.q3} ${esc(s.unit)}`) : '—'}</td></tr>`).join('')}</table></div>
      <div class="dim">Spearman rank correlation with views relative to each channel's median. Correlation is not proof of cause.</div>` : ''}
    <div class="lbl">Your video vs top performers</div><div class="tbl-wrap"><table><tr><th>Measure</th><th>Yours</th><th>Top performers (middle half)</th><th>Score</th></tr>
      ${B.features.map((f) => `<tr><td>${esc(f.label)}</td><td class="n">${f.mine == null ? '—' : f.unit === 'yes/no' ? (f.mine >= 0.5 ? 'yes' : 'no') : f.mine}</td>
        <td class="dim">${f.top ? (f.unit === 'yes/no' ? `${pct(f.top.topShare)} use it` : `${f.top.q1}–${f.top.q3} (median ${f.top.median})`) : '—'}</td>
        <td class="n" style="color:${scoreCol(f.score)}">${f.score == null ? '—' : f.score}</td></tr>`).join('')}</table></div>
    ${B.topExamples?.length ? `<div class="lbl">Top-performing competitor videos</div><div class="tbl-wrap"><table><tr><th>Title</th><th>Channel</th><th>Views</th><th>vs channel</th><th>Length</th><th>Hook words</th></tr>
      ${B.topExamples.map((x) => `<tr><td><a href="https://www.youtube.com/watch?v=${esc(x.videoId)}" target="_blank" rel="noopener">${esc(x.title)}</a></td><td>${esc(x.channel)}</td><td class="n">${num(x.views)}</td>
        <td class="n">${x.outlier.toFixed(1)}×</td><td class="n">${x.durationMin ? x.durationMin.toFixed(0) + ' min' : '—'}</td><td class="n">${x.hookWords ?? '—'}</td></tr>`).join('')}</table></div>` : ''}
    ${E?.examples?.length ? `<div class="lbl">Most similar competitor videos</div>${E.examples.map((x) => `<div>• <a href="https://www.youtube.com/watch?v=${esc(x.videoId)}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="dim">— ${esc(x.channel)} · ${num(x.views)} views · ${x.outlier.toFixed(1)}× channel median</span></div>`).join('')}` : ''}`;
  $('#bmRefresh').onclick = async () => {
    try { await api(`/api/va/projects/${id}/benchmark/refresh`, { method: 'POST' }); toast('Updating competitor views — see Jobs'); await poll(); vaBench(); }
    catch (e) { toast(e.message, true); }
  };
}
