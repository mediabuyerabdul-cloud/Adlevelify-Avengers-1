"""Lite mode — for low-spec PCs.

Nothing heavy runs on this computer: no Whisper, no Ollama, no OCR, no face model, no frame-by-frame video decoding.
The judgement work is done by the user's own outside AI (Gemini for the video, ChatGPT / Claude for thumbnails,
description and SEO) through copy-paste prompts. The tool only handles data: the user's files and text, Phase 1
channel packs and the YouTube API — and turns the AI's answer into the same reports the full version makes,
checking every item it can (times inside the video, banned advice, links, names and numbers against the transcript).

Switched on with the environment variable AVENGER_LITE=1 (start-lite.bat sets it)."""
from __future__ import annotations

import os
import re
import statistics
import time

ON = os.environ.get("AVENGER_LITE") == "1"


def apply():
    """Turn every heavy local engine off. Called once at start-up when ON."""
    if not ON:
        return
    from . import ai, speech, textocr, thumbfeat
    textocr._state["engine"] = "none"
    textocr.engine = lambda: "none"
    ai.models = lambda: None
    speech.whisper_available = lambda: False
    speech.gpu_info = lambda: {"cuda": False, "devices": 0}
    thumbfeat._detector = lambda: "none"
    try:
        import thumbs
        thumbs.ocr_available = lambda: False
        thumbs.tesseract_available = lambda: False
    except Exception:
        pass


# ---------------------------------------------------------------- finding types the AI may use (same as the full version's)
TYPES = {
    "repeated_image": ("visuals", "Same image shown again"), "repeated_sequence": ("visuals", "Repeated sequence of shots"),
    "repeated_animation": ("visuals", "Same animation/effect repeated"), "long_static": ("visuals", "Image held too long"),
    "rapid_cuts": ("visuals", "Images change too fast"), "black_gap": ("visuals", "Black / empty screen"),
    "quality_drop": ("visuals", "Blurry or low-quality section"), "low_resolution": ("visuals", "Low-resolution footage"),
    "editing": ("visuals", "Editing problem (cut / transition)"),
    "visual_glitch": ("ai", "Visual glitch (distorted face, hands, objects, gibberish text)"),
    "character_inconsistency": ("ai", "Character / prop looks different"), "visual_mismatch": ("ai", "Picture contradicts the narration"),
    "too_quiet": ("audio", "Too quiet"), "too_loud": ("audio", "Too loud"), "clipping": ("audio", "Distorted / clipping audio"),
    "volume_jump": ("audio", "Sudden volume jump"), "silence": ("audio", "Unwanted silence"), "background_loud": ("audio", "Music/background drowns the voice"),
    "missing_sfx": ("audio", "Missing or buried sound effect"),
    "vo_break": ("voice", "Break or glitch in the voiceover"), "monotone": ("voice", "Flat, monotone delivery"),
    "rate_change": ("voice", "Sudden change of speaking speed"), "unclear": ("voice", "Unclear words"), "fillers": ("voice", "Filler words"),
    "repeat_word": ("voice", "Word repeated by mistake"),
    "spelling": ("text", "Spelling mistake in on-screen text"), "caption_mismatch": ("text", "Caption differs from narration"),
    "text_small": ("text", "Text too small"), "text_contrast": ("text", "Text hard to read on its background"),
    "text_short": ("text", "Text on screen too briefly"), "text_mismatch": ("text", "On-screen text contradicts narration"),
    "stock_watermark": ("text", "Watermark / logo from a stock site or another channel"),
    "stock_footage": ("sources", "Looks like stock / external footage"),
    "script_missing": ("script", "Script line not narrated"), "script_changed": ("script", "Narration differs from the script"),
    "narration_extra": ("script", "Narration not in the script"),
    "hook_late_start": ("hook", "Narration starts late"), "hook_sparse": ("hook", "Slow / thin opening"),
    "hook_title": ("hook", "Opening doesn't address the title's promise"), "hook_weak": ("hook", "Weak hook"),
    "pacing_lull": ("pacing", "Slow stretch"), "pace_vs_niche": ("pacing", "Narration pace vs the niche"),
}
SECTION_TYPE = {"visuals": "editing", "glitch": "visual_glitch", "continuity": "character_inconsistency", "stock": "stock_footage", "editing": "editing",
                "text": "spelling", "voice": "vo_break", "sound": "background_loud", "script": "visual_mismatch", "hook": "hook_weak", "pacing": "pacing_lull"}


