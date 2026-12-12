"""SEO Analyzer (Phase 3).

Reverse-engineers the reference channels' SEO (titles, keywords, descriptions, tags, hashtags, thumbnail text,
chapters, topics, questions, performance & dates) — per channel and across channels — then builds an SEO package
for THIS video: keywords grouped by intent with evidence, ranked titles, description, verified chapters, tags,
hashtags, thumbnail text, filenames, consistency checks, remaining issues and an upload checklist.

Rules from the brief, enforced in code:
  • no invented search volumes, competition scores or trend claims — "Not Available" instead;
  • competitor-frequent terms are kept apart from independently verified search suggestions;
  • performance is context: a keyword is never said to have *caused* views;
  • competitor wording is never copied (titles too close to a competitor's are rejected);
  • no keyword that the video doesn't actually cover is recommended for title, description, tags or hashtags."""
from __future__ import annotations

import json
import re
import statistics as st
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone

from . import ai, benchmark, desc_an, policy, textkit as tk, thumbs_an
from .benchmark import CURIOSITY, TWIST, _feature_score, _q, _spearman, title_features

DISCLAIMER = ("Estimated assessment of clarity, relevance and fit with what your niche does — not a ranking guarantee, not search volume, "
              "not a prediction of views. Competitor performance is context: it doesn't prove a keyword or title caused the views.")
FILLER_T = {"very", "really", "just", "actually", "basically", "literally", "totally", "simply", "amazing", "incredible", "insane", "epic"}
QWORDS = re.compile(r"^(why|how|what|who|when|where|which|can|could|should|would|is|are|did|does|do|was|were)\b", re.I)


