"""Description Analyzer (Phase 2, page 3).

Checks one description against the finished video (narration with timestamps from the Video Analyzer), the title,
script, thumbnail and the reference channels' descriptions. Every correction shows the exact wording, the problem
and a fixed version; the revised description is assembled from YOUR text with only the fixes applied, plus verified
chapters and only those disclosures you confirm are true. Nothing is invented: no sources, permissions, sponsors
or timestamps the tool can't back up."""
from __future__ import annotations

import re
import statistics as st

from . import ai, benchmark, policy, textkit as tk
from .benchmark import _q, _spearman

URL = re.compile(r"https?://\S+|www\.\S+|\b[\w-]+\.(?:com|net|org|io|ly|gg|me|co|tv|link|to)(?:/\S*)?\b", re.I)
TS_LINE = re.compile(r"^\s*[\(\[]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\)\]]?\s*[-–—:|.]?\s*(.+?)\s*$")
TS_END = re.compile(r"^\s*(.+?)\s*[-–—:|]?\s*[\(\[]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\)\]]?\s*$")
HASHTAG = re.compile(r"(?<![\w&])#([^\W_][\w]*)")
CTA = re.compile(r"\b(subscribe|like (this|the) video|hit the (bell|like)|turn on notifications|comment below|let me know in the comments|share (this|it)|"
                 r"watch next|join (the|our|this) (channel|membership)|support (the|this) channel|patreon|buy me a coffee)\b", re.I)
SOURCES = re.compile(r"\b(sources?|references?|credits?|footage|images? (from|by|courtesy)|music( by|:)|licensed|courtesy of|via|archive|bibliography|further reading)\b", re.I)
SHORTENER = re.compile(r"\b(bit\.ly|tinyurl\.com|t\.co|goo\.gl|ow\.ly|is\.gd|buff\.ly|cutt\.ly|rebrand\.ly|shorturl\.at|rb\.gy|tiny\.cc)\b", re.I)
AFFILIATE = re.compile(r"\b(amzn\.to|amazon\.[a-z.]+/[^ ]*tag=|[?&](tag|ref|aff|affiliate|aff_id)=|affiliate link|commission|sponsored by|this video is sponsored|"
                       r"paid partnership|use (my )?code\b|promo code|discount code)\b", re.I)
SUSPICIOUS = re.compile(r"\b(free download|crack(ed)?|keygen|mod apk|hack(ed)? (account|tool)|free (v-?bucks|robux|gift ?cards?)|giveaway winner|"
                        r"double your money|guaranteed (profit|returns))\b", re.I)
DISCLAIMER = re.compile(r"\b(no copyright intended|copyright disclaimer|fair use|i do not own|all rights (go|belong) to|under section 107|"
                        r"not my (music|footage|content))\b", re.I)
MANIPULATIVE = re.compile(r"\b(you won'?t believe|shocking|gone wrong|100% (real|true|guaranteed)|not clickbait|must watch|will blow your mind|"
                          r"doctors hate|banned video|they don'?t want you to know)\b", re.I)
CONFUSIONS = [
    (r"\balot\b", "a lot"), (r"\b(could|would|should|must) of\b", r"\1 have"), (r"\birregardless\b", "regardless"),
    (r"\b(more|less|better|worse|rather|bigger|smaller|older|younger|faster|slower) then\b", r"\1 than"),
    (r"\bits (a|an|the|not|been|time|never|always|all|just|only|also|hard|easy|over|true|like)\b", r"it's \1"),
    (r"\byour welcome\b", "you're welcome"), (r"\bdefinately\b", "definitely"), (r"\buntill\b", "until"), (r"\brecieve", "receive"),
    (r"\bseperat", "separat"), (r"\boccured\b", "occurred"), (r"\bthier\b", "their"), (r"\bwich\b", "which"), (r"\bbecuase\b", "because"),
]
AN_EXCEPT_CONS = ("one", "once", "uni", "use", "usu", "uti", "eu", "ewe", "user", "u-", "ufo", "ura")
A_EXCEPT_VOW = ("hour", "honest", "honou", "honor", "heir")
CHAPTER_MIN = 10


# ---------------------------------------------------------------- parsing
def split_lines(text):
    return (text or "").replace("\r", "").split("\n")


def line_kind(l):
    s = l.strip()
    if not s:
        return "blank"
    if TS_LINE.match(s) or (TS_END.match(s) and len(s) < 90):
        return "chapter"
    if all(w.startswith("#") for w in s.split()):
        return "hashtags"
    if URL.fullmatch(s) or (URL.search(s) and len(URL.sub("", s).split()) <= 4):
        return "link"
    if re.fullmatch(r"[^\w]*[A-Z][A-Za-z &/'-]{1,40}:?[^\w]*", s) and len(s.split()) <= 5 and not s.endswith("."):
        return "heading"
    if s.count(",") >= 7 and len(s.split()) / (s.count(",") + 1) <= 3.2 and not re.search(r"[.!?]$", s):
        return "keyword_list"
    return "text"


def prose(text):
    """The description's own sentences: drops chapter lines, link lines, hashtags, keyword lists and the Sources/Credits section
    (citations are not claims about the video)."""
    out, in_src = [], False
    for l in split_lines(text):
        s = l.strip()
        k = line_kind(l)
        if not s:
            in_src = False
            continue
        if re.match(r"^(sources?|references?|credits?|music|footage|images?|bibliography|further reading)\b\s*[:\-–]?", s, re.I):
            in_src = True
            continue
        if in_src or k in ("chapter", "link", "hashtags", "keyword_list"):
            continue
        if k == "heading" and re.match(r"^(chapters?|timestamps?|timeline|contents)\b", s, re.I):
            continue
        out.append(URL.sub(" ", HASHTAG.sub(" ", s)))
    return "\n".join(out)


def parse_chapters(text):
    out = []
    for n, l in enumerate(split_lines(text)):
        s = l.strip()
        m = TS_LINE.match(s)
        if m:
            out.append({"line": n, "time": tk.parse_ts(m.group(1)), "raw": m.group(1), "title": m.group(2).strip(" -–—|:")})
            continue
        m = TS_END.match(s)
        if m and len(s) < 90:
            out.append({"line": n, "time": tk.parse_ts(m.group(2)), "raw": m.group(2), "title": m.group(1).strip(" -–—|:")})
    return out


# ---------------------------------------------------------------- language
def _sentences_with_pos(line):
    return [(m.start(), m.group(0)) for m in re.finditer(r"[^.!?]+[.!?]*", line)]


