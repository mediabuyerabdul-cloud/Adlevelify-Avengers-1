"""Row building (sorting, date breakdown) and word-frequency analysis."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

STOP = set("""
a about above after again against all almost also am an and any are aren't as at be because been before being below
between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each even ever
every few for from further get gets got had hadn't has hasn't have haven't having he he'd he'll he's her here here's
hers herself him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself just let's like
made make many may me might more most much must mustn't my myself no nor not now of off on once one only or other
ought our ours ourselves out over own really same say said says shan't she she'd she'll she's should shouldn't so
some such than that that's the their theirs them themselves then there there's these they they'd they'll they're
they've this those though through to too under until up upon us very was wasn't we we'd we'll we're we've were
weren't what what's when when's where where's which while who who's whom why why's will with won't would wouldn't
yet you you'd you'll you're you've your yours yourself yourselves also still back well way going go gonna wanna
yeah oh okay ok right thing things something get got lot lots kind sort actually basically literally
""".split())
YT_BOILERPLATE = set("""
video videos channel subscribe subscribed subscribing like likes comment comments share watch watching http https
www com youtube youtu be bell notification click link links below description follow instagram twitter tiktok
facebook patreon music applause laughter
""".split())

FIELDS = {
    "titles": "Video titles",
    "thumbnailText": "Thumbnail text",
    "tags": "Backend tags",
    "descriptions": "Descriptions",
    "transcripts": "Scripts & transcripts",
}

WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)
URL_RE = re.compile(r"https?://\S+|www\.\S+")
BRACKET_RE = re.compile(r"\[[^\]]{1,30}\]")


def tokens(text: str, min_len: int, stop: set):
    text = BRACKET_RE.sub(" ", URL_RE.sub(" ", text or "")).lower().replace("’", "'")
    return [w for w in WORD_RE.findall(text) if len(w) >= min_len and w not in stop and not w.isdigit()]


def field_text(v: dict, field: str):
    """Returns a list of 'documents' for this video+field (tags are counted as whole phrases)."""
    if field == "titles":
        return [v.get("title") or ""]
    if field == "descriptions":
        return [v.get("description") or ""]
    if field == "thumbnailText":
        return [v.get("thumbnailText") or ""]
    if field == "transcripts":
        t = v.get("transcript") or {}
        return [t.get("text") or ""]
    if field == "tags":
        return list(v.get("tags") or [])
    return []


def word_freq(videos: list[dict], fields: list[str], top=50, min_len=3, use_stop=True, ignore_yt=True, phrases=True):
    stop = (STOP if use_stop else set()) | (YT_BOILERPLATE if ignore_yt else set())
    out = {}
    for f in fields:
        words, vids_with, bigrams, tag_counter = Counter(), Counter(), Counter(), Counter()
        available = 0
        for v in videos:
            docs = field_text(v, f)
            if f == "thumbnailText" and v.get("thumbnailText") is None:
                continue
            if f == "transcripts" and (v.get("transcript") or {}).get("status") != "ok":
                continue
            if not any(d for d in docs):
                continue
            available += 1
            seen = set()
            for d in docs:
                toks = tokens(d, min_len, stop)
                words.update(toks)
                seen.update(toks)
                if phrases:
                    for chunk in re.split(r"[\n.!?|•:;()\[\]#]+", URL_RE.sub(" ", BRACKET_RE.sub(" ", d.lower()))):
                        raw = WORD_RE.findall(chunk)
                        for a, b in zip(raw, raw[1:]):
                            if a in stop or b in stop or len(a) < 2 or len(b) < 2 or a.isdigit() or b.isdigit():
                                continue
                            bigrams[f"{a} {b}"] += 1
            vids_with.update(seen)
            if f == "tags":
                tag_counter.update(t.strip().lower() for t in docs if t.strip())
        res = {
            "label": FIELDS[f],
            "videosAnalysed": available,
            "videosTotal": len(videos),
            "words": [{"word": w, "count": c, "videos": vids_with[w]} for w, c in words.most_common(top)],
            "phrases": [{"phrase": p, "count": c} for p, c in bigrams.most_common(top) if c > 1],
        }
        if f == "tags":
            res["wholeTags"] = [{"tag": t, "count": c} for t, c in tag_counter.most_common(top)]
        out[f] = res
    return out


# ---------------------------------------------------------------- rows
def parse_dt(s):
    if not s:
        return None, False
    try:
        if len(s) == 10:
            return datetime.fromisoformat(s), False
        return datetime.fromisoformat(s.replace("Z", "+00:00")), True
    except Exception:
        return None, False


def sort_videos(videos, sort: str):
    idx = {v["videoId"]: i for i, v in enumerate(videos)}

    def ts(v):
        d, _ = parse_dt(v.get("publishedAt"))
        if d is None:
            return float(-idx[v["videoId"]])  # listing order: newest first
        if d.tzinfo is None:
            d = d.replace(tzinfo=ZoneInfo("UTC"))
        return d.timestamp()

    if sort == "popular":
        return sorted(videos, key=lambda v: (v.get("viewCount") or -1), reverse=True)
    if sort == "oldest":
        return sorted(videos, key=ts)
    return sorted(videos, key=ts, reverse=True)


def fmt_dur(s):
    if s is None:
        return ""
    s = int(s)
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def date_parts(v, tz: str):
    d, has_time = parse_dt(v.get("publishedAt"))
    if d is None:
        return {"date": "", "day": "", "month": "", "year": "", "time": "", "timeKnown": False}
    if has_time:
        try:
            d = d.astimezone(ZoneInfo(tz))
        except Exception:
            pass
    return {"date": d.strftime("%Y-%m-%d"), "day": d.strftime("%A"), "month": d.strftime("%B"), "year": d.year,
            "time": d.strftime("%H:%M") if has_time else "n/a", "timeKnown": has_time}


def vtype(v):
    if v.get("isShort"):
        return "Short"
    if v.get("isLive") and (v.get("listing") or {}).get("tab", "streams") == "streams":
        return "Live"
    return "Video"
