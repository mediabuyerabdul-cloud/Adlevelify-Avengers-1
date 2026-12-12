// Injected into a youtube.com tab (MAIN world) via chrome.scripting.executeScript.
// MUST stay fully self-contained: Chrome serialises this function, so it cannot
// reference anything outside its own body.
export async function ytScrape(op, arg) {
  try { return await __impl(op, arg); } catch (e) { return { __error: String((e && e.message) || e) }; }
  async function __impl(op, arg) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const cfg = (() => {
    try {
      const g = window.ytcfg && window.ytcfg.get ? (k) => window.ytcfg.get(k) : () => null;
      return {
        ctx: g('INNERTUBE_CONTEXT'),
        clientName: g('INNERTUBE_CONTEXT_CLIENT_NAME') || 1,
        clientVersion: g('INNERTUBE_CONTEXT_CLIENT_VERSION') || '2.20250101.00.00',
      };
    } catch (e) { return { ctx: null, clientName: 1, clientVersion: '2.20250101.00.00' }; }
  })();

  // HTML entity decoding WITHOUT innerHTML/DOMParser — YouTube enforces Trusted Types, which blocks both.
  const NAMED = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0', '#39': "'" };
  function decodeEntities(s) {
    if (!s || s.indexOf('&') < 0) return s || '';
    let prev, out = String(s);
    for (let k = 0; k < 3 && out !== prev; k++) {   // captions are often double-escaped (&amp;#39;)
      prev = out;
      out = out.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e) => {
        if (e[0] === '#') {
          const cp = e[1] === 'x' || e[1] === 'X' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
          try { return String.fromCodePoint(cp); } catch (er) { return m; }
        }
        return NAMED[e.toLowerCase()] ?? m;
      });
    }
    return out;
  }

  // JS string literal ('...' with \xNN escapes) → text. Some pages ship ytInitialData as an escaped string.
  function unescapeJsString(s) {
    return s.replace(/\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|.)/g, (m, e) => {
      if (e[0] === 'x' || e[0] === 'u') return String.fromCharCode(parseInt(e.slice(1), 16));
      return { n: '\n', r: '\r', t: '\t', b: '\b', f: '\f', v: '\v', '0': '\0' }[e] ?? e;
    });
  }

  // Pull a JS object literal out of page HTML after `marker`, using brace matching.
  function extractJson(text, markers) {
    for (const marker of markers) {
      let i = text.indexOf(marker);
      if (i < 0) continue;
      let k = i + marker.length;
      while (text[k] === ' ') k++;
      if (text[k] === "'" || text[k] === '"') {            // escaped-string form
        const q = text[k]; let j = k + 1;
        for (; j < text.length; j++) { if (text[j] === '\\') { j++; continue; } if (text[j] === q) break; }
        try { return JSON.parse(unescapeJsString(text.slice(k + 1, j))); } catch (e) { continue; }
      }
      i = text.indexOf('{', i + marker.length);
      if (i < 0) continue;
      let depth = 0, inStr = false, esc = false, q = '';
      for (let j = i; j < text.length; j++) {
        const c = text[j];
        if (inStr) {
          if (esc) esc = false;
          else if (c === '\\') esc = true;
          else if (c === q) inStr = false;
          continue;
        }
        if (c === '"' || c === "'") { inStr = true; q = c; continue; }
        if (c === '{') depth++;
        else if (c === '}') {
          depth--;
          if (depth === 0) {
            const raw = text.slice(i, j + 1);
            try { return JSON.parse(raw); } catch (e) {
              try { return JSON.parse(raw.replace(/\\x([0-9a-fA-F]{2})/g, '\\u00$1')); } catch (e2) { break; }
            }
          }
        }
      }
    }
    return null;
  }

  // Collect every value stored under `key` anywhere inside obj.
  function walk(obj, key, limit = Infinity) {
    const out = [];
    const stack = [obj];
    while (stack.length && out.length < limit) {
      const cur = stack.pop();
      if (!cur || typeof cur !== 'object') continue;
      if (Array.isArray(cur)) { for (let i = cur.length - 1; i >= 0; i--) stack.push(cur[i]); continue; }
      for (const k of Object.keys(cur)) {
        if (k === key) out.push(cur[k]);
        const v = cur[k];
        if (v && typeof v === 'object') stack.push(v);
      }
    }
    return out;
  }

  const txt = (t) => {
    if (!t) return '';
    if (typeof t === 'string') return t;
    if (t.simpleText) return t.simpleText;
    if (t.content) return t.content;
    if (t.runs) return t.runs.map((r) => r.text).join('');
    return '';
  };

  async function getHtml(url, tries = 3) {
    for (let a = 0; a < tries; a++) {
      const r = await fetch(url, { credentials: 'include' });
      if (r.status === 429 || r.status >= 500) {              // rate-limited / server hiccup → back off and retry
        if (a < tries - 1) { await sleep(4000 * (a + 1) + Math.random() * 1500); continue; }
        throw new Error(r.status === 429 ? 'YouTube rate limit (HTTP 429) — wait a few minutes or raise the delay' : `YouTube server error HTTP ${r.status}`);
      }
      if (r.status === 404) throw new Error('NOT_FOUND');
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const t = await r.text();
      if (/Sign in to confirm you(’|')re not a bot/i.test(t)) throw new Error("YouTube bot-check ('Sign in to confirm you're not a bot') — open youtube.com in Chrome, make sure you're signed in, then retry");
      return t;
    }
  }

  async function innertube(endpoint, body) {
    if (!cfg.ctx) throw new Error('YouTube page config not found — reload the YouTube tab');
    const r = await fetch(`/youtubei/v1/${endpoint}?prettyPrint=false`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'X-Youtube-Client-Name': String(cfg.clientName),
        'X-Youtube-Client-Version': String(cfg.clientVersion),
      },
      body: JSON.stringify({ context: cfg.ctx, ...body }),
    });
    if (!r.ok) throw new Error(`innertube ${endpoint} HTTP ${r.status}`);
    return r.json();
  }

  function initialData(html) {
    return extractJson(html, ['var ytInitialData = ', 'window["ytInitialData"] = ', 'ytInitialData = ']);
  }
  function playerResponse(html) {
    return extractJson(html, ['var ytInitialPlayerResponse = ', 'ytInitialPlayerResponse = ']);
  }

  function parseCount(s) {
    if (s == null) return null;
    s = String(s).replace(/,/g, '').trim();
    const m = s.match(/([\d.]+)\s*([KMB])?/i);
    if (!m) return null;
    let n = parseFloat(m[1]);
    const u = (m[2] || '').toUpperCase();
    if (u === 'K') n *= 1e3; if (u === 'M') n *= 1e6; if (u === 'B') n *= 1e9;
    return Math.round(n);
  }

  function baseChannelUrl(url) {
    let u = String(url).trim();
    if (!/^https?:\/\//i.test(u)) {
      if (u.startsWith('@')) u = 'https://www.youtube.com/' + u;
      else if (/^UC[\w-]{22}$/.test(u)) u = 'https://www.youtube.com/channel/' + u;
      else u = 'https://www.youtube.com/' + u.replace(/^\/+/, '');
    }
    const p = new URL(u);
    const parts = p.pathname.split('/').filter(Boolean);
    let keep = [];
    if (parts[0] && parts[0].startsWith('@')) keep = [parts[0]];
    else if (['channel', 'c', 'user'].includes(parts[0])) keep = parts.slice(0, 2);
    else keep = parts.slice(0, 1);
    return 'https://www.youtube.com/' + keep.join('/');
  }

  // Items from a channel tab grid (videos / shorts / streams), all known renderer shapes.
  function gridItems(root, tab) {
    const items = [];
    for (const v of walk(root, 'videoRenderer')) {
      if (!v || !v.videoId) continue;
      items.push({
        videoId: v.videoId,
        title: txt(v.title),
        viewCountText: txt(v.viewCountText),
        publishedTimeText: txt(v.publishedTimeText),
        lengthText: txt(v.lengthText),
        tab,
      });
    }
    for (const s of walk(root, 'shortsLockupViewModel')) {
      const id = s?.onTap?.innertubeCommand?.reelWatchEndpoint?.videoId || (s?.entityId || '').replace('shorts-shelf-item-', '');
      if (!id) continue;
      items.push({ videoId: id, title: txt(s?.overlayMetadata?.primaryText), viewCountText: txt(s?.overlayMetadata?.secondaryText), tab });
    }
    for (const r of walk(root, 'reelItemRenderer')) {
      if (!r?.videoId) continue;
      items.push({ videoId: r.videoId, title: txt(r.headline), viewCountText: txt(r.viewCountText), tab });
    }
    for (const l of walk(root, 'lockupViewModel')) {
      if (!l?.contentId || (l.contentType && !String(l.contentType).includes('VIDEO'))) continue;
      items.push({ videoId: l.contentId, title: txt(l?.metadata?.lockupMetadataViewModel?.title), tab });
    }
    return items;
  }

  function nextToken(root) {
    const conts = walk(root, 'continuationItemRenderer');
    for (let i = conts.length - 1; i >= 0; i--) {
      const t = conts[i]?.continuationEndpoint?.continuationCommand?.token;
      if (t) return t;
    }
    return null;
  }

  async function scrapeAbout(base) {
    try {
      const html = await getHtml(base + '/about');
      const d = initialData(html);
      let about = walk(d, 'aboutChannelViewModel', 1)[0];
      if (!about) {
        const tok = walk(d, 'continuationCommand').map((c) => c.token).find(Boolean);
        if (tok) {
          const resp = await innertube('browse', { continuation: tok });
          about = walk(resp, 'aboutChannelViewModel', 1)[0];
        }
      }
      if (!about) return {};
      const links = walk(about, 'channelExternalLinkViewModel').map((l) => ({ title: txt(l.title), url: txt(l.link) }));
      return {
        country: about.country || null,
        joinedDateText: txt(about.joinedDateText).replace(/^Joined\s*/i, '') || null,
        totalViewsText: about.viewCountText || null,
        totalViews: parseCount(about.viewCountText),
        subscriberCountText: about.subscriberCountText || null,
        videoCountText: about.videoCountText || null,
        links,
      };
    } catch (e) { return { aboutError: String(e.message || e) }; }
  }

  // ---------- operations ----------
  if (op === 'ping') return { ok: true, hasConfig: !!cfg.ctx };

  // Which channel tab does this page actually show? (/shorts on a channel without Shorts shows Videos.)
  function selectedTab(d) {
    const tr = walk(d, 'tabRenderer').find((t) => t && t.selected);
    const url = tr?.endpoint?.commandMetadata?.webCommandMetadata?.url || '';
    const title = (tr?.title || '').toLowerCase();
    if (/\/shorts$/.test(url) || title === 'shorts') return 'shorts';
    if (/\/streams$/.test(url) || title === 'live') return 'streams';
    if (/\/videos$/.test(url) || title === 'videos') return 'videos';
    return tr ? (title || url) : null;
  }

  function channelFrom(d, base) {
    const m = d?.metadata?.channelMetadataRenderer;
    if (!m || (!m.externalId && !m.title)) return null;
    const headerStr = JSON.stringify(d.header || {});
    const subs = (headerStr.match(/"([\d.,]+\s*[KMB]?) subscribers?"/i) || [])[1] || null;
    const vids = (headerStr.match(/"([\d.,]+\s*[KMB]?) videos?"/i) || [])[1] || null;
    const handle = (headerStr.match(/"(@[\w.\-]+)"/) || [])[1] || (base.match(/\/(@[^/]+)/) || [])[1] || null;
    const banner = walk(d.header, 'imageBannerViewModel', 1)[0]?.image?.sources?.slice(-1)[0]?.url || null;
    return {
      id: m.externalId || null, title: m.title || null, handle,
      url: m.vanityChannelUrl || m.channelUrl || base, channelUrl: m.channelUrl || null,
      description: m.description || '', keywords: m.keywords || '',
      avatar: m.avatar?.thumbnails?.slice(-1)[0]?.url || null, banner, isFamilySafe: m.isFamilySafe ?? null,
      subscriberCountText: subs ? subs + ' subscribers' : null, subscriberCount: parseCount(subs),
      videoCountText: vids ? vids + ' videos' : null, videoCount: parseCount(vids),
    };
  }

  // Fallback: YouTube's own JSON API (no HTML parsing). resolve_url → browseId → browse the tab.
  async function tabViaApi(base, tab) {
    let res;
    try { res = await innertube('navigation/resolve_url', { url: base }); }
    catch (e) { if (/HTTP 404/.test(e.message)) throw new Error('NOT_FOUND'); throw e; }
    const be = walk(res, 'browseEndpoint', 1)[0];
    if (!be?.browseId) throw new Error('NOT_FOUND');
    const root = await innertube('browse', { browseId: be.browseId, ...(be.params ? { params: be.params } : {}) });
    const tabsR = walk(root, 'tabRenderer');
    const want = tabsR.find((t) => (t.endpoint?.commandMetadata?.webCommandMetadata?.url || '').endsWith('/' + tab));
    if (!want) return { d: root, missing: true };
    const p = want.endpoint?.browseEndpoint?.params;
    const d = p ? await innertube('browse', { browseId: be.browseId, params: p }) : root;
    if (!d.metadata && root.metadata) d.metadata = root.metadata;
    if (!d.header && root.header) d.header = root.header;
    return { d, missing: false };
  }

  if (op === 'channel') {
    const base = baseChannelUrl(arg.url);
    const tabs = arg.tabs && arg.tabs.length ? arg.tabs : ['videos'];
    const max = arg.max || 0;
    const seen = new Set();
    const list = [];
    let channel = null;
    const tabNotes = {};
    let notFound = 0;

    for (const tab of tabs) {
      let d = null, why = '';
      try {
        const html = await getHtml(`${base}/${tab}`);
        d = initialData(html);
        if (!d) why = 'page loaded but its data could not be read';
      } catch (e) {
        why = e.message === 'NOT_FOUND' ? 'not found (HTTP 404)' : e.message;
        if (e.message === 'NOT_FOUND') notFound++;
      }
      if (!d || !channelFrom(d, base)) {
        try {                                              // second route: YouTube's JSON API
          const r = await tabViaApi(base, tab);
          if (r.missing) { if (!channel) channel = channelFrom(r.d, base); tabNotes[tab] = `channel has no ${tab} tab`; continue; }
          d = r.d; why = '';
        } catch (e2) {
          if (e2.message === 'NOT_FOUND') notFound++;
          tabNotes[tab] = why || (e2.message === 'NOT_FOUND' ? 'not found' : e2.message);
          continue;
        }
      }
      if (!channel) channel = channelFrom(d, base);
      if (!channel) { tabNotes[tab] = 'YouTube returned a page without channel data (channel missing, or a consent/bot page)'; continue; }
      if (arg.metaOnly) break;
      const shown = selectedTab(d);
      if (shown && shown !== tab) { tabNotes[tab] = `channel has no ${tab} tab`; continue; }   // e.g. /shorts showing Videos
      let token = nextToken(d);
      let guard = 0;
      const push = (arr) => { for (const it of arr) if (!seen.has(it.videoId)) { seen.add(it.videoId); list.push(it); } };
      push(gridItems(d, tab));
      while (token && guard++ < 500 && !(max && list.length >= max)) {
        await sleep(300 + Math.random() * 300);
        let resp = null;
        for (let a = 0; a < 3 && !resp; a++) {
          try { resp = await innertube('browse', { continuation: token }); }
          catch (e) { if (a === 2) { tabNotes[tab] = `stopped early after ${list.length} videos: ${e.message}`; } else await sleep(3000 * (a + 1)); }
        }
        if (!resp) break;
        const acts = resp.onResponseReceivedActions || resp.onResponseReceivedEndpoints || [];
        push(gridItems(acts, tab));
        token = nextToken(acts);
      }
    }
    if (!channel) {
      const detail = Object.entries(tabNotes).map(([t, n]) => `${t}: ${n}`).join('; ');
      if (notFound >= tabs.length) throw new Error(`Channel not found — YouTube says this URL doesn't exist (${base})`);
      throw new Error(`Couldn't load the channel (${detail || 'no data'}). This is usually temporary — click Retry in a minute.`);
    }
    Object.assign(channel, await scrapeAbout(base));
    return { channel, list: max ? list.slice(0, max) : list, tabNotes };
  }

  if (op === 'video') {
    const id = arg.videoId;
    const html = await getHtml(`/watch?v=${encodeURIComponent(id)}&hl=en`);
    const pr = playerResponse(html) || {};
    const d = initialData(html) || {};
    const vd = pr.videoDetails || {};
    if (!vd.videoId) {
      const ps = pr.playabilityStatus;
      throw new Error(ps?.status && ps.status !== 'OK' ? `YouTube: ${ps.status}${ps.reason ? ' — ' + ps.reason : ''}` : 'Video page had no player data (YouTube may be rate-limiting — retry later)');
    }
    const mf = pr.microformat?.playerMicroformatRenderer || {};
    const status = pr.playabilityStatus?.status;

    const dStr = JSON.stringify(d);
    let likeCount = null;
    const lm = dStr.match(/along with ([\d,]+) other/);
    if (lm) likeCount = parseInt(lm[1].replace(/,/g, ''), 10) + 1;
    if (likeCount == null) {
      const f = walk(d, 'factoidRenderer').find((x) => /like/i.test(txt(x.label)));
      if (f) likeCount = parseCount(txt(f.value));
    }
    let commentCount = null;
    const cp = walk(d, 'engagementPanelSectionListRenderer').find((p) => /comment/i.test(p.panelIdentifier || ''));
    if (cp) commentCount = parseCount(txt(cp?.header?.engagementPanelTitleHeaderRenderer?.contextualInfo));

    const chapters = [];
    for (const c of walk(d, 'chapterRenderer')) chapters.push({ title: txt(c.title), start: (c.timeRangeStartMillis || 0) / 1000 });
    if (!chapters.length) {
      for (const c of walk(d, 'macroMarkersListItemRenderer')) {
        const s = c?.onTap?.watchEndpoint?.startTimeSeconds;
        if (s != null) chapters.push({ title: txt(c.title), start: s });
      }
    }

    const tracks = pr.captions?.playerCaptionsTracklistRenderer?.captionTracks || [];
    const captionLanguages = tracks.map((t) => ({ code: t.languageCode, name: txt(t.name), auto: t.kind === 'asr' }));

    const thumbs = (vd.thumbnail?.thumbnails || []).map((t) => t.url);
    // Tags: player data first, then the page's <meta name="keywords"> (what most "tag viewer" extensions read)
    const tagSources = [];
    let tags = Array.isArray(vd.keywords) ? vd.keywords : [];
    if (tags.length) tagSources.push('player-response');
    const mk = (html.match(/<meta name="keywords" content="([^"]*)"/) || [])[1];
    if (mk) {
      const kw = decodeEntities(mk);
      const metaTags = kw.split(/,\s*/).map((t) => t.trim()).filter(Boolean);
      const isDefault = /^video, sharing, camera phone/i.test(kw);
      if (!isDefault && metaTags.length) { tagSources.push('meta-keywords'); if (!tags.length) tags = metaTags; }
    }
    const video = {
      videoId: id,
      url: `https://www.youtube.com/watch?v=${id}`,
      title: vd.title || mf.title?.simpleText || null,
      description: vd.shortDescription ?? txt(mf.description) ?? '',
      tags,
      tagSources,
      publishedAt: mf.publishDate || null,
      uploadDate: mf.uploadDate || null,
      durationSeconds: vd.lengthSeconds != null ? Number(vd.lengthSeconds) : null,
      viewCount: vd.viewCount != null ? Number(vd.viewCount) : null,
      likeCount,
      commentCount,
      category: mf.category || null,
      isFamilySafe: mf.isFamilySafe ?? null,
      wasLive: !!vd.isLiveContent,              // past livestream / premiere; the Live *type* comes from the channel's Live tab
      isUnlisted: mf.isUnlisted ?? null,
      liveBroadcast: mf.liveBroadcastDetails || null,
      channelId: vd.channelId || null,
      channelTitle: vd.author || null,
      thumbnailsFromPage: thumbs,
      chapters,
      captionLanguages,
      playability: status || null,
    };

    if (arg.wantTranscript) {
      video.transcript = await getTranscript(d, tracks, arg.lang || 'en', id, arg.order);
      if (androidKeywords && androidKeywords.length) video.tagSources.push('android-player');
      if ((!video.tags || !video.tags.length) && androidKeywords && androidKeywords.length) video.tags = androidKeywords;
    }
    return video;
  }


  // Runs on a real watch page in the worker tab. The YouTube player mints the PoToken itself;
  // we switch captions on and reuse the exact caption URL the player requested.
  if (op === 'pageTranscript') {
    const id = arg.videoId, lang = arg.lang || 'en';
    const attempts = [];
    let p = null;
    for (let i = 0; i < 40; i++) {
      p = document.getElementById('movie_player');
      try { if (p && p.getPlayerResponse && p.getPlayerResponse()?.videoDetails?.videoId === id) break; } catch (e) {}
      p = null; await sleep(500);
    }
    if (!p) return { status: 'blocked', segments: [], text: '', attempts: ['player: did not load'], note: 'Video player did not load.' };
    // Team method ("Channel JSON Converter" v1.3, strategy 0/1): read the caption tracks the LIVE page
    // was given (window.ytInitialPlayerResponse, else the player's own tracklist) and fetch the chosen
    // track's json3 from INSIDE this page, cookies included — the same environment the player uses.
    const live = (window.ytInitialPlayerResponse && window.ytInitialPlayerResponse.videoDetails?.videoId === id)
      ? window.ytInitialPlayerResponse : p.getPlayerResponse();
    let tracks = live?.captions?.playerCaptionsTracklistRenderer?.captionTracks || [];
    if (!tracks.length) {
      try {
        const tl = p.getOption('captions', 'tracklist') || [];
        tracks = tl.map((t) => ({ baseUrl: t.baseUrl || t.captionTrackUrl || '', languageCode: t.languageCode || t.language_code || '',
          kind: t.kind || (t.vssId && String(t.vssId).indexOf('a.') === 0 ? 'asr' : '') })).filter((t) => t.baseUrl);
      } catch (e) {}
    }
    const pageTags = live?.videoDetails?.keywords || null;
    const ps = live?.playabilityStatus;
    if (!tracks.length) {
      try { p.pauseVideo(); } catch (e) {}
      if (ps && ps.status && ps.status !== 'OK') return { status: 'blocked', segments: [], text: '', attempts: [`live page: playability ${ps.status}${ps.reason ? ' — ' + ps.reason : ''}`], note: `YouTube says: ${ps.reason || ps.status}`, pageTags };
      return { status: 'none', segments: [], text: '', attempts: ['live page: no caption tracks'], note: 'No captions on this video.', pageTags };
    }
    const pick = pickTrack(tracks, lang);
    try {
      const resp = await fetch(withFmt(pick.baseUrl, 'json3'), { credentials: 'include' });   // REPLACE fmt
      if (resp.status === 429) throw new Error('HTTP 429 rate limit');
      const body = await resp.text();
      const segs = parseCaptionBody(body);
      if (segs.length) { try { p.pauseVideo(); } catch (e) {} return { ...finish(segs, pick.languageCode, pick.kind === 'asr', 'live-page'), attempts: ['live page: ok'], pageTags }; }
      attempts.push(body ? 'live page: unreadable caption body' : 'live page: timedtext returned empty');
    } catch (e) { attempts.push('live page: ' + String(e.message || e).slice(0, 80)); }
    try {
      performance.clearResourceTimings();
      p.mute && p.mute();
      p.playVideo && p.playVideo();
      p.loadModule && p.loadModule('captions');
      const found = () => performance.getEntriesByType('resource').map((e) => e.name)
        .filter((n) => n.includes('/api/timedtext') && n.includes('v=' + id))
        .sort((a, b) => (b.includes('pot=') ? 1 : 0) - (a.includes('pot=') ? 1 : 0))[0];
      let url = null;
      for (let i = 0; i < 26 && !url; i++) {
        if (i % 6 === 0) {
          try {
            const tl = p.getOption('captions', 'tracklist') || [];
            const t = tl.find((x) => x.languageCode === pick.languageCode && (x.kind || '') === (pick.kind || '')) || tl.find((x) => x.languageCode === pick.languageCode) || tl[0];
            if (t) p.setOption('captions', 'track', t);
          } catch (e) {}
        }
        await sleep(500);
        url = found();
      }
      try { p.pauseVideo(); p.unloadModule && p.unloadModule('captions'); } catch (e) {}
      if (url) {
        const r = await fetch(withFmt(url, 'json3'), { credentials: 'include' });
        const segs = parseCaptionBody(await r.text());
        if (segs.length) return { ...finish(segs, pick.languageCode, pick.kind === 'asr', 'real-player'), attempts: ['player: ok'], pageTags };
        attempts.push('player: caption url returned empty');
      } else attempts.push('player: no caption request seen');
    } catch (e) { attempts.push('player: ' + String(e.message || e).slice(0, 80)); }

    // Last resort: open the transcript panel in the page and read it like a person would.
    try {
      const exp = document.querySelector('#description-inline-expander #expand, ytd-text-inline-expander #expand, tp-yt-paper-button#expand');
      if (exp) { exp.click(); await sleep(600); }
      const btn = document.querySelector('ytd-video-description-transcript-section-renderer button')
        || [...document.querySelectorAll('button')].find((b) => /transcript/i.test((b.getAttribute('aria-label') || '') + ' ' + b.textContent));
      if (!btn) throw new Error('no "Show transcript" button');
      btn.click();
      let nodes = [];
      for (let i = 0; i < 30; i++) {
        await sleep(500);
        nodes = [...document.querySelectorAll('ytd-transcript-segment-renderer, transcript-segment-view-model')];
        if (nodes.length) { await sleep(800); nodes = [...document.querySelectorAll('ytd-transcript-segment-renderer, transcript-segment-view-model')]; break; }
      }
      const toSec = (t) => (t || '').trim().split(':').reduce((a, x) => a * 60 + (parseInt(x, 10) || 0), 0);
      const segs = nodes.map((el) => {
        const tsEl = el.querySelector('.segment-timestamp, [class*="imestamp"]');
        const ts = tsEl ? tsEl.textContent.trim() : '';
        const tEl = el.querySelector('.segment-text, [class*="egmentText"], [class*="segment-text"]');
        const text = (tEl ? tEl.textContent : el.textContent.replace(ts, '')).replace(/\s+/g, ' ').trim();
        return { start: toSec(ts), end: toSec(ts), text };
      }).filter((x) => x.text);
      for (let i = 0; i < segs.length - 1; i++) segs[i].end = segs[i + 1].start;
      if (segs.length) return { ...finish(segs, pick.languageCode, pick.kind === 'asr', 'transcript-panel-page'), attempts: [...attempts, 'page panel: ok'], pageTags };
      attempts.push('page panel: no segments');
    } catch (e) { attempts.push('page panel: ' + String(e.message || e).slice(0, 80)); }
    return { status: 'blocked', segments: [], text: '', attempts, pageTags, note: 'YouTube refused every method for this video. Try again later or use the server fallback.' };
  }

  // ---------- transcripts ----------
  function pickTrack(tracks, lang) {
    return tracks.find((t) => t.languageCode?.startsWith(lang) && t.kind !== 'asr')
      || tracks.find((t) => t.languageCode?.startsWith(lang))
      || tracks.find((t) => t.kind !== 'asr') || tracks[0];
  }

  // Parses json3, srv3 (<p t d>) or srv1 (<text start dur>) caption bodies — no DOMParser (Trusted Types).
  function parseCaptionBody(body) {
    if (!body || !body.trim()) return [];
    const b = body.trim();
    if (b[0] === '{') {
      const j = JSON.parse(b);
      return (j.events || []).filter((e) => e.segs && !e.aAppend).map((e) => ({
        start: (e.tStartMs || 0) / 1000,
        end: ((e.tStartMs || 0) + (e.dDurationMs || 0)) / 1000,
        text: e.segs.map((x) => x.utf8 || '').join('').replace(/\s+/g, ' ').trim(),
      })).filter((x) => x.text);
    }
    const out = [];
    const clean = (t) => decodeEntities(t.replace(/<[^>]+>/g, '')).replace(/\s+/g, ' ').trim();
    for (const m of b.matchAll(/<text\b([^>]*)>([\s\S]*?)<\/text>/g)) {
      const st = parseFloat((m[1].match(/start="([\d.]+)"/) || [])[1] || '0');
      const du = parseFloat((m[1].match(/dur="([\d.]+)"/) || [])[1] || '0');
      out.push({ start: st, end: st + du, text: clean(m[2]) });
    }
    for (const m of b.matchAll(/<p\b([^>]*)>([\s\S]*?)<\/p>/g)) {
      const st = parseInt((m[1].match(/\bt="(\d+)"/) || [])[1] || '0', 10) / 1000;
      const du = parseInt((m[1].match(/\bd="(\d+)"/) || [])[1] || '0', 10) / 1000;
      out.push({ start: st, end: st + du, text: clean(m[2]) });
    }
    return out.filter((x) => x.text);
  }

  // Set fmt properly (a regex on "&fmt=" misses it when fmt is the FIRST query parameter).
  function withFmt(url, fmt) {
    const u = new URL(url, location.origin);
    if (fmt) u.searchParams.set('fmt', fmt); else u.searchParams.delete('fmt');
    return u.toString();
  }

  async function fetchTrack(baseUrl, credentials) {
    const r = await fetch(withFmt(baseUrl, 'json3'), { credentials });
    if (r.status === 429) throw new Error('HTTP 429 rate limit');
    let segs = parseCaptionBody(await r.text());
    if (!segs.length) {   // some tracks only answer in the default XML format
      const r2 = await fetch(withFmt(baseUrl, null), { credentials });
      segs = parseCaptionBody(await r2.text());
    }
    return segs;
  }

  var androidKeywords = null; // `var`: ops above run before this line is reached
  function quickMethods() { return {
    // A: YouTube's Android-app API. Its caption links currently don't need a PoToken.
    async android(id, lang) {
      const r = await fetch('/youtubei/v1/player?prettyPrint=false', {
        method: 'POST', credentials: 'omit', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ context: { client: { clientName: 'ANDROID', clientVersion: '20.10.38', hl: lang || 'en', gl: 'US' } }, videoId: id }),
      });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const j = await r.json();
      androidKeywords = j?.videoDetails?.keywords || null;
      const tr = j?.captions?.playerCaptionsTracklistRenderer?.captionTracks || [];
      if (!tr.length) return { none: true };
      const pick = pickTrack(tr, lang);
      const segs = await fetchTrack(pick.baseUrl, 'omit');
      return segs.length ? finish(segs, pick.languageCode, pick.kind === 'asr', 'android-client') : null;
    },
    // B: the transcript-panel API the "Show transcript" button calls.
    async panel(id, lang, d) {
      const params = walk(d, 'getTranscriptEndpoint').map((e) => e.params).find(Boolean);
      if (!params) return null;
      const resp = await innertube('get_transcript', { params });
      const segs = walk(resp, 'transcriptSegmentRenderer').map((x) => ({
        start: Number(x.startMs) / 1000, end: Number(x.endMs) / 1000,
        text: txt(x.snippet).replace(/\s+/g, ' ').trim(),
      })).filter((x) => x.text);
      return segs.length ? finish(segs, null, null, 'transcript-panel-api') : null;
    },
    // C: the web caption link (usually blocked by PoToken in 2026, kept as a cheap try).
    async web(id, lang, d, tracks) {
      if (!tracks.length) return { none: true };
      const pick = pickTrack(tracks, lang);
      const segs = await fetchTrack(pick.baseUrl, 'include');
      return segs.length ? finish(segs, pick.languageCode, pick.kind === 'asr', 'web-caption') : null;
    },
  }; }

  async function getTranscript(d, tracks, lang, id, order) {
    const METHODS = quickMethods();
    const attempts = [];
    let sawNone = !tracks.length;
    for (const m of order || ['android', 'panel', 'web']) {
      try {
        const res = await METHODS[m](id, lang, d, tracks);
        if (res && res.status === 'ok') { res.attempts = [...attempts, `${m}: ok`]; return res; }
        if (res && res.none) { attempts.push(`${m}: no tracks`); continue; }
        attempts.push(`${m}: empty`);
      } catch (e) { attempts.push(`${m}: ${String(e.message || e).slice(0, 80)}`); }
    }
    const none = sawNone && !attempts.some((a) => /empty|HTTP/.test(a));
    return {
      status: none ? 'none' : 'blocked', segments: [], text: '', attempts,
      note: none ? 'No captions on this video.' : 'Quick methods were refused by YouTube — the extension will try the real player next.',
    };
  }

  function finish(segs, language, auto, source) {
    const words = segs.map((x) => x.text).join(' ').split(/\s+/).filter(Boolean);
    const paras = [];
    for (let i = 0; i < words.length; i += 140) paras.push(words.slice(i, i + 140).join(' '));
    return {
      script: paras.join('\n\n'),
      status: 'ok',
      language,
      auto: auto,
      source,
      segments: segs,
      text: segs.map((s) => s.text).join(' '),
      wordCount: segs.reduce((n, s) => n + s.text.split(/\s+/).filter(Boolean).length, 0),
    };
  }

  throw new Error('unknown op ' + op);
}
}
