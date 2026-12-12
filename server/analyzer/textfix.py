import math, re
from spellchecker import SpellChecker
_sp=SpellChecker(); _wf=_sp.word_frequency
_total=sum(_wf.dictionary.values())
_maxlen=max(len(w) for w in _wf.dictionary if len(w)<25)
def _cost(w):
    c=_wf.dictionary.get(w)
    if c: return -math.log(c/_total) + (6 if len(w)==1 and w not in ('a','i') else 2.5 if len(w)==1 else 0)
    return None
_fix_cache={}
def _fuzzy(w):
    """known word one edit away (OCR read E as F etc.), with a penalty"""
    if len(w)<4: return None
    if w not in _fix_cache:
        cands=[c for c in _sp.edit_distance_1(w) if c in _wf.dictionary and len(c)==len(w)]
        _fix_cache[w]=max(cands,key=lambda c:_wf.dictionary[c]) if cands else None
    return _fix_cache[w]
def segment(token):
    """Split a run-together word (THEYLAUGHEDATHISDAM) into dictionary words; keep as-is if no good split."""
    s=token.lower()
    if len(s)<4 or not s.isalpha(): return [token]
    if not token.isupper(): return [token]    # run-together words come from condensed ALL-CAPS fonts only
    if s in _wf.dictionary and (len(s)<=10 or _wf.dictionary[s]>50): return [token]
    fuzzy = token.isupper()          # OCR-repair only for caption/thumbnail style ALL-CAPS text
    n=len(s); best=[0.0]+[math.inf]*n; back=[0]*(n+1)
    word=[None]*(n+1)
    for i in range(1,n+1):
        for j in range(max(0,i-20),i):
            sub=s[j:i]; c=_cost(sub); w=sub
            if c is None:
                fx=_fuzzy(sub) if fuzzy else None
                if not fx: continue
                c=_cost(fx)+8; w=fx
            if best[j]+c<best[i]: best[i]=best[j]+c; back[i]=j; word[i]=w
    if best[n]==math.inf: return [token]
    out=[]; i=n
    while i>0: out.append(word[i]); i=back[i]
    out=out[::-1]
    if len(out)==1: return [token]
    if token.isupper(): out=[w.upper() for w in out]
    return out
def clean(text):
    out=[]
    for tok in re.findall(r"\S+", text):
        m=re.match(r"^([\"'“”‘’(]*)(.*?)([\"'“”‘’!?.,:;)…]*)$", tok); pre,core,post=m.groups()
        core=re.sub(r"(^|(?<=[A-Za-z]))[Ss](?=\d)", "$", core)        # S500 / FOUNDAS3.4 → $500 / FOUNDA$3.4
        core=re.sub(r"(?<=[A-Za-z])0(?=[A-Za-z])", "O", core)          # BR0KEN → BROKEN
        core=re.sub(r"[A-Za-z]+'[A-Za-z]{2,}", lambda m: m.group(0).replace("'", "I")
                    if m.group(0).replace("'", "i").lower() in _wf.dictionary else m.group(0), core)   # DECIS'ON → DECISION
        core=re.sub(r"(?<=[A-Za-z])1(?=[A-Za-z])", "I", core)
        parts=[]
        # split letters / money boundaries: FOUNDAS3.4MILLION → FOUNDA $3.4 MILLION
        for piece in re.findall(r"\$?\d[\d.,]*|[A-Za-z]+(?:'(?:[TtSsDdMm]|[Rr][Ee]|[Vv][Ee]|[Ll][Ll]))?(?![A-Za-z])|[^A-Za-z\d\s]+", core):
            parts += segment(piece) if piece.isalpha() else [piece]
        if parts: parts[0]=pre+parts[0]; parts[-1]=parts[-1]+post
        out+=parts
    s = " ".join(out)
    # segmentation can't see grammar: "a this" is never right where the letters were ATHIS
    return re.sub(r"\b([Aa]) ([Tt])(his|HIS)\b", lambda m: m.group(1) + m.group(2) + " " + m.group(3), s)
