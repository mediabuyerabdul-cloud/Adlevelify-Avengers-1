"""Measurements of one thumbnail image — used for your options and for every competitor thumbnail, so they are
compared with the same ruler.

All local and free: Pillow + NumPy for picture measures, OpenCV's bundled face detector (comes with RapidOCR),
RapidOCR for the text. Nothing here is a guess about CTR; these are physical properties of the image."""
from __future__ import annotations

import colorsys
import re

import numpy as np
from PIL import Image, ImageFilter

from . import media, textfix, textocr

BADGE = (0.86, 0.86, 0.985, 0.97)   # bottom-right box covered by YouTube's video-length badge (x0, y0, x1, y1 as fractions)
SMALL = (168, 94)           # suggested-videos / search size on phones
FEED = (360, 202)           # phone home feed (full width)


def _open(path):
    im = Image.open(path)
    im = im.convert("RGB")
    return crop_bars(im)


def crop_bars(im):
    """YouTube's hq/sd thumbnails are 4:3 with black bars around a 16:9 picture — measure only the picture."""
    a = np.asarray(im.convert("L"), dtype=np.float32)
    h = a.shape[0]
    rows = a.mean(axis=1)
    top = 0
    while top < h // 4 and rows[top] < 14:
        top += 1
    bot = h
    while bot > h * 3 // 4 and rows[bot - 1] < 14:
        bot -= 1
    if top > 2 or h - bot > 2:
        im = im.crop((0, top, im.width, bot))
    return im


def _lum(rgb):
    def lin(c):
        c = c / 255.0
        return np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = lin(rgb[..., 0]), lin(rgb[..., 1]), lin(rgb[..., 2])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _sobel(g):
    p = np.pad(g, 1, mode="edge")
    gx = (p[1:-1, 2:] - p[1:-1, :-2]) * 2 + (p[:-2, 2:] - p[:-2, :-2]) + (p[2:, 2:] - p[2:, :-2])
    gy = (p[2:, 1:-1] - p[:-2, 1:-1]) * 2 + (p[2:, :-2] - p[:-2, :-2]) + (p[2:, 2:] - p[:-2, 2:])
    return np.hypot(gx, gy)


def _laplacian_var(g):
    p = np.pad(g, 1, mode="edge")
    lap = p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4 * p[1:-1, 1:-1]
    return float(lap.var())


def _blur(a, sigma):
    r = int(3 * sigma)
    k = np.exp(-(np.arange(-r, r + 1) ** 2) / (2 * sigma * sigma))
    k /= k.sum()
    p = np.pad(a, ((0, 0), (r, r)), mode="edge")
    a = sum(p[:, i:i + a.shape[1]] * k[i] for i in range(2 * r + 1))
    p = np.pad(a, ((r, r), (0, 0)), mode="edge")
    return sum(p[i:i + a.shape[0], :] * k[i] for i in range(2 * r + 1))


def saliency(im, w=96, h=54):
    """Spectral-residual saliency (Hou & Zhang 2007): where the eye goes first. Returns h×w map, 0–1."""
    g = np.asarray(im.convert("L").resize((w, h), Image.BILINEAR), dtype=np.float32)
    f = np.fft.fft2(g)
    amp = np.log(np.abs(f) + 1e-6)
    ph = np.angle(f)
    k = np.ones((3, 3), np.float32) / 9
    pa = np.pad(amp, 1, mode="wrap")
    avg = sum(pa[i:i + h, j:j + w] * k[i, j] for i in range(3) for j in range(3))
    sal = np.abs(np.fft.ifft2(np.exp((amp - avg) + 1j * ph))) ** 2
    sal = _blur(sal.astype(np.float32), 2.5)
    sal = sal - sal.min()
    return sal / (sal.max() + 1e-9)


def _components(mask):
    """Connected components (4-neighbour) of a small boolean mask → list of (size, ys, xs)."""
    h, w = mask.shape
    seen = np.zeros_like(mask, bool)
    comps = []
    for y in range(h):
        for x in range(w):
            if mask[y, x] and not seen[y, x]:
                stack, ys, xs = [(y, x)], [], []
                seen[y, x] = True
                while stack:
                    cy, cx = stack.pop()
                    ys.append(cy); xs.append(cx)
                    for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
                comps.append((len(ys), ys, xs))
    comps.sort(key=lambda c: -c[0])
    return comps


