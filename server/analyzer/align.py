"""Script ↔ narration alignment. Finds script sentences that were not narrated, narration that is not in the
script, and changed wording — each with the time range in the video."""
from __future__ import annotations

import difflib
import re

from .media import fmt_ts

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _two(n):
    return ONES[n] if n < 20 else TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])


def _three(n):
    h, r = divmod(n, 100)
    out = []
    if h:
        out.append(ONES[h] + " hundred")
    if r or not h:
        out.append(_two(r))
    return " ".join(out)


def num_words(n: int) -> str:
    if 1100 <= n <= 1999 and n % 100 != 0 or 2010 <= n <= 2099:      # read like a year: 1760 → seventeen sixty
        a, b = divmod(n, 100)
        return _two(a) + " " + (("oh " + ONES[b]) if b < 10 else _two(b))
    if n < 1000:
        return _three(n)
    parts = []
    for val, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= val:
            parts.append(_three(n // val) + " " + name)
            n %= val
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def tokens(text):
    text = text.lower().replace("’", "'").replace("%", " percent")
    text = re.sub(r"(\d),(\d{3})", r"\1\2", text)
    out = []
    for t in re.findall(r"[a-z0-9']+", text):
        t = t.strip("'")
        if not t:
            continue
        if t.isdigit() and len(t) <= 10:
            out.extend(num_words(int(t)).split())
        elif re.fullmatch(r"\d+(st|nd|rd|th|s)", t):
            out.extend(num_words(int(re.match(r"\d+", t).group())).split())
        else:
            out.append(t)
    return out


def sentences(script):
    script = script.replace("\r", "")
    parts = re.split(r"(?<=[.!?])\s+|\n+", script)
    return [p.strip() for p in parts if len(tokens(p)) >= 1]


def _sim(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def align(script, words, duration):
    """words: [{start,end,word}] from speech. Returns findings + per-sentence coverage."""
    if not script or not script.strip():
        return {"findings": [], "stats": {}, "coverage": {"script": 0}, "notAssessed": "No script was supplied."}
    if not words:
        return {"findings": [], "stats": {}, "coverage": {"script": 0}, "notAssessed": "No narration was transcribed, so the script could not be compared."}
    sents = sentences(script)
    s_tok, s_idx = [], []
    for i, s in enumerate(sents):
        t = tokens(s)
        s_tok += t
        s_idx += [i] * len(t)
    n_tok, n_time = [], []
    for w in words:
        for t in tokens(w["word"]):
            n_tok.append(t)
            n_time.append((w["start"], w["end"]))
    sm = difflib.SequenceMatcher(None, s_tok, n_tok, autojunk=False)
    ops = sm.get_opcodes()
    matched = [False] * len(s_tok)
    s2n = [None] * len(s_tok)     # nearest narration time for each script token
    n_used = [False] * len(n_tok)
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            for k in range(i2 - i1):
                matched[i1 + k] = True
                s2n[i1 + k] = n_time[j1 + k]
                n_used[j1 + k] = True
        elif tag == "replace":
            # recognition errors: accept when the replaced chunks are similar strings
            a, b = " ".join(s_tok[i1:i2]), " ".join(n_tok[j1:j2])
            if _sim(a, b) >= 0.6 or (i2 - i1 <= 3 and j2 - j1 <= 3 and _sim(a, b) >= 0.45):
                for k in range(i1, i2):
                    matched[k] = True
                    s2n[k] = n_time[min(j2 - 1, j1 + (k - i1))]
                for k in range(j1, j2):
                    n_used[k] = True
    # time anchor for unmatched script tokens: nearest matched neighbour
    def anchor(k):
        for d in range(1, 400):
            for kk in (k - d, k + d):
                if 0 <= kk < len(s2n) and s2n[kk]:
                    return s2n[kk][1] if kk < k else s2n[kk][0]
        return 0.0
    f = []
    per = []
    for i, s in enumerate(sents):
        ks = [k for k in range(len(s_tok)) if s_idx[k] == i]
        if not ks:
            continue
        cov = sum(matched[k] for k in ks) / len(ks)
        times = [s2n[k] for k in ks if s2n[k]]
        st = times[0][0] if times else anchor(ks[0])
        en = times[-1][1] if times else st
        per.append({"i": i, "text": s, "coverage": round(cov, 2), "start": st, "end": en})
    # merge consecutive missing / partly-missing sentences into findings
    for p in per:
        if p["coverage"] < 0.5:
            f.append({"module": "script", "type": "script_missing", "category": "production",
                      "title": "Script line not narrated", "severity": "medium", "confidence": "high" if p["coverage"] < 0.2 else "medium",
                      "start": p["start"], "end": p["end"] if p["end"] > p["start"] else p["start"] + 1,
                      "scriptText": p["text"], "explanation": f"“{p['text']}” is in the script but is not heard in the narration (expected near {fmt_ts(p['start'])}).",
                      "suggestion": "Re-record and insert the line, or update the script if the cut was intentional."})
        elif p["coverage"] < 0.85:
            ks = [k for k in range(len(s_tok)) if s_idx[k] == p["i"] and not matched[k]]
            miss = " ".join(s_tok[k] for k in ks)
            f.append({"module": "script", "type": "script_changed", "category": "production",
                      "title": "Narration differs from the script", "severity": "low", "confidence": "medium",
                      "start": p["start"], "end": p["end"], "scriptText": p["text"], "missingWords": miss,
                      "explanation": f"Part of “{p['text']}” was not narrated as written — missing/changed: “{miss}”.",
                      "suggestion": "Check the meaning is unchanged; re-record if a fact or name was dropped."})
    # narration that isn't in the script (ad-libs, duplicated clips, wrong file)
    run = []
    for j in range(len(n_tok) + 1):
        if j < len(n_tok) and not n_used[j]:
            run.append(j); continue
        if len(run) >= 6:
            text = " ".join(n_tok[k] for k in run)
            f.append({"module": "script", "type": "narration_extra", "category": "production",
                      "title": "Narration not in the script", "severity": "low", "confidence": "medium",
                      "start": n_time[run[0]][0], "end": n_time[run[-1]][1], "narrationText": text,
                      "explanation": f"Heard but not in the script: “{text[:200]}”.",
                      "suggestion": "Confirm this was intended (ad-lib) and not a duplicated or wrong audio clip."})
        run = []
    total = len(s_tok)
    stats = {"scriptWords": total, "narratedWords": len(n_tok), "scriptCoverage": round(sum(matched) / total, 3) if total else 0,
             "sentences": len(per), "sentencesMissing": sum(p["coverage"] < 0.5 for p in per),
             "extraNarrationWords": sum(1 for u in n_used if not u)}
    return {"findings": f, "stats": stats, "sentences": per, "coverage": {"script": 1.0}}


def narration_at(words, a, b):
    return " ".join(w["word"] for w in words if w["end"] > a and w["start"] < b)
