import { ytScrape } from './scraper.js';

const VERSION = chrome.runtime.getManifest().version;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const DEFAULTS = {
  server: 'http://localhost:8765',
  settings: {
    apiKey: '',
    tabs: ['videos'],          // videos | shorts | streams
    transcripts: true,
    transcriptLang: 'en',
    maxVideos: 0,              // 0 = all
    delayMs: 700,              // pause between per-video requests (politeness / avoids rate limits)
    transcriptOrder: 'reliable', // 'reliable' = real watch page first (team tool's method) · 'fast' = quick APIs first
    folder: '',                // dashboard folder (niche) to save into
  },
};

// ---------------------------------------------------------------- storage
const get = (k) => chrome.storage.local.get(k).then((o) => o[k]);
const set = (o) => chrome.storage.local.set(o);
async function getSettings() { return { ...DEFAULTS.settings, ...((await get('settings')) || {}) }; }
async function getServer() { return (await get('server')) || DEFAULTS.server; }

// ---------------------------------------------------------------- keepalive while busy
let busy = false;
setInterval(() => { if (busy) chrome.runtime.getPlatformInfo(() => {}); }, 20000);

// ---------------------------------------------------------------- YouTube worker tab
// A dedicated pinned, muted tab. Your own YouTube tabs are never touched or navigated.
async function waitLoaded(tabId, ms = 25000) {
  await new Promise((resolve) => {
    let done = false;
    const fin = () => { if (!done) { done = true; chrome.tabs.onUpdated.removeListener(fn); resolve(); } };
    const fn = (id, info) => { if (id === tabId && info.status === 'complete') fin(); };
    chrome.tabs.onUpdated.addListener(fn);
    chrome.tabs.get(tabId).then((t) => { if (t.status === 'complete') fin(); }).catch(fin);
    setTimeout(fin, ms);
  });
}

async function getYtTab() {
  const { workerTabId } = await chrome.storage.session.get('workerTabId');
  if (workerTabId) {
    try {
      const t = await chrome.tabs.get(workerTabId);
      if (t && /^https:\/\/www\.youtube\.com\//.test(t.url || t.pendingUrl || '')) {
        if (t.discarded) await chrome.tabs.reload(workerTabId);
        if (!(t.mutedInfo && t.mutedInfo.muted)) await chrome.tabs.update(workerTabId, { muted: true }).catch(() => {});
        if (t.status !== 'complete') await waitLoaded(workerTabId);
        return workerTabId;
      }
    } catch (e) { /* closed */ }
  }
  const tab = await chrome.tabs.create({ url: 'https://www.youtube.com/', active: false, pinned: true });
  await chrome.tabs.update(tab.id, { muted: true }).catch(() => {});
  await chrome.tabs.update(tab.id, { autoDiscardable: false }).catch(() => {});
  await chrome.storage.session.set({ workerTabId: tab.id });
  await waitLoaded(tab.id);
  await sleep(1500);
  return tab.id;
}

async function runInYt(op, arg, attempt = 0) {
  const tabId = await getYtTab();
  try {
    const [res] = await chrome.scripting.executeScript({ target: { tabId }, world: 'MAIN', func: ytScrape, args: [op, arg] });
    const out = res ? res.result : null;
    if (out && out.__error) throw new Error(out.__error);
    if (out == null) throw new Error('No result from YouTube tab (page may still be loading)');
    return out;
  } catch (e) {
    const msg = String(e.message || e);
    if (attempt < 3 && /No tab|Frame|closed|cannot be scripted|config not found|No result|error page|Cannot access/i.test(msg)) {
      // Tab is on an error/blank page (network blip, crash) or lost YouTube's config: send it back to YouTube.
      try {
        if (/error page|Cannot access|config not found|No result/i.test(msg)) {
          await chrome.tabs.update(tabId, { url: 'https://www.youtube.com/' });
          await sleep(300);
          await waitLoaded(tabId);
        }
      } catch (e2) { /* tab gone → getYtTab makes a new one */ }
      await sleep(1500 * (attempt + 1));
      return runInYt(op, arg, attempt + 1);
    }
    throw e;
  }
}