def focal(im):
    sal = saliency(im)
    thr = max(0.25, float(sal.mean() * 2.5))
    mask = sal >= thr
    comps = _components(mask)
    total = float(sal[mask].sum()) or 1e-9
    if not comps:
        return {"focalShare": 0.0, "focalArea": 0.0, "focalBox": None, "salientRegions": 0}
    big = comps[0]
    share = float(sal[big[1], big[2]].sum()) / total
    h, w = sal.shape
    box = (min(big[2]) / w, min(big[1]) / h, (max(big[2]) + 1) / w, (max(big[1]) + 1) / h)
    regions = sum(1 for c in comps if c[0] >= 0.01 * h * w)
    return {"focalShare": round(share, 3), "focalArea": round((box[2] - box[0]) * (box[3] - box[1]), 3),
            "focalBox": [round(x, 3) for x in box], "salientRegions": regions}


_face = {"d": None, "kind": None}
YUNET = __import__("pathlib").Path(__file__).resolve().parent.parent / "models" / "face_detection_yunet_2023mar.onnx"


def _detector():
    if _face["kind"] is None:
        _face["kind"] = "none"
        try:
            import cv2
            try:
                cv2.setLogLevel(0)
            except Exception:
                pass
            mk = getattr(cv2, "FaceDetectorYN", None)
            mk = mk.create if mk is not None else getattr(cv2, "FaceDetectorYN_create", None)
            if mk and YUNET.exists():
                _face["d"] = mk(str(YUNET), "", (640, 360), 0.75, 0.3, 50)
                _face["kind"] = "yunet"
            else:
                base = getattr(getattr(cv2, "data", None), "haarcascades", "")
                c = cv2.CascadeClassifier(base + "haarcascade_frontalface_default.xml")
                if not c.empty():
                    _face["d"] = c
                    _face["kind"] = "haar"
        except Exception:
            _face["kind"] = "none"
    return _face["kind"]


def faces(im):
    """Faces via YuNet (OpenCV's small CNN face detector, bundled — 230 KB). Returns [{box (fractions), area, score}] or None
    if OpenCV isn't available (it comes with RapidOCR)."""
    kind = _detector()
    if kind == "none":
        return None
    import cv2
    rgb = np.asarray(im.convert("RGB").resize((640, 360)), dtype=np.uint8)
    found = []
    import threading
    with _face.setdefault("lock", threading.Lock()):
        if kind == "yunet":
            _, f = _face["d"].detect(np.ascontiguousarray(rgb[:, :, ::-1]))
            for x in (f if f is not None else []):
                found.append(((x[0] / 640, x[1] / 360, x[2] / 640, x[3] / 360), float(x[14])))
        else:
            g = cv2.equalizeHist(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
            for (x, y, w, h) in _face["d"].detectMultiScale(g, scaleFactor=1.1, minNeighbors=6, minSize=(28, 28)):
                found.append(((x / 640, y / 360, w / 640, h / 360), 0.8))
    out = []
    for b, s in sorted(found, key=lambda b: -b[0][2] * b[0][3]):
        b = (max(0.0, b[0]), max(0.0, b[1]), b[2], b[3])
        if b[2] * b[3] < 0.0008:          # specks in the background
            continue
        if all(_iou(b, o["box"]) < 0.3 for o in out):
            out.append({"box": [round(float(v), 3) for v in b], "area": round(float(b[2] * b[3]), 4), "score": round(float(s), 2)})
    return out[:6]


def _iou(a, b):
    ax1, ay1, bx1, by1 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0, min(ax1, bx1) - max(a[0], b[0])), max(0, min(ay1, by1) - max(a[1], b[1]))
    inter = iw * ih
    return float(inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9))