def _ts(t):
    t = max(0, float(t or 0))
    h, m, s = int(t // 3600), int(t % 3600 // 60), int(t % 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _sec(v):
    from .gemini_bridge import _sec as s
    return s(v)


# ---------------------------------------------------------------- Video Analyzer
def va_prompt(project, info, niche=None, ai="Gemini"):
    """One prompt that asks the outside AI for everything the report needs."""
    title = project.get("title") or ""
    dur = (info or {}).get("duration")
    subs = bool((project.get("subtitles") or "").strip())
    L = []
    if ai != "Gemini":
        L.append("NOTE: no video file can be attached here. Work ONLY from the script and subtitles below; for anything that needs "
                 "the picture or the sound, return an empty list rather than guessing.\n")
    L.append("You are a senior YouTube video editor and policy reviewer. Watch the ENTIRE attached video from start to end "
             + (f"(it is {_ts(dur)} long) " if dur else "") +
             "and analyse it exactly as described below. Use precise timestamps (mm:ss, or h:mm:ss past one hour). "
             "Only report what you can actually see or hear. Do not invent rules, thresholds, view or CTR predictions.")
    L.append(f"\nTITLE: {title}")
    if project.get("description"):
        L.append(f"DESCRIPTION: {project['description'][:1500]}")
    if project.get("script"):
        L.append("\nSCRIPT THE CREATOR WROTE (compare it with what is narrated and shown):\n" + project["script"][:20000])
    if subs:
        L.append("\nSUBTITLES SUPPLIED BY THE CREATOR (use them as the transcript; do not write the transcript again):\n" + project["subtitles"][:30000])
    if niche and niche.get("videos"):
        L.append(f"\nNICHE CONTEXT (from {niche['videos']} reference videos): median narration pace {niche.get('medianWpm')} wpm, "
                 f"median words in the first 30 s {niche.get('medianHookWords')}, median length {niche.get('medianDurationMin')} min. Context only, never a target.")
    types = "\n".join(f"   {k} = {v[1]}" for k, v in TYPES.items())
    L.append(f"""
WHAT TO RETURN
A. "video": the exact length in seconds and the picture size if you can tell.
B. "transcript": {"[] (subtitles were supplied)" if subs else "every spoken sentence of the narration with its start and end time, word for word"}.
C. "shots": every change of picture (cut or new image/clip) with its start time and a 3–8 word description. If there are more than 600, list the first 600 and give the true total in stats.shots.
D. "onScreenText": every piece of text drawn on the picture (captions, titles, labels, watermarks) with start/end time, the exact text and its kind.
E. "stats": your counts for the whole video.
F. "findings": every problem, each with ONE type from this list (use the closest one):
{types}
   Check: repeated images (list every time an image comes back in "repeats"), images held too long or changing too fast, repeated
   animations, black/empty frames, blurry parts, AI-image glitches (faces, hands, limbs, warped objects, gibberish text), character and
   prop continuity, stock/external footage and whether it supports the narration, cuts/transitions that clash, caption spelling and
   caption-vs-narration, text size/contrast/duration, voiceover breaks / flat delivery / speed changes / unclear words, loudness,
   music over the voice, missing sound effects, every place the picture contradicts what is said, the hook (first 30 s) and slow stretches.
   Give a concrete fix for every finding.
G. "policy": YouTube monetization policies — reused content; repetitive / mass-produced; generic or repetitive (inauthentic); unsatisfying
   or off-putting; AI personas on sensitive topics; altered/synthetic disclosure; advertiser-friendly guidelines; copyright. Statuses ONLY:
   "Potential Violation", "Needs Human Review", "No Issue Detected", "Not Assessed". Never call a video safe because of a disclaimer,
   watermark, voiceover or clip length; never suggest hiding AI use; never invent minimum lengths, word counts or upload frequencies.
H. "summary": editorial ratings 0–10 compared with strong videos in this niche (judgement — not a view or virality prediction).

ANSWER FORMAT — reply with ONE JSON code block and nothing else:
```json
{{"video": {{"durationSeconds": 0, "width": 0, "height": 0}},
 "stats": {{"shots": 0, "averageShotSeconds": 0, "medianShotSeconds": 0, "repeatedImageGroups": 0, "repeatedSeconds": 0,
           "loudness": "too quiet | good | too loud", "voiceOverMusic": "clear | acceptable | buried", "aiVisuals": "none | stylised | realistic",
           "aiVoice": "yes | no | unclear", "language": "en"}},
 "findings": [{{"type": "one type from the list", "start": "mm:ss", "end": "mm:ss", "repeats": ["mm:ss"], "title": "short problem name",
   "explanation": "what exactly is wrong (quote text or narration where relevant)", "severity": "high | medium | low",
   "confidence": "high | medium | low", "fix": "how to fix it"}}],
 "policy": [{{"group": "Reused Content | Repetitive / Mass-Produced | Generic or Repetitive | Unsatisfying or Off-Putting | Other / Ad suitability / Copyright",
   "status": "Potential Violation | Needs Human Review | No Issue Detected | Not Assessed", "explanation": "evidence with timestamps"}}],
 "summary": {{"hook": "assessment of the opening", "strengths": ["..."], "topFixes": ["..."],
   "ratings": {{"title": 0, "hook": 0, "script": 0, "visuals": 0, "voiceover": 0, "pacing": 0, "overall": 0}},
   "ratingReasons": {{"title": "one sentence", "hook": "...", "script": "...", "visuals": "...", "voiceover": "...", "pacing": "..."}}}},
 "onScreenText": [{{"start": "mm:ss", "end": "mm:ss", "text": "exact text", "kind": "caption | title | label | watermark"}}],
 "shots": [{{"start": "mm:ss", "description": "..."}}],
 "transcript": [{{"start": "mm:ss", "end": "mm:ss", "text": "..."}}]}}
```
Keep the keys in exactly this order (the long lists last).""")
    return "\n".join(L)


def _segments_from_ai(rows, dur):
    segs = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        a, b = _sec(r.get("start")), _sec(r.get("end"))
        t = re.sub(r"\s+", " ", str(r.get("text") or "")).strip()
        if a is None or not t or (dur and a > dur + 1):
            continue
        segs.append({"start": a, "end": b if b is not None and b > a else None, "text": t})
    segs.sort(key=lambda s: s["start"])
    for i, s in enumerate(segs):
        if s["end"] is None:
            nxt = segs[i + 1]["start"] if i + 1 < len(segs) else (dur or s["start"] + 4)
            s["end"] = max(s["start"] + 0.5, min(nxt, s["start"] + 0.4 * len(s["text"].split()) + 1))
        toks = s["text"].split()
        span = (s["end"] - s["start"]) / max(1, len(toks))
        s["words"] = [{"start": s["start"] + i * span, "end": s["start"] + (i + 0.9) * span, "word": w, "p": None} for i, w in enumerate(toks)]
    return segs


def va_build(project, text, info, refs, own_doc, ai_name="Gemini", model=""):
    """Outside AI answer → a full Video Analyzer report (same shape the full version writes)."""
    from . import align, compare, policy, speech
    from .gemini_bridge import _extract_json
    from .pipeline import build_checklist
    t0 = time.time()
    meta = {}
    data = _extract_json(text, meta)
    if not isinstance(data, dict):
        raise ValueError("The answer isn't a JSON object.")
    warnings, glog = [], []
    if meta.get("cut"):
        warnings.append("The AI's answer was cut off (too long for one reply). Everything before the cut was imported — check the end of the transcript / shot list. "
                        "For a complete answer ask it: “Reply again in the same JSON, but list at most 300 shots and only captions, not every label.”")
    vid = data.get("video") if isinstance(data.get("video"), dict) else {}
    info = dict(info or {})
    if not info.get("duration"):
        try:
            info["duration"] = float(vid.get("durationSeconds") or 0)
        except (TypeError, ValueError):
            info["duration"] = 0
        for k in ("width", "height"):
            try:
                info[k] = int(vid.get(k) or 0) or None
            except (TypeError, ValueError):
                info[k] = None
        info["fromAI"] = True
    # ---- transcript: the creator's subtitle file first, else the AI's
    subs = (project.get("subtitles") or "").strip()
    sp = None
    if subs:
        sp = speech.parse_subtitles(subs)
        if not sp["segments"]:
            sp = None
            warnings.append("The subtitle file had no readable cues — using the AI's transcript instead.")
    if sp is None:
        segs = _segments_from_ai(data.get("transcript"), info.get("duration"))
        if segs:
            sp = {"engine": f"{ai_name} (outside AI, times approximate)", "language": None, "segments": segs}
    words = speech.all_words(sp) if sp else []
    dur = info.get("duration") or 0
    if not dur:
        ends = [w["end"] for w in words] + [_sec(s.get("start")) or 0 for s in data.get("shots") or [] if isinstance(s, dict)]
        dur = info["duration"] = max(ends, default=0)
    if not dur:
        raise ValueError("The answer doesn't say how long the video is (video.durationSeconds) and has no times — ask the AI to answer again in the exact format.")
    # ---- shots
    st_ai = data.get("stats") if isinstance(data.get("stats"), dict) else {}
    starts = sorted({round(a, 2) for a in (_sec(s.get("start")) for s in data.get("shots") or [] if isinstance(s, dict)) if a is not None and a <= dur + 1})
    desc = {round(_sec(s.get("start")) or 0, 2): str(s.get("description") or "")[:120] for s in data.get("shots") or [] if isinstance(s, dict) and _sec(s.get("start")) is not None}
    if not starts or starts[0] > 0.5:
        starts = [0.0] + starts
    shots = []
    for i, a in enumerate(starts):
        b = starts[i + 1] if i + 1 < len(starts) else dur
        shots.append({"i": i, "start": a, "end": b, "dur": round(b - a, 2), "blank": False, "key": None, "desc": desc.get(a, "")})
    durs = [s["dur"] for s in shots if s["dur"] > 0]
    n_shots = len(shots)
    try:
        if int(st_ai.get("shots") or 0) > n_shots:
            n_shots = int(st_ai["shots"])
    except (TypeError, ValueError):
        pass
    num = lambda k: (float(st_ai[k]) if isinstance(st_ai.get(k), (int, float)) or re.match(r"^\d+(\.\d+)?$", str(st_ai.get(k) or "")) else None)
    rep_secs = num("repeatedSeconds") or 0
    vstats = {"shots": n_shots, "cutsPerMinute": round(n_shots / max(dur / 60, 1e-6), 1),
              "avgImageSeconds": round(dur / max(1, n_shots), 1), "medianImageSeconds": round(statistics.median(durs), 1) if durs else None,
              "repeatedImageGroups": int(num("repeatedImageGroups") or 0), "repeatedSeconds": round(rep_secs), "repeatedShare": round(min(1, rep_secs / dur), 3),
              "fromAI": True}
    # ---- findings
    allf = []
    raw = data.get("findings") if isinstance(data.get("findings"), list) else []
    if not raw:
        warnings.append("The answer has no findings list — if the video really has no problems that's fine, otherwise ask the AI to answer again.")
    for n, g in enumerate(raw):
        if not isinstance(g, dict):
            continue
        a, b = _sec(g.get("start")), _sec(g.get("end"))
        if a is None:
            warnings.append(f"Finding {n + 1} has no usable start time — skipped.")
            continue
        if a > dur + 1:
            warnings.append(f"Finding {n + 1} (“{str(g.get('title'))[:60]}”) is at {_ts(a)}, after the end of the video — skipped.")
            continue
        b = min(dur, b) if b is not None and b >= a else a
        ty = str(g.get("type") or "").strip().lower().replace(" ", "_").replace("-", "_")
        if ty not in TYPES:
            ty = SECTION_TYPE.get(str(g.get("section") or "").lower().strip(), "editing")
        mod = TYPES[ty][0]
        fix = str(g.get("fix") or g.get("suggestion") or "")
        why = policy.lint(fix)
        if why:
            glog.append({"removed": fix, "reason": why})
            fix = ""
        sev = str(g.get("severity") or "medium").lower()
        conf = str(g.get("confidence") or "medium").lower()
        f = {"module": mod, "type": ty, "category": "editorial" if mod in ("hook", "pacing") else "production",
             "title": str(g.get("title") or TYPES[ty][1])[:160], "start": a, "end": b,
             "severity": sev if sev in ("high", "medium", "low") else "medium", "confidence": conf if conf in ("high", "medium", "low") else "medium",
             "explanation": str(g.get("explanation") or "")[:1500], "suggestion": fix[:600], "source": ai_name, "evidence": {"frames": []}}
        reps = [x for x in (_sec(r) for r in (g.get("repeats") or [])) if x is not None and x <= dur + 1] if isinstance(g.get("repeats"), list) else []
        if reps:
            f["times"] = sorted(set([a] + reps))
        allf.append(f)
    # ---- local, data-only checks: script vs narration, hook & pacing against the niche
    script = project.get("script") or ""
    T = align.align(script, words, dur) if words else {"findings": [], "stats": {}, "notAssessed": "No transcript — supply a subtitle file or ask the AI for the transcript."}
    if not script.strip():
        T["notAssessed"] = "No script was supplied."
    if not T.get("notAssessed"):
        allf = [f for f in allf if f["module"] != "script"]          # the tool's word-by-word comparison replaces the AI's script notes
    for f in T["findings"]:
        f["source"] = "tool"
    C = compare.compare(project.get("title") or "", words, shots, info, refs, [], own_doc, script)
    for f in C["findings"]:
        f["source"] = "tool"
    allf += T["findings"] + C["findings"]
    allf.sort(key=lambda f: f.get("start") or 0)
    for i, f in enumerate(allf):
        f["id"] = i
    # ---- on-screen text
    overlays, caps = [], []
    for o in data.get("onScreenText") or []:
        if not isinstance(o, dict):
            continue
        a, b = _sec(o.get("start")), _sec(o.get("end"))
        tx = str(o.get("text") or "").strip()
        if a is None or not tx or a > dur + 1:
            continue
        row = {"start": a, "end": b if b is not None and b >= a else a + 2, "text": tx[:300], "heightPct": "—", "kind": str(o.get("kind") or "")[:20]}
        (caps if row["kind"].startswith("caption") else overlays).append(row)
    # ---- AI's qualitative audio / visuals
    aiv = str(st_ai.get("aiVisuals") or "").lower()
    astats = {"loudness": st_ai.get("loudness"), "voiceOverMusic": st_ai.get("voiceOverMusic"), "fromAI": True}
    spstats = {}
    if words:
        span = words[-1]["end"] - words[0]["start"]
        spstats["wpm"] = round(len(words) / max(span / 60, 1e-6), 1)
    ai_stats = {"answered": "whole video", "framesChecked": "", "vision": ai_name, "realisticAiFrames": 1 if aiv.startswith("realistic") else 0,
                "aiLookingFrames": 1 if aiv.startswith(("realistic", "stylised", "stylized")) else 0, "aiVisuals": aiv or None}
    R = {"info": info, "findings": allf, "visual": {"stats": vstats, "coverage": {"visual": True}}, "speech": {"stats": spstats}, "words": words,
         "sources": {"summary": {}}, "supplied": {k: v for k, v in (project.get("folders") or {}).items() if v}, "ai": {"stats": ai_stats}, "compare": C}
    ctx = dict(project.get("ctx") or {})
    if ctx.get("aiVisuals") is None and aiv in ("none", "stylised", "realistic"):
        ctx["aiVisuals"] = aiv
    P = policy.review(R, ctx, project.get("title") or "", project.get("description") or "", "", script)
    checklist = build_checklist(allf, P)
    # ---- the AI's own policy view + summary (second opinion beside the tool's statuses)
    pol = []
    for p in data.get("policy") or []:
        if isinstance(p, dict) and p.get("status") in policy.STATUSES and p.get("status") != "YouTube-Confirmed Violation":
            pol.append({"group": str(p.get("group") or "")[:80], "status": p["status"], "explanation": str(p.get("explanation") or "")[:1500]})
        elif isinstance(p, dict):
            warnings.append(f"Policy row “{p.get('group')}” used an unknown status (“{p.get('status')}”) — not imported.")
    summ = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    if isinstance(summ.get("ratings"), dict):
        clean = {}
        for k, v in summ["ratings"].items():
            try:
                clean[str(k)[:20]] = max(0.0, min(10.0, float(v)))
            except (TypeError, ValueError):
                pass
        summ["ratings"] = clean
    for k in ("strengths", "topFixes"):
        if isinstance(summ.get(k), list):
            summ[k] = policy.clean_advice([str(x) for x in summ[k]], glog)
    coverage = [
        {"module": "Visuals (cuts, repeats, image time, quality)", "status": "complete" if shots[1:] else "partial", "detail": f"{ai_name}: {n_shots} shots"},
        {"module": "Audio (loudness, clipping, silences, background vs voice)", "status": "partial", "detail": f"{ai_name}'s listening — no loudness meter in Lite mode"},
        {"module": "Voiceover (breaks, pace, clarity, monotony)", "status": "complete" if words else "partial", "detail": (sp or {}).get("engine") or f"{ai_name}"},
        {"module": "Burned-in captions / on-screen text", "status": "complete" if overlays or caps else "partial", "detail": f"{len(overlays) + len(caps)} text items read by {ai_name}"},
        {"module": "Script vs narration", "status": "complete" if not T.get("notAssessed") else "not assessed", "detail": T.get("notAssessed") or "word-by-word by the tool"},
        {"module": "AI vision (glitches, characters, visual ↔ narration)", "status": "complete", "detail": f"{ai_name} watched the video"},
        {"module": "Stock & reused footage", "status": "partial", "detail": f"{ai_name}'s judgement — matching against your folders needs the full version"},
        {"module": "Hook, pacing & competitors", "status": "complete" if refs else "partial",
         "detail": f"{sum(len(v) for v in refs.values())} reference videos from {len(refs)} channel(s)" if refs else "No reference channels selected"},
    ]
    report = {
        "version": 1, "lite": {"ai": ai_name, "model": (model or "")[:60], "importedAt": time.time(), "warnings": warnings},
        "createdAt": time.time(), "seconds": round(time.time() - t0), "project": {k: project.get(k) for k in ("id", "name", "title")},
        "settings": {"depth": "lite"}, "info": info, "verdicts": P["verdicts"], "coverage": coverage,
        "stats": {"visual": vstats, "audio": astats, "speech": spstats, "script": T.get("stats", {}), "ai": ai_stats, "sources": {}, "captions": {}},
        "notAssessed": {"audio": None, "speech": None if words else "No transcript in the AI's answer and no subtitle file.", "script": T.get("notAssessed"),
                        "text": None, "ai": None},
        "findings": allf, "shots": shots, "sentences": T.get("sentences", []), "overlays": overlays + caps, "thumbnailText": "",
        "captions": [{"start": c["start"], "end": c["end"], "text": c["text"], "frame": None} for c in caps],
        "transcript": [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in (sp or {}).get("segments", [])],
        "transcriptEngine": (sp or {}).get("engine"),
        "compare": {k: C.get(k) for k in ("mine", "niche", "table", "own")},
        "policy": {k: P[k] for k in ("rows", "adRows", "copyrightRows", "guardrails", "appeal", "heuristicNote")},
        "checklist": checklist,
    }
    report["policy"]["guardrails"] = (report["policy"].get("guardrails") or []) + glog
    gem = {"findings": [], "policy": pol, "summary": summ, "warnings": warnings, "guardrails": glog,
           "stats": {"items": len(raw), "verified": 0, "corroborated": 0, "outOfRange": sum("after the end" in w for w in warnings)},
           "ai": ai_name, "model": (model or "")[:60], "importedAt": time.time(), "lite": True}
    return report, gem


# ---------------------------------------------------------------- Thumbnail Analyzer
TA_KEYS = """{{"thumbnails": [{{"label": "T1",
   "textOnImage": "every word written on the thumbnail, exactly as written ('' if none)",
   "textLines": ["each line of text separately"],
   "biggestTextHeight": 0.0 (height of the biggest text line as a fraction of the image height, e.g. 0.15),
   "phoneReadable": "yes | partly | no (can the text be read at phone size, 168x94 px?)",
   "textUnderTimeBadge": "yes | no (text in the bottom-right corner where YouTube shows the video length)",
   "textCoversFace": "yes | no",
   "spelling": [{{"word": "misspelt word as written", "fix": "correct spelling"}}],
   "people": 0, "faceShare": 0.0 (share of the image covered by the largest face),
   "expression": "worried | angry | smiling | shocked | neutral | none", "emotion_fits_title": "yes | partly | no | unclear",
   "main_subject": "...", "objects": ["..."], "clutter": 1-5, "curiosity": 1-5,
   "visual_defects": ["clearly visible problems only; [] if none"], "looks_ai_generated": "yes | no | unclear", "photorealistic": true,
   "shocking_or_graphic": "no | mild | strong", "scene": "one sentence",
   "ratings": {{"clarity": 0, "text": 0, "emotion": 0, "curiosity": 0, "titleFit": 0, "overall": 0}},
   "strengths": ["..."], "weaknesses": ["..."], "defects": ["..."], "misleading": "no | maybe | yes — why", "fixes": ["..."]}}],
 "pick": "T1 or none", "pickWhy": "...",
 "textIdeas": [{{"text": "2-5 WORDS", "why": "..."}}]}}"""


def ai_answer_for(t):
    """Outside AI per-thumbnail answer → the local-AI answer format thumbs_an already understands."""
    keys = ("main_subject", "people", "expression", "emotion_fits_title", "objects", "clutter", "curiosity", "visual_defects",
            "looks_ai_generated", "photorealistic", "shocking_or_graphic", "scene")
    a = {k: t.get(k) for k in keys if t.get(k) is not None}
    return a or None


def feat_text_from_ai(t, spell=None):
    """Outside AI's reading of the thumbnail text → the feature block the scoring uses."""
    txt = re.sub(r"\s+", " ", str(t.get("textOnImage") or "")).strip()
    if not txt:
        return {"text": "", "lines": [], "words": 0, "chars": 0, "rawText": "", "fromAI": True}
    lines = [str(x).strip() for x in (t.get("textLines") or []) if str(x).strip()] or [txt]
    words = txt.split()
    try:
        mh = float(t.get("biggestTextHeight"))
        mh = mh / 100 if mh > 1 else mh
    except (TypeError, ValueError):
        mh = None
    pr = str(t.get("phoneReadable") or "").lower()
    mob = 1.0 if pr.startswith("yes") else 0.6 if pr.startswith("partly") else 0.3 if pr.startswith("no") else None
    sp = []
    for s in t.get("spelling") or []:
        if isinstance(s, dict) and s.get("word") and s.get("fix") and str(s["word"]).lower() != str(s["fix"]).lower() \
                and str(s["word"]).lower() in txt.lower():
            sp.append({"word": str(s["word"])[:40], "fix": str(s["fix"])[:40], "alternatives": [str(s["fix"])[:40]]})
    yes = lambda k: str(t.get(k) or "").lower().startswith("yes")
    return {"text": txt, "lines": [{"text": l} for l in lines], "words": len(words), "chars": len(txt.replace(" ", "")), "rawText": txt,
            "maxHeight": mh, "minHeight": None, "minContrast": None, "lowConf": [],
            "inBadge": [lines[-1]] if yes("textUnderTimeBadge") else [], "coversFace": yes("textCoversFace"),
            "mobile_small": mob, "mobileText_small": txt if mob == 1.0 else "", "spelling": sp, "fromAI": True}


def faces_from_ai(t):
    try:
        n = int(t.get("people") or 0)
    except (TypeError, ValueError):
        n = 0
    try:
        share = float(t.get("faceShare") or 0)
        share = share / 100 if share > 1 else share
    except (TypeError, ValueError):
        share = 0
    if n <= 0:
        return []
    return [{"box": [0, 0, 0, 0], "area": round(share or 0.05, 4), "score": 1.0, "fromAI": True}] + \
        [{"box": [0, 0, 0, 0], "area": 0.01, "score": 1.0, "fromAI": True} for _ in range(min(5, n - 1))]
