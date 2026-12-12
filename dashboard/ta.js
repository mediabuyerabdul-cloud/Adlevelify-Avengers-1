/* Adlevelify Avenger 1 — Phase 2 · Thumbnail Analyzer + Description Analyzer pages.
   Both use the Video Analyzer's projects: title, script, video, reference channels and "about this video" are entered once. */
const TA = { st: null, rep: null, pid: null, wasRunning: false, notice: null };
const DA = { st: null, rep: null, pid: null, wasRunning: false, choices: {}, revised: '' };
const TA_TABS = [['rank', 'Ranking'], ['ideas', 'Text ideas'], ['comp', 'Competitor patterns'], ['policy', 'Policy review'], ['gemini', 'Outside AI'], ['export', 'Export']];
const DA_TABS = [['summary', 'Summary'], ['fix', 'Corrections'], ['revised', 'Revised description'], ['chapters', 'Chapters'], ['keywords', 'Keywords & accuracy'],
  ['comp', 'Competitors'], ['policy', 'Policy review'], ['gemini', 'Outside AI'], ['export', 'Export']];
const COMP_LABELS = [['clarity', 'Clarity & focal point'], ['colour', 'Colour & contrast'], ['text', 'Text & mobile readability'], ['niche', 'Fit with top performers'],
  ['alignment', 'Matches title & video'], ['curiosity', 'Curiosity']];
const tsf = (t) => { t = Math.max(0, Math.round(+t || 0)); const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60; return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`; };
const sc10 = (v) => (v == null ? '—' : (+v).toFixed(1));
const stPill = (s) => `<span class="pst ${ST_CLASS[s] || 'na'}">${esc(s)}</span>`;
const sevCls = (s) => ({ high: 'no', medium: 'warn', low: 'dim' }[s] || 'dim');
const srcLinks = (arr) => (arr || []).map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)}</a> <span class="dim">(checked ${esc(s.checked)})</span>`).join('<br>');

function taPolicyTable(rows) {
  return `<div class="tbl-wrap" style="max-height:none"><table><tr><th>Area</th><th>Status</th><th>Explanation & official sources</th><th>Corrections / missing info</th></tr>
    ${rows.map((r) => `<tr><td><b>${esc(r.group)}</b><div class="dim">${esc(r.title)}</div></td><td>${stPill(r.status)}</td>
      <td>${esc(r.explanation)}${(r.evidence || []).filter((e) => e && e.excerpt).map((e) => `<div class="dim">“…${esc(e.excerpt)}…” — ${esc(e.channel)}, “${esc(e.title)}”</div>`).join('')}
        ${(r.subChecks || []).map((s) => `<div class="mt">↳ <b>${esc(s.title)}</b> ${stPill(s.status)}<div class="dim">${esc(s.explanation)}</div></div>`).join('')}
        <div class="mt">${srcLinks(r.sources)}</div></td>
      <td>${(r.corrections || []).map((c) => `<div>• ${esc(c)}</div>`).join('')}${(r.missing || []).map((m) => `<div class="dim">Missing: ${esc(m)}</div>`).join('')}</td></tr>`).join('')}</table></div>`;
}
function noticeCard(prefix) {
  const N = TA.notice;
  return `<div class="lbl">Got a rejection or warning from YouTube? Paste it here</div>
    <textarea id="${prefix}Notice" rows="3" class="full" placeholder="Paste the full text of the email / YouTube Studio notice…"></textarea>
    <div class="row mt"><button class="btn sm" id="${prefix}NoticeGo">Read the notice</button></div>
    <div id="${prefix}NoticeOut">${N ? noticeHtml(N) : ''}</div>`;
}
function noticeHtml(N) {
  const sec = (t, a) => (a.length ? `<div class="lbl">${t}</div>${a.map((x) => `<div>• ${esc(x)}</div>`).join('')}` : '');
  return `<div class="advice">${N.reasons.length ? 'Reason(s) found: ' + N.reasons.map((r) => `<b>${esc(r.label)}</b> (<a href="${esc(r.source.url)}" target="_blank" rel="noopener">${esc(r.source.name)}</a>)`).join(', ') : 'No known reason found.'}
    ${N.dates.length ? `<div>Dates in the notice: ${N.dates.map(esc).join(', ')}</div>` : ''}<div class="dim">${esc(N.note)}</div></div>
    ${sec('Appeal (if the decision is wrong)', N.steps.appeal)}${sec('Reapply (after fixing)', N.steps.reapply)}${sec('Other routes', N.steps.other)}<div class="mt">${srcLinks(N.sources)}</div>`;
}
function bindNotice(prefix) {
  $(`#${prefix}NoticeGo`).onclick = async () => {
    try { TA.notice = await api('/api/policy/notice', { method: 'POST', body: { text: $(`#${prefix}Notice`).value } }); $(`#${prefix}NoticeOut`).innerHTML = noticeHtml(TA.notice); }
    catch (e) { toast(e.message, true); }
  };
}

// ---------------------------------------------------------------- Outside AI (ChatGPT / Claude / Gemini) — your own account, no API key
const AI_SITES = { ChatGPT: 'https://chatgpt.com/', Claude: 'https://claude.ai/new', Gemini: 'https://gemini.google.com/app' };
const AI_REC = { va: ['Gemini'], ta: ['ChatGPT', 'Claude'], da: ['ChatGPT', 'Claude'], seo: ['ChatGPT', 'Claude'],
  cbt: ['ChatGPT', 'Claude'], cbs: ['ChatGPT', 'Claude'], cbn: ['ChatGPT', 'Claude', 'Gemini'] };
const AI_WHY = { va: 'Gemini can watch the whole video file; ChatGPT and Claude can only read the prompt (transcript, shots, captions) — use them for a text-only second opinion.',
  ta: 'ChatGPT and Claude judge images and wording well; attach the thumbnail images with the prompt.',
  da: 'ChatGPT and Claude are strong editors; the prompt contains the transcript, so no file upload is needed.',
  seo: 'ChatGPT and Claude are strong at titles and keywords; the prompt carries all the evidence.',
  cbt: 'ChatGPT and Claude are strong at titles and competitor patterns; the prompt carries the competitor data.',
  cbs: 'ChatGPT and Claude are strong at long-form script analysis; the prompt carries competitor script excerpts.',
  cbn: 'Attach your thumbnail images with the prompt — all three can read images; Gemini also works well.' };
function aiName(key) { const v = view('outsideai'); return v[key] || AI_REC[key][0]; }
function aiBar(key) {
  const cur = aiName(key);
  return `<div class="ai-bar"><span class="dim">Use:</span>${Object.keys(AI_SITES).map((a) => `<button class="ai-chip ${a === cur ? 'on' : ''}" data-aipick="${key}" data-ai="${a}">${a}${AI_REC[key].includes(a) ? ' ★' : ''}</button>`).join('')}
    <a class="btn sm" href="${AI_SITES[cur]}" target="_blank" rel="noopener">Open ${cur} ↗</a></div>
    <div class="dim">★ recommended for this step — ${esc(AI_WHY[key])} Any of the three works; the tool checks the answer the same way.</div>`;
}
function bindAiBar(rerender) { $$('[data-aipick]').forEach((b) => b.onclick = () => { view('outsideai')[b.dataset.aipick] = b.dataset.ai; rerender(); }); }
const aiOf = (G, key) => (G && G.ai) || aiName(key);

