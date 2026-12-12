"""Policy review. Every rule links to the official YouTube page it comes from, with the date it was checked.

The tool never claims YouTube *will* or *did* decide something unless you tell it YouTube's decision
(that is the only way a row becomes "YouTube-Confirmed Violation"). Percent cut-offs used below are this
tool's own review heuristics for deciding what to show a human — they are NOT YouTube thresholds, and the
report says so."""
from __future__ import annotations

import re

from .media import fmt_ts

CHECKED = "2026-11-23"
SOURCES = {
    "monetization": ("YouTube channel monetization policies", "https://support.google.com/youtube/answer/1311392"),
    "kids": ("Best practices for kids & family content (quality principles)", "https://support.google.com/youtube/answer/10774223"),
    "ypp_rejected": ("YPP application rejected — what to do", "https://support.google.com/youtube/answer/9235730"),
    "appeal": ("Appeal a YPP decision", "https://support.google.com/youtube/answer/9564590"),
    "disabled": ("Monetization disabled on a channel", "https://support.google.com/youtube/answer/1727191"),
    "synthetic": ("Disclosing altered or synthetic content", "https://support.google.com/youtube/answer/14328491"),
    "spam": ("Spam, deceptive practices & scams policies", "https://support.google.com/youtube/answer/2801973"),
    "fake_engagement": ("Fake engagement policy", "https://support.google.com/youtube/answer/3399767"),
    "strike": ("Copyright strike basics", "https://support.google.com/youtube/answer/2814000"),
    "fair_use_faq": ("Frequently asked questions about fair use", "https://support.google.com/youtube/answer/6396261"),
    "fair_use": ("Fair use on YouTube", "https://support.google.com/youtube/answer/9783148"),
    "afg": ("Advertiser-friendly content guidelines", "https://support.google.com/youtube/answer/6162278"),
    "limited_ads": ("“Limited or no ads” explained", "https://support.google.com/youtube/answer/9269824"),
    "afg_updates": ("Updates to advertiser-friendly guidelines", "https://support.google.com/youtube/answer/9725604"),
    "cg": ("Community Guidelines", "https://support.google.com/youtube/answer/9288567"),
    "thumbs": ("Thumbnails policy", "https://support.google.com/youtube/answer/9229980"),
    "hashtags": ("Hashtags on YouTube (rules for using hashtags)", "https://support.google.com/youtube/answer/6390658"),
    "chapters": ("Video chapters", "https://support.google.com/youtube/answer/9884579"),
    "tags": ("Add tags to your YouTube videos", "https://support.google.com/youtube/answer/146402"),
    "paid_promo": ("Add branded content restrictions & disclosure labels (paid promotion)", "https://support.google.com/youtube/answer/154235"),
}
STATUSES = ["YouTube-Confirmed Violation", "Potential Violation", "Needs Human Review", "No Issue Detected", "Not Assessed"]
RANK = {s: i for i, s in enumerate(STATUSES)}


def src(*keys):
    return [{"name": SOURCES[k][0], "url": SOURCES[k][1], "checked": CHECKED} for k in keys]


# ---------------------------------------------------------------- guardrails on any advice the tool prints
BANNED = [
    (r"\b(hide|conceal|mask|disguise)\b[^.]{0,60}\b(ai|a\.i\.|synthetic|artificial)\b", "advice to hide AI use"),
    (r"\b(don'?t|do not|avoid|skip|never|remove)\b[^.]{0,30}\b(disclos|label)\w*[^.]{0,30}\b(ai|synthetic|altered)\b", "advice to hide AI use"),
    (r"\b(under|less than|below|shorter than)\s*(10|ten)\s*(s|sec|seconds)\b[^.]{0,40}\b(safe|fine|allowed|ok|okay|won'?t)", "“under 10 seconds is safe” myth"),
    (r"\b(8|eight)[- ]?min(ute)?s?\b[^.]{0,60}\b(monetiz|ypp|require|rule|need)", "invented 8-minute rule"),
    (r"\b5[, ]?000\s*words\b", "invented word-count rule"),
    (r"\b(3|three)\s*(uploads|videos)\s*(a|per)\s*week\b", "invented upload-frequency rule"),
    (r"\b(disclaimer|credit|voice[- ]?over|watermark)\b[^.]{0,60}\b(protect|makes? it (safe|fair|legal)|avoid (a )?(claim|strike)|automatic)", "treating a disclaimer/credit/voiceover/watermark as automatic protection"),
    (r"\bdelete\b[^.]{0,40}\b(video|upload)\b[^.]{0,40}\b(strike|claim)\b", "deleting a video to remove a strike"),
    (r"\bdelete\b[^.]{0,40}\bvideos?\b[^.]{0,40}\b(before|then)\b[^.]{0,20}\b(appeal|reapply)", "deleting videos before an appeal"),
]


