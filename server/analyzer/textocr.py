"""Text reading engine.

Primary: RapidOCR — PaddleOCR's PP-OCR detection + recognition models in ONNX, free and offline. Built for
"scene text" (bold condensed thumbnail fonts, coloured captions with outlines over busy pictures), where Tesseract
is weak. On 24 real farm-story thumbnails: Tesseract read 20 % of the words, RapidOCR + word repair 98 %.
Fallback: Tesseract (when RapidOCR can't be installed)."""
from __future__ import annotations

import re
import threading

from . import textfix

_local = threading.local()
_state = {"engine": None}


def engine():
    if _state["engine"] is None:
        try:
            import rapidocr_onnxruntime  # noqa: F401
            _state["engine"] = "rapidocr"
        except Exception:
            try:
                import thumbs
                _state["engine"] = "tesseract" if thumbs.tesseract_available() else "none"
            except Exception:
                _state["engine"] = "none"
    return _state["engine"]


def available():
    return engine() != "none"


def _models():
    """det / rec / cls model paths shipped inside the rapidocr package (found by pattern, not by exact file name)."""
    import glob
    import os
    import rapidocr_onnxruntime as R
    md = os.path.join(os.path.dirname(R.__file__), "models")

    def one(pat):
        hits = sorted(glob.glob(os.path.join(md, pat)))
        return hits[-1] if hits else os.path.join(md, pat.replace("*", ""))
    return one("*det*.onnx"), one("*rec*.onnx"), one("*cls*.onnx")


def _rapid(profile="caption"):
    if profile == "thumb":
        if not hasattr(_local, "thumb"):
            import os
            import rapidocr_onnxruntime as R
            from rapidocr_onnxruntime import RapidOCR
            md = os.path.join(os.path.dirname(R.__file__), "models")
            # thumbnails: few images, accuracy first — detect with the short side at 720 px and keep fainter text boxes
            _local.thumb = RapidOCR(det_model_path=_models()[0],
                                    rec_model_path=_models()[1],
                                    cls_model_path=_models()[2],
                                    det_limit_side_len=720, det_limit_type="min", det_box_thresh=0.3, use_angle_cls=False)
        return _local.thumb
    if not hasattr(_local, "eng"):
        import os
        import rapidocr_onnxruntime as R
        from rapidocr_onnxruntime import RapidOCR
        md = os.path.join(os.path.dirname(R.__file__), "models")
        # one engine per thread (OCR runs in a thread pool). Detection on images scaled so the short side is
        # 400 px (default 736 upscales every caption strip ~2.5×) and no rotation classifier: ~4× faster, same accuracy
        # on thumbnails and captions in tests.
        _local.eng = RapidOCR(det_model_path=_models()[0],
                              rec_model_path=_models()[1],
                              cls_model_path=_models()[2],
                              det_limit_side_len=400, det_limit_type="min", use_angle_cls=False)
    return _local.eng


def read_lines(path, min_score=0.5, profile="caption"):
    """Text lines in reading order: [{text (repaired), raw, conf 0-100, box (x, y, w, h), words [(word, conf)]}].
    profile: "caption" (fast, for video frames) or "thumb" (thorough, for thumbnails)."""
    if engine() != "rapidocr":
        return None
    res, _ = _rapid(profile)(str(path))
    out = []
    for quad, raw, score in res or []:
        score = float(score)
        raw = str(raw).strip()
        if score < min_score or not raw or not re.search(r"[A-Za-z0-9$]", raw):
            continue                      # CJK "口口" junk the Chinese model reads on noise
        if len(re.sub(r"[^A-Za-z0-9$]", "", raw)) < 2:
            continue
        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
        x0, y0 = int(min(xs)), int(min(ys))
        text = textfix.clean(str(raw))
        conf = round(score * 100, 1)
        out.append({"text": text, "raw": str(raw), "conf": conf, "box": (x0, y0, int(max(xs)) - x0, int(max(ys)) - y0),
                    "words": [(w, conf) for w in text.split()]})
    return reading_order(out)


def reading_order(lines):
    """Group boxes into rows by vertical overlap (a coloured keyword is often its own box, slightly taller or
    offset), then left to right; merge each row into one line."""
    rows = []
    for l in sorted(lines, key=lambda l: l["box"][1] + l["box"][3] / 2):
        y0, y1 = l["box"][1], l["box"][1] + l["box"][3]
        for r in rows:
            ov = min(y1, r["y1"]) - max(y0, r["y0"])
            if ov > 0.5 * min(y1 - y0, r["y1"] - r["y0"]):
                r["items"].append(l)
                r["y0"], r["y1"] = min(r["y0"], y0), max(r["y1"], y1)
                break
        else:
            rows.append({"y0": y0, "y1": y1, "items": [l]})
    out = []
    for r in sorted(rows, key=lambda r: r["y0"]):
        its = sorted(r["items"], key=lambda l: l["box"][0])
        x0 = min(i["box"][0] for i in its)
        x1 = max(i["box"][0] + i["box"][2] for i in its)
        out.append({"text": " ".join(i["text"] for i in its), "raw": " ".join(i["raw"] for i in its),
                    "conf": round(min(i["conf"] for i in its), 1), "box": (x0, int(r["y0"]), x1 - x0, int(r["y1"] - r["y0"])),
                    "words": [w for i in its for w in i["words"]]})
    return out


def read_all_text(path):
    """All text of an image as one string (thumbnails)."""
    lines = read_lines(path, profile="thumb")
    if lines is None:
        return None
    return " ".join(l["text"] for l in lines).strip()
