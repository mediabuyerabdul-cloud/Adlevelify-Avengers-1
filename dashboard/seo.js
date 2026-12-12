/* Adlevelify Avenger 1 — Phase 3 SEO Analyzer + Final Phase · Final Output. Uses the Video Analyzer's projects. */
const SEO = { st: null, rep: null, pid: null, wasRunning: false, custom: [] };
const FO = { F: null, pid: null, wasRunning: false, list: null, filt: { q: '', analyzer: '', priority: '', category: '', status: '' } };
const SEO_TABS = [['package', 'SEO package'], ['keywords', 'Keywords'], ['titles', 'Titles'], ['competitors', 'Competitor research'], ['meta', 'Description, chapters & tags'],
  ['consistency', 'Consistency & issues'], ['gemini', 'Outside AI'], ['export', 'Export']];
const FO_TABS = [['overview', 'Overview'], ['package', 'Upload package'], ['issues', 'Issues'], ['policy', 'Policy review'], ['preview', 'Preview'],
  ['competitors', 'Competitors & scoring'], ['history', 'History'], ['notes', 'Notes & evidence'], ['export', 'Export']];
const copyBtn = (id, label = 'Copy') => `<button class="btn sm" data-copy="${id}">${label}</button>`;
function bindCopy(root = document) {
  $$('[data-copy]', root).forEach((b) => b.onclick = async () => {
    const el = document.getElementById(b.dataset.copy); const v = el.value != null ? el.value : el.innerText;
    try { await navigator.clipboard.writeText(v); toast('Copied'); } catch (e) { if (el.select) el.select(); toast('Copy blocked — text selected, press Ctrl+C', true); }
  });
}
const intentCls = (i) => ({ high: 'yes', medium: 'warn', low: 'dim' }[i] || 'dim');

