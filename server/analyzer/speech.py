"""Speech: local transcription (faster-whisper) or a supplied SRT/VTT, then voiceover checks.

Voiceover checks: breaks inside narration, speaking-rate changes, unclear words, repeated words / restarts,
fillers, and flat (monotone) delivery measured from pitch variation.
"""
from __future__ import annotations

import re
import wave
from pathlib import Path

import numpy as np

from .media import Cancelled, fmt_ts

MODELS = ["tiny", "base", "small", "medium", "large-v3"]


def whisper_available():
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def gpu_info():
    out = {"cuda": False, "devices": 0}
    try:
        import ctranslate2
        n = ctranslate2.get_cuda_device_count()
        out.update(cuda=n > 0, devices=n)
    except Exception:
        pass
    return out


def pick_model(choice, duration, gpu):
    if choice in MODELS:
        return choice
    if gpu.get("cuda"):
        return "large-v3" if duration < 3 * 3600 else "medium"
    return "small" if duration <= 40 * 60 else "base"


def load_wav_16k(path):
    """16 kHz mono PCM WAV (written by the audio pass) → float32 array in [-1, 1]."""
    with wave.open(str(path)) as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise RuntimeError("internal audio file has an unexpected format")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(wav, models_dir: Path, choice="auto", language=None, duration=0, on_progress=None, is_cancelled=lambda: False):
    from faster_whisper import WhisperModel
    gpu = gpu_info()
    size = pick_model(choice, duration, gpu)
    device, ctype = ("cuda", "float16") if gpu["cuda"] else ("cpu", "int8")
    models_dir.mkdir(parents=True, exist_ok=True)
    model_size = [size]

    # Feed the audio as a numpy array: passing a file path makes faster-whisper decode it with PyAV, and newer PyAV
    # releases reject the arguments faster-whisper uses ("open() got an unexpected keyword argument 'metadata_errors'").
    audio = load_wav_16k(wav)

    def start(dev, ct):
        m = WhisperModel(model_size[0], device=dev, compute_type=ct, download_root=str(models_dir))
        sg, inf = m.transcribe(audio, word_timestamps=True, vad_filter=True, language=language or None, condition_on_previous_text=False)
        it = iter(sg)
        first = next(it, None)          # CUDA library problems surface on the first segment
        return first, it, inf
    try:
        first, it, info = start(device, ctype)
    except Exception:
        if device != "cuda":
            raise
        device, ctype = "cpu", "int8"     # graphics-card libraries missing (cuBLAS/cuDNN) → fall back to CPU
        model_size[0] = size = pick_model(choice, duration, {"cuda": False})
        first, it, info = start(device, ctype)
    import itertools
    segs = itertools.chain([first] if first is not None else [], it)
    out = []
    for s in segs:
        if is_cancelled():
            raise Cancelled()
        words = [{"start": float(w.start), "end": float(w.end), "word": w.word.strip(), "p": round(float(w.probability), 3)} for w in (s.words or []) if w.word.strip()]
        out.append({"start": float(s.start), "end": float(s.end), "text": s.text.strip(), "words": words,
                    "noSpeech": round(float(getattr(s, "no_speech_prob", 0) or 0), 3)})
        if on_progress and duration:
            on_progress(min(1.0, s.end / duration))
    return {"engine": f"faster-whisper {size} ({device})", "language": getattr(info, "language", None), "segments": out}


# ---------------------------------------------------------------- subtitle files
def _t(x):
    x = x.strip().replace(",", ".")
    parts = x.split(":")
    try:
        parts = [float(p) for p in parts]
    except ValueError:
        return None
    while len(parts) < 3:
        parts.insert(0, 0.0)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def parse_subtitles(text):
    """SRT or WebVTT → segments; words get evenly spread times inside each cue (marked as estimated)."""
    text = text.replace("\r", "")
    segs = []
    for block in re.split(r"\n\s*\n", text):
        m = re.search(r"([\d:.,]+)\s*-->\s*([\d:.,]+)", block)
        if not m:
            continue
        a, b = _t(m.group(1)), _t(m.group(2))
        if a is None or b is None or b <= a:
            continue
        lines = block[m.end():].strip().splitlines()
        body = " ".join(re.sub(r"<[^>]+>", "", l).strip() for l in lines if l.strip() and not l.strip().isdigit())
        if not body:
            continue
        if segs and segs[-1]["text"] == body:      # VTT rolling duplicates
            segs[-1]["end"] = b
            continue
        segs.append({"start": a, "end": b, "text": body})
    for s in segs:
        toks = s["text"].split()
        span = (s["end"] - s["start"]) / max(1, len(toks))
        s["words"] = [{"start": s["start"] + i * span, "end": s["start"] + (i + 0.9) * span, "word": w, "p": None} for i, w in enumerate(toks)]
    return {"engine": "subtitle file (word times estimated)", "language": None, "segments": segs}


