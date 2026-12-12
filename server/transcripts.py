"""Server-side transcript + tag fetching (runs on your own PC, residential IP).

Method: YouTube's Android-app player API. In 2026 the web caption links need a
PoToken minted by the browser player; the Android client's caption links currently
don't. A proper Android app user-agent is sent (a browser extension cannot set one).
"""
from __future__ import annotations

import html
import os
import json
import re
import urllib.error
import urllib.request

YT_BASE = os.environ.get("AVENGER_YT_BASE", "https://www.youtube.com")  # test hook
ANDROID_VERSION = "20.10.38"
ANDROID_UA = f"com.google.android.youtube/{ANDROID_VERSION} (Linux; U; Android 11) gzip"
WEB_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def _req(url, data=None, ua=ANDROID_UA, timeout=20):
    url = url.replace("https://www.youtube.com", YT_BASE)
    headers = {"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9"}
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def player(video_id: str, lang="en") -> dict:
    body = {"context": {"client": {"clientName": "ANDROID", "clientVersion": ANDROID_VERSION, "hl": lang, "gl": "US"}},
            "videoId": video_id}
    return json.loads(_req("https://www.youtube.com/youtubei/v1/player?prettyPrint=false", body))


def parse_caption_body(body: str):
    body = (body or "").strip()
    if not body:
        return []
    if body.startswith("{"):
        j = json.loads(body)
        out = []
        for e in j.get("events", []):
            if not e.get("segs"):
                continue
            t = " ".join("".join(s.get("utf8", "") for s in e["segs"]).split())
            if t:
                st = e.get("tStartMs", 0) / 1000
                out.append({"start": st, "end": st + e.get("dDurationMs", 0) / 1000, "text": t})
        return out
    out = []
    for m in re.finditer(r'<text start="([\d.]+)"(?: dur="([\d.]+)")?[^>]*>(.*?)</text>', body, re.S):
        st = float(m.group(1))
        t = " ".join(html.unescape(html.unescape(re.sub(r"<[^>]+>", "", m.group(3)))).split())
        if t:
            out.append({"start": st, "end": st + float(m.group(2) or 0), "text": t})
    for m in re.finditer(r'<p t="(\d+)"(?: d="(\d+)")?[^>]*>(.*?)</p>', body, re.S):
        st = int(m.group(1)) / 1000
        t = " ".join(html.unescape(html.unescape(re.sub(r"<[^>]+>", "", m.group(3)))).split())
        if t:
            out.append({"start": st, "end": st + int(m.group(2) or 0) / 1000, "text": t})
    return out


def pick_track(tracks, lang):
    return (next((t for t in tracks if t.get("languageCode", "").startswith(lang) and t.get("kind") != "asr"), None)
            or next((t for t in tracks if t.get("languageCode", "").startswith(lang)), None)
            or next((t for t in tracks if t.get("kind") != "asr"), None) or tracks[0])


INNERTUBE_URL = "https://www.youtube.com/youtubei/v1/player?key=AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8&prettyPrint=false"
DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# Same client identities and order as the team's Channel JSON Converter v1.3 (strategy 2), plus an
# Android variant without androidSdkVersion (yt-dlp notes that field can trigger the PoToken check).
CLIENTS = [
    ("android", "3", ANDROID_UA, {"clientName": "ANDROID", "clientVersion": ANDROID_VERSION, "androidSdkVersion": 30,
                                   "osName": "Android", "osVersion": "11", "hl": "en", "gl": "US", "userAgent": ANDROID_UA}, None),
    ("android-sdkless", "3", ANDROID_UA, {"clientName": "ANDROID", "clientVersion": ANDROID_VERSION, "hl": "en", "gl": "US"}, None),
    ("embedded", "56", DESKTOP_UA, {"clientName": "WEB_EMBEDDED_PLAYER", "clientVersion": "1.20240111.01.00", "hl": "en", "gl": "US"},
     {"embedUrl": "https://www.youtube.com/"}),
    ("web", "1", DESKTOP_UA, {"clientName": "WEB", "clientVersion": "2.20240111.09.00", "hl": "en", "gl": "US"}, None),
]


