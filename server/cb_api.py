"""HTTP API for Phase 2 — Content Comparison & Competitor Benchmarking
(Title / Script / Thumbnail analyzers). Outside-AI copy-prompt / paste-answer bridge.
"""
from __future__ import annotations

import json
import re
import shutil
import time
import uuid
from pathlib import Path

from fastapi import Body, HTTPException, Request
from fastapi.responses import FileResponse, Response

import io
import zipfile
import store
import thumbs
import threading
from concurrent.futures import ThreadPoolExecutor
from analyzer import cb

THUMB_BUILD = {}  # pid -> {status, done, total}

CBP = store.DATA / "cb_projects"
CBP.mkdir(parents=True, exist_ok=True)
KINDS = ("title", "script", "thumbnail")
EDITABLE = ("name", "niche", "audience", "refs", "ownKey", "title", "titles", "script", "scripts", "scriptDepth", "scriptMode", "scriptScope", "thumbMode", "thumbDocN")


def _pdir(pid):
    if not re.fullmatch(r"[a-z0-9]{6,32}", pid or ""):
        raise HTTPException(400, "bad project id")
    d = CBP / pid
    if not (d / "project.json").exists():
        raise HTTPException(404, "Project not found")
    return d


def _load(pid):
    return json.loads((_pdir(pid) / "project.json").read_text(encoding="utf-8"))


def _save(p):
    d = CBP / p["id"]
    d.mkdir(parents=True, exist_ok=True)
    p["updatedAt"] = time.time()
    tmp = d / "project.json.tmp"
    tmp.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / "project.json")
    return p


def _summary(p):
    a = p.get("analyses") or {}
    return {"id": p["id"], "name": p.get("name"), "niche": p.get("niche"), "updatedAt": p.get("updatedAt"),
            "refs": len((p.get("refs") or {}).get("keys") or []),
            "done": {k: (a.get(k) or {}).get("overall") for k in KINDS if a.get(k)}}


def _ref_docs(p):
    docs, missing = [], []
    for k in list(dict.fromkeys(((p.get("refs") or {}).get("keys")) or [])):
        try:
            d = store.load(k); d["key"] = k; docs.append(d)
        except Exception:
            missing.append(k)
    return docs, missing


def _own_fingerprints(pid, p):
    d = CBP / pid / "thumbs"
    out = []
    for t in (p.get("thumbs") or []):
        fp = cb.thumb_fingerprint(d / t["file"] if (d / t["file"]).exists() else None, None)
        fp["id"] = t["id"]
        out.append(fp)
    return out


def _run_thumb_ledger(pid):
    try:
        p = _load(pid)
        docs, _ = _ref_docs(p)
        cands = cb.thumb_candidates(docs)
        n = cb._sample_n(len(cands))
        sel = cands[:n]
        THUMB_BUILD[pid] = {"status": "building", "done": 0, "total": len(sel)}

        def one(cv):
            ch, v = cv
            vid = v.get("videoId")
            path = None
            try:
                path = thumbs.fetch(vid, "mqdefault")
            except Exception:
                path = None
            fp = cb.thumb_fingerprint(path, v.get("thumbnailText"))
            fp.update({"channel": ch, "title": v.get("title"), "views": v.get("viewCount"),
                       "published": v.get("publishedAt"), "thumbnailText": v.get("thumbnailText")})
            return fp
        fps = []
        with ThreadPoolExecutor(8) as ex:
            for i, fp in enumerate(ex.map(one, sel), 1):
                fps.append(fp)
                if pid in THUMB_BUILD:
                    THUMB_BUILD[pid]["done"] = i
        ledger = cb.assemble_thumb_ledger(fps, len(cands))
        p2 = _load(pid)
        p2["thumbLedger"] = ledger
        _save(p2)
        THUMB_BUILD[pid] = {"status": "ready", "done": len(sel), "total": len(sel)}
    except Exception as e:
        THUMB_BUILD[pid] = {"status": "error", "error": str(e)[:200]}


