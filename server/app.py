"""Adlevelify Avenger 1 — localhost dashboard server.

Run:  python server/app.py      then open http://localhost:8765
"""
from __future__ import annotations

import io
import json
import re
import os
import secrets
import shutil
import sys
import threading
import time
import urllib.request
import uuid
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import exports
import store
from analyzer import lite
lite.apply()
import license_client  # noqa: E402
import textstats as ts
import thumbs
import transcripts
import youtube_api

PORT = 8765
DASH = store.ROOT / "dashboard"
PAIR_FILE = store.DATA / "pairing.json"
SETTINGS_FILE = store.DATA / "settings.json"

app = FastAPI(title="Adlevelify Avenger 1")
app.add_middleware(CORSMiddleware, allow_origin_regex=r"(chrome-extension://.*|http://(localhost|127\.0\.0\.1)(:\d+)?)",
                   allow_methods=["*"], allow_headers=["*"])

# ---------------------------------------------------------------- state
def _read(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


pairing = _read(PAIR_FILE, {})
settings = _read(SETTINGS_FILE, {"apiKey": "", "timezone": "", "transcriptLang": "en"})
pending_codes: dict[str, dict] = {}
jobs: dict[str, dict] = {}
ext_seen = {"at": 0, "version": None}
lock = threading.Lock()


def _save_pairing():
    PAIR_FILE.write_text(json.dumps(pairing), encoding="utf-8")


def _norm_code(c: str) -> str:
    c = "".join(ch for ch in (c or "").upper() if ch.isalnum())
    return c[:3] + "-" + c[3:6] if len(c) == 6 else c


def require_ext(token: str | None):
    if not pairing.get("token") or token != pairing["token"]:
        raise HTTPException(401, "not paired")
    ext_seen["at"] = time.time()


def new_job(kind: str, **kw) -> dict:
    j = {"id": uuid.uuid4().hex[:12], "type": kind, "status": "pending", "createdAt": time.time(), "progress": {}, "results": [], **kw}
    with lock:
        jobs[j["id"]] = j
    return j


@app.middleware("http")
async def _no_stale_dashboard(request: Request, call_next):
    """Dashboard files must never come from the browser cache — otherwise an update keeps showing the old pages."""
    resp = await call_next(request)
    if not request.url.path.startswith("/api/") and not request.url.path.startswith("/fonts/"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.middleware("http")
async def _ext_version(request: Request, call_next):
    v = request.headers.get("x-ext-version")
    if v and request.url.path.startswith("/api/ext/"):
        ext_seen["version"] = v
    return await call_next(request)


@app.middleware("http")
async def _license_gate(request: Request, call_next):
    """When licensing is on, everything is blocked until the access code is activated on this PC."""
    if not license_client.enabled():
        return await call_next(request)
    p = request.url.path
    allow = (p.startswith("/api/license/") or p in ("/activate", "/activate.html", "/favicon.ico")
             or p.startswith("/fonts/") or p == "/api/ping")
    if allow:
        return await call_next(request)
    try:
        ok = license_client.status().get("unlocked", False)
    except Exception:
        ok = False
    if ok:
        return await call_next(request)
    if p.startswith("/api/"):
        return JSONResponse({"detail": license_client.status().get("reason") or "Locked", "locked": True}, status_code=401)
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/activate")


def _gone(j):
    j["status"] = "cancelled"
    if not any("deleted from the library" in n for n in j.get("notes", [])):
        j.setdefault("notes", []).append(GONE_NOTE)


GONE_NOTE = "This channel was deleted from the library while the job was running, so the job stopped. Restore it under “Recently deleted” on the Channel JSON Scraper page, then run it again."


# ---------------------------------------------------------------- pairing
@app.post("/api/pair/offer")
def pair_offer(body: dict = Body(...)):
    code = _norm_code(body.get("code"))
    pending_codes[code] = {"extensionId": body.get("extensionId"), "version": body.get("version"), "at": time.time(), "token": None}
    return {"ok": True}


@app.get("/api/pair/claim")
def pair_claim(code: str):
    p = pending_codes.get(_norm_code(code))
    if not p:
        return {"known": False}
    if p["token"]:
        pending_codes.pop(_norm_code(code), None)
        return {"token": p["token"]}
    return {"known": True}


@app.post("/api/pair/confirm")
def pair_confirm(body: dict = Body(...)):
    code = _norm_code(body.get("code"))
    p = pending_codes.get(code)
    if not p or time.time() - p["at"] > 900:
        raise HTTPException(404, "Code not found or expired. Generate a new code in the extension (Pair tab).")
    token = secrets.token_urlsafe(24)
    p["token"] = token
    pairing.clear()
    pairing.update({"token": token, "extensionId": p["extensionId"], "version": p["version"], "pairedAt": time.time()})
    _save_pairing()
    ext_seen["at"] = time.time()
    return {"ok": True, "extensionId": p["extensionId"]}


@app.post("/api/pair/reset")
def pair_reset():
    pairing.clear()
    _save_pairing()
    return {"ok": True}


# ---------------------------------------------------------------- extension endpoints
@app.post("/api/ext/hello")
def ext_hello(body: dict = Body(default={}), x_pair_token: str | None = Header(None)):
    require_ext(x_pair_token)
    ext_seen["version"] = body.get("version")
    return {"ok": True, "settings": {"apiKey": settings.get("apiKey", "")}}


@app.post("/api/ext/jobs/next")
def ext_next(x_pair_token: str | None = Header(None)):
    require_ext(x_pair_token)
    with lock:
        for j in sorted(jobs.values(), key=lambda j: j["createdAt"]):
            if j["status"] == "pending" and j["type"] in ("scrape_channels", "fill_videos"):
                j["status"] = "running"
                j["startedAt"] = time.time()
                send = {k: j[k] for k in ("id", "type", "urls", "options", "videoIds", "want", "channelId", "incremental", "knownIds") if k in j}
                return {"job": send, "settings": {"apiKey": settings.get("apiKey", "")}}
    return {"job": None, "settings": {"apiKey": settings.get("apiKey", "")}}


@app.post("/api/ext/progress")
def ext_progress(body: dict = Body(...), x_pair_token: str | None = Header(None)):
    require_ext(x_pair_token)
    j = jobs.get(body.get("jobId"))
    if j and j["status"] == "cancelled":
        return {"ok": True, "cancelled": True}          # tells the extension to stop
    if j:
        j["progress"][body.get("url") or "videos"] = {k: body.get(k) for k in ("stage", "done", "total", "current", "error")}
        if body.get("stage") == "done" and j["status"] != "cancelled":
            j["status"] = "done"
        if body.get("stage") == "error" and j["type"] == "scrape_channels":
            j["errors"] = j.get("errors", []) + [f'{body.get("url")}: {body.get("error")}']
            _maybe_finish(j)
    return {"ok": True}


def _maybe_finish(j):
    if j["status"] == "cancelled":
        return
    if j["type"] == "scrape_channels" and len(j["results"]) + len(j.get("errors", [])) >= len(j.get("urls", [])):
        j["status"] = "done"


@app.post("/api/ext/transcript")
def ext_transcript(body: dict = Body(...), x_pair_token: str | None = Header(None)):
    """Extension asks the server to try the Android method (the server can send an app user-agent)."""
    require_ext(x_pair_token)
    try:
        return transcripts.android_transcript(body["videoId"], body.get("lang") or "en")
    except Exception as e:
        return {"transcript": {"status": "blocked", "segments": [], "text": "", "note": f"server: {str(e)[:120]}"}, "tags": []}


@app.post("/api/ext/channel")
def ext_channel(body: dict = Body(...), x_pair_token: str | None = Header(None)):
    require_ext(x_pair_token)
    j = jobs.get(body.get("jobId") or "")
    if j and j["status"] == "cancelled":
        return {"ok": True, "cancelled": True, "saved": False}   # never overwrite a pack from a cancelled run
    try:
        if j and j.get("incremental") and j.get("channelKey"):
            res = store.append_new(j["channelKey"], body["data"])
            key = j["channelKey"]
            j.setdefault("notes", []).append(f"Latest Data: added {res['added']} new video(s) — {res['total']} total." if res["added"] else "Latest Data: already up to date.")
        else:
            key = store.save(body["data"])
    except ValueError as e:
        if j:
            j.setdefault("errors", []).append(str(e)); _maybe_finish(j)
        return {"ok": True, "saved": False, "error": str(e)}
    errs = sum(1 for v in body["data"].get("videos") or [] if v.get("errors"))
    if j and errs:
        j.setdefault("notes", []).append(f"{(body['data'].get('channel') or {}).get('title') or key}: {errs} videos had errors — see the red/amber rows")
    folder = ((j or {}).get("options") or {}).get("folder") or body.get("folder") or ""
    if folder:
        store.assign([key], folder)
    if j:
        j["results"].append(key)
        _maybe_finish(j)
    return {"ok": True, "key": key}


@app.post("/api/ext/videos")
def ext_videos(body: dict = Body(...), x_pair_token: str | None = Header(None)):
    require_ext(x_pair_token)
    j = jobs.get(body.get("jobId") or "")
    key = (j or {}).get("channelKey") or body.get("channelId")
    try:
        store.merge_videos(key, body.get("videos") or [])
    except store.ChannelGone:
        if j:
            _gone(j)
        return {"ok": False, "cancelled": True}
    return {"ok": True}


# ---------------------------------------------------------------- dashboard API
def _system():
    ollama = None
    try:
        if lite.ON:
            raise RuntimeError("lite")
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=0.6) as r:
            ollama = [m["name"] for m in json.loads(r.read()).get("models", [])]
    except Exception:
        pass
    try:
        import yt_dlp  # noqa: F401
        ytdlp = True
    except Exception:
        ytdlp = False
    from analyzer.media import ffmpeg_bin
    return {"ffmpeg": all(ffmpeg_bin()), "tesseract": thumbs.ocr_available(), "ytdlp": ytdlp,
            "ollama": ollama is not None, "ollamaModels": ollama or [], "python": sys.version.split()[0], "lite": lite.ON}


_sys_cache = {"at": 0, "v": None}


@app.get("/api/status")
def status():
    if time.time() - _sys_cache["at"] > 30:
        _sys_cache.update(at=time.time(), v=_system())
    recent = sorted(jobs.values(), key=lambda j: j["createdAt"], reverse=True)[:15]
    return {
        "paired": bool(pairing.get("token")),
        "lite": lite.ON,
        "extension": {"id": pairing.get("extensionId"), "version": ext_seen["version"] or pairing.get("version"),
                      "lastSeen": ext_seen["at"], "online": time.time() - ext_seen["at"] < 75},
        "jobs": recent,
        "system": _sys_cache["v"],
        "settings": {**settings, "apiKey": bool(settings.get("apiKey"))},
        "folders": store.load_lib()["folders"],
    }


# ---------------------------------------------------------------- UI state (tool reopens where you left it)
UI_FILE = store.DATA / "ui_state.json"


@app.get("/api/ui")
def get_ui():
    return _read(UI_FILE, {})


@app.post("/api/ui")
def save_ui(body: dict = Body(...)):
    UI_FILE.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return {"ok": True}


# ---------------------------------------------------------------- backup / restore / clear history
@app.get("/api/backup")
def backup():
    """One .zip with every channel pack, older versions, folders and UI state (API key NOT included)."""
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for sub in ("channels", "history"):
            for f in (store.DATA / sub).rglob("*.json"):
                zf.write(f, f"{sub}/{f.relative_to(store.DATA / sub).as_posix()}")
        for name in ("library.json", "ui_state.json"):
            if (store.DATA / name).exists():
                zf.write(store.DATA / name, name)
        zf.writestr("settings.json", json.dumps({**settings, "apiKey": ""}))
        zf.writestr("README.txt", "Adlevelify Avenger 1 backup. Restore it from the Channel JSON Scraper page → Save & history → Restore backup.")
    return Response(z.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="avenger_backup_{time.strftime("%Y%m%d_%H%M")}.zip"'})


@app.post("/api/backup/restore")
def restore_backup(body: dict = Body(...)):
    """body: {b64: base64 of the backup zip}. Adds/updates channels (current packs are kept as versions), merges folders."""
    import base64
    try:
        zf = zipfile.ZipFile(io.BytesIO(base64.b64decode(body["b64"])))
    except Exception:
        raise HTTPException(400, "That file is not an Avenger backup .zip")
    names = zf.namelist()
    if not any(n.startswith("channels/") for n in names):
        raise HTTPException(400, "No channels found in this backup")
    restored = 0
    for n in names:
        if n.startswith("history/") and n.endswith(".json"):
            parts = n.split("/")
            if len(parts) == 3 and re.fullmatch(r"[\w@\-]+", parts[1]) and re.fullmatch(r"\d+\.json", parts[2]):
                d = store.HISTORY / parts[1]
                d.mkdir(parents=True, exist_ok=True)
                if not (d / parts[2]).exists():
                    (d / parts[2]).write_bytes(zf.read(n))
    for n in names:
        if n.startswith("channels/") and n.endswith(".json"):
            try:
                store.save(json.loads(zf.read(n)))
                restored += 1
            except Exception:
                pass
    if "library.json" in names:
        try:
            lib_in = json.loads(zf.read("library.json"))
            lib = store.load_lib()
            for f in lib_in.get("folders", []):
                if f not in lib["folders"]:
                    lib["folders"].append(f)
            for k, f in lib_in.get("assign", {}).items():
                lib["assign"].setdefault(k, f)
            store.save_lib(lib)
        except Exception:
            pass
    return {"ok": True, "channels": restored}


@app.post("/api/history/clear")
def clear_history(body: dict = Body(...)):
    what = body.get("what")
    removed = 0
    if what == "jobs":
        with lock:
            for jid in [k for k, j in jobs.items() if j["status"] not in ("pending", "running")]:
                jobs.pop(jid); removed += 1
    elif what == "versions":          # older versions + recently deleted
        if store.HISTORY.exists():
            for d in store.HISTORY.iterdir():
                if d.is_dir():
                    removed += len(list(d.glob("*.json"))); shutil.rmtree(d, ignore_errors=True)
    elif what == "all":
        if body.get("confirm") != "DELETE":
            raise HTTPException(400, "Type DELETE to confirm")
        if any(j["status"] in ("pending", "running") for j in jobs.values()):
            raise HTTPException(400, "A job is still running — cancel it first")
        for sub in ("channels", "history"):
            dd = store.DATA / sub
            removed += len(list(dd.rglob("*.json")))
            shutil.rmtree(dd, ignore_errors=True)
            dd.mkdir(parents=True, exist_ok=True)
        store.save_lib({"folders": [], "assign": {}})
        with lock:
            for jid in [k for k, j in jobs.items() if j["status"] not in ("pending", "running")]:
                jobs.pop(jid)
    else:
        raise HTTPException(400, "unknown")
    return {"ok": True, "removed": removed}


# ---------------------------------------------------------------- one-video tag check (compare with Tag Extractor)
@app.post("/api/tags/check")
def tags_check(body: dict = Body(...)):
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([\w-]{11})", body.get("url", "")) or re.fullmatch(r"([\w-]{11})", body.get("url", "").strip())
    if not m:
        raise HTTPException(400, "Paste a YouTube video link")
    vid = m.group(1)
    out = {"videoId": vid, "sources": []}
    if settings.get("apiKey"):
        try:
            api = youtube_api.Api(settings["apiKey"])
            j = api.get("videos", part="snippet", id=vid)
            it = (j.get("items") or [None])[0]
            out["title"] = it and it["snippet"]["title"]
            out["sources"].append({"source": "YouTube Data API (official)", "tags": (it or {}).get("snippet", {}).get("tags", []) if it else [], "note": "" if it else "video not found"})
        except Exception as e:
            out["sources"].append({"source": "YouTube Data API (official)", "tags": None, "note": str(e)[:160]})
    else:
        out["sources"].append({"source": "YouTube Data API (official)", "tags": None, "note": "no API key saved"})
    try:
        out["sources"].append({"source": "Video page (what Tag Extractor reads)", **transcripts.page_tags_detail(vid)})
    except Exception as e:
        out["sources"].append({"source": "Video page (what Tag Extractor reads)", "tags": None, "note": str(e)[:160]})
    try:
        pr = transcripts.player(vid)
        out["sources"].append({"source": "Android player", "tags": (pr.get("videoDetails") or {}).get("keywords") or [],
                               "note": (pr.get("playabilityStatus") or {}).get("reason") or ""})
    except Exception as e:
        out["sources"].append({"source": "Android player", "tags": None, "note": str(e)[:160]})
    ok = [s["tags"] for s in out["sources"] if s.get("tags")]
    out["verdict"] = ("Tags found." if ok else
                      "No source returned tags — the creator most likely added none (Tag Extractor would show only YouTube's default 'video, sharing, camera phone…')."
                      if any(s.get("tags") == [] for s in out["sources"]) else "Couldn't check — every source failed (see notes).")
    return out


@app.post("/api/settings")
def save_settings(body: dict = Body(...)):
    for k in ("apiKey", "timezone", "transcriptLang"):
        if k in body:
            settings[k] = body[k]
    SETTINGS_FILE.write_text(json.dumps(settings), encoding="utf-8")
    return {"ok": True}


@app.post("/api/jobs")
def create_job(body: dict = Body(...)):
    kind = body.get("type")
    if kind == "scrape_channels":
        urls = [u.strip() for u in body.get("urls") or [] if u.strip()]
        if not urls:
            raise HTTPException(400, "No channel URLs")
        opts = body.get("options") or {}
        mode = opts.get("mode", "extension")
        if mode in ("api", "hybrid"):
            if not settings.get("apiKey"):
                raise HTTPException(400, "API and Hybrid modes need a YouTube API key — add it in System check.")
            j = new_job("api_scrape", urls=urls, options=opts)
            j["status"] = "running"
            threading.Thread(target=_run_api_scrape, args=(j,), daemon=True).start()
            return {"job": j, "extensionId": pairing.get("extensionId")}
        j = new_job(kind, urls=urls, options=opts)
    elif kind == "fill_videos":
        key = body["channelKey"]
        doc = store.load(key)
        want = body.get("want") or ["transcript"]
        ids = body.get("videoIds") or [v["videoId"] for v in doc["videos"] if _missing(v, want)]
        if not ids:
            return {"job": None, "message": "Nothing missing — every video already has this data."}
        j = new_job(kind, channelKey=key, channelId=key, videoIds=ids, want=want)
    else:
        raise HTTPException(400, "unknown job type")
    if not pairing.get("token"):
        j["status"] = "pending"
        j["note"] = "Extension not paired — the job will start once you pair it."
    return {"job": j, "extensionId": pairing.get("extensionId")}


def _missing(v, want):
    if "transcript" in want and (v.get("transcript") or {}).get("status") != "ok" and (v.get("transcript") or {}).get("status") != "none":
        return True
    if ("tags" in want or "description" in want) and not (v.get("fetched") or {}).get("details"):
        return True
    return False


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str):
    j = jobs.get(jid)
    if j and j["status"] in ("pending", "running"):
        j["status"] = "cancelled"
        if j["type"] in ("scrape_channels", "fill_videos"):
            j.setdefault("notes", []).append("Cancelled — the extension stops at the next video and saves nothing.")
        elif j["type"] == "video_analyze":
            j.setdefault("notes", []).append("Cancelled — finished stages are cached, so running again continues quickly.")
        else:
            j.setdefault("notes", []).append("Cancelled.")
    return {"ok": True}


@app.get("/api/channels")
def channels():
    return store.list_channels()


@app.get("/api/channels/{key}")
def channel(key: str, lite: int = 1):
    try:
        doc = store.load(key)
    except KeyError:
        raise HTTPException(404, "channel not found")
    if lite:
        for v in doc["videos"]:
            t = v.get("transcript")
            if isinstance(t, dict):
                text = t.get("text") or ""
                v["transcript"] = {k: t.get(k) for k in ("status", "language", "auto", "source", "note", "attempts")}
                v["transcript"].update(wordCount=t.get("wordCount") or len(text.split()), preview=text[:280], hasSegments=bool(t.get("segments")))
    return doc


@app.get("/api/channels/{key}/videos/{vid}/transcript")
def transcript(key: str, vid: str):
    doc = store.load(key)
    for v in doc["videos"]:
        if v["videoId"] == vid:
            return v.get("transcript") or {"status": "not fetched"}
    raise HTTPException(404)


@app.delete("/api/channels/{key}")
def delete_channel(key: str):
    store.delete(key)
    for j in jobs.values():
        if j["status"] in ("pending", "running") and key in [j.get("channelKey"), *(j.get("results") or [])]:
            j["status"] = "cancelled"
            j.setdefault("notes", []).append(GONE_NOTE)
    return {"ok": True}


@app.post("/api/import")
def import_json(body: dict = Body(...)):
    """body.items: list of {name, text} (raw file contents or pasted JSON)."""
    saved, errors = [], []
    for it in body.get("items") or []:
        name = it.get("name") or "pasted"
        try:
            parsed = json.loads(it["text"])
            docs = parsed if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict) and "videos" in parsed[0] else [parsed]
            for d in docs:
                saved.append(store.save(d))
        except Exception as e:
            errors.append(f"{name}: {e}")
    return {"saved": saved, "errors": errors}


