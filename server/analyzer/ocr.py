"""On-screen text: OCR of one full-quality frame per shot → spelling, readability (size, contrast,
time on screen), stock-watermark detection, and text ↔ narration agreement."""
from __future__ import annotations

import re
from pathlib import Path

import os as _os
WORKERS = max(2, min(8, _os.cpu_count() or 2))   # parallel ffmpeg seeks / OCR jobs

import numpy as np
from PIL import Image, ImageOps

from .media import fmt_ts

WATERMARKS = ["shutterstock", "getty images", "gettyimages", "istock", "adobe stock", "alamy", "depositphotos", "dreamstime",
              "123rf", "pond5", "storyblocks", "videoblocks", "envato", "pixabay", "pexels", "unsplash", "bigstock", "canstock",
              "watermark", "preview only", "sample", "artgrid", "motion array"]
_spell = None


def available():
    from . import textocr
    return textocr.available()


def _spellchecker(extra=()):
    global _spell
    if _spell is None:
        try:
            from spellchecker import SpellChecker
            _spell = SpellChecker()
        except Exception:
            _spell = False
    if _spell and extra:
        _spell.word_frequency.load_words([w.lower() for w in extra])
    return _spell or None


def _variants(im, kinds=("grey", "inverted", "white", "dark")):
    """Grey, inverted, and colour masks for white / dark captions (busy backgrounds defeat plain OCR)."""
    from PIL import ImageFilter
    g = im.convert("L")
    if g.width < 1600:
        g = g.resize((int(g.width * 1.5), int(g.height * 1.5)), Image.LANCZOS)
    a = np.asarray(g)
    if "grey" in kinds:
        yield "grey", g, 1.5 if im.width < 1600 else 1
    if "inverted" in kinds:
        yield "inverted", ImageOps.invert(g), 1.5 if im.width < 1600 else 1
    for name, mask in (("white", a > 200), ("dark", a < 50)):
        if name in kinds and 0.002 < mask.mean() < 0.6:
            yield name, Image.fromarray(np.where(mask, 0, 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(3)), 1.5 if im.width < 1600 else 1


def read_text(path, kinds=("grey", "inverted", "white", "dark")):
    """Returns lines: [{text, conf, box:(x,y,w,h), words:[(word,conf)], agree, readings}]."""
    from . import textocr
    if textocr.engine() == "rapidocr":
        lines = textocr.read_lines(path) or []
        spell = _spellchecker()
        out = []
        for L in lines:
            core = [w for w, _ in L["words"] if re.search(r"[A-Za-z0-9]", w)]
            if not core:
                continue
            # one strong engine: treat a confident reading as agreed; keep the raw reading for the variance rule
            agree = {re.sub(r"[^a-z']", "", w.lower()): (2 if L["conf"] >= 80 else 1) for w, _ in L["words"]}
            out.append({**L, "agree": agree, "readings": [L["text"], L["raw"]]})
        return out
    return _read_text_tesseract(path, kinds)


def _read_text_tesseract(path, kinds=("grey", "inverted", "white", "dark")):
    import pytesseract
    im = Image.open(path)
    spell = _spellchecker()
    found = []
    for _name, variant, scale in _variants(im, kinds):
        d = pytesseract.image_to_data(variant, config="--psm 11", output_type=pytesseract.Output.DICT)
        lines = {}
        for i, w in enumerate(d["text"]):
            w = (w or "").strip()
            try:
                c = float(d["conf"][i])
            except ValueError:
                c = -1
            if not w or c < 0:
                continue
            key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
            L = lines.setdefault(key, {"words": [], "x0": 1e9, "y0": 1e9, "x1": 0, "y1": 0})
            L["words"].append((w, c))
            x, y, ww, hh = (int(v / scale) for v in (d["left"][i], d["top"][i], d["width"][i], d["height"][i]))
            L["x0"], L["y0"] = min(L["x0"], x), min(L["y0"], y)
            L["x1"], L["y1"] = max(L["x1"], x + ww), max(L["y1"], y + hh)
        for L in lines.values():
            good = [(w, c) for w, c in L["words"] if c >= 60 and re.search(r"[A-Za-z0-9]", w)]
            alpha = [(w, c) for w, c in good if re.fullmatch(r"[^A-Za-z]*[A-Za-z][A-Za-z'’-]*[^A-Za-z]*", w)]
            # keep real-looking text only: a solid word (4+ letters, confident) — shapes in pictures make noise
            strong = [w for w, c in alpha if len(re.sub(r"[^A-Za-z]", "", w)) >= 4 and c >= 80]
            dictish = [w for w in strong if not spell or re.sub(r"[^a-z]", "", w.lower()) in spell or len(w) >= 6]
            if not dictish:
                continue
            found.append({"text": " ".join(w for w, _ in good), "conf": float(np.mean([c for _, c in good])),
                          "box": (L["x0"], L["y0"], L["x1"] - L["x0"], L["y1"] - L["y0"]), "words": good})
    # group the same line seen in several variants, keep the reading with the most real words, and remember
    # every reading — a word that only one preprocessing produced is not trusted for spelling claims
    def dict_words(l):
        return sum(1 for w, _ in l["words"] if spell and re.sub(r"[^a-z]", "", w.lower()) in spell)
    clusters = []
    for l in sorted(found, key=lambda l: -l["conf"]):
        cy = l["box"][1] + l["box"][3] / 2
        cl = next((c for c in clusters if abs(c["cy"] - cy) < max(c["h"], l["box"][3]) * 0.7
                   and not (l["box"][0] > c["x1"] or c["x0"] > l["box"][0] + l["box"][2])), None)
        if cl is None:
            clusters.append({"cy": cy, "h": l["box"][3], "x0": l["box"][0], "x1": l["box"][0] + l["box"][2], "items": [l]})
        else:
            cl["items"].append(l)
    out = []
    for cl in clusters:
        best = max(cl["items"], key=lambda l: (dict_words(l), len(l["text"]), l["conf"]))
        agree = {}
        for l in cl["items"]:
            for w in {re.sub(r"[^a-z']", "", w.lower()) for w, _ in l["words"]}:
                if w:
                    agree[w] = agree.get(w, 0) + 1
        best = dict(best)
        best["agree"] = agree
        best["readings"] = [l["text"] for l in cl["items"]]
        out.append(best)
    out.sort(key=lambda l: (l["box"][1], l["box"][0]))
    return out


def _watermark(low):
    for k in WATERMARKS:
        if k in low or (len(k) >= 7 and (k[1:] in low or k[:-1] in low)):
            return k
    return None


def _height(path):
    with Image.open(path) as im:
        return im.height


def _contrast(path, box):
    im = np.asarray(Image.open(path).convert("L"), dtype=np.float32)
    x, y, w, h = box
    pad = max(4, h // 3)
    inner = im[max(0, y):y + h, max(0, x):x + w]
    outer = im[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
    if inner.size == 0:
        return None
    lo, hi = np.percentile(inner, 10), np.percentile(inner, 90)
    l1, l2 = (max(lo, hi) / 255 + 0.05), (min(lo, hi) / 255 + 0.05)
    return round(l1 / l2, 2) if outer.size else None


def words_near(words, a, b, pad=3.0):
    return [re.sub(r"[^a-z']", "", w["word"].lower()) for w in (words or []) if w["end"] >= a - pad and w["start"] <= b + pad]


def spelling_issues(L, spell, near):
    """Only claims a misspelling when OCR is sure: several preprocessings read the same word, and it is not a
    word with its first/last letters cut off (the classic OCR error on coloured keyword captions — e.g. ROTECTION
    for PROTECTION). If the narration says the corrected word at that moment and OCR only dropped letters, it is
    an OCR miss, not a typo."""
    if not spell:
        return []
    bad = []
    for w, c in L["words"]:
        core = re.sub(r"^[^A-Za-z]+|[^A-Za-z']+$", "", w)
        low = core.lower()
        if len(core) < 3 or not core.replace("'", "").isalpha() or c < 75:
            continue
        if core.isupper() and len(core) <= 4:          # acronyms
            continue
        if low in spell or low.replace("'", "") in spell:
            continue
        if len(textfix.segment(low.upper())) >= 2:     # FORTHE = FOR + THE: words ran together, not a typo
            continue
        # another OCR pass read a real word here (e.g. PROTECTION vs ROTECTION) → OCR variance, not a typo
        others = {re.sub(r"[^a-z']", "", x.lower()) for r in L.get("readings", []) for x in r.split()}
        if any(o != low and o in spell and _sim(o, low) >= 0.75 for o in others):
            continue
        if L.get("agree", {}).get(low, 1) < 2 and c < 88:   # single uncertain reading → not trusted
            continue
        fix = spell.correction(low)
        if not fix or fix == low:
            continue
        if fix.endswith(low) or fix.startswith(low):   # letters missing at an edge = OCR clipping, not a typo
            continue
        if any(n and (n.endswith(low) or n.startswith(low)) and n != low and len(n) - len(low) <= 2 for n in near):
            continue
        if core[0].isupper() and not core.isupper() and (spell.word_frequency[fix] < 2000 or fix not in spell.edit_distance_1(low)):
            continue                                    # capitalised unknown word is probably a name
        if core.isupper() and fix not in spell.edit_distance_1(low):
            continue
        bad.append((core, fix.upper() if core.isupper() else fix if core[0].islower() else fix.capitalize()))
    return bad


def _spelling_finding(bad, L, a, b, path):
    return {"module": "text", "type": "spelling", "category": "production",
            "title": "Possible spelling mistake: " + ", ".join(f"“{x}” → “{y}”" for x, y in bad[:4]),
            "severity": "medium", "confidence": "medium", "start": a, "end": b,
            "evidence": {"frames": [path], "text": L["text"]},
            "explanation": f"On-screen text reads “{L['text']}” (the same reading came from several OCR passes).",
            "suggestion": "Check the frame; if the text really reads like this, correct it: " + "; ".join(f"{x} → {y}" for x, y in bad[:4]) + "."}


def analyse_text(frames, shots, words, info, known_words=(), caption_segments=None):
    """frames: [(shot, path)] full-quality frame per shot. words: narration words (for text↔narration check)."""
    H = info.get("height") or 1080
    spell = _spellchecker()
    f, seen, overlays = [], {}, []
    for shot, path in frames:
        try:
            lines = read_text(path)
        except Exception as e:
            return {"findings": [], "overlays": [], "coverage": {"text": 0}, "notAssessed": f"OCR failed: {e}"}
        if caption_segments:            # captions are checked separately (caption track); keep other on-screen text only
            fh = _height(path) or H
            lines = [L for L in lines if (L["box"][1] + L["box"][3] / 2) / fh < CAP_TOP]
        for L in lines:
            norm = re.sub(r"\W+", " ", L["text"].lower()).strip()
            item = {"start": shot["start"], "end": shot["end"], "text": L["text"], "conf": round(L["conf"]), "frame": path,
                    "heightPct": round(100 * L["box"][3] / (_height(path) or H), 2)}
            overlays.append(item)
            if norm in seen:      # same text across consecutive shots → one entry, longer duration
                seen[norm]["end"] = shot["end"]
                continue
            seen[norm] = item
            low = (L["text"] + " " + L.get("raw", "")).lower()
            wm = _watermark(low) or _watermark(low.replace(" ", ""))
            if wm:
                f.append({"module": "text", "type": "stock_watermark", "category": "copyright", "title": f"Stock watermark visible (“{wm}”)",
                          "severity": "high", "confidence": "high" if L["conf"] > 80 else "medium", "start": shot["start"], "end": shot["end"],
                          "evidence": {"frames": [path], "text": L["text"]},
                          "explanation": f"The frame shows “{L['text']}”. A visible stock watermark usually means an unlicensed preview file was used.",
                          "suggestion": "Replace it with the licensed, watermark-free download (keep the licence), or remove the clip."})
                continue
            bad = spelling_issues(L, spell, words_near(words, shot["start"], shot["end"]))
            if bad:
                f.append(_spelling_finding(bad, L, shot["start"], shot["end"], path))
            # readability on a phone
            if item["heightPct"] < 2.6:
                f.append({"module": "text", "type": "text_small", "category": "production", "title": "On-screen text may be too small on phones",
                          "severity": "low", "confidence": "medium", "start": shot["start"], "end": shot["end"], "evidence": {"frames": [path], "text": L["text"]},
                          "explanation": f"“{L['text'][:60]}” is only {item['heightPct']}% of the frame height.",
                          "suggestion": "Make important text larger (roughly 4–5% of frame height or more)."})
            cr = _contrast(path, L["box"])
            if cr is not None and cr < 3:
                f.append({"module": "text", "type": "text_contrast", "category": "production", "title": f"Low text contrast ({cr}:1)",
                          "severity": "low", "confidence": "low", "start": shot["start"], "end": shot["end"], "evidence": {"frames": [path], "text": L["text"]},
                          "explanation": "The text blends into its background.", "suggestion": "Add a shadow/outline or a background box behind the text."})
    # time on screen vs reading time
    for it in seen.values():
        n = len(it["text"].split())
        need = 0.8 + n * 0.3
        if it["end"] - it["start"] < need and n >= 3:
            f.append({"module": "text", "type": "text_short", "category": "production", "title": "Text not on screen long enough to read",
                      "severity": "low", "confidence": "medium", "start": it["start"], "end": it["end"], "evidence": {"frames": [it["frame"]], "text": it["text"]},
                      "explanation": f"{n} words shown for {it['end'] - it['start']:.1f} s (about {need:.1f} s needed).",
                      "suggestion": "Hold the text longer or shorten it."})
    # text ↔ narration: content words on screen should normally be said within ±10 s
    if words:
        for it in seen.values():
            if _watermark(it["text"].lower()):
                continue
            cw = re.findall(r"[a-z]{5,}", it["text"].lower())
            if len(cw) < 2:
                continue
            near = " ".join(w["word"].lower() for w in words if it["start"] - 10 <= w["start"] <= it["end"] + 10)
            hit = [w for w in cw if w[:5] in near]
            if not hit:
                f.append({"module": "text", "type": "text_mismatch", "category": "production", "title": "On-screen text not mentioned in the narration",
                          "severity": "low", "confidence": "low", "start": it["start"], "end": it["end"], "evidence": {"frames": [it["frame"]], "text": it["text"]},
                          "explanation": f"“{it['text'][:80]}” appears but nothing similar is said within 10 s.",
                          "suggestion": "Check the caption belongs to this moment."})
    return {"findings": f, "overlays": list(seen.values()), "coverage": {"text": 1.0}, "stats": {"textItems": len(seen)}}


# ---------------------------------------------------------------- burned-in captions (subtitles drawn into the picture)
from .media import CAP_BOTTOM, CAP_TOP  # noqa: E402
from . import textfix  # noqa: E402
STOP = set("the and for with that this was were are you his her him she they them our your from have had has not but all out into over".split())


def caption_frames(video, work: Path, duration, every=0.5, on_progress=None, is_cancelled=lambda: False):
    """The caption band (lower part of the picture) every `every` seconds, with exact timestamps."""
    from .media import run_ffmpeg
    d = work / "cap"
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("c_*.jpg"):
        f.unlink()
    fc = (f"[0:v]select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{every})',showinfo@cp,"
          f"crop=iw:ih*{CAP_BOTTOM - CAP_TOP:.2f}:0:ih*{CAP_TOP:.2f},scale='min(1280,iw)':-2[o]")
    args = ["-i", str(video), "-an", "-sn", "-filter_complex", fc, "-map", "[o]", "-fps_mode", "passthrough", "-q:v", "3", str(d / "c_%06d.jpg")]
    try:
        err = run_ffmpeg(args, duration, on_progress, is_cancelled)
    except RuntimeError as e:
        if "fps_mode" not in str(e):
            raise
        args[args.index("-fps_mode"):args.index("-fps_mode") + 2] = ["-vsync", "0"]
        err = run_ffmpeg(args, duration, on_progress, is_cancelled)
    ts = [float(m) for m in re.findall(r"\[showinfo@cp[^\]]*\][^\n]*?pts_time:([\d.]+)", err)]
    files = sorted(d.glob("c_*.jpg"))
    if len(ts) != len(files):
        ts = [i * every for i in range(len(files))]
    return list(zip(ts, [str(f) for f in files]))


def _text_mask_sig(path):
    """(coarse grid of bright/coloured pixels, count of text-like pixels). Text-like = bright pixel touching a dark
    outline/shadow, which is how captions are drawn — snow, sky and white objects rarely look like that.
    Decoded at 1/4 size (JPEG draft mode) so thousands of frames take seconds."""
    with Image.open(path) as im:
        im.draft("RGB", (max(1, im.width // 4), max(1, im.height // 4)))
        a = np.asarray(im.convert("RGB"), dtype=np.int16)
    mx, mn = a.max(2), a.min(2)
    bright = (mn > 190) | ((mx > 200) & (mx - mn > 90))        # white text or a coloured keyword
    dark = mx < 90
    d = np.zeros_like(dark)
    d[:, 1:] |= dark[:, :-1]
    d[:, :-1] |= dark[:, 1:]
    d[1:, :] |= dark[:-1, :]
    d[:-1, :] |= dark[1:, :]
    h, w = bright.shape
    h4, w4 = h // 4 * 4, w // 4 * 4
    grid = bright[:h4, :w4].reshape(h4 // 4, 4, w4 // 4, 4).any(axis=(1, 3))
    return grid, int((bright & d).sum())


def caption_track(frames, every=0.5, on_progress=None, is_cancelled=lambda: False):
    """OCR each distinct caption once; returns segments [{start, end, text, conf, frame, heightPct, agree, words, box}]."""
    from concurrent.futures import ThreadPoolExecutor
    todo, prev = [], None
    for n, (t, p) in enumerate(frames):
        if n % 200 == 0:
            if is_cancelled():
                from .media import Cancelled
                raise Cancelled()
            if on_progress:
                on_progress(0.3 * n / max(1, len(frames)))
        try:
            grid, textish = _text_mask_sig(p)
        except OSError:
            continue
        if textish <= 12:                                   # no caption-like text in the band
            prev = None
            continue
        if prev is not None and np.logical_xor(grid, prev).sum() <= 0.12 * max(grid.sum(), prev.sum()):
            todo[-1][2] = t                                 # same caption still on screen
            continue
        prev = grid
        todo.append([t, p, t, True])
    _spellchecker()
    reads = [None] * len(todo)

    def job(i):
        t, p, _, has = todo[i]
        if not has:
            return i, []
        try:
            return i, read_text(p, ("grey", "white", "dark"))
        except Exception:
            return i, []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for n, (i, lines) in enumerate(ex.map(job, range(len(todo)))):
            if is_cancelled():
                ex.shutdown(cancel_futures=True)
                from .media import Cancelled
                raise Cancelled()
            reads[i] = lines
            if on_progress and n % 20 == 0:
                on_progress(0.3 + 0.7 * n / max(1, len(todo)))
    segs = []
    for (t0, p, t1, _), lines in zip(todo, reads):
        if not lines:
            continue
        L = max(lines, key=lambda l: l["box"][2] * l["box"][3])          # the main caption line
        text = " ".join(l["text"] for l in sorted(lines, key=lambda l: l["box"][1]) if l["box"][3] >= 0.6 * L["box"][3])
        norm = re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()
        if not norm:
            continue
        with Image.open(p) as im:
            band_h = im.height
        hp = round(100 * L["box"][3] * (CAP_BOTTOM - CAP_TOP) / band_h, 2)
        end = t1 + every
        if segs and segs[-1]["norm"] == norm and t0 - segs[-1]["end"] <= every + 0.01:
            segs[-1]["end"] = end
            continue
        segs.append({"start": round(t0, 2), "end": round(end, 2), "text": text, "norm": norm, "conf": round(L["conf"]), "frame": p,
                     "heightPct": hp, "agree": L.get("agree", {}), "readings": [r for l in lines for r in l.get("readings", [])],
                     "words": [w for l in lines for w in l["words"]], "box": L["box"]})
    return segs


def captions_present(segs, duration):
    covered = sum(s["end"] - s["start"] for s in segs)
    return len(segs) >= 8 and covered >= 0.2 * max(duration, 1)


def captions_as_transcript(segs):
    """When speech recognition isn't available, the burned-in captions are the next best transcript."""
    out = []
    for s in segs:
        toks = s["text"].split()
        span = (s["end"] - s["start"]) / max(1, len(toks))
        out.append({"start": s["start"], "end": s["end"], "text": s["text"],
                    "words": [{"start": s["start"] + i * span, "end": s["start"] + (i + 0.9) * span, "word": w, "p": None} for i, w in enumerate(toks)]})
    return {"engine": "burned-in captions read by OCR (speech recognition unavailable)", "language": None, "segments": out, "fromCaptions": True}


_CONFUSABLE = [set("cgoqd"), set("il1t"), set("ec"), set("bh"), set("nmh"), set("uv"), set("rn"), set("fe"), set("pr")]


def _sim(a, b):
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio()


def analyse_captions(segs, words, transcript_is_captions=False):
    """Spelling of the captions, and captions that don't match what the narrator says."""
    spell = _spellchecker()
    f = []
    mism = []
    for s in segs:
        near = words_near(words, s["start"], s["end"], pad=2.0)
        L = {"words": s["words"], "agree": s["agree"], "text": s["text"], "readings": s.get("readings", [])}
        bad = spelling_issues(L, spell, near)
        if bad:
            f.append({**_spelling_finding(bad, L, s["start"], s["end"], s["frame"]), "type": "caption_spelling",
                      "title": "Caption spelling: " + ", ".join(f"“{x}” → “{y}”" for x, y in bad[:4])})
        if words and not transcript_is_captions:
            heard = set(n for n in near if n)
            for tok in re.findall(r"[A-Za-z']{3,}", s["text"]):
                low = tok.lower().replace("’", "'")
                key = low.replace("'", "")
                if low in heard or key in {h.replace("'", "") for h in heard} or low in STOP:
                    continue
                cands = [h for h in heard if h and len(h) >= 3]
                if not cands:
                    continue
                best = max(cands, key=lambda h: _sim(key, h.replace("'", "")))
                r = _sim(key, best.replace("'", ""))
                if best.endswith(key) or best.startswith(key):          # OCR dropped an edge letter
                    continue
                if r >= 0.6 or (r >= 0.5 and best[0] == key[0] and abs(len(best) - len(key)) <= 1):
                    # a single look-alike letter (C/G, O/D, I/L…) is more often an OCR misread than a caption typo
                    lookalike = len(key) == len(best) and sum(x != y for x, y in zip(key, best)) == 1 and \
                        any({x, y} <= grp for x, y in zip(key, best) if x != y for grp in _CONFUSABLE)
                    if lookalike and s["agree"].get(low, 1) < 2:
                        continue
                    mism.append((s, tok, best, "low" if lookalike else "medium"))
    for s, tok, best, conf in mism[:60]:
        f.append({"module": "text", "type": "caption_mismatch", "category": "production",
                  "title": f"Caption says “{tok}”, narration says “{best}”", "severity": "medium", "confidence": conf,
                  "start": s["start"], "end": s["end"], "evidence": {"frames": [s["frame"]], "text": s["text"]},
                  "explanation": f"The burned-in caption “{s['text']}” does not match the spoken word at this moment.",
                  "suggestion": f"Fix the caption to “{best}” (or re-record if the narration is the mistake)."})
    hs = [s["heightPct"] for s in segs if s.get("heightPct")]
    if hs and float(np.median(hs)) < 2.6:
        f.append({"module": "text", "type": "text_small", "category": "production", "title": "Captions may be too small on phones",
                  "severity": "low", "confidence": "medium", "start": segs[0]["start"], "end": segs[-1]["end"], "evidence": {"frames": [segs[0]["frame"]]},
                  "explanation": f"Caption text is about {float(np.median(hs)):.1f}% of the frame height.", "suggestion": "Use a larger caption size."})
    stats = {"captionSegments": len(segs), "captionSeconds": round(sum(s["end"] - s["start"] for s in segs), 1),
             "captionMismatches": len(mism), "medianCaptionHeightPct": round(float(np.median(hs)), 2) if hs else None}
    return f, stats
