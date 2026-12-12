"""Thumbnail Analyzer (Phase 2, page 2).

Ranks 1–10 thumbnail options for one video. Everything that drives a score is measured, and the report shows the
measurement:
  • design      — focal point, clutter, sharpness, contrast, colour, text size/contrast, phone-size reading test
  • niche fit   — the same measurements on the reference channels' thumbnails, split by how each video performed
                  against its own channel (outlier score), so the tool can say what top performers in *this* niche do
  • alignment   — thumbnail words/numbers looked up in the narration (with timestamps), picture matched against the
                  video's frames, title ↔ thumbnail relationship
  • policy      — five YouTube review groups + ad suitability + copyright, with official sources and statuses

Per the brief: scores are *estimated assessment scores*, not CTR predictions or chances of going viral; competitor
CTR is never invented; high views are not taken as proof that a thumbnail caused them; a winner is never forced.
"""
from __future__ import annotations

import base64
import re
import statistics as st
from pathlib import Path

from . import ai, benchmark, policy, textkit as tk, thumbfeat
from .benchmark import CURIOSITY, TWIST, _feature_score, _q, _spearman
from .media import popcount64

DISCLAIMER = ("Estimated assessment scores from measurable properties and your niche's data — not CTR predictions, not chances of going viral. "
              "Competitor CTR is not public and is never estimated; high views are not proof that a thumbnail caused them.")
COMP = [("clarity", "Clarity & focal point", 0.20), ("colour", "Colour & contrast", 0.15), ("text", "Text & mobile readability", 0.20),
        ("niche", "Fit with what top performers do", 0.15), ("alignment", "Matches the title & video", 0.20), ("curiosity", "Curiosity", 0.10)]
SENSATIONAL = re.compile(r"\b(shock\w*|horrif\w*|gore|bloody|blood|dead|death|died|kill\w*|murder\w*|disgust\w*|nsfw|naked|nude|sex\w*|"
                         r"you won'?t believe|gone wrong|exposed|100% real|not clickbait)\b", re.I)
VULGAR = re.compile(r"\b(fuck\w*|shit\w*|bitch\w*|ass(hole)?|dick|wtf|damn)\b", re.I)


# ---------------------------------------------------------------- feature vector shared by your thumbnails and competitors'
def vector(f, title=""):
    t = f.get("text") or {}
    text = t.get("text") or ""
    fs = f.get("faces")
    tw = set(tk.stem(w) for w in tk.content_words(text))
    ti = set(tk.stem(w) for w in tk.content_words(title))
    return {
        "hasText": 1.0 if t.get("words") else 0.0, "textWords": float(t.get("words") or 0), "textArea": t.get("area") or 0.0,
        "textHeight": t.get("maxHeight"), "textContrast": t.get("minContrast"),
        "textNumber": 1.0 if re.search(r"\d", text) else 0.0, "textTwist": 1.0 if TWIST.search(text) or re.search(r"\.\.|…", t.get("rawText") or "") else 0.0,
        "textCuriosity": float(len(CURIOSITY.findall(text))),
        "titleOverlap": (len(tw & ti) / len(tw)) if tw and ti else (None if not tw else 0.0),
        "hasFace": None if fs is None else (1.0 if fs else 0.0), "faceArea": None if fs is None else (max((x["area"] for x in fs), default=0.0)),
        "brightness": f.get("brightness"), "contrast": f.get("contrast"), "colorfulness": f.get("colorfulness"), "saturation": f.get("saturation"),
        "edgeDensity": f.get("edgeDensity"), "focalShare": f.get("focalShare"), "warmShare": f.get("warmShare"),
    }


FEATS = {  # key: (label, unit, binary, category)
    "hasText": ("Has text", "yes/no", True, "text"), "textWords": ("Words of text", "words", False, "text"),
    "textArea": ("Share of image covered by text", "share", False, "layout"), "textHeight": ("Biggest text line height", "share of height", False, "text"),
    "textNumber": ("Number in the text", "yes/no", True, "text"), "textTwist": ("Twist wording (… / until / then)", "yes/no", True, "text"),
    "textCuriosity": ("Curiosity / conflict words in text", "count", False, "text"),
    "titleOverlap": ("Thumbnail words repeated from the title", "share", False, "title"),
    "hasFace": ("Shows a face", "yes/no", True, "subjects"), "faceArea": ("Size of the biggest face", "share of image", False, "subjects"),
    "brightness": ("Brightness", "0–1", False, "colour"), "contrast": ("Contrast", "0–1", False, "colour"),
    "colorfulness": ("Colourfulness", "index", False, "colour"), "saturation": ("Saturation", "0–1", False, "colour"),
    "warmShare": ("Warm colours (red/orange/yellow)", "share", False, "colour"),
    "edgeDensity": ("Busyness (edge density)", "0–1", False, "layout"), "focalShare": ("Attention on one main area", "share", False, "layout"),
}
CATS = [("layout", "Layout & composition"), ("text", "Thumbnail text & wording"), ("colour", "Colour & contrast"),
        ("subjects", "Subjects & expressions"), ("title", "Title ↔ thumbnail relationship")]


