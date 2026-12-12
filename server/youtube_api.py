"""YouTube Data API v3 scraper (server side, no extension needed).

Gives exact publish date+time, exact views/likes/comments, and backend tags for any
public video. Cannot give other channels' transcripts (Google only lets the owner
download captions) — those come from transcripts.py or the extension.
Quota: channels.list 1 · playlistItems 1 per 50 · videos.list 1 per 50 · search 100.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from store import thumb_set

CATEGORY = {"1": "Film & Animation", "2": "Autos & Vehicles", "10": "Music", "15": "Pets & Animals", "17": "Sports",
            "19": "Travel & Events", "20": "Gaming", "22": "People & Blogs", "23": "Comedy", "24": "Entertainment",
            "25": "News & Politics", "26": "Howto & Style", "27": "Education", "28": "Science & Technology",
            "29": "Nonprofits & Activism"}


API_BASE = os.environ.get("AVENGER_API_BASE", "https://www.googleapis.com/youtube/v3")  # test hook


class ApiError(Exception):
    pass


class Api:
    def __init__(self, key: str):
        if not key:
            raise ApiError("No YouTube API key saved. Add it in System check.")
        self.key = key
        self.units = 0

    def get(self, path, cost=1, **params):
        params["key"] = self.key
        url = f"{API_BASE}/{path}?{urllib.parse.urlencode(params)}"
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                self.units += cost
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            self.units += cost
            try:
                msg = json.loads(e.read())["error"]["message"]
            except Exception:
                msg = f"HTTP {e.code}"
            raise ApiError(re.sub("<[^>]+>", "", msg)) from None


def iso_dur(s):
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return None
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def resolve_channel_id(api: Api, url: str) -> str:
    u = url.strip()
    m = re.search(r"(UC[\w-]{22})", u)
    if m:
        return m.group(1)
    m = re.search(r"@([\w.\-]+)", u)
    if m:
        j = api.get("channels", part="id", forHandle="@" + m.group(1))
        if j.get("items"):
            return j["items"][0]["id"]
    m = re.search(r"/user/([\w.\-]+)", u)
    if m:
        j = api.get("channels", part="id", forUsername=m.group(1))
        if j.get("items"):
            return j["items"][0]["id"]
    m = re.search(r"/c/([^/?#]+)", u) or re.search(r"youtube\.com/([^/@?#]+)$", u)
    if m:
        j = api.get("search", cost=100, part="snippet", type="channel", q=urllib.parse.unquote(m.group(1)), maxResults=1)
        if j.get("items"):
            return j["items"][0]["snippet"]["channelId"]
    raise ApiError(f"Could not find a channel for {url}")


def playlist_ids(api: Api, playlist_id: str, max_n: int, stop_ids=None):
    """Newest-first list of video ids. If stop_ids is given, stop as soon as a known id
    appears (an uploads playlist is newest-first, so everything after it is already stored)."""
    stop = set(stop_ids or [])
    ids, token, done = [], None, False
    while not done:
        p = dict(part="contentDetails", playlistId=playlist_id, maxResults=50)
        if token:
            p["pageToken"] = token
        j = api.get("playlistItems", **p)
        for it in j.get("items", []):
            vid = it["contentDetails"]["videoId"]
            if vid in stop:
                done = True
                break
            ids.append(vid)
        token = j.get("nextPageToken")
        if not token or (max_n and len(ids) >= max_n):
            break
    return ids[:max_n] if max_n else ids


def scrape(api: Api, url: str, tabs=("videos",), max_n=0, progress=lambda **k: None, known_ids=None) -> dict:
    progress(stage="Resolving channel (API)")
    cid = resolve_channel_id(api, url)
    c = api.get("channels", part="snippet,statistics,contentDetails,brandingSettings,topicDetails", id=cid)["items"][0]
    sn, st = c["snippet"], c["statistics"]
    channel = {
        "id": cid, "title": sn["title"], "handle": sn.get("customUrl"), "url": f"https://www.youtube.com/channel/{cid}",
        "description": sn.get("description", ""), "joinedAt": sn.get("publishedAt"), "country": sn.get("country"),
        "defaultLanguage": sn.get("defaultLanguage"),
        "avatar": (sn.get("thumbnails", {}).get("high") or sn.get("thumbnails", {}).get("default") or {}).get("url"),
        "banner": ((c.get("brandingSettings") or {}).get("image") or {}).get("bannerExternalUrl"),
        "subscriberCount": None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0)),
        "totalViews": int(st.get("viewCount", 0)), "videoCount": int(st.get("videoCount", 0)),
        "keywords": ((c.get("brandingSettings") or {}).get("channel") or {}).get("keywords", ""),
        "topicCategories": (c.get("topicDetails") or {}).get("topicCategories", []),
    }
    suffix = cid[2:]
    prefix = {"videos": "UULF", "shorts": "UUSH", "streams": "UULV"}
    stop_ids = set(known_ids or [])
    ids, tab_of, notes = [], {}, []
    for t in tabs:
        progress(stage=f"Listing {t} (API)", done=len(ids))
        try:
            lst = playlist_ids(api, prefix[t] + suffix, max_n, stop_ids)
        except ApiError as e:
            if t == "videos":
                lst = playlist_ids(api, "UU" + suffix, max_n, stop_ids)
            else:
                notes.append(f"{t}: {e}")
                lst = []
        for i in lst:
            if i not in tab_of:
                tab_of[i] = t
                ids.append(i)
    if max_n:
        ids = ids[:max_n]
    videos = []
    for i in range(0, len(ids), 50):
        progress(stage="Video details (API)", done=i, total=len(ids))
        j = api.get("videos", part="snippet,statistics,contentDetails,status,topicDetails,liveStreamingDetails", id=",".join(ids[i:i + 50]), maxResults=50)
        by = {v["id"]: v for v in j.get("items", [])}
        for vid in ids[i:i + 50]:
            a = by.get(vid)
            v = {"videoId": vid, "url": f"https://www.youtube.com/watch?v={vid}", "thumbnails": thumb_set(vid),
                 "isShort": tab_of[vid] == "shorts", "isLive": tab_of[vid] == "streams", "thumbnailText": None,
                 "chapters": [], "captionLanguages": [], "transcript": None, "errors": [],
                 "fetched": {"details": bool(a), "transcript": "pending"}, "listing": {"tab": tab_of[vid]}}
            if a:
                s2, s3, cd = a["snippet"], a.get("statistics", {}), a["contentDetails"]
                desc = s2.get("description", "")
                v.update({
                    "title": s2["title"], "description": desc, "tags": s2.get("tags", []),
                    "tagSources": ["youtube-data-api"], "tagsStatus": "ok" if s2.get("tags") else "creator-added-none",
                    "hashtags": sorted(set(re.findall(r"#[^\W_][\w]*", desc))),
                    "publishedAt": s2["publishedAt"], "durationSeconds": iso_dur(cd.get("duration")),
                    "viewCount": int(s3["viewCount"]) if "viewCount" in s3 else None,
                    "likeCount": int(s3["likeCount"]) if "likeCount" in s3 else None,
                    "commentCount": int(s3["commentCount"]) if "commentCount" in s3 else None,
                    "category": CATEGORY.get(s2.get("categoryId"), s2.get("categoryId")),
                    "defaultLanguage": s2.get("defaultLanguage") or s2.get("defaultAudioLanguage"),
                    "definition": cd.get("definition"), "hasCaptions": cd.get("caption") == "true",
                    "madeForKids": (a.get("status") or {}).get("madeForKids"),
                    "topicCategories": (a.get("topicDetails") or {}).get("topicCategories", []),
                    "liveBroadcast": a.get("liveStreamingDetails"),
                    "channelId": cid, "channelTitle": sn["title"],
                })
                if a.get("liveStreamingDetails"):
                    v["isLive"] = True
            videos.append(v)
    return {
        "schema": "adlevelify.channel/1",
        "tool": {"name": "Adlevelify Avenger 1", "component": "Server API scraper"},
        "scrapedAt": datetime.now(timezone.utc).isoformat(),
        "input": {"url": url, "tabs": list(tabs), "maxVideos": max_n},
        "source": {"method": "youtube-data-api", "notes": notes, "quotaUnits": api.units, "incremental": bool(known_ids)},
        "channel": channel, "videos": videos,
    }
