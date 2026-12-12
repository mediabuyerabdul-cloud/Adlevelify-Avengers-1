"""Video Analyzer pipeline: runs every module in order, caches heavy stages, reports progress, can be cancelled,
and degrades each module to "Not Assessed" (with the reason) when a tool is missing."""
from __future__ import annotations

import hashlib
import json
import shutil
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import os as _os
WORKERS = max(2, min(8, _os.cpu_count() or 2))   # parallel ffmpeg seeks / OCR jobs

from . import ai, align, compare, media, ocr, policy, sources, speech

STAGES = [("probe", 1), ("video", 18), ("audio", 6), ("captions", 8), ("speech", 22), ("visuals", 3), ("text", 12), ("sources", 10), ("ai", 18), ("compare", 4), ("report", 2)]
DEPTH_AI = {"quick": 30, "standard": 80, "deep": 250}


class Run:
    def __init__(self, pdir: Path, project: dict, job: dict, models_dir: Path, load_pack):
        self.dir, self.p, self.job, self.models_dir, self.load_pack = pdir, project, job, models_dir, load_pack
        self.cache = pdir / "cache"
        self.work = pdir / "work"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)
        self.log = []
        self.coverage = []
        self.t0 = time.time()

    # ---------------------------------------------------------------- progress / cancel
    def cancelled(self):
        return self.job.get("status") == "cancelled"

    def progress(self, stage, frac, label=""):
        done = 0
        total = sum(w for _, w in STAGES)
        for name, w in STAGES:
            if name == stage:
                done += w * max(0.0, min(1.0, frac))
                break
            done += w
        pct = round(100 * done / total, 1)
        self.job["progress"] = {"analysis": {"stage": label or stage, "done": pct, "total": 100}}
        self.job["va"] = {"stage": stage, "label": label or stage, "pct": pct, "elapsed": round(time.time() - self.t0)}

    def cov(self, module, status, detail=""):
        self.coverage.append({"module": module, "status": status, "detail": detail})

    # ---------------------------------------------------------------- cache
    def key(self, *parts):
        return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]

    def cached(self, name, key):
        f = self.cache / f"{name}.json"
        if f.exists():
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if d.get("_key") == key:
                    return d["v"]
            except Exception:
                pass
        return None

    def store(self, name, key, v):
        (self.cache / f"{name}.json").write_text(json.dumps({"_key": key, "v": v}, default=str), encoding="utf-8")
        return v

    # ---------------------------------------------------------------- main
    def run(self):
        p = self.p
        st = p.get("settings") or {}
        depth = st.get("depth", "standard")
        vid = Path(p["video"]["path"])
        if not vid.exists():
            raise FileNotFoundError(f"Video file not found: {vid}")
        if not all(media.ffmpeg_bin()):
            raise RuntimeError("FFmpeg is not installed — it is required for the Video Analyzer. See README → Phase 2 setup.")
        fstat = vid.stat()
        vkey = [str(vid.resolve()), fstat.st_size, int(fstat.st_mtime)]
        # 1 probe
        self.progress("probe", 0, "Reading video file")
        info = media.probe(vid)
        if info["duration"] <= 0:
            raise RuntimeError("Could not read the video's duration")
        # 2 video pass
        k_v = self.key("video", vkey, depth, 6)
        vp = self.cached("video_pass", k_v)
        if vp is None or not all(Path(x).exists() for x in vp["samples"][:3]):
            vp = self.store("video_pass", k_v, media.video_pass(vid, self.work, info, depth,
                                                               lambda f: self.progress("video", f, "Scanning picture: cuts, black frames, samples"), self.cancelled))
        self.cov("Visuals (cuts, repeats, image time, quality)", "complete", f"{len(vp['samples'])} sampled frames, every {vp['every']} s")
        # 3 audio pass
        k_a = self.key("audio", vkey, 2)
        ap = self.cached("audio_pass", k_a)
        if ap is None or (ap and ap.get("wav") and not Path(ap["wav"]).exists()):
            ap = self.store("audio_pass", k_a, media.audio_pass(vid, self.work, info, lambda f: self.progress("audio", f, "Measuring loudness & silences"), self.cancelled))
        # 3b burned-in captions (subtitles drawn into the picture)
        caps = []
        if ocr.available():
            k_c = self.key("captions", k_v, 4)
            caps = self.cached("captions", k_c)
            if caps is None or (caps and not Path(caps[0]["frame"]).exists()):
                fr = vp.get("capFrames")
                if not fr or not Path(fr[0][1]).exists():          # older cache without the caption band
                    fr = ocr.caption_frames(vid, self.work, info["duration"], 0.5,
                                            lambda f: self.progress("captions", 0.4 * f, "Looking for burned-in captions"), self.cancelled)
                caps = self.store("captions", k_c, ocr.caption_track(
                    [tuple(x) for x in fr], 0.5, lambda f: self.progress("captions", 0.4 + 0.6 * f, "Reading burned-in captions (OCR)"), self.cancelled))
        has_caps = ocr.captions_present(caps or [], info["duration"])
        # 4 speech
        self.progress("speech", 0, "Narration")
        sp, sp_note = None, None
        subs = p.get("subtitles") or ""
        k_s = self.key("speech", vkey, st.get("whisper", "auto"), st.get("language"), subs[:2000], len(subs))
        sp = self.cached("speech", k_s)
        if sp is None:
            if subs.strip():
                sp = speech.parse_subtitles(subs)
                if not sp["segments"]:
                    sp, sp_note = None, "The subtitle file had no readable cues."
            elif ap and ap.get("wav") and speech.whisper_available():
                try:
                    sp = speech.transcribe(ap["wav"], self.models_dir, st.get("whisper", "auto"), st.get("language"), info["duration"],
                                           lambda f: self.progress("speech", f, "Transcribing narration (local Whisper)"), self.cancelled)
                except media.Cancelled:
                    raise
                except Exception as e:
                    sp, sp_note = None, f"Local Whisper failed: {str(e)[:300]}. On first use it downloads the model, which needs internet once."
            elif not ap:
                sp_note = "The video has no audio track."
            else:
                sp_note = "faster-whisper isn't installed (pip install faster-whisper) and no subtitle file was supplied."
            if sp is not None:
                self.store("speech", k_s, sp)
        if sp is None and has_caps:
            sp = ocr.captions_as_transcript(caps)
            sp_note = (sp_note or "") + " Using the burned-in captions as the transcript instead (timing is approximate)."
        words = speech.all_words(sp) if sp else []
        # 5 keyframes (one full-quality frame per shot)
        shots0 = media.build_shots(vp["cuts"], info["duration"])
        kf_dir = self.work / "kf"
        k_k = self.key("kf", vkey, depth, len(shots0), [round(s["start"], 2) for s in shots0][:50])
        kf = self.cached("keyframes", k_k)
        if kf is None or not all(x and Path(x).exists() for x in kf[:3]):
            kf = [None] * len(shots0)
            def grab(n):
                s = shots0[n]
                out = media.grab_frame(vid, s["start"] + s["dur"] * 0.5, kf_dir / f"k_{n:05d}.jpg")
                return n, (str(out) if out else None)
            with ThreadPoolExecutor(max_workers=WORKERS) as ex:
                for done, (n, path) in enumerate(ex.map(grab, range(len(shots0)))):
                    if self.cancelled():
                        ex.shutdown(cancel_futures=True)
                        raise media.Cancelled()
                    kf[n] = path
                    if done % 10 == 0:
                        self.progress("visuals", 0.8 * done / max(1, len(shots0)), f"Grabbing key frames ({done}/{len(shots0)})")
            self.store("keyframes", k_k, kf)
        # 6 visual + audio + voice analysis
        self.progress("visuals", 0.85, "Analysing visuals & audio")
        V = media.analyse_visuals(vp, info, kf if kf and all(kf) else None)
        shots = V["shots"]
        for s, f in zip(shots, kf):
            s["key"] = f or s["frame"]
        A = media.analyse_audio(ap, info, words or None)
        self.cov("Audio (loudness, clipping, silences, background vs voice)", "complete" if ap else "not assessed", A.get("notAssessed", ""))
        S = speech.analyse_speech(sp, info, ap.get("wav") if ap else None, depth) if sp else {"findings": [], "stats": {}, "notAssessed": sp_note}
        voice_from_caps = bool(sp and sp.get("fromCaptions"))
        if voice_from_caps:     # caption timing can't judge voice quality — keep only what it can (pace changes, flat delivery from audio)
            S["findings"] = [f for f in S["findings"] if f["type"] in ("monotone", "rate_change")]
            S["notAssessed"] = None
        self.cov("Voiceover (breaks, pace, clarity, monotony)", "partial" if voice_from_caps else "complete" if sp else "not assessed",
                 (sp_note.strip() if voice_from_caps else S.get("notAssessed")) or (sp or {}).get("engine", ""))
        CF, cstats = ([], {})
        if has_caps:
            CF, cstats = ocr.analyse_captions(caps, words, transcript_is_captions=voice_from_caps)
        self.cov("Burned-in captions (spelling, caption vs narration)", "complete" if has_caps and not voice_from_caps else "partial" if has_caps else "not assessed",
                 (f"{len(caps)} caption changes read" + ("; caption-vs-narration needs speech recognition" if voice_from_caps else "")) if has_caps
                 else "No burned-in captions found" if ocr.available() else "No text reader (OCR) is installed — run start-windows again to install RapidOCR.")
        T = align.align(p.get("script") or "", words, info["duration"]) if sp else {"findings": [], "stats": {}, "notAssessed": sp_note or "No narration"}
        if not (p.get("script") or "").strip():
            T["notAssessed"] = "No script was supplied."
        self.cov("Script vs narration", "complete" if not T.get("notAssessed") else "not assessed", T.get("notAssessed", ""))
        # 7 on-screen text
        X = {"findings": [], "overlays": [], "notAssessed": None}
        if ocr.available():
            k_o = self.key("ocr", k_k, (p.get("script") or "")[:500], 5, has_caps)
            X = self.cached("ocr", k_o)
            if X is None:
                # OCR each distinct picture once (repeated images share the result)
                uniq = {}
                for s in shots:
                    if not s.get("blank"):
                        uniq.setdefault(media.dhash(s["key"]), (s, s["key"]))
                todo = list(uniq.values())
                known = (p.get("script") or "").split() + (p.get("title") or "").split() + list(p.get("tags") or [])
                results = []
                ocr._spellchecker(known)      # load the dictionary once, before worker threads use it
                with ThreadPoolExecutor(max_workers=WORKERS) as ex:
                    futs = [ex.submit(ocr.analyse_text, [t], shots, words, info, known, caps if has_caps else None) for t in todo]
                    for n, fu in enumerate(futs):
                        if self.cancelled():
                            ex.shutdown(cancel_futures=True)
                            raise media.Cancelled()
                        results.append(fu.result())
                        self.progress("text", 0.3 + 0.7 * (n + 1) / max(1, len(futs)), "Reading on-screen text (OCR)")
                X = {"findings": [f for r in results for f in r["findings"]], "overlays": [o for r in results for o in r.get("overlays", [])],
                     "notAssessed": next((r.get("notAssessed") for r in results if r.get("notAssessed")), None)}
                self.store("ocr", k_o, X)
            self.cov("On-screen text (spelling, size, contrast, watermarks)", "complete" if not X.get("notAssessed") else "not assessed", X.get("notAssessed") or f"{len(X['overlays'])} text items")
        else:
            X["notAssessed"] = "No text reader (OCR) is installed — run start-windows again to install RapidOCR."
            self.cov("On-screen text (spelling, size, contrast, watermarks)", "not assessed", X["notAssessed"])
        # thumbnail text (for title/thumbnail promise checks)
        thumb_text = ""
        if p.get("thumbnail") and Path(p["thumbnail"]).exists() and ocr.available():
            try:
                thumb_text = " ".join(l["text"] for l in ocr.read_text(p["thumbnail"]))
            except Exception:
                pass
        # 7 sources
        folders = p.get("folders") or {}
        scans, supplied = {}, {}
        for kind in ("assets", "reference", "own"):
            fol = (folders.get(kind) or "").strip()
            if not fol:
                continue
            supplied[kind] = fol
            try:
                fp = Path(fol)
                sig = [fol, sorted((str(x), x.stat().st_size) for x in fp.rglob("*") if x.is_file())[:5000]] if fp.exists() else [fol]
                k_sc = self.key("scan", kind, sig)
                sc = self.cached(f"scan_{kind}", k_sc)
                if sc is None:
                    sc = self.store(f"scan_{kind}", k_sc, sources.scan_folder(fol, self.work / f"scan_{kind}", 2.0, is_cancelled=self.cancelled,
                                                                              on_progress=lambda f: self.progress("sources", f * 0.9, f"Scanning {kind} folder")))
                scans[kind] = sc
            except media.Cancelled:
                raise
            except Exception as e:
                self.cov(f"Sources: {kind} folder", "not assessed", str(e)[:200])
        SR = sources.match(vp["samples"], vp["sampleTimes"], shots, scans, words or None) if scans else {"findings": [], "summary": {}}
        self.cov("Stock & reused footage", "complete" if scans else "not assessed",
                 ", ".join(f"{k}: {v['files']} files" for k, v in SR.get("summary", {}).items()) or "No source, reference or own-upload folders supplied.")
        # 8 AI
        AI = {"findings": [], "stats": {}, "notAssessed": None, "hook": None}
        aic = st.get("ai") or {}
        if aic.get("enabled", True):
            mods = ai.models()
            if mods is None:
                AI["notAssessed"] = "Ollama isn't running (install from ollama.com and start it)."
            else:
                vision = ai.pick_vision(mods, aic.get("vision"))
                text_m = aic.get("text") or next((m for m in mods if not ai.is_vision(m)), None) or vision
                if not vision:
                    AI["notAssessed"] = "No vision model in Ollama yet — pull one (e.g. qwen2.5vl:3b) from the System check."
                else:
                    cand = [s for s in shots if not s.get("blank")]
                    seen_h, uniq = set(), []
                    for s in cand:
                        h = media.dhash(s["key"])
                        if h not in seen_h:
                            seen_h.add(h); uniq.append(s)
                    cap = DEPTH_AI.get(depth, 80)
                    pick = uniq if len(uniq) <= cap else [uniq[int(i * len(uniq) / cap)] for i in range(cap)]
                    def caption_at(a, b):
                        txt = [c["text"] for c in (caps or []) if c["end"] > a and c["start"] < b] if has_caps else []
                        txt += [o["text"] for o in X.get("overlays", []) if o["end"] > a and o["start"] < b]
                        return " / ".join(dict.fromkeys(txt))[:300]
                    real_words = [] if (sp or {}).get("fromCaptions") else words
                    frames = [{"start": s["start"], "end": s["end"], "path": s["key"],
                               "narration": align.narration_at(real_words, s["start"] - 2, s["end"] + 2) if real_words else
                               align.narration_at(words, s["start"] - 2, s["end"] + 2),
                               "captions": caption_at(s["start"], s["end"])} for s in pick]
                    k_ai = self.key("ai", k_k, vision, [f["narration"][:80] for f in frames], [f["captions"][:40] for f in frames], 2)
                    answers = self.cached("ai_frames", k_ai)
                    if answers is None:
                        answers = ai.check_frames(vision, frames, lambda f: self.progress("ai", f * 0.85, f"Local AI checking frames ({vision})"), self.cancelled)
                        if sum(1 for a in answers if "error" not in (a.get("answer") or {})) > 0:
                            self.store("ai_frames", k_ai, answers)
                    ff, stats, _ = ai.findings_from_frames(answers, ocr._spellchecker())
                    self.progress("ai", 0.9, "Local AI: character consistency")
                    cf, cstats = ai.character_consistency(text_m, answers) if stats["answered"] else ([], {})
                    AI = {"findings": ff + cf, "stats": {**stats, **cstats, "vision": vision, "text": text_m, "uniqueShots": len(uniq)}, "notAssessed": None}
                    if stats["answered"] == 0:
                        AI["notAssessed"] = "The AI model didn't return usable answers: " + str((answers[0].get("answer") or {}).get("error", ""))[:200] if answers else "No frames to check."
                    if text_m and words and not AI["notAssessed"]:
                        AI["_hookModel"] = text_m
        else:
            AI["notAssessed"] = "Local AI checks were switched off."
        self.cov("AI vision (glitches, characters, visual ↔ narration)", "complete" if not AI.get("notAssessed") else "not assessed",
                 AI.get("notAssessed") or f"{AI['stats'].get('answered', 0)} of {AI['stats'].get('uniqueShots', 0)} distinct shots checked with {AI['stats'].get('vision')}")
        # 9 compare
        self.progress("compare", 0, "Comparing with reference channels")
        refs = {}
        for key in (p.get("refs") or {}).get("keys", []):
            try:
                doc = self.load_pack(key)
                refs[(doc.get("channel") or {}).get("title") or key] = compare.ref_profile(doc)
            except Exception as e:
                self.cov(f"Reference pack {key}", "not assessed", str(e)[:120])
        own_doc = None
        if p.get("ownKey"):
            try:
                own_doc = self.load_pack(p["ownKey"])
            except Exception as e:
                self.cov("Your channel pack", "not assessed", str(e)[:120])
        ref_media = []
        rfol = folders.get("reference")
        if rfol and Path(rfol).exists():
            vids = [x for x in sorted(Path(rfol).rglob("*")) if x.suffix.lower() in sources.VID][:8]
            for n, rv in enumerate(vids):
                k_r = self.key("refcut", str(rv), rv.stat().st_size)
                rc = self.cached(f"refcut_{n}", k_r)
                if rc is None:
                    try:
                        rc = self.store(f"refcut_{n}", k_r, compare.ref_cut_rate(rv))
                    except Exception:
                        rc = None
                if rc:
                    ref_media.append(rc)
                self.progress("compare", 0.2 + 0.6 * (n + 1) / max(1, len(vids)), "Measuring reference videos' pacing")
        C = compare.compare(p.get("title") or "", words, shots, info, refs, ref_media, own_doc, p.get("script") or "")
        if AI.pop("_hookModel", None) and words:
            hook = ai.hook_assessment(AI["stats"]["text"], p.get("title") or "", C["hook"], [h["hook"] for ps in refs.values() for h in ps[:3]])
            C["aiHook"] = hook
        self.cov("Hook, pacing & competitors", "complete" if refs else "partial",
                 f"{sum(len(v) for v in refs.values())} reference videos with transcripts from {len(refs)} channel(s)" if refs else "No reference channel packs selected — only this video's own pacing was checked.")
        # 10 report
        self.progress("report", 0, "Writing report")
        allf = V["findings"] + A["findings"] + S["findings"] + T["findings"] + X["findings"] + CF + SR["findings"] + AI["findings"] + C["findings"]
        allf.sort(key=lambda f: (f.get("start") or 0))
        for i, f in enumerate(allf):
            f["id"] = i
            ev = f.setdefault("evidence", {})
            if not ev.get("frames"):
                s = next((s for s in shots if s["start"] <= (f.get("start") or 0) < s["end"]), shots[-1] if shots else None)
                if s and s.get("key"):
                    ev["frames"] = [s["key"]]
                    ev["frameIsContext"] = True
        R = {"info": info, "findings": allf, "visual": V, "speech": S, "words": words, "sources": SR, "ai": AI, "compare": C, "supplied": supplied}
        P = policy.review(R, p.get("ctx") or {}, p.get("title") or "", p.get("description") or "", thumb_text, p.get("script") or "")
        # AI hook suggestions also pass the guardrail linter
        if isinstance(C.get("aiHook"), dict):
            for k in ("suggestions", "strengths", "weaknesses"):
                C["aiHook"][k] = policy.clean_advice(C["aiHook"].get(k), P["guardrails"])
        checklist = build_checklist(allf, P)
        report = {
            "version": 1, "createdAt": time.time(), "seconds": round(time.time() - self.t0), "project": {k: p.get(k) for k in ("id", "name", "title")},
            "settings": st, "info": info, "verdicts": P["verdicts"], "coverage": self.coverage,
            "stats": {"visual": V["stats"], "audio": A.get("stats", {}), "speech": S.get("stats", {}), "script": T.get("stats", {}), "ai": AI.get("stats", {}),
                      "sources": SR.get("summary", {}), "captions": cstats},
            "notAssessed": {"audio": A.get("notAssessed"), "speech": S.get("notAssessed"), "script": T.get("notAssessed"), "text": X.get("notAssessed"), "ai": AI.get("notAssessed")},
            "findings": allf, "shots": [{k: s[k] for k in ("i", "start", "end", "dur", "blank", "key")} for s in shots],
            "sentences": T.get("sentences", []), "overlays": X.get("overlays", []), "thumbnailText": thumb_text,
            "captions": [{k: c[k] for k in ("start", "end", "text", "frame")} for c in (caps or [])] if has_caps else [],
            "transcript": [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in (sp or {}).get("segments", [])],
            "transcriptEngine": (sp or {}).get("engine"),
            "compare": {k: C.get(k) for k in ("mine", "niche", "table", "own", "aiHook")},
            "policy": {k: P[k] for k in ("rows", "adRows", "copyrightRows", "guardrails", "appeal", "heuristicNote")},
            "checklist": checklist,
        }
        self.progress("report", 1, "Done")
        return report


