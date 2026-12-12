"""Stock & reused footage: compare the video's frames with
  • your source/asset folder (licensed stock, your own photos/clips)  → "confirmed match to your source"
  • reference media (competitor videos you downloaded)                → "suspected reuse of someone else's video"
  • your own previous uploads folder                                  → "re-used from your earlier upload"
Matching uses perceptual hashes on the full frame plus centre crops and mirror, so light crops,
re-encodes, colour tweaks and flips still match."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .media import Cancelled, cross_hamming, ffmpeg_bin, fmt_ts

IMG = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
VID = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".wmv", ".flv"}


def _hash_variants(im):
    """phash of full image, 85% centre crop, 70% centre crop and mirror."""
    out = []
    w, h = im.size
    for frac in (1.0, 0.85, 0.7):
        cw, ch = int(w * frac), int(h * frac)
        c = im.crop(((w - cw) // 2, (h - ch) // 2, (w - cw) // 2 + cw, (h - ch) // 2 + ch))
        out.append(_ph(c))
    out.append(_ph(ImageOps.mirror(im)))
    return out


def _ph(im):
    tmp = im.convert("L").resize((32, 32), Image.LANCZOS)
    a = np.asarray(tmp, dtype=np.float32)
    N = 32
    k = np.arange(N)
    c = np.cos(np.pi * (2 * k[None, :] + 1) * k[:, None] / (2 * N))
    d = c @ a @ c.T
    low = d[:8, :8].flatten()[1:]
    bits = np.concatenate([[False], low > np.median(low)])
    return int("".join("1" if b else "0" for b in bits), 2)


def scan_folder(folder, cache_dir: Path, every=2.0, max_files=4000, is_cancelled=lambda: False, on_progress=None):
    """Hash every image / sampled video frame in a folder (recursive). Returns [{file, t, hashes}]."""
    folder = Path(folder)
    if not folder.exists():
        raise FileNotFoundError(f"Folder not found: {folder}")
    files = [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in IMG | VID][:max_files]
    entries = []
    ff, _ = ffmpeg_bin()
    cache_dir.mkdir(parents=True, exist_ok=True)
    for n, p in enumerate(files):
        if is_cancelled():
            raise Cancelled()
        if on_progress:
            on_progress(n / max(1, len(files)))
        try:
            if p.suffix.lower() in IMG:
                with Image.open(p) as im:
                    entries.append({"file": str(p), "t": None, "hashes": _hash_variants(im.convert("RGB"))})
            else:
                out = cache_dir / (str(abs(hash(str(p)))) + "_%05d.jpg")
                for old in cache_dir.glob(str(abs(hash(str(p)))) + "_*.jpg"):
                    old.unlink()
                subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(p), "-an", "-vf", f"fps=1/{every},scale=320:-2",
                                "-q:v", "5", "-y", str(out)], timeout=3600)
                for k, fr in enumerate(sorted(cache_dir.glob(str(abs(hash(str(p)))) + "_*.jpg"))):
                    with Image.open(fr) as im:
                        entries.append({"file": str(p), "t": k * every, "hashes": _hash_variants(im.convert("RGB"))})
                    fr.unlink()
        except (OSError, subprocess.SubprocessError):
            continue
    return {"files": len(files), "entries": entries}


def match(samples, sample_times, shots, scans, words=None):
    """scans: {"assets": scan, "reference": scan, "own": scan} (any may be missing).
    Returns findings + per-source summary + commentary share over matched footage."""
    findings, summary = [], {}
    if not samples:
        return {"findings": [], "summary": {}, "coverage": {"sources": 0}}
    def frame_hashes(p):
        with Image.open(p) as im:
            im = im.convert("RGB")
            w, h = im.size
            return [_ph(im), _ph(im.crop((int(w * .06), int(h * .06), int(w * .94), int(h * .94))))]
    fh = [frame_hashes(p) for p in samples]
    vh = [h for pair in fh for h in pair]          # 2 hashes per sample (full + slight crop)
    kinds = {
        "assets": ("source_match", "Matches your supplied source", "production", "low", "high"),
        "reference": ("reference_match", "Looks like footage from a reference video", "reused", "high", "medium"),
        "own": ("own_reuse", "Re-used from one of your earlier uploads", "reused", "medium", "medium"),
    }
    for kind, scan in scans.items():
        if not scan or not scan.get("entries"):
            continue
        typ, title, cat, sev, conf = kinds[kind]
        ref = [(e, h) for e in scan["entries"] for h in e["hashes"]]
        M = cross_hamming(vh, [h for _, h in ref])
        M = np.minimum(M[0::2], M[1::2])          # best of the two frame variants
        best = M.min(axis=1)
        arg = M.argmin(axis=1)
        hits = [(k, ref[int(arg[k])][0], int(best[k])) for k in range(len(samples)) if best[k] <= 8]
        # group consecutive hits to the same file into one finding
        groups = []
        for k, e, d in hits:
            if groups and groups[-1]["file"] == e["file"] and k - groups[-1]["k1"] <= 2:
                groups[-1]["k1"] = k
                groups[-1]["dist"] = min(groups[-1]["dist"], d)
                groups[-1]["srcT"].append(e["t"])
            else:
                groups.append({"file": e["file"], "k0": k, "k1": k, "dist": d, "srcT": [e["t"]]})
        secs = 0.0
        every = (sample_times[1] - sample_times[0]) if len(sample_times) > 1 else 1
        for g in groups:
            a, b = sample_times[g["k0"]], sample_times[g["k1"]] + every
            # snap to shot edges when the matched span covers most of a shot
            for s in shots:
                if s["start"] <= a < s["end"]:
                    # a sample right at the end of a shot belongs to the next one (frame timing at cuts is fuzzy)
                    a = s["end"] if s["end"] - a <= min(every / 2, 0.5) else s["start"]
                    break
                if s["start"] < b <= s["end"] + every and b - s["start"] > 0.5 * s["dur"]:
                    b = min(b, s["end"])
            secs += b - a
            narr = None
            if words is not None:
                said = sum(min(w["end"], b) - max(w["start"], a) for w in words if w["end"] > a and w["start"] < b)
                narr = round(max(0, said) / max(b - a, 1e-6), 2)
            src_t = [t for t in g["srcT"] if t is not None]
            where = f" at {fmt_ts(src_t[0])}" if src_t else ""
            exp = f"{fmt_ts(a)}–{fmt_ts(b)} visually matches {Path(g['file']).name}{where} (difference score {g['dist']}/64)."
            if kind == "assets":
                exp += " Confirmed against your own source folder — keep its licence or proof of ownership."
                sug = "No change needed if licensed; make sure the narration adds your own explanation over it."
            elif kind == "reference":
                exp += " This is a visual match, not proof — the same stock clip could be licensed by both channels."
                sug = "Confirm you have rights to this footage; replace it or transform it with substantial commentary/analysis if it is someone else's."
            else:
                sug = "Avoid repeating the same footage across uploads unless the new video adds clear new value around it."
            if narr is not None:
                exp += f" Narration covers {narr:.0%} of this span."
            findings.append({"module": "sources", "type": typ, "category": cat, "title": title + f": {Path(g['file']).name}",
                             "severity": sev if kind != "reference" or (narr is not None and narr < 0.3) else "medium",
                             "confidence": conf if g["dist"] > 4 else "high", "start": a, "end": b,
                             "evidence": {"frames": [samples[g["k0"]]], "source": g["file"], "sourceTime": src_t[0] if src_t else None},
                             "narrationShare": narr, "explanation": exp, "suggestion": sug})
        summary[kind] = {"files": scan["files"], "matchedSeconds": round(secs, 1), "matches": len(groups)}
    return {"findings": findings, "summary": summary, "coverage": {"sources": 1.0 if summary or scans else 0}}