def language(text, vocab, spell):
    issues = []
    total_words = 0
    for n, line in enumerate(split_lines(text)):
        kind = line_kind(line)
        if kind in ("blank", "chapter", "hashtags", "link", "keyword_list"):
            continue
        clean = URL.sub(" ", line)
        clean = HASHTAG.sub(" ", clean)
        total_words += len(clean.split())

        def add(sev, snippet, problem, fix, auto=True):
            issues.append({"section": "language", "severity": sev, "line": n + 1, "text": snippet, "problem": problem, "fix": fix, "auto": auto})
        handled = set()
        for pat, rep in CONFUSIONS:
            for m in re.finditer(pat, clean, re.I):
                handled.update(w.lower() for w in m.group(0).split())
                fixed = re.sub(pat, rep, m.group(0), flags=re.I)
                if m.group(0)[0].isupper():
                    fixed = fixed[0].upper() + fixed[1:]
                add("medium", m.group(0), "Common mistake", fixed)
        for m in re.finditer(r"\b(\w+)\s+\1\b", clean, re.I):
            if m.group(1).lower() not in ("that", "had", "is", "ha", "bye", "no", "very"):
                add("medium", m.group(0), "Word repeated", m.group(1))
        for m in re.finditer(r"\b(a|an)\s+([A-Za-z]+)", clean):
            art, w = m.group(1), m.group(2).lower()
            if art.lower() == "a" and w[0] in "aeiou" and not w.startswith(AN_EXCEPT_CONS):
                add("medium", m.group(0), "Use “an” before a vowel sound", ("An" if art[0].isupper() else "an") + " " + m.group(2))
            elif art.lower() == "an" and w[0] not in "aeiou" and not w.startswith(A_EXCEPT_VOW):
                add("medium", m.group(0), "Use “a” before a consonant sound", ("A" if art[0].isupper() else "a") + " " + m.group(2))
        for m in re.finditer(r"(?<=\s)i(?=\s|'m|'ve|'ll|'d)", clean):
            add("low", "i", "Capitalise “I”", "I")
        for m in re.finditer(r"\s+([,.!?;:])(?!\d)", clean):
            add("low", m.group(0), "Space before punctuation", m.group(1))
        for m in re.finditer(r"([a-z]{2,})([,;])([A-Za-z]{2,})", clean):
            add("low", m.group(0), "Missing space after punctuation", f"{m.group(1)}{m.group(2)} {m.group(3)}")
        for m in re.finditer(r"[!?]{2,}", clean):
            add("low", m.group(0), "Repeated punctuation", m.group(0)[0])
        if "  " in clean.strip():
            add("low", "  ", "Double space", " ")
        # sentence starts
        for m in re.finditer(r"[.!?]\s+([a-z]\w*)", clean):
            add("low", m.group(1), "Sentence should start with a capital letter", m.group(1)[0].upper() + m.group(1)[1:])
        s = clean.strip()
        if kind == "text" and s and s[0].islower() and not URL.match(s):
            w0 = s.split()[0]
            add("low", w0, "Line should start with a capital letter", w0[0].upper() + w0[1:])
        if kind == "text" and len(s.split()) >= 8 and re.search(r"[A-Za-z0-9]$", s):
            last = s.split()[-1]
            add("low", last, "Missing full stop at the end of the sentence", last + ".")
        for _, sent in _sentences_with_pos(clean):
            if len(sent.split()) > 35:
                add("low", sent.strip()[:80] + "…", f"Long sentence ({len(sent.split())} words) — harder to read", "Split it into two sentences.", auto=False)
        # spelling
        if spell:
            for m in re.finditer(r"\b[A-Za-z][a-z']{2,}\b|\b[A-Z]{4,}\b", clean):
                w = m.group(0)
                low = w.lower().strip("'")
                if low.endswith("'s"):
                    low = low[:-2]
                if len(low) < 3 or low in spell or low in vocab or tk.stem(low) in vocab or low in handled:
                    continue
                start_of_sentence = m.start() == 0 or re.search(r"[.!?]\s*$", clean[:m.start()])
                if w[0].isupper() and not w.isupper() and not start_of_sentence:
                    continue                    # probably a name
                if w.isupper() and len(tk.content_words(w)) and len(__import__("analyzer.textfix", fromlist=["x"]).segment(w)) >= 2:
                    continue
                fix = spell.correction(low)
                if not fix or fix == low or fix not in spell.edit_distance_1(low) and fix not in spell.edit_distance_2(low):
                    continue
                fixed = fix.upper() if w.isupper() else fix.capitalize() if w[0].isupper() else fix
                add("high" if fix in spell.edit_distance_1(low) else "medium", w, "Spelling", fixed)
    # one issue per (line, text, fix)
    seen, out = set(), []
    for i in issues:
        k = (i["line"], i["text"], i["fix"])
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out, total_words


def flesch(text):
    sents = [s for s in re.split(r"[.!?]+\s|\n+", text) if len(s.split()) >= 3]
    ws = re.findall(r"[A-Za-z]+", text)
    if len(sents) < 2 or len(ws) < 30:
        return None

    def syl(w):
        w = w.lower()
        g = re.findall(r"[aeiouy]+", w)
        n = len(g) - (1 if w.endswith("e") and len(g) > 1 else 0)
        return max(1, n)
    s = sum(syl(w) for w in ws)
    return round(206.835 - 1.015 * len(ws) / len(sents) - 84.6 * s / len(ws), 1)


def apply_fixes(text, issues):
    lines = split_lines(text)
    for i in issues:
        if not i.get("auto") or not i.get("fix"):
            continue
        n = i["line"] - 1
        if 0 <= n < len(lines) and i["text"] in lines[n]:
            if i["problem"].startswith("Missing full stop"):
                lines[n] = lines[n].rstrip() + "."
            elif i["problem"] == "Double space":
                lines[n] = re.sub(r"(?<=\S) {2,}(?=\S)", " ", lines[n])
            elif i["problem"].startswith("Line should start") or i["problem"].startswith("Sentence should start"):
                continue                                    # done in the final pass below
            elif i["text"] == "i":
                lines[n] = re.sub(r"(?<=\s)i(?=\s|'m|'ve|'ll|'d)", "I", lines[n])
            else:
                lines[n] = re.sub(r"(?<![\w])" + re.escape(i["text"]) + r"(?![\w])" if i["text"][:1].isalnum() else re.escape(i["text"]), lambda m: i["fix"], lines[n], count=1)
    for i in issues:
        n = (i.get("line") or 0) - 1
        if not (0 <= n < len(lines)):
            continue
        if i["problem"].startswith("Sentence should start"):
            lines[n] = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), lines[n])
        elif i["problem"].startswith("Line should start"):
            s = lines[n]
            k = len(s) - len(s.lstrip())
            if k < len(s):
                lines[n] = s[:k] + s[k].upper() + s[k + 1:]
    return "\n".join(lines)


# ---------------------------------------------------------------- competitor descriptions
def boilerplate(descs, min_share=0.4):
    """Lines that repeat across a channel's descriptions (links, social, standard info) — not content."""
    from collections import Counter
    c = Counter()
    for d in descs:
        c.update({l.strip().lower() for l in split_lines(d) if len(l.strip()) > 3})
    n = max(1, len(descs))
    return {l for l, k in c.items() if k / n >= min_share and k >= 3}


def content_only(desc, bp):
    return "\n".join(l for l in split_lines(desc) if l.strip().lower() not in bp)


def desc_features(desc, title, bp=frozenset()):
    lines = split_lines(desc)
    body = content_only(desc, bp)
    ch = parse_chapters(desc)
    first = next((l.strip() for l in split_lines(body) if l.strip() and line_kind(l) == "text"), "")
    tk_title = {tk.stem(w) for w in tk.content_words(title)}
    return {
        "chars": len(desc), "words": len(desc.split()), "contentWords": len(body.split()), "lines": sum(1 for l in lines if l.strip()),
        "paragraphs": len([p for p in re.split(r"\n\s*\n", desc) if p.strip()]),
        "hasChapters": 1.0 if len(ch) >= 3 else 0.0, "chapters": len(ch),
        "links": len(URL.findall(desc)), "hashtags": len(HASHTAG.findall(desc)),
        "hasCTA": 1.0 if CTA.search(desc) else 0.0, "hasSources": 1.0 if SOURCES.search(desc) else 0.0,
        "firstLineChars": len(first), "openingTitleWords": (len({tk.stem(w) for w in tk.content_words(first)} & tk_title) / len(tk_title)) if tk_title else None,
        "openingQuestion": 1.0 if "?" in first[:200] else 0.0, "first": first[:220],
    }


DFEATS = {"contentWords": ("Words written for this video (standard lines excluded)", "words", False),
          "hasChapters": ("Has chapters", "yes/no", True), "hasSources": ("Lists sources / credits", "yes/no", True),
          "hasCTA": ("Has a call to action", "yes/no", True), "links": ("Links", "count", False), "hashtags": ("Hashtags", "count", False),
          "firstLineChars": ("Opening line length", "characters", False), "openingTitleWords": ("Title words in the opening line", "share", False),
          "openingQuestion": ("Opens with a question", "yes/no", True), "paragraphs": ("Paragraphs", "count", False)}