def all_words(sp):
    return [w for s in sp["segments"] for w in s["words"]]


# ---------------------------------------------------------------- pitch for monotony
def _read_wav(path):
    with wave.open(str(path)) as w:
        sr = w.getframerate()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return a, sr


def pitch_track(a, sr, spans, hop=0.03, win=0.04):
    """Autocorrelation pitch inside the given (start,end) spans. Returns [(t, f0)] for voiced frames."""
    n = int(win * sr)
    lo, hi = int(sr / 400), int(sr / 70)
    out = []
    for s, e in spans:
        t = s
        while t + win < e:
            i = int(t * sr)
            fr = a[i:i + n]
            if len(fr) < n:
                break
            fr = fr - fr.mean()
            en = float((fr ** 2).sum())
            if en > 1e-4:
                spec = np.fft.rfft(fr, 2 * n)
                ac = np.fft.irfft(spec * np.conj(spec))[:n]
                ac /= ac[0] + 1e-9
                seg = ac[lo:hi]
                if len(seg):
                    k = int(np.argmax(seg))
                    if seg[k] > 0.45:
                        out.append((t, sr / (lo + k)))
            t += hop
    return out


# ---------------------------------------------------------------- voiceover analysis
FILLERS = {"um", "uh", "erm", "ah", "hmm", "uhm"}


def _clean(w):
    return re.sub(r"[^\w']", "", w.lower())


