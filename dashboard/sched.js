/* Adlevelify Avenger 1 — Phase 4 · Upload Schedule Analyzer. Uses the Video Analyzer's projects. */
const SC = { st: null, rep: null, pid: null, wasRunning: false };
const SC_TABS = [['verdict', 'Final verdict'], ['times', 'Days & times'], ['cadence', 'Cadence'], ['competition', 'Crowded vs open slots'], ['channels', 'Each channel'], ['method', 'How it works'], ['export', 'Export']];
const TZS = ['Asia/Karachi', 'UTC', 'Asia/Dubai', 'Asia/Kolkata', 'Europe/London', 'Europe/Berlin', 'America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles', 'Australia/Sydney'];
const liftCol = (l) => (l == null ? 'var(--dim)' : l >= 1.25 ? 'var(--mint)' : l >= 1.05 ? '#a8e6b8' : l > 0.95 ? 'var(--text)' : l > 0.8 ? 'var(--amber)' : 'var(--red)');
const liftTxt = (l) => (l == null ? '—' : (+l).toFixed(2) + '×');
const verdTag = (v, l) => {
  if (v === 'clear') return l >= 1 ? '<span class="yes">clearly better</span>' : '<span class="no">clearly worse</span>';
  if (v === 'suggestive') return Math.abs((l || 1) - 1) < 0.05 ? '<span class="dim">no clear difference</span>' : l > 1 ? '<span class="warn">leans better</span>' : '<span class="warn">leans worse</span>';
  return `<span class="dim">${esc(v)}</span>`;
};
const heatBg = (l) => (l > 0.95 && l < 1.05 ? '#3a4058' : liftCol(l));
const heatFg = (l) => (l > 0.95 && l < 1.05 ? 'var(--text)' : '#111');