@app.get("/api/channels/{key}/raw")
def raw(key: str):
    doc = store.load(key)  # validates the key
    name = store.slug(doc["channel"].get("title") or key)
    return FileResponse(store.CHANNELS / f"{key}.json", media_type="application/json", filename=f"{name}.json")


# ---------------------------------------------------------------- word frequency
def _wordfreq(keys, fields, top, min_len, stop, ignore_yt):
    docs = [store.load(k) for k in keys]
    allv = [v for d in docs for v in d["videos"]]
    combined = ts.word_freq(allv, fields, top, min_len, stop, ignore_yt)
    per = {k: ts.word_freq(d["videos"], fields, top, min_len, stop, ignore_yt) for k, d in zip(keys, docs)}
    titled = [(d["channel"].get("title") or k, per[k]) for k, d in zip(keys, docs)]
    return {"combined": combined, "perChannel": per, "perChannelTitled": titled,
            "channels": {k: d["channel"].get("title") for k, d in zip(keys, docs)}}


@app.post("/api/wordfreq")
def wordfreq(body: dict = Body(...)):
    keys = body.get("keys") or []
    fields = body.get("fields") or list(ts.FIELDS)
    res = _wordfreq(keys, fields, int(body.get("top", 50)), int(body.get("minLen", 3)), body.get("stopwords", True), body.get("ignoreYt", True))
    res.pop("perChannelTitled")
    return res


