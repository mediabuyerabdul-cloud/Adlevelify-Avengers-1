"""HTTP API for Phase 4 — Upload Schedule Analyzer (uses the Video Analyzer's projects)."""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timezone

from fastapi import Body, HTTPException

import store
import youtube_api
from analyzer import schedule

CACHE = store.DATA / "schedule_cache"
CACHE.mkdir(parents=True, exist_ok=True)
DEFAULTS = {"content": "long", "tz": "Asia/Karachi", "audienceTz": "", "audiencePeaks": [], "perWeek": 0, "recencyDays": 0, "rankBy": "rel", "maxVideos": 500,
            "useRefs": True, "links": []}


def mount(app, new_job, jobs, settings, va):
    _pdir, _load, _save = va["pdir"], va["load"], va["save"]

    def sdir(pid):
        d = _pdir(pid) / "schedule"
        d.mkdir(exist_ok=True)
        return d

    def opts_of(p):
        return {**DEFAULTS, **(p.get("schedule") or {})}

    @app.get("/api/sched/projects/{pid}")
    def sched_state(pid: str):
        p = _load(pid)
        refs = []
        for k in ((p.get("refs") or {}).get("keys") or []):
            try:
                d = store.load(k)
                refs.append({"key": k, "title": (d.get("channel") or {}).get("title") or k, "videos": len(d.get("videos") or []),
                             "collected": d.get("statsUpdatedAt") or d.get("scrapedAt")})
            except Exception:
                pass
        reps = sorted((sdir(pid) / "reports").glob("*.json"), reverse=True) if (sdir(pid) / "reports").exists() else []
        return {"project": {k: p.get(k) for k in ("id", "name", "title")}, "options": opts_of(p), "refs": refs, "reports": [r.stem for r in reps],
                "hasKey": bool(settings.get("apiKey"))}

    @app.post("/api/sched/projects/{pid}/options")
    def sched_opts(pid: str, body: dict = Body(...)):
        p = _load(pid)
        o = opts_of(p)
        for k in DEFAULTS:
            if k in body:
                o[k] = body[k]
        if isinstance(o.get("links"), str):
            o["links"] = [l.strip() for l in o["links"].splitlines() if l.strip()]
        seen, links = set(), []
        for l in o["links"]:
            k = re.sub(r"^(https?://)?(www\.|m\.)?youtube\.com/", "", l.strip()).strip("/").lower()
            if k not in seen:
                seen.add(k); links.append(l.strip())
        if len(links) > 6:
            raise HTTPException(400, "Up to 6 channel links at a time.")
        o["links"] = links
        if isinstance(o.get("audiencePeaks"), str):
            o["audiencePeaks"] = [int(x) for x in re.findall(r"\d{1,2}", o["audiencePeaks"]) if int(x) < 24][:6]
        p["schedule"] = o
        _save(p)
        return {"options": o}

    @app.post("/api/sched/projects/{pid}/run")
    def sched_run(pid: str, body: dict = Body(default={})):
        p = _load(pid)
        o = opts_of(p)
        if not o["useRefs"] and not o["links"]:
            raise HTTPException(400, "Choose the project's reference channels and/or add channel links.")
        if o["links"] and not settings.get("apiKey"):
            raise HTTPException(400, "Channel links need your YouTube API key — add it on the Channel JSON Scraper page (Settings), or use the project's reference channels.")
        if any(j.get("projectId") == pid and j["type"] == "schedule_analyze" and j["status"] in ("pending", "running") for j in jobs.values()):
            raise HTTPException(400, "Already running.")
        refresh = bool((body or {}).get("refresh"))
        j = new_job("schedule_analyze", projectId=pid, name=p.get("name"))
        j["progress"] = {"analysis": {"stage": "Starting", "done": 0, "total": 100}}

        def prog(f, s):
            j["progress"] = {"analysis": {"stage": s, "done": round(f * 100, 1), "total": 100}}

        def run():
            j["status"] = "running"
            j["startedAt"] = time.time()
            t0 = time.time()
            datasets, failures, units = [], [], 0
            try:
                if o["useRefs"]:
                    for k in ((p.get("refs") or {}).get("keys") or []):
                        try:
                            datasets.append(schedule.from_pack(store.load(k), k))
                        except Exception as e:
                            failures.append({"channel": k, "reason": f"Couldn't load the saved channel: {e}"})
                if o["links"]:
                    api = youtube_api.Api(settings.get("apiKey", ""))
                    for n, url in enumerate(o["links"]):
                        if j["status"] == "cancelled":
                            return
                        prog(0.05 + 0.75 * n / len(o["links"]), f"Reading channel {n + 1} of {len(o['links'])} (YouTube API)")
                        cf = CACHE / (re.sub(r"[^\w@.-]+", "_", url)[-80:] + f"_{o['content']}_{o['maxVideos']}.json")
                        if cf.exists() and not refresh and time.time() - cf.stat().st_mtime < 86400:
                            ds = json.loads(cf.read_text(encoding="utf-8"))
                            if ds["channel"].get("id") not in {d["channel"].get("id") for d in datasets}:
                                datasets.append(ds)
                            continue
                        try:
                            before = api.units
                            ds = schedule.fetch_api(api, url, int(o["maxVideos"] or 500), o["content"] != "long",
                                                    lambda s: prog(0.05 + 0.75 * n / len(o["links"]), s))
                            units += api.units - before
                            cf.write_text(json.dumps(ds), encoding="utf-8")
                            if ds["channel"]["id"] in {d["channel"].get("id") for d in datasets}:
                                continue                        # already in the reference channels / listed twice
                            datasets.append(ds)
                        except youtube_api.ApiError as e:
                            failures.append({"channel": url, "reason": str(e)})
                        except Exception as e:
                            failures.append({"channel": url, "reason": f"{type(e).__name__}: {e}"[:200]})
                prog(0.85, "Analysing publish days, times and cadence")
                if not datasets:
                    raise RuntimeError("No channel could be read. " + "; ".join(f"{f['channel']}: {f['reason']}" for f in failures))
                out = schedule.analyse(datasets, o)
                out.update({"createdAt": time.time(), "seconds": round(time.time() - t0), "failures": failures, "apiUnits": units, "options": o})
                if out.get("error"):
                    raise RuntimeError(out["error"] + (" " + " ".join(out.get("notes") or [])))
                (sdir(pid) / "reports").mkdir(exist_ok=True)
                ver = time.strftime("%Y%m%d_%H%M%S")
                while (sdir(pid) / "reports" / f"{ver}.json").exists():
                    time.sleep(1); ver = time.strftime("%Y%m%d_%H%M%S")
                out["versionId"] = ver
                (sdir(pid) / "reports" / f"{ver}.json").write_text(json.dumps(out, ensure_ascii=False, default=str), encoding="utf-8")
                v = out["verdict"]
                j["status"] = "done"
                j["notes"] = [f"Best: {v['dayFull']}s around {v['times']['local']['time']} ({o['tz']}) · confidence {v['confidence']}"]
            except Exception as e:
                import traceback
                j["status"] = "error"
                j.setdefault("errors", []).append(str(e)[:500])
                (sdir(pid) / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        threading.Thread(target=run, daemon=True).start()
        return {"job": j}

    def report_get(pid, version=None):
        reps = sorted((sdir(pid) / "reports").glob("*.json"), reverse=True) if (sdir(pid) / "reports").exists() else []
        if not reps:
            raise HTTPException(404, "No schedule report yet — run the analysis first.")
        f = next((r for r in reps if r.stem == version), None) if version else reps[0]
        if not f:
            raise HTTPException(404, "Report version not found")
        return json.loads(f.read_text(encoding="utf-8"))
    mount.report = report_get

    @app.get("/api/sched/projects/{pid}/report")
    def sched_report(pid: str, version: str | None = None):
        return report_get(pid, version)

    @app.get("/api/sched/projects/{pid}/export")
    def sched_export(pid: str, fmt: str = "csv"):
        from final_api import _dl
        from analyzer.final import csv_table
        R = report_get(pid)
        name = re.sub(r"[^\w\-]+", "_", _load(pid).get("name") or "video")[:40]
        if fmt == "json":
            return _dl(json.dumps(R, ensure_ascii=False, indent=1).encode(), f"schedule_{name}.json", "application/json")
        rows = []
        names = {"top": "Top", "mid": "Median", "low": "Bottom"}
        for c in R["channels"]:
            for t in c.get("tiers") or []:
                for i, v in enumerate(t["videos"]):
                    rows.append({"channel": c["channel"]["title"], "tier": names[t["tier"]], "rank": t["from"] + i, "title": v["title"],
                                 "url": f"https://www.youtube.com/watch?v={v['videoId']}", "views": v["views"], "viewsPerDay": v["vpd"], "vsChannelTypical": v["rel"],
                                 "utcDay": v["utc"]["day"], "utcDate": v["utc"]["date"], "utcTime": v["utc"]["time"],
                                 "localDay": v["local"]["day"], "localDate": v["local"]["date"], "localTime": v["local"]["time"]})
        return _dl(csv_table(rows, list(rows[0].keys()) if rows else ["channel"]).encode("utf-8"), f"schedule_{name}.csv", "text/csv; charset=utf-8")
