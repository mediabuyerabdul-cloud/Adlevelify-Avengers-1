"""Channel storage, import normalisation and merging."""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CHANNELS = DATA / "channels"
HISTORY = DATA / "history"
THUMBS = DATA / "thumbs"
for d in (CHANNELS, HISTORY, THUMBS):
    d.mkdir(parents=True, exist_ok=True)

_lock = threading.RLock()


def slug(s: str) -> str:
    s = re.sub(r"[^\w@\-]+", "_", s or "").strip("_")
    return s[:80] or "channel"


def channel_key(doc: dict) -> str:
    ch = doc.get("channel") or {}
    return ch.get("id") or slug(ch.get("handle") or ch.get("title") or ch.get("url") or "channel")


def thumb_set(vid: str) -> dict:
    b = f"https://i.ytimg.com/vi/{vid}/"
    return {"default": b + "default.jpg", "medium": b + "mqdefault.jpg", "high": b + "hqdefault.jpg",
            "standard": b + "sddefault.jpg", "maxres": b + "maxresdefault.jpg"}


def _norm_video(v: dict) -> dict:
    vid = v.get("videoId") or v.get("id") or v.get("video_id")
    out = {
        "videoId": vid,
        "url": v.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else None),
        "title": v.get("title"),
        "description": v.get("description"),
        "tags": v.get("tags") or [],
        "hashtags": v.get("hashtags") or [],
        "thumbnails": v.get("thumbnails") if isinstance(v.get("thumbnails"), dict) else thumb_set(vid),
        "thumbnailText": v.get("thumbnailText"),
        "publishedAt": v.get("publishedAt") or _ytdlp_date(v),
        "uploadDate": v.get("uploadDate"),
        "durationSeconds": v.get("durationSeconds", v.get("duration")),
        "viewCount": v.get("viewCount", v.get("view_count")),
        "likeCount": v.get("likeCount", v.get("like_count")),
        "commentCount": v.get("commentCount", v.get("comment_count")),
        "category": v.get("category") or ((v.get("categories") or [None])[0]),
        "isShort": v.get("isShort"),
        "isLive": v.get("isLive") if "isLive" in v else None,
        "wasLive": v.get("wasLive", v.get("was_live")),
        "chapters": v.get("chapters") or [],
        "captionLanguages": v.get("captionLanguages") or [],
        "transcript": v.get("transcript"),
        "listing": v.get("listing"),
        "fetched": v.get("fetched") or {"details": bool(v.get("description") is not None), "transcript": "pending"},
        "errors": v.get("errors") or [],
    }
    # keep any extra keys the extension/API added (licensedContent, madeForKids, topicCategories, …)
    for k, val in v.items():
        if k not in out and k not in ("id", "video_id", "view_count", "like_count", "comment_count", "duration", "categories", "was_live"):
            out[k] = val
    if out["fetched"].get("transcript") == "pending" and isinstance(out["transcript"], dict):
        out["fetched"]["transcript"] = out["transcript"].get("status", "ok")
    if out["fetched"].get("details") and not out.get("tagsStatus"):
        out["tagsStatus"] = "ok" if out["tags"] else "creator-added-none"
    if not out["hashtags"] and out["description"]:
        out["hashtags"] = sorted(set(re.findall(r"#[^\W_][\w]*", out["description"])))
    return out


def _ytdlp_date(v: dict):
    if v.get("timestamp"):
        return datetime.fromtimestamp(v["timestamp"], tz=timezone.utc).isoformat()
    ud = v.get("upload_date")
    if ud and len(ud) == 8:
        return f"{ud[:4]}-{ud[4:6]}-{ud[6:]}"
    return None


def normalise(doc) -> dict:
    """Accept our schema, a bare list of videos, or a yt-dlp playlist dump."""
    if isinstance(doc, list):
        doc = {"channel": {}, "videos": doc}
    if not isinstance(doc, dict):
        raise ValueError("JSON must be an object or a list")
    if "entries" in doc and "videos" not in doc:  # yt-dlp
        doc = {
            "channel": {"id": doc.get("channel_id") or doc.get("id"), "title": doc.get("channel") or doc.get("title"),
                        "url": doc.get("channel_url") or doc.get("webpage_url"), "handle": doc.get("uploader_id"),
                        "description": doc.get("description"), "subscriberCount": doc.get("channel_follower_count")},
            "videos": [e for e in doc.get("entries") or [] if isinstance(e, dict)],
            "source": {"method": "yt-dlp import"},
        }
    if "videos" not in doc:
        raise ValueError("No 'videos' list found — is this a channel JSON from the Channel JSON Scraper?")
    ch = dict(doc.get("channel") or {})
    vids = [_norm_video(v) for v in doc.get("videos") or [] if isinstance(v, dict)]
    vids = [v for v in vids if v["videoId"]]
    if not ch.get("id"):
        ids = {v.get("channelId") for v in vids if v.get("channelId")}
        if len(ids) == 1:
            ch["id"] = ids.pop()
    if not ch.get("title"):
        titles = {v.get("channelTitle") for v in vids if v.get("channelTitle")}
        ch["title"] = titles.pop() if len(titles) == 1 else (ch.get("handle") or "Imported channel")
    out = {k: v for k, v in doc.items() if k not in ("channel", "videos")}
    out.update({"schema": "adlevelify.channel/1", "channel": ch, "videos": vids})
    out.setdefault("scrapedAt", datetime.now(timezone.utc).isoformat())
    out["stats"] = compute_stats(vids)
    return out


