"""HTTP API for Phase 2 — Video Analyzer projects, runs, reports and exports."""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from fastapi import Body, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

import report_export
import store
from analyzer import ai, benchmark, compare, gemini_bridge, lite, media, ocr, pipeline, speech

PROJECTS = store.DATA / "projects"
MODELS = store.DATA / "models"
PROJECTS.mkdir(parents=True, exist_ok=True)
_run_lock = threading.Lock()
EDITABLE = ("name", "title", "script", "description", "tags", "subtitles", "refs", "ownKey", "folders", "ctx", "settings", "video", "thumbnail", "notes", "checked")


def _probe(path):
    """Read the video's length/size. In Lite mode FFmpeg is optional — without it the AI's answer supplies the length."""
    try:
        return media.probe(path)
    except Exception:
        if not lite.ON:
            raise
        p = Path(path)
        if p.suffix.lower() not in (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".wmv", ".flv", ".mpg", ".mpeg", ".ts"):
            raise RuntimeError("That doesn't look like a video file.")
        return {"duration": None, "width": None, "height": None, "fps": None, "vcodec": None, "bitrate": 0, "size": p.stat().st_size, "audio": None, "unread": True}


def _pdir(pid):
    if not re.fullmatch(r"[a-z0-9]{6,32}", pid or ""):
        raise HTTPException(400, "bad project id")
    d = PROJECTS / pid
    if not (d / "project.json").exists():
        raise HTTPException(404, "Project not found")
    return d


def _load(pid):
    return json.loads((_pdir(pid) / "project.json").read_text(encoding="utf-8"))


TRACKED = ("title", "script", "description", "tags", "subtitles", "refs", "ownKey", "ctx", "video")


def _history(pid, field, old, new):
    """Every change of title / description / tags / script is kept (previous versions are never lost)."""
    d = PROJECTS / pid
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "history.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.time(), "field": field, "old": old, "value": new}, ensure_ascii=False) + "\n")


def _save(p):
    d = PROJECTS / p["id"]
    d.mkdir(parents=True, exist_ok=True)
    p["updatedAt"] = time.time()
    tmp = d / "project.json.tmp"
    tmp.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / "project.json")
    return p


def _reports(d):
    r = sorted((d / "reports").glob("*.json"), reverse=True) if (d / "reports").exists() else []
    return r


def _summary(p, d):
    reps = _reports(d)
    last = None
    if reps:
        try:
            rep = json.loads(reps[0].read_text(encoding="utf-8"))
            last = {"version": reps[0].stem, "verdicts": rep.get("verdicts"), "createdAt": rep.get("createdAt"), "findings": len(rep.get("findings", []))}
        except Exception:
            pass
    return {"id": p["id"], "name": p.get("name"), "title": p.get("title"), "video": (p.get("video") or {}).get("path"),
            "updatedAt": p.get("updatedAt"), "last": last, "reports": len(reps)}


