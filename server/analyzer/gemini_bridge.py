"""Gemini bridge: use your own Gemini (gemini.google.com, signed in with your account) for a second, stronger
review — no API key, no automation of your account.

1. build_prompt()  → the tool writes a prompt with the brief's checks + this video's transcript, shot list and captions
2. you upload the video in Gemini and paste the prompt
3. parse_answer()  → Gemini's JSON answer is imported, every item is checked against the tool's own data
                     (time inside the video, caption text really on screen, overlap with local findings, banned advice)
"""
from __future__ import annotations

import json
import re

from .media import fmt_ts
from . import policy

SECTIONS = ["visuals", "glitch", "continuity", "stock", "editing", "text", "voice", "sound", "script", "hook", "pacing", "policy"]


def _ts(t):
    t = max(0, float(t or 0))
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def build_prompt(project, report, max_transcript_chars=60000, ai="Gemini"):
    title = project.get("title") or ""
    info = report.get("info", {})
    dur = info.get("duration") or 0
    lines = []
    if ai != "Gemini":
        lines.append("NOTE: no video file is attached to this chat. Review the video ONLY from the transcript, shot list and on-screen "
                     "captions given below. Report visual problems only when this data shows them; never guess what the picture looks like. "
                     "Wherever the instructions below say 'watch' or 'see', use this data instead.\n")
    lines.append("You are a senior YouTube video editor and policy reviewer. Watch the ENTIRE attached video (all of it, "
                 f"{_ts(dur)} long) and review it exactly as described below. Be precise with timestamps (mm:ss). "
                 "Only report problems you can actually see or hear in the video. Do not invent rules or thresholds.")
    lines.append(f"\nTITLE: {title}")
    if project.get("description"):
        lines.append(f"DESCRIPTION: {project['description'][:1500]}")
    if project.get("script"):
        lines.append("\nSCRIPT THE CREATOR WROTE (compare it with what is narrated and shown):\n" + project["script"][:20000])
    tr = report.get("transcript") or []
    if tr:
        txt = "\n".join(f"[{_ts(s['start'])}] {s['text']}" for s in tr)
        lines.append(f"\nNARRATION TRANSCRIPT ({report.get('transcriptEngine') or 'local'}; may contain small recognition errors):\n" + txt[:max_transcript_chars])
    shots = report.get("shots") or []
    if shots:
        lines.append(f"\nSHOT LIST detected by the local tool ({len(shots)} shots; start times): " + ", ".join(_ts(s["start"]) for s in shots)[:6000])
    caps = report.get("captions") or []
    if caps:
        lines.append("\nBURNED-IN CAPTIONS read by OCR (use them to check caption spelling and caption-vs-narration):\n" +
                     "\n".join(f"[{_ts(c['start'])}] {c['text']}" for c in caps)[:15000])
    niche = (report.get("compare") or {}).get("niche") or {}
    if niche.get("videos"):
        lines.append(f"\nNICHE CONTEXT (from {niche['videos']} reference videos): median narration pace {niche.get('medianWpm')} wpm, "
                     f"median words in first 30 s {niche.get('medianHookWords')}, median length {niche.get('medianDurationMin')} min. "
                     "Views are context only, never a target.")
    lines.append("""
CHECK, each with exact timestamps:
1. Visuals & animation: repeated images (every time stamp), average image display time, images held too long or changing too fast,
   repeated animations/effects, visual glitches (distorted faces, missing/extra limbs, malformed objects, gibberish text on objects,
   leftover interface/placeholder overlays), character and prop continuity (same person/vehicle/tool looking different), quality drops.
2. Stock & reused footage: clips that look like stock/external footage; whether each supports the narration; how much original value is added.
3. Editing, text, voice & sound: cuts and transitions that clash, caption spelling and caption-vs-narration differences, text placement and
   readability, voiceover breaks/flat delivery, missing or buried sound effects, background audio, volume problems. Give a fix for each.
4. Script ↔ narration ↔ visuals: every place where the picture contradicts what is said (objects, colours, season, time of day, action).
5. Hook, pacing & engagement: editorial assessment of the opening and slower stretches. Rate title, hook, script, visuals,
   voiceover and pacing from 0 to 10 compared with strong videos in this niche (editorial judgement — not a view or virality prediction).
6. YouTube policy review (monetization policies: reused content; inauthentic/mass-produced/repetitive content; unsatisfying content;
   AI personas on sensitive topics; altered/synthetic disclosure; advertiser-friendly guidelines; copyright). Use only these statuses:
   "Potential Violation", "Needs Human Review", "No Issue Detected", "Not Assessed". Never say a video is safe because of a disclaimer,
   watermark, voiceover or clip length; never suggest hiding AI use; never invent minimum lengths, word counts or upload frequencies.

ANSWER FORMAT — reply with ONE JSON code block and nothing else:
```json
{"findings": [
  {"section": "visuals | glitch | continuity | stock | editing | text | voice | sound | script | hook | pacing",
   "start": "mm:ss", "end": "mm:ss", "title": "short problem name",
   "explanation": "what exactly is wrong (quote on-screen text or narration where relevant)",
   "severity": "high | medium | low", "confidence": "high | medium | low", "fix": "how to fix it"}],
 "policy": [{"group": "Reused Content | Repetitive / Mass-Produced | Generic or Repetitive | Unsatisfying or Off-Putting | Other / Ad suitability / Copyright",
   "status": "Potential Violation | Needs Human Review | No Issue Detected | Not Assessed", "explanation": "evidence with timestamps"}],
 "summary": {"averageShotSeconds": 0, "shots": 0, "hook": "assessment", "strengths": ["..."], "topFixes": ["..."],
   "ratings": {"title": 0, "hook": 0, "script": 0, "visuals": 0, "voiceover": 0, "pacing": 0, "overall": 0},
   "ratingReasons": {"title": "one sentence", "hook": "...", "script": "...", "visuals": "...", "voiceover": "...", "pacing": "..."}}}
```""")
    return "\n".join(lines)


