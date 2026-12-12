"""Final Output: one view over every analyzer for one video project.

What to use, what to fix, what still needs your judgment:
  • analyzer status (done / missing / failed / OUTDATED because an input changed after it ran)
  • readiness: Ready for Creator Review / Needs Revision / Needs Human Review / Analysis Incomplete — with reasons;
    production, metadata and policy shown separately; a good SEO or thumbnail score never cancels a video or policy problem
  • the upload package (your selections are never replaced silently; conflicts between analyzers are explained)
  • consistency of the final selections, one merged issue list with your decisions kept apart from the analyzers'
  • consolidated policy review, competitor evidence, coverage, version history and exports."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import time

from . import desc_an, policy, seo_an, textkit as tk

READY, REVISION, HUMAN, INCOMPLETE = "Ready for Creator Review", "Needs Revision", "Needs Human Review", "Analysis Incomplete"
READY_MEANING = {READY: "Required checks are complete, with no unresolved blocking findings.",
                 REVISION: "Specific problems need correction before the package is considered ready.",
                 HUMAN: "Important findings require judgment, additional evidence, or verification.",
                 INCOMPLETE: "Missing inputs or unsuccessful checks prevent a reliable assessment."}
READY_NOTE = "“Ready” means the tool's review is complete — it does not guarantee monetization, approval or performance."
# which inputs each analyzer depends on (an input changed after the analyzer ran → its result is outdated)
DEPENDS = {"va": ["video", "script", "subtitles", "refs", "title", "ctx"], "ta": ["thumbs", "title", "refs", "va"],
           "da": ["description", "title", "script", "ctx", "va", "refs"], "seo": ["title", "description", "tags", "refs", "va", "ta", "da"]}
NAMES = {"va": "Video Analyzer", "ta": "Thumbnail Analyzer", "da": "Description Analyzer", "seo": "SEO Analyzer"}
POLICY_SECTIONS = [("ypp", "YPP monetization"), ("ads", "Advertising suitability"), ("cg", "Community Guidelines"),
                   ("copyright", "Copyright & licensing")]


def iid(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).lower().encode()).hexdigest()[:10]


# ---------------------------------------------------------------- analyzer status
def statuses(project, reps, jobs):
    """reps: {va, ta, da, seo: report or None}. jobs: recent jobs for this project."""
    changed = project.get("changed") or {}
    out = {}
    times = {k: (r or {}).get("createdAt") for k, r in reps.items()}
    kinds = {"va": "video_analyze", "ta": "thumb_analyze", "da": "desc_analyze", "seo": "seo_analyze"}
    for k in ("va", "ta", "da", "seo"):
        r = reps.get(k)
        last_job = next((j for j in jobs if j.get("type") == kinds[k]), None)
        st = {"key": k, "name": NAMES[k], "version": (r or {}).get("versionId") or (r or {}).get("version"), "createdAt": times[k], "reasons": []}
        if last_job and last_job.get("status") in ("pending", "running"):
            st["status"] = "running"
        elif last_job and last_job.get("status") == "error" and (not r or (last_job.get("startedAt") or last_job.get("createdAt") or 0) > (times[k] or 0)):
            st["status"] = "failed"
            st["reasons"].append("; ".join(last_job.get("errors") or ["the last run stopped with an error"]))
        elif not r:
            st["status"] = "missing"
            st["reasons"].append("not run yet")
        else:
            st["status"] = "done"
            for dep in DEPENDS[k]:
                if dep in times:
                    if times.get(dep) and times[k] and times[dep] > times[k] + 1:
                        st["status"] = "outdated"
                        st["reasons"].append(f"the {NAMES[dep]} ran again after this")
                elif (changed.get(dep) or 0) > (times[k] or 0) + 1:
                    st["status"] = "outdated"
                    st["reasons"].append(f"{'thumbnail options' if dep == 'thumbs' else dep} changed after this ran")
        out[k] = st
    return out


# ---------------------------------------------------------------- issues (merged)
def _prio_from_sev(sev):
    return {"high": "Important", "medium": "Important", "low": "Optional"}.get(sev, "Optional")


def collect_issues(project, reps, sel_thumb_id):
    I = []
    va, ta, da, seo = reps.get("va"), reps.get("ta"), reps.get("da"), reps.get("seo")
    if va:
        for f in va.get("findings") or []:
            pr = "Blocking" if f.get("severity") == "high" and f.get("category") != "production" else _prio_from_sev(f.get("severity"))
            if f.get("severity") == "high" and f.get("type") in ("caption_spelling", "onscreen_spelling", "black_frames", "clipping", "silence"):
                pr = "Blocking"
            I.append({"id": iid("va", f.get("type"), f.get("title"), round(f.get("start") or 0)), "analyzer": "Video Analyzer", "category": f.get("category") or "production",
                      "priority": pr, "title": f.get("title"), "explanation": f.get("explanation"), "suggestion": f.get("suggestion"), "confidence": f.get("confidence"),
                      "target": {"kind": "time", "start": f.get("start"), "end": f.get("end")}, "evidence": [f.get("explanation") or ""]})
    if ta:
        opts = ta.get("options") or []
        th = next((o for o in opts if o["id"] == sel_thumb_id), None) or next((o for o in opts if o.get("selected")), None) or \
            next((o for o in opts if o["id"] == (ta.get("verdict") or {}).get("recommended")), None)
        if th:
            lines = ((th.get("features") or {}).get("text") or {}).get("lines") or []
            for f in th.get("findings") or []:
                pr = "Blocking" if f["severity"] == "high" and (f["title"].startswith("Spelling") or f["title"].startswith("Claim not found")) else _prio_from_sev(f["severity"])
                box = None
                if f.get("element"):
                    box = next((l["box"] for l in lines if f["element"].lower() in (l["text"] + " " + l.get("raw", "")).lower()), None)
                I.append({"id": iid("ta", f["title"], th["name"]), "analyzer": "Thumbnail Analyzer", "category": "thumbnail " + f["category"], "priority": pr,
                          "title": f["title"], "explanation": f["explanation"], "suggestion": f["suggestion"], "confidence": f.get("confidence"),
                          "target": {"kind": "thumbnail", "thumbId": th["id"], "name": th["name"], "box": box, "text": f.get("element")}, "evidence": [f["explanation"]]})
    if da:
        for i in da.get("issues") or []:
            pr = "Blocking" if i["severity"] == "high" and i["section"] in ("accuracy", "chapters") else _prio_from_sev(i["severity"])
            I.append({"id": iid("da", i["section"], i["problem"], i["text"]), "analyzer": "Description Analyzer", "category": "description " + i["section"], "priority": pr,
                      "title": i["problem"], "explanation": f"“{i['text']}”" + (f" (line {i['line']})" if i.get("line") else ""), "suggestion": i["fix"], "confidence": "medium",
                      "target": {"kind": "text", "field": "description", "text": i["text"], "line": i.get("line")}, "evidence": [i["text"]], "auto": i.get("auto")})
    if seo:
        for i in seo.get("issues") or []:
            if i["category"] == "description":
                continue                          # already listed from the Description Analyzer
            pr = {"blocking": "Blocking", "important": "Important", "optional": "Optional"}[i["priority"]]
            I.append({"id": iid("seo", i["title"], i["explanation"][:60]), "analyzer": "SEO Analyzer", "category": i["category"], "priority": pr, "title": i["title"],
                      "explanation": i["explanation"], "suggestion": i["suggestion"], "confidence": "medium", "target": {"kind": "metadata"}, "evidence": [i["explanation"]]})
    # policy rows that need attention become issues too (full detail stays in the policy section)
    for src, rows in policy_sources(reps, sel_thumb_id):
        for r in rows:
            subs = r.get("subChecks") or []
            items = [(s["title"], s["status"], s["explanation"], s.get("sources") or r["sources"]) for s in subs] if subs else [(r["title"], r["status"], r["explanation"], r["sources"])]
            for title, status, expl, sources in items:
                if status not in ("Potential Violation", "Needs Human Review", "YouTube-Confirmed Violation"):
                    continue
                I.append({"id": iid("pol", src, r["group"], title), "analyzer": src, "category": "policy", "priority": "Blocking" if status != "Needs Human Review" else "Important",
                          "title": f"{r['group']}: {title}", "explanation": expl, "suggestion": "; ".join(r.get("corrections") or []), "confidence": r.get("confidence") or "medium",
                          "target": {"kind": "policy"}, "evidence": [expl], "policyStatus": status, "sources": sources})
    return merge(I)


def merge(I):
    """Same finding reported by two analyzers → one issue that keeps both sources and all evidence."""
    out, by = [], {}
    for i in I:
        k = (re.sub(r"\W+", " ", (i["title"] or "").lower()).strip(), json.dumps(i["target"].get("text") or i["target"].get("start") or "", sort_keys=True))
        if k in by:
            j = by[k]
            j["analyzers"] = sorted(set(j["analyzers"] + [i["analyzer"]]))
            j["evidence"] = list(dict.fromkeys(j["evidence"] + i["evidence"]))
            if ["Optional", "Important", "Blocking"].index(i["priority"]) > ["Optional", "Important", "Blocking"].index(j["priority"]):
                j["priority"] = i["priority"]
            continue
        i["analyzers"] = [i["analyzer"]]
        by[k] = i
        out.append(i)
    order = {"Blocking": 0, "Important": 1, "Optional": 2}
    out.sort(key=lambda i: (order[i["priority"]], i["analyzer"]))
    return out


def apply_decisions(issues, decisions, prev_ids):
    """Your decisions are kept apart from the analyzers' assessment. 'Corrected' is not 'verified' until a re-check no longer finds it."""
    now_ids = {i["id"] for i in issues}
    for i in issues:
        d = decisions.get(i["id"]) or {}
        i["decision"] = d.get("status") or "open"
        i["note"] = d.get("note") or ""
        i["userEvidence"] = d.get("evidence") or []
        if i["decision"] == "corrected":
            i["review"] = "Corrected — still found by the latest check" if (d.get("at") or 0) < i.get("_reportAt", 0) else "Corrected — waiting for a re-check"
        else:
            i["review"] = {"open": "Open", "disputed": "Disputed by you", "accepted": "Accepted by you (risk acknowledged)"}.get(i["decision"], "Open")
    verified = []
    for k, d in decisions.items():
        if k not in now_ids and d.get("status") == "corrected" and k in prev_ids:
            verified.append({"id": k, "title": d.get("title"), "review": "Verified fixed — no longer found after re-check"})
    return verified