def _date(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _ngrams_title(t):
    toks = tk.content_words(t)
    return set(toks) | set(tk.ngrams(toks, 2)) | set(tk.ngrams(toks, 3))


# ================================================================ competitor research
def channel_profile(doc, rows_by_vid):
    ch = (doc.get("channel") or {}).get("title") or doc.get("key") or "?"
    vids = [v for v in doc.get("videos", []) if not v.get("isShort") and v.get("title")]
    out = {"channel": ch, "key": doc.get("key"), "videos": len(vids), "collected": doc.get("scrapedAt"),
           "subscribers": (doc.get("channel") or {}).get("subscriberCount")}
    if not vids:
        return out
    views = [v["viewCount"] for v in vids if v.get("viewCount") is not None]
    dates = sorted(d for d in (_date(v.get("publishedAt")) for v in vids) if d)
    out["medianViews"] = int(st.median(views)) if views else None
    if len(dates) >= 2:
        span_m = max(1, (dates[-1] - dates[0]).days / 30.4)
        out["uploadsPerMonth"] = round(len(dates) / span_m, 1)
        out["dateRange"] = [dates[0].date().isoformat(), dates[-1].date().isoformat()]
    titles = [v["title"] for v in vids]
    tf = [title_features(t) for t in titles]
    out["titles"] = {"medianChars": int(st.median(f["titleChars"] for f in tf)), "medianWords": int(st.median(f["titleWords"] for f in tf)),
                     "twist": round(sum(f["titleTwist"] for f in tf) / len(tf), 2), "number": round(sum(f["titleNumber"] for f in tf) / len(tf), 2),
                     "money": round(sum(f["titleMoney"] for f in tf) / len(tf), 2),
                     "question": round(sum(1 for t in titles if "?" in t or QWORDS.match(t)) / len(titles), 2),
                     "colon": round(sum(1 for t in titles if re.search(r"[:|]", t)) / len(titles), 2),
                     "caps": round(sum(1 for t in titles if re.search(r"\b[A-Z]{3,}\b", t)) / len(titles), 2),
                     "structures": structures(titles)}
    c = Counter()
    for t in titles:
        c.update(_ngrams_title(t))
    out["titleTerms"] = [{"term": k, "videos": n} for k, n in c.most_common(40) if n >= 2][:20]
    tagged = [v for v in vids if v.get("tags")]
    out["tagsCoverage"] = round(len(tagged) / len(vids), 2)
    tc = Counter(tg.lower().strip() for v in tagged for tg in v["tags"])
    out["topTags"] = [{"tag": k, "videos": n} for k, n in tc.most_common(15)]
    hc = Counter(h.lower().lstrip("#") for v in vids for h in (v.get("hashtags") or desc_an.HASHTAG.findall(v.get("description") or "")))
    out["topHashtags"] = [{"tag": k, "videos": n} for k, n in hc.most_common(10)]
    descs = [v.get("description") or "" for v in vids if v.get("description") is not None]
    bp = desc_an.boilerplate(descs)
    df = [desc_an.desc_features(d, v["title"], bp) for d, v in zip(descs, [v for v in vids if v.get("description") is not None])]
    if df:
        out["descriptions"] = {"withChapters": round(sum(f["hasChapters"] for f in df) / len(df), 2), "withSources": round(sum(f["hasSources"] for f in df) / len(df), 2),
                               "withCTA": round(sum(f["hasCTA"] for f in df) / len(df), 2), "medianWords": int(st.median(f["contentWords"] for f in df)),
                               "openings": [f["first"][:160] for f in df[:3] if f["first"]], "standardLines": len(bp)}
    tt = [(v.get("thumbnailText") or "").strip() for v in vids]
    with_t = [(t, v["title"]) for t, v in zip(tt, vids) if t]
    out["thumbnailText"] = {"coverage": round(len(with_t) / len(vids), 2),
                            "repeatsTitle": round(st.median([len({tk.stem(w) for w in tk.content_words(t)} & {tk.stem(w) for w in tk.content_words(ti)}) /
                                                             max(1, len(tk.content_words(t))) for t, ti in with_t]), 2) if with_t else None,
                            "examples": [t for t, _ in with_t[:4]]}
    chh = Counter()
    for v in vids:
        for c_ in (v.get("chapters") or []):
            chh.update(tk.content_words(c_.get("title") if isinstance(c_, dict) else str(c_)))
        for c_ in desc_an.parse_chapters(v.get("description") or ""):
            chh.update(tk.content_words(c_["title"]))
    out["chapterWords"] = [{"term": k, "count": n} for k, n in chh.most_common(10)]
    rs = [rows_by_vid[v["videoId"]] for v in vids if v.get("videoId") in rows_by_vid]
    if rs:
        top = sorted(rs, key=lambda r: -r["outlier"])[:5]
        out["topVideos"] = [{"title": r["title"], "views": r["views"], "outlier": round(r["outlier"], 2), "videoId": r["videoId"]} for r in top]
    return out


def structures(titles):
    """Title shapes, written as patterns (no competitor wording): e.g. '<subject> <did> <object> — Then <twist>'."""
    shapes = Counter()
    for t in titles:
        s = []
        if re.search(r"\.\.\.|…", t):
            s.append("… (suspense)")
        if re.search(r"\s[—–-]\s|:\s", t):
            s.append("two-part (— or :)")
        if re.search(r"\b(then|until|but|after)\b", t, re.I):
            s.append("twist word (then/until/but/after)")
        if "?" in t or QWORDS.match(t):
            s.append("question")
        if re.search(r"\d", t):
            s.append("number")
        if re.search(r"\b(I|My|We|Our)\b", t):
            s.append("first person")
        if re.search(r"\b(they|everyone|nobody|people)\b.*\b(laughed|mocked|said|called|thought)\b", t, re.I):
            s.append("others doubted → result")
        shapes[" + ".join(s) or "plain statement"] += 1
    n = max(1, len(titles))
    return [{"shape": k, "share": round(v / n, 2)} for k, v in shapes.most_common(6)]


def questions(docs, limit=12):
    """Questions the niche keeps asking — question-shaped titles and '?' sentences in competitor narration."""
    c = Counter()
    ex = {}
    for d in docs:
        for v in d.get("videos", []):
            t = v.get("title") or ""
            if "?" in t or QWORDS.match(t):
                k = re.sub(r"\s+", " ", t.strip().lower())
                c[k] += 1
                ex.setdefault(k, t)
            tr = v.get("transcript") or {}
            text = " ".join(s.get("text", "") for s in (tr.get("segments") or [])) if isinstance(tr, dict) else ""
            for q in re.findall(r"([A-Z][^.?!]{10,90}\?)", text):
                if QWORDS.match(q):
                    k = " ".join(tk.content_words(q)[:5])
                    if len(k.split()) >= 2:
                        c[k] += 1
                        ex.setdefault(k, q.strip())
    return [{"question": ex[k], "count": n} for k, n in c.most_common(limit) if n >= 1]


def across(rows, docs):
    """All channels together: title structures and terms for top performers vs the rest."""
    if not rows:
        return None
    outs = [r["outlier"] for r in rows]
    thr = 1.5 if sum(o >= 1.5 for o in outs) >= max(5, len(rows) * 0.1) else _q(outs, 0.75)
    top = [r for r in rows if r["outlier"] >= thr]
    rest = [r for r in rows if r["outlier"] < thr]
    feats = {}
    for k in ("titleChars", "titleWords", "titleNumber", "titleMoney", "titleTwist", "titleCuriosity"):
        label, unit, _ = benchmark.FEATURES[k]
        tv = [r[k] for r in top]
        rv = [r[k] for r in rest]
        e = {"label": label, "unit": unit, "rho": _spearman([r[k] for r in rows], outs), "topValues": tv, "binary": unit == "yes/no"}
        if e["binary"]:
            e.update({"topShare": round(sum(x >= 0.5 for x in tv) / max(1, len(tv)), 2), "restShare": round(sum(x >= 0.5 for x in rv) / max(1, len(rv)), 2)})
        else:
            e.update({"topMedian": round(st.median(tv), 1) if tv else None, "restMedian": round(st.median(rv), 1) if rv else None,
                      "topQ1": _q(tv, 0.25), "topQ3": _q(tv, 0.75)})
        feats[k] = e
    # terms: share of top vs rest titles containing each term
    ct, cr = Counter(), Counter()
    for r in top:
        ct.update(_ngrams_title(r["title"]))
    for r in rest:
        cr.update(_ngrams_title(r["title"]))
    terms = []
    for k, n in ct.most_common(80):
        if n < 2:
            continue
        ts_, rs_ = n / max(1, len(top)), cr.get(k, 0) / max(1, len(rest))
        terms.append({"term": k, "topShare": round(ts_, 2), "restShare": round(rs_, 2), "lift": round((ts_ + 0.01) / (rs_ + 0.01), 2)})
    terms.sort(key=lambda x: -x["topShare"])
    return {"threshold": round(thr, 2), "nTop": len(top), "nRest": len(rest), "features": feats, "topTerms": terms[:25],
            "structuresTop": structures([r["title"] for r in top]), "structuresRest": structures([r["title"] for r in rest])}


# ================================================================ keyword research
def _competitor_index(docs, rows_by_vid):
    """term → evidence across competitor titles / tags / descriptions (videos, channels, median outlier, recent share)."""
    ev = defaultdict(lambda: {"title": set(), "tags": set(), "desc": set(), "channels": set(), "outliers": [], "recent": 0, "older": 0})
    now = datetime.now(timezone.utc)
    for d in docs:
        ch = (d.get("channel") or {}).get("title") or d.get("key")
        descs = [v.get("description") or "" for v in d.get("videos", [])]
        bp = desc_an.boilerplate(descs)
        for v in d.get("videos", []):
            vid = v.get("videoId")
            if not vid or v.get("isShort"):
                continue
            tterms = _ngrams_title(v.get("title") or "")
            tagterms = set()
            for tg in v.get("tags") or []:
                toks = tk.content_words(tg)
                tagterms |= set(toks) | set(tk.ngrams(toks, 2)) | set(tk.ngrams(toks, 3))
            dterms = set(tk.keyword_counts(desc_an.content_only(v.get("description") or "", bp)))
            dt = _date(v.get("publishedAt"))
            recent = dt is not None and (now - dt).days <= 120
            for term in tterms | tagterms | dterms:
                e = ev[term]
                if term in tterms:
                    e["title"].add(vid)
                    if vid in rows_by_vid:
                        e["outliers"].append(rows_by_vid[vid]["outlier"])
                    if dt is not None:
                        e["recent" if recent else "older"] += 1
                if term in tagterms:
                    e["tags"].add(vid)
                if term in dterms:
                    e["desc"].add(vid)
                e["channels"].add(ch)
    n_recent = sum(1 for d in docs for v in d.get("videos", []) if (lambda x: x is not None and (now - x).days <= 120)(_date(v.get("publishedAt"))))
    n_older = sum(1 for d in docs for v in d.get("videos", []) if (lambda x: x is not None and (now - x).days > 120)(_date(v.get("publishedAt"))))
    return ev, n_recent, n_older


def suggest_check(term, timeout=4):
    """YouTube search autocomplete (public, no key). Returns list of suggestions or None if unreachable."""
    url = "https://suggestqueries-clients6.youtube.com/complete/search?client=youtube&ds=yt&hl=en&q=" + urllib.parse.quote(term)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as r:
            raw = r.read().decode("utf-8", "ignore")
        m = re.search(r"\((\[.*\])\)\s*$", raw, re.S)
        data = json.loads(m.group(1) if m else raw)
        return [x[0] if isinstance(x, list) else str(x) for x in (data[1] if len(data) > 1 else [])]
    except Exception:
        return None


def keywords(project, report, docs, rows, online=False, progress=lambda f, s: None):
    title = project.get("title") or ""
    script = project.get("script") or ""
    segs = (report or {}).get("transcript") or []
    narration = " ".join(s.get("text", "") for s in segs)
    source = narration or script
    idx = tk.seg_index(segs)
    rows_by_vid = {r["videoId"]: r for r in rows}
    ev, n_recent, n_older = _competitor_index(docs, rows_by_vid)
    corpus = [tk.keyword_counts((v.get("title") or "") + ". " + (v.get("description") or "")) for d in docs for v in d.get("videos", [])]
    idf_map, n_docs = tk.idf(corpus) if corpus else ({}, 0)
    mine = tk.keyword_counts(source + "\n" + title)
    title_stems = {tk.stem(w) for w in tk.content_words(title)}
    cands = {k["term"]: k for k in tk.keywords(source, idf_map, n_docs, top=40, boost=tk.content_words(title))} if source.strip() else {}
    for g in tk.keyword_counts(title):                    # the title's own words and phrases are always candidates
        if len(g.split()) <= 3:
            cands.setdefault(g, {"term": g, "count": mine.get(g, 0), "score": 1.0})
    # competitor-frequent terms that my video actually covers
    comp_freq = sorted(((t, len(e["title"]) + len(e["tags"])) for t, e in ev.items()), key=lambda x: -x[1])[:150]
    for t, n in comp_freq:
        if n >= 3 and mine.get(t, 0) >= 1 and t not in cands:
            cands[t] = {"term": t, "count": mine.get(t, 0), "score": 0.5}
    out = []
    common = tk.common_words()
    anchor = title_stems | {tk.stem(k["term"]) for k in list(cands.values())[:12] if len(k["term"].split()) == 1 and k["term"] not in common}
    for term, k in cands.items():
        words = term.split()
        cnt = mine.get(term, 0)
        if len(words) == 1 and (term in common or term in tk.STOP or term[0].isdigit()):
            continue                                   # 'one', 'old', 'night': too generic to be a keyword on their own
        if len(words) >= 3 and not ({tk.stem(w) for w in words} & anchor):
            continue                                   # long phrase with none of the video's main words ('end of summer')
        in_title = all(tk.stem(w) in title_stems for w in words)
        if cnt == 0 and not in_title:
            continue
        e = ev.get(term)
        very = tk.common_words(1000)
        if len(words) == 2 and not (e and (len(e["title"]) + len(e["tags"])) >= 2) and (
                any(w in very for w in words) or (any(w in common for w in words) and cnt < 3)):
            continue                                   # 'orchard paid', 'one night': a common word makes it a fragment, not a search term
        times = tk.find_term(idx, term)[:3] if idx else []
        rec = {"term": term, "words": len(words), "inVideo": cnt, "firstSaid": times[0] if times else None, "saidAt": times, "inTitle": in_title,
               "competitor": {"titleVideos": len(e["title"]) if e else 0, "tagVideos": len(e["tags"]) if e else 0, "descVideos": len(e["desc"]) if e else 0,
                              "channels": len(e["channels"]) if e else 0,
                              "medianOutlier": round(st.median(e["outliers"]), 2) if e and len(e["outliers"]) >= 3 else None},
               "rising": None, "suggest": None, "volume": "Not Available", "competition": "Not Available"}
        if e and (e["recent"] + e["older"]) >= 4 and n_recent >= 10 and n_older >= 10:
            r_share, o_share = e["recent"] / n_recent, e["older"] / n_older
            if r_share >= 2 * o_share and e["recent"] >= 3:
                rec["rising"] = f"in {e['recent']} competitor titles from the last 4 months vs {e['older']} before (share ×{r_share / max(o_share, 1e-6):.1f})"
        rel = min(1.0, cnt / max(3.0, len(source.split()) / 600)) * 0.6 + (0.4 if in_title else 0)
        comp = min(1.0, (rec["competitor"]["titleVideos"] + 0.5 * rec["competitor"]["tagVideos"]) / 15)
        rec["relevance"] = round(rel, 2)
        rec["score"] = round(k.get("score", 1) * (0.5 + rel) * (0.6 + comp) * (1.2 if len(words) > 1 else 1.0), 2)
        out.append(rec)
    out.sort(key=lambda r: -r["score"])
    out = _dedupe(out)[:30]
    if online and out:
        progress(0.45, "Checking YouTube search suggestions")
        reachable = None
        for r in out[:15]:
            s = suggest_check(r["term"])
            if s is None:
                reachable = False if reachable is None else reachable
                break
            reachable = True
            r["suggest"] = {"appears": any(r["term"] in x.lower() for x in s), "suggestions": s[:6], "checked": time.strftime("%Y-%m-%d")}
        if reachable is False:
            for r in out:
                r["suggest"] = {"error": "YouTube suggestions could not be reached (offline?)"}
    classify(out, project, report)
    return out, {"recentVideos": n_recent, "olderVideos": n_older}


def _dedupe(rows):
    keep, seen = [], set()
    for r in rows:
        key = tuple(tk.stem(w) for w in r["term"].split())
        if key in seen:
            continue                       # "apricot orchards" when "apricot orchard" is already in
        seen.add(key)
        if r["words"] == 1 and any(r["term"] in k["term"].split() and k["inVideo"] >= r["inVideo"] * 0.8 for k in keep if k["words"] > 1):
            continue                       # "frost" when "killing frost" already covers it as often
        keep.append(r)
    return keep


def classify(rows, project, report):
    """Role (primary / secondary / long-tail / related) and search intent (high / medium / low), each with its reason.
    Intent = how specific the viewer's need is and how exactly this video answers it — not popularity."""
    if not rows:
        return
    body = " ".join(s.get("text", "") for s in ((report or {}).get("transcript") or [])) or \
        "\n".join(l for l in (project.get("script") or "").split("\n") if not l.lstrip().startswith("#"))
    names = {tk.stem(w) for w in tk.proper_nouns(body)}
    common = tk.common_words()
    multi = [r for r in rows if r["words"] >= 2 and (r["inTitle"] or r["inVideo"] >= 2)]
    primary = max(multi or rows, key=lambda r: (r["inTitle"] and r["inVideo"] >= 2, r["score"]))
    n_sec = 0
    for r in rows:
        name = r["words"] >= 2 and r["term"] in tk.name_runs(body)
        if r is primary:
            r["role"] = "primary"
        elif r["words"] >= 3 and not name:
            r["role"] = "long-tail"
        elif (not name and n_sec < 6 and r["inVideo"] >= 3 and (r["words"] == 2 or r["competitor"]["titleVideos"] + r["competitor"]["tagVideos"] >= 3)
              and not any(w in common for w in r["term"].split()[:1] if r["words"] == 1)):
            r["role"] = "secondary"
            n_sec += 1
        else:
            r["role"] = "related"
        has_name = any(tk.stem(w) in names for w in r["term"].split())
        if r["words"] >= 3 or (r["words"] >= 2 and has_name):
            r["intent"], r["intentWhy"] = "high", "Specific phrase — someone searching it wants exactly what this video covers" + (" (names a person/place in your video)" if has_name else "") + "."
        elif r["words"] == 2:
            r["intent"], r["intentWhy"] = "medium", "Topic-level phrase — the viewer is interested in this subject; your video is one good answer."
        else:
            r["intent"], r["intentWhy"] = "low", "Single broad word — many different needs search it; useful as a supporting term, not a target."
        place = []
        if r["role"] == "primary":
            place = ["title (first half)", "first sentence of the description", "tags", "a chapter heading if it describes that section"]
        elif r["role"] == "secondary":
            place = ["description summary", "tags"] + (["title, if it fits naturally"] if not r["inTitle"] else [])
        elif r["role"] == "long-tail":
            place = ["a natural sentence in the description", "tags"]
        else:
            place = ["tags (only if it describes the video)"]
        r["placement"] = place
        ev_ = []
        ev_.append(f"said {r['inVideo']}× in the video" + (f", first at {tk.ts(r['firstSaid'])}" if r["firstSaid"] is not None else "") if r["inVideo"] else "in your title")
        c = r["competitor"]
        if c["titleVideos"] or c["tagVideos"]:
            ev_.append(f"in {c['titleVideos']} competitor titles, {c['tagVideos']} competitors' tags, {c['descVideos']} descriptions ({c['channels']} channels)")
        else:
            ev_.append("not used by the reference channels")
        if r.get("rising"):
            ev_.append("rising " + r["rising"] + " (competitor uploads, not search data)")
        sg = r.get("suggest") or {}
        if sg.get("appears"):
            ev_.append(f"appears in YouTube search suggestions (checked {sg['checked']})")
        r["evidence"] = ev_
        unc = ["search volume and competition: Not Available (no free source)"]
        if not c["titleVideos"] and not c["tagVideos"]:
            unc.append("no competitor evidence — relevance rests on your video alone")
        if c["medianOutlier"] is None and c["titleVideos"]:
            unc.append("too few competitor videos with it to judge performance")
        r["uncertainty"] = unc


# ================================================================ titles
TITLE_PROMPT = """Video title now: "{title}"
What the video is about (narration excerpt): "{text}"
Primary keyword: "{kw}". Secondary keywords: {sec}.
Title shapes that top videos in this niche use (patterns only — do not copy any competitor title): {shapes}
Thumbnail text: "{thumb}"
Write 8 alternative YouTube titles for THIS video: accurate, under 80 characters, with the primary keyword early where it reads
naturally, creating curiosity without exaggeration, working together with the thumbnail text (don't repeat it word for word).
Only state facts from the excerpt. Reply with JSON only: {{"titles": [{{"title": "...", "why": "..."}}]}}"""


def score_title(t, ctx):
    """Estimated assessment 0–10 with parts and notes. ctx: primary, secondary, segs/idx, script, said_nums, niche (across), thumb, comp_titles."""
    notes, parts = [], {}
    t = t.strip()
    low = t.lower()
    prim = (ctx.get("primary") or "").lower()
    # keyword placement
    if prim:
        pw = prim.split()
        stems_t = [tk.stem(w) for w in tk.words(t)]
        ps = [tk.stem(w) for w in pw]
        pos = next((i for i in range(len(stems_t) - len(ps) + 1) if stems_t[i:i + len(ps)] == ps), None)
        if pos is None and all(s in stems_t for s in ps):
            pos = min(stems_t.index(s) for s in ps)
        if pos is None:
            parts["keyword"] = 3.0
            notes.append(f"primary keyword “{prim}” missing")
        else:
            frac = pos / max(1, len(stems_t))
            parts["keyword"] = 10.0 if frac <= 0.5 else 7.0
            notes.append(f"primary keyword {'early' if frac <= 0.5 else 'late'} in the title")
    sec_hits = [s for s in ctx.get("secondary", []) if all(tk.stem(w) in {tk.stem(x) for x in tk.words(t)} for w in s.split())]
    if sec_hits:
        notes.append("also has " + ", ".join(sec_hits[:2]))
    # alignment with the video
    unsupported = [raw for v, m, p, raw in tk.numbers(t) if not tk.number_supported(v, ctx.get("said_nums", set()))]
    cw = [w for w in tk.content_words(t) if not re.match(r"[\d$]", w)]
    vstems = ctx.get("video_stems", set())
    found = [w for w in cw if tk.stem(w) in vstems]
    al = 10.0 * (len(found) / len(cw)) if cw and vstems else (7.0 if not vstems else 5.0)
    if unsupported:
        al = min(al, 2.0)
        notes.append("number not stated in the video: " + ", ".join(unsupported))
    parts["alignment"] = round(al, 1)
    # clarity / length
    chars = len(t)
    filler = [w for w in tk.words(t) if w.lower() in FILLER_T]
    cl = 10.0
    if chars > 70:
        cl -= min(4, (chars - 70) / 6)
        notes.append(f"{chars} characters — the end may be cut off in search and suggestions")
    if chars < 25:
        cl -= 2
        notes.append("very short — may not say enough")
    if filler:
        cl -= 1.5
        notes.append("filler/hype words: " + ", ".join(filler))
    if re.search(r"[!?]{2,}|[A-Z]{4,}\s+[A-Z]{4,}\s+[A-Z]{4,}", t):
        cl -= 1.5
        notes.append("shouting (repeated !!/ALL CAPS)")
    parts["clarity"] = round(max(0, cl), 1)
    # niche fit
    niche = ctx.get("niche")
    if niche:
        f = title_features(t)
        sc = []
        for k, e in niche["features"].items():
            s, _ = _feature_score(f[k], e["topValues"], e["binary"])
            if s is not None:
                sc.append((s, 1 + 2 * min(abs(e.get("rho") or 0), 0.4)))
        parts["niche"] = round(sum(a * b for a, b in sc) / sum(b for _, b in sc), 1) if sc else None
    # thumbnail complement
    th = ctx.get("thumb") or ""
    if th:
        a, b = {tk.stem(w) for w in tk.content_words(th)}, {tk.stem(w) for w in tk.content_words(t)}
        ov = len(a & b) / len(a) if len(a) >= 2 else 0
        parts["thumbnail"] = 10.0 if ov <= 0.5 else 10 - 8 * (ov - 0.5) / 0.5
        if ov > 0.7:
            notes.append("repeats the thumbnail text")
    # copying
    close = None
    tset = {tk.stem(w) for w in tk.content_words(t)}
    for ct in ctx.get("comp_titles", []):
        if tk.jaccard(tset, {tk.stem(w) for w in tk.content_words(ct)}) >= 0.7 and len(tset) >= 3:
            close = ct
            break
    sens = thumbs_an.SENSATIONAL.findall(tk.benign(t))
    W = {"keyword": 0.25, "alignment": 0.25, "clarity": 0.15, "niche": 0.2, "thumbnail": 0.15}
    have = [(parts[k], W[k]) for k in W if parts.get(k) is not None]
    overall = round(sum(a * b for a, b in have) / sum(b for _, b in have), 1) if have else None
    curious = bool(CURIOSITY.search(t) or TWIST.search(t))
    strengths = []
    if parts.get("keyword", 0) >= 10:
        strengths.append("main keyword up front")
    if parts.get("alignment", 0) >= 8 and not unsupported:
        strengths.append("everything it says is in the video")
    if curious:
        strengths.append("creates curiosity")
    if parts.get("niche") and parts["niche"] >= 8:
        strengths.append("shape matches what top performers in your niche use")
    if parts.get("thumbnail", 0) >= 9 and th:
        strengths.append("complements the thumbnail")
    ok = not unsupported and not close and overall is not None
    if close:
        notes.append(f"too close to a competitor's title (“{close}”) — rejected")
    if sens:
        notes.append("sensational wording — make sure the video delivers it")
    return {"title": t, "score": overall, "parts": parts, "notes": notes, "strengths": strengths, "ok": ok, "chars": chars,
            "unsupported": unsupported, "copyOf": close}


def title_candidates(title, kw_rows, segs, script, comp_texts, niche):
    """Rule-based variants of YOUR title — reordered, tightened, keyword-led. Creative options come from local AI / Gemini."""
    out = [("Your current title", title)]
    prim = next((r["term"] for r in kw_rows if r.get("role") == "primary"), None)
    t = title.strip()
    # tightened: drop filler words
    tight = " ".join(w for w in t.split() if w.lower().strip(",.!") not in FILLER_T)
    if tight != t:
        out.append(("Your title without filler words", tight))
    parts = re.split(r"\s+[—–-]\s+|:\s+", t, maxsplit=1)
    if len(parts) == 2:
        a, b = parts
        out.append(("Your title, halves swapped", f"{b.strip().rstrip('.')} — {a.strip()}"))
        if len(t) > 70:
            out.append(("Your title, first half only", a.strip()))
    if prim and prim not in t.lower():
        out.append(("Keyword-led version of your title", f"{tk.title_case(prim)}: {t}"))
    elif prim and t.lower().find(prim) > len(t) / 2:
        rest = re.sub(re.escape(prim), "", t, flags=re.I).strip(" :—-,")
        out.append(("Keyword moved to the front", f"{tk.title_case(prim)}: {rest}"))
    # twist shape built from the video's own phrases, when twist titles go with views in this niche
    tw = (niche or {}).get("features", {}).get("titleTwist")
    if tw and (tw.get("rho") or 0) > 0.1 and prim:
        ph = thumbs_an.video_phrases(segs, script, title, comp_texts, n=3)
        if ph:
            out.append(("Twist shape (popular in your niche) with a phrase from your video", f"{tk.title_case(prim)} — {tk.title_case(ph[0].lower())}"))
    seen, res = set(), []
    for src, tt in out:
        k = tt.lower()
        if k not in seen:
            seen.add(k)
            res.append((src, tt))
    return res


# ================================================================ tags, hashtags, filenames
def tags_for(kw_rows, project, docs, video_stems, limit_chars=500):
    """Tags from the keywords the video covers (+ competitor tags that also describe it). YouTube says tags play a minimal role."""
    tags, why = [], {}
    order = {"primary": 0, "secondary": 1, "long-tail": 2, "related": 3}
    lt = 0
    for r in sorted(kw_rows, key=lambda r: (order[r["role"]], -r["score"])):
        if r["role"] == "long-tail":
            lt += 1
            if lt > 3:
                continue
        if r["role"] != "primary" and r["inVideo"] < 2:
            continue                       # said once (or only in the title): too thin to tag
        ev_n = r["competitor"]["titleVideos"] + r["competitor"]["tagVideos"]
        if r["role"] == "related" and not (r["intent"] == "high" or ev_n >= 2) or r["intent"] == "low" and r["role"] == "related":
            continue                       # supporting words only when they're names or the niche uses them too
        if re.search(r"[$£€\d]", r["term"]):
            continue
        if any(r["term"] in x and r["role"] == "related" for x in tags):
            continue
        tags.append(r["term"])
        why[r["term"]] = f"{r['role']} keyword" + (" (name in your video)" if r["intent"] == "high" and r["role"] == "related" else "")
        if len(tags) >= 14:
            break
    comp_tags = Counter(tg.lower().strip() for d in docs for v in d.get("videos", []) for tg in (v.get("tags") or []))
    have = {tuple(tk.stem(w) for w in x.split()) for x in tags}
    for tg, n in comp_tags.most_common(60):
        if n < 3 or tg in tags or tuple(tk.stem(w) for w in tg.split()) in have:
            continue
        ws = tk.content_words(tg)
        if ws and all(tk.stem(w) in video_stems for w in ws):
            tags.append(tg)
            why[tg] = f"used by competitors ({n} videos) and your video covers it"
    out, total = [], 0
    for t in tags:
        if total + len(t) + 1 > limit_chars:
            break
        out.append({"tag": t, "why": why[t]})
        total += len(t) + 1
    return out


def check_existing_tags(tags, video_stems, comp_tag_set):
    res = []
    seen = Counter()
    for t in tags or []:
        ws = tk.content_words(t)
        ok = bool(ws) and all(tk.stem(w) in video_stems for w in ws)
        for w in ws:
            seen[tk.stem(w)] += 1
        res.append({"tag": t, "related": ok, "fromCompetitors": t.lower() in comp_tag_set,
                    "note": "" if ok else ("copied from competitors but your video doesn't cover it" if t.lower() in comp_tag_set else "not mentioned in your video")})
    rep = [w for w, n in seen.items() if n >= 4]
    return res, rep


def hashtags_for(kw_rows, video_stems):
    out = []
    for r in kw_rows:
        if r["role"] not in ("primary", "secondary") or r["words"] > 2:
            continue
        h = "".join(w.capitalize() for w in re.findall(r"[A-Za-z0-9]+", r["term"]))
        if h and h.lower() not in [x.lower() for x in out]:
            out.append(h)
        if len(out) >= 3:
            break
    return ["#" + h for h in out]


def slug(text, n=8):
    ws = [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in tk.STOP][:n]
    return "-".join(ws) or "video"


def filenames(primary, title, video_ext, n_thumbs, chosen_letter="a"):
    base = slug(((primary or "") + " " + title).strip(), 7)
    base = "-".join(dict.fromkeys(base.split("-")))
    return {"video": f"{base}{video_ext or '.mp4'}", "thumbnail": f"{base}-thumbnail.jpg",
            "alternatives": [f"{base}-thumbnail-{chr(97 + i)}.jpg" for i in range(max(1, n_thumbs))],
            "note": "Descriptive names keep your files organised; renaming a file alone isn't known to improve search ranking."}


# ================================================================ consistency
def consistency(pkg, kw_rows, video_stems, said_nums, existing_tags_check):
    """Title, description, thumbnail text, chapters and tags must describe the same content."""
    F = []
    parts = {"title": pkg["title"], "description": pkg["description"], "thumbnail": pkg["thumbnailText"] or "",
             "chapters": "\n".join(c["title"] for c in pkg["chapters"]), "tags": ", ".join(t["tag"] for t in pkg["tags"])}
    matrix = []
    for r in [r for r in kw_rows if r["role"] in ("primary", "secondary")][:7]:
        ps = [tk.stem(w) for w in r["term"].split()]
        row = {"term": r["term"], "role": r["role"]}
        for k, txt in parts.items():
            st_ = [tk.stem(w) for w in tk.words(txt)]
            row[k] = all(p in st_ for p in ps)
        matrix.append(row)
    prim = next((m for m in matrix if m["role"] == "primary"), None)
    if prim and not prim["title"]:
        F.append(_f("important", "metadata", "Primary keyword missing from the title", f"“{prim['term']}” is the main topic but isn't in the title.", "Use it early in the title if it reads naturally."))
    if prim and not prim["description"]:
        F.append(_f("important", "metadata", "Primary keyword missing from the description", f"“{prim['term']}” isn't in the description.", "Mention it in the first sentence."))
    missing = [m["term"] for m in matrix if not any(m[k] for k in ("title", "description", "tags"))]
    if missing:
        F.append(_f("important", "metadata", "Important topics missing from the metadata", "Main topics of the video not in title, description or tags: " + ", ".join(missing),
                    "Mention them where they describe the video."))
    nums = {}
    for k, txt in parts.items():
        for v, money, p, raw in tk.numbers(re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", " ", txt)):
            if money:
                nums.setdefault(k, []).append((v, raw))
    allv = {round(v) for vs in nums.values() for v, _ in vs}
    if len(allv) > 1:
        F.append(_f("blocking", "metadata", "Different amounts across title, thumbnail and description",
                    "; ".join(f"{k}: {', '.join(r for _, r in vs)}" for k, vs in nums.items()), "Use one amount — the one the video states."))
    for k, vs in nums.items():
        bad = [raw for v, raw in vs if not tk.number_supported(v, said_nums)]
        if bad and said_nums:
            F.append(_f("blocking", "metadata", f"Amount in the {k} isn't stated in the video", ", ".join(bad), "Remove it or make sure the video says it."))
    for t in existing_tags_check[0]:
        if not t["related"]:
            F.append(_f("important", "metadata", f"Tag doesn't match the video: “{t['tag']}”", t["note"], "Remove it — misleading tags aren't allowed."))
    for w in existing_tags_check[1]:
        F.append(_f("optional", "metadata", f"Tags repeat “{w}” many times", "Many tags with the same word add little.", "Keep the most specific ones."))
    rep = Counter(tk.stem(w) for w in tk.content_words(pkg["description"]))
    tot = max(1, sum(rep.values()))
    for w, n in rep.most_common(3):
        if n >= 6 and n / tot > 0.05:
            F.append(_f("important", "metadata", f"“{w}” repeated {n}× in the description", "Reads as keyword stuffing.", "Use it 1–3 times naturally."))
    return matrix, F


def _f(priority, category, title, explanation, suggestion, element=None):
    return {"priority": priority, "category": category, "title": title, "explanation": explanation, "suggestion": suggestion, "element": element}


# ================================================================ the analysis
def analyse(project, rep_va, thumb_rep, desc_rep, docs, own_doc, model_text=None, online=False, progress=lambda f, s: None, gemini=None):
    title = project.get("title") or ""
    script = project.get("script") or ""
    segs = (rep_va or {}).get("transcript") or []
    narration = " ".join(s.get("text", "") for s in segs)
    video_stems = {tk.stem(w) for w in tk.content_words(narration + " " + script + " " + title)}
    said_nums = tk.spoken_numbers(narration + " " + script)
    mode = ((project.get("refs") or {}).get("mode") or "single")
    progress(0.05, "Reading reference channels")
    rows = benchmark.competitor_rows(docs)
    rows_by_vid = {r["videoId"]: r for r in rows}
    per_channel = [channel_profile(d, rows_by_vid) for d in docs]
    acr = across(rows, docs) if len(docs) >= 1 else None
    qs = questions(docs)
    for q in qs:
        q["relevant"] = bool({tk.stem(w) for w in tk.content_words(q["question"])} & video_stems - {tk.stem(w) for w in tk.common_words(1000)})
    qs.sort(key=lambda q: (not q["relevant"], -q["count"]))
    progress(0.25, "Keyword research")
    kws, kw_meta = keywords(project, rep_va, docs, rows, online, progress)
    prim = next((r for r in kws if r["role"] == "primary"), None)
    sec = [r["term"] for r in kws if r["role"] == "secondary"]
    # thumbnail
    thumb_text, thumb_note, thumb_ideas = "", None, []
    if thumb_rep:
        opts = thumb_rep.get("options") or []
        rec = (thumb_rep.get("verdict") or {}).get("recommended")
        pick = next((o for o in opts if o.get("selected")), None) or next((o for o in opts if o["id"] == rec), None)
        if pick:
            thumb_text = ((pick.get("features") or {}).get("text") or {}).get("text") or ""
            thumb_note = f"{'Your pick' if pick.get('selected') else 'Recommended'}: {pick['name']}"
        thumb_ideas = [i for i in (thumb_rep.get("textIdeas") or []) if i["check"]["ok"]][:5]
    comp_titles = [r["title"] for r in rows]
    comp_texts = [(v.get("thumbnailText") or "") for d in docs for v in d.get("videos", []) if v.get("thumbnailText")]
    # titles
    progress(0.55, "Title options")
    ctx = {"primary": prim["term"] if prim else "", "secondary": sec, "said_nums": said_nums, "video_stems": video_stems, "niche": acr,
           "thumb": thumb_text, "comp_titles": comp_titles}
    cands = [(src, t) for src, t in title_candidates(title, kws, segs, script, comp_texts, acr)]
    if model_text and (narration or script):
        try:
            ans = ai.generate(model_text, TITLE_PROMPT.format(title=title.replace('"', "'"), text=(narration or script)[:2500].replace('"', "'"),
                                                              kw=ctx["primary"], sec=", ".join(sec[:5]) or "none",
                                                              shapes="; ".join(s["shape"] for s in ((acr or {}).get("structuresTop") or [])[:4]) or "none",
                                                              thumb=thumb_text.replace('"', "'")), timeout=300) or {}
            for x in (ans.get("titles") or [])[:10]:
                tt = str(x.get("title", "") if isinstance(x, dict) else x).strip().strip('"')
                if tt and len(tt) <= 120 and not policy.lint(tt):
                    cands.append((f"Local AI ({model_text})", tt))
        except Exception:
            pass
    for t in (gemini or {}).get("titles") or []:
        cands.append(((gemini or {}).get("ai") or "Gemini", t["title"]))
    seen, titles = set(), []
    for src, t in cands:
        if t.lower() in seen:
            continue
        seen.add(t.lower())
        sc = score_title(t, ctx)
        sc["source"] = src
        titles.append(sc)
    titles.sort(key=lambda x: (not x["ok"], -(x["score"] or 0)))
    for i, t in enumerate(titles):
        t["rank"] = i + 1
    cur = next(t for t in titles if t["source"] == "Your current title")
    best = next((t for t in titles if t["ok"]), None)
    # description & chapters: use the Description Analyzer's result (run it here if missing or older than the description)
    progress(0.7, "Description & chapters")
    if not desc_rep or desc_rep.get("original") != (project.get("description") or ""):
        desc_rep = desc_an.analyse(project, rep_va, thumb_rep, docs, own_doc, None) if (project.get("description") or "").strip() else None
        desc_fresh = True
    else:
        desc_fresh = False
    revised = desc_an.assemble(desc_rep, {}) if desc_rep else ""
    if desc_rep:
        sugg = desc_rep["chapters"]["suggested"]
        chapters = [{"time": c["time"], "title": c["title"], "verify": c.get("verify", False)} for c in sugg.get("chapters") or []]
        if not chapters and desc_rep["chapters"]["existing"]:
            chapters = [{"time": c.get("suggested", c["time"]), "title": c["title"], "verify": c["status"] != "ok"} for c in desc_rep["chapters"]["existing"]]
        ch_note = sugg.get("note")
    else:
        sugg = desc_an.suggest_chapters(segs, ((rep_va or {}).get("info") or {}).get("duration"), script, title)
        chapters = [{"time": c["time"], "title": c["title"], "verify": c.get("verify", False)} for c in sugg.get("chapters") or []]
        ch_note = sugg.get("note")
    for c in chapters:
        c["keywords"] = [r["term"] for r in kws if r["role"] in ("primary", "secondary") and all(tk.stem(w) in {tk.stem(x) for x in tk.words(c["title"])} for w in r["term"].split())]
    desc_seo = []
    if prim and desc_rep:
        first = (desc_rep.get("opening") or {}).get("text") or ""
        if not all(tk.stem(w) in {tk.stem(x) for x in tk.words(first)} for w in prim["term"].split()):
            desc_seo.append(f"Mention “{prim['term']}” in the first sentence — the opening shows in search.")
    # tags, hashtags, filenames
    progress(0.8, "Tags, hashtags & filenames")
    tags = tags_for(kws, project, docs, video_stems)
    comp_tag_set = {tg.lower().strip() for d in docs for v in d.get("videos", []) for tg in (v.get("tags") or [])}
    ex_tags = check_existing_tags(project.get("tags") or [], video_stems, comp_tag_set)
    hashtags = hashtags_for(kws, video_stems)
    vpath = ((project.get("video") or {}).get("path") or "")
    ext = ("." + vpath.rsplit(".", 1)[-1].lower()) if "." in vpath[-6:] else ".mp4"
    files = filenames(prim["term"] if prim else "", (best or cur)["title"], ext, len((thumb_rep or {}).get("options") or []) or 1)
    pkg = {"title": (best or cur)["title"], "description": revised or (project.get("description") or ""), "thumbnailText": thumb_text,
           "chapters": chapters, "tags": tags, "hashtags": hashtags}
    matrix, issues = consistency(pkg, kws, video_stems, said_nums, ex_tags)
    if not cur["ok"]:
        issues.insert(0, _f("blocking" if cur["unsupported"] else "important", "metadata", "Current title has a problem", "; ".join(cur["notes"]), "See the ranked title options."))
    if desc_rep:
        for i in desc_rep["issues"]:
            if i["severity"] == "high":
                issues.append(_f("important", "description", i["problem"], f"“{i['text']}”", i["fix"]))
    if not segs:
        issues.append(_f("important", "coverage", "No narration available", "Keywords, title alignment and chapters can't be checked against the video.", "Run the Video Analyzer."))
    if not docs:
        issues.append(_f("important", "coverage", "No reference channels", "Competitor research is not available.", "Select reference channels on the Video Analyzer page."))
    checklist = upload_checklist(pkg, chapters, thumb_rep, desc_rep, project)
    missing = []
    if not segs:
        missing.append("narration of the finished video (run the Video Analyzer)")
    if not thumb_rep:
        missing.append("Thumbnail Analyzer results (thumbnail text & filenames are partial)")
    if not any(v.get("tags") for d in docs for v in d.get("videos", [])):
        missing.append("competitor tags (run Backend Tags & Description Scraper)")
    if not any(v.get("thumbnailText") for d in docs for v in d.get("videos", [])):
        missing.append("competitor thumbnail text (Tags page → Read thumbnail text)")
    missing.append("search volume, competition and CTR: Not Available from free sources")
    return {
        "mode": mode, "title": title, "disclaimer": DISCLAIMER,
        "competitors": {"perChannel": per_channel, "across": {k: v for k, v in (acr or {}).items() if k != "features"} if acr else None,
                        "acrossFeatures": {k: {kk: vv for kk, vv in e.items() if kk != "topValues"} for k, e in ((acr or {}).get("features") or {}).items()},
                        "questions": qs, "videos": len(rows), "summary": research_summary(per_channel, acr, qs, mode)},
        "compTitles": comp_titles[:3000], "keywords": kws, "keywordMeta": kw_meta, "primary": prim["term"] if prim else None,
        "titles": titles, "currentTitle": cur, "preferredTitle": best["title"] if best else None,
        "preferredWhy": (best["strengths"] + best["notes"]) if best else ["No title option passed every check — revise the title."],
        "description": {"fromAnalyzer": not desc_fresh, "score": (desc_rep or {}).get("score"), "revised": revised, "seoNotes": desc_seo,
                        "issues": [i for i in (desc_rep or {}).get("issues", []) if i["severity"] != "low"][:15]},
        "chapters": {"list": chapters, "note": ch_note, "paste": desc_an.chapters_text(chapters) if chapters else ""},
        "thumbnail": {"text": thumb_text, "source": thumb_note, "ideas": thumb_ideas,
                      "titleRelation": (lambda a, b: None if not a else round(len(a & b) / len(a), 2))({tk.stem(w) for w in tk.content_words(thumb_text)},
                                                                                                  {tk.stem(w) for w in tk.content_words(pkg['title'])})},
        "files": files, "tags": tags, "tagsText": ", ".join(t["tag"] for t in tags), "hashtags": hashtags, "existingTags": ex_tags[0],
        "consistency": matrix, "issues": issues, "checklist": checklist, "missingEvidence": missing, "package": pkg,
        "tagNote": "YouTube says tags play a minimal role in discovery — the title, thumbnail and description matter more. Tags mainly help with common misspellings.",
        "tagSource": policy.src("tags")[0] if "tags" in policy.SOURCES else None,
    }


def research_summary(per_channel, acr, qs, mode):
    lines = []
    for p in per_channel:
        if not p.get("titles"):
            continue
        t = p["titles"]
        lines.append(f"{p['channel']}: {p['videos']} videos, median {p.get('medianViews') or '—'} views, ~{p.get('uploadsPerMonth') or '—'} uploads/month; "
                     f"titles ~{t['medianChars']} characters, {t['twist']:.0%} twist, {t['number']:.0%} with a number; tags on {p['tagsCoverage']:.0%} of videos.")
    if acr:
        f = acr["features"]
        lines.append(f"Across channels: top performers (≥{acr['threshold']}× their channel's median, {acr['nTop']} videos) — twist titles {f['titleTwist']['topShare']:.0%} vs "
                     f"{f['titleTwist']['restShare']:.0%} of the rest; median title length {f['titleChars']['topMedian']} vs {f['titleChars']['restMedian']} characters.")
    if qs:
        rel = [q["question"] for q in qs if q.get("relevant")]
        if rel:
            lines.append("Questions in the niche that your video can answer: " + "; ".join(rel[:4]))
    return lines


def upload_checklist(pkg, chapters, thumb_rep, desc_rep, project):
    c = []
    c.append(("Title chosen and checked against the video", bool(pkg["title"])))
    c.append(("Thumbnail chosen (passed the Thumbnail Analyzer checks)", bool(thumb_rep and (thumb_rep.get("verdict") or {}).get("recommended"))))
    c.append(("Description pasted (revised version)", bool(pkg["description"])))
    c.append(("Chapters verified against the final edit", bool(chapters) and not any(x.get("verify") for x in chapters)))
    c.append(("Tags added (keep them relevant)", bool(pkg["tags"])))
    c.append(("2–3 hashtags that match the video", bool(pkg["hashtags"])))
    ctx = project.get("ctx") or {}
    c.append(("Altered or synthetic content setting answered in YouTube Studio", ctx.get("aiVisuals") in ("none", "stylised", "realistic")))
    c.append(("Paid promotion box ticked if there is a sponsor", ctx.get("sponsored") is not None))
    c.append(("Made for kids setting answered", ctx.get("madeForKids") is not None))
    c.append(("Captions/subtitles uploaded or checked", False))
    c.append(("Files renamed (optional, for your own organisation)", False))
    return [{"item": a, "done": b} for a, b in c]


# ================================================================ Gemini bridge for SEO
def gemini_prompt(project, rep, rep_va):
    kw = "\n".join(f"- {r['term']} ({r['role']}, {r['intent']} intent; {'; '.join(r['evidence'])})" for r in rep["keywords"][:15])
    shapes = "; ".join(f"{s['shape']} ({s['share']:.0%})" for s in ((rep["competitors"]["across"] or {}).get("structuresTop") or [])[:5])
    narration = " ".join(s.get("text", "") for s in ((rep_va or {}).get("transcript") or []))[:12000]
    return f"""You are a YouTube SEO specialist. Help me package ONE video accurately. Never invent facts, search volumes or trends.

Current title: "{project.get('title') or ''}"
Thumbnail text: "{rep['thumbnail']['text'] or '(none)'}"
Keywords measured by my tool (evidence included):
{kw or '- none'}
Title shapes used by top-performing videos in my niche (patterns only — never copy a competitor title): {shapes or 'n/a'}
What the video says (transcript, shortened):
\"\"\"{narration or (project.get('script') or '')[:12000]}\"\"\"

Give me:
1. 8 title options (accurate, under 80 characters, main keyword early where natural, curiosity without exaggeration, working with the thumbnail text).
2. 15 tags that describe THIS video (no unrelated or competitor-only terms).
3. 3 hashtags.
4. Any keyword from my list that does NOT fit the video, and why.
Reply with ONE JSON code block only:
```json
{{"titles": [{{"title": "...", "why": "..."}}], "tags": ["..."], "hashtags": ["#..."], "dropKeywords": [{{"term": "...", "why": "..."}}]}}
```"""


def gemini_parse(text, rep, project, rep_va):
    from .gemini_bridge import _extract_json
    data = _extract_json(text)
    segs = (rep_va or {}).get("transcript") or []
    narration = " ".join(s.get("text", "") for s in segs)
    video_stems = {tk.stem(w) for w in tk.content_words(narration + " " + (project.get("script") or "") + " " + (project.get("title") or ""))}
    said = tk.spoken_numbers(narration + " " + (project.get("script") or ""))
    prim = rep.get("primary") or ""
    ctx = {"primary": prim, "secondary": [r["term"] for r in rep["keywords"] if r["role"] == "secondary"], "said_nums": said, "video_stems": video_stems,
           "niche": None, "thumb": rep["thumbnail"]["text"], "comp_titles": rep.get("compTitles") or []}
    titles = []
    for x in (data.get("titles") or [])[:12]:
        t = str(x.get("title", "") if isinstance(x, dict) else x).strip()
        if t and not policy.lint(t):
            sc = score_title(t, ctx)
            sc["why"] = str(x.get("why", ""))[:200] if isinstance(x, dict) else ""
            titles.append(sc)
    tags, dropped = [], []
    for t in (data.get("tags") or [])[:40]:
        t = str(t).strip()
        ws = tk.content_words(t)
        (tags if ws and all(tk.stem(w) in video_stems for w in ws) else dropped).append(t)
    hashtags = [h if str(h).startswith("#") else "#" + str(h) for h in (data.get("hashtags") or [])[:5]]
    vw = {w for w in tk.content_words(narration + " " + (project.get("script") or "")) if len(w) >= 4}
    hs_bad = [h for h in hashtags if not ({tk.stem(p) for p in re.findall(r"[A-Z]?[a-z]+|\d+", h.lstrip("#"))} & video_stems) and not any(w in h.lower() for w in vw)]
    if not titles and not tags:
        raise ValueError("The answer had no titles or tags. Ask the AI: “Reply again with only the JSON code block.”")
    return {"titles": titles, "tags": tags, "droppedTags": dropped, "hashtags": [h for h in hashtags if h not in hs_bad], "droppedHashtags": hs_bad,
            "dropKeywords": [{"term": str(d.get("term", "")), "why": str(d.get("why", ""))[:200]} for d in (data.get("dropKeywords") or []) if isinstance(d, dict)][:10]}