def analyse_speech(sp, info, wav=None, depth="standard"):
    dur = info["duration"]
    words = all_words(sp)
    f = []
    if not words:
        return {"findings": [], "stats": {"words": 0}, "coverage": {"speech": 0},
                "notAssessed": "No narration was detected in the audio."}
    estimated = words[0]["p"] is None
    first, last = words[0]["start"], words[-1]["end"]
    # ---- breaks inside the narration
    gaps = []
    for a, b in zip(words, words[1:]):
        g = b["start"] - a["end"]
        if g >= 2.5:
            gaps.append((a["end"], b["start"]))
    for a, b in gaps:
        f.append({"module": "voice", "type": "vo_break", "category": "production", "title": f"Narration stops for {b - a:.1f} s",
                  "severity": "medium" if b - a >= 4 else "low", "confidence": "medium" if estimated else "high", "start": a, "end": b,
                  "explanation": "There is no narration between these points. Fine if it's a deliberate pause over strong visuals or music; otherwise a line may be missing.",
                  "suggestion": "Check the script for a skipped line, or tighten the gap."})
    # ---- speaking rate per minute
    per_min = {}
    for w in words:
        per_min.setdefault(int(w["start"] // 60), 0)
        per_min[int(w["start"] // 60)] += 1
    speech_time = sum(min(s["end"], dur) - s["start"] for s in sp["segments"])
    wpm = len(words) / max(speech_time / 60, 1e-6)
    mins = sorted(per_min)
    rates = []
    for m in mins:
        span_a, span_b = max(m * 60, first), min(m * 60 + 60, last)
        if span_b - span_a >= 30:
            rates.append((m, per_min[m] / ((span_b - span_a) / 60)))
    if len(rates) >= 3:
        med = float(np.median([r for _, r in rates]))
        for m, r in rates:
            if r > med * 1.35 or r < med * 0.6:
                f.append({"module": "voice", "type": "rate_change", "category": "production",
                          "title": f"Narration {'much faster' if r > med else 'much slower'} in minute {m + 1} ({r:.0f} wpm vs {med:.0f})",
                          "severity": "low", "confidence": "medium", "start": m * 60, "end": min(dur, m * 60 + 60),
                          "explanation": "The pace changes noticeably compared with the rest of the voiceover.",
                          "suggestion": "Check this minute was recorded/generated with the same settings, or that the change is intentional."})
    # ---- unclear words (low recognition confidence clusters)
    if not estimated:
        low = [w for w in words if w["p"] is not None and w["p"] < 0.35 and len(_clean(w["word"])) > 2]
        cl = []
        for w in low + [None]:
            if w is not None and (not cl or w["start"] - cl[-1]["end"] < 3):
                cl.append(w); continue
            if len(cl) >= 3:
                f.append({"module": "voice", "type": "unclear", "category": "production", "title": f"Narration hard to make out ({len(cl)} unclear words)",
                          "severity": "low", "confidence": "low", "start": cl[0]["start"], "end": cl[-1]["end"],
                          "explanation": "Speech recognition struggled here: " + " ".join(x["word"] for x in cl[:8]) + ". Mumbling, music over the voice or a bad edit are common causes.",
                          "suggestion": "Listen to this part; re-record or lower background audio if it is unclear."})
            cl = [w] if w is not None else []
    # ---- repeated words / restarts, fillers
    for a, b in zip(words, words[1:]):
        ca, cb = _clean(a["word"]), _clean(b["word"])
        if ca and ca == cb and len(ca) > 1 and ca not in {"very", "really", "no", "yes", "bye", "ha", "far", "so", "that", "had"} and b["start"] - a["end"] < 0.8:
            f.append({"module": "voice", "type": "repeat_word", "category": "production", "title": f"Repeated word “{ca} {ca}”",
                      "severity": "low", "confidence": "medium", "start": a["start"], "end": b["end"],
                      "explanation": "A word is said twice in a row — often a stumble or a duplicated audio clip.",
                      "suggestion": "Cut the duplicate."})
    fill = [w for w in words if _clean(w["word"]) in FILLERS]
    if len(fill) >= 3:
        f.append({"module": "voice", "type": "fillers", "category": "production", "title": f"{len(fill)} filler sounds (um/uh)",
                  "severity": "low", "confidence": "medium", "start": fill[0]["start"], "end": fill[-1]["end"], "times": [w["start"] for w in fill[:20]],
                  "explanation": "Filler sounds at: " + ", ".join(fmt_ts(w["start"]) for w in fill[:10]) + ".",
                  "suggestion": "Trim them in the edit."})
    # ---- monotony from pitch variation
    mono = None
    if wav and Path(wav).exists():
        a, sr = _read_wav(wav)
        spans = [(s["start"], s["end"]) for s in sp["segments"]]
        step = {"quick": 3, "standard": 2, "deep": 1}.get(depth, 2)
        spans = spans[::step] if len(spans) > 60 else spans
        pt = pitch_track(a, sr, spans)
        if len(pt) >= 40:
            f0 = np.array([p for _, p in pt])
            semis = 12 * np.log2(f0 / np.median(f0))
            semis = semis[np.abs(semis) < 12]
            spread = float(np.std(semis))
            mono = {"pitchSpreadSemitones": round(spread, 2), "medianF0": round(float(np.median(f0)), 1), "frames": len(pt)}
            # per-window spread to locate flat sections
            win = {}
            for (t, p) in pt:
                win.setdefault(int(t // 60), []).append(p)
            flat = []
            for k, vals in sorted(win.items()):
                if len(vals) >= 30:
                    v = 12 * np.log2(np.array(vals) / np.median(vals))
                    v = v[np.abs(v) < 12]
                    if float(np.std(v)) < 1.2:
                        flat.append(k)
            if spread < 1.5:
                f.append({"module": "voice", "type": "monotone", "category": "production",
                          "title": f"Flat, monotone delivery (pitch varies only ±{spread:.1f} semitones)",
                          "severity": "medium", "confidence": "medium", "start": first, "end": last,
                          "explanation": "Natural narration usually moves through a wider pitch range; very little variation sounds robotic and can lose viewers.",
                          "suggestion": "Re-record with more emphasis, or if using a synthetic voice, raise its expressiveness/stability settings and vary sentence emphasis."})
            elif flat:
                for k in flat[:6]:
                    f.append({"module": "voice", "type": "monotone", "category": "production", "title": f"Flat delivery in minute {k + 1}",
                              "severity": "low", "confidence": "low", "start": k * 60, "end": min(dur, k * 60 + 60),
                              "explanation": "Pitch hardly changes in this minute.", "suggestion": "Add emphasis or re-record this part."})
    stats = {"words": len(words), "wpm": round(wpm, 1), "speechSeconds": round(speech_time, 1), "speechShare": round(speech_time / dur, 3) if dur else 0,
             "firstWordAt": round(first, 2), "breaks": len(gaps), "engine": sp.get("engine"), "language": sp.get("language"),
             "wordsByMinute": [per_min.get(m, 0) for m in range(int(dur // 60) + 1)], "pitch": mono, "timesEstimated": estimated}
    return {"findings": f, "stats": stats, "coverage": {"speech": 1.0}}