def mount(app, new_job, jobs, settings):
    @app.get("/api/va/system")
    def va_system():
        mods = ai.models()
        hw = ai.hardware()
        return {"lite": lite.ON, "ffmpeg": all(media.ffmpeg_bin()), "tesseract": ocr.available(), "ocrEngine": __import__("analyzer.textocr", fromlist=["x"]).engine(),
                "whisper": speech.whisper_available(), "gpu": speech.gpu_info(), "hardware": hw,
                "ollama": mods is not None, "models": mods or [], "visionModels": [m for m in (mods or []) if ai.is_vision(m)],
                "whisperModels": speech.MODELS,
                "whisperCached": sorted({p.name.replace("models--Systran--faster-whisper-", "") for p in MODELS.glob("whisper/models--*")}) if MODELS.exists() else []}

    @app.post("/api/va/pull")
    def va_pull(body: dict = Body(...)):
        name = (body.get("model") or "").strip()
        if not re.fullmatch(r"[\w.\-:/]+", name):
            raise HTTPException(400, "bad model name")
        if ai.models() is None:
            raise HTTPException(400, "Ollama isn't running. Install it from ollama.com, start it, then try again.")
        j = new_job("ollama_pull", model=name)
        j["status"] = "running"

        def run():
            try:
                ai.pull(name, lambda f, s: j.__setitem__("progress", {"pull": {"stage": f"{name}: {s}", "done": round(f * 100, 1), "total": 100}}),
                        lambda: j["status"] == "cancelled")
                if j["status"] != "cancelled":
                    j["status"] = "done"
            except Exception as e:
                if j["status"] != "cancelled":
                    j["status"] = "error"
                    j.setdefault("errors", []).append(str(e)[:300])
        threading.Thread(target=run, daemon=True).start()
        return {"job": j}

    @app.post("/api/va/check-path")
    def va_check_path(body: dict = Body(...)):
        path = (body.get("path") or "").strip().strip('"')
        kind = body.get("kind", "video")
        p = Path(path)
        if not path or not p.exists():
            return {"ok": False, "error": "Not found on this PC. Copy the full path (e.g. D:\\Videos\\final.mp4)."}
        if kind == "folder":
            if not p.is_dir():
                return {"ok": False, "error": "That is a file, not a folder."}
            from analyzer.sources import IMG, VID
            n_img = n_vid = 0
            for x in p.rglob("*"):
                if x.suffix.lower() in IMG:
                    n_img += 1
                elif x.suffix.lower() in VID:
                    n_vid += 1
                if n_img + n_vid > 20000:
                    break
            return {"ok": True, "images": n_img, "videos": n_vid, "path": str(p)}
        if not p.is_file():
            return {"ok": False, "error": "That is a folder — pick the video file itself."}
        try:
            info = _probe(p)
        except Exception as e:
            return {"ok": False, "error": str(e)[:300]}
        return {"ok": True, "path": str(p), "info": info}

    @app.get("/api/va/projects")
    def va_projects():
        out = []
        for d in sorted(PROJECTS.iterdir()) if PROJECTS.exists() else []:
            f = d / "project.json"
            if f.exists():
                try:
                    out.append(_summary(json.loads(f.read_text(encoding="utf-8")), d))
                except Exception:
                    pass
        out.sort(key=lambda x: -(x.get("updatedAt") or 0))
        return out

    @app.post("/api/va/projects")
    def va_save(body: dict = Body(...)):
        pid = body.get("id")
        if pid:
            p = _load(pid)
        else:
            p = {"id": uuid.uuid4().hex[:12], "createdAt": time.time(), "name": "Untitled project",
                 "settings": {"depth": "standard", "whisper": "auto", "ai": {"enabled": True}}, "ctx": {}, "folders": {}, "refs": {"mode": "single", "keys": []}}
        if isinstance(body.get("tags"), str):
            body["tags"] = [t.strip() for t in re.split(r"[,\n]", body["tags"]) if t.strip()]
        now = time.time()
        for k in EDITABLE:
            if k in body:
                if pid and k in TRACKED and json.dumps(p.get(k), sort_keys=True) != json.dumps(body[k], sort_keys=True):
                    p.setdefault("changed", {})[k] = now           # later results that depend on this input become "outdated"
                    if k in ("title", "description", "tags", "script"):
                        _history(p["id"], k, p.get(k), body[k])
                p[k] = body[k]
        return _save(p)

    @app.get("/api/va/projects/{pid}")
    def va_get(pid: str):
        p = _load(pid)
        return {"project": p, "summary": _summary(p, _pdir(pid))}

    @app.delete("/api/va/projects/{pid}")
    def va_delete(pid: str):
        d = _pdir(pid)
        for j in jobs.values():
            if j.get("projectId") == pid and j["status"] in ("pending", "running"):
                j["status"] = "cancelled"
        trash = store.HISTORY / "projects"
        trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d), str(trash / f"{pid}_{int(time.time())}"))
        return {"ok": True}

    @app.post("/api/va/projects/{pid}/upload")
    async def va_upload(pid: str, request: Request, kind: str = "video", name: str = "file"):
        d = _pdir(pid)
        if kind not in ("video", "thumbnail", "subtitles", "script"):
            raise HTTPException(400, "bad kind")
        safe = re.sub(r"[^\w.\- ]", "_", Path(name).name)[:120] or "file"
        inp = d / "inputs"
        inp.mkdir(exist_ok=True)
        out = inp / f"{kind}_{safe}"
        size = 0
        with open(out, "wb") as fh:
            async for chunk in request.stream():
                size += len(chunk)
                if size > 6 * 1024 ** 3:
                    fh.close(); out.unlink(missing_ok=True)
                    raise HTTPException(413, "File is larger than 6 GB")
                fh.write(chunk)
        p = _load(pid)
        if kind == "video":
            try:
                info = _probe(out)
            except Exception as e:
                out.unlink(missing_ok=True)
                raise HTTPException(400, str(e)[:300])
            p["video"] = {"path": str(out), "uploaded": True, "name": safe, "info": info}
        elif kind == "thumbnail":
            p["thumbnail"] = str(out)
        elif kind in ("subtitles", "script"):
            text = out.read_bytes().decode("utf-8", errors="replace")
            if safe.lower().endswith(".docx"):
                try:
                    import docx
                    text = "\n".join(par.text for par in docx.Document(str(out)).paragraphs)
                except Exception:
                    raise HTTPException(400, "Couldn't read that Word file")
            p[kind] = text
        _save(p)
        return {"ok": True, "size": size, "project": p}

    @app.post("/api/va/projects/{pid}/run")
    def va_run(pid: str, body: dict = Body(default={})):
        d = _pdir(pid)
        p = _load(pid)
        if lite.ON:
            raise HTTPException(400, "Lite mode: the video is analysed by your outside AI (Gemini). Use “Analyse with AI” — copy the prompt, attach the video in Gemini, paste the answer back.")
        if not (p.get("video") or {}).get("path"):
            raise HTTPException(400, "Add the video first (a file path on this PC, or upload it).")
        for j in jobs.values():
            if j.get("projectId") == pid and j["status"] in ("pending", "running"):
                return {"job": j, "message": "Already running"}
        if body.get("fresh"):
            shutil.rmtree(d / "cache", ignore_errors=True)
        j = new_job("video_analyze", projectId=pid, name=p.get("name"))
        j["progress"] = {"analysis": {"stage": "Waiting for another analysis to finish" if _run_lock.locked() else "Starting", "done": 0, "total": 100}}

        def run():
            with _run_lock:
                if j["status"] == "cancelled":
                    return
                j["status"] = "running"
                j["startedAt"] = time.time()
                try:
                    rep = pipeline.run_project(d, p, j, MODELS / "whisper", store.load)
                    if j["status"] == "cancelled":
                        return
                    (d / "reports").mkdir(exist_ok=True)
                    ver = time.strftime("%Y%m%d_%H%M%S")
                    rep["versionId"] = ver
                    (d / "reports" / f"{ver}.json").write_text(json.dumps(rep, ensure_ascii=False, default=str), encoding="utf-8")
                    j["status"] = "done"
                    j["reportVersion"] = ver
                    j["notes"] = [f"Production: {rep['verdicts']['production']} · Policy: {rep['verdicts']['policy']}"]
                except media.Cancelled:
                    j["status"] = "cancelled"
                except Exception as e:
                    if j["status"] != "cancelled":
                        j["status"] = "error"
                        j.setdefault("errors", []).append(pipeline.error_text(e)[:500])
                        (d / "last_error.txt").write_text(pipeline.tb(), encoding="utf-8")
        threading.Thread(target=run, daemon=True).start()
        return {"job": j}

    @app.get("/api/va/projects/{pid}/reports")
    def va_reports(pid: str):
        out = []
        for f in _reports(_pdir(pid)):
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
                out.append({"version": f.stem, "createdAt": r.get("createdAt"), "verdicts": r.get("verdicts"), "findings": len(r.get("findings", []))})
            except Exception:
                pass
        return out

    def _report(pid, version=None):
        d = _pdir(pid)
        reps = _reports(d)
        if not reps:
            raise HTTPException(404, "No report yet — run the analysis first.")
        f = next((r for r in reps if r.stem == version), None) if version else reps[0]
        if not f:
            raise HTTPException(404, "Report version not found")
        return json.loads(f.read_text(encoding="utf-8"))

    mount.report = _report

    @app.get("/api/va/projects/{pid}/report")
    def va_report(pid: str, version: str | None = None):
        return _report(pid, version)

    @app.get("/api/va/projects/{pid}/file")
    def va_file(pid: str, p: str):
        d = _pdir(pid).resolve()
        f = Path(p).resolve()
        allowed = [d] + [Path(x).resolve() for x in ((_load(pid).get("folders") or {}).values()) if x]
        if not any(f == a or a in f.parents for a in allowed) or not f.is_file():
            raise HTTPException(404, "not found")
        if f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"):
            raise HTTPException(400, "not an image")
        return FileResponse(f, headers={"Cache-Control": "max-age=3600"})

    @app.get("/api/va/projects/{pid}/video")
    def va_video(pid: str, request: Request):
        """Streams the project's video with Range support so the report player can seek."""
        vp = Path((_load(pid).get("video") or {}).get("path") or "")
        if not vp.is_file():
            raise HTTPException(404, "Video file not found")
        size = vp.stat().st_size
        mime = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska"}.get(vp.suffix.lower(), "application/octet-stream")
        rng = request.headers.get("range")
        start, end = 0, size - 1
        status = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                if start > end:
                    return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
                status = 206

        def body():
            with open(vp, "rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = fh.read(min(1024 * 1024, left))
                    if not chunk:
                        break
                    left -= len(chunk)
                    yield chunk
        headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start + 1)}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return StreamingResponse(body(), status_code=status, media_type=mime, headers=headers)

    # ---------------------------------------------------------------- Benchmark & potential
    def _bench_docs(p):
        keys = list(dict.fromkeys(((p.get("refs") or {}).get("keys") or [])))
        docs, missing = [], []
        for k in keys:
            try:
                d = store.load(k)
                d["key"] = k
                docs.append(d)
            except Exception:
                missing.append(k)
        return docs, missing

    @app.get("/api/va/projects/{pid}/benchmark")
    def va_benchmark(pid: str, version: str | None = None):
        p = _load(pid)
        rep = _report(pid, version)
        docs, missing = _bench_docs(p)
        gf = _pdir(pid) / "gemini.json"
        g = json.loads(gf.read_text(encoding="utf-8")) if gf.exists() else None
        b = benchmark.compute(rep, p, docs, g)
        b["referenceChannels"] = [(d.get("channel") or {}).get("title") or d["key"] for d in docs]
        b["missingPacks"] = missing
        b["statsUpdated"] = {d["key"]: d.get("statsUpdatedAt") for d in docs}
        return b

    @app.post("/api/va/projects/{pid}/benchmark/refresh")
    def va_benchmark_refresh(pid: str):
        """Fresh view / like / comment counts for the reference channels' videos (YouTube Data API, 1 unit per 50 videos)."""
        import youtube_api
        docs, _ = _bench_docs(_load(pid))
        if not docs:
            raise HTTPException(400, "Select reference channels on the Inputs page first.")
        key = (settings.get("apiKey") if isinstance(settings, dict) else None) or ""
        try:
            api_ = youtube_api.Api(key)
        except youtube_api.ApiError as e:
            raise HTTPException(400, str(e))
        j = new_job("stats_refresh", projectId=pid)
        j["status"] = "running"

        def run():
            try:
                total = sum(len(d.get("videos", [])) for d in docs)
                done = 0
                for d in docs:
                    vids = d.get("videos", [])
                    for i in range(0, len(vids), 50):
                        if j["status"] == "cancelled":
                            return
                        chunk = vids[i:i + 50]
                        res = api_.get("videos", part="statistics", id=",".join(v["videoId"] for v in chunk if v.get("videoId")), maxResults=50)
                        stats = {it["id"]: it.get("statistics", {}) for it in res.get("items", [])}
                        for v in chunk:
                            s = stats.get(v.get("videoId"))
                            if s:
                                for src, dst in (("viewCount", "viewCount"), ("likeCount", "likeCount"), ("commentCount", "commentCount")):
                                    if s.get(src) is not None:
                                        v[dst] = int(s[src])
                        done += len(chunk)
                        j["progress"] = {"stats": {"stage": (d.get("channel") or {}).get("title") or d["key"], "done": done, "total": total}}
                    d["statsUpdatedAt"] = time.time()
                    key_ = d.pop("key")
                    store.write(key_, d)
                j["status"] = "done"
                j["notes"] = [f"Updated views for {done} videos (API quota used: {api_.units} units)."]
            except Exception as e:
                j["status"] = "error"
                j.setdefault("errors", []).append(str(e)[:300])
        threading.Thread(target=run, daemon=True).start()
        return {"job": j}

    # ---------------------------------------------------------------- Gemini bridge (your own Gemini account, no API)
    @app.get("/api/va/projects/{pid}/gemini")
    def va_gemini_get(pid: str):
        f = _pdir(pid) / "gemini.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    @app.get("/api/va/projects/{pid}/gemini/prompt")
    def va_gemini_prompt(pid: str, version: str | None = None, ai: str = "Gemini"):
        return {"prompt": gemini_bridge.build_prompt(_load(pid), _report(pid, version), ai=ai if ai in ("ChatGPT", "Claude", "Gemini") else "Gemini")}

    @app.post("/api/va/projects/{pid}/gemini/import")
    def va_gemini_import(pid: str, body: dict = Body(...)):
        text = body.get("text") or ""
        if len(text.strip()) < 20:
            raise HTTPException(400, "Paste the AI's whole answer first.")
        rep = _report(pid, body.get("version"))
        try:
            g = gemini_bridge.parse_answer(text, rep)
        except (ValueError, json.JSONDecodeError) as e:
            raise HTTPException(400, f"Couldn't read the AI's answer: {str(e)[:300]}")
        g.update({"importedAt": time.time(), "reportVersion": rep.get("versionId"), "model": (body.get("model") or "").strip()[:60],
                  "ai": body.get("ai") if body.get("ai") in ("ChatGPT", "Claude", "Gemini") else "Gemini"})
        (_pdir(pid) / "gemini.json").write_text(json.dumps(g, ensure_ascii=False, default=str), encoding="utf-8")
        return g

    @app.delete("/api/va/projects/{pid}/gemini")
    def va_gemini_delete(pid: str):
        (_pdir(pid) / "gemini.json").unlink(missing_ok=True)
        return {"ok": True}

    # ---------------------------------------------------------------- Lite mode: the outside AI does the whole analysis
    def _refs(p):
        refs, missing = {}, []
        for key in (p.get("refs") or {}).get("keys", []):
            try:
                doc = store.load(key)
                refs[(doc.get("channel") or {}).get("title") or key] = compare.ref_profile(doc)
            except Exception:
                missing.append(key)
        own = None
        if p.get("ownKey"):
            try:
                own = store.load(p["ownKey"])
            except Exception:
                pass
        return refs, own

    @app.get("/api/va/projects/{pid}/lite/prompt")
    def va_lite_prompt(pid: str, ai: str = "Gemini"):
        p = _load(pid)
        info = (p.get("video") or {}).get("info") or {}
        refs, _ = _refs(p)
        niche = compare.compare(p.get("title") or "", [], [], {"duration": info.get("duration") or 1}, refs).get("niche") if refs else None
        return {"prompt": lite.va_prompt(p, info, niche, ai if ai in ("ChatGPT", "Claude", "Gemini") else "Gemini")}

    @app.post("/api/va/projects/{pid}/lite/import")
    def va_lite_import(pid: str, body: dict = Body(...)):
        d = _pdir(pid)
        p = _load(pid)
        text = body.get("text") or ""
        if len(text.strip()) < 20:
            raise HTTPException(400, "Paste the AI's whole answer first.")
        ai_name = body.get("ai") if body.get("ai") in ("ChatGPT", "Claude", "Gemini") else "Gemini"
        refs, own = _refs(p)
        try:
            rep, gem = lite.va_build(p, text, (p.get("video") or {}).get("info") or {}, refs, own, ai_name, body.get("model") or "")
        except (ValueError, json.JSONDecodeError) as e:
            raise HTTPException(400, f"Couldn't read the AI's answer: {str(e)[:300]}")
        (d / "reports").mkdir(exist_ok=True)
        ver = time.strftime("%Y%m%d_%H%M%S")
        while (d / "reports" / f"{ver}.json").exists():
            time.sleep(1); ver = time.strftime("%Y%m%d_%H%M%S")
        rep["versionId"] = ver
        (d / "reports" / f"{ver}.json").write_text(json.dumps(rep, ensure_ascii=False, default=str), encoding="utf-8")
        gem["reportVersion"] = ver
        (d / "gemini.json").write_text(json.dumps(gem, ensure_ascii=False, default=str), encoding="utf-8")
        if not (p.get("video") or {}).get("info", {}).get("duration") and rep["info"].get("duration") and p.get("video"):
            p["video"].setdefault("info", {})
            p["video"]["info"]["duration"] = rep["info"]["duration"]
            _save(p)
        return {"report": rep, "gemini": gem}

    @app.post("/api/va/projects/{pid}/gemini/proxy")
    def va_gemini_proxy(pid: str):
        d = _pdir(pid)
        vp = Path((_load(pid).get("video") or {}).get("path") or "")
        if not vp.is_file():
            raise HTTPException(400, "Video file not found")
        if not all(media.ffmpeg_bin()):
            raise HTTPException(400, "Making a smaller copy needs FFmpeg. Without it, export a 720p copy from your video editor and upload that to Gemini.")
        info = media.probe(vp)
        j = new_job("gemini_proxy", projectId=pid)
        j["status"] = "running"
        out = d / "gemini_upload.mp4"

        def run():
            try:
                media.run_ffmpeg(["-i", str(vp), "-vf", "scale=-2:540", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
                                  "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-movflags", "+faststart", str(out)], info["duration"],
                                 lambda f: j.__setitem__("progress", {"proxy": {"stage": "Making a smaller copy to upload to the AI", "done": round(f * 100), "total": 100}}),
                                 lambda: j["status"] == "cancelled")
                j["status"] = "done"
                j["notes"] = [f"Smaller copy ready: {out.stat().st_size / 1e6:.0f} MB"]
            except media.Cancelled:
                out.unlink(missing_ok=True)
            except Exception as e:
                j["status"] = "error"
                j.setdefault("errors", []).append(str(e)[:300])
        threading.Thread(target=run, daemon=True).start()
        return {"job": j}

    @app.get("/api/va/projects/{pid}/gemini/proxy.mp4")
    def va_gemini_proxy_file(pid: str):
        f = _pdir(pid) / "gemini_upload.mp4"
        if not f.exists():
            raise HTTPException(404, "Make the smaller copy first")
        name = re.sub(r"[^\w\-]+", "_", _load(pid).get("name") or "video")[:40]
        return FileResponse(f, media_type="video/mp4", filename=f"{name}_for_gemini.mp4")

    @app.get("/api/va/projects/{pid}/export")
    def va_export(pid: str, fmt: str = "html", version: str | None = None):
        rep = _report(pid, version)
        gf = _pdir(pid) / "gemini.json"
        if gf.exists():
            rep["gemini"] = json.loads(gf.read_text(encoding="utf-8"))
        name = re.sub(r"[^\w\-]+", "_", (rep.get("project") or {}).get("name") or "video")[:40] or "video"
        base = f"video_analysis_{name}_{rep.get('versionId', '')}"
        if fmt == "json":
            return _dl(json.dumps(rep, ensure_ascii=False, indent=1, default=str).encode(), base + ".json", "application/json")
        if fmt == "csv":
            return _dl(report_export.findings_csv(rep), base + "_findings.csv", "text/csv")
        if fmt == "xlsx":
            return _dl(report_export.xlsx(rep), base + ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if fmt == "html":
            return _dl(report_export.html(rep).encode(), base + ".html", "text/html")
        if fmt in ("srt", "vtt"):
            if not rep.get("transcript"):
                raise HTTPException(400, "This report has no transcript.")
            return _dl(report_export.subtitles(rep["transcript"], fmt).encode(), base + "." + fmt, "text/plain")
        raise HTTPException(400, "unknown format")


def _dl(data, filename, mime):
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