// Open the video in the worker tab's real player and read the transcript there.
async function runOnWatchPage(videoId, lang) {
  const tabId = await getYtTab();
  await chrome.tabs.update(tabId, { url: `https://www.youtube.com/watch?v=${videoId}`, muted: true });
  await sleep(300);
  await waitLoaded(tabId);
  await sleep(1200);
  // EU-style consent wall: click its own submit button once, then reload the video (team tool does the same)
  const t = await chrome.tabs.get(tabId);
  if (/^https:\/\/consent\.(youtube|google)\.com/.test(t.url || '')) {
    await chrome.scripting.executeScript({ target: { tabId }, func: () => {
      const f = [...document.querySelectorAll('form')].find((x) => String(x.action).includes('consent')) || document.forms[0];
      const b = f && f.querySelector('button[type="submit"], input[type="submit"], button');
      if (b) b.click(); else if (f) f.submit();
    } }).catch(() => {});
    await sleep(2000);
    await chrome.tabs.update(tabId, { url: `https://www.youtube.com/watch?v=${videoId}`, muted: true });
    await sleep(300);
    await waitLoaded(tabId);
    await sleep(1200);
  }
  return runInYt('pageTranscript', { videoId, lang });
}

// ---------------------------------------------------------------- transcript strategy
// Quick in-page methods first, in the order that has been working; then the dashboard server
// (if paired); then the real player (slow but the most reliable).
const stats = { android: 0, panel: 0, web: 0, server: 0, page: 0, quickFailStreak: 0 };
function quickOrder() {
  return ['android', 'panel', 'web'].sort((a, b) => stats[b] - stats[a]);
}

async function getVideoFull(videoId, settings, wantTranscript) {
  if (!wantTranscript) return runInYt('video', { videoId, wantTranscript: false, lang: settings.transcriptLang });
  return settings.transcriptOrder === 'fast' ? fastFirst(videoId, settings) : livePageFirst(videoId, settings);
}

function mergePageResult(d, pt, attempts) {
  if (pt.pageTags?.length && (!d.tags || !d.tags.length)) { d.tags = pt.pageTags; d.tagSources = [...(d.tagSources || []), 'live-page']; }
  delete pt.pageTags;
  pt.attempts = [...attempts, ...(pt.attempts || [])];
  d.transcript = pt;
  return d;
}

async function tryServer(d, videoId, settings, attempts) {
  const srv = await pushToServer('/api/ext/transcript', { videoId, lang: settings.transcriptLang });
  if (srv && srv.transcript && ['ok', 'none'].includes(srv.transcript.status)) {
    if (srv.transcript.status === 'ok') stats.server++;
    d.transcript = { ...srv.transcript, attempts: [...attempts, ...(srv.attempts || []), `server: ${srv.transcript.status}`] };
    if ((!d.tags || !d.tags.length) && srv.tags?.length) { d.tags = srv.tags; d.tagSources = [...(d.tagSources || []), 'server']; }
    return true;
  }
  attempts.push(...(srv?.attempts || []), srv ? 'server: ' + (srv.transcript?.note || 'empty') : 'server: not paired/offline');
  return false;
}