def policy_sources(reps, sel_thumb_id):
    out = []
    if reps.get("va"):
        p = reps["va"]["policy"]
        out.append(("Video Analyzer", p["rows"] + p["adRows"] + p["copyrightRows"]))
    if reps.get("ta"):
        opts = reps["ta"].get("options") or []
        th = next((o for o in opts if o["id"] == sel_thumb_id), None) or next((o for o in opts if o.get("selected")), None) or \
            next((o for o in opts if o["id"] == (reps["ta"].get("verdict") or {}).get("recommended")), None)
        if th:
            p = th["policy"]
            out.append(("Thumbnail Analyzer", p["rows"] + p["adRows"] + p["copyrightRows"]))
    if reps.get("da"):
        p = reps["da"]["policy"]
        out.append(("Description Analyzer", p["rows"] + p["adRows"] + p["copyrightRows"]))
    return out


def consolidated_policy(reps, sel_thumb_id):
    cg_url = policy.SOURCES["cg"][1]
    th_url = policy.SOURCES["thumbs"][1]
    sec = {k: [] for k, _ in POLICY_SECTIONS}
    for src, rows in policy_sources(reps, sel_thumb_id):
        for r in rows:
            base = {"analyzer": src, "group": r["group"], "evidence": r.get("evidence") or [], "corrections": r.get("corrections") or [], "missing": r.get("missing") or []}
            if r["group"] == "Ad suitability":
                sec["ads"].append({**base, "title": r["title"], "status": r["status"], "explanation": r["explanation"], "sources": r["sources"]})
                continue
            if r["group"] == "Copyright":
                sec["copyright"].append({**base, "title": r["title"], "status": r["status"], "explanation": r["explanation"], "sources": r["sources"]})
                continue
            for s in r.get("subChecks") or []:
                urls = {x["url"] for x in s.get("sources") or []}
                target = "cg" if urls & {cg_url, th_url} or s["title"] in ("Impersonation",) else "ypp"
                sec[target].append({**base, "title": s["title"], "status": s["status"], "explanation": s["explanation"], "sources": s.get("sources") or r["sources"]})
            if not r.get("subChecks"):
                sec["ypp"].append({**base, "title": r["title"], "status": r["status"], "explanation": r["explanation"], "sources": r["sources"]})
    out = []
    for k, label in POLICY_SECTIONS:
        rows = sec[k]
        worst = min((r["status"] for r in rows), key=lambda s: policy.RANK[s]) if rows else "Not Assessed"
        out.append({"key": k, "label": label, "worst": worst, "rows": rows,
                    "limit": "Channel-level evidence (your other uploads) is missing — select “Your channel” to assess repetition across uploads."
                    if k == "ypp" and any(r["status"] == "Not Assessed" and "own channel" in " ".join(r["missing"]).lower() for r in rows) else ""})
    return out