def mount(app, new_job, jobs, settings):
    @app.get("/api/cb/projects")
    def cb_projects():
        out = []
        for d in sorted(CBP.iterdir()) if CBP.exists() else []:
            f = d / "project.json"
            if f.exists():
                try:
                    out.append(_summary(json.loads(f.read_text(encoding="utf-8"))))
                except Exception:
                    pass
        out.sort(key=lambda x: -(x.get("updatedAt") or 0))
        return out

    @app.post("/api/cb/projects")
    def cb_save(body: dict = Body(...)):
        pid = body.get("id")
        if pid:
            p = _load(pid)
        else:
            p = {"id": uuid.uuid4().hex[:12], "createdAt": time.time(), "name": body.get("name") or "Untitled",
                 "refs": {"mode": "multi", "keys": []}, "niche": "", "audience": "", "title": "", "titles": "",
                 "script": "", "scripts": [], "thumbs": [], "analyses": {}}
        for k in EDITABLE:
            if k in body:
                p[k] = body[k]
        return _save(p)

    @app.get("/api/cb/projects/{pid}")
    def cb_get(pid: str):
        p = _load(pid)
        docs, missing = _ref_docs(p)
        return {"project": p, "summary": _summary(p),
                "refChannels": [{"key": d["key"], "title": (d.get("channel") or {}).get("title") or d["key"],
                                 "videos": len(d.get("videos") or [])} for d in docs], "missingPacks": missing}

    @app.delete("/api/cb/projects/{pid}")
    def cb_delete(pid: str):
        d = _pdir(pid)
        trash = store.HISTORY / "cb_projects"
        trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d), str(trash / f"{pid}_{int(time.time())}"))
        return {"ok": True}

    # ---------------------------------------------------------------- thumbnails
    @app.post("/api/cb/projects/{pid}/thumb")
    async def cb_thumb_upload(pid: str, request: Request, name: str = "thumb"):
        d = _pdir(pid)
        p = _load(pid)
        if len(p.get("thumbs") or []) >= 10:
            raise HTTPException(400, "Up to 10 thumbnails per video.")
        ext = Path(name).suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(400, "Use PNG, JPG or WEBP.")
        tid = "T" + uuid.uuid4().hex[:8]
        inp = d / "thumbs"; inp.mkdir(exist_ok=True)
        out = inp / f"{tid}{ext}"
        size = 0
        with open(out, "wb") as fh:
            async for chunk in request.stream():
                size += len(chunk)
                if size > 25 * 1024 ** 2:
                    fh.close(); out.unlink(missing_ok=True)
                    raise HTTPException(413, "Image larger than 25 MB")
                fh.write(chunk)
        w = h = None
        try:
            from PIL import Image
            with Image.open(out) as im:
                w, h = im.size
        except Exception:
            pass
        safe = re.sub(r"[^\w.\- ]", "_", Path(name).name)[:80]
        p.setdefault("thumbs", []).append({"id": tid, "name": safe, "file": out.name, "w": w, "h": h, "addedAt": time.time()})
        _save(p)
        return {"ok": True, "thumb": p["thumbs"][-1]}

    @app.get("/api/cb/projects/{pid}/thumb/{tid}")
    def cb_thumb_get(pid: str, tid: str):
        d = _pdir(pid)
        t = next((x for x in (_load(pid).get("thumbs") or []) if x["id"] == tid), None)
        if not t:
            raise HTTPException(404, "not found")
        f = d / "thumbs" / t["file"]
        if not f.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(f, headers={"Cache-Control": "max-age=3600"})

    @app.delete("/api/cb/projects/{pid}/thumb/{tid}")
    def cb_thumb_del(pid: str, tid: str):
        d = _pdir(pid)
        p = _load(pid)
        t = next((x for x in (p.get("thumbs") or []) if x["id"] == tid), None)
        if t:
            (d / "thumbs" / t["file"]).unlink(missing_ok=True)
            p["thumbs"] = [x for x in p["thumbs"] if x["id"] != tid]
            if (p.get("analyses") or {}).get("thumbnail"):
                p["analyses"]["thumbnail"]["stale"] = True
            _save(p)
        return {"ok": True}

    # ---------------------------------------------------------------- script file drop (docx/pdf/txt)
    @app.post("/api/cb/projects/{pid}/script-file")
    async def cb_script_file(pid: str, request: Request, name: str = "script.txt"):
        _pdir(pid)
        p = _load(pid)
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > 20 * 1024 ** 2:
                raise HTTPException(413, "File larger than 20 MB")
        text = _read_doc(raw, name)
        if not text.strip():
            raise HTTPException(400, "Couldn't read any text from that file.")
        p.setdefault("scripts", []).append({"name": re.sub(r"[^\w.\- ]", "_", Path(name).name)[:80], "text": text})
        if (p.get("analyses") or {}).get("script"):
            p["analyses"]["script"]["stale"] = True
        _save(p)
        return {"ok": True, "count": len(p["scripts"]), "words": len(text.split())}

    @app.post("/api/cb/projects/{pid}/script-clear")
    def cb_script_clear(pid: str):
        p = _load(pid); p["scripts"] = []; _save(p)
        return {"ok": True}

    @app.post("/api/cb/projects/{pid}/script-remove")
    def cb_script_remove(pid: str, body: dict = Body(...)):
        p = _load(pid)
        i = body.get("index")
        if isinstance(i, int) and 0 <= i < len(p.get("scripts") or []):
            p["scripts"].pop(i)
            if (p.get("analyses") or {}).get("script"):
                p["analyses"]["script"]["stale"] = True
            _save(p)
        return {"ok": True, "count": len(p.get("scripts") or [])}

    # ---------------------------------------------------------------- prompt / import
    @app.post("/api/cb/projects/{pid}/prompt")
    def cb_prompt(pid: str, body: dict = Body(...)):
        kind = body.get("kind")
        if kind not in KINDS:
            raise HTTPException(400, "bad kind")
        p = _load(pid)
        docs, missing = _ref_docs(p)
        if not docs:
            raise HTTPException(400, "Select at least one competitor channel (Phase 1 pack) first.")
        _need_input(p, kind)
        ai = body.get("ai") if body.get("ai") in ("ChatGPT", "Claude", "Gemini") else "ChatGPT"
        if kind == "script" and p.get("scriptMode") == "ledger":
            prompt = cb.build_ledger_prompt(p, docs)
        elif kind == "thumbnail" and p.get("thumbMode") == "ledger":
            if not p.get("thumbLedger"):
                raise HTTPException(400, "Build the thumbnail ledger first (the ↻ button).")
            prompt = cb.build_thumb_ledger_prompt(p, p["thumbLedger"], _own_fingerprints(pid, p))
        else:
            prompt = cb.build_prompt(p, kind, docs, ai)
        chars = len(prompt)
        return {"prompt": prompt, "missingPacks": missing, "chars": chars, "approxTokens": round(chars / 4)}

    @app.post("/api/cb/projects/{pid}/ledger")
    def cb_ledger(pid: str):
        """Instant, no-AI comparison of the creator's script against EVERY competitor script (any count)."""
        p = _load(pid)
        docs, _ = _ref_docs(p)
        if not docs:
            raise HTTPException(400, "Select competitor channels first.")
        scripts = cb._script_list(p)
        if not scripts:
            raise HTTPException(400, "Add your script first.")
        own = cb.script_metrics("\n\n".join(s["text"] for s in scripts), None)
        led = cb.build_ledger(docs)
        if not led["count"]:
            raise HTTPException(400, "None of the selected competitors have transcripts yet.")
        return {"own": own, "ledger": led, "compare": cb.ledger_compare(own, led)}

    @app.post("/api/cb/projects/{pid}/import")
    def cb_import(pid: str, body: dict = Body(...)):
        kind = body.get("kind")
        if kind not in KINDS:
            raise HTTPException(400, "bad kind")
        p = _load(pid)
        text = body.get("text") or ""
        if len(text.strip()) < 20:
            raise HTTPException(400, "Paste the AI's whole answer first.")
        try:
            rep = cb.parse_answer(text, p, kind)
        except (ValueError, json.JSONDecodeError) as e:
            raise HTTPException(400, f"Couldn't read the AI's answer as JSON: {str(e)[:200]}. Ask the AI to reply again with only the JSON object.")
        rep.update({"importedAt": time.time(), "ai": body.get("ai") if body.get("ai") in ("ChatGPT", "Claude", "Gemini") else "ChatGPT",
                    "model": (body.get("model") or "").strip()[:60], "stale": False})
        p.setdefault("analyses", {})[kind] = rep
        _save(p)
        return rep

    @app.post("/api/cb/projects/{pid}/clear")
    def cb_clear(pid: str, body: dict = Body(...)):
        kind = body.get("kind")
        p = _load(pid)
        (p.get("analyses") or {}).pop(kind, None)
        _save(p)
        return {"ok": True}

    # ---------------------------------------------------------------- full-coverage (batched) script comparison
    def _video_index(docs):
        idx = {}
        for d in docs:
            ch = (d.get("channel") or {}).get("title") or d.get("key")
            for v in d.get("videos") or []:
                if v.get("videoId"):
                    idx[v["videoId"]] = (ch, v)
        return idx

    @app.post("/api/cb/projects/{pid}/script-batches")
    def cb_script_batches(pid: str, body: dict = Body(...)):
        p = _load(pid)
        docs, _ = _ref_docs(p)
        if not docs:
            raise HTTPException(400, "Select competitor channels first.")
        if not cb._script_list(p):
            raise HTTPException(400, "Add your script first.")
        scope = body.get("scope", "all")
        batches, total = cb.plan_batches(docs, scope)
        if not batches:
            raise HTTPException(400, "None of the selected competitors have transcripts to compare scripts against.")
        idx = _video_index(docs)
        meta = []
        for i, b in enumerate(batches):
            chars = sum(min(len(((idx.get(vid, (None, {}))[1].get("transcript") or {}).get("text") or "")), cb.SCRIPT_CHAR_CAP) for vid in b)
            meta.append({"index": i, "count": len(b), "chars": chars, "approxTokens": round(chars / 4)})
        p["scriptBatch"] = {"scope": scope, "batches": batches, "results": {}, "candidateCount": total}
        _save(p)
        return {"batches": meta, "total": len(batches), "comparedTarget": sum(len(b) for b in batches), "candidates": total}

    @app.post("/api/cb/projects/{pid}/script-batch-prompt")
    def cb_script_batch_prompt(pid: str, body: dict = Body(...)):
        p = _load(pid)
        sb = p.get("scriptBatch") or {}
        i = body.get("index")
        if not sb.get("batches") or not isinstance(i, int) or not (0 <= i < len(sb["batches"])):
            raise HTTPException(400, "Plan the batches first.")
        docs, _ = _ref_docs(p)
        idx = _video_index(docs)
        batch = [idx[vid] for vid in sb["batches"][i] if vid in idx]
        prompt = cb.build_script_batch_prompt(p, batch, i + 1, len(sb["batches"]))
        return {"prompt": prompt, "chars": len(prompt), "approxTokens": round(len(prompt) / 4)}

    @app.post("/api/cb/projects/{pid}/script-batch-import")
    def cb_script_batch_import(pid: str, body: dict = Body(...)):
        p = _load(pid)
        sb = p.get("scriptBatch") or {}
        i = body.get("index")
        if not sb.get("batches") or not isinstance(i, int) or not (0 <= i < len(sb["batches"])):
            raise HTTPException(400, "Plan the batches first.")
        text = body.get("text") or ""
        if len(text.strip()) < 20:
            raise HTTPException(400, "Paste the AI's whole answer first.")
        try:
            rep = cb.parse_answer(text, p, "script")
        except (ValueError, json.JSONDecodeError) as e:
            raise HTTPException(400, f"Couldn't read the AI's answer as JSON: {str(e)[:200]}. Ask the AI to reply again with only the JSON object.")
        sb.setdefault("results", {})[str(i)] = rep
        # recombine every imported batch into analyses.script
        done_idx = sorted(int(k) for k in sb["results"].keys())
        reports = [sb["results"][str(k)] for k in done_idx]
        compared = sum(len(sb["batches"][k]) for k in done_idx)
        combined = cb.combine_script_reports(reports, compared, len(done_idx), len(sb["batches"]))
        combined.update({"importedAt": time.time(), "ai": body.get("ai") if body.get("ai") in ("ChatGPT", "Claude", "Gemini") else "ChatGPT", "stale": False})
        p.setdefault("analyses", {})["script"] = combined
        _save(p)
        return {"done": len(done_idx), "total": len(sb["batches"]), "compared": compared, "combined": combined}

    # ---------------------------------------------------------------- thumbnail ledger (visual fingerprints of ALL competitors)
    @app.post("/api/cb/projects/{pid}/thumb-ledger-build")
    def cb_thumb_ledger_build(pid: str):
        p = _load(pid)
        docs, _ = _ref_docs(p)
        if not docs:
            raise HTTPException(400, "Select competitor channels first.")
        cands = cb.thumb_candidates(docs)
        if not cands:
            raise HTTPException(400, "No competitor thumbnails to measure.")
        if (THUMB_BUILD.get(pid) or {}).get("status") == "building":
            return {"started": True, "total": THUMB_BUILD[pid]["total"], "already": True}
        total = cb._sample_n(len(cands))
        THUMB_BUILD[pid] = {"status": "building", "done": 0, "total": total}
        threading.Thread(target=_run_thumb_ledger, args=(pid,), daemon=True).start()
        return {"started": True, "total": total, "candidates": len(cands)}

    @app.get("/api/cb/projects/{pid}/thumb-ledger")
    def cb_thumb_ledger(pid: str):
        p = _load(pid)
        bs = THUMB_BUILD.get(pid)
        if bs and bs.get("status") == "building":
            return {"status": "building", "done": bs["done"], "total": bs["total"]}
        if bs and bs.get("status") == "error":
            return {"status": "error", "error": bs.get("error")}
        led = p.get("thumbLedger")
        if not led:
            return {"status": "none"}
        own = _own_fingerprints(pid, p)
        compare = cb.thumb_compare(own[0], led) if own else None
        return {"status": "ready", "ledger": led, "own": own, "compare": compare}

    # ---------------------------------------------------------------- thumbnail TEXT section (AI reads real images)
    def _top_comp_videos(p, n):
        docs, _ = _ref_docs(p)
        return cb.thumb_candidates(docs)[:n], docs

    @app.get("/api/cb/projects/{pid}/comp-thumbs-zip")
    def cb_comp_thumbs_zip(pid: str, n: int = cb.THUMB_TEXT_N):
        p = _load(pid)
        n = max(1, min(30, int(n)))
        sel, _ = _top_comp_videos(p, n)
        if not sel:
            raise HTTPException(400, "Select competitor channels first.")
        buf = io.BytesIO()
        got = 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for i, (ch, v) in enumerate(sel, 1):
                try:
                    path = thumbs.fetch(v.get("videoId"), "best")
                except Exception:
                    path = None
                if not path:
                    continue
                safe = re.sub(r"[^\w\- ]", "", (v.get("title") or "")).strip()[:50].replace(" ", "_")
                z.writestr(f"comp_{i:02d}_{v.get('viewCount') or 0}views_{safe}.jpg", open(path, "rb").read())
                got += 1
            readme = "Attach these competitor thumbnails (and your own) in your AI, then paste the Thumbnail Text prompt.\nOrder = highest views first.\n"
            z.writestr("_README.txt", readme)
        if not got:
            raise HTTPException(502, "Couldn't download thumbnails (no internet on this machine, or images unavailable).")
        name = re.sub(r"[^\w\-]+", "_", p.get("name") or "project")[:40]
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}_top{got}_competitor_thumbnails.zip"'})

    @app.get("/api/cb/projects/{pid}/comp-thumbs-docx")
    def cb_comp_thumbs_docx(pid: str, n: int = 50):
        """Top-N most-viewed competitor thumbnails as a Word doc (images + data). n<=0 or huge = All. Kept < 50 MB."""
        p = _load(pid)
        docs, _ = _ref_docs(p)
        cands = cb.thumb_candidates(docs)
        if not cands:
            raise HTTPException(400, "Select competitor channels first.")
        sel = cands if (n <= 0 or n >= len(cands)) else cands[:max(1, int(n))]
        sel = sel[:cb.THUMB_DOC_HARD_CAP]
        items, total, got = [], 0, 0
        for ch, v in sel:
            try:
                path = thumbs.fetch(v.get("videoId"), "best")
            except Exception:
                path = None
            img = cb._compress_thumb_jpeg(path) if path else None
            if img:
                if total + len(img) > cb.THUMB_DOC_BUDGET:
                    break
                total += len(img); got += 1
            items.append((ch, v, img))
        if not got:
            raise HTTPException(502, "Couldn't download thumbnails (no internet on this machine, or images unavailable).")
        data = cb.build_thumb_compare_docx(p, items, p.get("thumbLedger"))
        name = re.sub(r"[^\w\-]+", "_", p.get("name") or "project")[:40]
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="{name}_competitor_pack_{got}.docx"'})

    @app.post("/api/cb/projects/{pid}/thumb-compare-prompt")
    def cb_thumb_compare_prompt(pid: str, body: dict = Body(...)):
        p = _load(pid)
        n = int(body.get("n") or 50)
        docs, _ = _ref_docs(p)
        cands = cb.thumb_candidates(docs)
        if not cands:
            raise HTTPException(400, "Select competitor channels first.")
        n_doc = len(cands) if (n <= 0 or n >= len(cands)) else n
        n_doc = min(n_doc, cb.THUMB_DOC_HARD_CAP)
        prompt = cb.build_thumb_compare_json(p, p.get("thumbLedger"), n_doc)
        return {"prompt": prompt, "chars": len(prompt), "nInDoc": n_doc, "candidates": len(cands)}

    @app.post("/api/cb/projects/{pid}/thumb-text-prompt")
    def cb_thumb_text_prompt(pid: str, body: dict = Body(...)):
        p = _load(pid)
        n = max(1, min(30, int(body.get("n") or cb.THUMB_TEXT_N)))
        sel, _ = _top_comp_videos(p, n)
        if not sel:
            raise HTTPException(400, "Select competitor channels first.")
        comp_meta = [{"attached": i + 1, "title": v.get("title"), "views": v.get("viewCount"), "channel": ch} for i, (ch, v) in enumerate(sel)]
        prompt = cb.build_thumb_text_prompt(p, _own_fingerprints(pid, p), comp_meta, p.get("thumbLedger"))
        return {"prompt": prompt, "chars": len(prompt), "approxTokens": round(len(prompt) / 4), "attach": len(sel)}

    @app.post("/api/cb/projects/{pid}/font-finder-prompt")
    def cb_font_finder_prompt(pid: str, body: dict = Body(...)):
        return {"prompt": cb.build_font_finder_prompt((body.get("recommendedText") or "").strip() or None)}

    @app.post("/api/cb/projects/{pid}/thumb-text-import")
    def cb_thumb_text_import(pid: str, body: dict = Body(...)):
        p = _load(pid)
        text = body.get("text") or ""
        if len(text.strip()) < 10:
            raise HTTPException(400, "Paste the AI's answer first.")
        rep = {"importedAt": time.time(), "ai": body.get("ai") if body.get("ai") in ("ChatGPT", "Claude", "Gemini") else "ChatGPT"}
        try:
            rep["data"] = cb._extract_json(text)
            rep["parsed"] = True
        except Exception:
            rep["raw"] = text.strip()[:6000]
            rep["parsed"] = False
        p.setdefault("analyses", {})["thumbtext"] = rep
        _save(p)
        return rep

    @app.post("/api/cb/projects/{pid}/script-batch-reset")
    def cb_script_batch_reset(pid: str):
        p = _load(pid)
        p.pop("scriptBatch", None)
        (p.get("analyses") or {}).pop("script", None)
        _save(p)
        return {"ok": True}

    @app.get("/api/cb/projects/{pid}/export")
    def cb_export(pid: str, kind: str = "title", fmt: str = "json"):
        p = _load(pid)
        rep = (p.get("analyses") or {}).get(kind)
        if not rep:
            raise HTTPException(404, "No analysis for that section yet.")
        name = re.sub(r"[^\w\-]+", "_", p.get("name") or "project")[:40]
        if fmt == "json":
            return _dl(json.dumps(rep, ensure_ascii=False, indent=1, default=str).encode(), f"{name}_{kind}.json", "application/json")
        if fmt == "md":
            return _dl(cb_markdown(p, kind, rep).encode(), f"{name}_{kind}.md", "text/markdown")
        raise HTTPException(400, "unknown format")