// DEFAULT ("reliable") — the team tool's order: the real watch page first (live player response +
// in-page json3 fetch, then PoToken capture, then the transcript panel), then quick API methods, then the server.
async function livePageFirst(videoId, settings) {
  const d = await runInYt('video', { videoId, wantTranscript: false, lang: settings.transcriptLang });
  const attempts = [];
  try {
    const pt = await runOnWatchPage(videoId, settings.transcriptLang);
    if (pt.status === 'ok' || pt.status === 'none') { stats.page++; return mergePageResult(d, pt, attempts); }
    attempts.push(...(pt.attempts || []));
    if (pt.pageTags?.length && (!d.tags || !d.tags.length)) { d.tags = pt.pageTags; d.tagSources = [...(d.tagSources || []), 'live-page']; }
  } catch (e) { attempts.push('live page: ' + String(e.message || e).slice(0, 80)); }
  try {
    const q = await runInYt('video', { videoId, wantTranscript: true, lang: settings.transcriptLang, order: quickOrder() });
    if (q.transcript && ['ok', 'none'].includes(q.transcript.status)) {
      d.transcript = { ...q.transcript, attempts: [...attempts, ...(q.transcript.attempts || [])] };
      if ((!d.tags || !d.tags.length) && q.tags?.length) { d.tags = q.tags; d.tagSources = q.tagSources; }
      return d;
    }
    attempts.push(...(q.transcript?.attempts || []));
  } catch (e) { attempts.push('quick methods: ' + String(e.message || e).slice(0, 80)); }
  if (await tryServer(d, videoId, settings, attempts)) return d;
  d.transcript = { status: 'blocked', segments: [], text: '', attempts, note: 'YouTube refused every method. Usually temporary — wait 15–30 min and click "Fetch missing", or raise the delay in Settings.' };
  return d;
}

// "fast" — quick in-page methods first (1–2 s/video when they work), real page only when refused.
async function fastFirst(videoId, settings) {
  const skipQuick = stats.quickFailStreak >= 4;
  const d = await runInYt('video', { videoId, wantTranscript: !skipQuick, lang: settings.transcriptLang, order: quickOrder() });
  let t = skipQuick ? { status: 'blocked', attempts: ['quick methods skipped (failing on this run)'] } : d.transcript;
  if (t && t.status === 'ok') {
    const m = { 'android-client': 'android', 'transcript-panel-api': 'panel', 'web-caption': 'web' }[t.source];
    if (m) stats[m]++;
    stats.quickFailStreak = 0;
    return d;
  }
  if (t && t.status === 'none') return d;
  stats.quickFailStreak++;
  const attempts = [...(t?.attempts || [])];
  try {
    const pt = await runOnWatchPage(videoId, settings.transcriptLang);
    if (pt.status === 'ok' || pt.status === 'none') { stats.page++; return mergePageResult(d, pt, attempts); }
    attempts.push(...(pt.attempts || []));
  } catch (e) { attempts.push('live page: ' + String(e.message || e).slice(0, 80)); }
  if (await tryServer(d, videoId, settings, attempts)) return d;
  d.transcript = { status: 'blocked', segments: [], text: '', attempts, note: 'YouTube refused every method. Usually temporary — wait and click "Fetch missing".' };
  return d;
}

// ---------------------------------------------------------------- YouTube Data API (optional, faster + exact counts)
const CATEGORY = { 1: 'Film & Animation', 2: 'Autos & Vehicles', 10: 'Music', 15: 'Pets & Animals', 17: 'Sports', 19: 'Travel & Events', 20: 'Gaming', 22: 'People & Blogs', 23: 'Comedy', 24: 'Entertainment', 25: 'News & Politics', 26: 'Howto & Style', 27: 'Education', 28: 'Science & Technology', 29: 'Nonprofits & Activism' };

async function api(path, params, key) {
  const qs = new URLSearchParams({ ...params, key });
  const r = await fetch(`https://www.googleapis.com/youtube/v3/${path}?${qs}`);
  const j = await r.json();
  if (!r.ok) { const err = new Error(j?.error?.message || `API HTTP ${r.status}`); err.status = r.status; throw err; }
  return j;
}

function isoDur(s) {
  const m = /P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?/.exec(s || '');
  if (!m) return null;
  return (+m[1] || 0) * 86400 + (+m[2] || 0) * 3600 + (+m[3] || 0) * 60 + (+m[4] || 0);
}

