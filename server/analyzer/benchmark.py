"""Benchmark & recommendation: how this video's package compares with what performs in the niche.

Everything here is measured from your Phase 1 competitor packs (views, dates, titles, transcripts) and this video's
report. Per the brief, scores are *estimated assessment scores* — not CTR predictions, not probabilities of going
viral, not guarantees. Thumbnail, upload timing and the algorithm are not in the data, and the UI says so.

How it works
  • outlier score of a competitor video = its views ÷ its channel's median views (videos ≥ 14 days old, no Shorts)
  • "top performers" = videos with outlier ≥ 1.5× (or the top quarter when a niche has few)
  • each measurable feature gets a 0–10 score for how close this video is to what top performers do
  • Spearman correlation shows which features actually go with higher outlier scores in *this* niche
  • similar-video estimate: the competitor videos most similar to yours on these features, and how they performed
"""
from __future__ import annotations

import math
import re
import statistics as st
import time
from datetime import datetime, timezone

from .align import tokens

STOP = set("""a an the and or but of to in on for with at by from is are was were be been it its this that these those as into about
how why what when who which you your we our they their i my me he she his her them so not no do does did can will would just than then
there here out up down over under again more most very new""".split())
TWIST = re.compile(r"\b(until|then|but|after|before|now|finally|turned|became|instead)\b|\.\.\.|…|—| - ", re.I)
CURIOSITY = re.compile(r"\b(secret|hidden|nobody|no one|never|mystery|shock\w*|unbeliev\w*|crazy|worthless|laughed|mocked|refused|"
                       r"rejected|ignored|abandoned|forgotten|found|discovered|revealed|what happened|why)\b", re.I)
DIMS = [("title", "Title", 0.20), ("hook", "Hook (first 30 s)", 0.20), ("script", "Script & length", 0.15),
        ("visuals", "Visuals & pacing", 0.15), ("voice", "Voiceover & audio", 0.15), ("production", "Production quality", 0.15)]


def _kw(text):
    return {t for t in tokens(text or "") if t not in STOP and len(t) > 2}


def title_features(title):
    t = title or ""
    return {"titleChars": len(t), "titleWords": len(t.split()),
            "titleNumber": 1.0 if re.search(r"\d", t) else 0.0,
            "titleMoney": 1.0 if re.search(r"[$£€]\s?\d|\d+\s?(dollars|k\b|million|billion)", t, re.I) else 0.0,
            "titleTwist": 1.0 if TWIST.search(t) else 0.0,
            "titleCuriosity": float(len(CURIOSITY.findall(t)))}


def _age_days(published):
    try:
        d = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - d).total_seconds() / 86400
    except Exception:
        return None


def competitor_rows(docs):
    """One row per eligible competitor video with features + outlier score."""
    rows = []
    for doc in docs:
        ch = (doc.get("channel") or {}).get("title") or doc.get("key") or "?"
        vids = [v for v in doc.get("videos", []) if not v.get("isShort") and v.get("viewCount") is not None
                and (v.get("durationSeconds") or 0) >= 60]
        aged = [v for v in vids if (_age_days(v.get("publishedAt")) or 999) >= 14]
        if len(aged) < 5:
            continue
        med = st.median([v["viewCount"] for v in aged]) or 1
        for v in aged:
            tr = v.get("transcript") or {}
            segs = tr.get("segments") or []
            r = {"channel": ch, "videoId": v.get("videoId"), "title": v.get("title") or "", "views": v["viewCount"],
                 "outlier": v["viewCount"] / med, "durationMin": (v.get("durationSeconds") or 0) / 60,
                 "ageDays": round(_age_days(v.get("publishedAt")) or 0), **title_features(v.get("title"))}
            if v.get("likeCount") is not None and v["viewCount"]:
                r["likeRate"] = v["likeCount"] / v["viewCount"]
            if tr.get("status") == "ok" and len(segs) >= 5:
                first = segs[0].get("start", 0)
                last = max((s.get("end") or s.get("start", 0)) for s in segs)
                n = sum(len(s["text"].split()) for s in segs)
                hook = " ".join(s["text"] for s in segs if s.get("start", 0) < 30)
                kw = _kw(v.get("title"))
                r.update({"wpm": n / max((last - first) / 60, 0.1), "hookWords": len(hook.split()), "firstWordAt": first,
                          "titleEcho": len(kw & set(tokens(hook))) / len(kw) if kw else None, "hook": hook[:400]})
            rows.append(r)
    return rows


