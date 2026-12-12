"""Shared text helpers for the Thumbnail, Description and SEO analyzers: content words, keywords (TF-IDF against the
niche), claims (numbers, money, names), and "where in the narration is this said" lookups with timestamps."""
from __future__ import annotations

import math
import re
from collections import Counter

from .align import num_words

STOP = set("""a an the and or but of to in on for with at by from is are was were be been being it its it's this that these those as
into about how why what when who whom which you your yours we our ours they their theirs i my me mine he she his her hers them him so
not no nor do does did done can could will would shall should may might must just than then there here out up down over under again
more most very new also only even ever all any each every some such own same other too s t don doesn didn isn wasn aren weren won
one's let's i'm you're they're we're he's she's that's what's there's here's who's i've you've we've they've i'd you'd he'd she'd
we'd they'd i'll you'll he'll she'll we'll they'll am if because while until though although after before since once where
get got gets getting go goes went going make made makes come came comes take took like back still way much many well into
onto upon off ago yet ok okay oh yeah thing things something anything everything nothing someone anyone everyone people
have has had having said says say tell told knew know known""".split())
FILLER = set("""very really just actually basically literally totally simply quite so truly""".split())

_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*|\$?\d[\d,.]*\s?(?:k|m|million|billion|thousand|%|percent)?", re.I)


BENIGN = re.compile(r"\bkill(ing|er|ed)? (frost|cold|freeze|price|deal)s?\b|\bdead (of (night|winter)|end)\b|\bdeath valley\b", re.I)


def benign(text):
    """Remove everyday phrases that only look alarming ('killing frost', 'dead of winter') before sensational/violence checks."""
    return BENIGN.sub(" ", text or "")


def name_runs(text):
    """Multi-word capitalised names as they appear in sentences: 'Santa Clara Valley', 'Walt Hendry' (lower-case)."""
    runs = set()
    for line in (text or "").split("\n"):
        if line.lstrip().startswith("#"):
            continue
        for m in re.finditer(r"(?<![.!?]\s)(?<!^)\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)", line):
            runs.add(m.group(1).lower())
        for m in re.finditer(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)", line):
            runs.add(m.group(1).lower())
    return {r for r in runs if len(r.split()) >= 2}


def words(text):
    return [w.replace("’", "'") for w in _WORD.findall(text or "")]


def norm(w):
    w = (w or "").lower().replace("’", "'").strip("'-")
    if w.endswith("'s"):
        w = w[:-2]
    return w