// ================================================================ SEO Analyzer
async function pageSEO() {
  const body = $('#pageBody');
  await vaLoadProjects();
  if (!VA.projects.length) { body.innerHTML = `<div class="card"><h3><span class="d"></span>Start on the Video Analyzer page</h3><p>Create a video project there first.</p><a class="btn primary" href="#video">Open Video Analyzer</a></div>`; return; }
  if (!sharedPid('seo') || !VA.projects.some((p) => p.id === sharedPid('seo'))) setSharedPid(VA.projects[0].id);
  SEO.pid = sharedPid('seo');
  view('seo').pid = SEO.pid;
  try { SEO.st = await api(`/api/seo/projects/${SEO.pid}`); } catch (e) { SEO.st = null; }
  SEO.rep = null;
  if (SEO.st?.reports?.length) { try { SEO.rep = await api(`/api/seo/projects/${SEO.pid}/report`); } catch (e) { SEO.rep = null; } }
  const st = SEO.st ? { ...SEO.st, hasVideoReport: SEO.st.hasVideoReport } : null;
  const P = SEO.st?.project || {};
  body.innerHTML = `${projectPicker('seo', st)}
    <div class="card"><div class="row sp"><div><b>Inputs used</b> <span class="dim">— shared with the other pages</span></div>
      <label class="chk"><input type="checkbox" id="seoOnline" ${view('seo').online ? 'checked' : ''}> Also check YouTube search suggestions (needs internet; sends your keywords to YouTube's public suggestion service)</label></div>
      <div class="sys mt"><div><b class="${SEO.st?.hasThumbReport ? 'yes' : 'dim'}">${SEO.st?.hasThumbReport ? '✓' : '○'} Thumbnail Analyzer</b><div class="dim">${SEO.st?.hasThumbReport ? 'thumbnail text + text ideas' : 'optional — run it for thumbnail text & filenames'}</div></div>
        <div><b class="${SEO.st?.hasDescReport ? 'yes' : 'dim'}">${SEO.st?.hasDescReport ? '✓' : '○'} Description Analyzer</b><div class="dim">${SEO.st?.hasDescReport ? 'revised description + verified chapters' : 'will run automatically if a description is entered'}</div></div>
        <div><b class="${(P.tags || []).length ? 'yes' : 'dim'}">${(P.tags || []).length ? '✓' : '○'} Your existing tags</b><div class="dim">${(P.tags || []).length ? esc(P.tags.join(', ')) : 'optional'}</div></div></div>
      <div class="lbl">Your existing tags (comma separated)</div><input id="seoTags" class="full" value="${esc((P.tags || []).join(', '))}" placeholder="optional"></div>
    <div id="seoReport"></div>`;
  bindPicker('seo', pageSEO);
  $('#seoOnline').onchange = (e) => { view('seo').online = e.target.checked; };
  $('#seoTags').onchange = async (e) => { await api('/api/va/projects', { method: 'POST', body: { id: SEO.pid, tags: e.target.value } }); toast('Tags saved — re-check to update'); };
  $('#taRun').textContent = SEO.rep ? 'Re-check SEO' : 'Analyse SEO';
  $('#taRun').onclick = async () => {
    try { await api(`/api/seo/projects/${SEO.pid}/run`, { method: 'POST', body: { online: !!view('seo').online } }); toast('SEO analysis started'); SEO.wasRunning = true; await poll(); }
    catch (e) { toast(e.message, true); }
  };
  seoTick();
  if (SEO.rep) seoReport();
}
function seoTick() {
  if (S.page !== 'seo' || !SEO.pid) return;
  const job = jobFor('seo_analyze', SEO.pid);
  const el = $('#taProg');
  if (el) { el.innerHTML = progHtml(job, 'seo_analyze', SEO.pid); $$('[data-cancel]', el).forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }); poll(); }); }
  if ($('#taRun')) $('#taRun').disabled = !!job;
  if (SEO.wasRunning && !job) {
    SEO.wasRunning = false;
    const last = (S.status?.jobs || []).find((j) => j.type === 'seo_analyze' && j.projectId === SEO.pid);
    if (last?.status === 'done') { toast('SEO analysis finished'); view('seo').tab = 'package'; pageSEO(); }
  }
  if (job) SEO.wasRunning = true;
}
function seoReport() {
  const v = view('seo');
  const tab = SEO_TABS.some(([k]) => k === v.tab) ? v.tab : 'package';
  const R = SEO.rep;
  $('#seoReport').innerHTML = `<div class="card"><div class="dim">${esc(R.disclaimer)} · ${R.mode === 'multi' ? 'multiple-channel' : 'single-channel'} analysis · ${R.competitors.videos} competitor videos ·
      analysed ${new Date(R.createdAt * 1000).toLocaleString()}</div>
    <div class="ctabs mt">${SEO_TABS.map(([k, l]) => `<button data-stab="${k}" class="${k === tab ? 'on' : ''}">${l}${k === 'consistency' ? `<small>${R.issues.length}</small>` : ''}</button>`).join('')}</div><div id="seoTab"></div></div>`;
  $$('[data-stab]').forEach((b) => b.onclick = () => { v.tab = b.dataset.stab; seoReport(); });
  ({ package: seoPackage, keywords: seoKeywords, titles: seoTitles, competitors: seoCompetitors, meta: seoMeta, consistency: seoConsistency, gemini: seoGemini, export: seoExport }[tab])();
  bindCopy($('#seoTab'));
}
function seoPackage() {
  const R = SEO.rep, pk = R.package;
  const item = (label, id, val, rows = 1, extra = '') => `<div class="mt"><div class="row sp"><b>${label}</b><div class="row">${extra}${copyBtn(id)}</div></div>
    ${rows > 1 ? `<textarea id="${id}" rows="${rows}" class="full mt" readonly>${esc(val)}</textarea>` : `<input id="${id}" class="full mt" readonly value="${esc(val)}">`}</div>`;
  $('#seoTab').innerHTML = `<div class="grid2"><div>
      ${item('Preferred title', 'sp_title', R.preferredTitle || R.currentTitle.title)}
      <div class="dim">${esc((R.preferredWhy || []).join(' · '))}</div>
      ${item('Description (revised)', 'sp_desc', pk.description, 12)}
      ${item('Chapters', 'sp_ch', R.chapters.paste || '', 6)}${R.chapters.note ? `<div class="dim">${esc(R.chapters.note)}</div>` : ''}
      ${item('Tags', 'sp_tags', R.tagsText, 3)}<div class="dim">${esc(R.tagNote)}</div>
      ${item('Hashtags', 'sp_hash', R.hashtags.join(' '))}</div>
    <div><div class="lbl">Primary keyword</div><div style="font:800 22px Urbanist;color:var(--mint)">${esc(R.primary || '—')}</div>
      <div class="lbl">Thumbnail text</div><div>${R.thumbnail.text ? `“${esc(R.thumbnail.text)}” <span class="dim">(${esc(R.thumbnail.source)})</span>` : '<span class="dim">No thumbnail analysed yet.</span>'}</div>
      ${R.thumbnail.ideas.length ? `<div class="dim mt">Checked text ideas: ${R.thumbnail.ideas.map((i) => esc(i.text)).join(' · ')}</div>` : ''}
      <div class="lbl">File names</div>${item('Video', 'sp_fv', R.files.video)}${item('Thumbnail', 'sp_ft', R.files.thumbnail)}
      <div class="dim">Alternatives: ${R.files.alternatives.map(esc).join(', ')}</div><div class="dim">${esc(R.files.note)}</div>
      <div class="lbl">Before uploading</div>${R.checklist.map((c) => `<div class="${c.done ? 'yes' : ''}">${c.done ? '☑' : '☐'} ${esc(c.item)}</div>`).join('')}
      <div class="lbl">Missing evidence</div>${R.missingEvidence.map((m) => `<div class="dim">• ${esc(m)}</div>`).join('')}</div></div>`;
}
function seoKeywords() {
  const R = SEO.rep;
  const group = (role, label) => {
    const rows = R.keywords.filter((k) => k.role === role);
    return rows.length ? `<div class="lbl">${label}</div><div class="tbl-wrap" style="max-height:none"><table><tr><th>Keyword</th><th>Intent</th><th>Relevance to your video</th><th>Evidence</th><th>Suggested placement</th><th>Uncertainty</th></tr>
      ${rows.map((k) => `<tr><td><b>${esc(k.term)}</b>${k.rising ? '<div class="st ok">rising in competitor uploads</div>' : ''}</td>
        <td><b class="${intentCls(k.intent)}">${k.intent}</b><div class="dim">${esc(k.intentWhy)}</div></td>
        <td>${k.inVideo ? `said ${k.inVideo}×` : ''}${k.saidAt.length ? ' at ' + k.saidAt.map((t) => `<a class="ts" href="#video" data-vat="${t}">${tsf(t)}</a>`).join(', ') : ''}${k.inTitle ? '<div class="dim">in your title</div>' : ''}</td>
        <td class="dim">${k.evidence.slice(1).map(esc).join('<br>')}${k.suggest?.suggestions ? `<div>${k.suggest.appears ? '✓ in YouTube suggestions' : '✗ not in YouTube suggestions'}: ${k.suggest.suggestions.slice(0, 3).map(esc).join(' · ')}</div>` : ''}${k.suggest?.error ? `<div>${esc(k.suggest.error)}</div>` : ''}</td>
        <td>${k.placement.map(esc).join('<br>')}</td><td class="dim">${k.uncertainty.map(esc).join('<br>')}</td></tr>`).join('')}</table></div>` : '';
  };
  $('#seoTab').innerHTML = `<div class="advice">Intent = how specific the viewer's need is and how exactly your video answers it. It is kept separate from popularity:
      search volume and competition are <b>Not Available</b> from free sources and are never estimated. “Rising” means more competitor uploads use the term lately — it is not search-trend data.</div>
    ${group('primary', 'Primary target keyword')}${group('secondary', 'Secondary keywords')}${group('long-tail', 'Long-tail phrases')}${group('related', 'Related topics & supporting terms')}
    <div class="lbl">Frequently used by competitors (across all selected channels)</div><div class="dim">${((R.competitors.across || {}).topTerms || []).map((t) => `${esc(t.term)} (${Math.round(t.topShare * 100)}% of top performers · ${Math.round(t.restShare * 100)}% of others)`).join(' · ')}</div>
    <div class="dim mt">Competitor terms your video doesn't cover are never recommended.</div>`;
  $$('[data-vat]').forEach((a) => a.onclick = () => { view('video').pid = SEO.pid; view('video').seek = +a.dataset.vat; });
}
function titleRow(t) {
  return `<tr><td class="n">${t.rank || ''}</td><td><b>${esc(t.title)}</b><div class="dim">${esc(t.source)} · ${t.chars} characters</div></td>
    <td class="n" style="color:${scoreCol(t.score)}"><b>${sc10(t.score)}</b></td>
    <td class="dim">${Object.entries(t.parts).map(([k, v]) => `${k} ${v ?? '—'}`).join(' · ')}</td>
    <td>${t.ok ? '<span class="yes">✓ passed</span>' : '<span class="no">✗</span>'} ${t.strengths.map(esc).join(', ')}<div class="dim">${t.notes.map(esc).join('; ')}</div></td></tr>`;
}
function seoTitles() {
  const R = SEO.rep;
  const G = SEO.st?.gemini;
  $('#seoTab').innerHTML = `<div class="advice">Scored on: main keyword placement (25%), everything matches the video (25%), niche title shape (20%), clarity & length (15%), works with the thumbnail (15%).
      Titles with amounts the video doesn't state, or too close to a competitor's title, never pass. Creative options come from your local AI and your outside AI (ChatGPT / Claude / Gemini) — rule-based options only rearrange your own title.</div>
    <div class="row sp mt"><b>Preferred: ${esc(R.preferredTitle || 'none passed every check')}</b></div>
    <div class="tbl-wrap mt" style="max-height:none"><table><tr><th>#</th><th>Title</th><th>Score</th><th>Parts</th><th>Strengths & notes</th></tr>${R.titles.map(titleRow).join('')}</table></div>
    ${G?.titles?.length ? `<div class="lbl">${esc(aiOf(G, 'seo'))}'s titles (scored by the tool)</div><div class="tbl-wrap" style="max-height:none"><table>${G.titles.map((t) => titleRow({ ...t, source: aiOf(G, 'seo') })).join('')}</table></div>` : ''}
    <div class="lbl">Try your own titles</div><textarea id="seoMine" rows="3" class="full" placeholder="One title per line"></textarea><div class="row mt"><button class="btn sm primary" id="seoScore">Score my titles</button></div>
    <div id="seoMineOut">${SEO.custom.length ? `<div class="tbl-wrap mt" style="max-height:none"><table>${SEO.custom.map(titleRow).join('')}</table></div>` : ''}</div>`;
  $('#seoScore').onclick = async () => {
    try { const r = await api(`/api/seo/projects/${SEO.pid}/titles/score`, { method: 'POST', body: { titles: $('#seoMine').value.split('\n') } }); SEO.custom = r.titles; seoTitles(); }
    catch (e) { toast(e.message, true); }
  };
}
function seoCompetitors() {
  const C = SEO.rep.competitors;
  const pc = (p) => `<div class="card" style="margin:10px 0"><div class="row sp"><b>${esc(p.channel)}</b><span class="dim">${p.videos} videos · median ${p.medianViews != null ? num(p.medianViews) : '—'} views · ~${p.uploadsPerMonth ?? '—'} uploads/month · ${p.dateRange ? p.dateRange.join(' → ') : ''} · collected ${p.collected ? new Date(p.collected).toLocaleDateString() : 'Not Available'}</span></div>
    ${p.titles ? `<div class="sys mt"><div><b>Titles</b><div class="dim">~${p.titles.medianChars} characters · ${p.titles.medianWords} words · number ${Math.round(p.titles.number * 100)}% · question ${Math.round(p.titles.question * 100)}% · two-part ${Math.round(p.titles.colon * 100)}%</div>
      <div class="dim">Shapes: ${p.titles.structures.map((s) => `${esc(s.shape)} ${Math.round(s.share * 100)}%`).join(' · ')}</div></div>
      <div><b>Recurring title words</b><div class="dim">${p.titleTerms.slice(0, 10).map((t) => `${esc(t.term)} (${t.videos})`).join(' · ')}</div></div>
      <div><b>Tags & hashtags</b><div class="dim">tags on ${Math.round(p.tagsCoverage * 100)}% · ${p.topTags.slice(0, 8).map((t) => esc(t.tag)).join(', ') || '—'}</div><div class="dim">${p.topHashtags.slice(0, 5).map((t) => '#' + esc(t.tag)).join(' ')}</div></div>
      <div><b>Descriptions</b><div class="dim">${p.descriptions ? `chapters ${Math.round(p.descriptions.withChapters * 100)}% · sources ${Math.round(p.descriptions.withSources * 100)}% · call to action ${Math.round(p.descriptions.withCTA * 100)}% · ~${p.descriptions.medianWords} own words` : '—'}</div></div>
      <div><b>Thumbnail text</b><div class="dim">${p.thumbnailText.coverage ? `${Math.round(p.thumbnailText.coverage * 100)}% have text read · repeats ${p.thumbnailText.repeatsTitle != null ? Math.round(p.thumbnailText.repeatsTitle * 100) + '%' : '—'} of title words` : 'Not Available (read thumbnail text on the Tags page)'}</div></div>
      <div><b>Chapter headings</b><div class="dim">${p.chapterWords.map((c) => esc(c.term)).join(', ') || '—'}</div></div></div>` : ''}
    ${p.topVideos ? `<div class="dim mt">Top videos vs this channel's median: ${p.topVideos.map((v) => `“${esc(v.title)}” ${v.outlier}×`).join(' · ')}</div>` : ''}</div>`;
  const A = C.across;
  $('#seoTab').innerHTML = `<div class="advice">Performance is context: a pattern that goes with higher views here is a correlation, not proof that it caused them. Use patterns, never wording.</div>
    <div class="lbl">Summary</div>${C.summary.map((l) => `<div>• ${esc(l)}</div>`).join('')}
    ${A ? `<div class="lbl">Across all selected channels — top performers (≥${A.threshold}× their channel's median, ${A.nTop} videos) vs the rest (${A.nRest})</div>
      <div class="tbl-wrap" style="max-height:none"><table><tr><th>Title feature</th><th>Top performers</th><th>Others</th><th>Link with views</th></tr>${Object.values(C.acrossFeatures).map((e) => `<tr><td>${esc(e.label)}</td>
        <td class="n">${e.binary ? Math.round(e.topShare * 100) + '%' : e.topMedian}</td><td class="n">${e.binary ? Math.round(e.restShare * 100) + '%' : e.restMedian}</td><td class="n dim">${e.rho == null ? '—' : e.rho}</td></tr>`).join('')}</table></div>
      <div class="dim mt">Top performers' title shapes: ${A.structuresTop.map((s) => `${esc(s.shape)} ${Math.round(s.share * 100)}%`).join(' · ')}</div>` : ''}
    <div class="lbl">Questions the niche keeps asking</div>${C.questions.map((q) => `<div class="${q.relevant ? '' : 'dim'}">• ${esc(q.question)}${q.relevant ? ' <span class="st ok">your video covers this</span>' : ''}</div>`).join('') || '<div class="dim">None found.</div>'}
    <div class="lbl">Each channel</div>${C.perChannel.map(pc).join('')}`;
}
function seoMeta() {
  const R = SEO.rep, D = R.description;
  $('#seoTab').innerHTML = `<div class="grid2"><div><div class="lbl">Description ${D.score ? `— ${D.score.overall}/10` : ''}</div>
      ${D.seoNotes.map((n) => `<div class="warn">• ${esc(n)}</div>`).join('')}
      ${D.issues.map((i) => `<div>• <b>${esc(i.problem)}</b>: “${esc(i.text)}” → ${esc(i.fix)}</div>`).join('') || '<div class="dim">No important description issues.</div>'}
      <div class="dim mt">Full corrections and options: <a href="#description">Description Analyzer</a></div>
      <div class="lbl">Chapters</div><table class="mini"><tr><th>Time</th><th>Heading</th><th>Keywords in it</th></tr>${R.chapters.list.map((c) => `<tr><td class="n">${c.time == null ? '??:??' : tsf(c.time)}${c.verify ? ' <span class="no">verify</span>' : ''}</td><td>${esc(c.title)}</td><td class="dim">${c.keywords.map(esc).join(', ')}</td></tr>`).join('')}</table>
      <div class="dim">${esc(R.chapters.note || '')}</div></div>
    <div><div class="lbl">Recommended tags</div>${R.tags.map((t) => `<div><b>${esc(t.tag)}</b> <span class="dim">— ${esc(t.why)}</span></div>`).join('')}
      <div class="dim mt">${esc(R.tagNote)}</div>
      <div class="lbl">Your existing tags</div>${R.existingTags.map((t) => `<div class="${t.related ? 'yes' : 'no'}">${t.related ? '✓' : '✗'} ${esc(t.tag)} ${t.note ? `<span class="dim">— ${esc(t.note)}</span>` : ''}</div>`).join('') || '<div class="dim">None entered.</div>'}
      <div class="lbl">Hashtags</div><div>${R.hashtags.map(esc).join(' ')}</div></div></div>`;
}
function seoConsistency() {
  const R = SEO.rep;
  const cols = ['title', 'description', 'thumbnail', 'chapters', 'tags'];
  $('#seoTab').innerHTML = `<div class="lbl">Do title, description, thumbnail text, chapters and tags describe the same content?</div>
    <div class="tbl-wrap" style="max-height:none"><table><tr><th>Keyword</th>${cols.map((c) => `<th>${c}</th>`).join('')}</tr>
    ${R.consistency.map((m) => `<tr><td><b>${esc(m.term)}</b> <span class="dim">${m.role}</span></td>${cols.map((c) => `<td class="${m[c] ? 'yes' : 'dim'}">${m[c] ? '✓' : '—'}</td>`).join('')}</tr>`).join('')}</table></div>
    <div class="lbl">Remaining issues</div>${R.issues.map((i) => `<div class="ta-f"><span class="${{ blocking: 'no', important: 'warn', optional: 'dim' }[i.priority]}">●</span> <b>${esc(i.title)}</b> <span class="dim">(${i.priority})</span><div class="dim">${esc(i.explanation)}</div><div>→ ${esc(i.suggestion)}</div></div>`).join('') || '<div class="yes">No issues.</div>'}`;
}
function seoGemini() {
  const G = SEO.st?.gemini;
  const A = aiName('seo'), GA = aiOf(G, 'seo');
  $('#seoTab').innerHTML = `<div class="advice">Ask your own AI (ChatGPT, Claude or Gemini) for titles, tags and hashtags. Its titles are scored with the same checks, and tags/hashtags the video doesn't cover are dropped.</div>
    ${aiBar('seo')}
    <div class="va-steps mt"><div><b>1 · Copy the prompt</b><div class="row mt"><button class="btn sm primary" id="sgCopy">Copy prompt</button></div><textarea id="sgPrompt" rows="6" class="full mt" readonly style="display:none"></textarea></div>
      <div><b>2 · Run it in ${esc(A)}</b><div class="dim">Paste the prompt in a new chat and send.</div></div>
      <div><b>3 · Paste ${esc(A)}'s answer</b><textarea id="sgAnswer" rows="6" class="full mt"></textarea><div class="row mt"><button class="btn sm primary" id="sgImport">Import answer</button>${G ? '<button class="btn sm danger" id="sgDel">Remove</button>' : ''}</div></div></div>
    ${G ? `<div class="lbl">${esc(GA)}'s titles</div><div class="tbl-wrap" style="max-height:none"><table>${G.titles.map((t) => titleRow({ ...t, source: GA })).join('')}</table></div>
      <div class="lbl">${esc(GA)}'s tags (kept: describe your video)</div><div>${G.tags.map(esc).join(', ') || '—'}</div>${G.droppedTags.length ? `<div class="no">Dropped (not in your video): ${G.droppedTags.map(esc).join(', ')}</div>` : ''}
      <div class="lbl">Hashtags</div><div>${G.hashtags.map(esc).join(' ')}</div>${G.droppedHashtags.length ? `<div class="no">Dropped: ${G.droppedHashtags.map(esc).join(' ')}</div>` : ''}
      ${G.dropKeywords.length ? `<div class="lbl">Keywords ${esc(GA)} says don't fit</div>${G.dropKeywords.map((d) => `<div>• ${esc(d.term)} — ${esc(d.why)}</div>`).join('')}` : ''}
      <div class="dim mt">Re-check SEO to include ${esc(GA)}'s titles in the ranking.</div>` : ''}`;
  bindAiBar(seoGemini);
  $('#sgCopy').onclick = async () => { const r = await api(`/api/seo/projects/${SEO.pid}/gemini/prompt`); $('#sgPrompt').value = r.prompt; try { await navigator.clipboard.writeText(r.prompt); toast('Prompt copied'); } catch (e) { $('#sgPrompt').style.display = ''; $('#sgPrompt').select(); toast('Copy blocked — press Ctrl+C', true); } };
  $('#sgImport').onclick = async () => { try { SEO.st.gemini = await api(`/api/seo/projects/${SEO.pid}/gemini/import`, { method: 'POST', body: { text: $('#sgAnswer').value, ai: aiName('seo') } }); toast(`Imported ${aiName('seo')}'s answer`); seoReport(); } catch (e) { toast(e.message, true); } };
  $('#sgDel') && ($('#sgDel').onclick = async () => { await api(`/api/seo/projects/${SEO.pid}/gemini`, { method: 'DELETE' }); SEO.st.gemini = null; seoReport(); });
}
function seoExport() {
  const b = (fmt, l, d) => `<div class="row sp mt"><div><b>${l}</b><div class="dim">${d}</div></div><button class="btn" data-sexp="${fmt}">Download</button></div>`;
  $('#seoTab').innerHTML = b('txt', 'SEO package (.txt)', 'Title, description, chapters, tags, hashtags, thumbnail text, file names, keywords, checklist, issues.') +
    b('csv', 'Keyword research (.csv)', 'Every keyword with intent, evidence, placement and uncertainty.') + b('json', 'Full data (.json)', 'Everything, for the Final Output page.');
  $$('[data-sexp]').forEach((x) => x.onclick = () => download(`/api/seo/projects/${SEO.pid}/export?fmt=${x.dataset.sexp}&version=${SEO.rep.versionId}`, null, `seo.${x.dataset.sexp}`));
}

// ================================================================ Final Output
const RD_CLS = { 'Ready for Creator Review': 'good', 'Needs Revision': 'bad', 'Needs Human Review': 'none', 'Analysis Incomplete': 'none' };
async function pageFinal() {
  const body = $('#pageBody');
  await vaLoadProjects();
  if (!VA.projects.length) { body.innerHTML = `<div class="card"><h3><span class="d"></span>Nothing to review yet</h3><p>Create a project on the Video Analyzer page and run the analyzers.</p><a class="btn primary" href="#video">Open Video Analyzer</a></div>`; return; }
  if (!sharedPid('final') || !VA.projects.some((p) => p.id === sharedPid('final'))) setSharedPid(VA.projects[0].id);
  FO.pid = sharedPid('final'); view('final').pid = FO.pid;
  try { FO.F = await api(`/api/final/projects/${FO.pid}`); } catch (e) { body.innerHTML = `<div class="card">${esc(e.message)}</div>`; return; }
  const F = FO.F, R = F.readiness;
  body.innerHTML = `<div class="card"><div class="row sp"><div class="row"><span class="lbl" style="margin:0">Project</span>
      <select id="foPid" style="min-width:320px">${VA.projects.map((p) => `<option value="${p.id}" ${p.id === FO.pid ? 'selected' : ''}>${esc(p.name || 'Untitled')} — ${esc(p.title || '')}</option>`).join('')}</select>
      <button class="btn sm" id="foAll">All projects</button></div>
      <div class="row"><button class="btn sm" id="foRecheck">Recheck changes</button><button class="btn sm" id="foCopyAll">Copy upload details</button><button class="btn primary" id="foZip">Download package</button></div></div>
    <div id="foAllOut"></div><div id="taProg"></div>
    <div class="ta-verdict ${RD_CLS[R.status]} mt"><div class="big">${esc(R.status)}</div><div>${esc(R.meaning)}</div>
      ${R.reasons.slice(0, 8).map((r) => `<div>• ${esc(r)}</div>`).join('')}${R.reasons.length > 8 ? `<div class="dim">…and ${R.reasons.length - 8} more (Overview tab)</div>` : ''}<div class="dim mt">${esc(R.note)}</div></div>
    <div class="ctabs mt">${FO_TABS.map(([k, l]) => `<button data-ftab="${k}" class="${k === (view('final').tab || 'overview') ? 'on' : ''}">${l}${k === 'issues' ? `<small>${F.issues.filter((i) => i.decision === 'open').length}</small>` : ''}</button>`).join('')}</div>
    <div id="foTab"></div></div>`;
  $('#foPid').onchange = (e) => { setSharedPid(e.target.value); view('final').pid = e.target.value; pageFinal(); };
  $('#foAll').onclick = foAll;
  $('#foRecheck').onclick = () => foRecheck(Object.values(F.analyzers).filter((a) => ['outdated', 'failed', 'missing'].includes(a.status)).map((a) => a.key));
  $('#foCopyAll').onclick = async () => { try { await navigator.clipboard.writeText(F.upload); toast('Title, description, chapters and tags copied'); } catch (e) { toast('Copy blocked', true); } };
  $('#foZip').onclick = () => { view('final').tab = 'export'; foRender(); };
  $$('[data-ftab]').forEach((b) => b.onclick = () => { view('final').tab = b.dataset.ftab; $$('[data-ftab]').forEach((x) => x.classList.toggle('on', x === b)); foRender(); });
  foTick();
  foRender();
}
async function foAll() {
  const r = await api('/api/final/projects');
  $('#foAllOut').innerHTML = `<div class="tbl-wrap mt" style="max-height:none"><table><tr><th>Project</th><th>Readiness</th><th>Open blocking</th><th>Video</th><th>Thumbnails</th><th>Description</th><th>SEO</th><th></th></tr>
    ${r.projects.map((p) => `<tr><td><b>${esc(p.name)}</b><div class="dim">${esc(p.title || '')}</div></td><td>${esc(p.status)}</td><td class="n">${p.blocking ?? '—'}</td>
      ${['va', 'ta', 'da', 'seo'].map((k) => `<td>${esc((p.analyzers || {})[k] || '—')}</td>`).join('')}<td><button class="btn sm" data-open="${p.id}">Open</button></td></tr>`).join('')}</table></div>`;
  $$('[data-open]').forEach((b) => b.onclick = () => { setSharedPid(b.dataset.open); view('final').pid = b.dataset.open; pageFinal(); });
}
async function foRecheck(which) {
  if (!which.length) { toast('Everything is up to date'); return; }
  try { await api(`/api/final/projects/${FO.pid}/recheck`, { method: 'POST', body: { analyzers: which } }); toast('Re-checking: ' + which.map((k) => ({ va: 'video', ta: 'thumbnails', da: 'description', seo: 'SEO' }[k])).join(', ')); FO.wasRunning = true; poll(); }
  catch (e) { toast(e.message, true); }
}
function foTick() {
  if (S.page !== 'final' || !FO.pid) return;
  const job = jobFor('final_recheck', FO.pid);
  const el = $('#taProg');
  if (el) { el.innerHTML = progHtml(job, 'final_recheck', FO.pid); $$('[data-cancel]', el).forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }); poll(); }); }
  if (FO.wasRunning && !job) { FO.wasRunning = false; toast('Re-check finished'); pageFinal(); }
  if (job) FO.wasRunning = true;
}
function foRender() {
  const t = view('final').tab || 'overview';
  ({ overview: foOverview, package: foPackage, issues: foIssues, policy: foPolicy, preview: foPreview, competitors: foCompetitors, history: foHistory, notes: foNotes, export: foExport }[t] || foOverview)();
  bindCopy($('#foTab'));
}
const ANST = { done: 'yes', outdated: 'warn', failed: 'no', missing: 'dim', running: 'warn' };
function foOverview() {
  const F = FO.F, s = F.summary, P = F.readiness.panels;
  const fmtSize = (b) => (b ? (b / 1048576).toFixed(0) + ' MB' : 'Not Available');
  $('#foTab').innerHTML = `<div class="sys"><div><b>${esc(s.name)}</b><div class="dim">${esc(s.title || '')}</div><div class="dim">Channel: ${esc(s.channel || 'Not Available')} · niche: ${esc(s.niche || 'Not Available')} · audience: ${esc(s.audience || 'Not Available')}</div></div>
      <div><b>Video</b><div class="dim">${esc(s.video.name || '—')} · version ${esc(s.video.version || '—')} · ${s.video.duration ? tsf(s.video.duration) : '—'} · ${fmtSize(s.video.size)}</div></div>
      <div><b>Selected</b><div class="dim">Title: ${esc(F.package.title.value)}</div><div class="dim">Thumbnail: ${esc(s.thumbnail || 'none')}</div></div>
      <div><b>Reference channels</b><div class="dim">${esc(s.references.join(', ') || 'none')} (${esc(s.mode || 'single')})</div><div class="dim">Last analysis ${s.analysedAt ? new Date(s.analysedAt * 1000).toLocaleString() : '—'}</div></div></div>
    ${s.missingInputs.length ? `<div class="advice" style="border-color:var(--amber)">Missing inputs: ${s.missingInputs.map(esc).join(', ')}</div>` : ''}
    <div class="lbl">Analyzers</div><div class="tbl-wrap" style="max-height:none"><table><tr><th>Analyzer</th><th>Status</th><th>Result from</th><th>Why</th><th></th></tr>
      ${Object.values(F.analyzers).map((a) => `<tr><td><b>${esc(a.name)}</b></td><td class="${ANST[a.status]}"><b>${esc(a.status)}</b></td><td class="dim">${a.createdAt ? new Date(a.createdAt * 1000).toLocaleString() : '—'}</td>
        <td class="dim">${esc(a.reasons.join('; '))}</td><td>${a.status !== 'running' ? `<button class="btn sm" data-re="${a.key}">${a.status === 'failed' ? 'Retry' : a.status === 'missing' ? 'Run' : 'Re-check'}</button>` : ''}</td></tr>`).join('')}</table></div>
    <div class="lbl">Separately</div><div class="tiles">
      <div class="tile"><div class="k">Production quality</div><div class="v" style="font-size:16px">${esc(P.production.verdict)}</div><div class="dim">${P.production.open} open · ${P.production.blocking} blocking</div></div>
      <div class="tile"><div class="k">Metadata alignment</div><div class="v" style="font-size:16px">${P.metadata.failedChecks ? P.metadata.failedChecks + ' check(s) failed' : 'Checks passed'}</div><div class="dim">${P.metadata.open} open · ${P.metadata.blocking} blocking</div></div>
      ${F.policy.map((p) => `<div class="tile"><div class="k">${esc(p.label)}</div><div>${stPill(p.worst)}</div></div>`).join('')}</div>
    <div class="lbl">Why this status</div>${F.readiness.reasons.map((r) => `<div>• ${esc(r)}</div>`).join('') || '<div class="yes">Nothing unresolved.</div>'}
    ${F.verified.length ? `<div class="lbl">Verified fixed</div>${F.verified.map((v) => `<div class="yes">✓ ${esc(v.title || v.id)} — ${esc(v.review)}</div>`).join('')}` : ''}
    <div class="lbl">Final consistency check</div>${F.consistency.map((c) => `<div class="${c.status === 'pass' ? 'yes' : c.status === 'fail' ? 'no' : 'dim'}">${c.status === 'pass' ? '✓' : c.status === 'fail' ? '✗' : '○'} <b>${esc(c.check)}</b> <span class="dim">— ${esc(c.detail)}</span></div>`).join('')}
    <div class="row mt"><button class="btn sm" id="foLinks">Check links</button><span id="foLinksOut" class="dim"></span></div>
    <div class="lbl">Analysis coverage</div><table class="mini">${F.coverage.map((c) => `<tr><td>${esc(c.module)}</td><td class="${c.status === 'complete' ? 'yes' : 'dim'}">${esc(c.status)}</td><td class="dim">${esc(c.detail || '')}</td></tr>`).join('')}</table>
    <div class="lbl">Remaining actions</div>${F.checklist.map((c) => `<div class="${c.done ? 'yes' : ''}">${c.done ? '☑' : '☐'} ${esc(c.item)}</div>`).join('')}`;
  $$('[data-re]').forEach((b) => b.onclick = () => foRecheck([b.dataset.re]));
  $('#foLinks').onclick = async () => {
    $('#foLinksOut').textContent = 'Checking…';
    try { const r = await api(`/api/final/projects/${FO.pid}/links`, { method: 'POST' }); $('#foLinksOut').innerHTML = r.links.map((l) => `<div class="${l.ok ? 'yes' : l.ok === false ? 'no' : 'dim'}">${l.ok ? '✓' : l.ok === false ? '✗' : '?'} ${esc(l.url)} ${l.status ? '(' + l.status + ')' : ''}${l.redirected ? ' → ' + esc(l.final) : ''}${l.error && !l.status ? ' — could not be reached: ' + esc(l.error) : ''}</div>`).join('') || 'No links.'; }
    catch (e) { $('#foLinksOut').textContent = e.message; }
  };
}
async function foSelect(field, value, applyToProject = false) {
  try { FO.F = await api(`/api/final/projects/${FO.pid}/select`, { method: 'POST', body: { field, value, applyToProject } }); toast('Saved'); foRender(); }
  catch (e) { toast(e.message, true); }
}
function foPackage() {
  const F = FO.F, pk = F.package;
  const conf = F.conflicts.map((c) => `<div class="advice" style="border-color:var(--amber)"><b>Choose:</b> ${esc(c.what)}
      ${c.options.map((o) => `<div class="row sp mt"><div><b>${esc(o.label)}</b>${o.value === c.recommended ? ' <span class="st ok">recommended</span>' : ''}<div class="dim">${esc(o.why || '')}</div></div>
        <button class="btn sm" data-pick="${c.field}" data-val="${esc(o.value)}">Use this</button></div>`).join('')}</div>`).join('');
  const block = (label, id, val, rows, field, extra = '') => `<div class="mt"><div class="row sp"><b>${label}</b><div class="row">${extra}${field ? `<button class="btn sm" data-save="${field}" data-src="${id}">Save edit</button>` : ''}${copyBtn(id)}<button class="btn sm" data-dlt="${id}" data-name="${label.toLowerCase().replace(/\W+/g, '_')}.txt">Download</button></div></div>
    <textarea id="${id}" rows="${rows}" class="full mt">${esc(val)}</textarea></div>`;
  const th = pk.thumbnail;
  $('#foTab').innerHTML = `${conf}<div class="grid2"><div>
      ${block('Title', 'fp_title', pk.title.value, 2, 'title', `<button class="btn sm" data-apply="title">Save to project</button>`)}
      <details class="mt"><summary class="dim">Compare alternatives (${pk.title.alternatives.length})</summary>${pk.title.alternatives.map((a) => `<div class="row sp mt"><div>${esc(a.title)} <span class="dim">${a.score ?? ''}${a.ok ? '' : ' · ✗ ' + esc(a.notes.join('; '))}</span></div><button class="btn sm" data-pick="title" data-val="${esc(a.title)}">Use</button></div>`).join('')}</details>
      ${block('Description', 'fp_desc', pk.description.value, 14, 'description', `<button class="btn sm" data-apply="description">Save to project</button>`)}
      ${block('Chapters', 'fp_ch', pk.chapters.value, 6, 'chapters')}
      ${block('Tags', 'fp_tags', pk.tags.text, 3, 'tags')}
      ${block('Hashtags', 'fp_hash', pk.hashtags.value.join(' '), 1, 'hashtags')}</div>
    <div><div class="lbl">Thumbnail</div>${th.noneRecommended ? `<div class="advice" style="border-color:var(--amber)">${esc(th.message)}</div>` : ''}
      ${th.id ? `<img src="/api/ta/projects/${FO.pid}/img/${th.id}" style="width:100%;border-radius:12px"><div class="row sp mt"><div><b>${esc(th.name)}</b> → <code>${esc(th.suggestedName)}</code><div class="dim">Status: ${esc(th.status || '—')}</div></div>
        <a class="btn sm" href="/api/ta/projects/${FO.pid}/img/${th.id}" download="${esc(th.suggestedName)}">Download</a></div>` : '<div class="dim">No thumbnail selected.</div>'}
      ${th.concerns.length ? `<div class="warn">Remaining concerns: ${th.concerns.map(esc).join('; ')}</div>` : ''}
      ${th.textSuggestions.length ? `<div class="dim mt">Proposed text changes (not applied to the image): ${th.textSuggestions.map(esc).join(' · ')}</div>` : ''}
      <div class="row mt"><a class="btn sm" href="#thumbanalyzer">Replace / select thumbnail →</a></div>
      <div class="lbl">Publish time</div>${pk.schedule ? `<div><b>${esc(pk.schedule.chosen || pk.schedule.when)}</b> <span class="dim">(${esc(pk.schedule.zone)} · ${esc(pk.schedule.utc)} · confidence ${esc(pk.schedule.confidence)})</span></div>
        <div class="row mt"><select id="fpPub">${pk.schedule.next.map((n) => `<option ${pk.schedule.chosen === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select><button class="btn sm" id="fpPubSave">Use this slot</button></div>
        <div class="dim">${esc(pk.schedule.honest)}</div>` : '<div class="dim">Run the Upload Schedule page (Phase 4) for a recommended publish time.</div>'}
      <div class="lbl">Video</div><div>${esc(pk.video.name || '—')} <span class="dim">→ ${esc(pk.video.suggestedName)}</span></div><div class="dim">${esc(pk.video.note)}</div><div class="row mt"><a class="btn sm" href="#video">Replace video →</a></div>
      <div class="lbl">Keywords</div>${pk.keywords.slice(0, 10).map((k) => `<div><b>${esc(k.term)}</b> <span class="dim">${k.role} · <span class="${intentCls(k.intent)}">${k.intent} intent</span> · ${esc(k.evidence.join('; '))}</span></div>`).join('') || '<div class="dim">Run the SEO Analyzer.</div>'}
      <div class="lbl">Script & transcript</div><div class="dim">${pk.script.words} script words · ${esc(pk.script.note)}</div>
      <div class="lbl">Captions</div>${pk.captions ? `<div class="dim">${pk.captions.segments} caption lines (${esc(pk.captions.engine || '')}) — ${esc(pk.captions.status)}</div><div class="row mt"><button class="btn sm" data-fexp="srt">SRT</button><button class="btn sm" data-fexp="vtt">VTT</button></div>` : '<div class="dim">Not Available — run the Video Analyzer.</div>'}
      <div class="lbl">Credits & disclosures</div>${pk.disclosures.map((d) => `<div>• ${esc(d.wording)}${d.note ? `<div class="dim">${esc(d.note)}</div>` : ''}</div>`).join('') || '<div class="dim">No statements confirmed.</div>'}
      ${pk.credits.map((c) => `<div class="dim">${esc(c)}</div>`).join('')}</div></div>`;
  $$('[data-pick]').forEach((b) => b.onclick = () => foSelect(b.dataset.pick, b.dataset.val));
  $$('[data-save]').forEach((b) => b.onclick = () => foSelect(b.dataset.save, $('#' + b.dataset.src).value));
  $$('[data-apply]').forEach((b) => b.onclick = () => foSelect(b.dataset.apply, $(b.dataset.apply === 'title' ? '#fp_title' : '#fp_desc').value, true));
  $$('[data-dlt]').forEach((b) => b.onclick = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([$('#' + b.dataset.dlt).value], { type: 'text/plain' })); a.download = b.dataset.name; a.click(); });
  $$('[data-fexp]').forEach((x) => x.onclick = () => download(`/api/final/projects/${FO.pid}/export?fmt=${x.dataset.fexp}`, null, `captions.${x.dataset.fexp}`));
  $('#fpPubSave') && ($('#fpPubSave').onclick = () => foSelect('publishAt', $('#fpPub').value));
}
function foIssueRow(i) {
  const t = i.target;
  const where = t.kind === 'time' ? `<a class="ts" data-seek="${t.start}">${tsf(t.start)}${t.end && t.end - t.start > 1 ? '–' + tsf(t.end) : ''}</a>` :
    t.kind === 'thumbnail' ? `<a class="ts" data-thumb="${esc(i.id)}">thumbnail ${esc(t.name)}${t.text ? ' · “' + esc(t.text) + '”' : ''}</a>` :
      t.kind === 'text' ? `<a class="ts" data-text="${esc(i.id)}">description${t.line ? ' line ' + t.line : ''}</a>` : `<span class="dim">${esc(t.kind)}</span>`;
  return `<tr data-iid="${i.id}"><td><code>${i.id}</code><div class="${{ Blocking: 'no', Important: 'warn', Optional: 'dim' }[i.priority]}"><b>${i.priority}</b></div></td>
    <td><b>${esc(i.title)}</b><div class="dim">${esc(i.analyzers.join(' + '))} · ${esc(i.category)}${i.confidence ? ' · confidence ' + esc(i.confidence) : ''}</div><div>${where}</div></td>
    <td>${esc(i.explanation || '')}${i.evidence.length > 1 ? `<div class="dim">${i.evidence.slice(1).map(esc).join('<br>')}</div>` : ''}${(i.sources || []).length ? `<div class="mt">${srcLinks(i.sources)}</div>` : ''}</td>
    <td>${esc(i.suggestion || '')}</td>
    <td><select data-dec="${i.id}">${['open', 'corrected', 'disputed', 'accepted'].map((s) => `<option ${i.decision === s ? 'selected' : ''}>${s}</option>`).join('')}</select>
      <div class="dim">${esc(i.review)}</div><input data-note="${i.id}" class="full mt" placeholder="note / evidence" value="${esc(i.note)}"></td></tr>`;
}
function foIssues() {
  const F = FO.F, f = FO.filt;
  const uniq = (k) => [...new Set(F.issues.flatMap((i) => (k === 'analyzer' ? i.analyzers : [i[k]])))].sort();
  const sel = (k, label) => `<select data-filt="${k}"><option value="">${label}: all</option>${uniq(k === 'status' ? 'decision' : k).map((v) => `<option ${f[k] === v ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select>`;
  const shown = F.issues.filter((i) => (!f.q || (i.title + ' ' + i.explanation + ' ' + i.suggestion).toLowerCase().includes(f.q.toLowerCase())) && (!f.analyzer || i.analyzers.includes(f.analyzer)) &&
    (!f.priority || i.priority === f.priority) && (!f.category || i.category === f.category) && (!f.status || i.decision === f.status));
  $('#foTab').innerHTML = `<div class="row"><input id="foQ" placeholder="Search issues…" value="${esc(f.q)}" style="min-width:260px">${sel('analyzer', 'Analyzer')}${sel('priority', 'Priority')}${sel('category', 'Category')}${sel('status', 'Status')}
      <span class="dim">${shown.length} of ${F.issues.length}</span></div>
    <p class="dim">Your decisions are kept apart from the analyzers' assessment. Marking an issue “corrected” is not the same as passing — it's verified only when a re-check no longer finds it.</p>
    <div id="foSeek"></div>
    <div class="tbl-wrap" style="max-height:none"><table><tr><th>ID / priority</th><th>Issue & where</th><th>Explanation & evidence</th><th>Suggested correction</th><th>Your review</th></tr>${shown.map(foIssueRow).join('') || '<tr><td colspan=5 class="dim">No issues match.</td></tr>'}</table></div>`;
  $('#foQ').oninput = (e) => { f.q = e.target.value; clearTimeout(FO.qt); FO.qt = setTimeout(() => { foIssues(); $('#foQ').focus(); $('#foQ').setSelectionRange(f.q.length, f.q.length); }, 350); };
  $$('[data-filt]').forEach((s) => s.onchange = () => { f[s.dataset.filt] = s.value; foIssues(); });
  $$('[data-dec]').forEach((s) => s.onchange = async () => { const i = F.issues.find((x) => x.id === s.dataset.dec); await api(`/api/final/projects/${FO.pid}/issues/${s.dataset.dec}`, { method: 'POST', body: { status: s.value, title: i.title } }); i.decision = s.value; toast('Saved'); });
  $$('[data-note]').forEach((s) => s.onchange = async () => { await api(`/api/final/projects/${FO.pid}/issues/${s.dataset.note}`, { method: 'POST', body: { note: s.value } }); toast('Note saved'); });
  $$('[data-seek]').forEach((a) => a.onclick = () => foShowAt(+a.dataset.seek));
  $$('[data-thumb]').forEach((a) => a.onclick = () => foShowThumb(F.issues.find((i) => i.id === a.dataset.thumb)));
  $$('[data-text]').forEach((a) => a.onclick = () => foShowText(F.issues.find((i) => i.id === a.dataset.text)));
}
function foShowAt(t) {
  $('#foSeek').innerHTML = `<div class="card"><video id="foVid" controls preload="metadata" src="/api/va/projects/${FO.pid}/video" style="width:100%;max-height:360px;border-radius:12px"></video></div>`;
  const v = $('#foVid'); v.addEventListener('loadedmetadata', () => { v.currentTime = t; v.play().catch(() => {}); }, { once: true });
  $('#foSeek').scrollIntoView({ behavior: 'smooth' });
}
function foShowThumb(i) {
  const b = i.target.box;
  $('#foSeek').innerHTML = `<div class="card"><div style="position:relative;max-width:640px"><img src="/api/ta/projects/${FO.pid}/img/${i.target.thumbId}" style="width:100%;border-radius:10px;display:block">
    ${b ? `<div class="fo-hl" style="left:${b[0] * 100}%;top:${b[1] * 100}%;width:${b[2] * 100}%;height:${b[3] * 100}%"></div>` : ''}</div><div class="dim">${esc(i.title)}${b ? '' : ' — affects the whole image'}</div></div>`;
  $('#foSeek').scrollIntoView({ behavior: 'smooth' });
}
function foShowText(i) {
  const txt = FO.F.package.description.original || FO.F.package.description.value;
  const k = txt.indexOf(i.target.text);
  $('#foSeek').innerHTML = `<div class="card"><pre class="ta-pre">${k < 0 ? esc(txt) : esc(txt.slice(0, k)) + '<mark>' + esc(i.target.text) + '</mark>' + esc(txt.slice(k + i.target.text.length))}</pre>${k < 0 ? '<div class="dim">The exact wording is no longer in the description.</div>' : ''}</div>`;
  $('#foSeek').scrollIntoView({ behavior: 'smooth' });
  setTimeout(() => $('#foSeek mark')?.scrollIntoView({ block: 'center' }), 300);
}
function foPolicy() {
  const F = FO.F;
  $('#foTab').innerHTML = `<p class="dim">Carried forward from every analyzer and kept separate. Statements or disclaimers never clear an unresolved content concern. “YouTube-Confirmed Violation” appears only when you supplied a YouTube notice.</p>
    ${F.policy.map((s) => `<div class="lbl">${esc(s.label)} — ${stPill(s.worst)}</div>${s.limit ? `<div class="warn">${esc(s.limit)}</div>` : ''}
      <div class="tbl-wrap" style="max-height:none"><table><tr><th>Check</th><th>From</th><th>Status</th><th>Explanation & evidence</th><th>Correction</th><th>Official source</th></tr>
      ${s.rows.map((r) => `<tr><td><b>${esc(r.title)}</b><div class="dim">${esc(r.group)}</div></td><td class="dim">${esc(r.analyzer)}</td><td>${stPill(r.status)}</td><td>${esc(r.explanation)}</td>
        <td>${r.corrections.map((c) => `<div>• ${esc(c)}</div>`).join('')}${r.missing.map((m) => `<div class="dim">Missing: ${esc(m)}</div>`).join('')}</td><td>${srcLinks(r.sources)}</td></tr>`).join('') || '<tr><td colspan=6 class="dim">Not assessed.</td></tr>'}</table></div>`).join('')}
    <div class="lbl">Production or design problems</div><div class="dim">Ordinary production and design problems are not policy findings — they're in the Issues tab (categories “production”, “thumbnail design”).</div>`;
}
function diffHtml(a, b) {
  const A = (a || '').split('\n'), B = (b || '').split('\n'), setA = new Set(A), setB = new Set(B);
  return `<div class="grid2"><div><div class="lbl">Original</div><pre class="ta-pre">${A.map((l) => (setB.has(l) ? esc(l) : `<span class="fo-del">${esc(l) || ' '}</span>`)).join('\n')}</pre></div>
    <div><div class="lbl">Final</div><pre class="ta-pre">${B.map((l) => (setA.has(l) ? esc(l) : `<span class="fo-add">${esc(l) || ' '}</span>`)).join('\n')}</pre></div></div>`;
}
function foPreview() {
  const F = FO.F, pk = F.package;
  const dur = F.summary.video.duration || 1;
  const chs = (pk.chapters.value || '').split('\n').map((l) => l.match(/^\s*((?:\d+:)?\d+:\d{2})\s+(.*)$/)).filter(Boolean).map((m) => ({ t: m[1].split(':').reduce((a, x) => a * 60 + +x, 0), title: m[2] }));
  const firstLines = pk.description.value.split('\n').filter((l) => l.trim()).slice(0, 2).join(' ');
  $('#foTab').innerHTML = `<div class="grid2"><div><div class="lbl">How it looks in search (approximate)</div>
      <div class="fo-yt">${pk.thumbnail.id ? `<img src="/api/ta/projects/${FO.pid}/img/${pk.thumbnail.id}">` : '<div class="fo-noimg">no thumbnail</div>'}
        <div><div class="fo-yt-t">${esc(pk.title.value)}</div><div class="dim">${esc(F.summary.channel || 'Your channel')}</div><div class="dim fo-yt-d">${esc(firstLines.slice(0, 160))}${firstLines.length > 160 ? '…' : ''}</div></div></div>
      <div class="fo-yt sm mt">${pk.thumbnail.id ? `<img src="/api/ta/projects/${FO.pid}/img/${pk.thumbnail.id}">` : ''}<div><div class="fo-yt-t">${esc(pk.title.value.length > 60 ? pk.title.value.slice(0, 60) + '…' : pk.title.value)}</div><div class="dim">phone / suggested size</div></div></div>
      <div class="lbl">Original vs final</div>${F.comparison.title.original !== F.comparison.title.final ? `<div>Title: <span class="fo-del">${esc(F.comparison.title.original)}</span> → <span class="fo-add">${esc(F.comparison.title.final)}</span></div>` : '<div class="dim">Title unchanged.</div>'}</div>
    <div>${F.hasVideo ? `<video id="foPrevVid" controls preload="metadata" src="/api/va/projects/${FO.pid}/video" style="width:100%;border-radius:12px"></video>
      <div class="fo-track">${F.markers.map((m) => `<i class="${{ Blocking: 'b', Important: 'i', Optional: 'o' }[m.priority]}" style="left:${(m.t / dur) * 100}%" title="${esc(tsf(m.t) + ' ' + m.title)}" data-m="${m.t}"></i>`).join('')}</div>
      <div class="dim">${F.markers.length} issue markers · red = blocking, amber = important</div>` : '<div class="dim">No video.</div>'}
      <div class="lbl">Chapters</div>${chs.map((c) => `<div><a class="ts" data-ch="${c.t}">${tsf(c.t)}</a> ${esc(c.title)}</div>`).join('') || '<div class="dim">No chapters.</div>'}</div></div>
    <div class="lbl">Description: original vs final</div>${diffHtml(F.comparison.description.original, F.comparison.description.final)}
    <div class="lbl">Remaining actions</div>${F.checklist.filter((c) => !c.done).map((c) => `<div>☐ ${esc(c.item)}</div>`).join('') || '<div class="yes">Nothing left.</div>'}`;
  const v = $('#foPrevVid');
  $$('[data-m],[data-ch]').forEach((x) => x.onclick = () => { if (v) { v.currentTime = +(x.dataset.m ?? x.dataset.ch); v.play().catch(() => {}); } });
}
function foCompetitors() {
  const C = FO.F.competitors;
  $('#foTab').innerHTML = `<div class="lbl">Reference channels & collection dates</div><table class="mini"><tr><th>Channel</th><th>Videos</th><th>Median views</th><th>Uploads / month</th><th>Collected</th></tr>
      ${C.channels.map((c) => `<tr><td>${esc(c.channel)}</td><td class="n">${c.videos}</td><td class="n">${c.medianViews != null ? num(c.medianViews) : 'Not Available'}</td><td class="n">${c.uploadsPerMonth ?? 'Not Available'}</td><td class="dim">${c.collected ? new Date(c.collected).toLocaleString() : 'Not Available'}</td></tr>`).join('') || '<tr><td colspan=5 class="dim">No reference channels.</td></tr>'}</table>
    <div class="lbl">Patterns observed</div>${C.patterns.map((p) => `<div>• ${esc(p)}</div>`).join('') || '<div class="dim">Run the SEO Analyzer.</div>'}
    <div class="lbl">How recommendations were adapted to your video</div>${C.adaptation.map((p) => `<div>• ${esc(p)}</div>`).join('')}
    <div class="lbl">Important uncertainties</div>${C.uncertainty.map((p) => `<div class="dim">• ${esc(p)}</div>`).join('')}
    <div class="lbl">Scores used and what they are</div><table class="mini"><tr><th>Score</th><th>Kind</th><th>How it's made</th></tr>${C.scoring.map((s) => `<tr><td>${esc(s.score)}</td><td><b>${esc(s.kind)}</b></td><td class="dim">${esc(s.how)}</td></tr>`).join('')}</table>
    <div class="advice mt">${esc(C.scoreNote)}</div>`;
}
function foHistory() {
  const H = FO.F.history.slice().reverse();
  $('#foTab').innerHTML = `<p class="dim">Every change to the title, description, tags and script — and every final selection — is kept. Analyzer results keep their own versions (Overview → “Result from”).</p>
    ${H.map((h, n) => `<details class="mt"><summary><b>${esc(h.field)}</b> <span class="dim">${new Date(h.at * 1000).toLocaleString()}</span></summary>
      ${h.old !== undefined && typeof h.value === 'string' ? diffHtml(typeof h.old === 'string' ? h.old : JSON.stringify(h.old), h.value) : `<pre class="ta-pre">${esc(typeof h.value === 'string' ? h.value : JSON.stringify(h.value, null, 1))}</pre>`}</details>`).join('') || '<div class="dim">No changes yet.</div>'}`;
}
function foNotes() {
  const F = FO.F;
  const list = (arr, kind) => arr.map((n) => `<div class="ta-idea"><div class="row sp"><span class="dim">${new Date(n.at * 1000).toLocaleString()}${n.author ? ' · ' + esc(n.author) : ''}</span><button class="btn sm danger" data-ndel="${n.id}" data-kind="${kind}">Delete</button></div>${esc(n.text)}${n.link ? `<div><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.link)}</a></div>` : ''}</div>`).join('') || '<div class="dim">None yet.</div>';
  $('#foTab').innerHTML = `<div class="grid2"><div><div class="lbl">Reviewer notes (for the editor or channel manager)</div>
      <input id="foAuthor" placeholder="Your name (optional)" class="full"><textarea id="foNote" rows="3" class="full mt" placeholder="Comment…"></textarea><div class="row mt"><button class="btn sm primary" id="foNoteAdd">Add note</button></div>${list(F.notes, 'notes')}
      <div class="lbl">Evidence records (licences, sources, asset info, production notes)</div>
      <textarea id="foEv" rows="2" class="full" placeholder="e.g. Footage licensed from …, licence #…"></textarea><input id="foEvLink" class="full mt" placeholder="Link (optional)">
      <div class="row mt"><button class="btn sm primary" id="foEvAdd">Add evidence</button></div>${list(F.evidence, 'evidence')}</div>
    <div><div class="lbl">Optional: performance follow-up (after publishing)</div>
      <p class="dim">Export a CSV from YouTube Studio → Analytics → Advanced mode, paste it here. It's stored next to what was recommended so you can compare later — the tool never predicted these numbers.</p>
      <textarea id="foAn" rows="6" class="full" placeholder="Paste CSV…"></textarea><div class="row mt"><button class="btn sm primary" id="foAnAdd">Import analytics</button></div>
      ${F.analytics.map((a) => `<div class="ta-idea"><div class="dim">${new Date(a.at * 1000).toLocaleString()} · package title “${esc(a.packageTitle)}” · thumbnail ${esc(a.thumbnail || '—')} · primary keyword ${esc(a.primaryKeyword || '—')}</div>
        <table class="mini"><tr><th>Video</th><th>Views</th><th>Impressions</th><th>CTR %</th><th>Avg view duration</th></tr>${a.rows.slice(0, 15).map((r) => `<tr class="${r.matchesThisVideo ? 'yes' : ''}"><td>${esc(r.title)}</td><td class="n">${esc(r.views || '—')}</td><td class="n">${esc(r.impressions || '—')}</td><td class="n">${esc(r.ctr || '—')}</td><td class="n">${esc(r.avd || '—')}</td></tr>`).join('')}</table></div>`).join('')}</div></div>`;
  const add = async (kind, text, extra = {}) => { if (!text.trim()) return; const r = await api(`/api/final/projects/${FO.pid}/notes`, { method: 'POST', body: { kind, text, ...extra } }); FO.F.notes = r.notes; FO.F.evidence = r.evidence; foNotes(); };
  $('#foNoteAdd').onclick = () => add('notes', $('#foNote').value, { author: $('#foAuthor').value });
  $('#foEvAdd').onclick = () => add('evidence', $('#foEv').value, { link: $('#foEvLink').value });
  $$('[data-ndel]').forEach((b) => b.onclick = async () => { const r = await api(`/api/final/projects/${FO.pid}/notes`, { method: 'POST', body: { kind: b.dataset.kind, delete: b.dataset.ndel } }); FO.F.notes = r.notes; FO.F.evidence = r.evidence; foNotes(); });
  $('#foAnAdd').onclick = async () => { try { const r = await api(`/api/final/projects/${FO.pid}/analytics`, { method: 'POST', body: { text: $('#foAn').value } }); FO.F.analytics = r.analytics; toast('Imported'); foNotes(); } catch (e) { toast(e.message, true); } };
}
function foExport() {
  const F = FO.F;
  const b = (fmt, l, d, extra = '') => `<div class="row sp mt"><div><b>${l}</b><div class="dim">${d}</div></div><div class="row">${extra}<button class="btn" data-fx="${fmt}">Download</button></div></div>`;
  $('#foTab').innerHTML = `${F.readiness.status !== 'Ready for Creator Review' ? `<div class="advice" style="border-color:var(--amber)">Status: <b>${esc(F.readiness.status)}</b> — exports are allowed and say so on every report, with the unresolved items listed.</div>` : ''}
    ${b('pdf', 'PDF', 'Readable final report: readiness, package, consistency, issues, policy, competitor evidence.')}
    ${b('xlsx', 'XLSX', 'Issues, keywords, titles, policy, consistency, competitors and revision tracking.')}
    ${b('csv', 'CSV', 'One table at a time for other tools.', `<select id="foCsv">${['issues', 'keywords', 'titles', 'policy', 'consistency', 'history'].map((t) => `<option>${t}</option>`).join('')}</select>`)}
    ${b('json', 'JSON', 'Complete structured results for reuse and integration.')}
    ${b('txt', 'TXT', 'Copy-ready title, description, tags and chapters.')}
    ${b('srt', 'SRT', 'Captions (when timing is available).')}${b('vtt', 'VTT', 'Captions (WebVTT).')}
    ${b('zip', 'ZIP package', 'upload/ (title, description, chapters, tags, hashtags, renamed thumbnail, captions) + reports/ (PDF, XLSX, JSON, CSV). Saved by project and version.',
      `<label class="chk"><input type="checkbox" id="foVidInc"> include the video file (large)</label>`)}
    <p class="dim mt">Package generation only prepares files. Nothing is published to YouTube from this tool. The video is exported as the reviewed original — never labelled as corrected.</p>`;
  $$('[data-fx]').forEach((x) => x.onclick = () => {
    const fmt = x.dataset.fx;
    const q = fmt === 'csv' ? `&table=${$('#foCsv').value}` : fmt === 'zip' ? `&video=${$('#foVidInc').checked ? 1 : 0}` : '';
    if (fmt === 'zip') toast('Building the package…');
    download(`/api/final/projects/${FO.pid}/export?fmt=${fmt}${q}`, null, `final.${fmt}`);
  });
}
function seoTickAll() { seoTick(); foTick(); }