async function apiPlaylistIds(playlistId, key, max) {
  const ids = [];
  let pageToken = '';
  do {
    const j = await api('playlistItems', { part: 'contentDetails', playlistId, maxResults: 50, ...(pageToken ? { pageToken } : {}) }, key);
    for (const it of j.items || []) ids.push(it.contentDetails.videoId);
    pageToken = j.nextPageToken || '';
  } while (pageToken && !(max && ids.length >= max));
  return max ? ids.slice(0, max) : ids;
}

async function apiVideos(ids, key) {
  const out = {};
  for (let i = 0; i < ids.length; i += 50) {
    const j = await api('videos', { part: 'snippet,statistics,contentDetails,status,topicDetails,liveStreamingDetails', id: ids.slice(i, i + 50).join(','), maxResults: 50 }, key);
    for (const v of j.items || []) out[v.id] = v;
  }
  return out;
}

// ---------------------------------------------------------------- channel scrape
function thumbSet(id) {
  const b = `https://i.ytimg.com/vi/${id}/`;
  return { default: b + 'default.jpg', medium: b + 'mqdefault.jpg', high: b + 'hqdefault.jpg', standard: b + 'sddefault.jpg', maxres: b + 'maxresdefault.jpg' };
}

function emptyVideo(id, listing) {
  return {
    videoId: id, url: `https://www.youtube.com/watch?v=${id}`,
    title: listing?.title || null, description: null, tags: [], tagSources: [], hashtags: [],
    thumbnails: thumbSet(id), thumbnailText: null,
    publishedAt: null, uploadDate: null, durationSeconds: null,
    viewCount: null, likeCount: null, commentCount: null,
    category: null, isShort: listing?.tab === 'shorts' ? true : null, isLive: listing?.tab === 'streams' ? true : null,
    chapters: [], captionLanguages: [], transcript: null,
    listing: listing || null,
    fetched: { details: false, transcript: 'pending' },
    errors: [],
  };
}