// ---------------------------------------------------------------- shared project picker
function sharedPid(page) {
  const v = view(page);
  if (!v.pid) v.pid = view('video').pid || ['thumbanalyzer', 'description', 'seo', 'schedule', 'final'].map((x) => view(x).pid).find(Boolean) || null;
  return v.pid;
}
function setSharedPid(pid) { ['video', 'thumbanalyzer', 'description', 'seo', 'schedule', 'final'].forEach((p) => { view(p).pid = pid; }); }
function projectPicker(page, st) {
  const pid = sharedPid(page);
  const opts = VA.projects.map((p) => `<option value="${p.id}" ${p.id === pid ? 'selected' : ''}>${esc(p.name || 'Untitled')} — ${esc(p.title || 'no title')}</option>`).join('');
  const P = st?.project || {};
  const refs = (P.refs?.keys || []).length;
  const chk = (ok, label, hint) => `<div><b class="${ok ? 'yes' : 'dim'}">${ok ? '✓' : '○'} ${label}</b><div class="dim">${hint}</div></div>`;
  return `<div class="card"><div class="row sp"><div class="row"><span class="lbl" style="margin:0">Video project</span>
      <select id="taPid" style="min-width:320px">${opts || '<option value="">— no projects yet —</option>'}</select>
      <a class="btn sm" href="#video" id="taEditInputs">Edit title, script, video & references →</a></div>
      <div class="row"><button class="btn primary" id="taRun" ${!pid ? 'disabled' : ''}>${page === 'thumbanalyzer' ? (TA.rep ? 'Re-check thumbnails' : 'Analyse thumbnails') : (DA.rep ? 'Re-check description' : 'Analyse description')}</button></div></div>
    ${pid && st ? `<div class="sys mt">${chk(!!P.title, 'Title', esc(P.title || 'add it on the Video Analyzer page'))}
      ${chk(!!(P.script || '').trim(), 'Script', (P.script || '').trim() ? `${(P.script || '').split(/\s+/).length} words` : 'optional, helps check claims')}
      ${chk(st.hasVideoReport, 'Video analysed', st.hasVideoReport ? 'narration & frames available for alignment and chapters' : 'run the Video Analyzer first for timestamps')}
      ${chk(refs > 0, 'Reference channels', refs ? `${refs} selected (${esc(P.refs.mode || 'single')} mode)` : 'select on the Video Analyzer page')}
      ${chk(!!P.ownKey, 'Your channel', P.ownKey ? 'selected — repetitive-content checks across your uploads' : 'optional')}</div>` : ''}
    <div id="taProg"></div></div>`;
}
function bindPicker(page, reload) {
  $('#taPid') && ($('#taPid').onchange = (e) => { setSharedPid(e.target.value || null); reload(); });
  $('#taEditInputs') && ($('#taEditInputs').onclick = () => { view('video').pid = sharedPid(page); view('video').mode = 'setup'; });
}
function jobFor(type, pid) { return (S.status?.jobs || []).find((j) => j.type === type && j.projectId === pid && ['pending', 'running'].includes(j.status)); }
function progHtml(job, lastType, pid) {
  if (!job) {
    const last = (S.status?.jobs || []).find((j) => j.type === lastType && j.projectId === pid);
    return last?.status === 'error' ? `<div class="advice" style="border-color:var(--red)"><b>Stopped:</b> ${esc((last.errors || []).join(' '))}</div>` : '';
  }
  const pr = job.progress?.analysis || {};
  return `<div class="mt"><div class="row sp"><span>${esc(pr.stage || 'Starting')}</span><span class="dim">${Math.round(pr.done || 0)}%
    <button class="btn sm" data-cancel="${job.id}">Cancel</button></span></div><div class="bar"><i style="width:${pr.done || 0}%"></i></div></div>`;
}