def competitors(docs):
    rows = benchmark.competitor_rows(docs)
    by_vid = {}
    bp_by_ch = {}
    for d in docs:
        ch = (d.get("channel") or {}).get("title") or d.get("key") or "?"
        descs = [v.get("description") or "" for v in d.get("videos", []) if v.get("description")]
        bp_by_ch[ch] = boilerplate(descs)
        for v in d.get("videos", []):
            by_vid[v.get("videoId")] = v
    R = []
    for r in rows:
        v = by_vid.get(r["videoId"]) or {}
        desc = v.get("description")
        if desc is None:
            continue
        R.append({**r, "desc": desc, "f": desc_features(desc, r["title"], bp_by_ch.get(r["channel"], set())), "bp": bp_by_ch.get(r["channel"], set())})
    if len(R) < 12:
        return {"rows": R, "model": None, "boilerplate": bp_by_ch}
    outs = [r["outlier"] for r in R]
    thr = 1.5 if sum(o >= 1.5 for o in outs) >= max(5, len(R) * 0.1) else _q(outs, 0.75)
    top = [r for r in R if r["outlier"] >= thr]
    rest = [r for r in R if r["outlier"] < thr]
    feats = {}
    for k, (label, unit, binary) in DFEATS.items():
        tv = [r["f"][k] for r in top if r["f"].get(k) is not None]
        rv = [r["f"][k] for r in rest if r["f"].get(k) is not None]
        if len(tv) < 5:
            continue
        e = {"label": label, "unit": unit, "binary": binary, "rho": _spearman([r["f"].get(k) for r in R], outs), "topValues": tv}
        if binary:
            e["topShare"] = round(sum(x >= 0.5 for x in tv) / len(tv), 2)
            e["restShare"] = round(sum(x >= 0.5 for x in rv) / len(rv), 2) if rv else None
        else:
            e.update({"topMedian": round(st.median(tv), 2), "topQ1": round(_q(tv, 0.25), 2), "topQ3": round(_q(tv, 0.75), 2),
                      "restMedian": round(st.median(rv), 2) if rv else None})
        feats[k] = e
    openings = [{"channel": r["channel"], "title": r["title"], "outlier": round(r["outlier"], 2), "opening": r["f"]["first"]}
                for r in sorted(top, key=lambda r: -r["outlier"]) if r["f"]["first"]][:6]
    return {"rows": R, "model": {"threshold": round(thr, 2), "nTop": len(top), "nRest": len(rest), "features": feats}, "openings": openings, "boilerplate": bp_by_ch}


# ---------------------------------------------------------------- chapters
def check_existing(chs, idx, duration):
    """YouTube's rules + whether each chapter starts where its topic is actually said."""
    rules = []
    if not chs:
        return rules, []
    if chs[0]["time"] != 0:
        rules.append(f"The first timestamp must be 0:00 (yours is {chs[0]['raw']}).")
    if len(chs) < 3:
        rules.append(f"At least three timestamps are needed (you have {len(chs)}).")
    for a, b in zip(chs, chs[1:]):
        if b["time"] <= a["time"]:
            rules.append(f"Timestamps must go up: {a['raw']} is followed by {b['raw']}.")
        elif b["time"] - a["time"] < CHAPTER_MIN:
            rules.append(f"“{a['title']}” is shorter than 10 seconds ({a['raw']} → {b['raw']}).")
    if duration:
        for c in chs:
            if c["time"] > duration:
                rules.append(f"{c['raw']} is after the end of the video ({tk.ts(duration)}).")
    checked = []
    prev_t = -1
    for i, c in enumerate(chs):
        nxt = chs[i + 1]["time"] if i + 1 < len(chs) else (duration or c["time"] + 600)
        r = {**c, "status": "unverified", "note": ""}
        if not idx:
            r["note"] = "No narration to check against."
        else:
            words_ = [w for w in tk.content_words(c["title"]) if not re.fullmatch(r"[\d$.,%]+", w)]
            if not words_ or c["time"] == 0 and re.fullmatch(r"(intro(duction)?|start|opening|welcome)", c["title"].strip().lower()):
                r["status"], r["note"] = "ok", "Opening chapter."
            else:
                near = [s for s in idx if c["time"] - 5 <= s[0] <= min(c["time"] + 90, nxt)]
                got = set().union(*(s[2] for s in near)) if near else set()
                need = {tk.stem(w) for w in words_}
                if need & got:
                    r["status"], r["note"] = "ok", "The chapter's topic is said right after this time."
                else:
                    best = None
                    for k in range(len(idx)):
                        if idx[k][0] <= prev_t:
                            continue
                        got2 = idx[k][2] | (idx[k + 1][2] if k + 1 < len(idx) else set())
                        sc = len(need & got2)
                        if sc and (best is None or sc > best[0]):
                            best = (sc, next(idx[j][0] for j in (k, k + 1) if j < len(idx) and idx[j][2] & need))
                    if best:
                        r["status"] = "moved"
                        r["suggested"] = int(best[1])
                        r["note"] = f"This topic is first said at {tk.ts(best[1])}, not {c['raw']}."
                    else:
                        r["status"], r["note"] = "unverified", "The chapter title's words are never said — rename it or check the time by hand."
        checked.append(r)
        prev_t = r.get("suggested", c["time"])
    return rules, checked


def script_headings(script):
    """Section headings written in the script (markdown #, 'Part 2:', or short title lines between paragraphs)."""
    lines = split_lines(script)
    heads = []
    for i, l in enumerate(lines):
        s = l.strip()
        if not s:
            continue
        m = re.match(r"^#{1,4}\s*(.+)$", s) or re.match(r"^(?:part|chapter|section|act)\s*\w+\s*[:.\-–]\s*(.+)$", s, re.I)
        if m:
            heads.append((i, m.group(1).strip(), s))
            continue
        prev_blank = i == 0 or not lines[i - 1].strip()
        nxt = next((x for x in lines[i + 1:] if x.strip()), "")
        if prev_blank and 1 <= len(s.split()) <= 7 and not re.search(r"[.!?,;]$", s) and len(nxt.split()) >= 8:
            heads.append((i, s.strip("*_ "), s))
    out = []
    for n, (i, title, raw) in enumerate(heads):
        nxt_i = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        body = " ".join(lines[i + 1:nxt_i]).strip()
        if len(body.split()) >= 15:
            out.append({"title": title, "body": body})
    return out if len(out) >= 3 else []


def _locate(idx, body, after):
    """Where does this script section start in the narration? Match its first sentence's distinctive words."""
    first = re.split(r"(?<=[.!?])\s+", body)[:2]
    want = [tk.stem(w) for w in tk.content_words(" ".join(first))][:12]
    if not want:
        return None
    best = None
    for i, s in enumerate(idx):
        if s[0] < after:
            continue
        got = set()
        for j in range(i, min(len(idx), i + 3)):
            got |= idx[j][2]
        sc = sum(1 for w in want if w in got) / len(want)
        if sc >= 0.5 and (best is None or sc > best[0] + 0.15):
            j = max(range(i, min(len(idx), i + 3)), key=lambda j: (len(set(want) & idx[j][2]), -j))
            best = (sc, idx[j][0])
            if sc >= 0.8:
                break
    return best


def tile(idx, duration):
    """TextTiling over the narration: chapter boundaries where the vocabulary changes most."""
    import math
    if len(idx) < 8 or not duration:
        return []
    n_target = max(3, min(12, round(duration / 240)))
    min_len = max(45, duration / (n_target * 2.2))
    blocks, cur, t0 = [], [], idx[0][0]
    for s in idx:
        cur.append(s)
        if s[1] - t0 >= 30:
            blocks.append(cur)
            cur, t0 = [], s[1]
    if cur:
        blocks.append(cur)
    if len(blocks) < 4:
        return []
    from collections import Counter
    bag = [Counter(w for s in b for w in s[2]) for b in blocks]

    def cos(a, b):
        num = sum(a[k] * b.get(k, 0) for k in a)
        den = math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values()))
        return num / den if den else 0.0
    k = 2
    sims = []
    for g in range(1, len(blocks)):
        L = sum((bag[i] for i in range(max(0, g - k), g)), Counter())
        R = sum((bag[i] for i in range(g, min(len(blocks), g + k))), Counter())
        sims.append(cos(L, R))
    depth = []
    for i, s in enumerate(sims):
        lp = max(sims[:i + 1])
        rp = max(sims[i:])
        depth.append((lp - s) + (rp - s))
    order = sorted(range(len(depth)), key=lambda i: -depth[i])
    mean = sum(depth) / len(depth)
    sd = (sum((d - mean) ** 2 for d in depth) / len(depth)) ** 0.5
    floor = mean + 0.5 * sd                     # a real topic change, not the usual drift
    cuts = []
    for i in order:
        if depth[i] < floor and len(cuts) >= 2:
            break
        t = _refine(idx, blocks, i, bag, cos)
        if t < min_len or duration - t < min_len:
            continue
        if all(abs(t - c) >= min_len for c in cuts):
            cuts.append(t)
        if len(cuts) >= n_target - 1:
            break
    return sorted(cuts)