def _post(url, body, ua, client_header):
    url = url.replace("https://www.youtube.com", YT_BASE)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        "User-Agent": ua, "Content-Type": "application/json", "Accept-Language": "en-US,en;q=0.9",
        "X-Youtube-Client-Name": client_header, "Origin": "https://www.youtube.com"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def json3_url(base_url: str) -> str:
    """REPLACE fmt with json3 (appending leaves fmt=srv3 XML in effect)."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    u = urlsplit(base_url)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != "fmt"] + [("fmt", "json3")]
    return urlunsplit((u.scheme or "https", u.netloc or "www.youtube.com", u.path, urlencode(q), ""))


def _from_player(pr, name, ua, lang, attempts, state):
    ps = pr.get("playabilityStatus") or {}
    tracks = (((pr.get("captions") or {}).get("playerCaptionsTracklistRenderer") or {}).get("captionTracks")) or []
    if not state["tags"]:
        state["tags"] = (pr.get("videoDetails") or {}).get("keywords") or []
    if not tracks:
        if ps.get("status") and ps.get("status") != "OK":
            attempts.append(f"{name}: playability {ps.get('status')} {ps.get('reason') or ''}".strip())
        elif ps or pr.get("captions") is not None or pr.get("videoDetails"):
            attempts.append(f"{name}: no caption tracks")
            state["noCaptions"] = state["noCaptions"] or name
        else:
            attempts.append(f"{name}: no captions data (inconclusive)")
        return None
    t = pick_track(tracks, lang)
    try:
        body = _req(json3_url(t["baseUrl"]), ua=ua)
    except urllib.error.HTTPError as e:
        attempts.append(f"{name}: timedtext HTTP {e.code}")
        if e.code == 429:
            state["rateLimited"] = True     # stop here — later strategies would only add misleading errors
        return None
    except Exception as e:
        attempts.append(f"{name}: timedtext failed {str(e)[:60]}")
        return None
    if not body.strip():
        attempts.append(f"{name}: timedtext returned empty")
        return None
    segs = parse_caption_body(body)
    if not segs:
        attempts.append(f"{name}: no caption segments")
        return None
    attempts.append(f"{name}: ok")
    text = " ".join(x["text"] for x in segs)
    words = text.split()
    script = "\n\n".join(" ".join(words[i:i + 140]) for i in range(0, len(words), 140))
    return {"status": "ok", "language": t.get("languageCode"), "auto": t.get("kind") == "asr", "source": f"server-{name}",
            "segments": segs, "text": text, "script": script, "wordCount": len(words)}


def android_transcript(video_id: str, lang="en") -> dict:
    """Server strategies in the team tool's order: ANDROID → (sdkless) → WEB_EMBEDDED → WEB → watch page HTML.
    Returns {transcript, tags, attempts}."""
    attempts, state = [], {"tags": [], "noCaptions": None}
    for name, header, ua, client, third in CLIENTS:
        body = {"context": {"client": dict(client)}, "videoId": video_id}
        if third:
            body["context"]["thirdParty"] = third
        try:
            pr = _post(INNERTUBE_URL, body, ua, header)
        except urllib.error.HTTPError as e:
            attempts.append(f"{name}: player HTTP {e.code}")
            if e.code == 429:
                return _rate_limited(state, attempts)
            continue
        except Exception as e:
            attempts.append(f"{name}: player failed {str(e)[:60]}")
            continue
        r = _from_player(pr, name, ua, lang, attempts, state)
        if r:
            return {"transcript": r, "tags": state["tags"], "attempts": attempts}
        if state.get("rateLimited"):
            return _rate_limited(state, attempts)
    try:
        page = _req(f"https://www.youtube.com/watch?v={video_id}&hl=en", ua=DESKTOP_UA)
        m = page.find("ytInitialPlayerResponse")
        pr = None
        if m >= 0:
            i = page.find("{", m)
            depth, in_s, esc = 0, False, False
            for j in range(i, len(page)):
                c = page[j]
                if in_s:
                    if esc: esc = False
                    elif c == "\\": esc = True
                    elif c == '"': in_s = False
                elif c == '"': in_s = True
                elif c == "{": depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        pr = json.loads(page[i:j + 1]); break
        if pr:
            r = _from_player(pr, "watchpage", DESKTOP_UA, lang, attempts, state)
            if r:
                return {"transcript": r, "tags": state["tags"], "attempts": attempts}
        else:
            attempts.append("watchpage: no player response")
    except urllib.error.HTTPError as e:
        attempts.append(f"watchpage: HTTP {e.code}")
        if e.code == 429:
            return _rate_limited(state, attempts)
    except Exception as e:
        attempts.append(f"watchpage: {str(e)[:60]}")
    if state.get("rateLimited"):
        return _rate_limited(state, attempts)
    if state["noCaptions"] and not any("empty" in a or "HTTP" in a for a in attempts):
        return {"transcript": {"status": "none", "segments": [], "text": "", "note": f"No captions (confirmed by {state['noCaptions']})"},
                "tags": state["tags"], "attempts": attempts}
    return {"transcript": {"status": "blocked", "segments": [], "text": "", "note": "; ".join(attempts)},
            "tags": state["tags"], "attempts": attempts}


def _rate_limited(state, attempts):
    return {"transcript": {"status": "rate-limited", "segments": [], "text": "",
                           "note": "YouTube rate limit (HTTP 429) on this PC's server requests — wait 15–30 minutes or let the extension fetch it."},
            "tags": state["tags"], "attempts": attempts}


def page_tags(video_id: str) -> list[str]:
    """Tags from the public watch page (player data, then <meta name=keywords>)."""
    page = _req(f"https://www.youtube.com/watch?v={video_id}&hl=en", ua=WEB_UA)
    m = re.search(r'"keywords"\s*:\s*(\[[^\]]*\])', page)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    m = re.search(r'<meta name="keywords" content="([^"]*)"', page)
    if m:
        v = html.unescape(m.group(1))
        if not v.lower().startswith("video, sharing, camera phone"):
            return [t.strip() for t in v.split(",") if t.strip()]
    return []


def page_tags_detail(video_id: str) -> dict:
    """Same sources as page_tags, but says which one answered and flags bot-check pages."""
    page = _req(f"https://www.youtube.com/watch?v={video_id}&hl=en", ua=WEB_UA)
    if "confirm you" in page and "not a bot" in page:
        return {"tags": None, "note": "YouTube showed a bot-check page to this PC's server — try again later"}
    m = re.search(r'"keywords"\s*:\s*(\[[^\]]*\])', page)
    if m:
        try:
            return {"tags": json.loads(m.group(1)), "note": "from the page's player data"}
        except Exception:
            pass
    m = re.search(r'<meta name="keywords" content="([^"]*)"', page)
    if m:
        v = html.unescape(m.group(1))
        if v.lower().startswith("video, sharing, camera phone"):
            return {"tags": [], "note": "page shows only YouTube's default keywords (video, sharing, camera phone…) = no creator tags"}
        return {"tags": [t.strip() for t in v.split(",") if t.strip()], "note": "from <meta name=keywords>"}
    return {"tags": [], "note": "no keywords on the page"}
