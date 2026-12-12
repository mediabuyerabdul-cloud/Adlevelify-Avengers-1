const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const send = (msg) => chrome.runtime.sendMessage(msg);
let mode = 'single';

// tabs
$$('nav button').forEach((b) => b.onclick = () => {
  $$('nav button').forEach((x) => x.classList.toggle('active', x === b));
  $$('.tab').forEach((t) => t.classList.toggle('active', t.id === b.dataset.tab));
});
$$('.seg button').forEach((b) => b.onclick = () => {
  mode = b.dataset.mode;
  $$('.seg button').forEach((x) => x.classList.toggle('on', x === b));
  $('#singleUrl').classList.toggle('hidden', mode !== 'single');
  $('#multiUrl').classList.toggle('hidden', mode !== 'multi');
});

function parseUrls() {
  const raw = mode === 'single' ? $('#singleUrl').value : $('#multiUrl').value;
  return [...new Set(raw.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean))];
}

$('#start').onclick = async () => {
  const urls = parseUrls();
  if (!urls.length) { $('#singleUrl').focus(); return; }
  const tabs = $$('.tabchk').filter((c) => c.checked).map((c) => c.value);
  await send({ type: 'saveSettings', settings: { tabs: tabs.length ? tabs : ['videos'], transcripts: $('#transcripts').checked, maxVideos: Number($('#maxVideos').value) || 0 } });
  await send({ type: 'scrape', urls });
  $('[data-tab=results]').click();
  refresh();
};

function fmtStage(p) {
  if (!p) return '';
  const pct = p.total ? ` · <b>${p.done}/${p.total}</b>` : '';
  return `${p.stage}${pct}${p.current ? ` — ${escapeHtml(String(p.current).slice(0, 40))}` : ''}`;
}
const escapeHtml = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

async function download(id, title) {
  const data = await send({ type: 'result', id });
  if (!data) return;
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  const safe = (title || data.channel?.handle || 'channel').replace(/[^\w@\- ]+/g, '').trim().replace(/\s+/g, '_');
  a.download = `${safe}_${new Date().toISOString().slice(0, 10)}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

let lastRunsSig = '';
function renderRuns(runs, paired) {
  // Only rebuild when something changed — rebuilding every second swallowed clicks on the buttons.
  const sig = JSON.stringify([runs, !!paired]);
  if (sig === lastRunsSig) return;
  lastRunsSig = sig;
  $('#runCount').textContent = runs.length || '';
  $('#noRuns').classList.toggle('hidden', runs.length > 0);
  $('#runs').innerHTML = runs.map((r) => {
    const pct = r.progress && r.progress.total ? Math.round((r.progress.done / r.progress.total) * 100) : (r.status === 'done' ? 100 : 4);
    let status = '';
    if (r.status === 'queued') status = 'Queued';
    else if (r.status === 'running') status = fmtStage(r.progress) || 'Starting…';
    else if (r.status === 'done') status = `<b>${r.stats.videos}</b> videos · <b>${r.stats.withTranscript}</b> transcripts${r.stats.errors ? ` · <span style="color:var(--amber)">${r.stats.errors} with errors</span>` : ''}${r.synced ? ' · synced to dashboard' : ''}`;
    else if (r.status === 'cancelled') status = 'Cancelled — nothing was saved';
    else if (r.status === 'error') status = escapeHtml(r.error || 'Error');
    const acts = [];
    if (r.status === 'done') acts.push(`<button data-act="dl" data-id="${r.id}">Download JSON</button>`);
    if (r.status === 'done' && paired && !r.synced) acts.push(`<button data-act="sync" data-id="${r.id}">Send to dashboard</button>`);
    if (r.status === 'error' || r.status === 'cancelled') acts.push(`<button data-act="retry" data-id="${r.id}">Retry</button>`);
    if (r.status === 'running' || r.status === 'queued') acts.push(`<button data-act="cancel" data-id="${r.id}">${r.cancelRequested ? 'Cancelling…' : 'Cancel'}</button>`);
    if (r.status !== 'running') acts.push(`<button data-act="rm" data-id="${r.id}">Remove</button>`);
    return `<div class="run">
      <div class="t">${escapeHtml(r.channelTitle || r.url)}</div>
      <div class="s ${r.status === 'error' ? 'err' : ''}">${status}</div>
      ${r.status === 'running' || r.status === 'queued' ? `<div class="bar"><i style="width:${pct}%"></i></div>` : ''}
      <div class="acts">${acts.join('')}</div></div>`;
  }).join('');
  $$('#runs [data-act]').forEach((b) => b.onclick = async () => {
    const id = b.dataset.id;
    const run = runs.find((x) => x.id === id);
    if (b.dataset.act === 'dl') download(id, run.channelTitle);
    if (b.dataset.act === 'sync') { b.textContent = 'Sending…'; const r = await send({ type: 'resync', id }); b.textContent = r.ok ? 'Sent ✓' : 'Failed — is the dashboard running?'; }
    if (b.dataset.act === 'retry') await send({ type: 'retry', id });
    if (b.dataset.act === 'cancel') await send({ type: 'cancel', id });
    if (b.dataset.act === 'rm') await send({ type: 'clearRun', id });
    lastRunsSig = '';
    refresh();
  });
}

function renderPair(pairing, check) {
  const paired = !!(check && check.paired);
  $('#pairPill').textContent = paired ? 'Paired' : 'Not paired';
  $('#pairPill').classList.toggle('on', paired);
  $('#pairBox').classList.toggle('hidden', paired);
  $('#unpair').classList.toggle('hidden', !paired);
  if (!paired && pairing.code) {
    $('#code').textContent = pairing.code;
    $('#code').classList.remove('hidden');
    $('#pairMsg').textContent = check && check.error ? `Can't reach the dashboard (${check.error}). Is it running?` : 'Waiting for you to enter this code in the dashboard…';
  }
}