def _spearman(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 12:
        return None

    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r
    a, b = rank([p[0] for p in pairs]), rank([p[1] for p in pairs])
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return round(num / den, 3) if den else None


def _q(vals, p):
    v = sorted(vals)
    if not v:
        return None
    k = (len(v) - 1) * p
    f, c = math.floor(k), math.ceil(k)
    return v[f] + (v[c] - v[f]) * (k - f)


FEATURES = {  # key: (label, unit, dimension)
    "titleChars": ("Title length", "characters", "title"), "titleWords": ("Title words", "words", "title"),
    "titleNumber": ("Number in title", "yes/no", "title"), "titleMoney": ("Money amount in title", "yes/no", "title"),
    "titleTwist": ("Twist structure (… until / then / —)", "yes/no", "title"), "titleCuriosity": ("Curiosity / conflict words", "count", "title"),
    "titleSimilarity": ("Topic overlap with top-performing titles", "0–1", "title"),
    "hookWords": ("Words in the first 30 s", "words", "hook"), "firstWordAt": ("Narration starts at", "s", "hook"),
    "titleEcho": ("Title words heard in the first 30 s", "share", "hook"),
    "wpm": ("Narration pace", "wpm", "script"), "durationMin": ("Length", "min", "script"),
}


def _feature_score(mine, top_vals, binary=False):
    """0–10: how close this video is to what top performers do."""
    vals = [v for v in top_vals if v is not None]
    if mine is None or len(vals) < 5:
        return None, None
    if binary:
        share = sum(1 for v in vals if v >= 0.5) / len(vals)
        s = 10 * (share if mine >= 0.5 else 1 - share)
        return round(s, 1), {"topShare": round(share, 2)}
    q1, q2, q3 = _q(vals, 0.25), _q(vals, 0.5), _q(vals, 0.75)
    iqr = max(q3 - q1, 1e-6, abs(q2) * 0.1)
    if q1 <= mine <= q3:
        s = 10.0
    else:
        d = (q1 - mine) / iqr if mine < q1 else (mine - q3) / iqr
        s = max(0.0, 10 - 5 * d)
    return round(s, 1), {"q1": round(q1, 2), "median": round(q2, 2), "q3": round(q3, 2)}


def _sev_penalty(findings, modules, per_minutes, dur):
    w = {"high": 3.0, "medium": 1.0, "low": 0.25}
    pts = sum(w.get(f.get("severity"), 0) * (0.5 if f.get("confidence") == "low" else 1) for f in findings if f.get("module") in modules)
    return pts / max(dur / 60 / per_minutes, 1)


def compute(report, project, docs, gemini=None):
    t0 = time.time()
    rows = competitor_rows(docs)
    dur = (report.get("info") or {}).get("duration") or 0
    mine_c = (report.get("compare") or {}).get("mine") or {}
    title = project.get("title") or ""
    mine = {**title_features(title), "durationMin": dur / 60, "hookWords": mine_c.get("hookWords"),
            "firstWordAt": mine_c.get("firstWordAt"), "wpm": mine_c.get("wpm"), "titleEcho": mine_c.get("titleEcho")}
    out = {"generatedAt": time.time(), "competitorVideos": len(rows), "channels": len({r["channel"] for r in rows}),
           "note": "Estimated assessment scores from your competitor data and this video's report — not CTR predictions, "
                   "probabilities of going viral or guarantees. Thumbnail, upload timing and the algorithm are not included."}
    if len(rows) < 20:
        out["notAssessed"] = (f"Only {len(rows)} usable competitor videos (need 20+ long-form videos at least 14 days old). "
                              "Select more reference channels on the Inputs page, or scrape more videos.")
    # top performers
    top = [r for r in rows if r["outlier"] >= 1.5]
    if len(top) < max(8, len(rows) // 6):
        cut = _q([r["outlier"] for r in rows], 0.75) if rows else 0
        top = [r for r in rows if r["outlier"] >= cut]
    # similarity of this title to top titles (vs typical)
    top_kw = [_kw(r["title"]) for r in top]
    my_kw = _kw(title)

    def sim(kw, pool):
        sc = sorted((len(kw & p) / len(kw | p) if kw | p else 0) for p in pool)
        return sum(sc[-5:]) / min(5, len(sc)) if sc else 0
    for r in rows:
        r["titleSimilarity"] = sim(_kw(r["title"]), [p for p in top_kw if p is not _kw(r["title"])])
    mine["titleSimilarity"] = sim(my_kw, top_kw)
    # which features go with higher outlier scores in this niche
    corr = {k: _spearman([r.get(k) for r in rows], [r["outlier"] for r in rows]) for k in FEATURES}
    features = []
    for k, (label, unit, dim) in FEATURES.items():
        binary = unit == "yes/no"
        s, info = _feature_score(mine.get(k), [r.get(k) for r in top], binary)
        features.append({"key": k, "label": label, "unit": unit, "dimension": dim, "mine": None if mine.get(k) is None else round(mine[k], 2),
                         "score": s, "top": info, "correlation": corr.get(k)})
    # dimensions
    stats = report.get("stats", {})
    fnd = report.get("findings", [])
    dims = {}
    for key, label, _w in DIMS:
        fs = [f for f in features if f["dimension"] == key and f["score"] is not None]
        if fs:
            wts = [0.3 + abs(f["correlation"] or 0) for f in fs]
            sc = sum(f["score"] * w for f, w in zip(fs, wts)) / sum(wts)
            dims[key] = {"label": label, "score": round(sc, 1), "basis": "compared with top-performing competitor videos", "parts": [f["key"] for f in fs]}
    if "script" in dims and stats.get("script", {}).get("scriptCoverage") is not None:
        cov = stats["script"]["scriptCoverage"]
        dims["script"]["score"] = round(0.8 * dims["script"]["score"] + 0.2 * 10 * min(1, cov / 0.95), 1)
    v = stats.get("visual") or {}
    if v:
        pen = _sev_penalty(fnd, ("visuals", "ai", "text"), 10, dur) + 20 * max(0, (v.get("repeatedShare") or 0) - 0.05)
        dims["visuals"] = {"label": "Visuals & pacing", "score": round(max(0, 10 - pen), 1),
                           "basis": "measured on this video (issues per 10 min, repeated images); competitor visuals need reference videos",
                           "avgImageSeconds": v.get("avgImageSeconds"), "repeatedShare": v.get("repeatedShare")}
    a, sp = stats.get("audio") or {}, stats.get("speech") or {}
    if a or sp:
        pen = _sev_penalty(fnd, ("audio", "voice"), 10, dur)
        lufs = a.get("integratedLUFS")
        if lufs is not None:
            pen += max(0, abs(lufs + 14) - 3) * 0.3
        pitch = (sp.get("pitch") or {}).get("pitchSpreadSemitones")
        if pitch is not None and pitch < 2:
            pen += (2 - pitch) * 1.5
        dims["voice"] = {"label": "Voiceover & audio", "score": round(max(0, 10 - pen), 1),
                         "basis": "measured on this video (loudness, delivery, audio issues)"}
    prod = [f for f in fnd if f.get("category") == "production"]
    if v:
        pen = _sev_penalty(prod, {f.get("module") for f in prod}, 10, dur) * 0.6
        dims["production"] = {"label": "Production quality", "score": round(max(0, 10 - pen), 1),
                              "basis": "severity-weighted production issues per 10 minutes"}
    for key, label, _w in DIMS:
        dims.setdefault(key, {"label": label, "score": None, "basis": "not enough data"})
    dims["thumbnail"] = {"label": "Thumbnail", "score": None, "basis": "Not assessed yet — the Thumbnail Analyzer (next page) will score it"}
    have = [(dims[k]["score"], w) for k, _l, w in DIMS if dims[k]["score"] is not None]
    overall = round(sum(s * w for s, w in have) / sum(w for _s, w in have), 1) if have else None
    pol = report.get("policy") or {}
    worst = [r for r in pol.get("rows", []) + pol.get("adRows", []) + pol.get("copyrightRows", []) if r["status"] in ("Potential Violation", "YouTube-Confirmed Violation")]
    out["policyGate"] = [f"{r['group']}: {r['status']}" for r in worst]
    out["overall"] = overall
    out["dimensions"] = dims
    out["features"] = features
    # what works in this niche (strongest correlations)
    out["nicheSignals"] = sorted([{"label": f["label"], "correlation": f["correlation"], "top": f["top"], "unit": f["unit"]}
                                  for f in features if f["correlation"] is not None and abs(f["correlation"]) >= 0.12],
                                 key=lambda x: -abs(x["correlation"]))
    # similar-video estimate (k nearest competitor videos on the shared features)
    keys = [k for k in ("titleChars", "titleNumber", "titleMoney", "titleTwist", "titleCuriosity", "titleSimilarity", "durationMin",
                        "hookWords", "firstWordAt", "wpm", "titleEcho") if mine.get(k) is not None]
    est = None
    if len(rows) >= 20 and keys:
        sd = {k: (st.pstdev([r[k] for r in rows if r.get(k) is not None]) or 1) for k in keys}
        wt = {k: 0.3 + abs(corr.get(k) or 0) for k in keys}

        def dist(r):
            ks = [k for k in keys if r.get(k) is not None]
            if len(ks) < max(3, len(keys) // 2):
                return None
            return math.sqrt(sum(wt[k] * ((r[k] - mine[k]) / sd[k]) ** 2 for k in ks) / sum(wt[k] for k in ks))
        scored = sorted([(d, r) for r in rows if (d := dist(r)) is not None], key=lambda x: x[0])
        kn = max(10, min(30, len(scored) // 8))
        near = [r for _d, r in scored[:kn]]
        if near:
            outs = [r["outlier"] for r in near]
            est = {"neighbours": len(near), "medianOutlier": round(st.median(outs), 2), "q1": round(_q(outs, 0.25), 2), "q3": round(_q(outs, 0.75), 2),
                   "beatsTypical": round(sum(1 for o in outs if o >= 1) / len(outs), 2),
                   "strongOutlier": round(sum(1 for o in outs if o >= 2) / len(outs), 2),
                   "baseBeatsTypical": round(sum(1 for r in rows if r["outlier"] >= 1) / len(rows), 2),
                   "baseStrongOutlier": round(sum(1 for r in rows if r["outlier"] >= 2) / len(rows), 2),
                   "examples": [{k: r.get(k) for k in ("channel", "title", "views", "outlier", "videoId")} for r in near[:6]]}
            spread = (est["q3"] - est["q1"]) / max(est["medianOutlier"], 0.1)
            est["confidence"] = "low" if len(rows) < 60 or spread > 1.5 else "medium" if spread > 0.8 else "medium-high"
    out["estimate"] = est
    out["topExamples"] = [{k: r.get(k) for k in ("channel", "title", "views", "outlier", "durationMin", "hookWords", "wpm", "titleChars", "videoId")}
                          for r in sorted(rows, key=lambda r: -r["outlier"])[:6]]
    # recommendations from the biggest gaps
    recs = []
    for f in sorted([f for f in features if f["score"] is not None and f["score"] < 7], key=lambda f: (f["score"], -abs(f["correlation"] or 0))):
        tp = f["top"] or {}
        if f["unit"] == "yes/no":
            share = tp.get("topShare", 0)
            have = (f["mine"] or 0) >= 0.5
            recs.append(f"{f['label']}: {round(share * 100)}% of top-performing videos {'use' if share >= 0.5 else 'avoid'} it — yours {'does' if have else 'does not'}.")
        else:
            recs.append(f"{f['label']}: top performers sit around {tp.get('q1')}–{tp.get('q3')} {f['unit']} (median {tp.get('median')}); yours is {f['mine']}.")
    if dims["visuals"]["score"] is not None and dims["visuals"]["score"] < 7:
        recs.append("Visuals: fix the repeated images and visual issues listed in the report before upload.")
    if dims["voice"]["score"] is not None and dims["voice"]["score"] < 7:
        recs.append("Voiceover/audio: see the Audio & voice tab (loudness, flat delivery, breaks).")
    if out["policyGate"]:
        recs.insert(0, "Resolve the policy concerns first — a good package score doesn't outweigh them: " + "; ".join(out["policyGate"]))
    out["recommendations"] = recs[:12]
    if gemini and isinstance((gemini.get("summary") or {}).get("ratings"), dict):
        out["geminiRatings"] = gemini["summary"]["ratings"]
    out["seconds"] = round(time.time() - t0, 2)
    return out
