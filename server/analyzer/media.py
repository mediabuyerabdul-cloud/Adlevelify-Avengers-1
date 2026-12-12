"""Media engine for the Video Analyzer: everything that needs only FFmpeg + numpy.

Two decode passes over the video (one for video, one for audio), then pure-Python analysis:
shots, repeated images, repeated animations/sequences, image display time, blur/quality drops,
black segments, loudness, silences (voiceover breaks), clipping, sudden volume jumps.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

DEPTH = {  # seconds between sampled frames, frame width, scene threshold
    "quick": {"every": 4.0, "width": 480, "scene": 0.32},
    "standard": {"every": 2.0, "width": 480, "scene": 0.30},
    "deep": {"every": 1.0, "width": 480, "scene": 0.27},
}


class Cancelled(Exception):
    pass


def ffmpeg_bin():
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if (not ff or not fp) and os.name == "nt":     # installed but this window was opened before PATH changed
        for d in (Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links", Path("C:/ffmpeg/bin"), Path("C:/Program Files/ffmpeg/bin")):
            if (d / "ffmpeg.exe").exists() and (d / "ffprobe.exe").exists():
                return str(d / "ffmpeg.exe"), str(d / "ffprobe.exe")
    return ff, fp


def fmt_ts(t):
    t = max(0, float(t or 0))
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return f"{h}:{m:02d}:{s:04.1f}" if h else f"{m}:{s:04.1f}"


# ---------------------------------------------------------------- running ffmpeg with progress + cancel
def run_ffmpeg(args, duration, on_progress=None, is_cancelled=lambda: False):
    """Runs ffmpeg, streams -progress to on_progress(fraction), returns stderr text."""
    ff, _ = ffmpeg_bin()
    cmd = [ff, "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", *args]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    import threading
    err_chunks = []
    t = threading.Thread(target=lambda: err_chunks.append(p.stderr.read()), daemon=True)
    t.start()
    for line in p.stdout:
        if is_cancelled():
            p.kill()
            raise Cancelled()
        if line.startswith("out_time_us=") and duration and on_progress:
            try:
                on_progress(min(1.0, int(line.split("=")[1]) / 1e6 / duration))
            except ValueError:
                pass
    p.wait()
    t.join(timeout=5)
    err = "".join(err_chunks)
    if p.returncode not in (0, None):
        tail = "\n".join(err.strip().splitlines()[-4:])
        raise RuntimeError(f"ffmpeg failed: {tail}")
    return err


def probe(path):
    _, fp = ffmpeg_bin()
    out = subprocess.run([fp, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError("Could not read the video file: " + out.stderr.strip()[-300:])
    j = json.loads(out.stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    if not v:
        raise RuntimeError("The file has no video stream")
    fps = v.get("avg_frame_rate", "0/1")
    try:
        n, d = fps.split("/"); fps = round(float(n) / float(d), 3) if float(d) else 0
    except Exception:
        fps = 0
    dur = float(j["format"].get("duration") or v.get("duration") or 0)
    fmt_name = j["format"].get("format_name", "")
    if v.get("codec_name") in ("ansi", "bintext", "xbin", "idf", "png", "mjpeg", "bmp", "gif", "webp") and dur < 2 or "tty" in fmt_name.split(",") \
            or fmt_name in ("image2", "png_pipe", "jpeg_pipe", "webp_pipe", "bmp_pipe") or v.get("codec_name") in ("ansi", "bintext", "xbin", "idf"):
        raise RuntimeError("That file isn't a video (it looks like text or a still image).")
    if dur < 1:
        raise RuntimeError("The video is shorter than one second or its length can't be read.")
    return {"duration": dur, "width": v.get("width"), "height": v.get("height"), "fps": fps, "vcodec": v.get("codec_name"),
            "bitrate": int(j["format"].get("bit_rate") or 0), "size": int(j["format"].get("size") or 0),
            "audio": {"codec": a.get("codec_name"), "channels": a.get("channels"), "rate": int(a.get("sample_rate") or 0)} if a else None}


# ---------------------------------------------------------------- pass 1: video
TINY_W, TINY_H, TINY_FPS = 64, 36, 5
CAP_TOP, CAP_BOTTOM = 0.55, 0.97        # caption band (burned-in subtitles) as a fraction of the picture height


def video_pass(path, work: Path, info, depth="standard", on_progress=None, is_cancelled=lambda: False):
    """One decode: ffmpeg scene cuts, black segments, a sampled frame every N seconds, and a tiny 5 fps
    stream used for content-based shot detection (catches dissolves, zoom transitions and cuts between
    similar-looking AI images that ffmpeg's scene score misses)."""
    cfg = DEPTH.get(depth, DEPTH["standard"])
    frames = work / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    for f in frames.glob("s_*.jpg"):
        f.unlink()
    tiny = work / "tiny.rgb"
    w = cfg["width"]
    # samples are picked with select (not fps) so each saved frame's real time is known exactly (showinfo@sm)
    capd = work / "cap"
    capd.mkdir(parents=True, exist_ok=True)
    for f in capd.glob("c_*.jpg"):
        f.unlink()
    # caption band (lower part of the full-resolution picture) every 0.5 s: JPEG for OCR + tiny raw copy to spot caption changes
    fc = (f"[0:v]split=2[full][rest];"
          f"[full]select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,0.5)',showinfo@cp,"
          f"crop=iw:ih*{CAP_BOTTOM - CAP_TOP:.2f}:0:ih*{CAP_TOP:.2f},scale='min(1280,iw)':-2[e1];"
          f"[rest]scale={w}:-2,split=4[a][b][c][d];"
          f"[a]select='gt(scene\\,{cfg['scene']})',showinfo@sc[sa];"
          f"[b]blackdetect=d=0.4:pix_th=0.10[sb];"
          f"[c]select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{cfg['every']})',showinfo@sm[sc];"
          f"[d]fps={TINY_FPS},scale={TINY_W}:{TINY_H}:flags=area,format=rgb24[sd]")
    args = ["-i", str(path), "-an", "-sn", "-filter_complex", fc,
            "-map", "[sa]", "-f", "null", "-",
            "-map", "[sb]", "-f", "null", "-",
            "-map", "[sc]", "-fps_mode", "passthrough", "-q:v", "4", str(frames / "s_%06d.jpg"),
            "-map", "[sd]", "-f", "rawvideo", str(tiny),
            "-map", "[e1]", "-fps_mode", "passthrough", "-q:v", "3", str(capd / "c_%06d.jpg")]
    try:
        err = run_ffmpeg(args, info["duration"], on_progress, is_cancelled)
    except RuntimeError as e:
        if "fps_mode" not in str(e):
            raise
        while "-fps_mode" in args:                                                          # FFmpeg older than 5.1
            i = args.index("-fps_mode")
            args[i:i + 2] = ["-vsync", "0"]
        err = run_ffmpeg(args, info["duration"], on_progress, is_cancelled)
    scene_cuts = sorted({round(float(m), 3) for m in re.findall(r"\[showinfo@sc[^\]]*\][^\n]*?pts_time:([\d.]+)", err)})
    samp_t = [float(m) for m in re.findall(r"\[showinfo@sm[^\]]*\][^\n]*?pts_time:([\d.]+)", err)]
    blacks = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]
    samples = sorted(frames.glob("s_*.jpg"))
    if len(samp_t) == len(samples):
        sample_times = samp_t
    else:                                   # should not happen; fall back to the nominal spacing
        sample_times = [i * cfg["every"] for i in range(len(samples))]
    content = content_cuts(tiny) if tiny.exists() else []
    cuts = merge_cuts(scene_cuts, content)
    cap_t = [float(m) for m in re.findall(r"\[showinfo@cp[^\]]*\][^\n]*?pts_time:([\d.]+)", err)]
    cap_files = sorted(capd.glob("c_*.jpg"))
    if len(cap_t) != len(cap_files):
        cap_t = [i * 0.5 for i in range(len(cap_files))]
    return {"capFrames": [[t_, str(f)] for t_, f in zip(cap_t, cap_files)],
            "cuts": cuts, "sceneCuts": scene_cuts, "contentCuts": content, "blacks": blacks, "samples": [str(p) for p in samples],
            "sampleTimes": sample_times, "every": cfg["every"]}