def _refine(idx, blocks, g, bag, cos):
    """The gap between blocks g and g+1 is only accurate to a block (~30 s): find the exact segment where the words change."""
    from collections import Counter
    left_bag = bag[max(0, g - 1)] + bag[g]
    right_bag = bag[g + 1] + (bag[g + 2] if g + 2 < len(bag) else Counter())
    segs = [s for b in blocks[max(0, g - 1): g + 3] for s in b]
    if len(segs) < 4:
        return blocks[g + 1][0][0]
    best = None
    for k in range(2, len(segs) - 1):
        L = Counter(w for s in segs[max(0, k - 6):k] for w in s[2])
        R = Counter(w for s in segs[k:k + 6] for w in s[2])
        sc = cos(L, left_bag) + cos(R, right_bag) - cos(L, right_bag) - cos(R, left_bag)
        if best is None or sc > best[0]:
            best = (sc, segs[k][0])
    return best[1]


def seg_text(segs, a, b):
    return " ".join(s.get("text", "") for s in segs if a <= s.get("start", 0) < b)


def keyphrase(text, whole_counts, n_secs):
    from collections import Counter
    toks = tk.content_words(text)
    c = Counter(toks)
    for g in tk.ngrams(toks, 2):
        c[g] += 1
    import math
    best = None
    for kph, f in c.items():
        if f < 2 and " " not in kph:
            continue
        if " " in kph and f < 2:
            continue
        df = whole_counts.get(kph, f)
        score = f * math.log(1 + n_secs * f / max(df, 1)) * (1.4 if " " in kph else 1.0)
        if best is None or score > best[0]:
            best = (score, kph)
    return tk.title_case(best[1]) if best else None


CH_PROMPT = """Write a short YouTube chapter title (2–5 words) for each section of a video titled "{title}".
Use only what each section says. No clickbait, no numbering, no quotes.
{sections}
Reply with JSON only: {{"titles": ["...", "..."]}} with exactly {n} titles in order."""


def suggest_chapters(segs, duration, script, title, model_text=None):
    idx = tk.seg_index(segs)
    out = {"source": None, "chapters": [], "verified": False, "note": ""}
    heads = script_headings(script) if script else []
    if idx and heads:
        times, after = [], 0
        for h in heads:
            b = _locate(idx, h["body"], after)
            times.append(None if b is None else int(b[1]))
            if b:
                after = b[1] + 5
        found = [(t, h) for t, h in zip(times, heads) if t is not None]
        if len(found) >= 3 and len(found) >= 0.6 * len(heads):
            chs = [{"time": 0 if i == 0 else t, "title": h["title"], "how": "script heading, located in the narration"} for i, (t, h) in enumerate(found)]
            out.update({"source": "script headings", "chapters": _clean_chapters(chs, duration), "verified": True,
                        "note": f"{len(found)} of {len(heads)} script headings located in the narration."})
            return out
    if idx:
        cuts = tile(idx, duration)
        if cuts:
            bounds = [0] + [int(c) for c in cuts] + [int(duration)]
            from collections import Counter
            whole = Counter()
            secs = [seg_text(segs, a, b) for a, b in zip(bounds, bounds[1:])]
            for s in secs:
                toks = tk.content_words(s)
                whole.update(set(toks) | set(tk.ngrams(toks, 2)))
            titles = [keyphrase(s, whole, len(secs)) for s in secs]
            how = ["topic change in the narration"] * len(secs)
            if model_text:
                try:
                    ans = ai.generate(model_text, CH_PROMPT.format(title=title.replace('"', "'"), n=len(secs),
                                                                    sections="\n".join(f"Section {i + 1}: {s[:700]}" for i, s in enumerate(secs))), timeout=300) or {}
                    tl = ans.get("titles") or []
                    for i, t in enumerate(tl[:len(secs)]):
                        t = str(t).strip().strip('"')[:60]
                        if t and {tk.stem(w) for w in tk.content_words(t)} & {tk.stem(w) for w in tk.content_words(secs[i])} and not policy.lint(t):
                            titles[i] = t
                            how[i] = f"topic change in the narration; title by local AI ({model_text}), checked against the section"
                except Exception:
                    pass
            chs = [{"time": b, "title": t or f"Part {i + 1}", "how": h} for i, (b, t, h) in enumerate(zip(bounds, titles, how))]
            if chs and chs[0]["time"] == 0 and (bounds[1] if len(bounds) > 1 else 999) <= 75:
                chs[0]["title"] = "Intro"
            out.update({"source": "narration", "chapters": _clean_chapters(chs, duration), "verified": True,
                        "note": "Times are where each topic starts in the narration (from speech timing). Titles are drafts — edit the wording freely."})
            return out
    if heads and duration:
        total = sum(len(h["body"].split()) for h in heads) or 1
        acc, chs = 0, []
        for h in heads:
            chs.append({"time": int(duration * acc / total), "title": h["title"], "how": "estimated from the script's word count — verify", "verify": True})
            acc += len(h["body"].split())
        chs[0]["time"] = 0
        out.update({"source": "script (estimated times)", "chapters": chs, "verified": False,
                    "note": "No narration timing available: times are estimated from the script and MUST be checked against the video before use."})
        return out
    if heads:
        out.update({"source": "script headings (no times)", "chapters": [{"time": None, "title": h["title"], "verify": True} for h in heads],
                    "note": "Headings only — timestamps need the video (run the Video Analyzer)."})
        return out
    if idx:
        out["note"] = ("The narration is too short or has no clear topic changes to split into chapters "
                       "(YouTube needs at least 3 chapters of 10 s or more). Add section headings to the script to get chapters from them.")
    else:
        out["note"] = "Needs the video's narration (run the Video Analyzer) or a script with section headings."
    return out


def _clean_chapters(chs, duration):
    chs = sorted(chs, key=lambda c: c["time"])
    out = []
    for c in chs:
        if out and c["time"] - out[-1]["time"] < CHAPTER_MIN:
            continue
        if duration and duration - c["time"] < CHAPTER_MIN:
            continue
        out.append(c)
    if out:
        out[0]["time"] = 0
    return out


def chapters_text(chs):
    return "\n".join(f"{tk.ts(c['time']) if c.get('time') is not None else '??:??'} {c['title']}" for c in chs)