def _sec(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r"^\s*(?:(\d+):)?(\d{1,3}):(\d{2}(?:\.\d+)?)\s*$", str(v))
    if m:
        return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    try:
        return float(v)
    except ValueError:
        return None


def _repair_cut(t):
    """An answer cut off by the AI's output limit: keep every complete item and close the open brackets."""
    stack, in_str, esc, last_ok = [], False, False, None
    for i, ch in enumerate(t):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack:
                stack.pop()
            last_ok = (i + 1, list(stack))
        elif ch == "," and stack:
            last_ok = (i, list(stack))
    if not last_ok:
        raise ValueError("cut")
    end, st = last_ok
    return t[:end].rstrip().rstrip(",") + "".join(reversed(st))


def _extract_json(text, meta=None):
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    else:
        a, b = t.find("{"), t.rfind("}")
        if a < 0:
            raise ValueError("No JSON found in the pasted answer. Ask the AI: “Reply again with only the JSON code block.”")
        t = t[a:] if b < a or t.count("{") > t.count("}") else t[a:b + 1]
    t = t.replace("“", '"').replace("”", '"')
    t = re.sub(r",\s*([}\]])", r"\1", t)                       # trailing commas
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        if t.count("{") + t.count("[") <= t.count("}") + t.count("]"):
            raise ValueError("The answer's JSON is broken. Ask the AI: “Reply again with only the JSON code block.”")
        try:
            out = json.loads(re.sub(r",\s*([}\]])", r"\1", _repair_cut(t)))
        except (ValueError, json.JSONDecodeError):
            raise ValueError("The answer is cut off and couldn't be repaired. Ask the AI: “Your answer was cut off — reply again with only the JSON, shorter.”")
        if meta is not None:
            meta["cut"] = True
        return out


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", (s or "").lower()).split()


