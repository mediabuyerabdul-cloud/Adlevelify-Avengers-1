"""Hook, pacing and competitor comparison using Phase 1 JSON packs (and optional reference video files).
Views are shown as context only — never as a target or a promise."""
from __future__ import annotations

import re
import statistics as st
import subprocess

from .align import tokens
from .media import ffmpeg_bin, fmt_ts

STOP = set("""a an the and or but of to in on for with at by from is are was were be been it its this that these those as into about
how why what when who which you your we our they their i my me he she his her them so not no do does did can will would just than then
there here out up down over under again more most very new best top video videos""".split())


def _kw(text):
    return [t for t in tokens(text or "") if t not in STOP and len(t) > 2]


def _seg_words(segs, a, b):
    return " ".join(s["text"] for s in segs if s.get("start", 0) < b and (s.get("end") or s.get("start", 0)) >= a)


def ref_profile(doc, max_videos=60):
    """Per-video opening/pace stats for one channel pack."""
    vids = [v for v in doc.get("videos", []) if not v.get("isShort")]
    out = []
    for v in vids:
        tr = v.get("transcript") or {}
        segs = tr.get("segments") or []
        if tr.get("status") != "ok" or len(segs) < 5:
            continue
        first = segs[0].get("start", 0)
        last = max((s.get("end") or s.get("start", 0)) for s in segs)
        n = sum(len(s["text"].split()) for s in segs)
        if last - first < 30:
            continue
        hook = _seg_words(segs, 0, 30)
        kw = set(_kw(v.get("title")))
        echo = len(kw & set(tokens(hook))) / len(kw) if kw else None
        out.append({"videoId": v.get("videoId"), "title": v.get("title"), "views": v.get("viewCount"), "duration": v.get("durationSeconds"),
                    "wpm": round(n / ((last - first) / 60), 1), "firstWordAt": round(first, 1), "hookWords": len(hook.split()),
                    "hook": hook, "titleEcho": echo, "publishedAt": v.get("publishedAt")})
        if len(out) >= max_videos:
            break
    return out


def ref_cut_rate(path, is_cancelled=lambda: False):
    """Cuts per minute of a reference video file (fast: scene detection on a 320-px stream)."""
    ff, _ = ffmpeg_bin()
    r = subprocess.run([ff, "-hide_banner", "-nostdin", "-i", str(path), "-an", "-vf", "scale=320:-2,select='gt(scene\\,0.3)',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace", timeout=7200)
    cuts = re.findall(r"pts_time:([\d.]+)", r.stderr)
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    dur = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)) if d else 0
    first30 = sum(1 for c in cuts if float(c) <= 30)
    return {"file": str(path), "cutsPerMinute": round(len(cuts) / max(dur / 60, 1e-6), 1) if dur else None, "cutsFirst30s": first30, "duration": dur}


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 1) if xs else None