# ---------------------------------------------------------------- the analysis
def analyse(project, rep_va, thumb_rep, docs, own_doc, model_text=None, progress=lambda f, s: None):
    desc = project.get("description") or ""
    title = project.get("title") or ""
    script = project.get("script") or ""
    ctx = project.get("ctx") or {}
    segs = (rep_va or {}).get("transcript") or []
    duration = ((rep_va or {}).get("info") or {}).get("duration") or ((project.get("video") or {}).get("info") or {}).get("duration")
    idx = tk.seg_index(segs)
    narration = " ".join(s.get("text", "") for s in segs)
    issues = []
    progress(0.05, "Grammar & spelling")
    from .ocr import _spellchecker
    vocab_words = tk.words(title + " " + script + " " + narration) + [c.get("title", "") for c in [(d.get("channel") or {}) for d in docs]]
    vocab = {tk.norm(w) for w in vocab_words} | {tk.stem(w) for w in vocab_words}
    spell = _spellchecker()
    lang, nwords = language(desc, vocab, spell)
    issues += lang
    corrected = apply_fixes(desc, lang)
    # ---------------- competitors
    progress(0.2, "Reference channels' descriptions")
    comp = competitors(docs) if docs else {"rows": [], "model": None, "boilerplate": {}}
    cmodel = comp.get("model")
    # ---------------- keywords
    progress(0.35, "Keywords")
    corpus = [tk.keyword_counts((r.get("desc") or "") + " " + r.get("title", "")) for r in comp["rows"]]
    idf_map, n_docs = tk.idf(corpus) if corpus else ({}, 0)
    source_text = narration or script
    kws = tk.keywords(source_text, idf_map, n_docs, top=18, boost=tk.content_words(title)) if source_text.strip() else []
    dlow = desc.lower()
    dstems = [tk.stem(w) for w in tk.content_words(prose(desc))]
    dtotal = max(1, len(dstems))
    lines = split_lines(desc)
    opening_lines = [l for l in lines if line_kind(l) == "text"][:2]
    opening = " ".join(l.strip() for l in opening_lines)
    kw_rows = []
    for k in kws:
        ks = [tk.stem(w) for w in k["term"].split()]
        if len(ks) == 1:
            cnt = dstems.count(ks[0])
        else:
            cnt = sum(1 for i in range(len(dstems) - len(ks) + 1) if dstems[i:i + len(ks)] == ks)
        in_open = all(s in {tk.stem(w) for w in tk.content_words(opening)} for s in ks)
        status = "missing" if cnt == 0 else "overused" if (cnt > 4 or cnt / dtotal > 0.04) and len(ks) == 1 else "ok"
        kw_rows.append({**k, "inDescription": cnt, "inOpening": in_open, "status": status})
    min_c = max(2, len((narration or script).split()) / 400)
    for k in [k for k in kw_rows if k["count"] >= min_c][:6]:
        if k["status"] == "missing":
            issues.append({"section": "keywords", "severity": "medium" if kw_rows.index(k) < 3 else "low", "line": None, "text": k["term"],
                           "problem": "Main topic of the video isn't mentioned in the description", "fix": f"Mention “{k['term']}” naturally in the summary.", "auto": False})
    for k in kw_rows:
        if k["status"] == "overused":
            issues.append({"section": "keywords", "severity": "medium", "line": None, "text": k["term"],
                           "problem": f"Repeated {k['inDescription']} times — reads as keyword stuffing", "fix": "Use it 1–3 times where it fits naturally.", "auto": False})
    stuffing = [(n + 1, l.strip()) for n, l in enumerate(lines) if line_kind(l) == "keyword_list"]
    for n, l in stuffing:
        issues.append({"section": "keywords", "severity": "high", "line": n, "text": l[:120] + ("…" if len(l) > 120 else ""),
                       "problem": "List of keywords in the description — YouTube's spam policy doesn't allow tag/keyword stuffing in descriptions",
                       "fix": "Remove the list; put relevant tags in the Tags field and describe the video in sentences.", "auto": False})
    hashtags = HASHTAG.findall(desc)
    vid_stems = {tk.stem(w) for w in tk.content_words(narration + " " + script + " " + title)}
    vid_words = {w for w in tk.content_words(narration + " " + script + " " + title) if len(w) >= 4}
    unrelated = [h for h in dict.fromkeys(hashtags) if not ({tk.stem(p) for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", h)} & vid_stems)
                 and tk.stem(h) not in vid_stems and not any(w in h.lower() for w in vid_words)]      # #apricotorchard = apricot + orchard
    # ---------------- claims & alignment
    progress(0.5, "Claims & alignment with the video")
    claims = []
    said_nums = tk.spoken_numbers(narration + " " + script + " " + title)
    ptext = prose(desc)
    for v, money, pctg, raw in tk.numbers(re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", " ", ptext)):
        ok = tk.number_supported(v, said_nums)
        t_ = tk.find_number(segs, v) if ok and segs else None
        claims.append({"what": raw, "kind": "money" if money else "number", "supported": ok, "time": t_})
    if segs or script:
        src_stems = vid_stems | {tk.stem(w) for w in tk.content_words(" ".join(c.get("title", "") for c in [(d.get("channel") or {}) for d in docs]))}
        for pn in dict.fromkeys(tk.proper_nouns(ptext)):
            if len(pn) < 3 or SOURCES.search(pn) or CTA.search(pn):
                continue
            ok = tk.stem(pn) in src_stems
            hits = tk.find_term(idx, pn) if ok and idx else []
            claims.append({"what": pn, "kind": "name", "supported": ok, "time": hits[0] if hits else None})
    for c in claims:
        if not c["supported"]:
            issues.append({"section": "accuracy", "severity": "high" if c["kind"] == "money" else "medium", "line": None, "text": c["what"],
                           "problem": "Not stated in the video" + (" or script" if script else ""), "fix": "Check it; remove it or make sure the video says it.", "auto": False})
    d_cw = [w for w in dict.fromkeys(tk.content_words(ptext)) if len(w) > 3 and not re.match(r"[\d$]", w)]
    off = [w for w in d_cw if tk.stem(w) not in vid_stems and not URL.search(w) and not SOURCES.search(w) and not CTA.search(w)] if (segs or script) else []
    off_share = len(off) / len(d_cw) if d_cw else 0
    cover = sum(1 for k in kw_rows[:8] if k["inDescription"]) / max(1, min(8, len(kw_rows))) if kw_rows else None
    title_in_open = None
    tstems = {tk.stem(w) for w in tk.content_words(title)}
    if tstems:
        title_in_open = len(tstems & {tk.stem(w) for w in tk.content_words(opening)}) / len(tstems)
    thumb_text = ""
    if thumb_rep:
        opts = thumb_rep.get("options") or []
        pick = next((o for o in opts if o.get("selected")), None) or next((o for o in opts if o["id"] == (thumb_rep.get("verdict") or {}).get("recommended")), None) or (opts[0] if opts else None)
        thumb_text = ((pick or {}).get("features", {}).get("text") or {}).get("text") or ""
    # ---------------- opening
    progress(0.6, "Opening lines")
    op = {"text": opening, "chars": len(opening), "titleWords": title_in_open, "checks": []}
    first_raw = next((l.strip() for l in lines if l.strip()), "")
    if not opening:
        op["checks"].append(("bad", "No sentence at the top — the description starts with links, hashtags or timestamps."))
    else:
        if line_kind(first_raw) in ("link", "hashtags", "chapter") or CTA.search(first_raw[:80]):
            op["checks"].append(("bad", "The very first line is a link, hashtag, timestamp or call to action. The first lines show in search and under the video, so lead with what the video is about."))
        if len(opening) < 70:
            op["checks"].append(("warn", f"Opening is short ({len(opening)} characters). About the first 100–150 characters show before “…more” (varies by device) — use them to say what the video is about."))
        if title_in_open is not None and title_in_open < 0.34:
            op["checks"].append(("warn", "The opening barely mentions the title's topic."))
        if title_in_open is not None and tk.jaccard({tk.stem(w) for w in tk.content_words(opening)}, tstems) >= 0.8:
            op["checks"].append(("warn", "The opening just repeats the title — add what the viewer will learn or see."))
        if segs and opening and not ({tk.stem(w) for w in tk.content_words(opening)} & vid_stems):
            op["checks"].append(("bad", "Nothing in the opening is said in the video."))
        if MANIPULATIVE.search(opening):
            op["checks"].append(("bad", "Sensational wording in the opening: “" + MANIPULATIVE.search(opening).group(0) + "”."))
        if not op["checks"]:
            op["checks"].append(("ok", "Starts with what the video is about, mentions the topic and is backed by the video."))
    for lvl, msg in op["checks"]:
        if lvl != "ok":
            issues.append({"section": "opening", "severity": "high" if lvl == "bad" else "medium", "line": 1, "text": opening[:120] or first_raw[:120],
                           "problem": msg, "fix": "Rewrite the first 1–2 sentences: what happens / what the viewer learns, with the main topic words.", "auto": False})
    # ---------------- structure
    f_me = desc_features(desc, title)
    struct = {"features": {k: f_me.get(k) for k in DFEATS}, "norms": []}
    if cmodel:
        for k, e in cmodel["features"].items():
            mine = f_me.get(k)
            row = {"feature": k, "label": e["label"], "mine": mine, "rho": e.get("rho"), "unit": e["unit"]}
            if e["binary"]:
                row.update({"topShare": e["topShare"], "restShare": e.get("restShare")})
                if e["topShare"] >= 0.6 and not mine:
                    issues.append({"section": "structure", "severity": "low", "line": None, "text": e["label"],
                                   "problem": f"{e['topShare']:.0%} of top performers in your niche have this — yours doesn't",
                                   "fix": {"hasChapters": "Add the verified chapter list below.", "hasSources": "Add a Sources / Credits section listing the sources you actually used.",
                                           "hasCTA": "Add one short call to action (e.g. what to watch next).", "openingQuestion": "Optional: open with the question the video answers."}.get(k, ""),
                                   "auto": False})
            else:
                row.update({"topMedian": e["topMedian"], "topQ1": e["topQ1"], "topQ3": e["topQ3"], "restMedian": e.get("restMedian")})
            struct["norms"].append(row)
    walls = [p for p in re.split(r"\n\s*\n", desc) if len(p) > 700]
    for w in walls:
        issues.append({"section": "structure", "severity": "low", "line": None, "text": w[:80] + "…", "problem": f"Very long paragraph ({len(w)} characters)",
                       "fix": "Split into short paragraphs of 2–3 sentences.", "auto": False})
    if len(hashtags) > 15:
        issues.append({"section": "structure", "severity": "high" if len(hashtags) > 60 else "medium", "line": None, "text": f"{len(hashtags)} hashtags",
                       "problem": "More than 60 hashtags: YouTube ignores all of them" if len(hashtags) > 60 else "Many hashtags reduce their relevance (YouTube's hashtag rules warn against over-tagging)",
                       "fix": "Keep 2–3 hashtags that match the video.", "auto": False})
    for h in unrelated:
        issues.append({"section": "structure", "severity": "medium", "line": None, "text": "#" + h, "problem": "Hashtag doesn't match the video's content (misleading hashtags aren't allowed)",
                       "fix": "Remove it or use one that describes this video.", "auto": False})
    # ---------------- chapters
    progress(0.7, "Chapters")
    existing = parse_chapters(desc)
    rules, checked = check_existing(existing, idx, duration)
    for r in rules:
        issues.append({"section": "chapters", "severity": "high", "line": None, "text": "chapters", "problem": r, "fix": "Use the verified chapter list below.", "auto": False})
    for c in checked:
        if c["status"] == "moved":
            issues.append({"section": "chapters", "severity": "medium", "line": c["line"] + 1, "text": f"{c['raw']} {c['title']}", "problem": c["note"],
                           "fix": f"{tk.ts(c['suggested'])} {c['title']}", "auto": False})
    sugg = suggest_chapters(segs, duration, script, title, model_text)
    # ---------------- policy
    progress(0.85, "Policy review")
    P = policy_rows(desc, ctx, comp, own_doc, title, narration, script, kw_rows, claims, off, off_share, stuffing, hashtags, unrelated, segs)
    # ---------------- disclosures (only what the user confirms)
    D = disclosures(desc, ctx, rep_va)
    # ---------------- AI opening suggestions (optional, verified)
    openings = []
    if model_text and (segs or script):
        openings = ai_openings(model_text, title, narration or script, desc, kw_rows, said_nums, vid_stems)
    # ---------------- scores (estimated assessment, /10)
    def pen(sec):
        w = {"high": 2.0, "medium": 1.0, "low": 0.35}
        return sum(w[i["severity"]] for i in issues if i["section"] == sec)
    parts = {
        "language": max(0.0, 10 - pen("language") * (300 / max(nwords, 150)) ** 0.5),
        "opening": max(0.0, 10 - 3 * sum(1 for l, _ in op["checks"] if l == "bad") - 1.5 * sum(1 for l, _ in op["checks"] if l == "warn")),
        "accuracy": None if not (segs or script) else max(0.0, 10 - pen("accuracy") * 1.5 - 6 * max(0, off_share - 0.35)),
        "keywords": None if not kw_rows else max(0.0, 10 * (0.4 + 0.6 * (cover or 0)) - pen("keywords")),
        "structure": max(0.0, 10 - pen("structure") * 1.2),
        "chapters": (10.0 if existing and not rules and all(c["status"] == "ok" for c in checked) else 6.0 if existing and not rules else 3.0 if existing else
                     (5.0 if (duration or 0) >= 300 else 8.0)),
    }
    W = {"language": 0.2, "opening": 0.2, "accuracy": 0.2, "keywords": 0.15, "structure": 0.1, "chapters": 0.15}
    have = [(v, W[k]) for k, v in parts.items() if v is not None]
    overall = round(sum(v * w for v, w in have) / sum(w for _, w in have), 1)
    rep = {
        "original": desc, "corrected": corrected, "title": title, "duration": duration,
        "score": {"overall": overall, "parts": {k: (None if v is None else round(v, 1)) for k, v in parts.items()},
                  "note": "Estimated assessment score of the description's quality against these checks and your niche — not a prediction of views or ranking."},
        "issues": sorted(issues, key=lambda i: ({"high": 0, "medium": 1, "low": 2}[i["severity"]], i["line"] or 999)),
        "readability": {"flesch": flesch(URL.sub("", desc)), "words": nwords},
        "opening": op, "keywords": kw_rows, "hashtags": {"all": hashtags, "unrelated": unrelated},
        "claims": claims, "offTopic": off[:15], "offTopicShare": round(off_share, 2), "coverage": cover, "thumbnailText": thumb_text,
        "thumbInDescription": (lambda tw: None if not tw else round(len(tw & set(dstems)) / len(tw), 2))({tk.stem(w) for w in tk.content_words(thumb_text)}),
        "structure": struct, "competitors": {"model": {k: v for k, v in (cmodel or {}).items() if k != "features"} if cmodel else None,
                                             "features": {k: {kk: vv for kk, vv in e.items() if kk != "topValues"} for k, e in ((cmodel or {}).get("features") or {}).items()},
                                             "openings": comp.get("openings") or [], "videos": len(comp["rows"]),
                                             "channels": sorted({r["channel"] for r in comp["rows"]})},
        "chapters": {"existing": checked, "rules": rules, "suggested": sugg, "pasteText": chapters_text(sugg["chapters"]) if sugg["chapters"] else ""},
        "policy": P, "disclosures": D, "aiOpenings": openings, "aiModel": model_text,
        "coverage": {"video": bool(segs), "script": bool(script.strip()), "competitors": len(comp["rows"]), "own": own_doc is not None, "thumbnail": bool(thumb_text)},
        "appeal": policy.appeal_info(),
        "disclaimerNote": "Adding a disclaimer or credit doesn't automatically protect a video from policy action or copyright claims. If the video itself has a problem, the video has to change — not just the description.",
    }
    progress(1.0, "Done")
    return rep


def ai_openings(model, title, text, desc, kw_rows, said_nums, vid_stems):
    prompt = (f'Video title: "{title}"\nWhat the video says (excerpt): "{text[:2500]}"\nCurrent description opening: "{desc[:400]}"\n'
              f"Main topics: {', '.join(k['term'] for k in kw_rows[:8])}\n"
              "Write 3 alternative opening paragraphs (1–2 sentences, under 220 characters) for the YouTube description. "
              "Say what the video is about and why it's worth watching, using the main topic words naturally. Only state facts from the excerpt. "
              'No hashtags, no links, no clickbait. Reply with JSON only: {"openings": ["...", "...", "..."]}')
    try:
        ans = ai.generate(model, prompt, timeout=300) or {}
    except Exception:
        return []
    out = []
    for o in (ans.get("openings") or [])[:4]:
        o = str(o).strip()
        if not o or len(o) > 400:
            continue
        bad_nums = [raw for v, m, p, raw in tk.numbers(o) if not tk.number_supported(v, said_nums)]
        names = [pn for pn in tk.proper_nouns(o) if tk.stem(pn) not in vid_stems]
        why = policy.lint(o)
        out.append({"text": o, "ok": not bad_nums and not names and not why and not MANIPULATIVE.search(o),
                    "problems": ([f"numbers not in the video: {', '.join(bad_nums)}"] if bad_nums else []) + ([f"names not in the video: {', '.join(names)}"] if names else []) +
                                ([why] if why else []) + (["sensational wording"] if MANIPULATIVE.search(o) else [])})
    return out


def disclosures(desc, ctx, rep_va):
    """Contextual statements the user can add — each only when it is TRUE for this video (the user confirms)."""
    have = desc.lower()
    out = []
    ai_stats = ((rep_va or {}).get("stats") or {}).get("ai") or {}

    def add(id_, label, wording, default, reason, sources=(), note=""):
        out.append({"id": id_, "label": label, "wording": wording, "default": bool(default), "reason": reason, "sources": policy.src(*sources) if sources else [],
                    "note": note, "alreadyThere": False})
    add("dramatized", "Story is dramatized / fictional", "This story is dramatized for storytelling. Names, characters and some events are fictional.",
        ctx.get("dramatized") is True, "Tell viewers when a story that looks real is made up or dramatized.", ("spam",),
        "Tick only if it's true. Leave it off for factual documentaries.")
    add("documentary", "Educational / documentary", "This video is an educational documentary.", ctx.get("documentary") is True,
        "Useful context when the video covers sensitive real events for education.", ("afg",))
    vis = ctx.get("aiVisuals")
    add("ai_visuals", "AI-generated visuals", "Visuals in this video were created with AI image tools.", vis in ("stylised", "realistic") or bool(ai_stats.get("realisticAiFrames")),
        "Viewers trust a channel that's open about how the video was made.", ("synthetic",),
        "Realistic altered or synthetic content ALSO needs the disclosure setting in YouTube Studio — a description line doesn't replace it." if vis == "realistic" or ai_stats.get("realisticAiFrames") else "")
    add("ai_voice", "AI voice", "The narration uses an AI-generated voice.", ctx.get("aiVoice") is True, "Be open about synthetic narration.", ("synthetic",),
        "If the voice imitates a real, identifiable person, the Studio disclosure applies.")
    spon = AFFILIATE.search(desc)
    add("sponsored", "Sponsorship / affiliate links", "Some links in this description are affiliate links — I may earn a commission at no extra cost to you." if spon and "affiliate" not in have and "commission" not in have
        else "This video includes a paid promotion.", bool(spon) or ctx.get("sponsored") is True,
        "Affiliate or sponsor wording/links were found." if spon else "Only if the video has a paid relationship.", ("paid_promo",),
        "Also tick “Paid promotion” in YouTube Studio's video details — YouTube asks for that setting.")
    for d in out:
        key = {"dramatized": r"dramati[sz]ed|fictional", "documentary": r"documentary|educational", "ai_visuals": r"\bai\b.*(visual|image|generated)|generated with ai|ai[- ]generated",
               "ai_voice": r"ai (voice|narrat)|synthetic voice|text[- ]to[- ]speech", "sponsored": r"sponsor|affiliate|paid promotion|commission"}[d["id"]]
        if re.search(key, have):
            d["alreadyThere"] = True
            d["default"] = False
    return out


def policy_rows(desc, ctx, comp, own_doc, title, narration, script, kw_rows, claims, off, off_share, stuffing, hashtags, unrelated, segs):
    S = policy.src
    rows = []
    dec = ctx.get("decisions") or {}
    mine_content = content_only(desc, set())
    cta_free = lambda s: {x for x in s if not CTA.search(x) and not URL.search(x)}
    my_sh = cta_free(tk.shingles(mine_content, 8))
    # 1 reused (copied passages)
    hits = []
    for r in comp["rows"]:
        their = cta_free(tk.shingles(content_only(r["desc"], r.get("bp") or set()), 8))
        common = my_sh & their
        if len(common) >= 2:
            ex = max(common, key=len)
            hits.append({"channel": r["channel"], "title": r["title"], "shared": len(common), "excerpt": ex})
    hits.sort(key=lambda h: -h["shared"])
    if dec.get("ypp") == "reused":
        st_, exp = "YouTube-Confirmed Violation", "You reported a YPP rejection for reused content."
    elif hits:
        st_ = "Needs Human Review"
        exp = "Passages also found in other channels' descriptions: " + "; ".join(f"“…{h['excerpt']}…” ({h['channel']}, “{h['title']}”)" for h in hits[:3]) + \
              ". Review alongside the video: copied text on its own isn't a channel decision, but write your own summary."
    elif comp["rows"]:
        st_, exp = "No Issue Detected", f"No passage of 9+ words matches {len(comp['rows'])} reference-channel descriptions (standard lines and calls to action excluded)."
    else:
        st_, exp = "Not Assessed", "No reference-channel descriptions to compare with."
    rows.append(_row("Reused Content", "Copied description passages", st_, S("monetization"), exp, hits[:5],
                     ["Rewrite copied passages in your own words, describing your own video."] if hits else [],
                     [] if comp["rows"] else ["Reference channel packs with descriptions."]))
    # 2 repetitive across your uploads
    if own_doc is None:
        rows.append(_row("Repetitive / Mass-Produced", "Same description across your uploads", "Not Assessed", S("monetization"),
                         "Needs your own channel's pack (select “Your channel” on the Video Analyzer inputs).", [], [], ["Your own channel pack."]))
    else:
        own_descs = [v.get("description") or "" for v in own_doc.get("videos", []) if v.get("description")]
        bp = boilerplate(own_descs)
        mine_sh = cta_free(tk.shingles(content_only(desc, bp), 5))
        sims = sorted(((tk.jaccard(mine_sh, cta_free(tk.shingles(content_only(d, bp), 5))), v.get("title")) for v, d in
                       ((v, v.get("description") or "") for v in own_doc.get("videos", [])) if d), reverse=True)
        close = [(s, t) for s, t in sims if s >= 0.5]
        if len(close) >= 3:
            st_, exp = "Needs Human Review", f"The part written for this video is ≥50 % the same as {len(close)} earlier descriptions: " + "; ".join(f"“{t}” ({s:.0%})" for s, t in close[:3]) + "."
        else:
            st_, exp = "No Issue Detected", f"Compared with {len(own_descs)} of your descriptions. {len(bp)} standard lines (links, credits, channel info) that repeat on purpose were excluded — repeating those is normal."
        rows.append(_row("Repetitive / Mass-Produced", "Same description across your uploads", st_, S("monetization"), exp, [],
                         ["Write a summary specific to each video; keep standard channel info as it is."] if st_ != "No Issue Detected" else []))
    # 3 generic
    specific = sum(1 for k in kw_rows[:10] if k["inDescription"])
    words_written = len(mine_content.split())
    if not (segs or script):
        st_, exp = "Not Assessed", "Needs the video's narration or script to judge whether the summary is specific."
    elif words_written < 25 or specific < 2:
        st_, exp = "Needs Human Review", f"The description says little about this specific video ({words_written} words; {specific} of the video's main topics mentioned)."
    else:
        st_, exp = "No Issue Detected", f"Mentions {specific} of the video's main topics."
    rows.append(_row("Generic or Repetitive", "Generic summary", st_, S("monetization"), exp, [],
                     ["Describe what actually happens or what the viewer learns in this video."] if st_ == "Needs Human Review" else []))
    # 4 unsatisfying / deceptive wording
    manip = sorted({m.group(0).lower() for m in MANIPULATIVE.finditer(desc)})
    bad_claims = [c["what"] for c in claims if not c["supported"]]
    if manip or bad_claims or off_share > 0.5:
        st_ = "Needs Human Review"
        exp = "; ".join(x for x in [("Sensational wording: " + ", ".join(manip)) if manip else "", ("Claims not found in the video: " + ", ".join(bad_claims[:6])) if bad_claims else "",
                                    (f"{off_share:.0%} of the description's topic words never come up in the video") if off_share > 0.5 else ""] if x) + "."
    elif segs or script:
        st_, exp = "No Issue Detected", "No sensational wording; the description's claims are backed by the video."
    else:
        st_, exp = "Not Assessed", "Needs the video's narration or script."
    rows.append(_row("Unsatisfying or Off-Putting", "Deceptive or sensational summary", st_, S("monetization", "spam"), exp, [],
                     ["Describe the video accurately; remove claims the video doesn't make."] if st_ == "Needs Human Review" else []))
    # 5 other
    subs = []
    if stuffing:
        subs.append(("Keyword stuffing", "Potential Violation", f"{len(stuffing)} line(s) that are just lists of keywords.", S("spam", "hashtags")))
    if len(hashtags) > 60:
        subs.append(("Too many hashtags", "Potential Violation", f"{len(hashtags)} hashtags — over 60 and YouTube ignores all of them; over-tagging can lead to removal.", S("hashtags")))
    elif len(hashtags) > 15:
        subs.append(("Many hashtags", "Needs Human Review", f"{len(hashtags)} hashtags — YouTube warns that over-tagging reduces relevance.", S("hashtags")))
    if unrelated:
        subs.append(("Misleading hashtags", "Needs Human Review", "Hashtags not related to the video: " + ", ".join("#" + h for h in unrelated[:8]), S("hashtags", "spam")))
    links = URL.findall(desc)
    short = [l for l in links if SHORTENER.search(l)]
    if short:
        subs.append(("Shortened links", "Needs Human Review", "Short links hide where they lead: " + ", ".join(short[:5]) + ". Make sure they don't lead to harmful, misleading or prohibited sites.", S("spam")))
    sus = sorted({m.group(0).lower() for m in SUSPICIOUS.finditer(desc)})
    if sus:
        subs.append(("Suspicious link wording", "Needs Human Review", "Wording often linked to scams or piracy: " + ", ".join(sus), S("spam")))
    if AFFILIATE.search(desc) or ctx.get("sponsored"):
        subs.append(("Paid promotion", "Needs Human Review", "Sponsor or affiliate wording/links found. If there's a paid relationship, tick “Paid promotion” in YouTube Studio.", S("paid_promo")))
    if not subs:
        subs.append(("Spam & misleading metadata", "No Issue Detected", f"No keyword lists, {len(hashtags)} hashtag(s), {len(links)} link(s), nothing suspicious found.", S("spam", "hashtags")))
    persona = ctx.get("aiPersona")
    if persona is None:
        subs.append(("AI persona on sensitive topics", "Not Assessed", "Tell the tool (Video Analyzer → About this video) whether an AI persona presents the video.", S("monetization")))
    elif persona and ctx.get("personaAsExpert"):
        subs.append(("AI persona on sensitive topics", "Needs Human Review", "An AI persona is presented as a human expert — check the topic isn't health, legal, financial or political.", S("monetization")))
    if ctx.get("madeForKids"):
        subs.append(("Kids & family quality principles", "Needs Human Review", "Made-for-kids content: check the description against the official quality principles.", S("kids")))
    subs.append(("Impersonation", "Not Assessed", "The tool can't verify identities; don't imply you are or are endorsed by another person, brand or channel.", S("cg")))
    worst = min((s[1] for s in subs), key=lambda s: policy.RANK[s])
    r = _row("Other Monetization / Community Guidelines", "Spam, misleading metadata, links & other concerns", worst, S("monetization", "spam", "cg"), "Worst result of the sub-checks below.", [], [])
    r["subChecks"] = [{"title": s[0], "status": s[1], "explanation": s[2], "sources": s[3]} for s in subs]
    rows.append(r)
    # ad suitability
    from .policy import PROFANITY, SENSITIVE_AD, _hits, word_rx
    prof = _hits(desc, PROFANITY)
    body = re.sub(r"killing (frost|cold|freeze)|dead of (night|winter)|war on|bomb(ed)? the test", " ", desc.lower())
    sens = {}
    for k, v in SENSITIVE_AD.items():
        cnt = {w: len(re.findall(word_rx(w), body)) for w in v}
        cnt = {w: c for w, c in cnt.items() if c}
        if sum(cnt.values()) >= 3:
            sens[k] = [f"{w} ×{c}" for w, c in cnt.items()]
    if prof or sens:
        ad = [_row("Ad suitability", "Advertiser-friendly wording", "Needs Human Review", S("afg"),
                   "; ".join(x for x in [("Profanity: " + ", ".join(prof)) if prof else "", ("Sensitive topics: " + "; ".join(f"{k}: {', '.join(v)}" for k, v in sens.items())) if sens else ""] if x) +
                   ". Factual, non-graphic wording is usually fine.", [], ["Keep wording factual and non-graphic."])]
    else:
        ad = [_row("Ad suitability", "Advertiser-friendly wording", "No Issue Detected", S("afg"), "No profanity or sensitive-topic words found.", [])]
    # copyright
    cr = []
    dis = sorted({m.group(0).lower() for m in DISCLAIMER.finditer(desc)})
    if dis:
        cr.append(_row("Copyright", "Copyright disclaimer in the description", "Needs Human Review", S("fair_use_faq", "fair_use"),
                       "Found: " + ", ".join(f"“{d}”" for d in dis) + ". Disclaimers like these don't protect against claims or strikes; they suggest the video uses material you don't own — confirm permission or replace it.",
                       [], ["Confirm you have rights to the material, or replace it."]))
    cr.append(_row("Copyright", "Credits & permissions", "Not Assessed", S("fair_use_faq"),
                   "The tool can't verify licences. Credits are good practice but don't replace permission.", [], [], ["Licences for footage, images and music used."]))
    glog = []
    for r_ in rows + ad + cr:
        r_["corrections"] = policy.clean_advice(r_["corrections"], glog)
    return {"rows": rows, "adRows": ad, "copyrightRows": cr, "guardrails": glog}


def _row(group, title, status, sources, explanation, evidence=(), corrections=(), missing=()):
    return {"group": group, "title": title, "status": status, "sources": sources, "explanation": explanation, "evidence": list(evidence),
            "corrections": list(corrections), "missing": list(missing)}


# ---------------------------------------------------------------- revised description
def assemble(rep, choices):
    """Your corrected text + verified chapters + confirmed disclosures. choices: {opening: 'original'|int (AI option index)|'gemini',
    chapters: 'suggested'|'existing'|'none', disclosures: [ids], dropUnrelatedHashtags: bool, gemini: str}"""
    corrected = rep.get("corrected") or rep.get("original") or ""
    lines = split_lines(corrected)
    ch_choice = choices.get("chapters")
    sugg = (rep.get("chapters") or {}).get("suggested") or {}
    existing = (rep.get("chapters") or {}).get("existing") or []
    rules = (rep.get("chapters") or {}).get("rules") or []
    if ch_choice is None:
        ch_choice = "existing" if existing and not rules and all(c["status"] == "ok" for c in existing) else ("suggested" if sugg.get("chapters") and sugg.get("verified") else "existing" if existing else "none")
    unrelated = {h.lower() for h in (rep.get("hashtags") or {}).get("unrelated") or []}
    body, tags, ch_at = [], [], None
    for l in lines:
        k = line_kind(l)
        if k == "chapter" or (k == "heading" and re.match(r"^\s*(chapters?|timestamps?|timeline|contents)\b", l, re.I)):
            if ch_at is None:
                ch_at = len(body)
            continue
        if k == "keyword_list":
            continue
        if k == "hashtags":
            tags += [h for h in HASHTAG.findall(l)]
            continue
        body.append(l)
    # opening
    op = choices.get("opening")
    alt = None
    if isinstance(op, int) and 0 <= op < len(rep.get("aiOpenings") or []):
        alt = rep["aiOpenings"][op]["text"]
    elif op == "gemini" and choices.get("gemini"):
        alt = choices["gemini"]
    if alt:
        first_text = next((i for i, l in enumerate(body) if line_kind(l) == "text"), None)
        if first_text is not None:
            body[first_text] = alt
        else:
            body.insert(0, alt)
    block = None
    if ch_choice == "suggested" and sugg.get("chapters"):
        block = "Chapters:\n" + chapters_text(sugg["chapters"])
    elif ch_choice == "existing" and existing:
        fixed = []
        for c in existing:
            t = c.get("suggested") if c.get("status") == "moved" else c["time"]
            fixed.append({"time": t, "title": c["title"]})
        fixed = sorted(fixed, key=lambda c: c["time"])
        if fixed:
            fixed[0]["time"] = 0
        block = "Chapters:\n" + chapters_text(fixed)
    if block:
        if ch_at is None:                       # no chapters before: after the first paragraph
            ch_at = next((i for i, l in enumerate(body) if i > 0 and not l.strip()), len(body))
        body = body[:ch_at] + ([""] if ch_at and body[ch_at - 1].strip() else []) + block.split("\n") + [""] + body[ch_at:]
    text = "\n".join(body).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    parts = [text]
    chosen = set(choices.get("disclosures") if choices.get("disclosures") is not None else [d["id"] for d in rep.get("disclosures") or [] if d["default"]])
    disc = [d["wording"] for d in rep.get("disclosures") or [] if d["id"] in chosen and not d.get("alreadyThere")]
    if disc:
        parts.append("\n".join(disc))
    if choices.get("dropUnrelatedHashtags", True):
        tags = [t for t in tags if t.lower() not in unrelated]
    tags = list(dict.fromkeys(tags))[:3]
    if tags:
        parts.append(" ".join("#" + t for t in tags))
    return "\n\n".join(p for p in parts if p.strip()) + "\n"