# ---------------------------------------------------------------- competitor thumbnails
def pick_videos(docs, per_channel=60):
    """Eligible competitor videos (same rules as the Benchmark tab) — the top performers plus an even spread of the rest."""
    rows = benchmark.competitor_rows(docs)
    by = {}
    for r in rows:
        by.setdefault(r["channel"], []).append(r)
    out = []
    for ch, rs in by.items():
        rs.sort(key=lambda r: -r["outlier"])
        if len(rs) <= per_channel:
            out += rs
            continue
        n_top = min(25, max(1, per_channel * 2 // 3))
        top = rs[:n_top]
        rest = rs[n_top:]
        k = per_channel - n_top
        out += top + [rest[int(i * len(rest) / k)] for i in range(k)]
    return out


def niche_model(rows):
    """rows: [{outlier, vec, ...}] → per-feature stats for top performers vs the rest, correlation with outlier score."""
    if len(rows) < 12:
        return None
    outs = [r["outlier"] for r in rows]
    thr = 1.5 if sum(o >= 1.5 for o in outs) >= max(5, len(rows) * 0.1) else _q(outs, 0.75)
    top = [r for r in rows if r["outlier"] >= thr]
    rest = [r for r in rows if r["outlier"] < thr]
    feats = {}
    for k, (label, unit, binary, cat) in FEATS.items():
        tv = [r["vec"].get(k) for r in top if r["vec"].get(k) is not None]
        rv = [r["vec"].get(k) for r in rest if r["vec"].get(k) is not None]
        if len(tv) < 5:
            continue
        rho = _spearman([r["vec"].get(k) for r in rows], outs)
        e = {"label": label, "unit": unit, "binary": binary, "category": cat, "rho": rho, "n": len(tv) + len(rv)}
        if binary:
            e["topShare"] = round(sum(v >= 0.5 for v in tv) / len(tv), 2)
            e["restShare"] = round(sum(v >= 0.5 for v in rv) / len(rv), 2) if rv else None
        else:
            e.update({"topMedian": round(st.median(tv), 3), "topQ1": round(_q(tv, 0.25), 3), "topQ3": round(_q(tv, 0.75), 3),
                      "restMedian": round(st.median(rv), 3) if rv else None})
        e["topValues"] = tv
        feats[k] = e
    colours = {}
    for r in top:
        for p in (r.get("palette") or [])[:2]:
            colours[p["name"]] = colours.get(p["name"], 0) + 1
    return {"threshold": round(thr, 2), "nTop": len(top), "nRest": len(rest), "features": feats,
            "topColours": sorted(colours.items(), key=lambda x: -x[1])[:5]}


def observations(model):
    """Plain-language patterns per category, with the numbers behind them."""
    if not model:
        return []
    F = model["features"]
    out = []

    def strength(e):
        r = e.get("rho")
        if r is None:
            return "not enough data to tell whether it goes with views"
        a = abs(r)
        d = "higher" if r > 0 else "lower"
        if a >= 0.25:
            return f"clearly goes with {d} views here (ρ = {r:+.2f})"
        if a >= 0.12:
            return f"slightly goes with {d} views here (ρ = {r:+.2f})"
        return f"no clear link with views here (ρ = {r:+.2f})"

    def pct(x):
        return f"{x:.0%}"
    for cat, cat_label in CATS:
        items = []
        for k, e in F.items():
            if e["category"] != cat:
                continue
            if e["binary"]:
                txt = f"{e['label']}: {pct(e['topShare'])} of top performers" + (f" vs {pct(e['restShare'])} of the rest" if e.get("restShare") is not None else "")
            else:
                txt = f"{e['label']}: top performers {fmt(e['topMedian'], e['unit'])} (middle half {fmt(e['topQ1'], e['unit'])}–{fmt(e['topQ3'], e['unit'])})" + \
                      (f", rest {fmt(e['restMedian'], e['unit'])}" if e.get("restMedian") is not None else "")
            items.append({"feature": k, "text": txt, "link": strength(e), "rho": e.get("rho")})
        if cat == "colour" and model.get("topColours"):
            items.append({"feature": "palette", "text": "Most common main colours in top performers: " + ", ".join(f"{n} ({c})" for n, c in model["topColours"]), "link": "", "rho": None})
        items.sort(key=lambda i: -abs(i["rho"] or 0))
        if items:
            out.append({"category": cat, "label": cat_label, "items": items})
    return out


def fmt(v, unit):
    if v is None:
        return "—"
    if unit in ("share", "share of image", "share of height"):
        return f"{v:.0%}"
    if unit in ("words", "count"):
        return f"{v:.0f}" if abs(v - round(v)) < 0.05 else f"{v:.1f}"
    return f"{v:.2f}"


# ---------------------------------------------------------------- local AI look at a thumbnail (optional)
THUMB_PROMPT = """You are reviewing a YouTube thumbnail option for a video titled: "{title}".
Reply with JSON only, using exactly these keys:
{{"main_subject": "what the eye goes to first",
 "people": number of people visible,
 "expression": "facial expression of the main person (e.g. worried, angry, smiling, shocked, neutral) or none",
 "emotion_fits_title": "yes | partly | no | unclear",
 "objects": ["important objects shown"],
 "clutter": 1-5 (1 = one clear subject, 5 = many competing elements),
 "curiosity": 1-5 (how strongly it makes a viewer want to know what happens),
 "visual_defects": ["clearly visible problems: distorted face, extra/missing fingers or limbs, warped objects, garbled text; [] if none"],
 "looks_ai_generated": "yes | no | unclear",
 "photorealistic": true or false,
 "shocking_or_graphic": "no | mild | strong",
 "scene": "one sentence describing the picture"}}
Rules: report a defect only if it is clearly visible. Text drawn on the thumbnail is intentional."""


def ai_look(model, path, title):
    try:
        img = base64.b64encode(Path(path).read_bytes()).decode()
        return ai.generate(model, THUMB_PROMPT.format(title=(title or "").replace('"', "'")), [img], timeout=300) or {"error": "unreadable answer"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _ai_ok(a):
    return isinstance(a, dict) and "error" not in a


def _ai_num(a, k):
    try:
        v = float(a.get(k))
        return v if 1 <= v <= 5 else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- alignment with title, script and the finished video
def alignment(feat, title, script, report, shot_sigs, ai_ans, ai_frames):
    """Thumbnail ↔ title ↔ script ↔ video. Returns {score, supported, unsupported, frameMatches, notes, findings}."""
    text = (feat.get("text") or {}).get("text") or ""
    segs = (report or {}).get("transcript") or []
    idx = tk.seg_index(segs)
    said = " ".join(s.get("text", "") for s in segs)
    out = {"supported": [], "unsupported": [], "frameMatches": [], "findings": [], "notes": []}
    has_video = bool(segs)
    # words & phrases on the thumbnail
    cws = list(dict.fromkeys(tk.content_words(text)))
    cws = [w for w in cws if not re.fullmatch(r"[\d$.,%]+", w)]
    for w in cws:
        hits = tk.find_term(idx, w) if has_video else []
        in_script = tk.stem(w) in {tk.stem(x) for x in tk.content_words(script)}
        in_title = tk.stem(w) in {tk.stem(x) for x in tk.content_words(title)}
        if hits:
            out["supported"].append({"what": w, "where": "narration", "times": hits[:3]})
        elif in_script:
            out["supported"].append({"what": w, "where": "script", "times": []})
        else:
            out["unsupported"].append({"what": w, "kind": "word", "inTitle": in_title})
    # numbers / money are claims: must be said or written in the script
    script_nums = tk.spoken_numbers(script)
    for v, money, pctg, raw in tk.numbers(text):
        t_ = tk.find_number(segs, v) if has_video else None
        if t_ is not None:
            out["supported"].append({"what": raw, "where": "narration", "times": [t_], "claim": True})
        elif tk.number_supported(v, script_nums):
            out["supported"].append({"what": raw, "where": "script", "times": [], "claim": True})
        else:
            out["unsupported"].append({"what": raw, "kind": "money" if money else "number", "claim": True})
    # title ↔ thumbnail numbers must agree
    tn = [(v, m) for v, m, p, r in tk.numbers(title)]
    thn = [(v, m, r) for v, m, p, r in tk.numbers(text)]
    for v, m, raw in thn:
        same_kind = [x for x, mm in tn if mm == m]
        if m and same_kind and not any(tk.number_supported(v, [x]) for x in same_kind):
            out["findings"].append(_f("alignment", "high", "Thumbnail amount differs from the title",
                                      f"The thumbnail says {raw}, the title says {', '.join(r for _, mm, _, r in tk.numbers(title) if mm)}.",
                                      "Use the same amount in both, and make sure it is the one the video states.", el=raw))
    # picture ↔ frames of the finished video
    if shot_sigs:
        sig = thumbfeat.grid_sig(feat["_path"], mask_boxes=thumbfeat.text_line_boxes(feat))
        best = []
        for region in (None, "left", "right"):
            scored = []
            for s, ssig in shot_sigs:
                v = thumbfeat.grid_similarity(sig, ssig, region)
                if v is not None:
                    scored.append((v, s))
            scored.sort(key=lambda x: -x[0])
            for v, s in scored[:2]:
                if v >= 0.62 and all(abs(b["time"] - s["start"]) > 3 for b in best):
                    best.append({"time": s["start"], "end": s["end"], "similarity": v, "frame": s.get("key"), "region": region or "whole"})
        best.sort(key=lambda b: -b["similarity"])
        out["frameMatches"] = best[:4]
    # objects the local AI saw on the thumbnail → said in the narration / seen by the AI in the video's frames?
    if _ai_ok(ai_ans):
        objs = [o if isinstance(o, str) else (o or {}).get("label", "") for o in (ai_ans.get("objects") or [])][:6]
        frame_text = " ".join(" ".join([str((a.get("answer") or {}).get("description", ""))] +
                                       [str((o or {}).get("label", "")) for o in ((a.get("answer") or {}).get("objects") or []) if isinstance(o, dict)])
                              for a in ai_frames or [] if isinstance(a.get("answer"), dict))
        fidx = {tk.stem(w) for w in tk.content_words(frame_text)}
        for o in objs:
            ws = [tk.stem(w) for w in tk.content_words(o)]
            if not ws:
                continue
            hits = tk.find_term(idx, o) if has_video else []
            seen = any(w in fidx for w in ws)
            out["notes"].append({"object": o, "said": hits[:2], "seenInFrames": seen if ai_frames else None})
    # score
    n_claims = len(out["supported"]) + len(out["unsupported"])
    sup = len(out["supported"]) / n_claims if n_claims else None
    fm = out["frameMatches"][0]["similarity"] if out["frameMatches"] else None
    bad_claims = [u for u in out["unsupported"] if u.get("claim")]
    parts, w = [], []
    if sup is not None:
        parts.append(10 * sup); w.append(0.6)
    if fm is not None:
        parts.append(min(10, 10 * (fm - 0.5) / 0.35)); w.append(0.25)
    elif shot_sigs:
        parts.append(5.0); w.append(0.15)            # designed thumbnails rarely match a frame exactly — mildly neutral
    tw_ = set(tk.stem(x) for x in tk.content_words(text))
    ti_ = set(tk.stem(x) for x in tk.content_words(title))
    if tw_ and ti_:
        ov = len(tw_ & ti_) / len(tw_)
        parts.append(10 - 6 * max(0, ov - 0.5) / 0.5); w.append(0.15)   # repeating the whole title wastes the thumbnail
        out["titleOverlap"] = round(ov, 2)
    score = sum(p * x for p, x in zip(parts, w)) / sum(w) if w else None
    if bad_claims:
        score = min(score if score is not None else 10, 4.0)
    out["score"] = None if score is None else round(max(0, min(10, score)), 1)
    out["assessed"] = {"narration": has_video, "frames": bool(shot_sigs), "script": bool((script or "").strip())}
    for u in bad_claims:
        out["findings"].append(_f("alignment", "high", f"Claim not found in the video: {u['what']}",
                                  f"“{u['what']}” on the thumbnail isn't said in the narration{' or written in the script' if script else ''}.",
                                  "Only show amounts and facts the video actually states — or add them to the video.", el=u["what"]))
    plain = [u for u in out["unsupported"] if not u.get("claim")]
    if has_video and cws and len(plain) / len(cws) > 0.6:
        out["findings"].append(_f("alignment", "medium", "Most thumbnail words never come up in the video",
                                  "Not said in the narration: " + ", ".join(u["what"] for u in plain[:8]) + ".",
                                  "Make sure the thumbnail's promise is shown or explained in the video.", el=", ".join(u["what"] for u in plain[:5])))
    return out


def _f(category, severity, title, explanation, suggestion="", el=None, confidence="medium"):
    return {"category": category, "severity": severity, "title": title, "explanation": explanation, "suggestion": suggestion,
            "element": el, "confidence": confidence}


# ---------------------------------------------------------------- design checks → component scores + findings
def design(feat, ai_ans=None):
    F = []
    t = feat.get("text") or {}
    # clarity
    fs = feat.get("focalShare") or 0
    ed = feat.get("edgeDensity") or 0
    sh = feat.get("sharpness") or 0
    clar = 10.0
    if fs < 0.3:
        clar -= 2.5
        F.append(_f("design", "medium", "No single clear focal point", f"Attention is spread out: the main area holds {fs:.0%} of the visual weight.",
                    "Make one subject (a face or one object) clearly bigger and brighter than everything else."))
    if ed > 0.5:
        clar -= min(3, (ed - 0.5) * 15)
        F.append(_f("design", "medium" if ed > 0.6 else "low", "Busy / cluttered image", f"Edge density {ed:.2f} — many small details compete for attention.",
                    "Simplify the background (blur, darken or crop it) so the subject and text stand out."))
    if sh < 0.08:
        clar -= 2
        F.append(_f("design", "medium", "Soft or blurry image", f"Sharpness index {sh:.2f} is low.", "Export at 1280×720 from a sharp source; avoid upscaling small images."))
    if _ai_ok(ai_ans):
        c = _ai_num(ai_ans, "clutter")
        if c and c >= 4:
            clar -= 1
        defects = [d for d in (ai_ans.get("visual_defects") or []) if isinstance(d, str) and d.strip() and not re.search(r"\bnone\b|no (visible )?defects?", d, re.I)
                   and not re.search(r"\b(text|word|words|letters?|title|caption|font)\b", d, re.I)]     # thumbnail text is intentional
        if defects:
            clar -= 1.5
            F.append(_f("design", "medium", "Possible visual defect (local AI)", "; ".join(defects[:3]),
                        "Zoom in and check faces, hands and objects; fix or regenerate the image if it really looks wrong.", confidence="low"))
    if (feat.get("width") or 0) < 1280 or abs((feat.get("aspect") or 1.78) - 16 / 9) > 0.03:
        F.append(_f("design", "low", "Size / shape", f"{feat.get('width')}×{feat.get('height')} — YouTube recommends 1280×720 (16:9).",
                    "Export at 1280×720, 16:9."))
        clar -= 0.5
    # colour & contrast
    col = 10.0
    c, b, cf = feat.get("contrast") or 0, feat.get("brightness") or 0, feat.get("colorfulness") or 0
    if c < 0.17:
        col -= 3
        F.append(_f("design", "medium", "Low contrast", f"Contrast {c:.2f}: the picture looks flat and will fade at small sizes.", "Increase contrast; separate subject from background with light or colour."))
    if b < 0.22:
        col -= 2
        F.append(_f("design", "medium", "Too dark", f"Brightness {b:.2f}.", "Brighten the subject; dark thumbnails disappear in dark mode."))
    elif b > 0.8:
        col -= 1.5
        F.append(_f("design", "low", "Very bright / washed out", f"Brightness {b:.2f}.", "Bring back some depth and colour."))
    if cf < 0.25:
        col -= 1.5
        F.append(_f("design", "low", "Muted colours", f"Colourfulness {cf:.2f}.", "Add one strong accent colour for the subject or the key word."))
    # text
    txt = None
    if t.get("words"):
        txt = 10.0
        mob = t.get("mobile_small")
        if mob is not None and mob < 0.8:
            txt -= 4 * (1 - mob) / 0.8 + 1
            F.append(_f("design", "high" if mob < 0.5 else "medium", "Text hard to read on phones",
                        f"Shrunk to 168×94 (suggested-videos size) only {mob:.0%} of the words could still be read" +
                        (f" (“{t.get('mobileText_small')}”)." if t.get("mobileText_small") else "."),
                        "Fewer, bigger words; thick font with a dark outline or shadow.", el=t["text"]))
        busy = (feat.get("edgeDensity") or 0) > 0.25 or (t.get("minContrast") or 99) < 4.5 or (feat.get("contrast") or 1) < 0.17
        if t.get("lowConf") and busy:
            txt -= 2.5
            F.append(_f("design", "high" if len(t["lowConf"]) >= len(t["lines"]) / 2 else "medium", "Text is hard to read even at full size",
                        "The text reader could only partly read: “" + "; ".join(t["lowConf"][:3]) + "” — the letters blend into the picture behind them.",
                        "Put the text on a calm area or a solid band, use a thick font with a dark outline, and raise the contrast.", el="; ".join(t["lowConf"][:3])))
        if t["words"] > 8:
            txt -= min(3, (t["words"] - 8) * 0.5)
            F.append(_f("design", "medium" if t["words"] > 10 else "low", "Too many words", f"{t['words']} words on the thumbnail.",
                        "Cut to the 3–5 words that carry the hook; let the title say the rest.", el=t["text"]))
        if (t.get("maxHeight") or 1) < 0.08:
            txt -= 2
            F.append(_f("design", "medium", "Text is small", f"The biggest text line is {t['maxHeight']:.0%} of the image height.", "Make the main words at least ~12 % of the height."))
        mc = t.get("minContrast")
        if mc is not None and mc < 3:
            txt -= 2
            F.append(_f("design", "medium", "Text blends into the background", f"Lowest text contrast ratio {mc:.1f}:1.", "Add an outline, shadow or solid band behind the text."))
        if t.get("inBadge"):
            txt -= 1.5
            F.append(_f("design", "medium", "Text under the video-length badge", "YouTube puts the video length in the bottom-right corner, over: “" + "; ".join(t["inBadge"]) + "”.",
                        "Move the text away from the bottom-right corner.", el="; ".join(t["inBadge"])))
        if t.get("coversFace"):
            txt -= 1
            F.append(_f("design", "low", "Text covers a face", "A text box overlaps a detected face.", "Move the text so the face stays clear."))
        for s in t.get("spelling") or []:
            txt -= 2.5
            alts = " / ".join(s.get("alternatives") or [s["fix"]])
            F.append(_f("design", "high", f"Spelling: “{s['word']}”", f"Read the same way in three separate passes: “{s['word']}” — did you mean {alts}?",
                        f"Correct the word ({alts}).", el=s["word"]))
    return {"clarity": round(max(0, clar), 1), "colour": round(max(0, col), 1), "text": None if txt is None else round(max(0, txt), 1)}, F


def curiosity(feat, ai_ans):
    t = ((feat.get("text") or {}).get("text") or "") + " " + ((feat.get("text") or {}).get("rawText") or "")
    t = t.strip()
    s = 4.0
    s += min(3, 1.5 * len(CURIOSITY.findall(t)))
    if TWIST.search(t) or re.search(r"\.\.|…", t):
        s += 1.5
    if re.search(r"\d", t):
        s += 1
    if re.search(r"[?!]", t):
        s += 0.5
    if _ai_ok(ai_ans) and _ai_num(ai_ans, "curiosity"):
        s = 0.5 * s + 0.5 * (2 * _ai_num(ai_ans, "curiosity"))
    if not t and not _ai_ok(ai_ans):
        return None
    return round(max(0, min(10, s)), 1)


def niche_fit(vec, model):
    if not model:
        return None, []
    detail, scores = [], []
    for k, e in model["features"].items():
        if vec.get(k) is None:
            continue
        sc, info = _feature_score(vec[k], e["topValues"], e["binary"])
        if sc is None:
            continue
        wt = 1.0 + 2.0 * min(abs(e.get("rho") or 0), 0.4)        # features that go with views here count more
        scores.append((sc, wt))
        detail.append({"feature": k, "label": e["label"], "mine": vec[k], "score": sc, "unit": e["unit"], **(info or {}), "rho": e.get("rho")})
    if not scores:
        return None, detail
    return round(sum(s * w for s, w in scores) / sum(w for _, w in scores), 1), detail


# ---------------------------------------------------------------- text suggestions
TEXT_PROMPT = """Video title: "{title}"
What the video's opening says: "{hook}"
Facts and numbers the video states: {facts}
Current thumbnail text: "{current}"
Thumbnail text styles that top videos in this niche use (patterns only — do NOT copy them): {styles}
Write 8 alternative thumbnail texts for THIS video. Each must be 2–5 words, readable at phone size, create curiosity,
complement the title instead of repeating it, and only claim what the video states.
Reply with JSON only: {{"options": [{{"text": "...", "why": "why it may attract attention"}}]}}"""


def check_text(cand, title, segs, script, comp_texts, idx=None, spell=None):
    """Evaluates one candidate thumbnail text. Returns dict with checks and a short verdict."""
    idx = idx if idx is not None else tk.seg_index(segs)
    vocab = {tk.norm(w) for w in tk.words(title + " " + (script or "") + " " + " ".join(s.get("text", "") for s in segs))}
    typos = [w for w in re.findall(r"[A-Za-z']{3,}", cand) if spell and w.lower().strip("'") not in spell and tk.norm(w) not in vocab
             and len(__import__("analyzer.textfix", fromlist=["x"]).segment(w.upper())) < 2]
    words_ = cand.split()
    cw = tk.content_words(cand)
    stems = {tk.stem(w) for w in cw}
    ti = {tk.stem(w) for w in tk.content_words(title)}
    rep = len(stems & ti) / len(stems) if stems else 0
    unsupported = []
    snums = tk.spoken_numbers(" ".join(s.get("text", "") for s in segs) + " " + (script or ""))
    for v, money, p, raw in tk.numbers(cand):
        if not tk.number_supported(v, snums):
            unsupported.append(raw)
    times = []
    for w in cw:
        if re.fullmatch(r"[\d$.,%]+", w):
            continue
        h = tk.find_term(idx, w)
        if h:
            times.append({"word": w, "time": h[0]})
    plain = [w for w in cw if not re.fullmatch(r"[\d$.,%]+", w)]
    found = {x["word"] for x in times}
    in_script = {tk.stem(w) for w in tk.content_words(script or "")}
    not_in_video = [w for w in plain if w not in found and tk.stem(w) not in in_script and tk.stem(w) not in ti]
    close = None
    for ct in comp_texts:
        j = tk.jaccard({tk.stem(w) for w in tk.content_words(ct)}, stems)
        if j >= 0.75 and len(stems) >= 2:
            close = ct
            break
    sens = SENSATIONAL.findall(tk.benign(cand))
    curious = bool(CURIOSITY.search(cand) or TWIST.search(cand) or "..." in cand or "?" in cand)
    checks = {
        "words": len(words_), "readable": len(words_) <= 5 and len(cand) <= 32,
        "repeatsTitle": round(rep, 2), "curiosity": curious,
        "unsupportedNumbers": unsupported, "notInVideo": not_in_video, "saidAt": times[:3],
        "tooCloseToCompetitor": close, "sensational": sorted(set(s.lower() for s in sens)), "typos": typos,
    }
    ok = not unsupported and not close and checks["readable"] and rep < 0.8 and not typos
    why = []
    why.append("short enough to read on a phone" if checks["readable"] else f"{len(words_)} words — long for a phone")
    why.append("adds to the title instead of repeating it" if rep < 0.5 else "repeats the title" if rep >= 0.8 else "partly repeats the title")
    why.append("creates a question in the viewer's mind" if curious else "states a fact without a hook")
    if times:
        why.append("backed by the video at " + ", ".join(f"{tk.ts(x['time'])} (“{x['word']}”)" for x in times[:2]))
    if typos:
        why.append("✗ spelling: " + ", ".join(typos))
    if unsupported:
        why.append("⚠ number not stated in the video: " + ", ".join(unsupported))
    if not_in_video and segs:
        why.append("⚠ not mentioned in the video: " + ", ".join(not_in_video[:3]))
    if sens:
        why.append("⚠ sensational wording — make sure the video delivers it")
    if close:
        why.append(f"✗ too close to a competitor's text (“{close}”) — rejected")
    checks["ok"] = ok
    checks["explanation"] = "; ".join(why)
    return checks


def tighten(text, title, spelling=()):
    """Rule-based shorter version of the current text (typos fixed): keep the twist part, or drop words the title already says.
    Never cuts a phrase in the middle — returns None if it can't be shortened cleanly."""
    if not text:
        return None
    for s in spelling or []:
        text = re.sub(r"\b" + re.escape(s["word"]) + r"\b", s["fix"], text)
    ws = [w for w in text.split() if tk.norm(w) not in tk.FILLER]
    if len(ws) <= 5:
        out = " ".join(ws)
        return out if out.lower() != text.lower() else None
    m = re.split(r"\.\.\.|…|\bUNTIL\b|\bTHEN\b|[!?]", " ".join(ws), maxsplit=1, flags=re.I)
    if len(m) == 2 and 2 <= len(m[1].split()) <= 5:
        lead = "UNTIL " if re.search(r"\bUNTIL\b", " ".join(ws), re.I) and not re.match(r"\s*UNTIL\b", m[1], re.I) else ""
        return (lead + m[1].strip(" .!?")).strip() + ("!" if "!" in text else "")
    ti = {tk.stem(w) for w in tk.content_words(title)}
    keep = [w for w in ws if tk.stem(w) not in ti or re.search(r"\d", w)]
    if 2 <= len(keep) <= 5:
        return " ".join(keep)
    return None


_HEAD_OK = {"the", "a", "an", "one", "his", "her", "their", "no", "every", "only", "nobody", "why", "how", "what", "they", "he", "she", "everyone", "everybody", "nothing", "nobody"}


def video_phrases(segs, script, title, comp_texts, n=6):
    """Short phrases (2–5 words) taken from what the video itself says — every one is backed by the narration.
    Scored for distinctiveness, link to the title, and curiosity words; earlier in the video counts a bit more."""
    src = [(s.get("start", 0), s.get("text", "")) for s in segs] if segs else [(None, x) for x in re.split(r"(?<=[.!?])\s+", script or "")]
    text = " ".join(x for _, x in src)
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]
    common = {}
    for c in comp_texts:
        for w in tk.content_words(c):
            common[tk.stem(w)] = common.get(tk.stem(w), 0) + 1
    freq = {}
    for w in tk.content_words(text):
        freq[tk.stem(w)] = freq.get(tk.stem(w), 0) + 1
    ti = {tk.stem(w) for w in tk.content_words(title)}
    cands = {}
    for si, s in enumerate(sents):
        toks_ = re.findall(r"[A-Za-z][A-Za-z'’]*|\$?\d[\d,.]*|[,;:]", s)
        ws, bounds = [], {0}
        for x in toks_:
            if x in ",;:":
                bounds.add(len(ws))
                continue
            if tk.norm(x) in ("and", "but", "so", "then", "while", "when", "because"):
                bounds.add(len(ws))
                bounds.add(len(ws) + 1)
            ws.append(x)
        bounds.add(len(ws))
        for i in range(len(ws)):
            for L in range(2, 6):
                win = ws[i:i + L]
                if len(win) < L:
                    break
                first, last = tk.norm(win[0]), tk.norm(win[-1])
                if (first in tk.STOP and first not in _HEAD_OK) or last in tk.STOP or last in _HEAD_OK:
                    continue
                cw = [w for w in win if tk.norm(w) not in tk.STOP]
                if len(cw) < 2 and not any(re.search(r"\d", w) for w in win):
                    continue
                sc = 0.0
                for w in cw:
                    st_ = tk.stem(w)
                    sc += 1.0 + (1.5 if st_ in ti else 0) + (0.8 if freq.get(st_, 0) >= 2 else 0) - min(1.0, 0.2 * common.get(st_, 0))
                    if CURIOSITY.search(w):
                        sc += 1.5
                sc += 1.0 if any(re.search(r"\d", w) for w in win) else 0
                sc += 0.6 * (1 - si / max(1, len(sents)))         # earlier = closer to the hook
                sc += (1.0 if i in bounds else 0) + (1.0 if i + L in bounds else 0)    # a whole clause reads better than a fragment
                sc -= 0.5 * max(0, sum(1 for w in win[1:-1] if tk.norm(w) in tk.STOP) - 1)
                sc -= 0.35 * max(0, L - 3)
                ph = " ".join(win).upper().replace("’", "'")
                if ph not in cands or cands[ph] < sc:
                    cands[ph] = sc
    out = []
    for ph, sc in sorted(cands.items(), key=lambda x: -x[1]):
        stems = {tk.stem(w) for w in tk.content_words(ph)}
        if any(len(stems & {tk.stem(w) for w in tk.content_words(o)}) >= max(1, len(stems) - 1) for o in out):
            continue                                       # overlapping phrase already taken
        out.append(ph)
        if len(out) >= n:
            break
    return out


def suggestions(cur_text, title, report, script, comp_texts, model_text=None, hook="", spelling=(), spell=None, phrases=True):
    segs = (report or {}).get("transcript") or []
    idx = tk.seg_index(segs)
    cands = []
    t1 = tighten(cur_text, title, spelling)
    if t1:
        cands.append({"text": t1, "source": "Your text, shortened" + (" and corrected" if spelling else "")})
    elif spelling and cur_text:
        s0 = spelling[0]
        for alt in (s0.get("alternatives") or [s0["fix"]])[:2]:
            fixed = re.sub(r"\b" + re.escape(s0["word"]) + r"\b", alt, cur_text)
            for s in spelling[1:]:
                fixed = re.sub(r"\b" + re.escape(s["word"]) + r"\b", s["fix"], fixed)
            cands.append({"text": fixed, "source": "Your text, corrected"})
    if phrases:
        for ph in video_phrases(segs, script, title, comp_texts):
            cands.append({"text": ph, "source": "Phrase from your video's narration" if segs else "Phrase from your script"})
    if model_text:
        facts = sorted({r for v, m, p, r in tk.numbers(" ".join(s.get("text", "") for s in segs) + " " + (script or ""))})[:12]
        try:
            ans = ai.generate(model_text, TEXT_PROMPT.format(title=title.replace('"', "'"), hook=hook[:900].replace('"', "'"), facts=", ".join(facts) or "none",
                                                             current=(cur_text or "").replace('"', "'"),
                                                             styles="; ".join(f'"{c}"' for c in comp_texts[:8]) or "none"), timeout=300) or {}
            for o in (ans.get("options") or [])[:10]:
                if isinstance(o, dict) and str(o.get("text", "")).strip():
                    cands.append({"text": str(o["text"]).strip().upper()[:60], "source": f"Local AI ({model_text})", "aiWhy": str(o.get("why", ""))[:200]})
        except Exception:
            pass
    seen, out = set(), []
    for c in cands:
        k = c["text"].lower()
        if k in seen:
            continue
        seen.add(k)
        c["check"] = check_text(c["text"], title, segs, script, comp_texts, idx, spell)
        why = policy.lint(c["text"] + " " + c.get("aiWhy", ""))
        if why:
            continue
        out.append(c)
    out.sort(key=lambda c: (not c["check"]["ok"], c["check"]["notInVideo"] != [], -c["check"]["curiosity"], c["check"]["repeatsTitle"]))
    return out


# ---------------------------------------------------------------- policy (per thumbnail)
def policy_rows(feat, al, ai_ans, ctx, comp_matches, own, n_comp):
    S = policy.src
    text = ((feat.get("text") or {}).get("text") or "")
    rows = []
    dec = (ctx or {}).get("decisions") or {}
    # 1 reused
    if dec.get("ypp") == "reused":
        st_, exp = "YouTube-Confirmed Violation", "You reported a YPP rejection for reused content."
    elif comp_matches:
        st_ = "Needs Human Review"
        exp = "Looks almost identical to: " + "; ".join(f"“{m['title']}” ({m['channel']}, {m['distance']} bits apart)" for m in comp_matches[:3]) + \
              ". Visual similarity is not proof of copying — confirm the image is yours or licensed."
    elif n_comp:
        st_, exp = "No Issue Detected", f"Compared with {n_comp} reference-channel thumbnails: no near-identical image. (Not a check against the whole web.)"
    else:
        st_, exp = "Not Assessed", "No reference-channel thumbnails were downloaded to compare with."
    rows.append(_prow("Reused Content", "Copied thumbnail or assets", st_, S("monetization", "thumbs"), exp,
                      ["Use your own image or licensed assets; keep the licence."] if st_ == "Needs Human Review" else [],
                      [] if n_comp else ["Reference channels with downloaded thumbnails."]))
    # 2 repetitive / mass-produced (across your uploads)
    if own is None:
        rows.append(_prow("Repetitive / Mass-Produced", "Same thumbnail over and over across your uploads", "Not Assessed", S("monetization"),
                          "Needs your own channel's pack (select it as “Your channel” on the Video Analyzer inputs).", [], ["Your own channel pack."]))
    else:
        near = own.get("near") or []
        if len(near) >= 3:
            st_ = "Needs Human Review"
            exp = f"Near-identical to {len(near)} of your earlier thumbnails (same picture and wording): " + "; ".join(f"“{n['title']}”" for n in near[:3]) + "."
        else:
            st_ = "No Issue Detected"
            exp = f"Compared with {own.get('compared', 0)} of your earlier thumbnails. A consistent style (same font, colours, layout) is branding, not repetitive content."
        rows.append(_prow("Repetitive / Mass-Produced", "Same thumbnail over and over across your uploads", st_, S("monetization"), exp,
                          ["Give each video its own picture and wording; keep the brand style."] if st_ != "No Issue Detected" else []))
    # 3 generic
    cws = tk.content_words(text)
    if al["assessed"]["narration"] and cws and not al["supported"] and not al["frameMatches"]:
        st_, exp = "Needs Human Review", "Nothing on this thumbnail (words or picture) could be connected to this video's content — it could fit any video."
    elif al["assessed"]["narration"] or al["assessed"]["frames"]:
        st_, exp = "No Issue Detected", "The thumbnail connects to this video's own content (see Alignment)."
    else:
        st_, exp = "Not Assessed", "Run the Video Analyzer on this project first (narration and frames are needed)."
    rows.append(_prow("Generic or Repetitive", "Generic thumbnail with no link to this video", st_, S("monetization"), exp,
                      ["Show something specific to this video: its subject, a key moment or a stated fact."] if st_ == "Needs Human Review" else []))
    # 4 unsatisfying / off-putting (shock imagery, deceptive)
    graphic = (ai_ans or {}).get("shocking_or_graphic") if _ai_ok(ai_ans) else None
    sens = sorted(set(m.lower() for m in SENSATIONAL.findall(tk.benign(text))))
    bad_claims = [u["what"] for u in al["unsupported"] if u.get("claim")]
    if graphic == "strong":
        st_, exp = "Potential Violation", "The local AI describes the image as strongly shocking or graphic. YouTube's thumbnail policy doesn't allow violence meant to shock or graphic gore."
    elif graphic == "mild" or sens or bad_claims:
        st_ = "Needs Human Review"
        exp = "; ".join(x for x in [("Mildly shocking imagery (local AI)" if graphic == "mild" else ""), ("Sensational words: " + ", ".join(sens)) if sens else "",
                                    ("Claims not found in the video: " + ", ".join(bad_claims)) if bad_claims else ""] if x) + "."
    elif _ai_ok(ai_ans) or text:
        st_, exp = "No Issue Detected", "No shock imagery or deceptive claim found."
    else:
        st_, exp = "Not Assessed", "No text and no local AI look at the image."
    rows.append(_prow("Unsatisfying or Off-Putting", "Shock imagery or deceptive promise", st_, S("thumbs", "monetization"), exp,
                      ["Keep the image non-graphic; only promise what the video shows."] if st_ in ("Potential Violation", "Needs Human Review") else []))
    # 5 other: misleading, AI realism disclosure, impersonation
    subs = []
    if bad_claims:
        subs.append(("Misleading thumbnail", "Needs Human Review", "Shows claims the video doesn't state: " + ", ".join(bad_claims) + ".", S("thumbs", "spam")))
    elif al["assessed"]["narration"]:
        subs.append(("Misleading thumbnail", "No Issue Detected", "Words and numbers on the thumbnail are stated in the video.", S("thumbs", "spam")))
    else:
        subs.append(("Misleading thumbnail", "Not Assessed", "Needs the video's narration (run the Video Analyzer).", S("thumbs", "spam")))
    realistic_ai = _ai_ok(ai_ans) and str(ai_ans.get("looks_ai_generated", "")).lower() == "yes" and ai_ans.get("photorealistic") is True
    if realistic_ai or (ctx or {}).get("aiVisuals") == "realistic":
        subs.append(("Realistic AI imagery", "Needs Human Review",
                     "Realistic-looking AI imagery: if the video itself contains realistic altered or synthetic content, use the disclosure setting in YouTube Studio. "
                     "Don't present AI images as real photos of real events.", S("synthetic")))
    subs.append(("Impersonation", "Not Assessed", "The tool can't verify identities or logos; check you don't imply a person, brand or channel endorses you.", S("cg")))
    worst = min((s[1] for s in subs), key=lambda s: policy.RANK[s])
    r = _prow("Other Monetization / Community Guidelines", "Misleading thumbnail & other concerns", worst, S("monetization", "cg", "thumbs"),
              "Worst result of the sub-checks below.", [])
    r["subChecks"] = [{"title": s[0], "status": s[1], "explanation": s[2], "sources": s[3]} for s in subs]
    rows.append(r)
    # ad suitability (separate from YPP)
    vul = sorted(set(m.lower() if isinstance(m, str) else m[0].lower() for m in VULGAR.findall(text)))
    if graphic in ("mild", "strong") or vul or sens:
        st_ = "Needs Human Review"
        exp = "; ".join(x for x in [f"Shocking/graphic look ({graphic})" if graphic in ("mild", "strong") else "", ("Crude words: " + ", ".join(vul)) if vul else "",
                                    ("Sensational words: " + ", ".join(sens)) if sens else ""] if x) + ". Shocking thumbnails are a common reason for limited ads."
    else:
        st_, exp = ("No Issue Detected", "No crude language or shocking imagery found.") if (text or _ai_ok(ai_ans)) else ("Not Assessed", "Nothing to check (no text, no AI look).")
    ad = [_prow("Ad suitability", "Advertiser-friendly guidelines", st_, S("afg"), exp, ["Use a non-graphic image and neutral wording for full ads."] if st_ == "Needs Human Review" else [])]
    # copyright
    from .ocr import WATERMARKS
    low = (text + " " + " ".join(l.get("raw", "") for l in ((feat.get("text") or {}).get("lines") or []))).lower()
    wm = [w for w in WATERMARKS if w in low.replace(" ", "") or w in low]
    cr = []
    if wm:
        cr.append(_prow("Copyright", "Stock watermark on the thumbnail", "Potential Violation", S("fair_use_faq"),
                        "Watermark text read on the image: " + ", ".join(wm) + " — usually an unlicensed preview image.", ["Use the licensed, watermark-free file."]))
    if comp_matches:
        cr.append(_prow("Copyright", "Image matches another channel's thumbnail", "Needs Human Review", S("fair_use_faq"),
                        "Near-identical to another channel's thumbnail (see Reused Content). Ownership can't be confirmed by the tool.", ["Confirm you own or licensed the image."]))
    cr.append(_prow("Copyright", "Ownership of images, fonts and logos", "Not Assessed", S("fair_use_faq"),
                    "The tool can't verify who owns the pictures, fonts or logos used. Credits or disclaimers don't make use fair automatically.", [],
                    ["Licences/permissions for every image and font used."]))
    glog = []
    for r_ in rows + ad + cr:
        r_["corrections"] = policy.clean_advice(r_["corrections"], glog)
    return {"rows": rows, "adRows": ad, "copyrightRows": cr}


def _prow(group, title, status, sources, explanation, corrections=(), missing=()):
    return {"group": group, "title": title, "status": status, "sources": sources, "explanation": explanation,
            "corrections": list(corrections), "missing": list(missing)}


def worst_status(P):
    return min((r["status"] for r in P["rows"] + P["adRows"] + P["copyrightRows"]), key=lambda s: policy.RANK[s])


# ---------------------------------------------------------------- phash helpers
def hamming(a, b):
    return popcount64(int(a) ^ int(b))


def same_layout(a, b):
    """Perceptual hashes can collide for thumbnails made from the same template; the colour layout must match too."""
    ga, gb = a.get("grid"), b.get("grid")
    if not ga or not gb or len(ga) != len(gb):
        return True
    import numpy as np
    x, y = np.array(ga, dtype=np.float32), np.array(gb, dtype=np.float32)
    return float(np.abs(x - y).mean()) <= 0.06


# ---------------------------------------------------------------- the whole analysis
def analyse(project, options, report, comp, own, ai_answers, ai_frames, shot_sigs, model_text=None):
    from .ocr import _spellchecker
    spell = _spellchecker()
    """options: [{id, name, path, feat}] (features already measured). comp: {"rows": [...], "model": niche model} or None.
    own: [{title, phash, text}] or None. ai_answers: {option id: answer}. Returns the report dict."""
    title = project.get("title") or ""
    script = project.get("script") or ""
    ctx = project.get("ctx") or {}
    model = (comp or {}).get("model")
    comp_rows = (comp or {}).get("rows") or []
    comp_texts = [r["text"] for r in sorted(comp_rows, key=lambda r: -r["outlier"]) if r.get("text")]
    segs = (report or {}).get("transcript") or []
    hook = " ".join(s["text"] for s in segs if s.get("start", 0) < 60)
    res = []
    for o in options:
        f = o["feat"]
        f["_path"] = o["path"]
        a = ai_answers.get(o["id"])
        vec = vector(f, title)
        comps, F = design(f, a)
        al = alignment(f, title, script, report, shot_sigs, a, ai_frames)
        F += al["findings"]
        nf, nf_detail = niche_fit(vec, model)
        cur = curiosity(f, a)
        comps.update({"niche": nf, "alignment": al["score"], "curiosity": cur})
        if comps["text"] is None:              # no text: judge by whether top performers in this niche use text
            e = (model or {}).get("features", {}).get("hasText")
            comps["text"] = round(10 * (1 - e["topShare"]), 1) if e else None
            if e and e["topShare"] >= 0.7:
                F.append(_f("design", "low", "No text on the thumbnail", f"{e['topShare']:.0%} of this niche's top performers use text.",
                            "Consider 2–4 big words that add to the title."))
        # reuse: near-identical competitor thumbnails
        matches = []
        for r in comp_rows:
            if r.get("phash"):
                d = hamming(f["phash"], r["phash"])
                if d <= 6 and same_layout(f, r):
                    matches.append({"title": r["title"], "channel": r["channel"], "videoId": r["videoId"], "distance": d})
        own_info = None
        if own is not None:
            near = [x for x in own if x.get("phash") and hamming(f["phash"], x["phash"]) <= 6 and same_layout(f, x) and
                    tk.jaccard(set(tk.content_words(x.get("text") or "")), set(tk.content_words((f.get("text") or {}).get("text") or ""))) >= 0.6]
            own_info = {"near": near, "compared": len(own)}
        P = policy_rows(f, al, a, ctx, matches, own_info, sum(1 for r in comp_rows if r.get("phash")))
        worst = worst_status(P)
        w = [(comps[k], wt) for k, _, wt in COMP if comps.get(k) is not None]
        comps = {k: (None if v is None else round(float(v), 1)) for k, v in comps.items()}
        w = [(comps[k], wt) for k, _, wt in COMP if comps.get(k) is not None]
        overall = round(float(sum(s * wt for s, wt in w) / sum(wt for _, wt in w)), 1) if w else None
        sugg = suggestions((f.get("text") or {}).get("text"), title, report, script, comp_texts, None, hook,
                           (f.get("text") or {}).get("spelling") or [], spell, phrases=False)
        res.append({"id": o["id"], "name": o["name"], "selected": bool(o.get("selected")), "overall": overall, "components": comps,
                    "features": {k: v for k, v in f.items() if k != "_path"}, "vector": vec, "nicheDetail": nf_detail, "alignment": {k: v for k, v in al.items() if k != "findings"},
                    "findings": sorted(F, key=lambda x: {"high": 0, "medium": 1, "low": 2}[x["severity"]]), "policy": P, "worstStatus": worst,
                    "ai": a, "compMatches": matches, "suggestions": sugg})
    rank(res)
    return res


def shared_suggestions(project, report, comp, res, model_text=None):
    """New thumbnail texts for this video (same for every option): phrases from the narration + local AI ideas, all checked."""
    from .ocr import _spellchecker
    title, script = project.get("title") or "", project.get("script") or ""
    comp_rows = (comp or {}).get("rows") or []
    comp_texts = [r["text"] for r in sorted(comp_rows, key=lambda r: -r["outlier"]) if r.get("text")]
    segs = (report or {}).get("transcript") or []
    hook = " ".join(s["text"] for s in segs if s.get("start", 0) < 60)
    best = (res or [{}])[0]
    cur = ((best.get("features") or {}).get("text") or {}).get("text")
    out = suggestions(cur, title, report, script, comp_texts, model_text, hook, spell=_spellchecker())
    mine = {((r.get("features") or {}).get("text") or {}).get("text", "").lower() for r in res}
    return [s for s in out if s["text"].lower() not in mine]


def rank(res):
    res.sort(key=lambda r: -(r["overall"] or 0))
    for i, r in enumerate(res):
        r["rank"] = i + 1
        blockers = []
        if r["worstStatus"] in ("Potential Violation", "YouTube-Confirmed Violation"):
            blockers.append(f"policy: {r['worstStatus']}")
        if (r["overall"] or 0) < 6.0:
            blockers.append(f"overall score {r['overall']} is below 6.0")
        if r["components"].get("alignment") is not None and r["components"]["alignment"] < 4:
            blockers.append("doesn't match the video well enough")
        if any(f["severity"] == "high" and f["category"] == "design" and f["title"].startswith("Spelling") for f in r["findings"]):
            blockers.append("spelling mistake on the thumbnail")
        r["blockers"] = blockers
        r["eligible"] = not blockers
    for a, b in zip(res, res[1:]):
        diffs = []
        for k, label, _ in COMP:
            x, y = a["components"].get(k), b["components"].get(k)
            if x is not None and y is not None and x - y >= 0.5:
                diffs.append((x - y, label, x, y))
        diffs.sort(reverse=True)
        a["aboveNext"] = [f"{label}: {x} vs {y}" for _, label, x, y in diffs[:3]]
        wd = []
        for k, label, _ in COMP:
            x, y = a["components"].get(k), b["components"].get(k)
            if x is not None and y is not None and y - x >= 0.5:
                wd.append(f"{label}: {y} vs {x}")
        b["belowPrev"] = wd[:3]


def verdict(res):
    ok = [r for r in res if r["eligible"]]
    if not ok:
        return {"recommended": None, "text": "None of these thumbnails is recommended. Create new options or revise the existing ones.",
                "why": sorted({b for r in res for b in r["blockers"]})}
    best = ok[0]
    sel = next((r for r in res if r["selected"]), None)
    why = [f"Highest estimated assessment score among the options that passed every check ({best['overall']}/10)."]
    why += [f"Better than #{best['rank'] + 1} on " + "; ".join(best.get("aboveNext") or [])] if best.get("aboveNext") else []
    out = {"recommended": best["id"], "text": f"Recommended: {best['name']}", "why": why}
    if sel and sel["id"] != best["id"]:
        out["selectedNote"] = (f"Your pick ({sel['name']}) ranks #{sel['rank']}" + (": " + "; ".join(sel["blockers"]) if sel["blockers"] else "") +
                               ". Both went through the same policy checks.")
    return out