def palette(im, k=5):
    q = im.resize((96, 54)).quantize(colors=k, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()[: 3 * k]
    counts = sorted(q.getcolors(), reverse=True)
    tot = sum(c for c, _ in counts) or 1
    out = []
    for c, i in counts:
        r, g, b = pal[3 * i: 3 * i + 3]
        out.append({"hex": f"#{r:02x}{g:02x}{b:02x}", "share": round(c / tot, 3), "name": colour_name(r, g, b)})
    return out


def colour_name(r, g, b):
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    if l < 0.13:
        return "black"
    if l > 0.9:
        return "white"
    if s < 0.15:
        return "grey"
    d = h * 360
    for lim, n in ((15, "red"), (40, "orange"), (65, "yellow"), (160, "green"), (195, "cyan"), (255, "blue"), (290, "purple"), (335, "pink"), (361, "red")):
        if d < lim:
            return ("brown" if n in ("orange", "red") and l < 0.4 and s < 0.6 else n)
    return "red"


def _text_contrast(rgb, box):
    """WCAG-style contrast ratio between the two tones inside a text box (letters vs what is behind them)."""
    x, y, w, h = box
    H, W = rgb.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    L = _lum(rgb[y0:y1, x0:x1].astype(np.float32)).flatten()
    t = np.median(L)                                    # Otsu-lite: iterate the split once or twice
    for _ in range(4):
        a, b = L[L <= t], L[L > t]
        if len(a) < 5 or len(b) < 5:
            return None
        t = (a.mean() + b.mean()) / 2
    lo, hi = np.percentile(a, 30), np.percentile(b, 70)
    return round(float((hi + 0.05) / (lo + 0.05)), 2)


def _match_words(a, b):
    """Share of words in a that were read again in b (fuzzy, OCR-tolerant)."""
    import difflib
    aw = [re.sub(r"[^a-z0-9$]", "", w.lower()) for w in a]
    bw = [re.sub(r"[^a-z0-9$]", "", w.lower()) for w in b]
    aw = [w for w in aw if len(w) >= 2]
    if not aw:
        return None
    hit = 0
    for w in aw:
        if any(w == x or difflib.SequenceMatcher(None, w, x).ratio() >= 0.8 for x in bw):
            hit += 1
    return hit / len(aw)


def _reread(im, box, work_dir):
    from pathlib import Path
    W, H = im.size
    fx, fy, fw, fh = box
    x0, y0 = max(0, int((fx - 0.02) * W)), max(0, int((fy - 0.03) * H))
    x1, y1 = min(W, int((fx + fw + 0.02) * W)), min(H, int((fy + fh + 0.03) * H))
    crop = im.crop((x0, y0, x1, y1))
    out = []
    for k, s in enumerate((1.5, 0.7)):
        c = crop.resize((max(8, int(crop.width * s)), max(8, int(crop.height * s))), Image.LANCZOS)
        pad = Image.new("RGB", (c.width + 40, c.height + 40), (128, 128, 128))
        pad.paste(c, (20, 20))
        f = Path(work_dir) / f"rr_{k}.jpg"
        Path(work_dir).mkdir(parents=True, exist_ok=True)
        pad.save(f, quality=95)
        out.append(" ".join(l["raw"] for l in (textocr.read_lines(str(f), profile="thumb") or [])))
    return out


def _ocr_im(im, work_path):
    im.save(work_path, quality=92)
    return textocr.read_lines(work_path) or []


def analyse(path, work_dir=None, mobile=True, spell=None, known=()):
    """Everything measurable about one thumbnail. work_dir: where to write temporary scaled copies (mobile test)."""
    from pathlib import Path
    im = _open(path)
    W, H = im.size
    out = {"width": W, "height": H, "aspect": round(W / H, 3)}
    base = im.resize((640, 360), Image.LANCZOS)
    rgb = np.asarray(base, dtype=np.float32)
    g = rgb.mean(axis=2)
    out["brightness"] = round(float(g.mean() / 255), 3)
    out["contrast"] = round(float(g.std() / 255), 3)
    rg, yb = rgb[..., 0] - rgb[..., 1], 0.5 * (rgb[..., 0] + rgb[..., 1]) - rgb[..., 2]
    out["colorfulness"] = round(float(np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean())) / 100, 3)
    mx, mn = rgb.max(axis=2), rgb.min(axis=2)
    out["saturation"] = round(float(np.where(mx > 0, (mx - mn) / (mx + 1e-6), 0).mean()), 3)
    out["sharpness"] = round(_laplacian_var(g) / 1000, 3)           # ~0.05 blurry … 1+ crisp
    small = np.asarray(im.convert("L").resize((320, 180), Image.BILINEAR), dtype=np.float32)
    mag = _sobel(small) > 120
    out["edgeDensity"] = round(float(mag.mean()), 3)                  # replaced below by the background-only value when text is found
    q = np.asarray(im.resize((160, 90)).quantize(colors=64, method=Image.Quantize.MEDIANCUT))
    hist = np.bincount(q.flatten(), minlength=64) / q.size
    out["colourCount"] = int((hist > 0.01).sum())
    out.update(focal(base))
    out["faces"] = faces(im)
    out["palette"] = palette(im)
    out["warmShare"] = round(sum(p["share"] for p in out["palette"] if p["name"] in ("red", "orange", "yellow", "brown", "pink")), 3)
    out["phash"] = str(media.phash(path))
    cells, _ = grid_sig(path)
    out["grid"] = [round(float(x), 3) for x in cells.flatten()]          # colour layout, to confirm look-alikes
    # ---- text
    lines = textocr.read_lines(str(path), profile="thumb") if textocr.engine() == "rapidocr" else None
    if lines is None:
        out["text"] = None
        return out
    lines = [l for l in lines if l["box"][3] / H >= 0.022]           # specks, not thumbnail text
    sx, sy = 640 / W, 360 / H
    T = []
    for l in lines:
        x, y, w, h = l["box"]
        b = (int(x * sx), int(y * sy), max(1, int(w * sx)), max(1, int(h * sy)))
        fx, fy, fw, fh = x / W, y / H, w / W, h / H
        T.append({"text": l["text"], "raw": l["raw"], "conf": l["conf"], "box": [round(v, 3) for v in (fx, fy, fw, fh)],
                  "height": round(fh, 3), "contrast": _text_contrast(rgb, b),
                  "inBadge": _overlap_share((BADGE[0], BADGE[1], BADGE[2] - BADGE[0], BADGE[3] - BADGE[1]), (fx, fy, fw, fh)) > 0.12, "words": l["words"]})
    # clutter = edges in the BACKGROUND (big outlined text has lots of edges but isn't clutter)
    if T:
        keep = np.ones_like(mag, bool)
        for l in T:
            fx, fy, fw, fh = l["box"]
            keep[max(0, int(fy * 180) - 2):int((fy + fh) * 180) + 2, max(0, int(fx * 320) - 2):int((fx + fw) * 320) + 2] = False
        if keep.mean() > 0.3:
            out["edgeDensity"] = round(float(mag[keep].mean()), 3)
    words = [w for l in T for w, _ in l["words"]]
    text = " ".join(l["text"] for l in T).strip()
    out["text"] = {"text": text, "lines": T, "words": len(words), "chars": len(text.replace(" ", "")),
                   "area": round(sum(l["box"][2] * l["box"][3] for l in T), 3),
                   "minHeight": min((l["height"] for l in T), default=None), "maxHeight": max((l["height"] for l in T), default=None),
                   "minContrast": min((l["contrast"] for l in T if l["contrast"]), default=None),
                   "inBadge": [l["text"] for l in T if l["inBadge"]],
                   "lowConf": [l["text"] for l in T if l["conf"] < 70],
                   "rawText": " ".join(l["raw"] for l in T)}
    fs = out["faces"] or []
    out["text"]["coversFace"] = any(_iou(tuple(l["box"]), tuple(f["box"])) > 0.05 or _overlap_share(f["box"], l["box"]) > 0.25 for l in T for f in fs)
    # spelling (same rules as the Video Analyzer: only claims a typo when OCR is sure)
    if spell is not None and T:
        from .ocr import spelling_issues
        bad = []
        for l in T:
            L = {"words": l["words"], "readings": [l["text"], l["raw"]], "agree": {}}
            cand = spelling_issues({**L, "agree": {w.lower(): 2 for w, _ in l["words"]}}, spell, [])
            if cand and work_dir:
                # confirm: read the line again from crops at two other scales — a real typo reads the same every time
                L["readings"] += _reread(im, l["box"], work_dir)
                for w, _ in l["words"]:
                    low = re.sub(r"[^a-z']", "", w.lower())
                    L["agree"][low] = 1 + sum(1 for r in L["readings"][2:] if low in re.sub(r"[^a-z' ]", "", r.lower()).split())
                cand = spelling_issues(L, spell, [])
            elif cand:
                cand = []
            bad += cand
        def alts(w):
            c = sorted(spell.candidates(w.lower()) or [], key=lambda x: -spell.word_frequency[x])[:3]
            return [x.upper() if w.isupper() else x for x in c]
        out["text"]["spelling"] = [{"word": a, "fix": b, "alternatives": alts(a)} for a, b in bad]
    # mobile test: shrink to phone sizes, blow back up, read again — which words survive?
    if mobile and T and work_dir:
        wd = Path(work_dir)
        wd.mkdir(parents=True, exist_ok=True)
        for key, size in (("small", SMALL), ("feed", FEED)):
            sm = im.resize(size, Image.BOX).resize((size[0] * 4, size[1] * 4), Image.BICUBIC)
            sm.save(wd / f"m_{key}_{Path(path).stem}.jpg", quality=92)
            got = [l for l in (textocr.read_lines(str(wd / f"m_{key}_{Path(path).stem}.jpg"), profile="thumb") or []) if l["conf"] >= 60]
            r = _match_words(words, [w for l in got for w, _ in l["words"]])
            out["text"]["mobile_" + key] = None if r is None else round(r, 2)
            out["text"]["mobileText_" + key] = " ".join(l["text"] for l in got)
    return out