# ---------------------------------------------------------------- package & conflicts
def package(project, reps, state):
    sel = state.get("selections") or {}
    va, ta, da, seo = reps.get("va"), reps.get("ta"), reps.get("da"), reps.get("seo")
    conflicts = []
    # title
    titles = (seo or {}).get("titles") or []
    pref = (seo or {}).get("preferredTitle")
    cur = project.get("title") or ""
    title = sel.get("title") or cur
    if pref and pref != title and not sel.get("titleConfirmed"):
        conflicts.append({"field": "title", "what": "The SEO Analyzer's preferred title differs from the title you're using.",
                          "options": [{"value": title, "label": "Keep your title", "why": next((", ".join(t["strengths"]) for t in titles if t["title"] == title), "")},
                                      {"value": pref, "label": "Use the SEO Analyzer's preferred title", "why": "; ".join((seo or {}).get("preferredWhy") or [])}],
                          "recommended": pref if next((t["score"] for t in titles if t["title"] == pref), 0) > next((t["score"] or 0 for t in titles if t["title"] == title), 0) + 0.3 else title})
    # thumbnail
    opts = (ta or {}).get("options") or []
    rec = (ta or {}).get("verdict", {}).get("recommended")
    picked = next((o for o in opts if o.get("selected")), None)
    th_id = sel.get("thumbnail") or (picked or {}).get("id") or rec
    thumb = next((o for o in opts if o["id"] == th_id), None)
    if ta and picked and rec and picked["id"] != rec and not sel.get("thumbnail"):
        conflicts.append({"field": "thumbnail", "what": "Your pick isn't the thumbnail the Thumbnail Analyzer recommends.",
                          "options": [{"value": picked["id"], "label": f"Keep your pick ({picked['name']})", "why": f"score {picked['overall']}; " + ("; ".join(picked["blockers"]) or "passed every check")},
                                      {"value": rec, "label": f"Use the recommended one ({next(o['name'] for o in opts if o['id'] == rec)})", "why": "; ".join(ta['verdict'].get('why') or [])}],
                          "recommended": rec})
    no_thumb = bool(ta) and not rec
    # description
    revised = desc_an.assemble(da, {}) if da else None
    description = sel.get("description") if sel.get("description") is not None else (revised or project.get("description") or "")
    if revised and sel.get("description") is None and (project.get("description") or "") != revised:
        conflicts.append({"field": "description", "what": "The Description Analyzer prepared a revised description; you haven't chosen one yet.",
                          "options": [{"value": "__revised__", "label": "Use the revised description", "why": f"{len([i for i in da['issues'] if i.get('auto')])} automatic fixes applied, verified chapters"},
                                      {"value": "__original__", "label": "Keep your original description", "why": f"{len(da['issues'])} issues remain"}],
                          "recommended": "__revised__"})
    # chapters
    ch = sel.get("chapters")
    if ch is None:
        lst = ((seo or {}).get("chapters") or {}).get("list") or (((da or {}).get("chapters") or {}).get("suggested") or {}).get("chapters") or []
        ch = desc_an.chapters_text(lst) if lst else ""
    in_desc = desc_an.parse_chapters(description)
    if in_desc and ch and desc_an.chapters_text([{"time": c["time"], "title": c["title"]} for c in in_desc]).strip() != ch.strip():
        conflicts.append({"field": "chapters", "what": "The chapters inside the description differ from the verified chapter list.",
                          "options": [{"value": "__verified__", "label": "Use the verified chapters", "why": "times measured from the narration"},
                                      {"value": "__description__", "label": "Keep the chapters in the description", "why": "your current text"}],
                          "recommended": "__verified__"})
    tags = sel.get("tags") if sel.get("tags") is not None else [t["tag"] for t in (seo or {}).get("tags") or []]
    hashtags = sel.get("hashtags") if sel.get("hashtags") is not None else (seo or {}).get("hashtags") or []
    files = (seo or {}).get("files") or seo_an.filenames("", title, ".mp4", len(opts) or 1)
    disclosures = [d for d in (da or {}).get("disclosures") or [] if d["default"] or d["alreadyThere"]]
    video = (project.get("video") or {})
    captions = None
    if va and va.get("transcript"):
        cap_issues = [f for f in va.get("findings") or [] if f.get("module") == "text" or "caption" in (f.get("type") or "")]
        captions = {"segments": len(va["transcript"]), "engine": va.get("transcriptEngine"), "issues": len(cap_issues),
                    "status": "Review the caption findings first" if cap_issues else "No caption problems found"}
    script_diff = [f for f in (va or {}).get("findings") or [] if f.get("module") == "script"] if va else []
    pkg = {
        "video": {"path": video.get("path"), "name": (video.get("path") or "").replace("\\", "/").rsplit("/", 1)[-1], "version": (va or {}).get("versionId") or (va or {}).get("version"),
                  "size": ((va or {}).get("info") or {}).get("size"), "duration": ((va or {}).get("info") or {}).get("duration"),
                  "suggestedName": files["video"], "note": "This is the reviewed original — the tool doesn't edit video files."},
        "title": {"value": title, "alternatives": [{"title": t["title"], "score": t["score"], "ok": t["ok"], "notes": t["notes"]} for t in titles[:8]]},
        "thumbnail": {"id": thumb["id"] if thumb else None, "name": thumb["name"] if thumb else None, "text": ((thumb or {}).get("features", {}).get("text") or {}).get("text") if thumb else None,
                      "suggestedName": files["thumbnail"], "concerns": [f["title"] for f in (thumb or {}).get("findings", []) if f["severity"] != "low"],
                      "status": (thumb or {}).get("worstStatus"), "noneRecommended": no_thumb,
                      "message": "No thumbnail is currently recommended. Revise the existing options or upload new ones." if no_thumb else None,
                      "textSuggestions": [i["text"] for i in (ta or {}).get("textIdeas", []) if i["check"]["ok"]][:4]},
        "description": {"value": description, "original": project.get("description") or "", "revised": revised},
        "chapters": {"value": ch}, "tags": {"value": tags, "text": ", ".join(tags)}, "hashtags": {"value": hashtags},
        "keywords": [{k: r[k] for k in ("term", "role", "intent", "intentWhy", "evidence", "placement", "uncertainty")} for r in (seo or {}).get("keywords", [])[:20]],
        "script": {"words": len((project.get("script") or "").split()), "differences": len(script_diff),
                   "note": f"{len(script_diff)} difference(s) between script and narration — see the Video Analyzer" if script_diff else "Script and narration match (or not compared)."},
        "captions": captions,
        "disclosures": [{"label": d["label"], "wording": d["wording"], "note": d["note"], "alreadyThere": d["alreadyThere"]} for d in disclosures],
        "credits": [l.strip() for l in (description or "").split("\n") if desc_an.SOURCES.search(l) and len(l.strip()) < 200][:10],
        "files": files,
    }
    return pkg, conflicts, thumb