def parse_answer(text, report):
    """Returns {findings, policy, summary, warnings, stats}. Every finding gets a 'check' verdict from local data."""
    data = _extract_json(text)
    dur = (report.get("info") or {}).get("duration") or 0
    shots = report.get("shots") or []
    caps = report.get("captions") or []
    local = report.get("findings") or []
    warnings, out, glog = [], [], []
    raw = data.get("findings") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        raise ValueError("The answer has no \"findings\" list.")
    for n, g in enumerate(raw):
        if not isinstance(g, dict):
            continue
        a, b = _sec(g.get("start")), _sec(g.get("end"))
        if a is None:
            warnings.append(f"Item {n + 1} has no usable start time — skipped.")
            continue
        b = b if b is not None and b >= a else a
        sec = str(g.get("section") or "visuals").lower().split("|")[0].strip()
        sec = sec if sec in SECTIONS else "visuals"
        check, notes = "check by eye", []
        if dur and a > dur + 1:
            check, notes = "time outside the video", [f"{fmt_ts(a)} is after the end ({fmt_ts(dur)})"]
        # caption claims can be verified against the OCR caption track
        quoted = re.findall(r"[\"“‘']([^\"”’']{3,60})[\"”’']", str(g.get("explanation") or "") + " " + str(g.get("title") or ""))
        if sec == "text" and quoted and caps:
            near = [c for c in caps if c["end"] >= a - 3 and c["start"] <= b + 3]
            seen_txt = " ".join(c["text"] for c in near).lower()
            hit = [q for q in quoted if all(w in _norm(seen_txt) for w in _norm(q))]
            if hit:
                check, notes = "verified", [f"caption “{hit[0]}” is on screen at {fmt_ts(near[0]['start'])}"]
            elif near:
                notes.append("the quoted text wasn't found in the captions near this time — check the frame")
        # corroboration by the local checks
        same = [f for f in local if (f.get("start") or 0) <= b + 2 and (f.get("end") or 0) >= a - 2 and _related(sec, f)]
        if same and check == "check by eye":
            check = "also found by local checks"
            notes.append(same[0]["title"])
        s = next((s for s in shots if s["start"] <= a < s["end"]), shots[-1] if shots else None)
        fix = str(g.get("fix") or g.get("suggestion") or "")
        why = policy.lint(fix)
        if why:
            glog.append({"removed": fix, "reason": why})
            fix = ""
        sev = str(g.get("severity") or "medium").lower()
        conf = str(g.get("confidence") or "medium").lower()
        out.append({"id": f"g{n}", "module": "gemini", "section": sec, "type": f"gemini_{sec}", "category": "production" if sec not in ("hook", "pacing") else "editorial",
                    "title": str(g.get("title") or "AI finding")[:160], "start": a, "end": b,
                    "severity": sev if sev in ("high", "medium", "low") else "medium", "confidence": conf if conf in ("high", "medium", "low") else "medium",
                    "explanation": str(g.get("explanation") or "")[:1500], "suggestion": fix[:600], "check": check, "checkNotes": notes,
                    "evidence": {"frames": [s["key"]] if s and s.get("key") else [], "frameIsContext": True}})
    pol = []
    for p in (data.get("policy") or []) if isinstance(data, dict) else []:
        if isinstance(p, dict) and p.get("status") in policy.STATUSES and p.get("status") != "YouTube-Confirmed Violation":
            pol.append({"group": str(p.get("group") or "")[:80], "status": p["status"], "explanation": str(p.get("explanation") or "")[:1500]})
        elif isinstance(p, dict):
            warnings.append(f"Policy row “{p.get('group')}” used an unknown status (“{p.get('status')}”) — not imported.")
    summ = data.get("summary") if isinstance(data, dict) and isinstance(data.get("summary"), dict) else {}
    if isinstance(summ.get("ratings"), dict):
        clean_r = {}
        for k, v in summ["ratings"].items():
            try:
                clean_r[str(k)[:20]] = max(0.0, min(10.0, float(v)))
            except (TypeError, ValueError):
                pass
        summ["ratings"] = clean_r
    for k in ("strengths", "topFixes"):
        if isinstance(summ.get(k), list):
            summ[k] = policy.clean_advice([str(x) for x in summ[k]], glog)
    stats = {"items": len(out), "verified": sum(f["check"] == "verified" for f in out),
             "corroborated": sum(f["check"] == "also found by local checks" for f in out),
             "outOfRange": sum(f["check"] == "time outside the video" for f in out)}
    if summ.get("shots") and report.get("stats", {}).get("visual", {}).get("shots"):
        stats["shotsGemini"], stats["shotsLocal"] = summ.get("shots"), report["stats"]["visual"]["shots"]
    return {"findings": out, "policy": pol, "summary": summ, "warnings": warnings, "guardrails": glog, "stats": stats}


_REL = {"visuals": ("visuals",), "glitch": ("ai",), "continuity": ("ai",), "stock": ("sources",), "editing": ("visuals", "audio"),
        "text": ("text",), "voice": ("voice",), "sound": ("audio",), "script": ("script", "ai"), "hook": ("hook",), "pacing": ("pacing", "visuals")}


def _related(sec, f):
    return f.get("module") in _REL.get(sec, ())