def lint(text):
    """Returns the reason if text contains banned advice, else None."""
    t = (text or "").lower()
    for pat, why in BANNED:
        if re.search(pat, t):
            return why
    return None


def clean_advice(items, log):
    out = []
    for s in items or []:
        why = lint(s if isinstance(s, str) else str(s))
        if why:
            log.append({"removed": s, "reason": why})
        else:
            out.append(s)
    return out


# ---------------------------------------------------------------- keyword lists
PROFANITY = ["fuck", "fucking", "motherfucker", "shit", "bullshit", "bitch", "cunt", "asshole", "dick", "bastard", "damn", "hell", "crap", "piss"]
STRONG = {"fuck", "fucking", "motherfucker", "cunt", "shit", "bullshit", "bitch", "asshole"}
SENSITIVE_AD = {
    "violence & tragedy": ["murder", "killed", "killing", "massacre", "shooting", "stabbing", "war", "bomb", "terror", "dead bodies", "corpse", "blood", "gore", "suicide", "execution", "torture", "genocide", "disaster", "explosion"],
    "drugs & alcohol": ["cocaine", "heroin", "meth", "overdose", "drug dealer", "weed", "marijuana", "drunk"],
    "adult & sexual": ["sex", "sexual", "porn", "nude", "naked", "prostitut"],
    "controversial issues": ["abortion", "abuse", "self-harm", "eating disorder"],
}
PERSONA_TOPICS = {
    "health": ["health", "medical", "doctor", "disease", "symptom", "treatment", "cure", "medicine", "diet", "cancer", "diabetes", "vaccine", "mental health"],
    "legal": ["legal advice", "lawyer", "court", "lawsuit", "visa", "immigration", "attorney"],
    "financial": ["invest", "stock market", "crypto", "bitcoin", "trading", "finance", "financial advice", "tax", "retire", "forex", "portfolio"],
    "political & news": ["election", "president", "government", "politic", "minister", "parliament", "congress", "breaking news", "vote"],
}


PREFIX_WORDS = {"prostitut", "shock", "disgust", "fuck", "motherfuck", "shit", "bitch", "piss", "terror"}


def word_rx(w):
    """Whole word plus simple endings: 'war' matches war/wars but not warm/warned; 'kill' style stems listed in PREFIX_WORDS match as prefixes."""
    return r"\b" + re.escape(w) + (r"\w*" if w in PREFIX_WORDS else r"(?:s|es|ed|d|ing|er|ers)?\b")


def _hits(text, words):
    t = " " + re.sub(r"[^a-z0-9' -]", " ", (text or "").lower()) + " "
    return sorted({w for w in words if re.search(word_rx(w), t)})


def _ev(f, idx):
    return {"findingId": idx, "time": fmt_ts(f.get("start", 0)) + (f"–{fmt_ts(f['end'])}" if f.get("end") and f["end"] - f.get("start", 0) > 1 else ""),
            "text": f.get("title")}


def _row(group, title, status, sources, explanation, evidence=(), severity="—", confidence="—", corrections=(), missing=(), note=None):
    return {"group": group, "title": title, "status": status, "sources": sources, "explanation": explanation, "evidence": list(evidence),
            "severity": severity, "confidence": confidence, "corrections": list(corrections), "missing": list(missing), "note": note}


