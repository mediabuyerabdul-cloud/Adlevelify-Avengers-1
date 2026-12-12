"""HTTP API for Phase 3 (SEO Analyzer) and the Final Phase (Final Output). Both use the Video Analyzer's projects."""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from fastapi import Body, HTTPException, Request
from fastapi.responses import FileResponse, Response

import report_export
import store
from analyzer import ai, desc_an, final, policy, seo_an
from analyzer import textkit as tk

EXPORTS = store.DATA / "exports"


def mount(app, new_job, jobs, settings, va):
    _pdir, _load, _save, _va_report = va["pdir"], va["load"], va["save"], va["report"]

    def latest(d, sub=None):
        base = d / sub / "reports" if sub else d
        if not base.exists():
            return None
        reps = sorted(base.glob("*.json"), reverse=True) if sub else None
        if sub:
            return json.loads(reps[0].read_text(encoding="utf-8")) if reps else None
        return None

    def reports(pid):
        d = _pdir(pid)
        try:
            va_r = _va_report(pid, None)
        except HTTPException:
            va_r = None
        return {"va": va_r, "ta": latest(d, "thumbs"), "da": latest(d, "description"), "seo": latest(d, "seo")}

    def docs_for(p):
        out = []
        for k in dict.fromkeys(((p.get("refs") or {}).get("keys") or [])):
            try:
                d = store.load(k)
                d["key"] = k
                out.append(d)
            except Exception:
                pass
        return out

    def own_doc(p):
        try:
            return store.load(p["ownKey"]) if p.get("ownKey") else None
        except Exception:
            return None

    def busy(pid, kind):
        return next((j for j in jobs.values() if j.get("projectId") == pid and j["type"] == kind and j["status"] in ("pending", "running")), None)

    def prog(j, frac, label):
        j["progress"] = {"analysis": {"stage": label, "done": round(frac * 100, 1), "total": 100}}

    def text_model(p):
        aic = (p.get("settings") or {}).get("ai") or {}
        if not aic.get("enabled", True):
            return None
        mods = ai.models()
        return (aic.get("text") or next((m for m in mods if not ai.is_vision(m)), None)) if mods else None

    # ================================================================ SEO Analyzer
    def sdir(pid):
        d = _pdir(pid) / "seo"
        d.mkdir(exist_ok=True)
        return d

    @app.get("/api/seo/projects/{pid}")
    def seo_state(pid: str):
        p = _load(pid)
        R = reports(pid)
        reps = sorted((sdir(pid) / "reports").glob("*.json"), reverse=True) if (sdir(pid) / "reports").exists() else []
        g = sdir(pid) / "gemini.json"
        return {"project": {k: p.get(k) for k in ("id", "name", "title", "script", "description", "tags", "refs", "ownKey", "ctx", "settings", "video")},
                "reports": [r.stem for r in reps], "hasVideoReport": R["va"] is not None, "hasThumbReport": R["ta"] is not None, "hasDescReport": R["da"] is not None,
                "gemini": json.loads(g.read_text(encoding="utf-8")) if g.exists() else None}

    def seo_run_job(pid, online=False):
        p = _load(pid)
        if busy(pid, "seo_analyze"):
            raise HTTPException(400, "Already running.")
        j = new_job("seo_analyze", projectId=pid, name=p.get("name"))
        prog(j, 0, "Starting")

        def run():
            j["status"] = "running"
            j["startedAt"] = time.time()
            t0 = time.time()
            try:
                R = reports(pid)
                g = sdir(pid) / "gemini.json"
                gem = json.loads(g.read_text(encoding="utf-8")) if g.exists() else None
                out = seo_an.analyse(p, R["va"], R["ta"], R["da"], docs_for(p), own_doc(p), text_model(p), online, lambda f, s: prog(j, f, s), gem)
                out.update({"createdAt": time.time(), "seconds": round(time.time() - t0), "online": online})
                (sdir(pid) / "reports").mkdir(exist_ok=True)
                ver = time.strftime("%Y%m%d_%H%M%S")
                out["versionId"] = ver
                (sdir(pid) / "reports" / f"{ver}.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")
                j["status"] = "done"
                j["reportVersion"] = ver
                j["notes"] = [f"Primary keyword: {out.get('primary') or '—'} · preferred title: {out.get('preferredTitle') or 'none passed'}"]
            except Exception as e:
                import traceback
                j["status"] = "error"
                j.setdefault("errors", []).append(f"{type(e).__name__}: {e}"[:400])
                (sdir(pid) / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        threading.Thread(target=run, daemon=True).start()
        return j

    @app.post("/api/seo/projects/{pid}/run")
    def seo_run(pid: str, body: dict = Body(default={})):
        return {"job": seo_run_job(pid, bool((body or {}).get("online")))}

    def seo_report_get(pid, version=None):
        reps = sorted((sdir(pid) / "reports").glob("*.json"), reverse=True) if (sdir(pid) / "reports").exists() else []
        if not reps:
            raise HTTPException(404, "No SEO report yet — run the analysis first.")
        f = next((r for r in reps if r.stem == version), None) if version else reps[0]
        if not f:
            raise HTTPException(404, "Report version not found")
        return json.loads(f.read_text(encoding="utf-8"))

    @app.get("/api/seo/projects/{pid}/report")
    def seo_report(pid: str, version: str | None = None):
        return seo_report_get(pid, version)

    @app.post("/api/seo/projects/{pid}/titles/score")
    def seo_score_titles(pid: str, body: dict = Body(...)):
        """Score your own title ideas with the same checks as the tool's options."""
        p = _load(pid)
        rep = seo_report_get(pid)
        R = reports(pid)
        segs = (R["va"] or {}).get("transcript") or []
        narr = " ".join(s.get("text", "") for s in segs)
        ctx = {"primary": rep.get("primary") or "", "secondary": [r["term"] for r in rep["keywords"] if r["role"] == "secondary"],
               "said_nums": tk.spoken_numbers(narr + " " + (p.get("script") or "")),
               "video_stems": {tk.stem(w) for w in tk.content_words(narr + " " + (p.get("script") or "") + " " + (p.get("title") or ""))},
               "niche": None, "thumb": rep["thumbnail"]["text"], "comp_titles": rep.get("compTitles") or []}
        out = []
        for t in (body.get("titles") or [])[:10]:
            t = str(t).strip()[:150]
            if t:
                sc = seo_an.score_title(t, ctx)
                sc["source"] = "Your idea"
                why = policy.lint(t)
                if why:
                    sc["ok"] = False
                    sc["notes"].append(why)
                out.append(sc)
        return {"titles": out}

    @app.get("/api/seo/projects/{pid}/gemini/prompt")
    def seo_gem_prompt(pid: str):
        return {"prompt": seo_an.gemini_prompt(_load(pid), seo_report_get(pid), reports(pid)["va"])}

    @app.post("/api/seo/projects/{pid}/gemini/import")
    def seo_gem_import(pid: str, body: dict = Body(...)):
        text = body.get("text") or ""
        if len(text.strip()) < 20:
            raise HTTPException(400, "Paste the AI's whole answer first.")
        try:
            g = seo_an.gemini_parse(text, seo_report_get(pid), _load(pid), reports(pid)["va"])
        except (ValueError, json.JSONDecodeError) as e:
            raise HTTPException(400, f"Couldn't read the AI's answer: {str(e)[:300]}")
        g["importedAt"] = time.time()
        g["ai"] = str(body.get("ai") or "Gemini") if body.get("ai") in ("ChatGPT", "Claude", "Gemini") else "Gemini"
        (sdir(pid) / "gemini.json").write_text(json.dumps(g, ensure_ascii=False, default=float), encoding="utf-8")
        return g

    @app.delete("/api/seo/projects/{pid}/gemini")
    def seo_gem_del(pid: str):
        (sdir(pid) / "gemini.json").unlink(missing_ok=True)
        return {"ok": True}

    @app.get("/api/seo/projects/{pid}/export")
    def seo_export(pid: str, fmt: str = "txt", version: str | None = None):
        rep = seo_report_get(pid, version)
        name = re.sub(r"[^\w\-]+", "_", _load(pid).get("name") or "video")[:40]
        base = f"seo_package_{name}_{rep.get('versionId', '')}"
        if fmt == "json":
            return _dl(json.dumps(rep, ensure_ascii=False, indent=1, default=float).encode(), base + ".json", "application/json")
        if fmt == "txt":
            pk = rep["package"]
            t = "\n".join(["TITLE", pk["title"], "", "DESCRIPTION", pk["description"], "", "CHAPTERS", rep["chapters"]["paste"] or "(none — see notes)", "",
                           "TAGS", rep["tagsText"], "", "HASHTAGS", " ".join(rep["hashtags"]), "", "THUMBNAIL TEXT", pk["thumbnailText"] or "(none)", "",
                           "FILE NAMES", rep["files"]["video"], rep["files"]["thumbnail"], "", "KEYWORDS"] +
                          [f"- {k['term']} ({k['role']}, {k['intent']} intent) → {', '.join(k['placement'])}" for k in rep["keywords"][:20]] +
                          ["", "CHECKLIST"] + [f"[{'x' if c['done'] else ' '}] {c['item']}" for c in rep["checklist"]] +
                          ["", "REMAINING ISSUES"] + [f"- {i['title']}: {i['explanation']}" for i in rep["issues"]] + ["", rep["disclaimer"]])
            return _dl(t.encode("utf-8"), base + ".txt", "text/plain; charset=utf-8")
        if fmt == "csv":
            return _dl(final.csv_table([{**k, "evidence": "; ".join(k["evidence"]), "placement": "; ".join(k["placement"])} for k in rep["keywords"]],
                                       ["term", "role", "intent", "intentWhy", "inVideo", "evidence", "placement", "volume", "competition"]).encode("utf-8"),
                       base + "_keywords.csv", "text/csv; charset=utf-8")
        raise HTTPException(400, "unknown format")

    # ================================================================ Final Output
    def fdir(pid):
        d = _pdir(pid) / "final"
        d.mkdir(exist_ok=True)
        return d

    def state(pid):
        f = fdir(pid) / "state.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"selections": {}, "decisions": {}, "notes": [], "evidence": [], "analytics": [], "seenIssues": []}

    def save_state(pid, s):
        f = fdir(pid) / "state.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(f)

    def history(pid):
        out = []
        h = _pdir(pid) / "history.jsonl"
        if h.exists():
            for l in h.read_text(encoding="utf-8").splitlines():
                try:
                    out.append(json.loads(l))
                except Exception:
                    pass
        hs = fdir(pid) / "selections.jsonl"
        if hs.exists():
            for l in hs.read_text(encoding="utf-8").splitlines():
                try:
                    x = json.loads(l)
                    x["field"] = "final " + x["field"]
                    out.append(x)
                except Exception:
                    pass
        return sorted(out, key=lambda x: x["at"])

    def build(pid, persist_seen=True):
        p = _load(pid)
        R = reports(pid)
        S = state(pid)
        pj = sorted([j for j in jobs.values() if j.get("projectId") == pid], key=lambda j: -j.get("createdAt", 0))
        st = final.statuses(p, R, pj)
        pkg, conflicts, thumb = final.package(p, R, S)
        try:
            import sched_api
            sr = sched_api.mount.report(pid)
            V = sr["verdict"]
            pkg["schedule"] = {"when": f"{V['times']['local']['day']}s at {V['times']['local']['time']}", "zone": sr["zone"], "utc": f"{V['times']['utc']['day']} {V['times']['utc']['time']} UTC",
                               "next": V["next"], "confidence": V["confidence"], "plan": V["plan"], "avoid": (V.get("avoid") or {}).get("day"),
                               "createdAt": sr["createdAt"], "honest": V["honest"], "chosen": (S.get("selections") or {}).get("publishAt")}
        except Exception:
            pkg["schedule"] = None
        issues = final.collect_issues(p, R, pkg["thumbnail"]["id"])
        rep_at = {"Video Analyzer": (R["va"] or {}).get("createdAt"), "Thumbnail Analyzer": (R["ta"] or {}).get("createdAt"),
                  "Description Analyzer": (R["da"] or {}).get("createdAt"), "SEO Analyzer": (R["seo"] or {}).get("createdAt")}
        for i in issues:
            i["_reportAt"] = max((rep_at.get(a) or 0) for a in i["analyzers"])
        verified = final.apply_decisions(issues, S.get("decisions") or {}, set(S.get("seenIssues") or []))
        if persist_seen:
            S["seenIssues"] = sorted(set(S.get("seenIssues") or []) | {i["id"] for i in issues})
            save_state(pid, S)
        pol = final.consolidated_policy(R, pkg["thumbnail"]["id"])
        checks, matrix, cons_f = final.consistency(p, R, pkg)
        ready = final.readiness(st, issues, pol, checks, R, conflicts)
        docs = docs_for(p)
        meta = [{"channel": (d.get("channel") or {}).get("title") or d["key"], "videos": len(d.get("videos") or []), "collected": d.get("scrapedAt"),
                 "medianViews": next((c.get("medianViews") for c in ((R["seo"] or {}).get("competitors") or {}).get("perChannel", []) if c.get("key") == d["key"]), None),
                 "uploadsPerMonth": next((c.get("uploadsPerMonth") for c in ((R["seo"] or {}).get("competitors") or {}).get("perChannel", []) if c.get("key") == d["key"]), None)}
                for d in docs]
        va = R["va"] or {}
        coverage = (va.get("coverage") or []) + [{"module": "Thumbnails", "status": "complete" if R["ta"] else "not assessed", "detail": f"{len((R['ta'] or {}).get('options') or [])} options"},
                                                 {"module": "Description", "status": "complete" if R["da"] else "not assessed", "detail": ""},
                                                 {"module": "SEO package", "status": "complete" if R["seo"] else "not assessed", "detail": ""}]
        missing = []
        for k, lbl in (("title", "title"), ("script", "script"), ("description", "description")):
            if not (p.get(k) or "").strip():
                missing.append(lbl)
        if not (p.get("video") or {}).get("path"):
            missing.append("video file")
        if not docs:
            missing.append("reference channels")
        summary = {"id": pid, "name": p.get("name"), "title": p.get("title"), "channel": (own_doc(p) or {}).get("channel", {}).get("title") if p.get("ownKey") else None,
                   "niche": (p.get("ctx") or {}).get("niche"), "audience": (p.get("ctx") or {}).get("audience"),
                   "video": pkg["video"], "thumbnail": pkg["thumbnail"]["name"], "references": [m["channel"] for m in meta], "mode": (p.get("refs") or {}).get("mode"),
                   "analysedAt": max([x["createdAt"] for x in st.values() if x.get("createdAt")] or [0]) or None, "missingInputs": missing}
        return {"summary": summary, "analyzers": st, "readiness": ready, "package": pkg, "conflicts": conflicts, "consistency": checks, "keywordMatrix": matrix,
                "consistencyIssues": cons_f, "issues": issues, "verified": verified, "policy": pol, "competitors": final.competitor_evidence(R, meta), "coverage": coverage,
                "history": history(pid), "notes": S.get("notes") or [], "evidence": S.get("evidence") or [], "analytics": S.get("analytics") or [],
                "selections": S.get("selections") or {}, "checklist": checklist(R, pkg, ready, conflicts, issues),
                "comparison": {"description": {"original": p.get("description") or "", "final": pkg["description"]["value"]},
                               "title": {"original": p.get("title") or "", "final": pkg["title"]["value"]}},
                "markers": [{"t": i["target"]["start"], "end": i["target"].get("end"), "title": i["title"], "priority": i["priority"], "id": i["id"]}
                            for i in issues if i["target"]["kind"] == "time" and i["target"].get("start") is not None],
                "upload": final.txt_upload(pkg), "hasVideo": bool((p.get("video") or {}).get("path"))}

    def checklist(R, pkg, ready, conflicts, issues):
        c = []
        for s in ("va", "ta", "da", "seo"):
            pass
        c.append({"item": "Fix or decide every Blocking issue", "done": not any(i["priority"] == "Blocking" and i["decision"] == "open" for i in issues)})
        c.append({"item": "Resolve conflicting recommendations", "done": not conflicts})
        c.append({"item": "Choose the thumbnail", "done": bool(pkg["thumbnail"]["id"]) and not pkg["thumbnail"]["noneRecommended"]})
        c.append({"item": "Choose a publish time (Upload Schedule)", "done": bool(pkg.get("schedule"))})
        c.append({"item": "Re-check anything outdated", "done": not any("outdated" in r or "failed" in r for r in ready["reasonsBy"][final.INCOMPLETE])})
        c += [{"item": x["item"], "done": x["done"]} for x in ((R["seo"] or {}).get("checklist") or [])]
        return c

    @app.get("/api/final/projects")
    def final_list():
        """Every project with its readiness — reviewed side by side, never mixed."""
        out = []
        for d in sorted(store.DATA.joinpath("projects").glob("*/project.json"), key=lambda f: -f.stat().st_mtime) if store.DATA.joinpath("projects").exists() else []:
            pid = d.parent.name
            try:
                F = build(pid, persist_seen=False)
                out.append({"id": pid, "name": F["summary"]["name"], "title": F["summary"]["title"], "status": F["readiness"]["status"],
                            "blocking": sum(1 for i in F["issues"] if i["priority"] == "Blocking" and i["decision"] == "open"),
                            "analyzers": {k: v["status"] for k, v in F["analyzers"].items()}})
            except Exception as e:
                out.append({"id": pid, "name": pid, "status": "error", "error": str(e)[:200]})
        return {"projects": out}

    @app.get("/api/final/projects/{pid}")
    def final_get(pid: str):
        return build(pid)

    @app.post("/api/final/projects/{pid}/select")
    def final_select(pid: str, body: dict = Body(...)):
        """Your choice for a package item. Never replaced by the tool; every change is kept in the history."""
        field = body.get("field")
        if field not in ("title", "thumbnail", "description", "chapters", "tags", "hashtags", "titleConfirmed", "publishAt"):
            raise HTTPException(400, "unknown field")
        S = state(pid)
        val = body.get("value")
        R = reports(pid)
        if field == "description" and val == "__revised__":
            val = desc_an.assemble(R["da"], {}) if R["da"] else None
        elif field == "description" and val == "__original__":
            val = _load(pid).get("description") or ""
        elif field == "chapters" and val in ("__verified__", "__description__"):
            if val == "__description__":
                cur = S["selections"].get("description") or _load(pid).get("description") or ""
                val = desc_an.chapters_text([{"time": c["time"], "title": c["title"]} for c in desc_an.parse_chapters(cur)])
            else:
                lst = ((R["seo"] or {}).get("chapters") or {}).get("list") or (((R["da"] or {}).get("chapters") or {}).get("suggested") or {}).get("chapters") or []
                val = desc_an.chapters_text(lst)
                # keep the description in step: replace its chapter lines with the verified ones
                cur = S["selections"].get("description")
                if cur is None:
                    cur = desc_an.assemble(R["da"], {}) if R["da"] else (_load(pid).get("description") or "")
                S["selections"]["description"] = _replace_chapters(cur, val)
        if field == "tags" and isinstance(val, str):
            val = [t.strip() for t in re.split(r"[,\n]", val) if t.strip()]
        if field == "hashtags" and isinstance(val, str):
            val = [("#" + h.lstrip("#")) for h in re.split(r"[\s,]+", val) if h.strip("#")]
        if field == "title" and val:
            S["selections"]["titleConfirmed"] = True
        if val is None:
            S["selections"].pop(field, None)
        else:
            S["selections"][field] = val
        save_state(pid, S)
        with open(fdir(pid) / "selections.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.time(), "field": field, "value": val}, ensure_ascii=False) + "\n")
        if body.get("applyToProject") and field in ("title", "description", "tags"):
            p = _load(pid)
            if json.dumps(p.get(field)) != json.dumps(val):
                p.setdefault("changed", {})[field] = time.time()
                _hist(pid, field, p.get(field), val)
                p[field] = val
                _save(p)
        return build(pid)

    def _hist(pid, field, old, new):
        with open(_pdir(pid) / "history.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.time(), "field": field, "old": old, "value": new}, ensure_ascii=False) + "\n")

    @app.post("/api/final/projects/{pid}/issues/{iid}")
    def final_issue(pid: str, iid: str, body: dict = Body(...)):
        S = state(pid)
        d = S["decisions"].get(iid) or {}
        if body.get("status") in ("open", "corrected", "disputed", "accepted"):
            d["status"] = body["status"]
            d["at"] = time.time()
        if "note" in body:
            d["note"] = str(body["note"])[:2000]
        if body.get("evidence"):
            d.setdefault("evidence", []).append({"at": time.time(), "text": str(body["evidence"])[:2000]})
        if body.get("title"):
            d["title"] = str(body["title"])[:200]
        S["decisions"][iid] = d
        save_state(pid, S)
        return {"ok": True, "decision": d}

    @app.post("/api/final/projects/{pid}/notes")
    def final_note(pid: str, body: dict = Body(...)):
        S = state(pid)
        kind = "evidence" if body.get("kind") == "evidence" else "notes"
        if body.get("delete") is not None:
            S[kind] = [n for n in S[kind] if n.get("id") != body["delete"]]
        elif (body.get("text") or "").strip():
            S[kind].append({"id": final.iid(time.time(), body["text"]), "at": time.time(), "text": str(body["text"])[:4000],
                            "author": str(body.get("author") or "")[:60], "link": str(body.get("link") or "")[:500]})
        save_state(pid, S)
        return {"notes": S["notes"], "evidence": S["evidence"]}

    @app.post("/api/final/projects/{pid}/links")
    def final_links(pid: str):
        F = build(pid, persist_seen=False)
        return {"links": final.check_links(F["package"]["description"]["value"])}

    @app.post("/api/final/projects/{pid}/analytics")
    def final_analytics(pid: str, body: dict = Body(...)):
        """Import your own YouTube Studio export (CSV) after publishing, to compare with what was recommended."""
        import csv
        import io
        text = body.get("text") or ""
        rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
        if not rows:
            raise HTTPException(400, "Paste or upload the CSV exported from YouTube Studio → Analytics → Advanced mode → Export.")
        F = build(pid, persist_seen=False)
        t_ = (F["package"]["title"]["value"] or "").lower()
        keep = []
        for r in rows:
            title = (r.get("Video title") or r.get("Title") or r.get("Content") or "").strip()
            if title.lower() == "total":
                continue
            keep.append({"title": title, "views": r.get("Views"), "impressions": r.get("Impressions"),
                         "ctr": r.get("Impressions click-through rate (%)"), "avd": r.get("Average view duration"),
                         "watchHours": r.get("Watch time (hours)"), "matchesThisVideo": bool(title) and title.lower() == t_})
        S = state(pid)
        S["analytics"].append({"at": time.time(), "rows": keep[:200], "packageTitle": F["package"]["title"]["value"],
                               "thumbnail": F["package"]["thumbnail"]["name"], "primaryKeyword": next((k["term"] for k in F["package"]["keywords"] if k["role"] == "primary"), None)})
        save_state(pid, S)
        return {"analytics": S["analytics"]}

    @app.post("/api/final/projects/{pid}/recheck")
    def final_recheck(pid: str, request: Request, body: dict = Body(...)):
        """Re-run only what's needed (in order): video → thumbnails → description → SEO. Finished checks are not repeated."""
        which = [k for k in ("va", "ta", "da", "seo") if k in (body.get("analyzers") or [])]
        from analyzer import lite
        lite_note = None
        if lite.ON and "va" in which:
            which.remove("va")
            lite_note = "Lite mode: re-check the video yourself on the Video Analyzer page (Analyse with AI → paste Gemini's new answer)."
            if not which:
                raise HTTPException(400, lite_note)
        if not which:
            raise HTTPException(400, "Nothing to re-check.")
        if busy(pid, "final_recheck"):
            raise HTTPException(400, "A re-check is already running.")
        base = str(request.base_url).rstrip("/")
        j = new_job("final_recheck", projectId=pid, name=_load(pid).get("name"))
        prog(j, 0, "Starting")
        if lite_note:
            j["notes"] = [lite_note]
        urls = {"va": f"/api/va/projects/{pid}/run", "ta": f"/api/ta/projects/{pid}/run", "da": f"/api/da/projects/{pid}/run", "seo": f"/api/seo/projects/{pid}/run"}

        def run():
            j["status"] = "running"
            try:
                for n, k in enumerate(which):
                    if j["status"] == "cancelled":
                        return
                    prog(j, n / len(which), f"Re-checking: {final.NAMES[k]}")
                    req = urllib.request.Request(base + urls[k], data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
                    try:
                        r = json.loads(urllib.request.urlopen(req, timeout=60).read())
                    except urllib.error.HTTPError as e:
                        msg = json.loads(e.read() or b"{}").get("detail")
                        j.setdefault("errors", []).append(f"{final.NAMES[k]}: {msg}")
                        continue
                    sub = r["job"]["id"]
                    while True:
                        time.sleep(1)
                        sj = jobs.get(sub)
                        if not sj or sj["status"] in ("done", "error", "cancelled"):
                            if sj and sj["status"] == "error":
                                j.setdefault("errors", []).append(f"{final.NAMES[k]}: " + "; ".join(sj.get("errors") or []))
                            break
                        if j["status"] == "cancelled":
                            sj["status"] = "cancelled"
                            return
                        pr = (sj.get("progress") or {}).get("analysis") or (sj.get("progress") or {}).get("video") or {}
                        if pr.get("total"):
                            prog(j, (n + (pr.get("done") or 0) / pr["total"]) / len(which), f"Re-checking: {final.NAMES[k]} — {pr.get('stage', '')}")
                j["status"] = "error" if j.get("errors") else "done"
            except Exception as e:
                j["status"] = "error"
                j.setdefault("errors", []).append(str(e)[:300])
        threading.Thread(target=run, daemon=True).start()
        return {"job": j}

    # ---------------------------------------------------------------- exports
    @app.get("/api/final/projects/{pid}/export")
    def final_export(pid: str, fmt: str = "pdf", table: str = "issues", video: int = 0):
        F = build(pid, persist_seen=False)
        p = _load(pid)
        name = re.sub(r"[^\w\-]+", "_", p.get("name") or "video")[:40]
        ver = time.strftime("%Y%m%d_%H%M%S")
        F["exportVersion"] = ver
        status = re.sub(r"\W+", "_", F["readiness"]["status"]).strip("_").lower()
        base = f"{name}_{status}_{ver}"
        R = reports(pid)
        segs = (R["va"] or {}).get("transcript") or []
        if fmt == "pdf":
            return _dl(final.pdf(F), base + ".pdf", "application/pdf")
        if fmt == "xlsx":
            return _dl(final.xlsx(F), base + ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if fmt == "csv":
            T = final.tables(F)
            if table not in T:
                raise HTTPException(400, "unknown table")
            return _dl(T[table].encode("utf-8"), f"{base}_{table}.csv", "text/csv; charset=utf-8")
        if fmt == "json":
            return _dl(json.dumps(F, ensure_ascii=False, indent=1, default=float).encode(), base + ".json", "application/json")
        if fmt == "txt":
            return _dl(F["upload"].encode("utf-8"), base + "_upload.txt", "text/plain; charset=utf-8")
        if fmt in ("srt", "vtt"):
            if not segs:
                raise HTTPException(404, "No caption timing available — run the Video Analyzer first.")
            return _dl(report_export.subtitles(segs, fmt).encode("utf-8"), f"{base}.{fmt}", "text/plain; charset=utf-8")
        if fmt == "zip":
            folder = EXPORTS / name / ver
            folder.mkdir(parents=True, exist_ok=True)
            zpath = folder / f"{base}.zip"
            root = f"{name}/{ver}"
            with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
                pk = F["package"]
                z.writestr(f"{root}/upload/title.txt", pk["title"]["value"] + "\n")
                z.writestr(f"{root}/upload/description.txt", pk["description"]["value"])
                z.writestr(f"{root}/upload/chapters.txt", (pk["chapters"]["value"] or "") + "\n")
                z.writestr(f"{root}/upload/tags.txt", pk["tags"]["text"] + "\n")
                z.writestr(f"{root}/upload/hashtags.txt", " ".join(pk["hashtags"]["value"]) + "\n")
                z.writestr(f"{root}/upload/upload_details.txt", F["upload"])
                if pk["thumbnail"]["id"]:
                    o = next((x for x in json.loads((_pdir(pid) / "thumbs" / "options.json").read_text(encoding="utf-8")) if x["id"] == pk["thumbnail"]["id"]), None)
                    if o and (_pdir(pid) / "thumbs" / o["file"]).exists():
                        ext = Path(o["file"]).suffix
                        z.write(_pdir(pid) / "thumbs" / o["file"], f"{root}/upload/{Path(pk['thumbnail']['suggestedName']).stem}{ext}")
                if segs:
                    z.writestr(f"{root}/upload/captions.srt", report_export.subtitles(segs, "srt"))
                    z.writestr(f"{root}/upload/captions.vtt", report_export.subtitles(segs, "vtt"))
                z.writestr(f"{root}/reports/final_report.pdf", final.pdf(F))
                z.writestr(f"{root}/reports/final_report.xlsx", final.xlsx(F))
                z.writestr(f"{root}/reports/final_results.json", json.dumps(F, ensure_ascii=False, indent=1, default=float))
                for k, v in final.tables(F).items():
                    z.writestr(f"{root}/reports/csv/{k}.csv", v)
                z.writestr(f"{root}/README.txt",
                           f"Status: {F['readiness']['status']} — {F['readiness']['meaning']}\n{F['readiness']['note']}\n\n"
                           + ("Unresolved:\n" + "\n".join("- " + r for r in F["readiness"]["reasons"]) + "\n\n" if F["readiness"]["reasons"] else "")
                           + "upload/  — title, description, chapters, tags, hashtags, thumbnail, captions\nreports/ — PDF, XLSX, JSON and CSV tables\n"
                           + ("video/   — the reviewed ORIGINAL video (the tool doesn't edit video; see the report for corrections)\n" if video else ""))
                vp = (p.get("video") or {}).get("path")
                if video and vp and Path(vp).exists():
                    z.write(vp, f"{root}/video/reviewed_original_{pk['video']['suggestedName']}", compress_type=zipfile.ZIP_STORED)
            return FileResponse(zpath, filename=zpath.name, media_type="application/zip")
        raise HTTPException(400, "unknown format")


def _replace_chapters(desc, chapters_text):
    lines = desc.replace("\r", "").split("\n")
    out, at = [], None
    for l in lines:
        k = desc_an.line_kind(l)
        if k == "chapter" or (k == "heading" and re.match(r"^\s*(chapters?|timestamps?)\b", l, re.I)):
            if at is None:
                at = len(out)
            continue
        out.append(l)
    block = ["Chapters:"] + chapters_text.split("\n")
    if at is None:
        at = next((i for i, l in enumerate(out) if i > 0 and not l.strip()), len(out))
        block = [""] + block
    out = out[:at] + block + out[at:]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


def _dl(data, filename, mime):
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
