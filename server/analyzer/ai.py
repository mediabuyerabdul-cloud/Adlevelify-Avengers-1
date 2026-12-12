"""Local AI checks through Ollama (free, runs on your PC). Nothing is sent to the internet.

Vision model  → per-frame: visual glitches (distorted faces, extra/missing limbs, warped hands, garbled text),
                characters' appearance, whether the picture fits the narration at that moment.
Text model    → character-consistency grouping across the video, hook assessment.
Everything here is labelled as an AI assessment to verify by eye; it never decides a policy status alone."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

from .media import Cancelled, fmt_ts

OLLAMA = os.environ.get("AVENGER_OLLAMA", "http://localhost:11434")
VISION_HINTS = ("llava", "bakllava", "qwen2.5vl", "qwen2.5-vl", "qwen2-vl", "qwen3-vl", "llama3.2-vision", "minicpm-v", "gemma3", "moondream",
                "granite3.2-vision", "llama4", "mistral-small3.1", "mistral-small3.2")
RECOMMENDED = [  # (model, min VRAM GB for GPU use, min RAM GB for CPU use, note)
    ("qwen2.5vl:7b", 8, 16, "best quality on an 8 GB+ graphics card"),
    ("qwen2.5vl:3b", 4, 8, "good balance; works on most PCs"),
    ("moondream", 2, 4, "smallest/fastest, simpler answers"),
]
TEXT_RECOMMENDED = [("qwen2.5:7b", 6, 12), ("llama3.2:3b", 3, 6)]


def _req(path, body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(OLLAMA + path, data=data, headers={"Content-Type": "application/json"}, method="POST" if data else "GET")
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read())


def models():
    try:
        return [m["name"] for m in _req("/api/tags", timeout=1.5).get("models", [])]
    except Exception:
        return None


def is_vision(name):
    n = name.lower()
    return any(h in n for h in VISION_HINTS)


def hardware():
    ram = None
    try:
        if os.name == "nt":
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS(); m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            ram = m.ullTotalPhys / 2 ** 30
        else:
            ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except Exception:
        pass
    gpu = []
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
            for line in out.strip().splitlines():
                name, mem = [x.strip() for x in line.rsplit(",", 1)]
                gpu.append({"name": name, "vramGB": round(int(mem) / 1024, 1)})
        except Exception:
            pass
    vram = max((g["vramGB"] for g in gpu), default=0)
    # The 7b vision model is only practical on an NVIDIA card; on CPU (incl. AMD cards Ollama can't use) the 3b is the sensible default.
    def fits(m, v, r):
        return vram >= v if vram else ((ram or 0) >= r and m != "qwen2.5vl:7b")
    rec = next((m for m, v, r, _ in RECOMMENDED if fits(m, v, r)), RECOMMENDED[-1][0])
    trec = next((m for m, v, r in TEXT_RECOMMENDED if (vram >= v) or (ram or 0) >= r), TEXT_RECOMMENDED[-1][0])
    return {"ramGB": round(ram, 1) if ram else None, "gpus": gpu, "cpuCores": os.cpu_count(), "recommendedVision": rec, "recommendedText": trec,
            "options": [{"model": m, "note": n, "fits": fits(m, v, r), "recommended": m == rec} for m, v, r, n in RECOMMENDED]}


def _key(m):
    return str(m or "").lower().removesuffix(":latest")


def pick_vision(installed, chosen=None):
    """Chosen model if set; else this PC's recommended one if installed; else the best installed by quality order."""
    if chosen:
        return chosen
    vis = [m for m in installed if is_vision(m)]
    if not vis:
        return None
    rec = hardware()["recommendedVision"]
    for want in [rec] + [m for m, *_ in RECOMMENDED]:
        hit = next((m for m in vis if _key(m) == _key(want)), None)
        if hit:
            return hit
    return vis[0]


