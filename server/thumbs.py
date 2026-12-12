"""Thumbnail download/cache, spreadsheet embedding and OCR (thumbnail text)."""
from __future__ import annotations

import io
import time
import urllib.error
import shutil
import urllib.request
from pathlib import Path

import os

from store import THUMBS

IMG_BASE = os.environ.get("AVENGER_IMG_BASE", "https://i.ytimg.com")  # test hook

UA = {"User-Agent": "Mozilla/5.0 AdlevelifyAvenger/1.0"}
ORDER = ["maxresdefault", "sddefault", "hqdefault", "mqdefault"]


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch(vid: str, quality="best") -> Path | None:
    """Download once, cache in data/thumbs. 'best' tries max-res then falls back."""
    names = ORDER if quality == "best" else [quality]
    for n in names:                     # best quality first: cached → else download → else next size down
        p = THUMBS / f"{vid}_{n}.jpg"
        if p.exists() and p.stat().st_size > 1500:
            return p
        miss = THUMBS / f"{vid}_{n}.missing"
        if miss.exists() and time.time() - miss.stat().st_mtime < 86400:   # new uploads get max-res later: retry daily
            continue
        try:
            b = _get(f"{IMG_BASE}/vi/{vid}/{n}.jpg")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                miss.write_text("")
            continue
        except Exception:
            continue
        if len(b) < 1500:  # YouTube's grey "no thumbnail" placeholder is tiny
            miss.write_text("")
            continue
        p.write_bytes(b)
        return p
    return None


def prefetch(vids, quality="mqdefault", workers=8):
    """Download many thumbnails in parallel (cached), so exports don't fetch one by one."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(lambda v: fetch(v, quality), vids))


def xl_image(vid: str):
    try:
        from openpyxl.drawing.image import Image as XLImage
        from PIL import Image
    except Exception:
        return None
    p = fetch(vid, "mqdefault")
    if not p:
        return None
    im = Image.open(p).convert("RGB")
    im.thumbnail((160, 90))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return XLImage(buf)


def ocr_available():
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        pass
    return tesseract_available()


def tesseract_available():
    if not shutil.which("tesseract"):
        # common Windows install path
        win = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if win.exists():
            try:
                import pytesseract
                pytesseract.pytesseract.tesseract_cmd = str(win)
                return True
            except Exception:
                return False
        return False
    try:
        import pytesseract  # noqa: F401
        return True
    except Exception:
        return False


def ocr(vid: str) -> str | None:
    p = fetch(vid)
    if not p:
        return None
    try:
        from analyzer import textocr
        txt = textocr.read_all_text(p)          # RapidOCR (scene-text models) when installed
        if txt is not None:
            return txt
    except Exception:
        pass
    import pytesseract
    from PIL import Image, ImageOps
    im = Image.open(p).convert("L")
    w, h = im.size
    if w < 1000:
        im = im.resize((w * 2, h * 2))
    texts = []
    # thumbnails mix light-on-dark and dark-on-light text: read both polarities, keep confident words
    for variant in (im, ImageOps.invert(im)):
        data = pytesseract.image_to_data(variant, config="--psm 11", output_type=pytesseract.Output.DICT)
        for word, conf in zip(data["text"], data["conf"]):
            word = word.strip()
            try:
                c = float(conf)
            except Exception:
                c = -1
            if c >= 70 and len(word) >= 2 and any(ch.isalnum() for ch in word):
                texts.append(word)
    seen, out = set(), []
    for t in texts:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    return " ".join(out)