# ---------------------------------------------------------------- thumbnails
@app.get("/api/thumb/{vid}.jpg")
def thumb(vid: str, q: str = "mqdefault"):
    p = thumbs.fetch(vid, q) or thumbs.fetch(vid)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.post("/api/thumbs/ocr")
def thumbs_ocr(body: dict = Body(...)):
    if lite.ON:
        raise HTTPException(400, "Lite mode doesn't read text on this PC. The Thumbnail Analyzer's outside AI (ChatGPT / Claude) reads thumbnail text instead.")
    if not thumbs.ocr_available():
        raise HTTPException(400, "Tesseract OCR is not installed. Install it (see README → Optional tools) and restart the dashboard.")
    keys = body.get("keys") or []
    redo = body.get("redo", False)
    j = new_job("ocr", channelKeys=keys)
    j["status"] = "running"

    def run():
        targets = []
        for k in keys:
            d = store.load(k)
            targets += [(k, v["videoId"]) for v in d["videos"] if redo or v.get("thumbnailText") is None]
        done = 0
        stats = {"withText": 0}
        results: dict[str, dict] = {}
        for k, vid in targets:
            if j["status"] == "cancelled":
                break
            j["progress"]["ocr"] = {"stage": "Reading thumbnail text", "done": done, "total": len(targets)}
            try:
                txt = thumbs.ocr(vid)
                if txt is None:
                    raise RuntimeError("thumbnail image could not be downloaded")
                results.setdefault(k, {})[vid] = txt
                stats["withText"] += 1 if txt.strip() else 0
            except Exception as e:
                j.setdefault("errors", []).append(f"{vid}: {str(e)[:200]}")
            done += 1
            if done % 20 == 0 or done == len(targets):
                for kk, m in results.items():
                    with store._lock:
                        d = store.load(kk)
                        for v in d["videos"]:
                            if v["videoId"] in m:
                                v["thumbnailText"] = m[v["videoId"]]
                        store.write(kk, d)
                results.clear()
        j["progress"]["ocr"] = {"stage": "done", "done": done, "total": len(targets)}
        errs = len(j.get("errors", []))
        if not targets:
            j.setdefault("notes", []).append("All thumbnails in these channels were already read. Use the button again after a re-scrape.")
        else:
            j.setdefault("notes", []).append(f"Read {done - errs} of {len(targets)} thumbnails ({stats['withText']} had text)." + (f" {errs} failed." if errs else ""))
        if j["status"] == "cancelled":
            return
        j["status"] = "error" if targets and errs == len(targets) else "done"

    threading.Thread(target=run, daemon=True).start()
    return {"job": j}