def pull(name, on_progress=None, is_cancelled=lambda: False):
    r = urllib.request.Request(OLLAMA + "/api/pull", data=json.dumps({"name": name, "stream": True}).encode(),
                               headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(r, timeout=3600) as resp:
        for line in resp:
            if is_cancelled():
                raise Cancelled()
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if j.get("error"):
                raise RuntimeError(j["error"])
            if on_progress and j.get("total"):
                on_progress(j.get("completed", 0) / j["total"], j.get("status", ""))
    return True


def _json(text):
    text = (text or "").strip()
    m = re.search(r"\{.*\}|\[.*\]", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        return None


def generate(model, prompt, images=None, timeout=240):
    body = {"model": model, "prompt": prompt, "stream": False, "format": "json", "options": {"temperature": 0, "num_ctx": 4096}}
    if images:
        body["images"] = images
    return _json(_req("/api/generate", body, timeout=timeout).get("response"))


FRAME_PROMPT = """You are checking one frame from a finished YouTube video for real production mistakes.
{narr_part}
{text_part}
Reply with JSON only, using exactly these keys:
{{"description": "one sentence: what the frame shows",
 "characters": [{{"label": "who (e.g. old farmer, young woman)", "appearance": "hair colour and style, beard, clothing and colours"}}],
 "objects": [{{"label": "important recurring object (vehicle, tool, building)", "details": "type, colour, era/model"}}],
 "glitches": [{{"type": "distorted face | extra or missing limbs | warped hands | malformed object | unreadable gibberish text on an object | interface/placeholder overlay", "detail": "what exactly looks wrong and where"}}],
 "matches_narration": "yes | partly | no | unclear",
 "reason": "if not yes: what in the picture contradicts the narration (objects, colours, season, weather, time of day, action)",
 "photorealistic": true or false,
 "looks_ai_generated": "yes | no | unclear"}}
Rules:
- Subtitles/captions drawn on the video are intentional. Never report them as a glitch or as a mismatch.
- Report a glitch only if it is clearly visible and clearly wrong. Use [] when there is none.
- Answer "no" for matches_narration only when the picture clearly contradicts what is said; if unsure answer "unclear"."""


def check_frames(model, frames, on_progress=None, is_cancelled=lambda: False):
    """frames: [{start, end, path, narration}] → raw answers (cached by caller)."""
    out = []
    for n, fr in enumerate(frames):
        if is_cancelled():
            raise Cancelled()
        try:
            img = base64.b64encode(Path(fr["path"]).read_bytes()).decode()
            narr = (fr.get("narration") or "").strip()
            cap = (fr.get("captions") or "").strip()
            prompt = FRAME_PROMPT.format(
                narr_part=f'Narration heard around this moment: "{narr[:500]}"' if narr else
                "No narration text is available for this moment: answer matches_narration with \"unclear\".",
                text_part=f'Caption/subtitle text drawn on this frame (intentional, not a glitch): "{cap[:200]}"' if cap else "")
            ans = generate(model, prompt, [img])
        except Exception as e:
            ans = {"error": str(e)[:200]}
        out.append({**{k: fr.get(k) for k in ("start", "end", "path", "narration", "captions")}, "answer": ans or {"error": "unreadable answer"}})
        if on_progress:
            on_progress((n + 1) / max(1, len(frames)))
    return out


_NO_GLITCH = re.compile(r"\b(no (visible |obvious |apparent )?(glitch|glitches|problems?|issues?|errors?|artifacts?)|none|n/a|not a glitch|nothing (wrong|unusual)|appears? (normal|natural|fine)|looks? (normal|natural|fine)|is intentional)\b", re.I)
_TEXTY = re.compile(r"\b(text|word|words|caption|subtitle|letters|written|overlay)\b", re.I)


def _quoted(s):
    return [q for q in re.findall(r"[\"'“‘]([^\"'”’]{2,60})[\"'”’]", s or "")]


def _is_real_glitch(g, fr_caption, spell=None):
    typ, det = str(g.get("type") or ""), str(g.get("detail") or "")
    if "|" in typ:                       # the model copied the list of options instead of choosing
        typ = ""
    blob = f"{typ} {det}"
    if not det.strip() or _NO_GLITCH.search(blob):
        return False
    if _TEXTY.search(blob) or "garbled" in blob.lower() or "gibberish" in blob.lower():
        # text claims: only keep gibberish that is NOT the captions and is not ordinary words
        qs = _quoted(det)
        if not qs:
            return False
        capn = re.sub(r"[^a-z ]", "", (fr_caption or "").lower())
        for q in qs:
            ql = re.sub(r"[^a-z ]", "", q.lower()).strip()
            if not ql or ql in capn or (capn and any(w in capn.split() for w in ql.split())):
                continue
            words = ql.split()
            if spell is not None and all(w in spell for w in words):
                continue
            return True
        return False
    return True


def findings_from_frames(answers, spell=None):
    f = []
    ok = [a for a in answers if isinstance(a.get("answer"), dict) and "error" not in a["answer"]]
    for a in ok:
        ans = a["answer"]
        for g in ans.get("glitches") or []:
            if not isinstance(g, dict) or not _is_real_glitch(g, a.get("captions"), spell):
                continue
            typ = str(g.get("type") or "")
            typ = "visual problem" if "|" in typ or not typ else typ
            f.append({"module": "ai", "type": "visual_glitch", "category": "production", "title": f"Possible visual glitch: {typ}",
                      "severity": "medium", "confidence": "low", "start": a["start"], "end": a["end"], "evidence": {"frames": [a["path"]]},
                      "explanation": f"Local AI check: {g.get('detail')}. Frame: {ans.get('description', '')}",
                      "suggestion": "Look at this shot; regenerate or replace the image if the problem is real."})
        mn = str(ans.get("matches_narration", "")).lower()
        reason = str(ans.get("reason") or "")
        if mn.startswith("no") and a.get("narration") and not re.search(r"silent|no narration|not provided|missing|caption|subtitle|\btext\b", reason, re.I):
            f.append({"module": "ai", "type": "visual_mismatch", "category": "production", "title": "Picture may contradict the narration",
                      "severity": "low", "confidence": "low", "start": a["start"], "end": a["end"], "evidence": {"frames": [a["path"]]},
                      "explanation": f"Narration: “{a['narration'][:160]}”. Local AI check: {reason} (frame shows: {ans.get('description', '')})",
                      "suggestion": "Use a visual that shows what is being said at this moment."})
    realistic_ai = [a for a in ok if str(a["answer"].get("looks_ai_generated", "")).lower().startswith("yes") and a["answer"].get("photorealistic") is True]
    stats = {"framesChecked": len(answers), "answered": len(ok), "failed": len(answers) - len(ok),
             "realisticAiFrames": len(realistic_ai), "aiLookingFrames": sum(str(a["answer"].get("looks_ai_generated", "")).lower().startswith("yes") for a in ok)}
    return f, stats, realistic_ai


CHAR_PROMPT = """Below are descriptions of people and important objects seen in frames of one story video, with timestamps.
Group descriptions that are the same person or the same object (e.g. "Walt's truck"), then list only CLEAR continuity
errors: a different vehicle type/colour/model, different tool, different hair colour (e.g. brown vs white), different
clothing style, different art style. Do NOT report: grey vs white hair, small age-estimate differences, lighting or
angle differences, "not visible", or anything you are unsure about.
{items}
Reply with JSON only: {{"inconsistencies": [{{"subject": "...", "times": ["m:ss", "m:ss"], "issue": "what changed"}}]}}
Use an empty list when everything is consistent."""

_TRIVIAL = re.compile(r"\bage\b|not visible|unclear|lighting|angle|slightly|gr[ae]y\W+(to|and|vs\.?)\W+white|white\W+(to|and|vs\.?)\W+gr[ae]y", re.I)


def character_consistency(model, answers):
    items = []
    for a in answers:
        ans = a.get("answer") or {}
        for c in (ans.get("characters") or [])[:3]:
            if isinstance(c, dict) and c.get("appearance"):
                items.append(f"- {fmt_ts(a['start'])}: person: {c.get('label', '?')} — {c['appearance']}")
        for o in (ans.get("objects") or [])[:3]:
            if isinstance(o, dict) and o.get("details"):
                items.append(f"- {fmt_ts(a['start'])}: object: {o.get('label', '?')} — {o['details']}")
    if len(items) < 2:
        return [], {"characterMentions": len(items)}
    try:
        res = generate(model, CHAR_PROMPT.format(items="\n".join(items[:160])), timeout=300) or {}
    except Exception as e:
        return [], {"characterMentions": len(items), "error": str(e)[:200]}
    f = []
    seen = set()
    for inc in res.get("inconsistencies") or []:
        if not isinstance(inc, dict) or _TRIVIAL.search(str(inc.get("issue", ""))):
            continue
        key = (str(inc.get("subject") or inc.get("character") or "").lower(), str(inc.get("issue", "")).lower()[:40])
        if key in seen:
            continue
        seen.add(key)
        inc["character"] = inc.get("subject") or inc.get("character")
        secs = []
        for t in inc.get("times") or []:
            m = re.match(r"(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)", str(t))
            if m:
                secs.append(int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3)))
        f.append({"module": "ai", "type": "character_inconsistency", "category": "production",
                  "title": f"Continuity: {inc.get('character') or 'character/object'} changes", "severity": "medium", "confidence": "low",
                  "start": min(secs) if secs else 0, "end": max(secs) if secs else 0, "times": secs,
                  "explanation": f"Local AI check: {inc.get('issue', '')} (at {', '.join(str(t) for t in inc.get('times') or [])}).",
                  "suggestion": "Keep the same reference image/seed or style settings for this person/object, and regenerate the odd ones out."})
    return f, {"characterMentions": len(items)}


HOOK_PROMPT = """Video title: "{title}"
Narration of the first {secs} seconds: "{hook}"
Competitor openings in this niche (first ~30 s of narration):
{comp}
As an editor, assess this opening. Reply with JSON only:
{{"summary": "what the opening does", "title_promise_addressed": "yes | partly | no", "strengths": ["..."], "weaknesses": ["..."], "suggestions": ["concrete rewrite ideas"]}}"""


def hook_assessment(model, title, hook, comp_hooks, secs=30):
    comp = "\n".join(f"- {c[:300]}" for c in comp_hooks[:6]) or "- (none supplied)"
    try:
        return generate(model, HOOK_PROMPT.format(title=title.replace('"', "'"), hook=hook[:1500].replace('"', "'"), comp=comp, secs=secs), timeout=300)
    except Exception as e:
        return {"error": str(e)[:200]}