def _overlap_share(a, b):
    """Share of box a covered by box b (boxes as x, y, w, h fractions)."""
    iw = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    ih = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return iw * ih / (a[2] * a[3] + 1e-9)


# ---------------------------------------------------------------- image ↔ video frame similarity
def grid_sig(path, cols=16, rows=9, mask_boxes=()):
    """Coarse colour layout (16×9 cells, Lab-ish) with cells covered by text boxes marked as unknown."""
    im = _open(path).resize((cols * 4, rows * 4), Image.BOX)
    a = np.asarray(im, dtype=np.float32) / 255.0
    cells = a.reshape(rows, 4, cols, 4, 3).mean(axis=(1, 3))
    m = np.ones((rows, cols), bool)
    for (x, y, w, h) in mask_boxes:
        c0, c1 = int(x * cols), int(np.ceil((x + w) * cols))
        r0, r1 = int(y * rows), int(np.ceil((y + h) * rows))
        m[max(0, r0):r1, max(0, c0):c1] = False
    return cells, m


def grid_similarity(a, b, region=None):
    """1 = identical layout. region: 'left' / 'right' / None — thumbnails are often two pictures side by side."""
    ca, ma = a
    cb, mb = b
    m = ma & mb
    if region == "left":
        m = m.copy(); m[:, ca.shape[1] // 2:] = False
    elif region == "right":
        m = m.copy(); m[:, : ca.shape[1] // 2] = False
    if m.sum() < 8:
        return None
    d = np.abs(ca - cb)[m].mean()
    # normalise brightness/contrast shifts (thumbnails are usually graded harder than the video)
    za = (ca[m] - ca[m].mean(axis=0)) / (ca[m].std(axis=0) + 0.05)
    zb = (cb[m] - cb[m].mean(axis=0)) / (cb[m].std(axis=0) + 0.05)
    corr = float((za * zb).mean())
    return round(float(max(0.0, 0.5 * (1 - d * 3) + 0.5 * max(0.0, corr))), 3)


def text_line_boxes(feat):
    return [tuple(l["box"]) for l in ((feat.get("text") or {}).get("lines") or [])]