@app.post("/api/thumbs/zip")
def thumbs_zip(body: dict = Body(...)):
    keys = body.get("keys") or []
    quality = body.get("quality", "best")
    sort = body.get("sort", "latest")
    docs = {k: store.load(k) for k in keys}
    thumbs.prefetch([v["videoId"] for d in docs.values() for v in d["videos"]], quality)
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_STORED) as zf:
        for k, d in docs.items():
            folder = store.slug(d["channel"].get("title") or k)
            for i, v in enumerate(ts.sort_videos(d["videos"], sort), 1):
                p = thumbs.fetch(v["videoId"], quality)
                if p:
                    title = store.slug(v.get("title") or "")[:60]
                    zf.write(p, f"{folder}/{i:04d}_{v['videoId']}_{title}.jpg")
    return Response(z.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="thumbnails_{time.strftime("%Y%m%d")}.zip"'})


# ---------------------------------------------------------------- yt-dlp fallback (server-side transcripts)
def _ytdlp_one(vid, lang):
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "no_warnings": True}) as y:
        info = y.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
    manual, auto = info.get("subtitles") or {}, info.get("automatic_captions") or {}
    for src, is_auto in ((manual, False), (auto, True)):
        code = next((c for c in src if c == lang), None) or next((c for c in src if c.startswith(lang)), None)
        if not code:
            continue
        fmt = next((f for f in src[code] if f.get("ext") == "json3"), None)
        if not fmt:
            continue
        req = urllib.request.Request(fmt["url"], headers=thumbs.UA)
        segs = transcripts.parse_caption_body(urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace"))
        if segs:
            text = " ".join(s["text"] for s in segs)
            return {"videoId": vid, "transcript": {"status": "ok", "language": code, "auto": is_auto, "source": "yt-dlp",
                                                     "segments": segs, "text": text, "wordCount": len(text.split())},
                    "tags": info.get("tags") or None}
    return {"videoId": vid, "transcript": {"status": "blocked" if (manual or auto) else "none", "segments": [], "text": "",
                                           "note": "yt-dlp: caption download refused" if (manual or auto) else "No captions."}}


def _ytdlp_run(j, key, ids, lang):
    batch = []
    for i, vid in enumerate(ids):
        if j["status"] == "cancelled":
            break
        j["progress"]["ytdlp"] = {"stage": "yt-dlp transcripts", "done": i, "total": len(ids)}
        try:
            batch.append(_ytdlp_one(vid, lang))
        except Exception as e:
            batch.append({"videoId": vid, "error": f"yt-dlp: {str(e)[:200]}"})
        if len(batch) >= 10 or i == len(ids) - 1:
            try:
                store.merge_videos(key, batch)
            except store.ChannelGone:
                _gone(j); return
            batch = []
        time.sleep(1.0)
    j["progress"]["ytdlp"] = {"stage": "done", "done": len(ids), "total": len(ids)}


@app.post("/api/fill/ytdlp")
def fill_ytdlp(body: dict = Body(...)):
    return fill_server(body)


# ---------------------------------------------------------------- API / Hybrid scraping (server side)
def _server_transcripts(j, key, video_ids, lang, label):
    """Server transcripts. On a YouTube rate limit it waits once, then stops and returns the rest
    (Hybrid hands those to the extension). Returns ids that still have no transcript."""
    left, batch = [], []
    backed_off = False
    for i, vid in enumerate(video_ids):
        if j["status"] == "cancelled":
            break
        j["progress"][label] = {"stage": "Transcripts (server)", "done": i, "total": len(video_ids)}
        try:
            r = transcripts.android_transcript(vid, lang)
            if r["transcript"]["status"] == "rate-limited" and not backed_off:
                backed_off = True
                j["progress"][label] = {"stage": "YouTube rate limit — waiting 60 s", "done": i, "total": len(video_ids)}
                time.sleep(int(os.environ.get("AVENGER_RL_WAIT", "60")))
                r = transcripts.android_transcript(vid, lang)
            if r["transcript"]["status"] == "rate-limited":
                rest = video_ids[i:]
                note = "YouTube rate-limited this PC's server requests (HTTP 429)."
                try:
                    store.merge_videos(key, batch + [{"videoId": v, "transcript": {"status": "blocked", "segments": [], "text": "", "note": note + " Use 'Fetch missing via extension' or retry later.", "attempts": r.get("attempts", [])}} for v in rest])
                except store.ChannelGone:
                    _gone(j); return []
                j.setdefault("notes", []).append(f"{note} Stopped server transcripts after {i} videos; {len(rest)} left.")
                j["progress"][label] = {"stage": "Stopped: rate limit", "done": i, "total": len(video_ids)}
                return left + rest
            upd = {"videoId": vid, "transcript": {**r["transcript"], "attempts": r.get("attempts", [])}}
            if r.get("tags"):
                upd["tags"] = r["tags"]
            batch.append(upd)
            if r["transcript"]["status"] == "blocked":
                left.append(vid)
        except Exception as e:
            batch.append({"videoId": vid, "transcript": {"status": "blocked", "segments": [], "text": "", "note": f"server: {str(e)[:120]}"}})
            left.append(vid)
        if len(batch) >= 10 or i == len(video_ids) - 1:
            try:
                store.merge_videos(key, batch)
            except store.ChannelGone:
                _gone(j)
                return []
            batch = []
        time.sleep(0.6)
    if batch:
        try:
            store.merge_videos(key, batch)
        except store.ChannelGone:
            _gone(j); return []
    j["progress"][label] = {"stage": "Transcripts (server)", "done": len(video_ids), "total": len(video_ids)}
    return left


def _run_api_scrape(j):
    opts = j.get("options") or {}
    mode = opts.get("mode")
    lang = settings.get("transcriptLang") or "en"
    try:
        api = youtube_api.Api(settings.get("apiKey", ""))
    except Exception as e:
        j["status"] = "error"; j["errors"] = [str(e)]; return
    for url in j["urls"]:
        if j["status"] == "cancelled":
            break
        def prog(**k):
            j["progress"][url] = {"stage": k.get("stage"), "done": k.get("done"), "total": k.get("total")}
        try:
            doc = youtube_api.scrape(api, url, tuple(opts.get("tabs") or ["videos"]), int(opts.get("maxVideos") or 0), prog)
            key = store.save(doc)
            if opts.get("folder"):
                store.assign([key], opts["folder"])
            j["results"].append(key)
            j["quotaUnits"] = api.units
            if opts.get("transcripts", True):
                ids = [v["videoId"] for v in doc["videos"]]
                left = _server_transcripts(j, key, ids, lang, url + " · transcripts")
                if j["status"] == "cancelled":
                    break
                if mode == "hybrid" and left:
                    if pairing.get("token"):
                        fj = new_job("fill_videos", channelKey=key, channelId=key, videoIds=left, want=["transcript"])
                        j.setdefault("notes", []).append(f"{len(left)} transcripts handed to the extension (job {fj['id']}).")
                    else:
                        j.setdefault("notes", []).append(f"{len(left)} transcripts still blocked — pair the extension and click 'Fetch missing'.")
            prog(stage="done", done=1, total=1)
        except store.ChannelGone:
            _gone(j); break
        except Exception as e:
            j.setdefault("errors", []).append(f"{url}: {type(e).__name__}: {e}")
    j["status"] = "done" if j["status"] != "cancelled" else "cancelled"


def _run_api_update(j):
    """'Latest Data' via the YouTube API: fetch only videos newer than those already stored, then merge."""
    opts = j.get("options") or {}
    key = j["channelKey"]
    lang = settings.get("transcriptLang") or "en"
    try:
        api = youtube_api.Api(settings.get("apiKey", ""))
    except Exception as e:
        j["status"] = "error"; j["errors"] = [str(e)]; return
    try:
        doc = store.load(key)
    except KeyError:
        j["status"] = "error"; j["errors"] = ["Channel not found"]; return
    url = (doc.get("input") or {}).get("url") or (doc.get("channel") or {}).get("url") or key
    tabs = tuple(opts.get("tabs") or (doc.get("input") or {}).get("tabs") or ["videos"])
    known = [v["videoId"] for v in doc.get("videos") or [] if v.get("videoId")]

    def prog(**k):
        j["progress"][url] = {"stage": k.get("stage"), "done": k.get("done"), "total": k.get("total")}
    try:
        nd = youtube_api.scrape(api, url, tabs, 0, prog, known_ids=known)
        res = store.append_new(key, nd)
        if opts.get("folder"):
            store.assign([key], opts["folder"])
        j["quotaUnits"] = api.units
        j["results"].append(key)
        j["notes"] = [f"Latest Data: added {res['added']} new video(s) — {res['total']} total." if res["added"] else "Latest Data: already up to date — no new videos."]
        if opts.get("transcripts", True) and res["added"]:
            new_ids = [v["videoId"] for v in nd.get("videos") or []]
            _server_transcripts(j, key, new_ids, lang, url + " · transcripts")
        prog(stage="done", done=1, total=1)
    except store.ChannelGone:
        _gone(j)
    except Exception as e:
        j.setdefault("errors", []).append(f"{type(e).__name__}: {e}")
    j["status"] = "done" if j["status"] != "cancelled" else "cancelled"


@app.post("/api/channels/{key}/update")
def channel_update(key: str, body: dict = Body(default={})):
    """Latest Data — add only new uploads to an existing channel pack (never re-pulls old videos)."""
    try:
        doc = store.load(key)
    except KeyError:
        raise HTTPException(404, "Channel not found")
    url = (doc.get("input") or {}).get("url") or (doc.get("channel") or {}).get("url")
    tabs = (doc.get("input") or {}).get("tabs") or ["videos"]
    known = [v["videoId"] for v in doc.get("videos") or [] if v.get("videoId")]
    if settings.get("apiKey"):
        j = new_job("api_update", channelKey=key, options={"transcripts": True, "tabs": tabs})
        j["status"] = "running"
        threading.Thread(target=_run_api_update, args=(j,), daemon=True).start()
        return {"job": j}
    if not url:
        raise HTTPException(400, "This pack has no stored channel URL — re-scrape it once, then Latest Data will work.")
    if not pairing.get("token"):
        raise HTTPException(400, "Latest Data needs a YouTube API key (add it in System check) or a paired extension.")
    j = new_job("scrape_channels", urls=[url], options={"mode": "extension", "tabs": tabs, "transcripts": True},
                incremental=True, knownIds=known, channelKey=key)
    j["status"] = "pending"
    wake = {"extensionId": pairing.get("extensionId")}
    return {"job": j, **wake}


@app.post("/api/fill/server")
def fill_server(body: dict = Body(...)):
    """Server fallback for missing transcripts/tags: Android client first, then yt-dlp if installed."""
    key = body["channelKey"]
    lang = body.get("lang") or settings.get("transcriptLang") or "en"
    doc = store.load(key)
    ids = body.get("videoIds") or [v["videoId"] for v in doc["videos"] if (v.get("transcript") or {}).get("status") not in ("ok", "none")]
    if not ids:
        return {"job": None, "message": "Nothing missing."}
    j = new_job("server_fill", channelKey=key, videoIds=ids)
    j["status"] = "running"

    def run():
        left = _server_transcripts(j, key, ids, lang, "server")
        if left:
            try:
                import yt_dlp  # noqa: F401
                j["progress"]["server"] = {"stage": "yt-dlp for the rest", "done": 0, "total": len(left)}
                _ytdlp_run(j, key, left, lang)
            except ImportError:
                pass
        j["status"] = "done" if j["status"] != "cancelled" else "cancelled"

    threading.Thread(target=run, daemon=True).start()
    return {"job": j}


# ---------------------------------------------------------------- library: folders & versions
@app.get("/api/library")
def library():
    return store.load_lib()


@app.post("/api/library/folder")
def lib_folder(body: dict = Body(...)):
    act = body.get("action", "add")
    try:
        if act == "add":
            store.add_folder(body["name"])
        elif act == "rename":
            store.rename_folder(body["name"], body["newName"])
        elif act == "remove":
            store.remove_folder(body["name"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    return store.load_lib()


@app.post("/api/library/assign")
def lib_assign(body: dict = Body(...)):
    store.assign(body.get("keys") or [], body.get("folder") or "")
    return {"ok": True}


@app.get("/api/deleted")
def deleted_channels():
    return store.deleted()


@app.get("/api/channels/{key}/versions")
def channel_versions(key: str):
    return store.versions(key)


@app.post("/api/channels/{key}/restore")
def channel_restore(key: str, body: dict = Body(...)):
    k = store.restore(key, str(body.get("version")))
    return {"ok": True, "key": k}


# ---------------------------------------------------------------- exports
@app.post("/api/export")
def export(body: dict = Body(...)):
    page = body.get("page", "channel")
    fmt = body.get("format", "xlsx")
    keys = body.get("keys") or []
    sort = body.get("sort", "latest")
    tz = body.get("tz") or settings.get("timezone") or "UTC"
    if page not in exports.PAGE_COLS or not keys:
        raise HTTPException(400, "bad export request")
    docs = [store.load(k) for k in keys]
    wf = None
    if page == "tags" and body.get("includeWordFreq", True):
        wf = _wordfreq(keys, body.get("fields") or list(ts.FIELDS), int(body.get("top", 50)), 3, True, True)
    stamp = time.strftime("%Y%m%d_%H%M")
    name = f"avenger_{page}_{stamp}"
    if fmt == "xlsx":
        data = exports.xlsx(page, docs, sort, tz, body.get("includeImages", True), wf)
        return _file(data, name + ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if fmt == "wordfreq_csv":
        wf = wf or _wordfreq(keys, body.get("fields") or list(ts.FIELDS), int(body.get("top", 50)), 3, True, True)
        return _file(exports.wordfreq_csv(wf), f"avenger_word_frequency_{stamp}.csv", "text/csv")
    if fmt == "csv":
        data, ext = exports.csv_export(page, docs, sort, tz, None)
        return _file(data, f"{name}.{ext}", "text/csv" if ext == "csv" else "application/zip")
    if fmt == "docx":
        if page == "thumbnails":
            raise HTTPException(400, "Word isn't useful for thumbnails — use XLSX (embeds the images) or the image ZIP.")
        data = exports.docx_export(page, docs, sort, tz, wf)
        return _file(data, name + ".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    if fmt == "json":
        return _file(exports.json_export(page, docs, sort), name + ".json", "application/json")
    raise HTTPException(400, "unknown format")


def _file(data: bytes, filename: str, mime: str):
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.exception_handler(KeyError)
def _keyerr(_req: Request, exc: KeyError):
    return JSONResponse({"detail": f"Channel not found: {exc}"}, status_code=404)


# ---------------------------------------------------------------- Phase 2: Video Analyzer
import va_api  # noqa: E402

va_api.mount(app, new_job, jobs, settings)
import ta_api  # noqa: E402
ta_api.mount(app, new_job, jobs, settings, {"pdir": va_api._pdir, "load": va_api._load, "save": va_api._save, "report": va_api.mount.report})
import sched_api  # noqa: E402
sched_api.mount(app, new_job, jobs, settings, {"pdir": va_api._pdir, "load": va_api._load, "save": va_api._save, "report": va_api.mount.report})
import final_api  # noqa: E402
final_api.mount(app, new_job, jobs, settings, {"pdir": va_api._pdir, "load": va_api._load, "save": va_api._save, "report": va_api.mount.report})

# ---------------------------------------------------------------- Phase 2: Content Comparison & Competitor Benchmarking
import cb_api  # noqa: E402
cb_api.mount(app, new_job, jobs, settings)

# ---------------------------------------------------------------- licensing + activation page
import license_api  # noqa: E402
license_api.mount(app, Body)


@app.get("/activate")
def activate_page():
    return FileResponse(DASH / "activate.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/ping")
def ping():
    return {"ok": True, "app": "adlevelify-avenger"}


# ---------------------------------------------------------------- static dashboard
app.mount("/", StaticFiles(directory=DASH, html=True), name="dashboard")

if __name__ == "__main__":
    import uvicorn
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    print(f"\n  Adlevelify Avenger 1 dashboard → http://localhost:{PORT}\n")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