def compare(title, words, shots, info, refs: dict, ref_media=None, own_doc=None, script=""):
    """refs: {channelName: [profiles]}. Returns findings (editorial), stats and a comparison table."""
    dur = info["duration"]
    f = []
    hook = " ".join(w["word"] for w in words if w["start"] < 30)
    mine = {"duration": round(dur), "hookWords": len(hook.split()), "firstWordAt": round(words[0]["start"], 1) if words else None,
            "cutsFirst30s": sum(1 for s in shots if 0 < s["start"] <= 30),
            "cutsPerMinute": round(len(shots) / max(dur / 60, 1e-6), 1)}
    if words:
        span = words[-1]["end"] - words[0]["start"]
        mine["wpm"] = round(len(words) / max(span / 60, 1e-6), 1)
    kw = set(_kw(title))
    mine["titleEcho"] = round(len(kw & set(tokens(hook))) / len(kw), 2) if kw else None
    table = []
    allp = [p for ps in refs.values() for p in ps]
    for name, ps in refs.items():
        table.append({"channel": name, "videos": len(ps), "medianWpm": _med([p["wpm"] for p in ps]), "medianHookWords": _med([p["hookWords"] for p in ps]),
                      "medianFirstWordAt": _med([p["firstWordAt"] for p in ps]), "medianDurationMin": _med([(p["duration"] or 0) / 60 for p in ps if p["duration"]]),
                      "medianTitleEcho": _med([p["titleEcho"] for p in ps]), "medianViews": _med([p["views"] for p in ps])})
    ref_cuts = [r for r in (ref_media or []) if r.get("cutsPerMinute") is not None]
    comp = {"medianWpm": _med([p["wpm"] for p in allp]), "medianHookWords": _med([p["hookWords"] for p in allp]),
            "medianFirstWordAt": _med([p["firstWordAt"] for p in allp]), "medianTitleEcho": _med([p["titleEcho"] for p in allp]),
            "medianDurationMin": _med([(p["duration"] or 0) / 60 for p in allp if p["duration"]]),
            "medianCutsPerMinute": _med([r["cutsPerMinute"] for r in ref_cuts]), "medianCutsFirst30s": _med([r["cutsFirst30s"] for r in ref_cuts]),
            "videos": len(allp), "referenceFiles": len(ref_cuts)}
    note = " (editorial comparison — reference views are context, not a target)"
    if allp and words:
        if comp["medianFirstWordAt"] is not None and mine["firstWordAt"] is not None and mine["firstWordAt"] > comp["medianFirstWordAt"] + 4:
            f.append({"module": "hook", "type": "hook_late_start", "category": "editorial", "title": f"Narration starts at {mine['firstWordAt']} s",
                      "severity": "low", "confidence": "medium", "start": 0, "end": mine["firstWordAt"],
                      "explanation": f"Reference videos typically start talking by {comp['medianFirstWordAt']} s{note}.",
                      "suggestion": "Open on the first line sooner, or make the silent intro visually gripping."})
        if comp["medianHookWords"] and mine["hookWords"] < 0.7 * comp["medianHookWords"]:
            f.append({"module": "hook", "type": "hook_sparse", "category": "editorial", "title": "Opening 30 s says less than reference videos",
                      "severity": "low", "confidence": "medium", "start": 0, "end": 30,
                      "explanation": f"{mine['hookWords']} words in the first 30 s vs a median of {comp['medianHookWords']:.0f} in the reference channels{note}.",
                      "suggestion": "State the video's promise or question in the first few seconds."})
        if kw and mine["titleEcho"] is not None and mine["titleEcho"] < 0.34:
            f.append({"module": "hook", "type": "hook_title", "category": "editorial", "title": "Title topic not mentioned in the opening",
                      "severity": "medium", "confidence": "medium", "start": 0, "end": 30,
                      "explanation": f"Only {mine['titleEcho']:.0%} of the title's key words are heard in the first 30 s (reference median {comp['medianTitleEcho'] or 0:.0%}).",
                      "suggestion": "Echo the title's promise early so viewers know they clicked the right video."})
        if comp["medianWpm"] and mine.get("wpm"):
            r = mine["wpm"] / comp["medianWpm"]
            if r < 0.75 or r > 1.3:
                f.append({"module": "pacing", "type": "pace_vs_niche", "category": "editorial",
                          "title": f"Narration pace {mine['wpm']:.0f} wpm vs niche {comp['medianWpm']:.0f} wpm",
                          "severity": "low", "confidence": "medium", "start": 0, "end": dur,
                          "explanation": f"Your narration is {'slower' if r < 1 else 'faster'} than the reference channels{note}.",
                          "suggestion": "Adjust speaking speed if it feels off for this audience."})
    if comp["medianCutsPerMinute"] and mine["cutsPerMinute"] < 0.5 * comp["medianCutsPerMinute"]:
        f.append({"module": "pacing", "type": "cuts_vs_niche", "category": "editorial",
                  "title": f"{mine['cutsPerMinute']} visual changes/min vs {comp['medianCutsPerMinute']} in reference videos",
                  "severity": "low", "confidence": "medium", "start": 0, "end": dur,
                  "explanation": "Visuals change much less often than in the reference videos you supplied.",
                  "suggestion": "Add more supporting visuals where the narration moves to a new point."})
    # pacing inside the video: long stretches without a visual change
    lulls = []
    for s in shots:
        if s["dur"] >= 25 and not s.get("blank"):
            lulls.append(s)
    for s in lulls[:10]:
        f.append({"module": "pacing", "type": "pacing_lull", "category": "editorial", "title": f"No visual change for {s['dur']:.0f} s",
                  "severity": "low", "confidence": "high", "start": s["start"], "end": s["end"],
                  "explanation": f"The same shot runs {fmt_ts(s['start'])}–{fmt_ts(s['end'])}.", "suggestion": "Break it up with a cutaway, graphic or B-roll."})
    # own channel: is this script close to one you already uploaded?
    own = None
    if own_doc:
        own = own_similarity(script or " ".join(w["word"] for w in words), title, own_doc)
    return {"findings": f, "mine": mine, "niche": comp, "table": table, "own": own,
            "coverage": {"competitors": 1.0 if allp else 0}, "hook": hook}


def _shingles(text, n=5):
    t = tokens(text)
    return {" ".join(t[i:i + n]) for i in range(max(0, len(t) - n + 1))}


def own_similarity(text, title, doc):
    mine = _shingles(text)
    res = []
    for v in doc.get("videos", []):
        tr = (v.get("transcript") or {}).get("text") or ""
        if len(tr) < 200 or not mine:
            continue
        other = _shingles(tr)
        j = len(mine & other) / max(1, min(len(mine), len(other)))
        tj = len(set(_kw(title)) & set(_kw(v.get("title")))) / max(1, len(set(_kw(title))))
        res.append({"videoId": v.get("videoId"), "title": v.get("title"), "scriptOverlap": round(j, 3), "titleOverlap": round(tj, 2)})
    res.sort(key=lambda r: -r["scriptOverlap"])
    titles = [v.get("title") or "" for v in doc.get("videos", [])]
    return {"channel": doc.get("channel", {}).get("title") or doc.get("key"), "videosCompared": len(res), "closest": res[:5],
            "uploads": len(doc.get("videos", [])), "titlesSample": titles[:10]}