async function pageSchedule() {
  const body = $('#pageBody');
  await vaLoadProjects();
  if (!VA.projects.length) { body.innerHTML = `<div class="card"><h3><span class="d"></span>Start on the Video Analyzer page</h3><p>Create a video project there first (with reference channels), or add channel links here after creating one.</p><a class="btn primary" href="#video">Open Video Analyzer</a></div>`; return; }
  if (!sharedPid('schedule') || !VA.projects.some((p) => p.id === sharedPid('schedule'))) setSharedPid(VA.projects[0].id);
  SC.pid = sharedPid('schedule'); view('schedule').pid = SC.pid;
  try { SC.st = await api(`/api/sched/projects/${SC.pid}`); } catch (e) { SC.st = null; }
  SC.rep = null;
  if (SC.st?.reports?.length) { try { SC.rep = await api(`/api/sched/projects/${SC.pid}/report`); } catch (e) { SC.rep = null; } }
  const O = SC.st?.options || {};
  const opt = (v, l, cur) => `<option value="${esc(v)}" ${String(cur) === String(v) ? 'selected' : ''}>${esc(l)}</option>`;
  body.innerHTML = `<div class="card"><div class="row sp"><div class="row"><span class="lbl" style="margin:0">Video project</span>
      <select id="taPid" style="min-width:320px">${VA.projects.map((p) => `<option value="${p.id}" ${p.id === SC.pid ? 'selected' : ''}>${esc(p.name || 'Untitled')} — ${esc(p.title || '')}</option>`).join('')}</select></div>
      <div class="row"><label class="chk"><input type="checkbox" id="scRefresh"> Re-read channels from the API (ignore 24 h cache)</label><button class="btn primary" id="taRun">${SC.rep ? 'Re-check schedule' : 'Analyse upload schedule'}</button></div></div>
    <div class="grid2 mt"><div>
      <div class="lbl">Channels to learn from</div>
      <label class="chk" style="display:flex"><input type="checkbox" id="scRefs" ${O.useRefs ? 'checked' : ''}> This project's reference channels (no API units — uses the saved channel data)</label>
      <div class="dim">${(SC.st?.refs || []).map((r) => `${esc(r.title)} (${r.videos} videos, collected ${r.collected ? new Date(r.collected).toLocaleDateString() : '—'})`).join(' · ') || 'None selected on the Video Analyzer page.'}</div>
      <div class="lbl">More channels by link (up to 6 — read with your YouTube API key)</div>
      <textarea id="scLinks" rows="4" class="full" placeholder="https://www.youtube.com/@ChannelOne&#10;@ChannelTwo&#10;UC… channel ID">${esc((O.links || []).join('\n'))}</textarea>
      <div class="dim">${SC.st?.hasKey ? 'API key connected.' : '<span class="warn">No API key yet — add it on the Channel JSON Scraper page to use links.</span>'} Cost ≈ 2 units per channel + 1 unit per 50 videos. Results are cached for 24 h.</div></div>
    <div><div class="sys">
      <div>Content<br><select id="scContent">${opt('long', 'Long-form only', O.content)}${opt('short', 'Shorts only (≤ 60 s)', O.content)}${opt('all', 'All uploads', O.content)}</select></div>
      <div>Videos to scan per linked channel<br><select id="scMax">${[200, 500, 1000, 2000].map((n) => opt(n, 'Up to ' + n.toLocaleString(), O.maxVideos)).join('')}</select></div>
      <div>Show times in<br><select id="scTz">${TZS.map((z) => opt(z, z === 'Asia/Karachi' ? 'Karachi (GMT+5)' : z, O.tz)).join('')}</select></div>
      <div>Rank videos by<br><select id="scRank">${opt('rel', 'Vs the channel\'s typical video (fairest)', O.rankBy)}${opt('views', 'Total views', O.rankBy)}${opt('vpd', 'Views per day', O.rankBy)}</select></div>
      <div>Period<br><select id="scRec">${opt(0, 'All analysed uploads', O.recencyDays)}${opt(365, 'Last 12 months', O.recencyDays)}${opt(180, 'Last 6 months', O.recencyDays)}</select></div>
      <div>Uploads you can make per week<br><select id="scWeek">${opt(0, 'Match competitors', O.perWeek)}${[1, 2, 3, 4, 5, 7].map((n) => opt(n, n + ' per week', O.perWeek)).join('')}</select></div></div>
      <div class="lbl">Optional — your own audience (strongest evidence for YOUR channel)</div>
      <div class="sys"><div>Audience timezone (as shown in YouTube Studio)<br><select id="scAudTz">${opt('', 'Same as above', O.audienceTz)}${TZS.map((z) => opt(z, z, O.audienceTz)).join('')}</select></div>
        <div>Your viewers' peak hours (0–23)<br><input id="scPeaks" placeholder="e.g. 20, 21" value="${esc((O.audiencePeaks || []).join(', '))}"><div class="dim">Studio → Analytics → Audience → “When your viewers are on YouTube”</div></div></div></div></div>
    <div id="taProg"></div></div><div id="scReport"></div>`;
  $('#taPid').onchange = (e) => { setSharedPid(e.target.value); view('schedule').pid = e.target.value; pageSchedule(); };
  const save = async () => api(`/api/sched/projects/${SC.pid}/options`, { method: 'POST', body: {
    useRefs: $('#scRefs').checked, links: $('#scLinks').value, content: $('#scContent').value, maxVideos: +$('#scMax').value, tz: $('#scTz').value, rankBy: $('#scRank').value,
    recencyDays: +$('#scRec').value, perWeek: +$('#scWeek').value, audienceTz: $('#scAudTz').value, audiencePeaks: $('#scPeaks').value } });
  $$('#scRefs, #scContent, #scMax, #scTz, #scRank, #scRec, #scWeek, #scAudTz').forEach((x) => x.onchange = save);
  $('#scLinks').onchange = save; $('#scPeaks').onchange = save;
  $('#taRun').onclick = async () => {
    try { await save(); await api(`/api/sched/projects/${SC.pid}/run`, { method: 'POST', body: { refresh: $('#scRefresh').checked } }); toast('Schedule analysis started'); SC.wasRunning = true; await poll(); }
    catch (e) { toast(e.message, true); }
  };
  schedTick();
  if (SC.rep) schedReport();
}
function schedTick() {
  if (S.page !== 'schedule' || !SC.pid) return;
  const job = jobFor('schedule_analyze', SC.pid);
  const el = $('#taProg');
  if (el) { el.innerHTML = progHtml(job, 'schedule_analyze', SC.pid); $$('[data-cancel]', el).forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }); poll(); }); }
  if ($('#taRun')) $('#taRun').disabled = !!job;
  if (SC.wasRunning && !job) {
    SC.wasRunning = false;
    const last = (S.status?.jobs || []).find((j) => j.type === 'schedule_analyze' && j.projectId === SC.pid);
    if (last?.status === 'done') { toast('Schedule analysis finished'); view('schedule').tab = 'verdict'; pageSchedule(); }
  }
  if (job) SC.wasRunning = true;
}
function schedReport() {
  const v = view('schedule'), R = SC.rep;
  const tab = SC_TABS.some(([k]) => k === v.tab) ? v.tab : 'verdict';
  $('#scReport').innerHTML = `<div class="card"><div class="dim">${R.channels.filter((c) => !c.skipped).length} channels · ${R.pooledVideos} videos compared · times in ${esc(R.zone)} · ${esc(R.content)} · analysed ${new Date(R.createdAt * 1000).toLocaleString()}${R.apiUnits ? ` · ${R.apiUnits} API units used` : ''}</div>
    ${(R.failures || []).length ? `<div class="advice" style="border-color:var(--red)"><b>Skipped:</b> ${R.failures.map((f) => `${esc(f.channel)} — ${esc(f.reason)}`).join('<br>')}</div>` : ''}
    ${(R.notes || []).map((n) => `<div class="warn">• ${esc(n)}</div>`).join('')}
    <div class="ctabs mt">${SC_TABS.map(([k, l]) => `<button data-sctab="${k}" class="${k === tab ? 'on' : ''}">${l}</button>`).join('')}</div><div id="scTab"></div></div>`;
  $$('[data-sctab]').forEach((b) => b.onclick = () => { v.tab = b.dataset.sctab; schedReport(); });
  ({ verdict: scVerdict, times: scTimes, cadence: scCadence, competition: scCompetition, channels: scChannels, method: scMethod, export: scExport }[tab])();
}
function scVerdict() {
  const R = SC.rep, V = R.verdict, T = V.times;
  const cell = (l, b, d) => `<div class="tile"><div class="k">${l}</div><div class="v" style="font-size:18px">${b}</div><div class="dim">${d}</div></div>`;
  $('#scTab').innerHTML = `<div class="ta-verdict good"><div class="dim" style="text-transform:uppercase;letter-spacing:.08em;font-weight:800">Final verdict · best time to upload — ${R.channels.filter((c) => !c.skipped).length > 1 ? 'combined across channels' : esc(R.channels[0].channel.title)}</div>
      <div class="big" style="font-size:30px">Upload on ${esc(T.local.day)}s at ${esc(T.local.time)} <span style="color:var(--mint)">${esc(R.zone === 'Asia/Karachi' ? 'PKT' : R.zone)}</span></div>
      <div>${R.zone !== 'UTC' ? `Same moment in UTC: <b>${esc(T.utc.day)} ${esc(T.utc.time)}</b> · ` : ''}${T.audience ? `your audience's time: <b>${esc(T.audience.day)} ${esc(T.audience.time)}</b> · ` : ''}best 3-hour window: <b>${esc(V.block)}</b></div></div>
    <div class="tiles mt">
      ${cell('Why this day', esc(V.dayFull), `Uploads on this day did <b style="color:${liftCol(V.dayLift)}">${liftTxt(V.dayLift)}</b> the channels' typical video (90 % interval ${liftTxt(V.dayCi[0])}–${liftTxt(V.dayCi[1])}, ${V.dayN} videos).`)}
      ${cell('Why this time', esc(V.block), `This window: ${liftTxt(V.blockLift)} (${V.blockN} videos). The exact hour: ${liftTxt(V.hourLift)} (${V.hourN || 0} videos).`)}
      ${cell('Confidence', esc(V.confidence), V.why.map(esc).join('; '))}
      ${cell('Weekly plan', `${V.plan.perWeek}× per week`, `${esc(V.plan.days.join(' & '))} at ${esc(V.plan.time)}`)}</div>
    <p class="mt"><b>Do this:</b> schedule this video for <b>${esc(V.next[0])}</b>${V.runner ? ` — if that day doesn't suit you, the runner-up is <b>${esc(V.runner.day)}</b> (${liftTxt(V.runner.lift)}, ${V.runner.n} videos)` : ''}.
      ${V.avoid ? ` Avoid <b>${esc(V.avoid.day)}s</b> — ${liftTxt(V.avoid.lift)} of typical across ${V.avoid.n} videos.` : ''}</p>
    <div class="lbl">Next three slots</div>${V.next.map((n) => `<div>• ${esc(n)} <span class="dim">(${esc(R.zone)})</span></div>`).join('')}
    ${V.audience ? `<div class="lbl">Your own audience</div><div class="advice">Your viewers peak around ${V.audience.peaksLocal.map((h) => esc(clock12(h))).join(', ')} (${esc(R.zone)}). Publishing ~1–2 h earlier: ${V.audience.publishBefore.map((h) => esc(clock12(h))).join(', ')} —
      ${V.audience.overlapsBest ? '<b class="yes">this overlaps the competitor-proven window.</b>' : '<b class="warn">this differs from the competitor-proven window — your own audience data should usually win for your channel.</b>'}<div class="dim mt">${esc(V.audience.note)}</div></div>` : '<div class="dim mt">Tip: add your viewers\' peak hours from YouTube Studio (optional fields above) — that is the strongest evidence for your own channel.</div>'}
    ${V.openSlots.length ? `<div class="lbl">Open slots worth testing</div>${V.openSlots.map((s) => `<div>• ${esc(s.day)} ${esc(s.window)} — ${liftTxt(s.lift)} (${s.n} videos), only ${s.crowd} competitor upload(s) there in the last 6 months</div>`).join('')}` : ''}
    <p class="dim mt">${esc(V.honest)}</p>`;
}
function clock12(h) { return `${(h % 12) || 12}:00 ${h < 12 ? 'AM' : 'PM'}`; }
function scTimes() {
  const S_ = SC.rep.slots;
  const max = Math.max(...S_.days.map((d) => d.lift || 0), 1.2);
  const bars = S_.days.map((d) => `<div class="sc-bar"><div class="sc-b" style="height:${Math.max(3, ((d.lift || 0) / max) * 110)}px;background:${liftCol(d.lift)}" title="${d.n} videos"></div>
    <div class="dim">${d.day}</div><div class="n">${liftTxt(d.lift)}</div><div class="dim">${d.n}</div></div>`).join('');
  const heat = (key, fmt) => `<table class="sc-heat"><tr><th></th>${S_.blocks.map((b) => `<th>${esc(b.label.replace(/:00/g, ''))}</th>`).join('')}</tr>
    ${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((d) => `<tr><th>${d}</th>${S_.blocks.map((b) => { const c = S_.heat.find((x) => x.day === d && x.block === b.block); return fmt(c); }).join('')}</tr>`).join('')}</table>`;
  $('#scTab').innerHTML = `<div class="advice">1.00× = the channel's typical video of the same age. Numbers under each bar = how many videos it rests on. Small groups are pulled toward 1.00× so they can't look extreme.</div>
    <div class="lbl">By day of the week</div><div class="sc-bars">${bars}</div>
    <div class="lbl">Performance by day × time window (${esc(SC.rep.zone)})</div>${heat('lift', (c) => `<td style="background:${c.n ? heatBg(c.lift) : 'transparent'};color:${c.n ? heatFg(c.lift) : 'var(--dim)'}" title="${c.n} videos, ${c.crowd} competitor uploads in 6 months">${c.n ? liftTxt(c.lift) : '·'}<small>${c.n || ''}</small></td>`)}
    <div class="lbl">When they post (habit, last 6 months) — crowded cells are busy</div>${heat('crowd', (c) => `<td style="background:rgba(124,222,199,${Math.min(0.85, c.crowd / Math.max(1, SC.rep.crowdTotal) * 12)})">${c.crowd || '·'}</td>`)}
    <div class="lbl">Each time window</div><table class="mini"><tr><th>Window</th><th>Uploads</th><th>Share</th><th>Vs typical</th><th>90 % interval</th><th>Result</th></tr>
      ${S_.blocks.map((b) => `<tr><td>${esc(b.label)}</td><td class="n">${b.posts}</td><td class="n">${Math.round(b.share * 100)}%</td><td class="n" style="color:${liftCol(b.lift)}">${liftTxt(b.lift)}</td><td class="n dim">${b.n ? liftTxt(b.lo) + '–' + liftTxt(b.hi) : '—'}</td><td>${verdTag(b.verdict, b.lift)}</td></tr>`).join('')}</table>
    ${!S_.variation.hours ? `<div class="warn mt">${Math.round(S_.variation.habitBlockShare * 100)}% of uploads are in ${esc(S_.variation.habitBlock)} — other hours have too few uploads to compare.</div>` : ''}`;
}
function scCadence() {
  const C = SC.rep.channels.filter((c) => !c.skipped);
  $('#scTab').innerHTML = `<div class="tbl-wrap" style="max-height:none"><table><tr><th>Channel</th><th>Uploads / week (all)</th><th>Last 90 days</th><th>Typical gap</th><th>Rhythm</th><th>Did longer or shorter gaps do better?</th></tr>
    ${C.map((c) => { const k = c.cadence || {}; return `<tr><td><b>${esc(c.channel.title)}</b></td><td class="n">${k.perWeekAll ?? '—'}</td><td class="n">${k.perWeek90d ?? '—'}</td><td class="n">${k.medianGapDays ?? '—'} days</td><td>${esc(k.consistency || '—')}</td>
      <td>${(k.gapEffect || []).map((g) => `<div>${esc(g.gap)}: <b style="color:${liftCol(g.lift)}">${liftTxt(g.lift)}</b> <span class="dim">(${g.n} videos)</span> ${verdTag(g.verdict, g.lift)}</div>`).join('')}</td></tr>`; }).join('')}</table></div>
    <p class="dim mt">If uploads that came right after another upload did worse, the channel may be splitting its own audience. A regular rhythm helps your audience know when to expect you; it is not a YouTube ranking rule.</p>`;
}
function scCompetition() {
  const V = SC.rep.verdict;
  $('#scTab').innerHTML = `<div class="grid2"><div><div class="lbl">Crowded slots (many reference uploads, last 6 months)</div>${V.crowded.map((c) => `<div>• ${esc(c.day)} ${esc(c.window)} — ${c.crowd} uploads · performance ${liftTxt(c.lift)}</div>`).join('') || '<div class="dim">No slot stands out as crowded.</div>'}</div>
    <div><div class="lbl">Open slots that still performed well</div>${V.openSlots.map((c) => `<div>• ${esc(c.day)} ${esc(c.window)} — ${liftTxt(c.lift)} (${c.n} videos) · only ${c.crowd} competitor uploads</div>`).join('') || '<div class="dim">None with enough evidence.</div>'}</div></div>
    <p class="dim mt">Posting when the channels your audience also watches are quiet can help a new upload stand out on the home feed — but it's a hypothesis to test on your own channel, not a proven rule.</p>`;
}
function scChannels() {
  const R = SC.rep;
  const NAMES = { top: ['tier-top', 'Top · most popular'], mid: ['tier-mid', 'Median · typical'], low: ['tier-low', 'Bottom · least popular'] };
  const row = (v, rank) => `<tr><td class="n dim">${rank}</td><td><a href="https://www.youtube.com/watch?v=${esc(v.videoId)}" target="_blank" rel="noopener">${esc(v.title)}</a><div class="dim">${Math.round(v.age)} days old · ${v.duration ? tsf(v.duration) : ''}</div></td>
    <td class="n">${num(v.views)}</td><td class="n">${num(Math.round(v.vpd))}</td><td class="n" style="color:${liftCol(v.rel)}">${liftTxt(v.rel)}</td>
    <td><b>${esc(v.utc.day)}</b><div class="dim">${esc(v.utc.date)} · ${esc(v.utc.time)} UTC</div></td>${R.zone === 'UTC' ? '' : `<td><b>${esc(v.local.day)}</b><div class="dim">${esc(v.local.date)} · ${esc(v.local.time)} ${esc(R.zone === 'Asia/Karachi' ? 'PKT' : '')}</div></td>`}</tr>`;
  $('#scTab').innerHTML = R.channels.map((c) => c.skipped ? `<div class="advice" style="border-color:var(--amber)"><b>${esc(c.channel.title)}</b> — only ${c.usable} usable videos; left out.</div>` :
    `<div class="card" style="margin:12px 0"><div class="row sp"><b style="font:800 17px Urbanist">${esc(c.channel.title)}</b><span class="dim">${c.channel.subs != null ? num(c.channel.subs) + ' subscribers · ' : ''}${c.usable} videos · median ${num(c.medianViews)} views · ${c.young} too new · ${esc(c.source)}</span></div>
      ${c.best ? `<div class="advice"><b>Verdict for ${esc(c.channel.title)}:</b> ${esc(c.best.times.local.day)}s at ${esc(c.best.times.local.time)} (${esc(c.best.times.utc.day)} ${esc(c.best.times.utc.time)} UTC) · ${liftTxt(c.best.dayLift)} on ${c.best.dayN} videos · confidence ${esc(c.confidence)}${c.best.runner ? ' · runner-up ' + esc(c.best.runner) : ''}${c.best.avoid ? ' · avoid ' + esc(c.best.avoid) : ''}
        ${!c.slots.variation.hours ? `<div class="warn">Posts ${Math.round(c.slots.variation.habitBlockShare * 100)}% of the time in ${esc(c.slots.variation.habitBlock)} — its data can't compare hours.</div>` : ''}</div>` : ''}
      ${c.tiers.map((t) => `<div class="lbl ${NAMES[t.tier][0]}">${NAMES[t.tier][1]} — ranks ${t.from}–${t.from + t.videos.length - 1} of ${c.usable}</div>
        <div class="tbl-wrap" style="max-height:none"><table><tr><th>#</th><th>Video</th><th>Views</th><th>Views/day</th><th>Vs typical</th><th>Published — UTC</th>${R.zone === 'UTC' ? '' : `<th>Published — ${esc(R.zone)}</th>`}</tr>${t.videos.map((v, i) => row(v, t.from + i)).join('')}</table></div>`).join('')}</div>`).join('');
}
function scMethod() {
  $('#scTab').innerHTML = `<div class="lbl">How the verdict is made</div>${SC.rep.method.map((m) => `<div>• ${esc(m)}</div>`).join('')}
    <div class="lbl">Limits</div><div class="dim">${esc(SC.rep.verdict.honest)} Your own audience data in YouTube Studio is better evidence for your channel than any competitor pattern.</div>`;
}
function scExport() {
  const b = (fmt, l, d) => `<div class="row sp mt"><div><b>${l}</b><div class="dim">${d}</div></div><button class="btn" data-scx="${fmt}">Download</button></div>`;
  $('#scTab').innerHTML = b('csv', 'CSV — every ranked video', 'Top / median / bottom per channel with views, views/day, vs typical, publish day/date/time in UTC and your timezone.') + b('json', 'JSON — full results', 'Everything, also used by the Final Output page.');
  $$('[data-scx]').forEach((x) => x.onclick = () => download(`/api/sched/projects/${SC.pid}/export?fmt=${x.dataset.scx}`, null, `schedule.${x.dataset.scx}`));
}