function mergeDetails(v, d) {
  for (const k of ['title', 'description', 'tags', 'tagSources', 'publishedAt', 'uploadDate', 'durationSeconds', 'viewCount', 'likeCount', 'commentCount', 'category', 'isFamilySafe', 'isUnlisted', 'liveBroadcast', 'chapters', 'captionLanguages', 'playability']) {
    if (d[k] !== undefined && d[k] !== null && !(Array.isArray(d[k]) && !d[k].length && v[k] && v[k].length)) v[k] = d[k];
  }
  if (d.wasLive) v.wasLive = true;
  if (d.transcript) { v.transcript = d.transcript; v.fetched.transcript = d.transcript.status; }
  v.hashtags = [...new Set(((v.description || '').match(/#[\p{L}\p{N}_]+/gu) || []))];
  v.fetched.details = true;
  return v;
}

async function scrapeChannel(url, settings, onProgress) {
  const key = (settings.apiKey || '').trim();
  const max = Number(settings.maxVideos) || 0;
  const tabs = settings.tabs && settings.tabs.length ? settings.tabs : ['videos'];
  const notes = [];
  let channel, videos = [];
  let method = 'youtube-web';

  onProgress({ stage: 'Reading channel page', done: 0, total: 0 });
  if (key) {
    try {
      const meta = await runInYt('channel', { url, tabs: ['videos'], metaOnly: true });
      channel = meta.channel;
      if (!channel.id) throw new Error('channel id not found');
      const cj = await api('channels', { part: 'snippet,statistics,contentDetails,brandingSettings,topicDetails', id: channel.id }, key);
      const c = cj.items?.[0];
      if (c) {
        Object.assign(channel, {
          title: c.snippet.title, description: c.snippet.description, handle: c.snippet.customUrl || channel.handle,
          joinedAt: c.snippet.publishedAt, country: c.snippet.country || channel.country || null,
          defaultLanguage: c.snippet.defaultLanguage || null,
          subscriberCount: c.statistics.hiddenSubscriberCount ? null : Number(c.statistics.subscriberCount),
          totalViews: Number(c.statistics.viewCount), videoCount: Number(c.statistics.videoCount),
          keywords: c.brandingSettings?.channel?.keywords || channel.keywords,
          topicCategories: c.topicDetails?.topicCategories || [],
        });
      }
      const suffix = channel.id.slice(2);
      const prefixes = { videos: 'UULF', shorts: 'UUSH', streams: 'UULV' };
      const ids = []; const tabOf = {};
      for (const t of tabs) {
        onProgress({ stage: `Listing ${t} (API)`, done: ids.length, total: 0 });
        let list = [];
        try { list = await apiPlaylistIds(prefixes[t] + suffix, key, max); }
        catch (e) { if (t === 'videos') list = await apiPlaylistIds('UU' + suffix, key, max); else notes.push(`${t}: ${e.message}`); }
        for (const id of list) if (!tabOf[id]) { tabOf[id] = t; ids.push(id); }
      }
      const finalIds = max ? ids.slice(0, max) : ids;
      onProgress({ stage: 'Fetching video metadata (API)', done: 0, total: finalIds.length });
      const det = await apiVideos(finalIds, key);
      for (const id of finalIds) {
        const v = emptyVideo(id, { tab: tabOf[id] });
        const a = det[id];
        if (a) {
          Object.assign(v, {
            title: a.snippet.title, description: a.snippet.description, tags: a.snippet.tags || [], tagSources: ['youtube-data-api'],
            publishedAt: a.snippet.publishedAt, durationSeconds: isoDur(a.contentDetails.duration),
            viewCount: a.statistics.viewCount != null ? Number(a.statistics.viewCount) : null,
            likeCount: a.statistics.likeCount != null ? Number(a.statistics.likeCount) : null,
            commentCount: a.statistics.commentCount != null ? Number(a.statistics.commentCount) : null,
            category: CATEGORY[a.snippet.categoryId] || a.snippet.categoryId,
            defaultLanguage: a.snippet.defaultLanguage || a.snippet.defaultAudioLanguage || null,
            definition: a.contentDetails.definition, hasCaptions: a.contentDetails.caption === 'true',
            licensedContent: a.contentDetails.licensedContent, madeForKids: a.status?.madeForKids ?? null,
            privacyStatus: a.status?.privacyStatus, topicCategories: a.topicDetails?.topicCategories || [],
            isLive: tabOf[id] === 'streams', wasLive: !!a.liveStreamingDetails,
            liveBroadcast: a.liveStreamingDetails || null,
          });
          v.hashtags = [...new Set(((v.description || '').match(/#[\p{L}\p{N}_]+/gu) || []))];
          v.fetched.details = true;
        }
        videos.push(v);
      }
      method = 'youtube-data-api+web-transcripts';
    } catch (e) {
      notes.push('YouTube API failed, fell back to web scraping: ' + e.message);
      channel = null; videos = [];
    }
  }

  if (!channel) {
    const res = await runInYt('channel', { url, tabs, max });
    channel = res.channel;
    for (const [t, n] of Object.entries(res.tabNotes || {})) notes.push(`${t}: ${n}`);
    videos = res.list.map((it) => emptyVideo(it.videoId, it));
  }

  // Per-video pass: full details (web mode) and/or transcripts
  const needWeb = videos.filter((v) => !v.fetched.details || settings.transcripts);
  let done = 0;
  const stage = settings.transcripts ? 'Fetching details & transcripts' : 'Fetching video details';
  for (const v of needWeb) {
    if (await onProgress({ stage, done, total: needWeb.length, current: v.title || v.videoId }) === 'cancel') throw new Error('CANCELLED');
    try {
      const d = await getVideoFull(v.videoId, settings, settings.transcripts);
      if (v.fetched.details) {
        // API already gave exact metadata — only take what the API lacks
        for (const k of ['chapters', 'captionLanguages', 'uploadDate', 'isFamilySafe', 'playability']) if (d[k] != null) v[k] = d[k];
        if ((!v.tags || !v.tags.length) && d.tags?.length) { v.tags = d.tags; v.tagSources = d.tagSources; }
        if (!v.publishedAt || (d.publishedAt && d.publishedAt.length > 10 && !v.publishedAt.includes('T'))) v.publishedAt = d.publishedAt || v.publishedAt;
        if (d.transcript) { v.transcript = d.transcript; v.fetched.transcript = d.transcript.status; }
      } else {
        mergeDetails(v, d);
      }
    } catch (e) {
      const msg = String(e.message || e);
      v.errors.push(msg);
      if (settings.transcripts && !(v.transcript && v.transcript.status === 'ok')) {
        v.transcript = { status: 'error', segments: [], text: '', note: msg, attempts: ['video page: ' + msg] };
        v.fetched.transcript = 'error';
      }
    }
    if (!settings.transcripts) v.fetched.transcript = 'skipped';
    done++;
    await sleep(settings.delayMs + Math.random() * 400);
  }
  await onProgress({ stage, done, total: needWeb.length });

  const withT = videos.filter((v) => v.transcript?.status === 'ok').length;
  return {
    schema: 'adlevelify.channel/1',
    tool: { name: 'Adlevelify Avenger 1', component: 'Channel JSON Scraper', version: VERSION },
    scrapedAt: new Date().toISOString(),
    input: { url, tabs, maxVideos: max, transcripts: settings.transcripts },
    source: { method, notes },
    channel,
    stats: {
      videos: videos.length,
      withDetails: videos.filter((v) => v.fetched.details).length,
      withTranscript: withT,
      transcriptUnavailable: videos.filter((v) => ['none', 'blocked', 'error'].includes(v.fetched.transcript)).length,
      errors: videos.filter((v) => v.errors && v.errors.length).length,
    },
    videos,
  };
}

// ---------------------------------------------------------------- run queue
async function getRuns() { return (await get('runs')) || []; }
async function saveRun(run) {
  const runs = await getRuns();
  const i = runs.findIndex((r) => r.id === run.id);
  if (i >= 0) runs[i] = { ...runs[i], ...run }; else runs.unshift(run);
  await set({ runs: runs.slice(0, 50) });
}

let queueRunning = false;
async function enqueue(urls, origin = 'popup', jobId = null) {
  const runs = await getRuns();
  const created = [];
  for (const url of urls) {
    const r = { id: crypto.randomUUID(), url, status: 'queued', origin, jobId, createdAt: Date.now(), progress: null };
    runs.unshift(r); created.push(r);
  }
  await set({ runs: runs.slice(0, 50) });
  processQueue();
  return created;
}

async function processQueue() {
  if (queueRunning) return;
  queueRunning = true; busy = true;
  try {
    while (true) {
      const runs = await getRuns();
      const next = [...runs].reverse().find((r) => r.status === 'queued');
      if (!next) break;
      const settings = await getSettings();
      stats.quickFailStreak = 0;
      await saveRun({ id: next.id, status: 'running', startedAt: Date.now() });
      try {
        const result = await scrapeChannel(next.url, settings, async (p) => {
          await saveRun({ id: next.id, progress: p });
          const local = (await getRuns()).find((r) => r.id === next.id);
          if (local && local.cancelRequested) return 'cancel';
          if (next.jobId) { const r = await reportProgress(next.jobId, { url: next.url, ...p }); if (r && r.cancelled) return 'cancel'; }
          return null;
        });
        await set({ ['result_' + next.id]: result });
        await saveRun({ id: next.id, status: 'done', finishedAt: Date.now(), channelTitle: result.channel.title, channelId: result.channel.id, stats: result.stats, progress: null });
        const synced = await pushToServer('/api/ext/channel', { jobId: next.jobId, runId: next.id, folder: next.folder || settings.folder || '', data: result });
        await saveRun({ id: next.id, synced: !!synced });
      } catch (e) {
        if (String(e.message) === 'CANCELLED') {
          await saveRun({ id: next.id, status: 'cancelled', progress: null, error: 'Cancelled — nothing was saved' });
          continue;   // a cancelled run never overwrites the stored channel pack
        }
        await saveRun({ id: next.id, status: 'error', error: String(e.message || e), progress: null });
        if (next.jobId) reportProgress(next.jobId, { url: next.url, stage: 'error', error: String(e.message || e) });
      }
    }
  } finally { queueRunning = false; busy = false; }
}

// ---------------------------------------------------------------- server pairing & sync
async function serverFetch(path, opts = {}) {
  const server = await getServer();
  const pairing = (await get('pairing')) || {};
  const headers = { 'Content-Type': 'application/json', 'X-Ext-Version': VERSION, ...(pairing.token ? { 'X-Pair-Token': pairing.token } : {}) };
  const r = await fetch(server + path, { ...opts, headers: { ...headers, ...(opts.headers || {}) } });
  if (r.status === 401) { await set({ pairing: { ...pairing, token: null, paired: false } }); throw new Error('unpaired'); }
  if (!r.ok) throw new Error(`server HTTP ${r.status}`);
  return r.json();
}

async function pushToServer(path, body) {
  const pairing = (await get('pairing')) || {};
  if (!pairing.token) return null;
  try { return await serverFetch(path, { method: 'POST', body: JSON.stringify(body) }); } catch (e) { return null; }
}
function reportProgress(jobId, p) { return pushToServer('/api/ext/progress', { jobId, ...p }); }

// M-10: results finished while the dashboard server was down get sent when it's reachable again.
async function resyncPending() {
  const p = (await get('pairing')) || {};
  if (!p.token) return;
  for (const r of await getRuns()) {
    if (r.status !== 'done' || r.synced) continue;
    const data = await get('result_' + r.id);
    if (!data) continue;
    const ok = await pushToServer('/api/ext/channel', { jobId: r.jobId, runId: r.id, folder: r.folder || '', data });
    if (!ok) return;            // server still down — try on the next poll
    await saveRun({ id: r.id, synced: true });
  }
}

function newCode() {
  const A = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  const r = crypto.getRandomValues(new Uint8Array(6));
  const s = [...r].map((b) => A[b % A.length]).join('');
  return s.slice(0, 3) + '-' + s.slice(3);
}

async function startPairing() {
  const code = newCode();
  await set({ pairing: { code, token: null, paired: false, createdAt: Date.now() } });
  await serverFetch('/api/pair/offer', { method: 'POST', body: JSON.stringify({ code, extensionId: chrome.runtime.id, version: VERSION }) });
  return code;
}

async function checkPairing() {
  const p = (await get('pairing')) || {};
  if (p.token) {
    try { const s = await serverFetch('/api/ext/hello', { method: 'POST', body: JSON.stringify({ version: VERSION }) }); return { paired: true, settings: s.settings }; }
    catch (e) { return { paired: false, error: e.message }; }
  }
  if (!p.code) return { paired: false };
  try {
    const r = await serverFetch('/api/pair/claim?code=' + encodeURIComponent(p.code));
    if (r.token) { await set({ pairing: { ...p, token: r.token, paired: true, pairedAt: Date.now() } }); return { paired: true }; }
    return { paired: false, waiting: true, code: p.code };
  } catch (e) { return { paired: false, code: p.code, error: e.message }; }
}

async function pullJobs() {
  const p = (await get('pairing')) || {};
  if (!p.token) { if (p.code) await checkPairing(); return; }
  let res;
  try { res = await serverFetch('/api/ext/jobs/next', { method: 'POST', body: '{}' }); } catch (e) { return; }
  resyncPending();
  if (res.settings && res.settings.apiKey !== undefined) {
    const s = await getSettings();
    if (res.settings.apiKey && !s.apiKey) await set({ settings: { ...s, apiKey: res.settings.apiKey } });
  }
  const job = res.job;
  if (!job) return;
  if (job.type === 'scrape_channels') {
    if (job.options) { const { folder, mode, ...rest } = job.options; const s = await getSettings(); await set({ settings: { ...s, ...rest } }); }
    await enqueue(job.urls, 'dashboard', job.id);
  } else if (job.type === 'fill_videos') {
    runFill(job);
  }
}

// Fill missing fields (transcripts, tags, descriptions) for specific videos, requested by a dashboard page.
async function runFill(job) {
  busy = true;
  stats.quickFailStreak = 0;
  const settings = await getSettings();
  const out = [];
  let done = 0;
  for (const id of job.videoIds) {
    const r = await reportProgress(job.id, { stage: 'Filling video data', done, total: job.videoIds.length });
    if (r && r.cancelled) break;
    try {
      const d = await getVideoFull(id, settings, job.want.includes('transcript'));
      out.push(d);
    } catch (e) {
      const msg = String(e.message || e);
      out.push({ videoId: id, error: msg, ...(job.want.includes('transcript') ? { transcript: { status: 'error', segments: [], text: '', note: msg, attempts: ['video page: ' + msg] } } : {}) });
    }
    done++;
    if (out.length >= 10 || done === job.videoIds.length) {
      const pr = await pushToServer('/api/ext/videos', { jobId: job.id, channelId: job.channelId, videos: out.splice(0) });
      if (pr && pr.cancelled) break;   // channel deleted or job cancelled on the dashboard
    }
    await sleep(settings.delayMs + Math.random() * 400);
  }
  if (out.length) await pushToServer('/api/ext/videos', { jobId: job.id, channelId: job.channelId, videos: out.splice(0) });
  await reportProgress(job.id, { stage: 'done', done, total: job.videoIds.length });
  busy = false;
}

chrome.alarms.create('poll', { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === 'poll') pullJobs(); });
chrome.runtime.onStartup.addListener(() => { processQueue(); pullJobs(); });

// ---------------------------------------------------------------- messages
chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  (async () => {
    switch (msg.type) {
      case 'scrape': return enqueue(msg.urls, 'popup');
      case 'state': return { runs: await getRuns(), settings: await getSettings(), server: await getServer(), pairing: await get('pairing') || {} };
      case 'saveSettings': await set({ settings: { ...(await getSettings()), ...msg.settings }, ...(msg.server ? { server: msg.server } : {}) }); return { ok: true };
      case 'pairStart': return { code: await startPairing() };
      case 'pairCheck': return checkPairing();
      case 'unpair': await set({ pairing: {} }); return { ok: true };
      case 'result': return get('result_' + msg.id);
      case 'resync': { const r = await get('result_' + msg.id); const ok = await pushToServer('/api/ext/channel', { runId: msg.id, data: r }); await saveRun({ id: msg.id, synced: !!ok }); return { ok: !!ok }; }
      case 'clearRun': { const runs = (await getRuns()).filter((r) => r.id !== msg.id); await chrome.storage.local.remove('result_' + msg.id); await set({ runs }); return { ok: true }; }
      case 'retry': await saveRun({ id: msg.id, status: 'queued', error: null, cancelRequested: false }); processQueue(); return { ok: true };
      case 'cancel': {
        const run = (await getRuns()).find((r) => r.id === msg.id);
        if (run && run.status === 'queued') await saveRun({ id: msg.id, status: 'cancelled', error: 'Cancelled — nothing was saved' });
        else await saveRun({ id: msg.id, cancelRequested: true });
        return { ok: true };
      }
      default: return { error: 'unknown' };
    }
  })().then(reply, (e) => reply({ error: String(e.message || e) }));
  return true;
});

// Dashboard (localhost) wakes the extension immediately instead of waiting for the 30 s poll.
chrome.runtime.onMessageExternal.addListener((msg, sender, reply) => {
  if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?\//.test(sender.url || '')) return;
  if (msg.type === 'wake') { pullJobs().then(() => reply({ ok: true })); return true; }
  if (msg.type === 'ping') { reply({ ok: true, version: VERSION }); }
});