SEV = {"high": 0, "medium": 1, "low": 2}
CONF = {"high": 0, "medium": 1, "low": 2}


def build_checklist(findings, P):
    items = []
    for r in P["rows"] + P["adRows"] + P["copyrightRows"]:
        if r["status"] in ("YouTube-Confirmed Violation", "Potential Violation", "Needs Human Review"):
            for c in r["corrections"][:3]:
                items.append({"priority": 0 if r["status"] != "Needs Human Review" else 1, "area": r["group"], "text": c, "status": r["status"], "time": None})
    for f in findings:
        if f.get("category") in ("production", "copyright", "reused") and f.get("suggestion"):
            pr = {"high": 1, "medium": 2, "low": 3}[f["severity"]]
            items.append({"priority": pr, "area": f["module"], "text": f"{f['title']} — {f['suggestion']}", "time": f.get("start"), "findingId": f["id"],
                          "conf": f.get("confidence")})
    for f in findings:
        if f.get("category") == "editorial" and f.get("suggestion"):
            items.append({"priority": 4, "area": f["module"], "text": f"{f['title']} — {f['suggestion']}", "time": f.get("start"), "findingId": f["id"]})
    items.sort(key=lambda x: (x["priority"], CONF.get(x.get("conf") or "medium", 1), x["time"] if x["time"] is not None else -1))
    seen, out = set(), []
    for it in items:
        k = it["text"]
        if k not in seen:
            seen.add(k); out.append(it)
    return out


def run_project(pdir, project, job, models_dir, load_pack):
    r = Run(Path(pdir), project, job, Path(models_dir), load_pack)
    return r.run()


def error_text(e):
    return f"{type(e).__name__}: {e}" if not isinstance(e, (RuntimeError, FileNotFoundError)) else str(e)


def tb():
    return traceback.format_exc()[-1500:]