def compute_stats(vids):
    return {
        "videos": len(vids),
        "withDetails": sum(1 for v in vids if (v.get("fetched") or {}).get("details")),
        "withTranscript": sum(1 for v in vids if (v.get("transcript") or {}).get("status") == "ok"),
        "withTags": sum(1 for v in vids if v.get("tags")),
        "withThumbnailText": sum(1 for v in vids if v.get("thumbnailText") is not None),
    }


def save(doc: dict) -> str:
    doc = normalise(doc)
    ch = doc.get("channel") or {}
    if not ch.get("id") and not doc["videos"] and ch.get("title") in (None, "", "Imported channel"):
        raise ValueError("Empty channel pack (no channel id, no videos) — not saved")
    key = channel_key(doc)
    with _lock:
        path = CHANNELS / f"{key}.json"
        if path.exists():
            hist = HISTORY / key
            hist.mkdir(exist_ok=True)
            path.replace(hist / f"{int(time.time())}.json")
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return key


def load(key: str) -> dict:
    if not re.fullmatch(r"[\w@\-]+", key or ""):
        raise KeyError(key)
    path = CHANNELS / f"{key}.json"
    if not path.exists():
        raise KeyError(key)
    return json.loads(path.read_text(encoding="utf-8"))


def write(key: str, doc: dict):
    doc["stats"] = compute_stats(doc["videos"])
    with _lock:
        (CHANNELS / f"{key}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def delete(key: str):
    with _lock:
        p = CHANNELS / f"{key}.json"
        if p.exists() and p.parent == CHANNELS:
            hist = HISTORY / key
            hist.mkdir(parents=True, exist_ok=True)
            p.replace(hist / f"{int(time.time())}.json")     # kept so it can be restored
    lib = load_lib()
    if lib["assign"].pop(key, None) is not None:
        save_lib(lib)


# ---------------------------------------------------------------- library (niche folders)
LIB = DATA / "library.json"


def load_lib():
    try:
        lib = json.loads(LIB.read_text(encoding="utf-8"))
    except Exception:
        lib = {}
    lib.setdefault("folders", [])
    lib.setdefault("assign", {})
    return lib


def save_lib(lib):
    with _lock:
        LIB.write_text(json.dumps(lib, ensure_ascii=False, indent=1), encoding="utf-8")


def add_folder(name: str):
    name = (name or "").strip()[:60]
    if not name:
        raise ValueError("Folder name is empty")
    lib = load_lib()
    if name not in lib["folders"]:
        lib["folders"].append(name)
    save_lib(lib)
    return lib


def rename_folder(old: str, new: str):
    lib = load_lib()
    new = new.strip()[:60]
    if not new:
        raise ValueError("Folder name is empty")
    if new != old and new in lib["folders"]:
        raise ValueError(f"A folder named “{new}” already exists")
    lib["folders"] = [new if f == old else f for f in lib["folders"]]
    lib["assign"] = {k: (new if f == old else f) for k, f in lib["assign"].items()}
    save_lib(lib)


def remove_folder(name: str):
    lib = load_lib()
    lib["folders"] = [f for f in lib["folders"] if f != name]
    lib["assign"] = {k: f for k, f in lib["assign"].items() if f != name}
    save_lib(lib)


def assign(keys, folder: str):
    lib = load_lib()
    for k in keys:
        if folder:
            lib["assign"][k] = folder
        else:
            lib["assign"].pop(k, None)
    if folder and folder not in lib["folders"]:
        lib["folders"].append(folder)
    save_lib(lib)


def deleted():
    """Channels removed from the library whose older versions are still in data/history."""
    out = []
    for d in sorted(HISTORY.iterdir()) if HISTORY.exists() else []:
        if not d.is_dir() or (CHANNELS / f"{d.name}.json").exists():
            continue
        vs = versions(d.name)
        if not vs:
            continue
        try:
            title = (json.loads((d / f"{vs[0]['version']}.json").read_text(encoding="utf-8")).get("channel") or {}).get("title")
        except Exception:
            title = None
        out.append({"key": d.name, "title": title or d.name, "versions": vs})
    return out


def versions(key: str):
    d = HISTORY / key
    if not re.fullmatch(r"[\w@\-]+", key or "") or not d.exists():
        return []
    out = []
    for p in sorted(d.glob("*.json"), reverse=True):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            out.append({"version": p.stem, "scrapedAt": doc.get("scrapedAt"), "stats": doc.get("stats") or compute_stats(doc.get("videos") or [])})
        except Exception:
            continue
    return out


def restore(key: str, version: str):
    if not re.fullmatch(r"\d+", version or ""):
        raise KeyError(version)
    src = HISTORY / key / f"{version}.json"
    if not src.exists():
        raise KeyError(version)
    doc = json.loads(src.read_text(encoding="utf-8"))
    return save(doc)


def list_channels():
    lib = load_lib()
    out = []
    for p in sorted(CHANNELS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        ch = d.get("channel") or {}
        out.append({"key": p.stem, "id": ch.get("id"), "title": ch.get("title"), "handle": ch.get("handle"),
                    "avatar": ch.get("avatar"), "subscriberCount": ch.get("subscriberCount"),
                    "scrapedAt": d.get("scrapedAt"), "stats": d.get("stats") or compute_stats(d.get("videos") or []),
                    "method": (d.get("source") or {}).get("method"), "folder": lib["assign"].get(p.stem, "")})
    return out


def append_new(key: str, new_doc: dict) -> dict:
    """'Latest Data' incremental update: keep everything already stored and add only the
    videos that aren't in the pack yet. Refreshes channel-level stats. Returns {added, total}."""
    new_doc = normalise(new_doc)
    with _lock:
        try:
            existing = load(key)
        except KeyError:
            # nothing stored yet — treat it as a normal save
            save(new_doc)
            return {"added": len(new_doc.get("videos") or []), "total": len(new_doc.get("videos") or []), "created": True}
        have = {v["videoId"] for v in existing.get("videos") or []}
        fresh = [v for v in new_doc.get("videos") or [] if v.get("videoId") and v["videoId"] not in have]
        # newest first: put the new videos ahead of the old ones
        existing["videos"] = fresh + (existing.get("videos") or [])
        ch = existing.get("channel") or {}
        for k in ("subscriberCount", "totalViews", "videoCount", "avatar", "banner", "description", "keywords"):
            nv = (new_doc.get("channel") or {}).get(k)
            if nv not in (None, ""):
                ch[k] = nv
        existing["channel"] = ch
        existing["lastUpdatedAt"] = datetime.now(timezone.utc).isoformat()
    # save() keeps the previous pack as a version
    save(existing)
    return {"added": len(fresh), "total": len(existing["videos"]), "created": False}


class ChannelGone(Exception):
    """The channel was deleted from the library while a job was still writing to it."""


def merge_videos(key: str, updates: list[dict]):
    """Merge per-video results (from the extension's fill job or yt-dlp) into a stored channel."""
    with _lock:
        try:
            doc = load(key)
        except KeyError:
            raise ChannelGone(key) from None
        by_id = {v["videoId"]: v for v in doc["videos"]}
        for u in updates:
            v = by_id.get(u.get("videoId"))
            if not v:
                continue
            if u.get("error"):
                v.setdefault("errors", []).append(u["error"])
                if u.get("transcript") and (v.get("transcript") or {}).get("status") != "ok":
                    v["transcript"] = u["transcript"]
                    v.setdefault("fetched", {})["transcript"] = u["transcript"].get("status")
                continue
            for k in ("title", "description", "tags", "tagSources", "publishedAt", "uploadDate", "durationSeconds", "viewCount",
                      "likeCount", "commentCount", "category", "chapters", "captionLanguages", "isFamilySafe"):
                if u.get(k) not in (None, [], ""):
                    v[k] = u[k]
            if u.get("transcript") and not ((v.get("transcript") or {}).get("status") == "ok" and u["transcript"].get("status") != "ok"):
                v["transcript"] = u["transcript"]
                v.setdefault("fetched", {})["transcript"] = u["transcript"].get("status")
            if u.get("description") is not None or u.get("tags") is not None:
                v["tagsStatus"] = "ok" if v.get("tags") else "creator-added-none"
            if u.get("description") is not None:
                v["hashtags"] = sorted(set(re.findall(r"#[^\W_][\w]*", u["description"])))
                v.setdefault("fetched", {})["details"] = True
        write(key, doc)