def _tiny_features(arr):
    """Ignore the bottom quarter (burned-in captions change every second or two)."""
    top = arr[:, : int(TINY_H * 0.75)].astype(np.float32)
    n = len(top)
    g = top.mean(3).reshape(n, 9, 3, 16, 4).mean((2, 4)).reshape(n, -1)
    gn = (g - g.mean(1, keepdims=True)) / (g.std(1, keepdims=True) + 2)
    col = top.reshape(n, 3, 9, 4, 16, 3).mean((2, 4)) / 255.0
    return gn, col


def content_cuts(tiny_path, threshold=0.13):
    """Shot boundaries from picture content: compares frames 0.8 s apart (so 0.5 s dissolves still register),
    rejects continuous motion (pans, zooms, handheld) by requiring each side of the change to be stable."""
    raw = np.fromfile(str(tiny_path), dtype=np.uint8)
    fs = TINY_W * TINY_H * 3
    n = len(raw) // fs
    if n < 8:
        return []
    gn, col = _tiny_features(raw[: n * fs].reshape(n, TINY_H, TINY_W, 3))

    def dist(i, j):
        return (1 - (gn[i] * gn[j]).mean(1)) / 2 + 2 * np.abs(col[i] - col[j]).mean((1, 2, 3))
    k = 2
    c = np.zeros(n)
    idx = np.arange(k, n - k)
    c[idx] = dist(idx - k, idx + k)
    step = np.zeros(n)
    step[1:] = dist(np.arange(n - 1), np.arange(1, n))
    # local baseline: how much the picture normally moves around here (30 s window)
    win = 150
    base = np.array([np.median(c[max(0, i - win // 2): i + win // 2 + 1]) for i in range(0, n, 10)])
    base = np.repeat(base, 10)[:n]
    def d1(i, j):
        i, j = min(max(i, 0), n - 1), min(max(j, 0), n - 1)
        return float(dist(np.array([i]), np.array([j]))[0]) if i != j else 0.0
    thr = np.maximum(threshold, 2.2 * base)
    hot = c >= thr
    runs = []
    i = k
    while i < n - k:
        if not hot[i]:
            i += 1
            continue
        s = i
        while i + 1 < n - k and hot[i + 1]:
            i += 1
        e = i
        i += 1
        # two transitions close together merge into one run: split at a clear dip between two peaks
        seg = c[s:e + 1]
        if len(seg) >= 6:
            pk = seg.max()
            dips = [x for x in range(2, len(seg) - 2) if seg[x] < 0.6 * pk and seg[x] <= seg[x - 1] and seg[x] <= seg[x + 1]
                    and seg[:x].max() >= thr[s] and seg[x + 1:].max() >= thr[s]]
            if dips:
                x = dips[0]
                runs += [(s, s + x - 1), (s + x + 1, e)]
                continue
        runs.append((s, e))
    cuts = []
    for r, (s, e) in enumerate(runs):
        if e - s > 20:                       # changing for > 4 s: camera motion / animation, not a cut
            continue
        pre, post = s - k, e + k
        lo = runs[r - 1][1] + k if r else 0              # don't measure stability across a neighbouring transition
        hi = runs[r + 1][0] - k if r + 1 < len(runs) else n - 1
        change = d1(pre, post)
        before = d1(max(lo, pre - 4), pre) if pre > lo else 0.0
        after = d1(post, min(hi, post + 4)) if hi > post else 0.0
        if change < thr[s] or change < 2 * max(before, after, 0.03):
            continue
        if e - s <= 4:                       # hard cut: the single biggest frame-to-frame jump
            j0, j1 = max(1, pre), min(n, post + 1)
            j = j0 + int(np.argmax(step[j0:j1]))
            cuts.append(round(j / TINY_FPS, 3))      # frame i shows ~(i+0.5)/fps, so a change between j-1 and j is at j/fps
        else:                                # dissolve / zoom transition: middle of the change
            cuts.append(round(((s + e) / 2 + 0.5) / TINY_FPS, 3))
    return cuts


def merge_cuts(scene, content, tol=0.6):
    """Hard cuts from FFmpeg are precise and can be very close together (rapid montages) — keep them all; add a
    content cut only where no scene cut is already within tol seconds."""
    out = list(scene)
    for x in content:
        if all(abs(x - y) > tol for y in scene):
            out.append(x)
    return sorted(set(out))


# ---------------------------------------------------------------- pass 2: audio
def audio_pass(path, work: Path, info, on_progress=None, is_cancelled=lambda: False):
    """Loudness series (EBU R128), silences, true peak; also writes 16 kHz mono WAV for speech recognition."""
    if not info.get("audio"):
        return None
    wav = work / "audio16k.wav"
    err = run_ffmpeg(["-i", str(path), "-vn", "-sn",
                      "-filter_complex", "[0:a]asplit=2[a][b];[a]ebur128=peak=true,silencedetect=n=-42dB:d=0.7[out1];"
                                         "[b]aresample=16000,pan=mono|c0=0.5*c0+0.5*c1[out2]" if (info["audio"].get("channels") or 1) > 1 else
                      "[0:a]asplit=2[a][b];[a]ebur128=peak=true,silencedetect=n=-42dB:d=0.7[out1];[b]aresample=16000[out2]",
                      "-map", "[out1]", "-f", "null", "-",
                      "-map", "[out2]", "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
                     info["duration"], on_progress, is_cancelled)
    series = []  # (t, momentary, short-term)
    for m in re.finditer(r"t:\s*([\d.]+)\s+TARGET:[^M]*M:\s*(-?[\d.inf]+)\s+S:\s*(-?[\d.inf]+)", err):
        try:
            series.append((float(m.group(1)), float(m.group(2)), float(m.group(3))))
        except ValueError:
            pass
    peaks = []
    for m in re.finditer(r"t:\s*([\d.]+).*?(?<![A-Z])TPK:\s*(-?[\d.inf]+)\s+(-?[\d.inf]+)", err):
        try:
            peaks.append((float(m.group(1)), max(float(m.group(2)), float(m.group(3)))))
        except ValueError:
            pass
    summ = err[err.rfind("Summary:"):] if "Summary:" in err else ""
    gi = re.search(r"I:\s*(-?[\d.]+) LUFS", summ)
    lra = re.search(r"LRA:\s*([\d.]+) LU", summ)
    tp = re.search(r"Peak:\s*(-?[\d.]+) dBFS", summ)
    silences = []
    for s, e in zip(re.findall(r"silence_start: (-?[\d.]+)", err), re.findall(r"silence_end: (-?[\d.]+)", err)):
        silences.append((max(0.0, float(s)), float(e)))
    return {"wav": str(wav) if wav.exists() else None, "series": series, "peaks": peaks,
            "integrated": float(gi.group(1)) if gi else None, "lra": float(lra.group(1)) if lra else None,
            "truePeak": float(tp.group(1)) if tp else None, "silences": silences}


# ---------------------------------------------------------------- hashing & per-frame metrics
def _gray(path, size=None):
    im = Image.open(path).convert("L")
    if size:
        im = im.resize(size, Image.LANCZOS)
    return np.asarray(im, dtype=np.float32)


def dhash(path, n=8):
    a = _gray(path, (n + 1, n))
    bits = (a[:, 1:] > a[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def phash(path):
    a = _gray(path, (32, 32))
    # 2-D DCT via matrix multiplication (no scipy needed)
    N = 32
    k = np.arange(N)
    c = np.cos(np.pi * (2 * k[None, :] + 1) * k[:, None] / (2 * N))
    d = c @ a @ c.T
    low = d[:8, :8].flatten()[1:]
    med = np.median(low)
    bits = np.concatenate([[False], low > med])
    return int("".join("1" if b else "0" for b in bits), 2)


CAPTION_BAND = 0.78     # hashes for repeat detection ignore the bottom 22 % (burned-in captions differ every time)


def _phash_arr(a):
    N = 32
    k = np.arange(N)
    c = np.cos(np.pi * (2 * k[None, :] + 1) * k[:, None] / (2 * N))
    d = c @ a @ c.T
    low = d[:8, :8].flatten()[1:]
    bits = np.concatenate([[False], low > np.median(low)])
    return int("".join("1" if b else "0" for b in bits), 2)


def image_signature(path):
    """Caption-free perceptual hashes at 3 zoom levels (Ken Burns re-uses an image at a different zoom/crop)
    plus a coarse colour grid."""
    with Image.open(path) as im:
        im = im.convert("RGB")
        w, h = im.size
        im = im.crop((0, 0, w, int(h * CAPTION_BAND)))
        h = im.height
        hashes = []
        for f in (1.0, 0.88, 0.76):
            cw, ch = int(w * f), int(h * f)
            c = im.crop(((w - cw) // 2, (h - ch) // 2, (w - cw) // 2 + cw, (h - ch) // 2 + ch))
            hashes.append(_phash_arr(np.asarray(c.convert("L").resize((32, 32), Image.LANCZOS), dtype=np.float32)))
        col = np.asarray(im.resize((4, 4), Image.BOX), dtype=np.float32) / 255.0
    return hashes, col


def zoom_hamming(sigs):
    """n×n distance: smallest Hamming distance between any zoom variant of a and the full view of b (and vice versa)."""
    base = [s[0][0] for s in sigs]
    best = None
    for v in range(3):
        m = cross_hamming([s[0][v] for s in sigs], base)
        best = m if best is None else np.minimum(best, m)
    return np.minimum(best, best.T)


def frame_metrics(path):
    a = _gray(path)
    lap = (-4 * a[1:-1, 1:-1] + a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:])
    return {"sharp": float(lap.var()), "mean": float(a.mean()), "std": float(a.std())}


def popcount64(x):
    x = x - ((x >> 1) & 0x5555555555555555)
    x = (x & 0x3333333333333333) + ((x >> 2) & 0x3333333333333333)
    x = (x + (x >> 4)) & 0x0F0F0F0F0F0F0F0F
    return (x * 0x0101010101010101 & 0xFFFFFFFFFFFFFFFF) >> 56


def _popcnt(x):
    x = x - ((x >> np.uint64(1)) & np.uint64(0x5555555555555555))
    x = (x & np.uint64(0x3333333333333333)) + ((x >> np.uint64(2)) & np.uint64(0x3333333333333333))
    x = (x + (x >> np.uint64(4))) & np.uint64(0x0F0F0F0F0F0F0F0F)
    return ((x * np.uint64(0x0101010101010101)) >> np.uint64(56)).astype(np.uint8)


def cross_hamming(a, b, chunk=512):
    """Hamming distances between every hash in a and every hash in b (uint8 matrix), memory-safe for long videos."""
    A = np.array(a, dtype=np.uint64)
    B = np.array(b, dtype=np.uint64)
    out = np.empty((len(A), len(B)), dtype=np.uint8)
    for i in range(0, len(A), chunk):
        out[i:i + chunk] = _popcnt(A[i:i + chunk, None] ^ B[None, :])
    return out


def hamming_matrix(hashes):
    return cross_hamming(hashes, hashes)


# ---------------------------------------------------------------- analysis
def build_shots(cuts, duration, min_len=0.25):
    edges = [0.0] + [c for c in cuts if 0 < c < duration] + [duration]
    shots = []
    for a, b in zip(edges, edges[1:]):
        if b - a >= min_len or not shots:
            shots.append({"start": a, "end": b})
        else:
            shots[-1]["end"] = b
    for i, s in enumerate(shots):
        s["i"] = i
        s["dur"] = round(s["end"] - s["start"], 3)
    return shots


def analyse_visuals(vp, info, keyframes=None):
    """Returns shots + findings for repeated images, repeated sequences, image duration, quality drops, black segments.
    keyframes: optional one full-quality frame per shot (same order as build_shots) — guarantees every short shot is compared."""
    dur = info["duration"]
    shots = build_shots(vp["cuts"], dur)
    samples, times = list(vp["samples"]), list(vp["sampleTimes"])
    n0 = len(samples)
    if keyframes and len(keyframes) == len(shots):
        for s, kf in zip(shots, keyframes):
            samples.append(kf)
            times.append(None)
    if not samples:
        return {"shots": shots, "findings": [], "stats": {}, "coverage": {"visual": 0}}
    metrics, ph, sigs = [], [], []
    for p in samples:
        try:
            metrics.append(frame_metrics(p)); ph.append(phash(p)); sigs.append(image_signature(p))
        except Exception:
            metrics.append({"sharp": 0, "mean": 0, "std": 0}); ph.append(0); sigs.append(([0, 0, 0], np.zeros((4, 4, 3))))
    # assign samples to shots
    # a sample belongs to a shot only if it is clearly inside it (frame timing near a cut is ambiguous)
    si = 0
    shot_samples = [[] for _ in shots]
    for k, t in enumerate(times[:n0]):
        while si < len(shots) - 1 and t >= shots[si]["end"]:
            si += 1
        s0 = shots[si]
        margin = min(0.3, s0["dur"] / 4)
        if s0["start"] + margin <= t <= s0["end"] - margin:
            shot_samples[si].append(k)
    for n, (s, ks) in enumerate(zip(shots, shot_samples)):
        if len(samples) > n0:
            ks.append(n0 + n)                               # this shot's own key frame
        elif not ks:   # no key frames given and shot shorter than the sampling step: nearest sample
            mid = (s["start"] + s["end"]) / 2
            ks.append(min(range(n0), key=lambda k: abs(times[k] - mid)))
        s["samples"] = ks
        s["frame"] = samples[ks[len(ks) // 2]] if ks[0] < n0 or len(ks) == 1 else samples[ks[0]]
        flat = all(metrics[k]["std"] < 6 for k in ks)
        s["blank"] = flat                                   # black / solid colour cards are not "images"
        s["static"] = len(ks) >= 2 and max(bin(ph[ks[0]] ^ ph[k]).count("1") for k in ks) <= 6

    findings = []
    # ---- repeated images: any sample of shot A ≈ any sample of shot B (non-adjacent, non-blank)
    M = hamming_matrix(ph)
    Z = zoom_hamming(sigs)             # caption-free, zoom tolerant — used for "same picture" decisions
    # shot × shot: smallest distance between any of their samples (vectorised with reduceat)
    idx = [k for s in shots for k in s["samples"]]
    offs = np.cumsum([0] + [len(s["samples"]) for s in shots[:-1]])
    S = np.minimum.reduceat(np.minimum.reduceat(Z[np.ix_(idx, idx)], offs, axis=0), offs, axis=1)
    shot_col = [np.mean([sigs[k][1] for k in s["samples"]], axis=0) for s in shots]

    def same_pic(a, b):
        return S[a, b] <= 6 and float(np.abs(shot_col[a] - shot_col[b]).mean()) <= 0.05
    parent = list(range(len(shots)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for a in range(len(shots)):
        if shots[a]["blank"]:
            continue
        for b in range(a + 2, len(shots)):
            if shots[b]["blank"]:
                continue
            if same_pic(a, b):
                parent[find(b)] = find(a)
    groups = {}
    for i in range(len(shots)):
        groups.setdefault(find(i), []).append(i)
    rep_groups = [g for g in groups.values() if len(g) >= 2]
    rep_groups.sort(key=lambda g: -len(g))
    repeated_time = 0.0
    for gi_, g in enumerate(rep_groups, 1):
        occ = [{"start": shots[i]["start"], "end": shots[i]["end"], "frame": shots[i]["frame"]} for i in g]
        repeated_time += sum(o["end"] - o["start"] for o in occ[1:])
        findings.append({
            "module": "visuals", "type": "repeated_image", "category": "production",
            "title": f"Image reused {len(g)} times", "severity": "medium" if len(g) >= 3 else "low", "confidence": "high",
            "start": occ[0]["start"], "end": occ[-1]["end"], "count": len(g), "occurrences": occ,
            "evidence": {"frames": [o["frame"] for o in occ[:6]]},
            "explanation": "The same picture (or a near-identical crop) appears at: " + ", ".join(fmt_ts(o["start"]) for o in occ) + ".",
            "suggestion": "Replace the later occurrences with new visuals that match what the narration says at that moment, unless the repeat is a deliberate callback.",
        })
    # ---- repeated sequences / animations: shot i≈j and i+1≈j+1 (2+ shots in a row repeat)
    def same(a, b):
        if shots[a]["blank"] or shots[b]["blank"]:
            return False
        return same_pic(a, b)
    seen_seq = set()
    groups_seq = []          # [{"L": n, "starts": [shot index, ...]}] — one entry per distinct repeated sequence
    start_of = {}            # shot index → group
    for i in range(len(shots) - 1):
        for j in range(i + 2, len(shots) - 1):
            if (i, j) in seen_seq or not same(i, j) or not same(i + 1, j + 1):
                continue
            L = 2
            while i + L < j and j + L < len(shots) and same(i + L, j + L):
                L += 1
            for k in range(L):
                seen_seq.add((i + k, j + k))
            g = start_of.get(i) or start_of.get(j)
            if g is None:
                g = {"L": L, "starts": [i]}
                groups_seq.append(g)
                start_of[i] = g
            g["L"] = min(g["L"], L)
            for x in (i, j):
                if x not in g["starts"]:
                    g["starts"].append(x)
                    start_of[x] = g
    for g in groups_seq:
        L, st_ = g["L"], sorted(g["starts"])
        occ = [{"start": shots[s]["start"], "end": shots[min(len(shots) - 1, s + L - 1)]["end"]} for s in st_]
        n = len(occ)
        findings.append({
            "module": "visuals", "type": "repeated_sequence", "category": "production",
            "title": f"Sequence of {L} shots repeated" + (f" ({n} times)" if n > 2 else ""), "severity": "medium" if n < 4 else "high", "confidence": "high",
            "start": occ[1]["start"], "end": occ[-1]["end"], "count": n, "occurrences": occ,
            "evidence": {"frames": [shots[s]["frame"] for s in st_[:6]]},
            "explanation": f"The run of shots at {fmt_ts(occ[0]['start'])}–{fmt_ts(occ[0]['end'])} plays again at " + ", ".join(f"{fmt_ts(o['start'])}–{fmt_ts(o['end'])}" for o in occ[1:12]) + (f" and {n - 12} more" if n > 12 else "") + ".",
            "suggestion": "Re-cut the repeats with different footage or animation so each section adds something new.",
        })
    seq_ranges = [(o["start"], o["end"]) for f_ in findings if f_["type"] == "repeated_sequence" for o in f_["occurrences"]]
    if seq_ranges:
        def inside(o):
            return any(a - 0.05 <= o["start"] and o["end"] <= b + 0.05 for a, b in seq_ranges)
        findings = [f_ for f_ in findings if not (f_["type"] == "repeated_image" and all(inside(o) for o in f_["occurrences"]))]
    # ---- repeated animation inside long shots: same motion path (≥3 samples) in two shots
    for a in range(len(shots)):
        ka = [k for k in shots[a]["samples"] if k < n0]
        if len(ka) < 3 or shots[a]["static"] or shots[a]["blank"]:
            continue
        for b in range(a + 1, len(shots)):
            kb = [k for k in shots[b]["samples"] if k < n0]
            if len(kb) < 3 or shots[b]["static"] or shots[b]["blank"] or (a, b) in seen_seq:
                continue
            n = min(len(ka), len(kb))
            if all(M[ka[x], kb[x]] <= 8 for x in range(n)):
                findings.append({
                    "module": "visuals", "type": "repeated_animation", "category": "production",
                    "title": "Same animation/movement reused", "severity": "medium", "confidence": "medium",
                    "start": shots[b]["start"], "end": shots[b]["end"],
                    "occurrences": [{"start": shots[a]["start"], "end": shots[a]["end"]}, {"start": shots[b]["start"], "end": shots[b]["end"]}],
                    "evidence": {"frames": [shots[a]["frame"], shots[b]["frame"]]},
                    "explanation": f"The movement in {fmt_ts(shots[a]['start'])} repeats frame-for-frame at {fmt_ts(shots[b]['start'])}.",
                    "suggestion": "Vary the animation (different motion, timing or asset).",
                })
    # ---- image display time
    real = [s for s in shots if not s["blank"]]
    durs = np.array([s["dur"] for s in real]) if real else np.array([0.0])
    avg, med = float(durs.mean()), float(np.median(durs))
    long_lim = max(8.0, 3 * med)
    for s in real:
        if s["static"] and s["dur"] >= long_lim:
            findings.append({
                "module": "visuals", "type": "long_static", "category": "production",
                "title": f"Image held for {s['dur']:.1f} s", "severity": "low" if s["dur"] < 2 * long_lim else "medium", "confidence": "high",
                "start": s["start"], "end": s["end"], "evidence": {"frames": [s["frame"]]},
                "explanation": f"A still image stays on screen {s['dur']:.1f} s (this video's typical shot is {med:.1f} s).",
                "suggestion": "Add movement (pan/zoom), a cutaway, or split it into supporting visuals.",
            })
    run = []
    for s in real + [None]:
        if s is not None and s["dur"] < 0.6:
            run.append(s)
            continue
        if len(run) >= 4:
            findings.append({
                "module": "visuals", "type": "rapid_cuts", "category": "production",
                "title": f"{len(run)} very fast cuts in a row", "severity": "low", "confidence": "high",
                "start": run[0]["start"], "end": run[-1]["end"], "evidence": {"frames": [r["frame"] for r in run[:4]]},
                "explanation": f"{len(run)} images in {run[-1]['end'] - run[0]['start']:.1f} s — viewers may not be able to read them.",
                "suggestion": "Check this is intentional; otherwise give each image at least ~1 s.",
            })
        run = []
    # ---- quality drops: sustained blur relative to the video's own sharpness
    sharp = np.array([m["sharp"] for m in metrics[:n0]])
    nonflat = np.array([m["std"] >= 6 for m in metrics[:n0]])
    base = float(np.median(sharp[nonflat])) if nonflat.any() else 0
    blurry = [k for k in range(n0) if nonflat[k] and base and sharp[k] < 0.25 * base]
    grp = []
    for k in blurry + [None]:
        if k is not None and (not grp or k == grp[-1] + 1):
            grp.append(k); continue
        if len(grp) >= 2:
            findings.append({
                "module": "visuals", "type": "quality_drop", "category": "production",
                "title": "Blurry / low-detail section", "severity": "medium", "confidence": "medium",
                "start": times[grp[0]], "end": times[grp[-1]] + vp["every"], "evidence": {"frames": [samples[grp[0]], samples[grp[-1]]]},
                "explanation": f"Detail drops to {sharp[grp[0]] / base:.0%} of this video's normal sharpness.",
                "suggestion": "Use a higher-resolution source or avoid zooming past the image's native size.",
            })
        grp = [k] if k is not None else []
    if info.get("height") and info["height"] < 1080:
        findings.append({"module": "visuals", "type": "low_resolution", "category": "production", "title": f"Export resolution {info['width']}×{info['height']}",
                         "severity": "low", "confidence": "high", "start": 0, "end": dur,
                         "explanation": "The file is below 1080p.", "suggestion": "Export at 1080p or higher if your sources allow it."})
    # ---- black segments in the middle
    for a, b in vp["blacks"]:
        if a > 1.0 and b < dur - 1.0 and b - a >= 0.8:
            findings.append({"module": "visuals", "type": "black_gap", "category": "production", "title": f"Black screen for {b - a:.1f} s",
                             "severity": "medium" if b - a >= 2 else "low", "confidence": "high", "start": a, "end": b,
                             "explanation": "The picture goes black mid-video.", "suggestion": "Check for a missing clip or a gap on the timeline."})
    stats = {"shots": len(shots), "avgImageSeconds": round(avg, 2), "medianImageSeconds": round(med, 2),
             "cutsPerMinute": round(len(shots) / max(dur / 60, 1e-6), 1), "repeatedImageGroups": len(rep_groups),
             "repeatedSeconds": round(repeated_time, 1), "repeatedShare": round(repeated_time / dur, 3) if dur else 0,
             "sampleEvery": vp["every"], "samples": n0, "baselineSharpness": round(base, 1)}
    # per-minute cut density for pacing charts
    per_min = [0] * (int(dur // 60) + 1)
    for s in shots:
        per_min[min(len(per_min) - 1, int(s["start"] // 60))] += 1
    stats["cutsByMinute"] = per_min
    for s in shots:
        s.pop("samples", None)
    return {"shots": shots, "findings": findings, "stats": stats, "coverage": {"visual": 1.0}}


def analyse_audio(ap, info, speech_words=None):
    """Loudness consistency, clipping, sudden jumps, long silences (voiceover breaks), background vs voice."""
    if ap is None:
        return {"findings": [], "stats": {}, "coverage": {"audio": 0}, "notAssessed": "The video has no audio track."}
    dur = info["duration"]
    f = []
    series = [(t, m, s) for t, m, s in ap["series"] if s > -70]
    st = np.array([s for _, _, s in series]) if series else np.array([])
    integrated = ap["integrated"]
    if integrated is not None:
        if integrated < -20:
            f.append({"module": "audio", "type": "too_quiet", "category": "production", "title": f"Overall loudness {integrated:.1f} LUFS (quiet)",
                      "severity": "low", "confidence": "high", "start": 0, "end": dur,
                      "explanation": "The mix is much quieter than typical online video (around -14 LUFS).",
                      "suggestion": "Normalise the master to roughly -14 LUFS integrated with a -1 dBTP ceiling."})
        elif integrated > -9:
            f.append({"module": "audio", "type": "too_loud", "category": "production", "title": f"Overall loudness {integrated:.1f} LUFS (very loud)",
                      "severity": "low", "confidence": "high", "start": 0, "end": dur,
                      "explanation": "The mix is very loud and is likely heavily limited.", "suggestion": "Reduce limiting; aim for about -14 LUFS."})
    if ap["truePeak"] is not None and ap["truePeak"] > -0.3:
        hot = [t for t, p in ap["peaks"] if p > -0.3][:12]
        f.append({"module": "audio", "type": "clipping", "category": "production", "title": f"Audio peaks hit {ap['truePeak']:.1f} dBFS (possible clipping)",
                  "severity": "medium", "confidence": "medium", "start": hot[0] if hot else 0, "end": hot[-1] if hot else dur,
                  "times": hot, "explanation": "Peaks at or above full scale can distort." + (f" First at {fmt_ts(hot[0])}." if hot else ""),
                  "suggestion": "Add a true-peak limiter at -1 dBTP and re-export."})
    # loud spikes: sound well above the narration's normal level (music/SFX entering too hot, a clip at the wrong gain)
    jumps = []
    ts_ = np.array([t for t, _, _ in ap["series"]]) if ap["series"] else np.array([])
    mo_ = np.array([mm for _, mm, _ in ap["series"]]) if ap["series"] else np.array([])
    ref = None
    if len(mo_):
        if speech_words:
            vals = [mo_[np.searchsorted(ts_, w["start"]):np.searchsorted(ts_, w["end"])] for w in speech_words]
            vals = np.concatenate([v for v in vals if len(v)]) if any(len(v) for v in vals) else np.array([])
            vals = vals[vals > -60]
            ref = float(np.median(vals)) if len(vals) > 10 else None
        if ref is None:
            snd = mo_[mo_ > -50]
            ref = float(np.percentile(snd, 75)) if len(snd) > 10 else None
    if ref is not None:
        hot = mo_ > ref + 6
        k = 0
        while k < len(hot):
            if hot[k]:
                e = k
                while e + 1 < len(hot) and hot[e + 1]:
                    e += 1
                if ts_[e] - ts_[k] >= 1.0:
                    jumps.append((float(ts_[k]), float(np.max(mo_[k:e + 1]) - ref), float(ts_[e])))
                k = e + 1
            else:
                k += 1
    for t, d, t_end in jumps[:25]:
        f.append({"module": "audio", "type": "volume_jump", "category": "production", "title": f"Sudden loud section (+{d:.0f} LU over the narration)",
                  "severity": "medium" if d >= 10 else "low", "confidence": "medium", "start": t, "end": t_end,
                  "explanation": f"From {fmt_ts(t)} to {fmt_ts(t_end)} the sound is {d:.0f} LU louder than the narration's normal level (music/SFX too hot, or a clip at the wrong gain).",
                  "suggestion": "Bring this section down to sit under or level with the voice, or fade it in."})
    # inconsistent sections (30 s windows far from the overall median)
    if len(st) > 50:
        med = float(np.median(st))
        win = {}
        for t, _, s in series:
            win.setdefault(int(t // 30), []).append(s)
        for w, vals in sorted(win.items()):
            mv = float(np.median(vals))
            if len(vals) > 50 and abs(mv - med) >= 6:
                f.append({"module": "audio", "type": "level_section", "category": "production", "title": f"Section {'louder' if mv > med else 'quieter'} than the rest by {abs(mv - med):.0f} LU",
                          "severity": "low", "confidence": "medium", "start": w * 30, "end": min(dur, w * 30 + 30),
                          "explanation": "This half-minute sits at a noticeably different level from the rest of the video.",
                          "suggestion": "Match its level to the rest of the narration."})
    # silences inside the video = possible voiceover breaks (only if they're not at the very start/end)
    for a, b in ap["silences"]:
        if a > 2 and b < dur - 2 and b - a >= 1.5:
            f.append({"module": "audio", "type": "silence", "category": "production", "title": f"Silence for {b - a:.1f} s",
                      "severity": "medium" if b - a >= 3 else "low", "confidence": "high", "start": a, "end": b,
                      "explanation": "No narration, music or sound here.", "suggestion": "Check for a missing line or a gap in the audio track."})
    # background vs voice: loudness in short pauses *between* words vs loudness during words
    bg = None
    if speech_words and series:
        ts = np.array([t for t, _, _ in ap["series"]])
        mom = np.array([m for _, m, _ in ap["series"]])
        def lvl(a, b):
            i0, i1 = np.searchsorted(ts, a), np.searchsorted(ts, b)
            return float(np.median(mom[i0:i1])) if i1 > i0 else None
        gaps, speech = [], []
        for w0, w1 in zip(speech_words, speech_words[1:]):
            g = w1["start"] - w0["end"]
            if 0.45 <= g <= 1.5:
                v = lvl(w0["end"] + 0.1, w1["start"] - 0.05)
                if v is not None and v > -70:
                    gaps.append((w0["end"], v))
            v2 = lvl(w0["start"], w0["end"])
            if v2 is not None and v2 > -70:
                speech.append(v2)
        if gaps and speech:
            sp = float(np.median(speech))
            close = [(t, v) for t, v in gaps if sp - v < 8]
            bg = {"speechLevel": round(sp, 1), "pauseLevelMedian": round(float(np.median([v for _, v in gaps])), 1), "loudPauses": len(close), "pauses": len(gaps)}
            if len(close) >= 3 and len(close) / len(gaps) >= 0.3:
                f.append({"module": "audio", "type": "background_loud", "category": "production",
                          "title": "Background audio close to narration level", "severity": "medium", "confidence": "medium",
                          "start": close[0][0], "end": close[-1][0], "times": [t for t, _ in close[:15]],
                          "explanation": f"In {len(close)} of {len(gaps)} pauses between words the background stays within 8 dB of the voice, so it may compete with the narration.",
                          "suggestion": "Duck music/background 12–18 dB under the voice, or lower it in these sections."})
    stats = {"integratedLUFS": integrated, "loudnessRange": ap["lra"], "truePeak": ap["truePeak"], "silences": len(ap["silences"]),
             "loudSections": len(jumps), "narrationLevel": round(ref, 1) if ref is not None else None, "background": bg}
    return {"findings": f, "stats": stats, "coverage": {"audio": 1.0}}


def grab_frame(path, t, out: Path, width=1280):
    """Full-quality single frame (fast seek) for OCR / AI checks / report evidence."""
    ff, _ = ffmpeg_bin()
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0, t):.3f}", "-i", str(path), "-frames:v", "1",
                    "-vf", f"scale={width}:-2", "-q:v", "3", "-y", str(out)], timeout=60)
    return out if out.exists() else None
