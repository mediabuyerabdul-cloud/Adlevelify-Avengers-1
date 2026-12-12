"""HTTP API for Phase 2 pages 2 & 3 — Thumbnail Analyzer and Description Analyzer.

Both work on the Video Analyzer's projects (one project = one video), so the title, script, finished video,
reference channels and "about this video" answers are entered once and shared by all three pages."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

from fastapi import Body, HTTPException, Request
from fastapi.responses import FileResponse, Response

import store
import thumbs as thumbdl
from analyzer import ai, desc_an, gemini_more, lite, ocr, policy, textocr, thumbfeat, thumbs_an
from analyzer import textkit as tk

FEAT = store.DATA / "thumbfeat"
FEAT.mkdir(parents=True, exist_ok=True)
FEAT_VER = 4
_lock = threading.Lock()


def mount(app, new_job, jobs, settings, va):
    """va: helpers from va_api (_pdir, _load, _save, _report)."""
    _pdir, _load, _save, _va_report = va["pdir"], va["load"], va["save"], va["report"]

    def latest_va(pid):
        try:
            return _va_report(pid, None)
        except HTTPException:
            return None

    def busy(pid, kind):
        return next((j for j in jobs.values() if j.get("projectId") == pid and j["type"] == kind and j["status"] in ("pending", "running")), None)

    def docs_for(p):
        keys = list(dict.fromkeys(((p.get("refs") or {}).get("keys") or [])))
        out = []
        for k in keys:
            try:
                d = store.load(k)
                d["key"] = k
                out.append(d)
            except Exception:
                pass
        return out

    def own_doc(p):
        if not p.get("ownKey"):
            return None
        try:
            return store.load(p["ownKey"])
        except Exception:
            return None

    # ================================================================ Thumbnail Analyzer
    def _touch(pid, field):
        p = _load(pid)
        p.setdefault("changed", {})[field] = time.time()
        _save(p)

    def tdir(pid):
        d = _pdir(pid) / "thumbs"
        d.mkdir(exist_ok=True)
        return d

    def options(pid):
        f = tdir(pid) / "options.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

    def save_options(pid, opts):
        (tdir(pid) / "options.json").write_text(json.dumps(opts, ensure_ascii=False), encoding="utf-8")

    @app.get("/api/ta/projects/{pid}")
    def ta_state(pid: str):
        p = _load(pid)
        reps = sorted((tdir(pid) / "reports").glob("*.json"), reverse=True) if (tdir(pid) / "reports").exists() else []
        g = tdir(pid) / "gemini.json"
        return {"project": {k: p.get(k) for k in ("id", "name", "title", "script", "refs", "ownKey", "ctx", "settings", "video")},
                "options": options(pid), "reports": [r.stem for r in reps], "hasVideoReport": latest_va(pid) is not None,
                "gemini": json.loads(g.read_text(encoding="utf-8")) if g.exists() else None,
                "ocr": textocr.engine(), "faces": thumbfeat._detector()}

    @app.post("/api/ta/projects/{pid}/thumbs")
    async def ta_upload(pid: str, request: Request, name: str = "thumbnail.jpg"):
        opts = options(pid)
        if len(opts) >= 10:
            raise HTTPException(400, "Up to 10 thumbnail options per video.")
        ext = Path(name).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
            raise HTTPException(400, "Use a JPG, PNG or WebP image.")
        data = await request.body()
        if len(data) > 25 * 1024 * 1024:
            raise HTTPException(413, "Image is larger than 25 MB")
        tid = uuid.uuid4().hex[:8]
        f = tdir(pid) / f"{tid}{ext}"
        f.write_bytes(data)
        try:
            from PIL import Image
            with Image.open(f) as im:
                w, h = im.size
                if im.mode not in ("RGB", "L"):
                    im.convert("RGB").save(tdir(pid) / f"{tid}.png")
                    f.unlink()
                    f = tdir(pid) / f"{tid}.png"
        except Exception:
            f.unlink(missing_ok=True)
            raise HTTPException(400, "That file isn't a readable image.")
        safe = re.sub(r"[^\w.\- ]", "_", Path(name).stem)[:60] or "Thumbnail"
        opts.append({"id": tid, "name": safe, "file": f.name, "width": w, "height": h, "selected": False, "addedAt": time.time()})
        save_options(pid, opts)
        _touch(pid, "thumbs")
        return {"options": opts}

    @app.post("/api/ta/projects/{pid}/thumbs/{tid}")
    def ta_edit(pid: str, tid: str, body: dict = Body(...)):
        opts = options(pid)
        o = next((x for x in opts if x["id"] == tid), None)
        if not o:
            raise HTTPException(404, "Thumbnail not found")
        if "name" in body:
            o["name"] = str(body["name"])[:60] or o["name"]
        if body.get("selected") is not None:
            for x in opts:
                x["selected"] = bool(body["selected"]) and x["id"] == tid
        save_options(pid, opts)
        return {"options": opts}

    @app.delete("/api/ta/projects/{pid}/thumbs/{tid}")
    def ta_del(pid: str, tid: str):
        opts = options(pid)
        o = next((x for x in opts if x["id"] == tid), None)
        if o:
            (tdir(pid) / o["file"]).unlink(missing_ok=True)
            opts = [x for x in opts if x["id"] != tid]
            save_options(pid, opts)
            _touch(pid, "thumbs")
        return {"options": opts}

    @app.get("/api/ta/projects/{pid}/img/{tid}")
    def ta_img(pid: str, tid: str):
        o = next((x for x in options(pid) if x["id"] == tid), None)
        if not o:
            raise HTTPException(404, "not found")
        return FileResponse(tdir(pid) / o["file"], headers={"Cache-Control": "no-cache"})

    @app.get("/api/ta/comp/{vid}")
    def ta_comp_img(vid: str):
        if not re.fullmatch(r"[\w-]{3,20}", vid):
            raise HTTPException(400, "bad id")
        for n in thumbdl.ORDER:
            f = store.THUMBS / f"{vid}_{n}.jpg"
            if f.exists():
                return FileResponse(f, headers={"Cache-Control": "max-age=86400"})
        raise HTTPException(404, "not downloaded")

    def comp_feature(vid, spell=None):
        """Measure one competitor thumbnail once (cached on disk by video id)."""
        cf = FEAT / f"{vid}.json"
        if cf.exists():
            try:
                d = json.loads(cf.read_text(encoding="utf-8"))
                if d.get("_v") == FEAT_VER:
                    return d
            except Exception:
                pass
        path = thumbdl.fetch(vid)
        if not path:
            return None
        f = thumbfeat.analyse(path, mobile=False)
        f["_v"] = FEAT_VER
        f["_file"] = path.name
        cf.write_text(json.dumps(f, default=float), encoding="utf-8")
        return f

    def collect_comp(p, j, frac0, frac1):
        docs = docs_for(p)
        if not docs:
            return None
        picks = thumbs_an.pick_videos(docs, per_channel=20 if lite.ON else 60)
        rows = []
        from concurrent.futures import ThreadPoolExecutor
        todo = [r for r in picks if r.get("videoId")]

        def one(r):
            try:
                return r, comp_feature(r["videoId"])
            except Exception:
                return r, None
        with ThreadPoolExecutor(max_workers=ocr.WORKERS) as ex:
            for n, (r, f) in enumerate(ex.map(one, todo)):
                if j["status"] == "cancelled":
                    ex.shutdown(cancel_futures=True)
                    return None
                if f:
                    rows.append({"channel": r["channel"], "videoId": r["videoId"], "title": r["title"], "views": r["views"], "outlier": r["outlier"],
                                 "vec": thumbs_an.vector(f, r["title"]), "text": (f.get("text") or {}).get("text") or "", "phash": f.get("phash"),
                                 "grid": f.get("grid"), "palette": f.get("palette")})
                prog(j, frac0 + (frac1 - frac0) * (n + 1) / max(1, len(todo)), f"Reference thumbnails {n + 1}/{len(todo)} (download + measure, cached)")
        return {"rows": rows, "model": thumbs_an.niche_model(rows), "requested": len(todo), "channels": [(d.get("channel") or {}).get("title") or d["key"] for d in docs]}

    def collect_own(p, j):
        d = own_doc(p)
        if not d:
            return None
        vids = [v for v in d.get("videos", []) if not v.get("isShort") and v.get("videoId")][:20 if lite.ON else 40]
        out = []
        for v in vids:
            try:
                f = comp_feature(v["videoId"])
            except Exception:
                f = None
            if f:
                out.append({"title": v.get("title"), "phash": f.get("phash"), "grid": f.get("grid"), "text": (f.get("text") or {}).get("text") or ""})
        return out

    def shot_sigs(rep):
        if not rep:
            return []
        seen, out = set(), []
        for s in rep.get("shots") or []:
            k = s.get("key")
            if not k or s.get("blank") or k in seen or not Path(k).exists():
                continue
            seen.add(k)
            try:
                out.append((s, thumbfeat.grid_sig(k)))
            except Exception:
                pass
        return out

    def ai_frames(pid):
        f = _pdir(pid) / "cache" / "ai_frames.json"
        try:
            return json.loads(f.read_text(encoding="utf-8")).get("v") or []
        except Exception:
            return []

    def build_out(p, feats, rep_va, comp, own, answers, sigs, model_text, vision, t0, frames=()):
        res = thumbs_an.analyse(p, feats, rep_va, comp, own, answers, list(frames), sigs, model_text)
        ideas = thumbs_an.shared_suggestions(p, rep_va, comp, res, model_text)
        return {"createdAt": time.time(), "seconds": round(time.time() - t0), "title": p.get("title"), "options": res, "textIdeas": ideas,
                "verdict": thumbs_an.verdict(res), "disclaimer": thumbs_an.DISCLAIMER,
                "niche": {"observations": thumbs_an.observations((comp or {}).get("model")),
                          "threshold": ((comp or {}).get("model") or {}).get("threshold"),
                          "nTop": ((comp or {}).get("model") or {}).get("nTop"), "nRest": ((comp or {}).get("model") or {}).get("nRest"),
                          "measured": len((comp or {}).get("rows") or []), "requested": (comp or {}).get("requested"),
                          "channels": (comp or {}).get("channels") or [],
                          "examples": [{k: r[k] for k in ("videoId", "title", "channel", "views", "outlier", "text")} for r in
                                       sorted((comp or {}).get("rows") or [], key=lambda r: -r["outlier"])[:8]]} if comp else None,
                "coverage": {"video": rep_va is not None, "frames": len(sigs), "competitors": len((comp or {}).get("rows") or []),
                             "own": None if own is None else len(own), "vision": vision, "text": model_text, "ocr": textocr.engine(),
                             "faces": thumbfeat._detector()},
                "appeal": policy.appeal_info()}

    def lite_reapply(pid, p, out, feats, rep_va, comp, own, sigs, t0, g=None):
        """Lite mode: the outside AI's reading of each thumbnail (text, faces, defects, curiosity) replaces the local text reader,
        face detector and vision model, then everything is scored again with the same rules as the full version."""
        if g is None:
            gf = tdir(pid) / "gemini.json"
            g = json.loads(gf.read_text(encoding="utf-8")) if gf.exists() else None
        raw = {t["id"]: t.get("raw") for t in (g or {}).get("thumbnails") or [] if t.get("raw")}
        ids = [o["id"] for o in feats]
        if not raw or not any(i in raw for i in ids):
            out["lite"] = {"ai": None, "applied": [], "pending": ids}
            out["verdict"] = {"recommended": None, "pendingAI": True,
                              "text": "Next step: let ChatGPT or Claude read the thumbnails (Outside AI tab) — the ranking is only final after that.",
                              "why": ["Lite mode measures only light picture properties on this PC (brightness, contrast, colour, layout). "
                                      "Text, faces, readability on phones and visual defects come from your outside AI."]}
            return out
        feats2, answers = [], {}
        for o in feats:
            f = json.loads(json.dumps(o["feat"], default=float))
            r = raw.get(o["id"])
            if r:
                f["text"] = lite.feat_text_from_ai(r)
                f["faces"] = lite.faces_from_ai(r)
                answers[o["id"]] = lite.ai_answer_for(r)
            feats2.append({**o, "feat": f})
        out2 = build_out(p, feats2, rep_va, comp, own, answers, sigs, None, (g or {}).get("ai"), t0)
        out2["lite"] = {"ai": (g or {}).get("ai"), "applied": [i for i in ids if i in raw], "pending": [i for i in ids if i not in raw]}
        if out2["lite"]["pending"]:
            names = [o["name"] for o in feats if o["id"] in out2["lite"]["pending"]]
            out2["verdict"]["why"] = out2["verdict"].get("why", []) + [f"Not read by the outside AI yet: {', '.join(names)} — copy the prompt again so every option is included."]
        return out2

    def prog(j, frac, label):
        j["progress"] = {"analysis": {"stage": label, "done": round(frac * 100, 1), "total": 100}}

    @app.post("/api/ta/projects/{pid}/run")
    def ta_run(pid: str):
        p = _load(pid)
        opts = options(pid)
        if not opts:
            raise HTTPException(400, "Add at least one thumbnail option first.")
        if busy(pid, "thumb_analyze"):
            raise HTTPException(400, "Already running.")
        j = new_job("thumb_analyze", projectId=pid, name=p.get("name"))
        prog(j, 0, "Waiting for another analysis to finish" if _lock.locked() else "Starting")

        def run():
            with _lock:
                if j["status"] == "cancelled":
                    return
                j["status"] = "running"
                t0 = time.time()
                try:
                    rep_va = latest_va(pid)
                    known = (p.get("script") or "").split() + (p.get("title") or "").split() + list(p.get("tags") or [])
                    spell = ocr._spellchecker(known)
                    work = tdir(pid) / "work"
                    feats = []
                    for n, o in enumerate(opts):
                        prog(j, 0.02 + 0.13 * n / len(opts), f"Measuring your thumbnails ({n + 1}/{len(opts)})")
                        path = tdir(pid) / o["file"]
                        if not path.exists():
                            continue                       # removed while waiting to start
                        f = thumbfeat.analyse(path, work, mobile=True, spell=spell, known=known)
                        feats.append({**o, "path": str(path), "feat": json.loads(json.dumps(f, default=float))})
                    comp = collect_comp(p, j, 0.15, 0.6)
                    if j["status"] == "cancelled":
                        return
                    prog(j, 0.6, "Your earlier thumbnails")
                    own = collect_own(p, j)
                    prog(j, 0.65, "Matching thumbnails against the video's frames")
                    sigs = shot_sigs(rep_va)
                    aic = (p.get("settings") or {}).get("ai") or {}
                    answers, model_text, vision = {}, None, None
                    if aic.get("enabled", True):
                        mods = ai.models()
                        if mods:
                            vision = ai.pick_vision(mods, aic.get("vision"))
                            model_text = aic.get("text") or next((m for m in mods if not ai.is_vision(m)), None)
                            if vision:
                                for n, o in enumerate(feats):
                                    if j["status"] == "cancelled":
                                        return
                                    prog(j, 0.7 + 0.2 * n / len(feats), f"Local AI looking at thumbnail {n + 1}/{len(feats)} ({vision})")
                                    answers[o["id"]] = thumbs_an.ai_look(vision, o["path"], p.get("title"))
                    prog(j, 0.92, "Scoring, alignment & policy checks")
                    current = {o["id"]: o for o in options(pid)}           # options removed or renamed during the run
                    feats = [{**o, "name": current[o["id"]]["name"], "selected": current[o["id"]].get("selected")} for o in feats
                             if o["id"] in current and Path(o["path"]).exists()]
                    if not feats:
                        raise RuntimeError("All thumbnail options were removed during the analysis.")
                    prog(j, 0.95, "Scoring" + (f" + new thumbnail text ideas (local AI: {model_text})" if model_text else ""))
                    out = build_out(p, feats, rep_va, comp, own, answers, sigs, model_text, vision, t0, ai_frames(pid))
                    if lite.ON:
                        (tdir(pid) / "lite_ctx.json").write_text(json.dumps({"comp": comp, "own": own}, default=float), encoding="utf-8")
                        out = lite_reapply(pid, p, out, feats, rep_va, comp, own, sigs, t0)
                    (tdir(pid) / "reports").mkdir(exist_ok=True)
                    ver = time.strftime("%Y%m%d_%H%M%S")
                    out["versionId"] = ver
                    (tdir(pid) / "reports" / f"{ver}.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")
                    j["status"] = "done"
                    j["reportVersion"] = ver
                    j["notes"] = [out["verdict"]["text"]]
                except Exception as e:
                    import traceback
                    j["status"] = "error"
                    j.setdefault("errors", []).append(f"{type(e).__name__}: {e}"[:400])
                    (tdir(pid) / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        threading.Thread(target=run, daemon=True).start()
        return {"job": j}

    def ta_report_get(pid, version=None):
        reps = sorted((tdir(pid) / "reports").glob("*.json"), reverse=True) if (tdir(pid) / "reports").exists() else []
        if not reps:
            raise HTTPException(404, "No thumbnail report yet — run the analysis first.")
        f = next((r for r in reps if r.stem == version), None) if version else reps[0]
        if not f:
            raise HTTPException(404, "Report version not found")
        return json.loads(f.read_text(encoding="utf-8"))

    @app.get("/api/ta/projects/{pid}/report")
    def ta_report(pid: str, version: str | None = None):
        return ta_report_get(pid, version)

    @app.get("/api/ta/projects/{pid}/gemini/prompt")
    def ta_gem_prompt(pid: str):
        p = _load(pid)
        rep = ta_report_get(pid)
        return {"prompt": gemini_more.thumb_prompt(p, rep, latest_va(pid)), "order": [o["name"] for o in gemini_more.thumb_order(rep)]}

    @app.post("/api/ta/projects/{pid}/gemini/import")
    def ta_gem_import(pid: str, body: dict = Body(...)):
        text = body.get("text") or ""
        if len(text.strip()) < 20:
            raise HTTPException(400, "Paste the AI's whole answer first.")
        p = _load(pid)
        rep = ta_report_get(pid)
        try:
            g = gemini_more.thumb_parse(text, rep, p, latest_va(pid), _ai_name(body))
        except (ValueError, json.JSONDecodeError) as e:
            raise HTTPException(400, f"Couldn't read the AI's answer: {str(e)[:300]}")
        g.update({"importedAt": time.time(), "reportVersion": rep.get("versionId"), "ai": _ai_name(body)})
        if lite.ON:
            cur = {o["id"]: o for o in options(pid)}
            feats = [{"id": o["id"], "name": cur[o["id"]]["name"], "selected": cur[o["id"]].get("selected"), "path": str(tdir(pid) / cur[o["id"]]["file"]),
                      "feat": o["features"]} for o in rep["options"] if o["id"] in cur and (tdir(pid) / cur[o["id"]]["file"]).exists()]
            try:
                ctx = json.loads((tdir(pid) / "lite_ctx.json").read_text(encoding="utf-8"))
            except Exception:
                ctx = {}
            out = lite_reapply(pid, p, {}, feats, latest_va(pid), ctx.get("comp"), ctx.get("own"), [], time.time(), g)
            ver = time.strftime("%Y%m%d_%H%M%S")
            while (tdir(pid) / "reports" / f"{ver}.json").exists():
                time.sleep(1); ver = time.strftime("%Y%m%d_%H%M%S")
            out["versionId"] = ver
            (tdir(pid) / "reports" / f"{ver}.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")
            g["reportVersion"] = ver
            (tdir(pid) / "gemini.json").write_text(json.dumps(g, ensure_ascii=False, default=float), encoding="utf-8")
            return {**g, "report": out}
        (tdir(pid) / "gemini.json").write_text(json.dumps(g, ensure_ascii=False, default=float), encoding="utf-8")
        return g

    @app.delete("/api/ta/projects/{pid}/gemini")
    def ta_gem_del(pid: str):
        (tdir(pid) / "gemini.json").unlink(missing_ok=True)
        return {"ok": True}

    @app.get("/api/ta/projects/{pid}/export")
    def ta_export(pid: str, fmt: str = "html", version: str | None = None):
        rep = ta_report_get(pid, version)
        g = tdir(pid) / "gemini.json"
        if g.exists():
            rep["gemini"] = json.loads(g.read_text(encoding="utf-8"))
        name = re.sub(r"[^\w\-]+", "_", _load(pid).get("name") or "video")[:40]
        base = f"thumbnail_analysis_{name}_{rep.get('versionId', '')}"
        if fmt == "json":
            return _dl(json.dumps(rep, ensure_ascii=False, indent=1, default=float).encode(), base + ".json", "application/json")
        if fmt == "html":
            imgs = {o["id"]: tdir(pid) / o["file"] for o in options(pid)}
            return _dl(gemini_more.thumb_html(rep, imgs).encode(), base + ".html", "text/html")
        raise HTTPException(400, "unknown format")

    @app.post("/api/policy/notice")
    def policy_notice(body: dict = Body(...)):
        return gemini_more.read_notice(body.get("text") or "")

    # ================================================================ Description Analyzer
    def ddir(pid):
        d = _pdir(pid) / "description"
        d.mkdir(exist_ok=True)
        return d

    @app.get("/api/da/projects/{pid}")
    def da_state(pid: str):
        p = _load(pid)
        reps = sorted((ddir(pid) / "reports").glob("*.json"), reverse=True) if (ddir(pid) / "reports").exists() else []
        g = ddir(pid) / "gemini.json"
        tr = None
        try:
            tr = ta_report_get(pid)
        except HTTPException:
            pass
        return {"project": {k: p.get(k) for k in ("id", "name", "title", "script", "description", "refs", "ownKey", "ctx", "settings", "video", "disclosures")},
                "reports": [r.stem for r in reps], "hasVideoReport": latest_va(pid) is not None, "hasThumbReport": tr is not None,
                "gemini": json.loads(g.read_text(encoding="utf-8")) if g.exists() else None}

    @app.post("/api/da/projects/{pid}/run")
    def da_run(pid: str):
        p = _load(pid)
        if not (p.get("description") or "").strip():
            raise HTTPException(400, "Paste the description first.")
        if busy(pid, "desc_analyze"):
            raise HTTPException(400, "Already running.")
        j = new_job("desc_analyze", projectId=pid, name=p.get("name"))
        prog(j, 0, "Starting")

        def run():
            j["status"] = "running"
            t0 = time.time()
            try:
                rep_va = latest_va(pid)
                try:
                    tr = ta_report_get(pid)
                except HTTPException:
                    tr = None
                prog(j, 0.1, "Reading reference channels' descriptions")
                docs = docs_for(p)
                own = own_doc(p)
                aic = (p.get("settings") or {}).get("ai") or {}
                model_text = None
                if aic.get("enabled", True):
                    mods = ai.models()
                    if mods:
                        model_text = aic.get("text") or next((m for m in mods if not ai.is_vision(m)), None)
                out = desc_an.analyse(p, rep_va, tr, docs, own, model_text, lambda f, s: prog(j, 0.1 + 0.85 * f, s))
                out.update({"createdAt": time.time(), "seconds": round(time.time() - t0)})
                (ddir(pid) / "reports").mkdir(exist_ok=True)
                ver = time.strftime("%Y%m%d_%H%M%S")
                out["versionId"] = ver
                (ddir(pid) / "reports" / f"{ver}.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")
                j["status"] = "done"
                j["reportVersion"] = ver
                j["notes"] = [f"Description score {out['score']['overall']}/10 · {len(out['issues'])} things to fix"]
            except Exception as e:
                import traceback
                j["status"] = "error"
                j.setdefault("errors", []).append(f"{type(e).__name__}: {e}"[:400])
                (ddir(pid) / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        threading.Thread(target=run, daemon=True).start()
        return {"job": j}

    def da_report_get(pid, version=None):
        reps = sorted((ddir(pid) / "reports").glob("*.json"), reverse=True) if (ddir(pid) / "reports").exists() else []
        if not reps:
            raise HTTPException(404, "No description report yet — run the analysis first.")
        f = next((r for r in reps if r.stem == version), None) if version else reps[0]
        if not f:
            raise HTTPException(404, "Report version not found")
        return json.loads(f.read_text(encoding="utf-8"))

    @app.get("/api/da/projects/{pid}/report")
    def da_report(pid: str, version: str | None = None):
        return da_report_get(pid, version)

    @app.post("/api/da/projects/{pid}/revised")
    def da_revised(pid: str, body: dict = Body(...)):
        """Rebuild the revised description with the user's choices (which disclosures are true, which chapters to keep)."""
        rep = da_report_get(pid, body.get("version"))
        return {"text": desc_an.assemble(rep, body.get("choices") or {})}

    @app.get("/api/da/projects/{pid}/gemini/prompt")
    def da_gem_prompt(pid: str):
        return {"prompt": gemini_more.desc_prompt(_load(pid), da_report_get(pid), latest_va(pid))}

    @app.post("/api/da/projects/{pid}/gemini/import")
    def da_gem_import(pid: str, body: dict = Body(...)):
        text = body.get("text") or ""
        if len(text.strip()) < 20:
            raise HTTPException(400, "Paste the AI's whole answer first.")
        rep = da_report_get(pid)
        try:
            g = gemini_more.desc_parse(text, rep, _load(pid), latest_va(pid))
        except (ValueError, json.JSONDecodeError) as e:
            raise HTTPException(400, f"Couldn't read the AI's answer: {str(e)[:300]}")
        g.update({"importedAt": time.time(), "reportVersion": rep.get("versionId"), "ai": _ai_name(body)})
        (ddir(pid) / "gemini.json").write_text(json.dumps(g, ensure_ascii=False, default=float), encoding="utf-8")
        return g

    @app.delete("/api/da/projects/{pid}/gemini")
    def da_gem_del(pid: str):
        (ddir(pid) / "gemini.json").unlink(missing_ok=True)
        return {"ok": True}

    @app.get("/api/da/projects/{pid}/export")
    def da_export(pid: str, fmt: str = "html", version: str | None = None):
        rep = da_report_get(pid, version)
        name = re.sub(r"[^\w\-]+", "_", _load(pid).get("name") or "video")[:40]
        base = f"description_analysis_{name}_{rep.get('versionId', '')}"
        if fmt == "json":
            return _dl(json.dumps(rep, ensure_ascii=False, indent=1, default=float).encode(), base + ".json", "application/json")
        if fmt == "txt":
            return _dl(desc_an.assemble(rep, {}).encode("utf-8"), base + "_revised.txt", "text/plain; charset=utf-8")
        if fmt == "html":
            return _dl(gemini_more.desc_html(rep).encode(), base + ".html", "text/html")
        raise HTTPException(400, "unknown format")


def _ai_name(body):
    a = str((body or {}).get("ai") or "Gemini")
    return a if a in ("ChatGPT", "Claude", "Gemini") else "Gemini"


def _dl(data, filename, mime):
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