def consistency(project, reps, pkg):
    va = reps.get("va")
    segs = (va or {}).get("transcript") or []
    narration = " ".join(s.get("text", "") for s in segs)
    script = project.get("script") or ""
    video_stems = {tk.stem(w) for w in tk.content_words(narration + " " + script + " " + (project.get("title") or ""))}
    said = tk.spoken_numbers(narration + " " + script)
    kw = (reps.get("seo") or {}).get("keywords") or []
    chs = []
    for l in (pkg["chapters"]["value"] or "").split("\n"):
        m = desc_an.TS_LINE.match(l.strip())
        if m:
            chs.append({"time": tk.parse_ts(m.group(1)), "title": m.group(2)})
    p = {"title": pkg["title"]["value"], "description": pkg["description"]["value"], "thumbnailText": pkg["thumbnail"]["text"] or "",
         "chapters": chs, "tags": [{"tag": t} for t in pkg["tags"]["value"]], "hashtags": pkg["hashtags"]["value"]}
    comp_tags = set()
    ex = seo_an.check_existing_tags(pkg["tags"]["value"], video_stems, comp_tags) if video_stems else ([], [])
    matrix, F = seo_an.consistency(p, kw, video_stems, said, ex) if video_stems else ([], [])
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "status": "pass" if ok is True else "fail" if ok is False else "not checked", "detail": detail})
    t_st = {tk.stem(w) for w in tk.content_words(p["title"])}
    th_st = {tk.stem(w) for w in tk.content_words(p["thumbnailText"])}
    add("Title and thumbnail represent the video", None if not video_stems else (len([w for w in t_st | th_st if w in video_stems]) >= 0.6 * max(1, len(t_st | th_st))),
        "Share of title + thumbnail words said in the video or script.")
    ov = len(t_st & th_st) / len(th_st) if len(th_st) >= 2 else None
    add("Thumbnail text and title complement each other", None if ov is None else ov < 0.8, "Thumbnail repeats " + (f"{ov:.0%}" if ov is not None else "—") + " of its words from the title.")
    da = reps.get("da")
    fresh = bool(da) and (da.get("original") == project.get("description")) and (not va or (da.get("createdAt") or 0) >= (va.get("createdAt") or 0))
    add("Description summarises the current video version", fresh if da else None,
        "Description Analyzer ran on this description and after the latest video analysis." if fresh else "Re-run the Description Analyzer on the current description and video.")
    dur = ((va or {}).get("info") or {}).get("duration")
    ch_ok = None
    if chs and dur:
        ch_ok = all(c["time"] < dur for c in chs) and chs[0]["time"] == 0 and len(chs) >= 3 and all(b["time"] - a["time"] >= 10 for a, b in zip(chs, chs[1:]))
    add("Chapters match the latest video edit", ch_ok, f"{len(chs)} chapters checked against a {tk.ts(dur or 0)} video." if chs else "No chapters.")
    texts = {"title": p["title"], "thumbnail": p["thumbnailText"], "description": p["description"]}
    allnums = {}
    for k, t in texts.items():
        for v, money, pc, raw in tk.numbers(re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", " ", desc_an.prose(t) if k == "description" else t)):
            allnums.setdefault(raw, []).append((k, tk.number_supported(v, said) if said else None))
    bad = [r for r, xs in allnums.items() if any(x[1] is False for x in xs)]
    add("Names, dates, numbers and claims are consistent", None if not said and not allnums else not bad, ("Not stated in the video: " + ", ".join(bad)) if bad else "Every number is stated in the video.")
    unrelated = [t["tag"] for t in ex[0] if not t["related"]]
    add("Keywords, tags and hashtags relate to the actual content", None if not video_stems else not unrelated, ("Unrelated: " + ", ".join(unrelated)) if unrelated else "All tags are covered by the video.")
    links = desc_an.URL.findall(p["description"])
    add("Links point to the intended destinations", None, f"{len(links)} link(s) — use “Check links” to test them." if links else "No links.")
    ctx = project.get("ctx") or {}
    disc_ok = True
    detail = []
    if ctx.get("aiVisuals") == "realistic":
        detail.append("Realistic AI visuals: also set the altered/synthetic disclosure in YouTube Studio")
    if ctx.get("sponsored"):
        detail.append("Sponsored: tick Paid promotion in YouTube Studio")
    if ctx.get("dramatized") and not re.search(r"dramati[sz]ed|fictional", p["description"], re.I):
        disc_ok = False
        detail.append("Dramatized story but the description doesn't say so")
    add("Credits and disclosures match the materials used", disc_ok, "; ".join(detail) or "Statements in the description match your answers.")
    return checks, matrix, F


def check_links(text, timeout=6):
    import urllib.request
    out = []
    for u in dict.fromkeys(desc_an.URL.findall(text or "")):
        url = u if u.startswith("http") else "https://" + u
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out.append({"url": u, "status": r.status, "final": r.geturl(), "ok": r.status < 400,
                            "redirected": r.geturl().rstrip("/") != url.rstrip("/")})
        except Exception as e:
            code = getattr(e, "code", None)
            out.append({"url": u, "status": code, "final": None, "ok": False if code else None, "error": str(e)[:120]})
    return out


# ---------------------------------------------------------------- readiness
def readiness(st, issues, pol, checks, reps, conflicts):
    reasons = {INCOMPLETE: [], REVISION: [], HUMAN: []}
    for k, s in st.items():
        if s["status"] in ("missing", "failed", "outdated", "running"):
            reasons[INCOMPLETE].append(f"{s['name']}: {s['status']}" + (f" ({'; '.join(s['reasons'])})" if s["reasons"] else ""))
    va = reps.get("va")
    if va:
        for c in va.get("coverage") or []:
            if c["status"] != "complete" and c["module"].startswith(("Visuals", "Audio", "Voiceover")):
                reasons[INCOMPLETE].append(f"Video check not complete: {c['module']} — {c['detail']}")
    for i in issues:
        if i["priority"] == "Blocking" and i["decision"] in ("open", "corrected"):
            (reasons[REVISION] if i["category"] != "policy" else reasons[HUMAN]).append(f"{i['title']} ({i['analyzer']})" + (" — corrected, waiting for a re-check" if i["decision"] == "corrected" else ""))
        elif i["priority"] == "Blocking" and i["decision"] in ("accepted", "disputed"):
            reasons[HUMAN].append(f"{i['title']} — {i['decision']} by you; needs your judgment")
    for s in pol:
        for r in s["rows"]:
            if r["status"] in ("Potential Violation", "YouTube-Confirmed Violation"):
                reasons[HUMAN].append(f"{s['label']}: {r['title']} — {r['status']}")
    for c in checks:
        if c["status"] == "fail":
            reasons[REVISION].append(f"Consistency: {c['check']} — {c['detail']}")
    for c in conflicts:
        reasons[HUMAN].append(f"Choose: {c['what']}")
    nhr = sum(1 for s in pol for r in s["rows"] if r["status"] == "Needs Human Review")
    if nhr:
        reasons[HUMAN].append(f"{nhr} policy check(s) marked Needs Human Review")
    status = INCOMPLETE if reasons[INCOMPLETE] else REVISION if reasons[REVISION] else HUMAN if reasons[HUMAN] else READY
    # separate panels
    prod = [i for i in issues if i["analyzer"] == "Video Analyzer" and i["category"] != "policy"]
    meta = [i for i in issues if i["analyzer"] in ("Description Analyzer", "SEO Analyzer") or i["category"].startswith("thumbnail")]
    panels = {
        "production": {"open": sum(1 for i in prod if i["decision"] == "open"), "blocking": sum(1 for i in prod if i["priority"] == "Blocking"),
                       "verdict": (va or {}).get("verdicts", {}).get("production", "Not Available")},
        "metadata": {"open": sum(1 for i in meta if i["decision"] == "open"), "blocking": sum(1 for i in meta if i["priority"] == "Blocking"),
                     "failedChecks": sum(1 for c in checks if c["status"] == "fail")},
        "policy": {s["key"]: s["worst"] for s in pol},
    }
    return {"status": status, "meaning": READY_MEANING[status], "note": READY_NOTE,
            "reasons": reasons[INCOMPLETE] + reasons[REVISION] + reasons[HUMAN], "reasonsBy": reasons, "panels": panels}


# ---------------------------------------------------------------- competitor evidence & scoring explanation
def competitor_evidence(reps, docs_meta):
    seo, va, ta = reps.get("seo"), reps.get("va"), reps.get("ta")
    out = {"channels": docs_meta, "patterns": (seo or {}).get("competitors", {}).get("summary") or [],
           "adaptation": [], "uncertainty": [], "scoring": []}
    if seo:
        prim = seo.get("primary")
        if prim:
            out["adaptation"].append(f"Primary keyword “{prim}” comes from your own narration; competitor evidence is shown next to every keyword.")
        out["adaptation"].append("Title options are scored against your video's content and the title shapes top performers use — competitor wording is never copied.")
    if ta and ta.get("niche"):
        out["adaptation"].append(f"Thumbnail patterns measured on {ta['niche']['measured']} competitor thumbnails were used as a ruler, not as a template.")
    out["uncertainty"] += ["Competitor CTR, impressions and watch time are not public: Not Available.",
                           "Search volume and keyword competition: Not Available (no free source).",
                           "Views depend on far more than metadata — patterns are correlations, not causes."]
    out["scoring"] = [
        {"score": "Video Analyzer verdicts", "kind": "measured", "how": "audio/visual measurements (loudness, cuts, repeats, captions, speech) + optional local-AI judgments, each labelled"},
        {"score": "Benchmark package score (Video Analyzer)", "kind": "estimate", "how": "distance from top performers' measured patterns in your niche"},
        {"score": "Thumbnail score /10", "kind": "measured + niche estimate", "how": "image measurements, phone-size reading test, alignment lookups; local-AI parts marked low confidence"},
        {"score": "Description score /10", "kind": "rule checks", "how": "grammar rules, claims checked against narration, keyword coverage, chapter rules"},
        {"score": "Title score /10", "kind": "estimate", "how": "keyword placement, alignment with the video, clarity, niche shape fit, thumbnail complement"},
        {"score": "Outside AI ratings (ChatGPT / Claude / Gemini)", "kind": "AI judgment", "how": "editorial opinion from your own AI account — shown separately"},
    ]
    out["scoreNote"] = "No score is a CTR prediction, a probability of going viral, or a guarantee of monetization."
    return out


# ---------------------------------------------------------------- exports
def txt_upload(pkg):
    parts = ["TITLE", pkg["title"]["value"], "", "DESCRIPTION", pkg["description"]["value"], "", "CHAPTERS", pkg["chapters"]["value"] or "(none)", "",
             "TAGS", pkg["tags"]["text"], "", "HASHTAGS", " ".join(pkg["hashtags"]["value"]), "",
             "THUMBNAIL", f"{pkg['thumbnail']['name'] or '—'} → save as {pkg['thumbnail']['suggestedName']}", pkg["thumbnail"]["message"] or "", "",
             "VIDEO FILE", f"{pkg['video']['name']} → suggested name {pkg['video']['suggestedName']}"]
    sc = pkg.get("schedule")
    if sc:
        parts += ["", "PUBLISH TIME", sc.get("chosen") or f"{sc['when']} ({sc['zone']}) = {sc['utc']} · next: {sc['next'][0]} · confidence {sc['confidence']}"]
    return "\n".join(parts).strip() + "\n"


def csv_table(rows, cols):
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(cols)
    for r in rows:
        w.writerow([r.get(c) if not isinstance(r.get(c), (list, dict)) else json.dumps(r.get(c), ensure_ascii=False) for c in cols])
    return "﻿" + b.getvalue()


def tables(F):
    T = {}
    T["issues"] = csv_table([{**i, "target": json.dumps(i["target"])} for i in F["issues"]],
                            ["id", "priority", "analyzer", "category", "title", "explanation", "suggestion", "confidence", "decision", "review", "note", "target"])
    T["policy"] = csv_table([{**r, "section": s["label"], "sources": "; ".join(x["url"] for x in r["sources"])} for s in F["policy"] for r in s["rows"]],
                            ["section", "analyzer", "group", "title", "status", "explanation", "sources"])
    T["keywords"] = csv_table([{**k, "evidence": "; ".join(k["evidence"]), "placement": "; ".join(k["placement"]), "uncertainty": "; ".join(k["uncertainty"])}
                               for k in F["package"]["keywords"]], ["term", "role", "intent", "intentWhy", "evidence", "placement", "uncertainty"])
    T["titles"] = csv_table(F["package"]["title"]["alternatives"], ["title", "score", "ok", "notes"])
    T["history"] = csv_table([{"at": time.strftime("%Y-%m-%d %H:%M", time.localtime(h["at"])), "field": h["field"], "value": h.get("value")} for h in F["history"]],
                             ["at", "field", "value"])
    T["consistency"] = csv_table(F["consistency"], ["check", "status", "detail"])
    return T


def xlsx(F):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="1B1C30")
    rows = [("Project", F["summary"]["name"]), ("Title", F["package"]["title"]["value"]), ("Readiness", F["readiness"]["status"]),
            ("Meaning", F["readiness"]["meaning"]), ("Note", F["readiness"]["note"])] + [(s["name"], s["status"]) for s in F["analyzers"].values()]
    for r in rows:
        ws.append(r)
    ws.append([])
    ws.append(["Reasons"])
    for r in F["readiness"]["reasons"]:
        ws.append(["", r])
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 110

    def sheet(name, cols, data, widths):
        s = wb.create_sheet(name)
        s.append(cols)
        for c in s[1]:
            c.font, c.fill = head, fill
        for d in data:
            s.append([d.get(c) if not isinstance(d.get(c), (list, dict)) else "; ".join(map(str, d.get(c))) if isinstance(d.get(c), list) else json.dumps(d.get(c)) for c in cols])
        for i, w in enumerate(widths):
            s.column_dimensions[chr(65 + i)].width = w
        for row in s.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        s.freeze_panes = "A2"
    sheet("Issues", ["id", "priority", "analyzer", "category", "title", "explanation", "suggestion", "confidence", "decision", "review", "note"], F["issues"],
          [12, 11, 20, 18, 40, 60, 50, 11, 11, 30, 30])
    sheet("Keywords", ["term", "role", "intent", "intentWhy", "evidence", "placement", "uncertainty"], F["package"]["keywords"], [28, 11, 9, 50, 70, 40, 50])
    sheet("Titles", ["title", "score", "ok", "notes"], F["package"]["title"]["alternatives"], [70, 8, 6, 80])
    sheet("Policy", ["section", "analyzer", "group", "title", "status", "explanation"], [{**r, "section": s["label"]} for s in F["policy"] for r in s["rows"]],
          [22, 20, 28, 32, 22, 90])
    sheet("Consistency", ["check", "status", "detail"], F["consistency"], [50, 12, 90])
    sheet("Competitors", ["channel", "videos", "medianViews", "uploadsPerMonth", "collected"], F["competitors"]["channels"], [34, 9, 13, 16, 26])
    sheet("Revisions", ["at", "field", "value"], [{"at": time.strftime("%Y-%m-%d %H:%M", time.localtime(h["at"])), "field": h["field"], "value": str(h.get("value"))[:3000]}
                                                   for h in F["history"]], [18, 14, 120])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _latin(s):
    s = str(s or "")
    for a, b in (("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'"), ("—", "-"), ("–", "-"), ("…", "..."), ("✓", "OK"), ("✗", "X"), ("→", "->"), ("≥", ">="),
                 ("≤", "<="), ("×", "x"), ("•", "-"), ("↳", "-"), ("⚠", "!"), ("●", "*")):
        s = s.replace(a, b)
    return s.encode("latin-1", "replace").decode("latin-1")