def stem(w):
    """Very light stemming so 'laughed' matches 'laugh', 'farms' matches 'farm'."""
    w = norm(w)
    for suf in ("ingly", "edly", "ing", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    if len(w) > 4 and w[-1] == w[-2] and w[-1] not in "aeiouls":   # stopped → stopp → stop
        w = w[:-1]
    if len(w) > 4 and w.endswith("e"):                                # machine / machines → machin
        w = w[:-1]
    return w


def content_words(text, min_len=3):
    out = []
    for w in words(text):
        n = norm(w)
        if not n or n in STOP or (len(n) < min_len and not n[0].isdigit()):
            continue
        out.append(n)
    return out


# ---------------------------------------------------------------- numbers & claims
_MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "billion": 1e9, "b": 1e9}
NUM = re.compile(r"(?P<cur>[$£€])?\s?(?P<n>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(?P<mult>k\b|m\b|b\b|thousand|million|billion)?\s?(?P<pct>%|percent)?", re.I)
_WN = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                     "seventeen eighteen nineteen".split())}
_WN.update({w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"})


def numbers(text):
    """[(value, is_money, is_percent, raw)] for every number written with digits."""
    out = []
    for m in NUM.finditer(text or ""):
        raw = m.group(0).strip()
        n = m.group("n")
        if m.group("cur") and re.fullmatch(r"\d{1,3}(\.\d{3})+", n):      # OCR reads $5,000 as $5.000
            n = n.replace(".", "")
        try:
            v = float(n.replace(",", ""))
        except ValueError:
            continue
        if m.group("mult"):
            v *= _MULT[m.group("mult").lower()]
        out.append((v, bool(m.group("cur")) or bool(re.search(r"\bdollars?\b", (text or "")[m.end():m.end() + 9], re.I)), bool(m.group("pct")), raw))
    return out


def spoken_numbers(text):
    """Numbers said in words in a transcript ("five hundred dollars", "3.4 million", "forty") → set of values."""
    vals = {v for v, *_ in numbers(text)}
    toks = re.findall(r"[a-z]+|\d+(?:\.\d+)?", (text or "").lower().replace("-", " "))
    cur = None
    total = 0
    for t in toks + ["."]:
        if t in _WN:
            cur = (cur or 0) + _WN[t]
        elif t == "hundred" and cur is not None:
            cur *= 100
        elif t in ("thousand", "million", "billion") and (cur is not None):
            total += cur * _MULT[t]
            vals.add(total)
            cur = None
        elif re.fullmatch(r"\d+(?:\.\d+)?", t):
            cur = float(t)
        elif t == "and" and cur is not None:
            continue
        else:
            if cur is not None:
                vals.add(total + cur)
            elif total:
                vals.add(total)
            cur, total = None, 0
    return {round(v, 2) for v in vals}


def number_supported(value, said_values):
    return any(abs(value - s) <= max(0.01, abs(value) * 0.02) for s in said_values)


def proper_nouns(text):
    """Capitalised words that are not sentence starts (likely names/places)."""
    out = []
    for sent in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        ws = re.findall(r"[A-Za-z][A-Za-z'’-]+", sent)
        for i, w in enumerate(ws):
            if i > 0 and w[0].isupper() and not w.isupper() and norm(w) not in STOP and len(w) > 2:
                out.append(w)
    return out


# ---------------------------------------------------------------- transcript lookups
def seg_index(segments):
    """Pre-tokenise transcript segments: [(start, end, stems set, text)]."""
    return [(s.get("start", 0), s.get("end", s.get("start", 0)), {stem(w) for w in content_words(s.get("text", ""), 2)}, s.get("text", ""))
            for s in segments or []]


def find_term(idx, term, window=2):
    """Times where all content words of `term` are said within `window` neighbouring segments. Returns [start, ...]."""
    need = {stem(w) for w in content_words(term, 2)}
    if not need:
        return []
    hits = []
    for i in range(len(idx)):
        got = set()
        for j in range(i, min(len(idx), i + window)):
            got |= idx[j][2]
        if need <= got:
            at = next(idx[j][0] for j in range(i, min(len(idx), i + window)) if idx[j][2] & need)
            if not hits or at - hits[-1] > 20:
                hits.append(at)
    return hits


def find_number(segments, value):
    for s in segments or []:
        if number_supported(value, spoken_numbers(s.get("text", ""))):
            return s.get("start", 0)
    return None


# ---------------------------------------------------------------- keywords (TF-IDF against the niche)
def ngrams(toks, n):
    return [" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1)]


LINKS = {"of", "for", "from", "in", "on"}


def phrase_chunks(sent):
    """Runs of words that belong together: broken at punctuation and at function words (except a few linking words
    like 'of', 'for' inside a phrase: 'protection of apricot trees')."""
    chunks, cur = [], []
    for tok in re.findall(r"[A-Za-z][A-Za-z'’-]*|\$?\d[\d,.]*|[,;:()\"“”—–]", sent):
        n = norm(tok)
        if not n or tok in ",;:()\"“”—–":
            chunks.append(cur); cur = []
            continue
        if n in STOP and n not in LINKS:
            chunks.append(cur); cur = []
            continue
        cur.append(n)
    chunks.append(cur)
    return [c for c in chunks if c]


def keyword_counts(text):
    c = Counter()
    for sent in re.split(r"(?<=[.!?])\s+|\n+", text or ""):       # phrases never run across sentences
        for ch in phrase_chunks(sent):
            words_ = [w for w in ch if w not in LINKS and (len(w) >= 3 or w[0].isdigit())]
            c.update(words_)
            for n in (2, 3, 4):
                for i in range(len(ch) - n + 1):
                    g = ch[i:i + n]
                    if g[0] in LINKS or g[-1] in LINKS or sum(w in LINKS for w in g) > 1:
                        continue
                    c[" ".join(g)] += 1
    return c


_COMMON = {}


def common_words(n=3000):
    """The n most frequent English words (from the spell checker's frequency list) — too generic to target alone."""
    if n not in _COMMON:
        try:
            from spellchecker import SpellChecker
            wf = SpellChecker().word_frequency
            _COMMON[n] = {w for w, _ in wf.dictionary.most_common(n)}
        except Exception:
            _COMMON[n] = set()
    return _COMMON[n]


def idf(docs_counts):
    N = len(docs_counts)
    df = Counter()
    for c in docs_counts:
        df.update(set(c))
    return {k: math.log((N + 1) / (v + 1)) + 1 for k, v in df.items()}, N


def keywords(text, idf_map=None, n_docs=0, top=20, boost=()):
    """Distinctive terms of `text`: frequency × rarity in the niche corpus. `boost` terms (e.g. title words) get extra weight."""
    c = keyword_counts(text)
    boost = {stem(b) for b in boost}
    scored = []
    common = common_words()
    for k, f in c.items():
        if f < 2 and not any(stem(w) in boost for w in k.split()):
            continue
        parts = k.split()
        if parts[0] in LINKS or parts[-1] in LINKS:
            continue
        rar = (idf_map or {}).get(k, math.log(n_docs + 1) + 1 if n_docs else 1.0)
        bonus = 1.0 + 0.6 * sum(1 for w in k.split() if stem(w) in boost)
        ln = len(k.split())
        generic = 0.35 if ln == 1 and k in common and stem(k) not in boost else 1.0
        scored.append((f * rar * bonus * generic * (1.25 if ln > 1 else 1.0), k, f))
    scored.sort(reverse=True)
    names = name_runs(text)
    cnt = {k: f for k, f in c.items()}

    def cuts_name(k):
        for nm in names:
            if nm in k:
                continue
            nw = nm.split()
            kw_ = k.split()
            # the phrase holds part of the name at its edge, but not the whole name
            for i in range(1, len(nw)):
                if " ".join(kw_[-i:]) == " ".join(nw[:i]) or " ".join(kw_[:i]) == " ".join(nw[-i:]):
                    return True
        return False

    def padded(k):
        """Long phrases (3+ words) padded with a generic edge word — 'apricot orchard near', 'year of apricots' when the
        shorter phrase carries the meaning. Two-word phrases ('frost protection', 'killing frost') are never trimmed."""
        p_ = k.split()
        if len(p_) < 3:
            return any(e in STOP or e[0].isdigit() for e in (p_[0], p_[-1])) if len(p_) == 2 else False
        for sub, edge in ((" ".join(p_[:-1]), p_[-1]), (" ".join(p_[1:]), p_[0])):
            if sub in cnt and (edge in common or edge in STOP or edge[0].isdigit()) and sub.split()[0] not in LINKS and sub.split()[-1] not in LINKS:
                return True
        return False

    nexts = {}
    for g in cnt:
        parts = g.split()
        if len(parts) >= 2:
            nexts.setdefault(" ".join(parts[:-1]), []).append(cnt[g])
            nexts.setdefault("<" + " ".join(parts[1:]), []).append(cnt[g])

    def fragment(k):
        """A phrase that is always continued by the same word is a cut-off piece of a longer phrase ('lit four hundred smudge')."""
        if len(k.split()) < 2:
            return False
        return any(n == cnt[k] for n in nexts.get(k, [])) or any(n == cnt[k] for n in nexts.get("<" + k, []))

    scored = [x for x in scored if not cuts_name(x[1]) and not padded(x[1]) and not (len(x[1].split()) >= 3 and fragment(x[1]))]
    out, seen = [], set()
    for s, k, f in scored:
        parts = k.split()
        if any(k in o for o in seen) and len(parts) == 1:
            continue
        seen.add(k)
        out.append({"term": k, "count": f, "score": round(s, 2)})
        if len(out) >= top:
            break
    return out


def shingles(text, n=6):
    t = [norm(w) for w in words(text)]
    return {" ".join(t[i:i + n]) for i in range(len(t) - n + 1)}


def jaccard(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


def title_case(s):
    small = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "at", "by", "vs"}
    ws = s.split()
    return " ".join(w if w.isupper() and len(w) > 1 else (w.lower() if i and w.lower() in small else w[:1].upper() + w[1:].lower()) for i, w in enumerate(ws))


def ts(t):
    t = int(max(0, t or 0))
    h, m, s = t // 3600, (t % 3600) // 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_ts(s):
    p = [int(x) for x in s.split(":")]
    return p[0] * 3600 + p[1] * 60 + p[2] if len(p) == 3 else p[0] * 60 + p[1]