def _need_input(p, kind):
    if kind == "title" and not cb._title_list(p):
        raise HTTPException(400, "Add at least one of your titles first.")
    if kind == "script" and not cb._script_list(p):
        raise HTTPException(400, "Add your script (paste it or drop a file) first.")
    if kind == "thumbnail" and not (p.get("thumbs") or []):
        raise HTTPException(400, "Upload at least one thumbnail first.")


def _read_doc(raw: bytes, name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext == ".docx":
        import io
        try:
            import docx
            return "\n".join(par.text for par in docx.Document(io.BytesIO(raw)).paragraphs)
        except Exception:
            return ""
    if ext == ".pdf":
        import io
        try:
            from pypdf import PdfReader
            return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(raw)).pages)
        except Exception:
            try:
                from PyPDF2 import PdfReader as R2
                return "\n".join((pg.extract_text() or "") for pg in R2(io.BytesIO(raw)).pages)
            except Exception:
                return ""
    return raw.decode("utf-8", errors="replace")


def cb_markdown(p, kind, rep):
    L = [f"# {kind.title()} Analysis — {p.get('name') or ''}", "", f"Overall score: {rep.get('overall')}/10 — {rep.get('verdictBand')}", ""]
    if rep.get("strengths"):
        L += ["## Strengths"] + [f"- {x}" for x in rep["strengths"]] + [""]
    if rep.get("weaknesses"):
        L += ["## Weaknesses"] + [f"- {x}" for x in rep["weaknesses"]] + [""]
    if kind == "title" and rep.get("alternatives"):
        L += ["## Alternatives"] + [f"- {a['title']} — {a['why']}" for a in rep["alternatives"]]
        if rep.get("bestTitle"):
            L += ["", f"Best: {rep['bestTitle'].get('title')} — {rep['bestTitle'].get('why')}"]
        L += [""]
    if kind == "script" and rep.get("actionPlan"):
        L += ["## Action plan"] + [f"- {x}" for x in rep["actionPlan"]] + ["", f"Verdict: {rep.get('finalVerdict')}", ""]
    L += ["## Policy re-check"]
    for r in rep.get("policyRecheck", []):
        L.append(f"- [{r['applies'].upper()}] {r['condition']} → {r['type']} · Fix: {r['fix']}" + (f" ({r['evidence']})" if r.get("evidence") else ""))
    return "\n".join(L)


def _dl(data, filename, mime):
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