def pdf(F):
    from fpdf import FPDF
    p = FPDF(format="A4")
    p.set_auto_page_break(True, margin=15)
    p.add_page()
    p.set_margins(15, 15, 15)
    W = p.w - 30

    def h1(t):
        p.set_font("Helvetica", "B", 18); p.set_text_color(27, 28, 48); p.multi_cell(W, 9, _latin(t), new_x="LMARGIN", new_y="NEXT"); p.ln(1)

    def h2(t):
        p.ln(3); p.set_font("Helvetica", "B", 13); p.set_text_color(15, 118, 110); p.multi_cell(W, 7, _latin(t), new_x="LMARGIN", new_y="NEXT"); p.set_text_color(20, 20, 20)

    def para(t, size=10, bold=False):
        p.set_font("Helvetica", "B" if bold else "", size); p.multi_cell(W, 5, _latin(t), new_x="LMARGIN", new_y="NEXT")

    s, R = F["summary"], F["readiness"]
    h1("Adlevelify Avenger 1 - Final Output")
    para(f"{s['name']} - {s.get('title') or ''}")
    para(f"Generated {time.strftime('%Y-%m-%d %H:%M')} - export version {F.get('exportVersion', '')}", 8)
    h2(f"Readiness: {R['status']}")
    para(R["meaning"])
    para(R["note"], 8)
    for r in R["reasons"][:40]:
        para("- " + r, 9)
    h2("Analyzers")
    for a in F["analyzers"].values():
        para(f"{a['name']}: {a['status']}" + (f" ({'; '.join(a['reasons'])})" if a["reasons"] else ""), 9)
    h2("Upload package")
    pk = F["package"]
    para("Title", 10, True); para(pk["title"]["value"])
    para("Thumbnail", 10, True); para(pk["thumbnail"]["message"] or f"{pk['thumbnail']['name']} - save as {pk['thumbnail']['suggestedName']}")
    para("Description", 10, True); para(pk["description"]["value"], 9)
    para("Chapters", 10, True); para(pk["chapters"]["value"] or "(none)", 9)
    para("Tags", 10, True); para(pk["tags"]["text"] or "(none)", 9)
    para("Hashtags", 10, True); para(" ".join(pk["hashtags"]["value"]) or "(none)", 9)
    if pk.get("schedule"):
        sc = pk["schedule"]
        para("Publish time", 10, True); para(sc.get("chosen") or f"{sc['when']} ({sc['zone']}) = {sc['utc']}; next slot {sc['next'][0]}; confidence {sc['confidence']}", 9)
    h2("Consistency check")
    for c in F["consistency"]:
        para(f"[{c['status']}] {c['check']} - {c['detail']}", 9)
    h2(f"Issues ({len(F['issues'])})")
    for i in F["issues"][:150]:
        para(f"[{i['priority']}] {i['title']} - {', '.join(i['analyzers'])} - {i['review']}", 9, True)
        para(f"{i['explanation'] or ''}  -> {i['suggestion'] or ''}", 8)
    h2("Policy review")
    for sct in F["policy"]:
        para(f"{sct['label']}: {sct['worst']}", 10, True)
        for r in sct["rows"]:
            para(f"- {r['title']} ({r['analyzer']}): {r['status']} - {r['explanation']}", 8)
            for x in r["sources"]:
                para(f"    {x['name']}: {x['url']} (checked {x['checked']})", 7)
    h2("Competitor evidence")
    for l in F["competitors"]["patterns"]:
        para("- " + l, 9)
    for l in F["competitors"]["uncertainty"]:
        para("- " + l, 8)
    para(F["competitors"]["scoreNote"], 8)
    return bytes(p.output())