// ================================================================ Thumbnail Analyzer
async function pageThumbAnalyzer() {
  const body = $('#pageBody');
  await vaLoadProjects();
  const pid = sharedPid('thumbanalyzer');
  if (pid && !VA.projects.some((p) => p.id === pid)) setSharedPid(null);
  TA.pid = sharedPid('thumbanalyzer');
  if (!VA.projects.length) {
    body.innerHTML = `<div class="card"><h3><span class="d"></span>Start on the Video Analyzer page</h3><p>Create a video project there (title, script, finished video, reference channels). This page uses the same project.</p><a class="btn primary" href="#video">Open Video Analyzer</a></div>`;
    return;
  }
  if (!TA.pid) { setSharedPid(VA.projects[0].id); TA.pid = VA.projects[0].id; }
  try { TA.st = await api(`/api/ta/projects/${TA.pid}`); } catch (e) { TA.st = null; }
  TA.rep = null;
  if (TA.st?.reports?.length) { try { TA.rep = await api(`/api/ta/projects/${TA.pid}/report`); } catch (e) { TA.rep = null; } }
  body.innerHTML = `${projectPicker('thumbanalyzer', TA.st)}${taOptionsCard()}<div id="taReport"></div>`;
  bindPicker('thumbanalyzer', pageThumbAnalyzer);
  $('#taRun').onclick = taRun;
  taBindOptions();
  taTick();
  if (TA.rep) taReport();
}
function taOptionsCard() {
  const opts = TA.st?.options || [];
  const ocr = TA.st?.ocr;
  return `<div class="card"><h3><span class="d"></span>Thumbnail options <span class="dim">(${opts.length} of 10)</span></h3>
    <p class="sub">Upload 1–10 options for this video (JPG / PNG, ideally 1280×720). Tick the one you'd pick — it goes through exactly the same checks as the tool's recommendation.</p>
    ${isLite() ? `<div class="advice">Lite mode: this PC only measures light picture properties (brightness, contrast, colour, layout). After “Analyse”, open the <b>Outside AI</b> tab — ChatGPT or Claude reads the text, faces and readability, and the ranking is rebuilt with its reading.</div>`
      : ocr && ocr !== 'rapidocr' ? `<div class="advice" style="border-color:var(--amber)">Text reader: ${esc(ocr)} — run start-windows again to install RapidOCR for accurate thumbnail text.</div>` : ''}
    <label class="drop" id="taDrop">Drop images here or click to choose<input type="file" id="taFiles" accept="image/*" multiple hidden></label>
    <div class="ta-grid mt">${opts.map((o) => `<div class="ta-opt ${o.selected ? 'sel' : ''}"><img src="/api/ta/projects/${TA.pid}/img/${o.id}?t=${Math.round(o.addedAt)}" alt="">
      <input value="${esc(o.name)}" data-oname="${o.id}" class="full" style="margin-top:6px">
      <div class="row sp mt"><label class="chk"><input type="radio" name="taSel" data-osel="${o.id}" ${o.selected ? 'checked' : ''}> My pick</label>
        <button class="btn sm danger" data-odel="${o.id}">Remove</button></div><div class="dim">${o.width}×${o.height}</div></div>`).join('')}</div></div>`;
}
function taBindOptions() {
  const up = async (files) => {
    for (const f of files) {
      try {
        const r = await fetch(`/api/ta/projects/${TA.pid}/thumbs?name=${encodeURIComponent(f.name)}`, { method: 'POST', body: f });
        const j = await r.json();
        if (!r.ok) throw new Error(j.detail || 'Upload failed');
        TA.st.options = j.options;
      } catch (e) { toast(e.message, true); break; }
    }
    pageThumbAnalyzer();
  };
  const drop = $('#taDrop');
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); up([...e.dataTransfer.files]); };
  $('#taFiles').onchange = (e) => up([...e.target.files]);
  $$('[data-oname]').forEach((el) => el.onchange = () => api(`/api/ta/projects/${TA.pid}/thumbs/${el.dataset.oname}`, { method: 'POST', body: { name: el.value } }).catch((e) => toast(e.message, true)));
  $$('[data-osel]').forEach((el) => el.onchange = async () => { await api(`/api/ta/projects/${TA.pid}/thumbs/${el.dataset.osel}`, { method: 'POST', body: { selected: true } }); pageThumbAnalyzer(); });
  $$('[data-odel]').forEach((b) => b.onclick = async () => { await api(`/api/ta/projects/${TA.pid}/thumbs/${b.dataset.odel}`, { method: 'DELETE' }); pageThumbAnalyzer(); });
}
async function taRun() {
  try { await api(`/api/ta/projects/${TA.pid}/run`, { method: 'POST' }); toast('Thumbnail analysis started'); TA.wasRunning = true; await poll(); }
  catch (e) { toast(e.message, true); }
}
function taTick() {
  if (S.page !== 'thumbanalyzer' || !TA.pid) return;
  const job = jobFor('thumb_analyze', TA.pid);
  const el = $('#taProg');
  if (el) { el.innerHTML = progHtml(job, 'thumb_analyze', TA.pid); $$('[data-cancel]', el).forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }); poll(); }); }
  if ($('#taRun')) $('#taRun').disabled = !!job;
  if (TA.wasRunning && !job) {
    TA.wasRunning = false;
    const last = (S.status?.jobs || []).find((j) => j.type === 'thumb_analyze' && j.projectId === TA.pid);
    if (last?.status === 'done') { toast('Thumbnail analysis finished'); view('thumbanalyzer').tab = 'rank'; pageThumbAnalyzer(); }
  }
  if (job) TA.wasRunning = true;
}
const optImg = (o) => `/api/ta/projects/${TA.pid}/img/${o.id}`;
function taReport() {
  const v = view('thumbanalyzer');
  const tab = TA_TABS.some(([k]) => k === v.tab) ? v.tab : 'rank';
  const R = TA.rep;
  const V = R.verdict;
  $('#taReport').innerHTML = `<div class="card">
    <div class="ta-verdict ${V.recommended ? 'good' : 'none'}"><div class="big">${esc(V.text)}</div>${(V.why || []).map((w) => `<div>• ${esc(w)}</div>`).join('')}
      ${V.selectedNote ? `<div class="mt">${esc(V.selectedNote)}</div>` : ''}</div>
    <div class="dim mt">${esc(R.disclaimer)} · analysed ${new Date(R.createdAt * 1000).toLocaleString()} in ${R.seconds}s ·
      ${R.coverage.competitors} competitor thumbnails · ${R.lite ? `Lite mode · text, faces & defects read by: ${esc(R.lite.ai || 'not yet — Outside AI tab')}` : `${R.coverage.frames} video frames · OCR: ${esc(R.coverage.ocr)} · faces: ${esc(R.coverage.faces)} · local AI: ${esc(R.coverage.vision || 'off')}`}</div>
    ${R.verdict.pendingAI ? `<div class="row mt"><button class="btn primary" id="taGoAI">Open Outside AI → let ChatGPT / Claude read the thumbnails</button></div>` : ''}
    <div class="ctabs mt">${TA_TABS.map(([k, l]) => `<button data-ttab="${k}" class="${k === tab ? 'on' : ''}">${l}${k === 'ideas' ? `<small>${(R.textIdeas || []).length}</small>` : ''}</button>`).join('')}</div><div id="taTab"></div></div>`;
  $$('[data-ttab]').forEach((b) => b.onclick = () => { v.tab = b.dataset.ttab; taReport(); });
  $('#taGoAI') && ($('#taGoAI').onclick = () => { v.tab = 'gemini'; taReport(); });
  ({ rank: taRank, ideas: taIdeas, comp: taComp, policy: taPolicy, gemini: taGemini, export: taExport }[tab])();
}
function taRank() {
  const R = TA.rep;
  const G = TA.st?.gemini;
  const gr = Object.fromEntries((G?.thumbnails || []).map((t) => [t.id, t]));
  $('#taTab').innerHTML = R.options.map((o) => {
    const c = o.components;
    const t = o.features.text || {};
    const al = o.alignment;
    const g = gr[o.id];
    const byCat = (cat) => o.findings.filter((f) => f.category === cat);
    const fl = (arr) => arr.map((f) => `<div class="ta-f"><span class="${sevCls(f.severity)}">●</span> <b>${esc(f.title)}</b>${f.confidence === 'low' ? ' <span class="dim">(low confidence)</span>' : ''}
      <div class="dim">${esc(f.explanation)}</div>${f.suggestion ? `<div>→ ${esc(f.suggestion)}</div>` : ''}</div>`).join('');
    return `<div class="ta-card ${R.verdict.recommended === o.id ? 'rec' : ''}">
      <div class="ta-head"><img src="${optImg(o)}" alt=""><div style="flex:1">
        <div class="row sp"><div><span class="ta-rank">#${o.rank}</span> <b style="font:800 18px Urbanist">${esc(o.name)}</b>${o.selected ? ' <span class="st ok">your pick</span>' : ''}${R.verdict.recommended === o.id ? ' <span class="st ok">recommended</span>' : ''}</div>
          <div style="font:800 34px Urbanist;color:${scoreCol(o.overall)}">${sc10(o.overall)}<span style="font-size:15px;color:var(--dim)"> / 10</span></div></div>
        <div>Policy: ${stPill(o.worstStatus)} ${o.blockers.length ? `<span class="no">Not recommended: ${esc(o.blockers.join('; '))}</span>` : '<span class="yes">passed every check</span>'}</div>
        <div class="dim">Text read${t.fromAI ? ` by ${esc(R.lite?.ai || 'AI')}` : R.lite ? ' (waiting for your outside AI)' : ''}: “${esc(t.text || '(no text)')}”${t.words ? ` · ${t.words} words · phone test: ${t.mobile_small == null ? '—' : (t.fromAI ? ({ 1: 'readable', 0.6: 'partly readable', 0.3: 'not readable' }[t.mobile_small] || '—') + ' at phone size (AI)' : Math.round(t.mobile_small * 100) + '% readable at 168×94')}` : ''}</div>
        ${g ? `<div class="dim">${esc(aiOf(G, 'ta'))}: ${g.ratings.overall ?? '—'}/10${g.misleading && g.misleading !== 'no' ? ` · misleading: ${esc(g.misleading)}` : ''}</div>` : ''}
        <div class="ta-comps">${COMP_LABELS.map(([k, l]) => `<div><div class="dim">${l}</div><b style="color:${scoreCol(c[k])}">${sc10(c[k])}</b>${scoreBar(c[k])}</div>`).join('')}</div>
        ${o.aboveNext?.length ? `<div class="mt"><b>Why it ranks above #${o.rank + 1}:</b> ${esc(o.aboveNext.join('; '))}</div>` : ''}
        ${o.belowPrev?.length ? `<div><b>Why it ranks below #${o.rank - 1}:</b> ${esc(o.belowPrev.join('; '))}</div>` : ''}</div></div>
      <div class="ta-cols">
        <div><div class="lbl">Design problems</div>${fl(byCat('design')) || '<div class="dim">None found.</div>'}</div>
        <div><div class="lbl">Alignment with title & video</div>${fl(byCat('alignment'))}
          ${al.supported.map((s) => `<div>✓ “${esc(s.what)}” — ${esc(s.where)}${s.times.length ? ' at ' + s.times.map(tsf).join(', ') : ''}</div>`).join('')}
          ${al.unsupported.map((u) => `<div class="${u.claim ? 'no' : 'dim'}">✗ “${esc(u.what)}” — not found in the video${u.inTitle ? ' (it is in the title)' : ''}</div>`).join('')}
          ${al.frameMatches.length ? `<div class="mt dim">Closest frames of the video:</div><div class="row">${al.frameMatches.map((m) => `<div style="text-align:center"><img class="thumb-mini" src="/api/va/projects/${TA.pid}/file?p=${encodeURIComponent(m.frame)}"><span class="dim">${tsf(m.time)} · ${Math.round(m.similarity * 100)}%</span></div>`).join('')}</div>` : ''}
          ${(al.notes || []).length ? `<div class="mt dim">${R.lite?.ai ? esc(R.lite.ai) : 'Local AI'} saw: ${al.notes.map((n) => `${esc(n.object)}${n.said.length ? ' ✓ said at ' + n.said.map(tsf).join(', ') : n.seenInFrames ? ' ✓ seen in the video' : ' — not found'}`).join(' · ')}</div>` : ''}
          ${!al.assessed.narration ? '<div class="dim">Run the Video Analyzer to check against narration & frames.</div>' : ''}</div>
        <div><div class="lbl">vs top performers in your niche</div>${(o.nicheDetail || []).length ? `<table class="mini"><tr><th>Measure</th><th>Yours</th><th>Top</th><th></th></tr>
          ${o.nicheDetail.slice().sort((a, b) => Math.abs(b.rho || 0) - Math.abs(a.rho || 0)).slice(0, 9).map((d) => `<tr><td>${esc(d.label)}</td><td class="n">${fmtFeat(d.mine, d.unit)}</td>
            <td class="n dim">${d.topShare != null ? Math.round(d.topShare * 100) + '% use' : fmtFeat(d.q1, d.unit) + '–' + fmtFeat(d.q3, d.unit)}</td><td class="n" style="color:${scoreCol(d.score)}">${d.score}</td></tr>`).join('')}</table>` : '<div class="dim">Select reference channels to compare.</div>'}
          ${(o.suggestions || []).length ? `<div class="lbl">Better wording for this one</div>${o.suggestions.map(ideaHtml).join('')}` : ''}</div></div></div>`;
  }).join('');
}
function fmtFeat(v, unit) {
  if (v == null) return '—';
  if (unit === 'yes/no') return v >= 0.5 ? 'yes' : 'no';
  if (String(unit).startsWith('share')) return Math.round(v * 100) + '%';
  return Math.abs(v) >= 10 ? Math.round(v) : (+v).toFixed(2).replace(/\.?0+$/, '');
}
function ideaHtml(s) {
  const c = s.check;
  return `<div class="ta-idea ${c.ok ? 'ok' : ''}"><div class="row sp"><b>${esc(s.text)}</b><span class="dim">${esc(s.source || '')}</span></div>
    <div class="dim">${esc(c.explanation)}</div>${s.aiWhy || s.why ? `<div class="dim">Why (${s.aiWhy ? 'local AI' : esc(s.source || 'outside AI')}): ${esc(s.aiWhy || s.why)}</div>` : ''}</div>`;
}
function taIdeas() {
  const R = TA.rep;
  const G = TA.st?.gemini;
  $('#taTab').innerHTML = `<div class="advice">Every idea is checked: phone readability (≤5 words), whether it repeats the title, curiosity, spelling, numbers and words the video actually says (with timestamps),
    sensational wording, and that it isn't a copy of a competitor's text. ✓ = passed. Keep claims accurate — the goal is curiosity the video pays off.</div>
    <div class="lbl">Ideas from your video${R.coverage.text ? ` + local AI (${esc(R.coverage.text)})` : ''}</div>${(R.textIdeas || []).map(ideaHtml).join('') || '<div class="dim">No ideas (run the Video Analyzer for the narration, or install a local AI text model).</div>'}
    ${G?.textIdeas?.length ? `<div class="lbl">${esc(aiOf(G, 'ta'))}'s ideas (checked by the tool)</div>${G.textIdeas.map((s) => ideaHtml({ ...s, source: aiOf(G, 'ta') })).join('')}` : ''}`;
}
function taComp() {
  const N = TA.rep.niche;
  if (!N) { $('#taTab').innerHTML = '<div class="advice">Select reference channels on the Video Analyzer page (single or multiple), then re-check.</div>'; return; }
  $('#taTab').innerHTML = `<div class="advice">${N.measured} thumbnails measured from ${esc(N.channels.join(', '))}. “Top performers” = videos with at least ${N.threshold}× their own channel's median views (${N.nTop} videos; ${N.nRest} others).
    Views depend on much more than the thumbnail — these are patterns to learn from, not proof, and nothing here should be copied.</div>
    ${N.observations.map((c) => `<div class="lbl">${esc(c.label)}</div>${c.items.map((i) => `<div>• ${esc(i.text)} <span class="dim">— ${esc(i.link)}</span></div>`).join('')}`).join('')}
    <div class="lbl">Top-performing competitor thumbnails</div><div class="ta-grid">${N.examples.map((x) => `<div class="ta-opt"><a href="https://www.youtube.com/watch?v=${esc(x.videoId)}" target="_blank" rel="noopener"><img src="/api/ta/comp/${esc(x.videoId)}" alt=""></a>
      <div><b>${esc(x.title)}</b></div><div class="dim">${esc(x.channel)} · ${num(x.views)} views · ${x.outlier.toFixed(1)}× channel median</div><div class="dim">Text: “${esc(x.text || '—')}”</div></div>`).join('')}</div>`;
}
function taPolicy() {
  const R = TA.rep;
  const v = view('thumbanalyzer');
  const o = R.options.find((x) => x.id === v.polOpt) || R.options.find((x) => x.selected) || R.options[0];
  $('#taTab').innerHTML = `<div class="row"><span class="dim">Thumbnail:</span><div class="seg">${R.options.map((x) => `<button data-pol="${x.id}" class="${x.id === o.id ? 'on' : ''}">${esc(x.name)}</button>`).join('')}</div></div>
    <p class="dim">Design problems, alignment problems, YPP risk, ad suitability and copyright are kept separate. A weak design is never a policy violation by itself, and a high design score never overrides a policy concern.
    A thumbnail alone can't settle channel-level questions — those checks say what's missing. Only YouTube can confirm a violation.</p>
    <div class="lbl">YouTube Partner Program — five review groups</div>${taPolicyTable(o.policy.rows)}
    <div class="lbl">Ad suitability</div>${taPolicyTable(o.policy.adRows)}
    <div class="lbl">Copyright</div>${taPolicyTable(o.policy.copyrightRows)}
    <div class="lbl">Rules the tool follows</div><div class="dim">Never advises hiding AI use · no “under 10 seconds is safe” · no invented length/word-count/upload rules · watermarks, disclaimers or voiceover are not automatic protection · deleting a video doesn't remove a strike · consistent branding is not repetitive content.</div>
    <div class="lbl">Appeal or reapply</div><div class="advice">${R.appeal.points.map((x) => `<div>• ${esc(x)}</div>`).join('')}<div class="mt">${srcLinks(R.appeal.sources)}</div></div>
    ${noticeCard('ta')}`;
  $$('[data-pol]').forEach((b) => b.onclick = () => { v.polOpt = b.dataset.pol; taPolicy(); });
  bindNotice('ta');
}
function taGemini() {
  const G = TA.st?.gemini;
  const R = TA.rep;
  const A = aiName('ta'), GA = aiOf(G, 'ta');
  $('#taTab').innerHTML = `<div class="advice">${isLite() ? 'Lite mode: your AI is the text reader, face detector and visual reviewer. It reads every thumbnail; the tool then re-scores and re-ranks them with the same rules as the full version (policy, title match, niche patterns).' : 'A second opinion from your own AI account (ChatGPT, Claude or Gemini) — no API key, nothing automated on your account.'} The AI's text ideas go through the same checks as the tool's, and the tool's policy statuses still apply.</div>
    ${aiBar('ta')}
    <div class="va-steps mt">
      <div><b>1 · Copy the prompt</b><div class="dim">Has the title, opening narration, the text the tool read on each thumbnail, and your niche's patterns.</div>
        <div class="row mt"><button class="btn sm primary" id="tgCopy">Copy prompt</button><button class="btn sm" id="tgShow">Show</button></div><textarea id="tgPrompt" rows="8" class="full mt" readonly style="display:none"></textarea></div>
      <div><b>2 · Attach the thumbnails in this order in ${esc(A)}</b>${R.options.map((o, i) => `<div>T${i + 1} = <b>${esc(o.name)}</b> <a href="${optImg(o)}" download="T${i + 1}_${esc(o.name)}.jpg">download</a></div>`).join('')}</div>
      <div><b>3 · Paste ${esc(A)}'s answer</b><textarea id="tgAnswer" rows="6" class="full mt" placeholder="Paste here…"></textarea>
        <div class="row mt"><button class="btn sm primary" id="tgImport">Import answer</button>${G ? '<button class="btn sm danger" id="tgDel">Remove</button>' : ''}</div></div></div>
    ${G ? `<div class="lbl">${esc(GA)}'s view · imported ${new Date(G.importedAt * 1000).toLocaleString()}</div>
      <div class="advice">${G.pickNone ? `${esc(GA)} recommends none of these.` : G.pick ? `${esc(GA)}'s pick: <b>${esc((R.options.find((o) => o.id === G.pick) || {}).name || '?')}</b>` : ''} ${esc(G.pickWhy || '')}</div>
      ${(G.warnings || []).map((w) => `<div class="no">⚠ ${esc(w)}</div>`).join('')}
      <div class="tbl-wrap"><table><tr><th>Thumbnail</th><th>Tool</th><th>${esc(GA)} overall</th><th>Clarity</th><th>Text</th><th>Emotion</th><th>Curiosity</th><th>Title fit</th><th>Weaknesses & fixes</th></tr>
      ${G.thumbnails.map((t) => { const o = R.options.find((x) => x.id === t.id) || {}; const r = t.ratings; return `<tr><td>${esc(t.name)}</td><td class="n">${sc10(o.overall)}</td><td class="n"><b>${r.overall ?? '—'}</b></td>
        <td class="n">${r.clarity ?? '—'}</td><td class="n">${r.text ?? '—'}</td><td class="n">${r.emotion ?? '—'}</td><td class="n">${r.curiosity ?? '—'}</td><td class="n">${r.titleFit ?? '—'}</td>
        <td>${t.weaknesses.map((w) => `<div>• ${esc(w)}</div>`).join('')}${t.defects.map((w) => `<div class="no">• ${esc(w)}</div>`).join('')}${t.fixes.map((w) => `<div class="yes">→ ${esc(w)}</div>`).join('')}</td></tr>`; }).join('')}</table></div>
      <div class="dim">${esc(GA)}'s ratings are its editorial judgement, not CTR predictions.</div>` : ''}`;
  bindAiBar(taGemini);
  const getP = async () => { const r = await api(`/api/ta/projects/${TA.pid}/gemini/prompt`); $('#tgPrompt').value = r.prompt; return r.prompt; };
  $('#tgCopy').onclick = async () => { try { const p = await getP(); await navigator.clipboard.writeText(p); toast('Prompt copied'); } catch (e) { $('#tgPrompt').style.display = ''; $('#tgPrompt').select(); toast('Copy blocked — the prompt is selected below, press Ctrl+C', true); } };
  $('#tgShow').onclick = async () => { await getP(); $('#tgPrompt').style.display = $('#tgPrompt').style.display === 'none' ? '' : 'none'; };
  $('#tgImport').onclick = async () => {
    try {
      const r = await api(`/api/ta/projects/${TA.pid}/gemini/import`, { method: 'POST', body: { text: $('#tgAnswer').value, ai: aiName('ta') } });
      if (r.report) { TA.rep = r.report; delete r.report; }
      TA.st.gemini = r; toast(isLite() ? `Ranking rebuilt with ${aiName('ta')}'s reading` : `Imported ${aiName('ta')}'s view`);
      if (isLite()) view('thumbanalyzer').tab = 'rank';
      taReport();
    }
    catch (e) { toast(e.message, true); }
  };
  $('#tgDel') && ($('#tgDel').onclick = async () => { await api(`/api/ta/projects/${TA.pid}/gemini`, { method: 'DELETE' }); TA.st.gemini = null; taReport(); });
}
function taExport() {
  const b = (fmt, l, d) => `<div class="row sp mt"><div><b>${l}</b><div class="dim">${d}</div></div><button class="btn" data-texp="${fmt}">Download</button></div>`;
  $('#taTab').innerHTML = b('html', 'Report (HTML)', 'Ranking with images, problems, alignment, text ideas, competitor patterns and policy review — Print → Save as PDF for a PDF.') +
    b('json', 'Full data (JSON)', 'Everything, for the Final Output page or other tools.');
  $$('[data-texp]').forEach((x) => x.onclick = () => download(`/api/ta/projects/${TA.pid}/export?fmt=${x.dataset.texp}&version=${TA.rep.versionId}`, null, `thumbnail_analysis.${x.dataset.texp}`));
}

// ================================================================ Description Analyzer
async function pageDescription() {
  const body = $('#pageBody');
  await vaLoadProjects();
  const pid = sharedPid('description');
  if (pid && !VA.projects.some((p) => p.id === pid)) setSharedPid(null);
  if (!VA.projects.length) {
    body.innerHTML = `<div class="card"><h3><span class="d"></span>Start on the Video Analyzer page</h3><p>Create a video project there first. This page uses the same project (title, script, video, reference channels).</p><a class="btn primary" href="#video">Open Video Analyzer</a></div>`;
    return;
  }
  if (!sharedPid('description')) setSharedPid(VA.projects[0].id);
  DA.pid = sharedPid('description');
  try { DA.st = await api(`/api/da/projects/${DA.pid}`); } catch (e) { DA.st = null; }
  DA.rep = null;
  if (DA.st?.reports?.length) { try { DA.rep = await api(`/api/da/projects/${DA.pid}/report`); } catch (e) { DA.rep = null; } }
  DA.choices = {}; DA.revised = '';
  const P = DA.st?.project || {};
  const ctx = P.ctx || {};
  const yn = (k, label, hint) => `<div>${label}<br><select data-dctx="${k}"><option value="" ${ctx[k] == null ? 'selected' : ''}>Not sure</option><option value="yes" ${ctx[k] === true ? 'selected' : ''}>Yes</option><option value="no" ${ctx[k] === false ? 'selected' : ''}>No</option></select><div class="dim">${hint}</div></div>`;
  body.innerHTML = `${projectPicker('description', DA.st)}
    <div class="card"><h3><span class="d"></span>Description to check</h3>
      <textarea id="daText" rows="12" class="full" placeholder="Paste the description you plan to use…">${esc(P.description || '')}</textarea>
      <div class="row sp"><span class="dim" id="daCount">${(P.description || '').length} characters</span><span class="dim" id="daSaved"></span></div>
      <div class="lbl">True about this video? (used only for disclosures you confirm — nothing is added unless it's true)</div>
      <div class="sys">${yn('dramatized', 'Story is dramatized / fictional', 'names, characters or events made up')}${yn('documentary', 'Educational documentary', 'factual, about real events')}
        ${yn('sponsored', 'Paid promotion / affiliate', 'sponsor, brand deal or affiliate links')}${yn('aiVoice', 'AI voice', 'synthetic narration')}
        <div>AI visuals<br><select data-dvis><option value="" ${!ctx.aiVisuals ? 'selected' : ''}>Not sure</option><option value="none" ${ctx.aiVisuals === 'none' ? 'selected' : ''}>None</option>
          <option value="stylised" ${ctx.aiVisuals === 'stylised' ? 'selected' : ''}>Stylised / clearly not real</option><option value="realistic" ${ctx.aiVisuals === 'realistic' ? 'selected' : ''}>Realistic-looking</option></select></div></div></div>
    <div id="daReport"></div>`;
  bindPicker('description', pageDescription);
  $('#taRun').onclick = daRun;
  let t = null;
  $('#daText').oninput = (e) => {
    $('#daCount').textContent = e.target.value.length + ' characters'; $('#daSaved').textContent = 'Saving…';
    clearTimeout(t); t = setTimeout(async () => { await api('/api/va/projects', { method: 'POST', body: { id: DA.pid, description: e.target.value } }); $('#daSaved').textContent = 'Saved'; }, 600);
  };
  const saveCtx = async () => { const c = { ...(DA.st.project.ctx || {}) };
    $$('[data-dctx]').forEach((s) => { c[s.dataset.dctx] = s.value === 'yes' ? true : s.value === 'no' ? false : null; });
    c.aiVisuals = $('[data-dvis]').value || null; DA.st.project.ctx = c;
    await api('/api/va/projects', { method: 'POST', body: { id: DA.pid, ctx: c } }); toast('Saved — re-check to update the disclosures'); };
  $$('[data-dctx], [data-dvis]').forEach((s) => s.onchange = saveCtx);
  daTick();
  if (DA.rep) daReport();
}
async function daRun() {
  try {
    await api('/api/va/projects', { method: 'POST', body: { id: DA.pid, description: $('#daText').value } });
    await api(`/api/da/projects/${DA.pid}/run`, { method: 'POST' }); toast('Description analysis started'); DA.wasRunning = true; await poll();
  } catch (e) { toast(e.message, true); }
}
function daTick() {
  if (S.page !== 'description' || !DA.pid) return;
  const job = jobFor('desc_analyze', DA.pid);
  const el = $('#taProg');
  if (el) { el.innerHTML = progHtml(job, 'desc_analyze', DA.pid); $$('[data-cancel]', el).forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }); poll(); }); }
  if ($('#taRun')) $('#taRun').disabled = !!job;
  if (DA.wasRunning && !job) {
    DA.wasRunning = false;
    const last = (S.status?.jobs || []).find((j) => j.type === 'desc_analyze' && j.projectId === DA.pid);
    if (last?.status === 'done') { toast('Description analysis finished'); view('description').tab = 'summary'; pageDescription(); }
  }
  if (job) DA.wasRunning = true;
}
function daReport() {
  const v = view('description');
  const tab = DA_TABS.some(([k]) => k === v.tab) ? v.tab : 'summary';
  const R = DA.rep;
  $('#daReport').innerHTML = `<div class="card"><div class="dim">Analysed ${new Date(R.createdAt * 1000).toLocaleString()} · narration ${R.coverage.video ? '✓' : '✗'} · script ${R.coverage.script ? '✓' : '✗'} ·
      ${R.coverage.competitors} competitor descriptions · your channel ${R.coverage.own ? '✓' : '✗'} · thumbnail text ${R.coverage.thumbnail ? '✓' : '✗'}${R.aiModel ? ' · local AI ' + esc(R.aiModel) : ''}</div>
    <div class="ctabs mt">${DA_TABS.map(([k, l]) => `<button data-dtab="${k}" class="${k === tab ? 'on' : ''}">${l}${k === 'fix' ? `<small>${R.issues.length}</small>` : ''}</button>`).join('')}</div><div id="daTab"></div></div>`;
  $$('[data-dtab]').forEach((b) => b.onclick = () => { v.tab = b.dataset.dtab; daReport(); });
  ({ summary: daSummary, fix: daFix, revised: daRevised, chapters: daChapters, keywords: daKeywords, comp: daComp, policy: daPolicy, gemini: daGemini, export: daExport }[tab])();
}
const PART_LABEL = { language: 'Grammar & spelling', opening: 'Opening lines', accuracy: 'Accuracy vs the video', keywords: 'Keywords', structure: 'Structure & formatting', chapters: 'Chapters' };
function daSummary() {
  const R = DA.rep, s = R.score;
  const worst = [...R.policy.rows, ...R.policy.adRows, ...R.policy.copyrightRows].reduce((a, r) => (Object.keys(ST_CLASS).indexOf(r.status) < Object.keys(ST_CLASS).indexOf(a) ? r.status : a), 'Not Assessed');
  $('#daTab').innerHTML = `<div class="row sp"><div><div class="dim">Description score (estimated)</div><div style="font:800 46px Urbanist;color:${scoreCol(s.overall)}">${sc10(s.overall)}<span style="font-size:20px;color:var(--dim)"> / 10</span></div>
      <div class="dim">${esc(s.note)}</div></div><div>Policy: ${stPill(worst)}</div></div>
    <div class="tiles mt">${Object.entries(s.parts).map(([k, v]) => `<div class="tile"><div class="k">${PART_LABEL[k]}</div><div class="v" style="color:${scoreCol(v)}">${sc10(v)}</div>${scoreBar(v)}</div>`).join('')}</div>
    <div class="lbl">Opening (shown in search and above “…more”)</div><div class="advice">“${esc(R.opening.text || '—')}”</div>
    ${R.opening.checks.map(([l, m]) => `<div class="${l === 'ok' ? 'yes' : l === 'bad' ? 'no' : 'dim'}">${l === 'ok' ? '✓' : '⚠'} ${esc(m)}</div>`).join('')}
    <div class="lbl">Most important fixes</div>${R.issues.filter((i) => i.severity === 'high').slice(0, 8).map((i) => `<div>• <b>${esc(i.problem)}</b>: “${esc(i.text)}” → ${esc(i.fix)}</div>`).join('') || '<div class="dim">No high-priority problems.</div>'}
    <div class="lbl">Readability</div><div class="dim">${R.readability.words} words · Flesch reading ease ${R.readability.flesch ?? '—'} (60+ is easy to read)</div>
    <p class="dim mt">${esc(R.disclaimerNote)}</p>`;
}
function daFix() {
  const R = DA.rep;
  const sec = { language: 'Grammar & spelling', opening: 'Opening', accuracy: 'Accuracy', keywords: 'Keywords', structure: 'Structure', chapters: 'Chapters' };
  $('#daTab').innerHTML = `<p class="dim">Exact wording, the problem, and a corrected version. Corrections marked “auto” are already applied in the Revised description tab; the others need your decision.</p>
    <div class="tbl-wrap" style="max-height:none"><table><tr><th>Where</th><th>Exact wording</th><th>Problem</th><th>Suggested correction</th></tr>
    ${R.issues.map((i) => `<tr><td><span class="${sevCls(i.severity)}">●</span> ${esc(sec[i.section] || i.section)}${i.line ? `<div class="dim">line ${i.line}</div>` : ''}</td><td><code>${esc(i.text)}</code></td>
      <td>${esc(i.problem)}</td><td>${esc(i.fix)}${i.auto ? ' <span class="st ok">auto</span>' : ''}</td></tr>`).join('') || '<tr><td colspan="4" class="dim">Nothing to fix.</td></tr>'}</table></div>`;
}
async function daRevised() {
  const R = DA.rep;
  const G = DA.st?.gemini;
  const ch = R.chapters;
  const opts = [['original', 'Your opening (corrected)']].concat((R.aiOpenings || []).map((o, i) => [String(i), `Local AI option ${i + 1}${o.ok ? '' : ' ⚠'}`]));
  if (G?.revised) opts.push(['geminiFull', `${aiOf(G, 'da')}'s full rewrite (checked)`]);
  const c = DA.choices;
  const discSel = c.disclosures || R.disclosures.filter((d) => d.default).map((d) => d.id);
  $('#daTab').innerHTML = `<div class="grid2"><div>
      <div class="row sp"><b>Ready to paste</b><div class="row"><button class="btn sm primary" id="daCopy">Copy</button><button class="btn sm" id="daDl">Download .txt</button></div></div>
      <textarea id="daOut" rows="24" class="full mt"></textarea>
      <div class="dim">${(R.issues.filter((i) => !i.auto).length)} correction(s) need your decision — see Corrections. Unsupported claims and copied passages are NOT removed automatically.</div></div>
    <div><div class="lbl">Opening</div>${opts.map(([k, l]) => `<label class="chk" style="display:flex"><input type="radio" name="daOp" value="${k}" ${String(c.opening ?? 'original') === k ? 'checked' : ''}> ${esc(l)}</label>`).join('')}
      ${(R.aiOpenings || []).map((o, i) => `<div class="dim mt">${i + 1}. ${esc(o.text)}${o.problems.length ? ` <span class="no">— ${esc(o.problems.join('; '))}</span>` : ''}</div>`).join('')}
      <div class="lbl">Chapters</div>${[['suggested', `Verified chapters from the ${esc(ch.suggested.source || 'video')}`], ['existing', 'Your chapters (wrong times corrected)'], ['none', 'No chapters']].map(([k, l]) => `<label class="chk" style="display:flex"><input type="radio" name="daCh" value="${k}" ${(c.chapters || '') === k ? 'checked' : ''} ${k === 'suggested' && !ch.suggested.chapters.length ? 'disabled' : ''} ${k === 'existing' && !ch.existing.length ? 'disabled' : ''}> ${l}</label>`).join('')}
      <div class="lbl">Statements you confirm are true</div>${R.disclosures.map((d) => `<label class="chk" style="display:flex;align-items:flex-start"><input type="checkbox" data-disc="${d.id}" ${discSel.includes(d.id) ? 'checked' : ''} ${d.alreadyThere ? 'disabled' : ''}>
        <span><b>${esc(d.label)}</b>${d.alreadyThere ? ' <span class="dim">(already in your description)</span>' : ''}<div class="dim">“${esc(d.wording)}”</div>${d.note ? `<div class="dim">${esc(d.note)}</div>` : ''}</span></label>`).join('')}
      <div class="dim mt">${esc(R.disclaimerNote)}</div></div></div>`;
  const rebuild = async () => {
    const op = $('input[name=daOp]:checked')?.value || 'original';
    c.opening = op;
    c.chapters = $('input[name=daCh]:checked')?.value || undefined;
    c.disclosures = $$('[data-disc]:checked').map((x) => x.dataset.disc);
    if (op === 'geminiFull') { $('#daOut').value = G.revised; return; }
    const body = { opening: op === 'original' ? 'original' : +op, chapters: c.chapters, disclosures: c.disclosures };
    const r = await api(`/api/da/projects/${DA.pid}/revised`, { method: 'POST', body: { choices: body, version: R.versionId } });
    $('#daOut').value = r.text;
  };
  $$('input[name=daOp], input[name=daCh], [data-disc]').forEach((x) => x.onchange = rebuild);
  await rebuild();
  $('#daCopy').onclick = async () => { try { await navigator.clipboard.writeText($('#daOut').value); toast('Copied'); } catch (e) { $('#daOut').select(); toast('Copy blocked — text selected, press Ctrl+C', true); } };
  $('#daDl').onclick = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([$('#daOut').value], { type: 'text/plain' })); a.download = 'description.txt'; a.click(); };
}
function daChapters() {
  const ch = DA.rep.chapters;
  const S_ = ch.suggested;
  $('#daTab').innerHTML = `<div class="grid2"><div><div class="lbl">Suggested chapters (${esc(S_.source || '—')})</div><div class="advice">${esc(S_.note)}</div>
      ${S_.chapters.length ? `<table class="mini mt"><tr><th>Time</th><th>Title</th><th>How it was found</th></tr>${S_.chapters.map((c) => `<tr><td class="n">${c.time == null ? '??:??' : tsf(c.time)}${c.verify ? ' <span class="no">verify</span>' : ''}</td><td>${esc(c.title)}</td><td class="dim">${esc(c.how || '')}</td></tr>`).join('')}</table>
      <div class="row mt"><button class="btn sm primary" id="daChCopy">Copy chapter list</button></div><textarea id="daChText" rows="8" class="full mt" readonly>${esc(ch.pasteText)}</textarea>` : ''}
      <div class="dim mt">YouTube's rules: first chapter at 0:00, at least three, in order, each at least 10 seconds. <a href="https://support.google.com/youtube/answer/9884579" target="_blank" rel="noopener">Video chapters</a></div></div>
    <div><div class="lbl">Your current chapters</div>${ch.rules.map((r) => `<div class="no">✗ ${esc(r)}</div>`).join('')}
      ${ch.existing.length ? `<table class="mini"><tr><th>Time</th><th>Title</th><th>Check</th></tr>${ch.existing.map((c) => `<tr><td class="n">${esc(c.raw)}</td><td>${esc(c.title)}</td>
        <td class="${c.status === 'ok' ? 'yes' : c.status === 'moved' ? 'no' : 'dim'}">${c.status === 'ok' ? '✓' : c.status === 'moved' ? '→ ' + tsf(c.suggested) : '?'} ${esc(c.note)}</td></tr>`).join('')}</table>` : '<div class="dim">No timestamps in the description.</div>'}</div></div>`;
  $('#daChCopy') && ($('#daChCopy').onclick = async () => { try { await navigator.clipboard.writeText($('#daChText').value); toast('Copied'); } catch (e) { $('#daChText').select(); } });
}
function daKeywords() {
  const R = DA.rep;
  $('#daTab').innerHTML = `<div class="grid2"><div><div class="lbl">Main topics of the video (from the narration, weighted against your niche)</div>
      <table class="mini"><tr><th>Term</th><th>In video</th><th>In description</th><th></th></tr>${R.keywords.map((k) => `<tr><td>${esc(k.term)}</td><td class="n">${k.count}</td><td class="n">${k.inDescription}</td>
        <td class="${k.status === 'ok' ? 'yes' : k.status === 'overused' ? 'no' : 'dim'}">${k.status === 'ok' ? '✓ used' : k.status === 'overused' ? 'overused' : 'missing'}${k.inOpening ? ' · in opening' : ''}</td></tr>`).join('') || '<tr><td colspan=4 class="dim">Needs narration or script.</td></tr>'}</table>
      <div class="lbl">Hashtags</div><div>${(R.hashtags.all || []).map((h) => `<span class="st ${(R.hashtags.unrelated || []).includes(h) ? 'no' : 'ok'}">#${esc(h)}</span>`).join(' ') || '<span class="dim">none</span>'}</div>
      <div class="dim">Up to 3 hashtags can show above the title; more than 60 and YouTube ignores all of them. <a href="https://support.google.com/youtube/answer/6390658" target="_blank" rel="noopener">Hashtag rules</a></div></div>
    <div><div class="lbl">Claims in the description, checked against the video</div>${R.claims.map((c) => `<div class="${c.supported ? 'yes' : 'no'}">${c.supported ? '✓' : '✗'} ${esc(c.what)} <span class="dim">(${esc(c.kind)}${c.time != null ? ', said at ' + tsf(c.time) : c.supported ? '' : ', not stated in the video'})</span></div>`).join('') || '<div class="dim">No numbers or names to check.</div>'}
      ${R.offTopic?.length ? `<div class="lbl">Words in the description the video never mentions</div><div class="dim">${R.offTopic.map(esc).join(', ')} (${Math.round(R.offTopicShare * 100)}% of the description's topic words)</div>` : ''}
      ${R.thumbnailText ? `<div class="lbl">Thumbnail text</div><div>“${esc(R.thumbnailText)}” — ${R.thumbInDescription == null ? '' : Math.round(R.thumbInDescription * 100) + '% of its words appear in the description'}</div>` : ''}</div></div>`;
}
function daComp() {
  const C = DA.rep.competitors, st = DA.rep.structure;
  if (!C.model) { $('#daTab').innerHTML = '<div class="advice">Select reference channels (with descriptions) on the Video Analyzer page, then re-check.</div>'; return; }
  $('#daTab').innerHTML = `<div class="advice">${C.videos} descriptions from ${esc(C.channels.join(', '))}. Top performers = at least ${C.model.threshold}× their channel's median views (${C.model.nTop} videos).
    Repeated standard lines (links, social, sponsor boilerplate) are excluded per channel. Descriptions rarely cause views on their own — use these as patterns, never copy text.</div>
    <div class="tbl-wrap mt"><table><tr><th>Pattern</th><th>Yours</th><th>Top performers</th><th>Others</th><th>Link with views</th></tr>
    ${st.norms.map((n) => `<tr><td>${esc(n.label)}</td><td class="n">${fmtFeat(n.mine, n.unit)}</td><td class="n">${n.topShare != null ? Math.round(n.topShare * 100) + '%' : fmtFeat(n.topQ1, n.unit) + '–' + fmtFeat(n.topQ3, n.unit)}</td>
      <td class="n dim">${n.restShare != null ? Math.round(n.restShare * 100) + '%' : fmtFeat(n.restMedian, n.unit)}</td><td class="dim">${n.rho == null ? '—' : (n.rho > 0 ? '+' : '') + n.rho}</td></tr>`).join('')}</table></div>
    <div class="lbl">How top performers open (for reference — don't copy)</div>${C.openings.map((o) => `<div class="mt">“${esc(o.opening)}”<div class="dim">${esc(o.channel)} · ${esc(o.title)} · ${o.outlier}× channel median</div></div>`).join('')}`;
}
function daPolicy() {
  const P = DA.rep.policy;
  $('#daTab').innerHTML = `<p class="dim">A description alone rarely settles video- or channel-level questions — checks say what's missing. Repeated credits and standard channel info are not repetitive content. Only YouTube can confirm a violation.</p>
    <div class="lbl">YouTube Partner Program — five review groups</div>${taPolicyTable(P.rows)}<div class="lbl">Ad suitability</div>${taPolicyTable(P.adRows)}<div class="lbl">Copyright</div>${taPolicyTable(P.copyrightRows)}
    <div class="advice mt">${esc(DA.rep.disclaimerNote)}</div>
    <div class="lbl">Appeal or reapply</div><div class="advice">${DA.rep.appeal.points.map((x) => `<div>• ${esc(x)}</div>`).join('')}<div class="mt">${srcLinks(DA.rep.appeal.sources)}</div></div>${noticeCard('da')}`;
  bindNotice('da');
}
function daGemini() {
  const G = DA.st?.gemini;
  const A = aiName('da'), GA = aiOf(G, 'da');
  $('#daTab').innerHTML = `<div class="advice">Second opinion from your own AI account (ChatGPT, Claude or Gemini). The prompt contains the transcript with timestamps, your description, the verified chapters and what the tool found.
    The AI's rewrite is checked: new links removed, numbers/names the video doesn't state flagged, chapter times replaced by the verified ones.</div>
    ${aiBar('da')}
    <div class="va-steps mt"><div><b>1 · Copy the prompt</b><div class="row mt"><button class="btn sm primary" id="dgCopy">Copy prompt</button><button class="btn sm" id="dgShow">Show</button></div><textarea id="dgPrompt" rows="8" class="full mt" readonly style="display:none"></textarea></div>
      <div><b>2 · Run it in ${esc(A)}</b><div class="dim">Paste the prompt in a new chat and send.</div></div>
      <div><b>3 · Paste ${esc(A)}'s answer</b><textarea id="dgAnswer" rows="6" class="full mt" placeholder="Paste here…"></textarea><div class="row mt"><button class="btn sm primary" id="dgImport">Import answer</button>${G ? '<button class="btn sm danger" id="dgDel">Remove</button>' : ''}</div></div></div>
    ${G ? `<div class="lbl">Checks on ${esc(GA)}'s rewrite</div>${G.problems.map((p) => `<div class="no">⚠ ${esc(p)}</div>`).join('') || '<div class="yes">✓ No problems found.</div>'}
      <div class="lbl">${esc(GA)}'s rewrite (also selectable in Revised description)</div><pre class="ta-pre">${esc(G.revised)}</pre>
      ${G.corrections.length ? `<div class="lbl">${esc(GA)}'s corrections</div>${G.corrections.map((c) => `<div>“${esc(c.original)}” → “${esc(c.corrected)}” <span class="dim">${esc(c.why)}${c.found ? '' : ' (text not found in your description)'}</span></div>`).join('')}` : ''}
      ${G.notes.length ? `<div class="lbl">${esc(GA)}'s notes</div>${G.notes.map((n) => `<div>• ${esc(n)}</div>`).join('')}` : ''}` : ''}`;
  bindAiBar(daGemini);
  const getP = async () => { const r = await api(`/api/da/projects/${DA.pid}/gemini/prompt`); $('#dgPrompt').value = r.prompt; return r.prompt; };
  $('#dgCopy').onclick = async () => { try { const p = await getP(); await navigator.clipboard.writeText(p); toast('Prompt copied'); } catch (e) { $('#dgPrompt').style.display = ''; $('#dgPrompt').select(); toast('Copy blocked — the prompt is selected below, press Ctrl+C', true); } };
  $('#dgShow').onclick = async () => { await getP(); $('#dgPrompt').style.display = $('#dgPrompt').style.display === 'none' ? '' : 'none'; };
  $('#dgImport').onclick = async () => {
    try { DA.st.gemini = await api(`/api/da/projects/${DA.pid}/gemini/import`, { method: 'POST', body: { text: $('#dgAnswer').value, ai: aiName('da') } }); toast(`Imported ${aiName('da')}'s rewrite`); daReport(); }
    catch (e) { toast(e.message, true); }
  };
  $('#dgDel') && ($('#dgDel').onclick = async () => { await api(`/api/da/projects/${DA.pid}/gemini`, { method: 'DELETE' }); DA.st.gemini = null; daReport(); });
}
function daExport() {
  const b = (fmt, l, d) => `<div class="row sp mt"><div><b>${l}</b><div class="dim">${d}</div></div><button class="btn" data-dexp="${fmt}">Download</button></div>`;
  $('#daTab').innerHTML = b('txt', 'Revised description (.txt)', 'Your text with the automatic fixes, verified chapters and confirmed disclosures.') +
    b('html', 'Report (HTML)', 'Corrections, revised description, chapters and policy review — Print → Save as PDF for a PDF.') + b('json', 'Full data (JSON)', 'Everything, for the Final Output page.');
  $$('[data-dexp]').forEach((x) => x.onclick = () => download(`/api/da/projects/${DA.pid}/export?fmt=${x.dataset.dexp}&version=${DA.rep.versionId}`, null, `description_analysis.${x.dataset.dexp}`));
}
function taTickAll() { taTick(); daTick(); }