def review(R, ctx, title="", description="", thumbnail_text="", script=""):
    """R: dict of module results (visual, audio, speech, script, text, sources, ai, compare). ctx: user answers.
    Returns {rows, adRows, copyrightRows, verdicts, guardrails, appeal}."""
    dur = R["info"]["duration"] or 1
    allf = R["findings"]
    by = lambda *types: [(i, f) for i, f in enumerate(allf) if f["type"] in types]
    dec = ctx.get("decisions") or {}
    vstats = R.get("visual", {}).get("stats", {})
    sp = R.get("speech", {}).get("stats", {})
    words = R.get("words") or []
    narration = " ".join(w["word"] for w in words)
    srcsum = R.get("sources", {}).get("summary", {})
    supplied = R.get("supplied", {})
    rows = []
    heur = "Cut-offs used here are this tool's review heuristics, not YouTube rules."

    # 1 ---------------------------------------------------------------- Reused content
    ref = by("reference_match", "own_reuse")
    lic = by("source_match")
    ref_secs = sum(f["end"] - f["start"] for _, f in ref)
    lic_secs = sum(f["end"] - f["start"] for _, f in lic)
    narr = [f.get("narrationShare") for _, f in ref + lic if f.get("narrationShare") is not None]
    narr_avg = sum(narr) / len(narr) if narr else None
    missing = []
    if not supplied.get("reference"):
        missing.append("Reference media (competitor videos you suspect overlap with) — reuse of other channels' footage can only be detected against files you supply.")
    if not supplied.get("own"):
        missing.append("Your earlier uploads (folder of video files) — to check re-use across your own channel.")
    if not supplied.get("assets"):
        missing.append("Your source/asset folder — to separate licensed stock from unknown footage.")
    if dec.get("ypp") == "reused":
        st = "YouTube-Confirmed Violation"
    elif ref_secs / dur >= 0.25 and (narr_avg is None or narr_avg < 0.3):
        st = "Potential Violation"
    elif ref or (lic_secs / dur >= 0.5 and (narr_avg is not None and narr_avg < 0.3)):
        st = "Needs Human Review"
    elif not supplied.get("reference") and not supplied.get("own"):
        st = "Not Assessed"      # licensed-source matching alone can't show reuse of other people's videos
    else:
        st = "No Issue Detected"
    exp = (f"Footage matching others' or your earlier videos: {ref_secs:.0f} s ({ref_secs / dur:.0%} of the video). "
           f"Matching your licensed sources: {lic_secs:.0f} s. " + (f"Narration covers about {narr_avg:.0%} of the matched footage. " if narr_avg is not None else "") +
           "YouTube treats reused content as a channel-wide monetization question that is separate from copyright: even content you have permission to use "
           "can be reused content if you don't add significant original commentary, modification or educational value. " + heur)
    if st == "Not Assessed":
        exp = "No reference media or earlier uploads were supplied, so reuse of other videos could not be compared. " + exp
    rows.append(_row("Reused Content", "Reused content", st, src("monetization"), exp, [_ev(f, i) for i, f in ref + lic][:20],
                     "high" if st == "Potential Violation" else "medium" if st == "Needs Human Review" else "—",
                     "medium" if ref else "—",
                     ["Add your own narration/analysis over every borrowed clip — explain, compare or critique rather than just playing it.",
                      "Replace long stretches of borrowed footage with your own visuals.",
                      "Keep licences for stock/footage you use (licences don't replace original commentary for this policy)."] if st not in ("No Issue Detected", "Not Assessed") else [],
                     missing, note="YouTube reviewers look at a channel's main theme, most viewed and newest videos — one video can't settle a channel-level decision."))

    # 2 ---------------------------------------------------------------- Repetitive / mass-produced (channel level)
    own = (R.get("compare") or {}).get("own")
    ev, corr, miss2 = [], [], []
    if dec.get("ypp") == "inauthentic":
        st = "YouTube-Confirmed Violation"
    elif not own or not own.get("videosCompared"):
        st = "Not Assessed"
        miss2.append("Your own channel's JSON pack (scrape your channel on the Channel JSON Scraper page and select it as “Your channel”) — mass-production is judged across uploads, not one video.")
    else:
        top = own["closest"][0] if own["closest"] else None
        if top and top["scriptOverlap"] >= 0.5:
            st = "Potential Violation"
        elif top and top["scriptOverlap"] >= 0.2:
            st = "Needs Human Review"
        else:
            st = "No Issue Detected"
        for c in own["closest"][:3]:
            ev.append({"findingId": None, "time": "channel", "text": f"{c['scriptOverlap']:.0%} script overlap with “{c['title']}”"})
        if st != "No Issue Detected":
            corr = ["Make each upload's script distinct: new research, new structure and new examples rather than the same template with names swapped.",
                    "Vary format, visuals and narration delivery across uploads."]
    rows.append(_row("Repetitive / Mass-Produced", "Mass-produced or template content across your uploads", st, src("monetization"),
                     "Compares this script with your channel's earlier transcripts (5-word phrase overlap). " + heur, ev,
                     "high" if st == "Potential Violation" else "medium" if st == "Needs Human Review" else "—",
                     "medium" if ev else "—", corr, miss2,
                     note="Channel-level conclusions are incomplete without your own uploads."))

    # 3 ---------------------------------------------------------------- Generic or repetitive (inauthentic) inside this video
    rep_share = vstats.get("repeatedShare") or 0
    seqs = by("repeated_sequence", "repeated_animation")
    mono = by("monotone")
    static_secs = sum(f["end"] - f["start"] for _, f in by("long_static"))
    signals = []
    if rep_share >= 0.15:
        signals.append(f"{rep_share:.0%} of the runtime re-shows images already used")
    if len(seqs) >= 1:
        signals.append(f"{len(seqs)} repeated sequences/animations")
    if mono:
        signals.append("flat, monotone narration")
    if static_secs / dur >= 0.4:
        signals.append(f"{static_secs / dur:.0%} of the video is long-held still images")
    if dec.get("ypp") == "inauthentic":
        st = "YouTube-Confirmed Violation"
    elif rep_share >= 0.4 or len(signals) >= 3:
        st = "Potential Violation"
    elif signals:
        st = "Needs Human Review"
    elif not R.get("visual", {}).get("coverage", {}).get("visual"):
        st = "Not Assessed"
    else:
        st = "No Issue Detected"
    rows.append(_row("Generic or Repetitive", "Generic or repetitive content (YouTube renamed this “inauthentic content” on 15 July 2025)", st, src("monetization"),
                     ("Signals found: " + "; ".join(signals) + ". " if signals else "No strong repetition signals inside this video. ") +
                     "The policy is about content that is mass-produced or repetitive, with little variation between videos or within them. " + heur,
                     [_ev(f, i) for i, f in by("repeated_image", "repeated_sequence", "repeated_animation", "monotone", "long_static")][:20],
                     "high" if st == "Potential Violation" else "medium" if st == "Needs Human Review" else "—",
                     "medium" if signals else "—",
                     ["Replace repeated images with new visuals that match each new point.", "Vary pacing and delivery; re-record flat sections.",
                      "Make sure every section adds information the viewer hasn't already seen."] if signals else []))

    # 4 ---------------------------------------------------------------- Unsatisfying or off-putting
    u_sig, u_ev = [], []
    for types, label in ((("black_gap",), "black screens"), (("quality_drop",), "blurry sections"), (("clipping", "volume_jump"), "harsh/loud audio"),
                         (("visual_glitch",), "possible visual glitches (AI check)"), (("silence", "vo_break"), "gaps in the audio")):
        hits = [(i, f) for i, f in by(*types) if f.get("confidence") != "low"]   # unverified AI hints don't drive a policy status
        if hits:
            u_sig.append(f"{len(hits)} × {label}")
            u_ev += [_ev(f, i) for i, f in hits]
    speech_share = sp.get("speechShare")
    if static_secs / dur >= 0.6 and (speech_share is not None and speech_share < 0.2):
        st = "Potential Violation"
    elif len(u_sig) >= 2 or static_secs / dur >= 0.4:
        st = "Needs Human Review"
    elif not R.get("visual", {}).get("coverage", {}).get("visual"):
        st = "Not Assessed"
    else:
        st = "No Issue Detected"
    rows.append(_row("Unsatisfying or Off-Putting", "Unsatisfying or off-putting viewing experience", st, src("monetization"),
                     ("Found: " + "; ".join(u_sig) + ". " if u_sig else "No major viewing-experience problems found. ") +
                     "These production problems feed this review but are listed separately under Production. " + heur, u_ev[:20],
                     "medium" if st != "No Issue Detected" and st != "Not Assessed" else "—", "medium" if u_sig else "—",
                     ["Fix the production issues in the checklist, starting with the highest severity."] if u_sig else []))

    # 5 ---------------------------------------------------------------- Other monetization / Community Guidelines concerns
    subs = []
    topic_text = " ".join([title, description, script or narration])
    topics = {k: _hits(topic_text, v) for k, v in PERSONA_TOPICS.items()}
    topics = {k: v for k, v in topics.items() if len(v) >= 3}          # a topic needs several distinct signals, not one word
    persona = ctx.get("aiPersona")
    if persona is None:
        subs.append(("AI persona on sensitive topics", "Not Assessed", "Tell the tool whether the video uses an AI-generated presenter/persona.", src("monetization"), []))
    elif persona and topics and ctx.get("personaAsExpert") is not False:
        st = "Potential Violation" if ctx.get("personaAsExpert") else "Needs Human Review"
        subs.append(("AI persona on sensitive topics", st,
                     f"An AI persona is used and the topic touches {', '.join(topics)} ({'; '.join(', '.join(v[:4]) for v in topics.values())}). "
                     "The monetization policy restricts channels that use AI personas presented as real human experts on health, legal, financial or political topics.",
                     src("monetization"), ["Don't present an AI persona as a real human expert; state plainly that the presenter is AI-generated.",
                                           "Have a qualified person review the claims."]))
    else:
        subs.append(("AI persona on sensitive topics", "No Issue Detected", "No AI persona on a sensitive topic (from your answers and the topic scan).", src("monetization"), []))
    kids = ctx.get("madeForKids")
    if kids is None:
        subs.append(("Kids & family quality principles", "Not Assessed", "Tell the tool whether the video is made for kids.", src("kids", "monetization"), []))
    elif kids:
        subs.append(("Kids & family quality principles", "Needs Human Review",
                     "Made-for-kids content is checked against YouTube's quality principles for kids and family content; these need a human judgement, so review the official list.",
                     src("kids", "monetization"), ["Review the video against each of the official quality principles linked here."]))
    realistic = (R.get("ai") or {}).get("stats", {}).get("realisticAiFrames", 0)
    if ctx.get("aiVisuals") == "realistic" or realistic:
        subs.append(("Altered or synthetic content disclosure", "Needs Human Review",
                     ("The local AI check flagged realistic-looking AI imagery in " + f"{realistic} frame(s). " if realistic else "") +
                     "Realistic altered or synthetic content needs the disclosure setting in YouTube Studio. YouTube says disclosure won't limit a video's audience or its eligibility to earn money.",
                     src("synthetic"), ["Turn on the “altered or synthetic content” disclosure when uploading."]))
    elif ctx.get("aiVisuals") is None and not (R.get("ai") or {}).get("stats"):
        subs.append(("Altered or synthetic content disclosure", "Not Assessed", "Tell the tool whether realistic AI visuals or voice cloning are used.", src("synthetic"), []))
    else:
        subs.append(("Altered or synthetic content disclosure", "No Issue Detected", "No realistic synthetic content reported or detected.", src("synthetic"), []))
    # misleading metadata: title/thumbnail promise vs what is said
    kw = [w for w in re.findall(r"[a-z]{4,}", (title or "").lower()) if w not in {"this", "that", "with", "from", "what", "when", "they", "their", "your", "about", "were", "have", "will", "into", "than", "then"}]
    said = narration.lower()
    if kw and narration:
        missing_kw = [w for w in kw if w[:5] not in said]
        if len(missing_kw) / len(kw) > 0.6:
            subs.append(("Misleading metadata (spam & deceptive practices)", "Needs Human Review",
                         f"Most of the title's key words are never said in the video ({', '.join(missing_kw[:8])}). Titles or thumbnails that promise something the video doesn't deliver can fall under the spam & deceptive practices policy.",
                         src("spam"), ["Make sure the video delivers what the title and thumbnail promise."]))
        else:
            subs.append(("Misleading metadata (spam & deceptive practices)", "No Issue Detected", "The title's topic is covered in the narration.", src("spam"), []))
    else:
        subs.append(("Misleading metadata (spam & deceptive practices)", "Not Assessed", "Needs both a title and transcribed narration.", src("spam"), []))
    if thumbnail_text and narration:
        tw = [w for w in re.findall(r"[a-z]{4,}", thumbnail_text.lower())]
        miss = [w for w in tw if w[:5] not in said]
        if tw and len(miss) / len(tw) > 0.6:
            subs.append(("Thumbnail text vs video", "Needs Human Review", f"Thumbnail words not said in the video: {', '.join(miss[:8])}.", src("spam"),
                         ["Check the thumbnail's claim is shown or explained in the video."]))
    subs.append(("Fake engagement", "Not Assessed", "Can't be judged from a video file (it is about views, likes, subscribers and comments).", src("fake_engagement"), []))
    worst = min((s[1] for s in subs), key=lambda s: RANK[s])
    rows.append(_row("Other Monetization / Community Guidelines", "Other monetization & Community Guidelines concerns", worst, src("monetization", "cg"),
                     "Worst result of the sub-checks below.", [], "medium" if worst in ("Potential Violation", "Needs Human Review") else "—", "—",
                     [c for s in subs for c in s[4]], [s[2] for s in subs if s[1] == "Not Assessed"]))
    na = [s for s in subs if s[1] == "Not Assessed" and s[0] != "Fake engagement"]
    if na and worst in ("No Issue Detected", "Not Assessed"):
        rows[-1]["note"] = f"Partly assessed: {len(subs) - len(na) - 1} of {len(subs) - 1} sub-checks could run — see “missing” for what to add."
    rows[-1]["subChecks"] = [{"title": s[0], "status": s[1], "explanation": s[2], "sources": s[3], "corrections": s[4]} for s in subs]

    # ---------------------------------------------------------------- Ad suitability (separate from YPP)
    ad = []
    first7 = " ".join(w["word"] for w in words if w["start"] < 7)
    prof_all = _hits(narration, PROFANITY)
    prof_7 = _hits(first7, PROFANITY)
    strong_all = [p for p in prof_all if p in STRONG]
    if dec.get("limitedAds"):
        ad.append(_row("Ad suitability", "Advertiser-friendly guidelines", "YouTube-Confirmed Violation", src("limited_ads", "afg"),
                       "You reported that YouTube gave this video limited or no ads.", missing=["Request human review in YouTube Studio if you think the decision is wrong."]))
    if prof_7:
        ad.append(_row("Ad suitability", "Profanity in the first seven seconds", "Potential Violation", src("afg_updates", "afg"),
                       f"Heard in the first 7 s: {', '.join(prof_7)}. YouTube's ad guidelines treat profanity at the very start of a video more strictly than later in it.",
                       severity="medium", confidence="medium", corrections=["Remove or bleep profanity in the opening seconds."]))
    elif strong_all:
        ad.append(_row("Ad suitability", "Strong profanity", "Needs Human Review", src("afg"), f"Heard: {', '.join(strong_all)}. Frequency and context decide the ad outcome.",
                       severity="low", confidence="medium", corrections=["Reduce or bleep strong profanity if you want full ads."]))
    body = re.sub(r"killing (frost|cold|freeze)|dead of (night|winter)|war on|bomb(ed)? the test", " ", " ".join([description, narration]).lower())
    sens = {}
    for k, v in SENSITIVE_AD.items():
        cnt = {w: len(re.findall(word_rx(w), body)) for w in v}
        cnt = {w: c for w, c in cnt.items() if c}
        if sum(cnt.values()) >= 3:                   # a topic, not a single word in passing
            sens[k] = [f"{w} ×{c}" for w, c in sorted(cnt.items(), key=lambda x: -x[1])]
    if sens:
        ad.append(_row("Ad suitability", "Sensitive topics", "Needs Human Review", src("afg", "limited_ads"),
                       "Topics mentioned: " + "; ".join(f"{k}: {', '.join(v[:6])}" for k, v in sens.items()) +
                       ". These topics are often fine when discussed factually/educationally; graphic detail or a shocking thumbnail/title is what usually limits ads.",
                       severity="low", confidence="low", corrections=["Keep descriptions factual, avoid graphic detail, and keep the title/thumbnail non-shocking."]))
    if not ad:
        ad.append(_row("Ad suitability", "Advertiser-friendly guidelines", "No Issue Detected" if narration else "Not Assessed", src("afg"),
                       "No profanity or sensitive-topic keywords found in the narration, title and description." if narration else "No narration was transcribed."))

    # ---------------------------------------------------------------- Copyright (separate from YPP and ads)
    cr = []
    if dec.get("strike") or dec.get("claim"):
        cr.append(_row("Copyright", "Copyright claim/strike reported", "YouTube-Confirmed Violation", src("strike"),
                       "You reported a copyright " + ("strike" if dec.get("strike") else "claim") + " on this video. Deleting the video won't resolve a strike.",
                       corrections=["Wait for the strike to expire, get a retraction from the claimant, or file a counter notification if you believe it's a mistake."]))
    wm = by("stock_watermark")
    if wm:
        cr.append(_row("Copyright", "Watermarked stock footage", "Potential Violation", src("fair_use_faq", "strike"),
                       "Stock-site watermarks are visible — this usually means preview files were used without a licence.", [_ev(f, i) for i, f in wm],
                       "high", "medium", ["Replace with licensed, watermark-free files and keep the licences."]))
    refm = by("reference_match")
    if refm:
        cr.append(_row("Copyright", "Footage matching other channels' videos", "Needs Human Review", src("fair_use_faq", "fair_use"),
                       "Matches are visual similarity, not proof of infringement. Credits, “no copyright intended” disclaimers or adding some of your own material don't automatically make use fair; even a few seconds can be claimed.",
                       [_ev(f, i) for i, f in refm][:20], "medium", "medium", ["Confirm you have rights to each matched clip, or replace it."]))
    cr.append(_row("Copyright", "Music & sound effects", "Not Assessed", src("fair_use_faq"),
                   "The tool can't identify songs or sound-effect libraries. Even short music clips can be claimed.",
                   missing=["Licences for all music and SFX used."]))

    # ---------------------------------------------------------------- guardrails over every piece of advice
    glog = []
    for r_ in rows + ad + cr:
        r_["corrections"] = clean_advice(r_["corrections"], glog)
        for s in r_.get("subChecks", []):
            s["corrections"] = clean_advice(s["corrections"], glog)
    for f in allf:
        if f.get("suggestion") and lint(f["suggestion"]):
            glog.append({"removed": f["suggestion"], "reason": lint(f["suggestion"])})
            f["suggestion"] = ""

    # ---------------------------------------------------------------- verdicts
    prod = [f for f in allf if f.get("category") == "production"]
    high = [f for f in prod if f["severity"] == "high"]
    med = [f for f in prod if f["severity"] == "medium"]
    production = "Needs revision" if high or len(med) >= 3 else "Ready for final review"
    core = rows[:4]
    if any(r_["status"] in ("Potential Violation", "YouTube-Confirmed Violation") for r_ in rows + ad + cr):
        policy = "Potential violations identified"
    elif any(r_["status"] == "Not Assessed" for r_ in core):
        policy = "Insufficient evidence"
    else:
        policy = "No issue detected in completed checks"
    return {"rows": rows, "adRows": ad, "copyrightRows": cr, "guardrails": glog,
            "verdicts": {"production": production, "policy": policy,
                         "needsReview": sum(r_["status"] == "Needs Human Review" for r_ in rows + ad + cr),
                         "productionCounts": {"high": len(high), "medium": len(med), "low": len(prod) - len(high) - len(med)}},
            "appeal": appeal_info(), "heuristicNote": heur}


def appeal_info():
    return {
        "points": [
            "If your YPP application is rejected you can appeal the decision within 21 days, or reapply later.",
            "Reapplying: use the date shown in your rejection notice and in YouTube Studio — the waiting period depends on your case, so don't assume a fixed number of days.",
            "Don't delete videos before appealing: reviewers look at the channel as it is when they review the appeal.",
            "Fix the issues across the channel (main theme, most viewed and newest videos) before reapplying — one fixed video doesn't change a channel-level decision.",
            "Deleting a video that has a copyright strike does not remove the strike.",
        ],
        "sources": src("ypp_rejected", "appeal", "strike"),
    }