let lastCheck = null;
async function refresh() {
  const st = await send({ type: 'state' });
  renderRuns(st.runs, lastCheck && lastCheck.paired);
  renderPair(st.pairing || {}, lastCheck);
}
async function pairLoop() {
  lastCheck = await send({ type: 'pairCheck' });
  refresh();
}

$('#pairBtn').onclick = async () => {
  await send({ type: 'saveSettings', settings: {}, server: $('#server').value.trim().replace(/\/$/, '') });
  const r = await send({ type: 'pairStart' });
  if (r.error) { $('#pairMsg').textContent = `Can't reach the dashboard at ${$('#server').value}. Start it first (see README).`; return; }
  pairLoop();
};
$('#unpair').onclick = async () => { await send({ type: 'unpair' }); lastCheck = null; $('#code').classList.add('hidden'); refresh(); };

$('#saveSettings').onclick = async () => {
  await send({ type: 'saveSettings', settings: { apiKey: $('#apiKey').value.trim(), transcriptLang: $('#lang').value.trim() || 'en', delayMs: Math.max(200, Number($('#delay').value) || 700), transcriptOrder: $('#tOrder').value } });
  $('#saved').textContent = 'Saved.';
};

(async () => {
  const st = await send({ type: 'state' });
  $('#server').value = st.server;
  $('#apiKey').value = st.settings.apiKey || '';
  $('#lang').value = st.settings.transcriptLang;
  $('#delay').value = st.settings.delayMs;
  $('#tOrder').value = st.settings.transcriptOrder || 'reliable';
  $('#transcripts').checked = st.settings.transcripts;
  $('#maxVideos').value = st.settings.maxVideos;
  $$('.tabchk').forEach((c) => c.checked = st.settings.tabs.includes(c.value));
  await pairLoop();
  setInterval(refresh, 1000);
  setInterval(pairLoop, 3000);
})();
