"""Phase 2 — Content Comparison & Competitor Benchmarking.

Three analyzers (title / script / thumbnail) that compare the creator's own content
against the competitor data collected in Phase 1, through the copy-prompt / paste-answer
outside-AI bridge (ChatGPT / Claude / Gemini). No CTR or virality is ever predicted —
scores are editorial assessment scores out of 10. Every section ends with a YouTube
monetization-policy re-check whose conditions come straight from the brief.
"""
from __future__ import annotations

import json
import re
import statistics as st

# ---------------------------------------------------------------- policy re-check tables (from the brief)
# Each row: condition the tool re-checks, the rejection type it maps to, and the fix.
POLICY = {
    "title": [
        {"id": "t1", "condition": "Emotionally manipulative title (clickbait about death, tragedy, fear)", "type": "Unsatisfying or Off-Putting (Why #2 · Fix #3)", "fix": "Rewrite titles — make them informative, not emotionally manipulative."},
        {"id": "t2", "condition": "Misleading title that does not match the actual content", "type": "Unsatisfying or Off-Putting (Why #7 · Fix #3)", "fix": "Rewrite titles — make them informative, not emotionally manipulative."},
        {"id": "t3", "condition": "Misleading metadata — title does not match the actual content", "type": "Violations of Monetization Policies (Why #1 · Fix #1)", "fix": "Audit the title, description and tags — remove anything misleading or spammy."},
        {"id": "t4", "condition": "Spam signals — keyword stuffing in the title", "type": "Violations of Monetization Policies (Why #2 · Fix #1)", "fix": "Audit the title, description and tags — remove anything misleading or spammy."},
        {"id": "t5", "condition": "Same subject repeated across many videos (e.g. 5–6 on one person)", "type": "Repetitive Content (Why #2 · Fix #1)", "fix": "Diversify your subjects — stop making videos on the same person/topic over and over."},
        {"id": "t6", "condition": "Generic topic found on thousands of channels (top-10 lists, basic facts, trends)", "type": "Generic or Repetitive (Why #2 · Fix #1)", "fix": "Cover obscure or under-explored topics that fewer channels touch."},
    ],
    "script": [
        {"id": "s1", "condition": "Stock footage / clips / images used without significant transformation", "type": "Reused Content (Why #1 · Fix #1)", "fix": "Add your own voiceover narration — your voice is the biggest proof of originality."},
        {"id": "s2", "condition": "Directly re-using TV clips, movie scenes, news segments or podcast audio", "type": "Reused Content (Why #2 · Fix #5)", "fix": "Keep any clips under 10 seconds and wrap them in your own narrative."},
        {"id": "s3", "condition": "Screen-recording other creators' content without adding anything", "type": "Reused Content (Why #3 · Fix #4)", "fix": "Include your own commentary, analysis or perspective — just reading facts is not enough."},
        {"id": "s4", "condition": "AI-generated slideshow feel with minimal editing or commentary", "type": "Reused Content (Why #5 · Fix #4)", "fix": "Include your own commentary, analysis or perspective — just reading facts is not enough."},
        {"id": "s5", "condition": "Every video follows the exact same format, length and structure", "type": "Repetitive Content (Why #1 · Fix #2)", "fix": "Vary your format: change intro styles, music and video lengths."},
        {"id": "s6", "condition": "Same subject repeated across many videos", "type": "Repetitive Content (Why #2 · Fix #1)", "fix": "Diversify your subjects — stop making videos on the same person/topic over and over."},
        {"id": "s7", "condition": "AI-generated voiceover with no variation in tone or delivery", "type": "Repetitive Content (Why #5 · Fix #5)", "fix": "Vary the voice, pacing and emotional delivery between videos."},
        {"id": "s8", "condition": "Factual but no unique perspective, analysis or storytelling", "type": "Generic or Repetitive (Why #1 · Fix #2)", "fix": "Add your own analysis, opinions and conclusions — do not just present facts."},
        {"id": "s9", "condition": "Topic is the same as thousands of other channels", "type": "Generic or Repetitive (Why #2 · Fix #1)", "fix": "Cover obscure or under-explored topics that fewer channels touch."},
        {"id": "s10", "condition": "Wikipedia-level information without deeper research or original insight", "type": "Generic or Repetitive (Why #4 · Fix #3)", "fix": "Use primary sources (books, academic papers, interviews) instead of Wikipedia."},
        {"id": "s11", "condition": "Content triggers strong negative emotions (fear, disgust, anxiety) for engagement", "type": "Unsatisfying or Off-Putting (Why #3 · Fix #5)", "fix": "Balance heavy topics with educational value — teach, do not just scare."},
        {"id": "s12", "condition": "Script openly says \"AI-generated\"", "type": "Unsatisfying or Off-Putting (Why #5 · Fix #1)", "fix": "Remove \"AI-generated\" from the channel and video descriptions."},
        {"id": "s13", "condition": "Horror / dark content too intense for general advertisers", "type": "Unsatisfying or Off-Putting (Why #6 · Fix #8)", "fix": "Frame content as storytelling or education, not shock entertainment."},
        {"id": "s14", "condition": "Promotes harmful or dangerous activities", "type": "Violations of Monetization Policies (Why #4 · Fix #2)", "fix": "Remove content that has community-guideline warnings or strikes."},
    ],
    "thumbnail": [
        {"id": "n1", "condition": "AI-generated thumbnail that looks uncanny or unnatural", "type": "Unsatisfying or Off-Putting (Why #1 · Fix #7)", "fix": "Remove or edit the most sensational / disturbing thumbnails."},
        {"id": "n2", "condition": "Emotionally manipulative thumbnail (clickbait about death, tragedy, fear)", "type": "Unsatisfying or Off-Putting (Why #2 · Fix #2)", "fix": "Tone down sensational thumbnails — remove weeping faces, blood, fire, eerie imagery."},
        {"id": "n3", "condition": "Religious / spiritual imagery that feels disrespectful or eerie", "type": "Unsatisfying or Off-Putting (Why #4 · Fix #2)", "fix": "Tone down sensational thumbnails — remove weeping faces, blood, fire, eerie imagery."},
        {"id": "n4", "condition": "Spam signals — misleading thumbnail", "type": "Violations of Monetization Policies (Why #2 · Fix #1)", "fix": "Audit the title, description and tags — remove anything misleading or spammy."},
        {"id": "n5", "condition": "Impersonation or copying of another creator / brand", "type": "Violations of Monetization Policies (Why #5 · Fix #4)", "fix": "Check the channel name and branding to ensure there is no impersonation."},
        {"id": "n6", "condition": "Same background music, visuals or templates hundreds of channels use", "type": "Reused Content (Why #4 · Fix #2)", "fix": "Use original images (AI-generated, self-created, or heavily edited licensed stock)."},
    ],
}

RUBRIC = {
    "title": ["length", "structure", "trendingPatterns", "performanceComparison", "curiosityGap", "emotionalTriggers",
              "conflictPresentation", "readability", "audienceRelevance", "originality", "templateWeakness", "contentAlignment"],
    "script": ["openingHook", "storyStructure", "storyBeats", "mainConflict", "conflictEscalation", "revealStrategy", "pacing",
               "narrationSpeed", "writingStyle", "englishComplexity", "readability", "retentionPotential", "curiositySuspense",
               "emotionalEngagement", "repetitionFiller", "dialogueQuality", "transitions", "realismLogic", "climaxResolution",
               "titleAlignment", "nicheRelevance", "originality"],
    "thumbnail": ["trends", "performanceComparison", "visualComposition", "mainConflict", "curiosityGap", "emotionalImpact",
                  "colorGrading", "characterPresentation", "typography", "thumbnailText", "visualHierarchy", "mobileReadability",
                  "visualClutter", "visualQuality", "titleAlignment", "scriptAlignment", "hookAlignment", "audienceRelevance",
                  "clickPotential", "templateWeakness"],
}
RUBRIC_LABEL = {
    "length": "Title length", "structure": "Title structure", "trendingPatterns": "Trending patterns", "performanceComparison": "Performance comparison",
    "curiosityGap": "Curiosity gap", "emotionalTriggers": "Emotional triggers", "conflictPresentation": "Conflict presentation", "readability": "Readability",
    "audienceRelevance": "Audience relevance", "originality": "Originality", "templateWeakness": "Template weaknesses", "contentAlignment": "Content alignment",
    "openingHook": "Opening hook", "storyStructure": "Story structure", "storyBeats": "Story beats", "mainConflict": "Main conflict",
    "conflictEscalation": "Conflict escalation", "revealStrategy": "Reveal strategy", "pacing": "Pacing", "narrationSpeed": "Narration speed (WPM)",
    "writingStyle": "Writing style", "englishComplexity": "English complexity", "retentionPotential": "Audience-retention potential",
    "curiositySuspense": "Curiosity & suspense", "emotionalEngagement": "Emotional engagement", "repetitionFiller": "Repetition & filler",
    "dialogueQuality": "Dialogue quality", "transitions": "Transitions", "realismLogic": "Realism & logic", "climaxResolution": "Climax & resolution",
    "titleAlignment": "Title alignment", "nicheRelevance": "Niche & audience relevance", "trends": "Thumbnail trends",
    "visualComposition": "Visual composition", "emotionalImpact": "Emotional impact", "colorGrading": "Colour grading",
    "characterPresentation": "Character presentation", "typography": "Typography", "thumbnailText": "Thumbnail text", "visualHierarchy": "Visual hierarchy",
    "mobileReadability": "Mobile readability", "visualClutter": "Visual clutter", "visualQuality": "Visual quality", "scriptAlignment": "Script alignment",
    "hookAlignment": "Opening-hook alignment", "clickPotential": "Click potential (estimated)",
}
VERDICT_BANDS = [(9.0, "Approved — highly competitive and ready to publish."), (8.0, "Minor improvements required."),
                 (6.0, "Significant improvements required."), (0.0, "Rejected — redesign required.")]


def verdict_band(score):
    if score is None:
        return "Not scored"
    for lo, label in VERDICT_BANDS:
        if score >= lo:
            return label
    return "Rejected — redesign required."


# ---------------------------------------------------------------- competitor data from Phase 1 packs
def _num(x):
    try:
        return float(x)
    except Exception:
        return None


def _views(v):
    n = _num(v.get("viewCount"))
    return n if n is not None else -1


def competitor_pack(docs, kind, max_titles=60, script_depth=4, script_char_cap=60000):
    """Pull the competitor evidence the AI needs for this kind, straight from the Phase 1 packs.

    For scripts we send TWO things so the AI can judge full structure, not just the opening:
      - breadth: titles + stats of many videos per channel;
      - depth:  the FULL transcripts of the top `script_depth` competitor videos (by views),
                across all selected channels (capped only to keep the prompt pasteable).
    """
    channels = []
    all_titles = []
    script_candidates = []  # (views, channel, video) for every competitor video that has a transcript
    for d in docs:
        ch = d.get("channel") or {}
        cname = ch.get("title") or d.get("key")
        vids = [v for v in (d.get("videos") or []) if v.get("title")]
        vids_sorted = sorted(vids, key=_views, reverse=True)
        top = vids_sorted[:max_titles]
        title_lens = [len(v["title"]) for v in vids if v.get("title")]
        word_lens = [len(v["title"].split()) for v in vids if v.get("title")]
        entry = {
            "channel": cname,
            "subscribers": ch.get("subscriberCount"),
            "videosInPack": len(vids),
            "avgTitleChars": round(st.mean(title_lens)) if title_lens else None,
            "avgTitleWords": round(st.mean(word_lens), 1) if word_lens else None,
        }
        if kind == "title":
            entry["topTitles"] = [{"title": v["title"], "views": v.get("viewCount"), "published": v.get("publishedAt"),
                                   "lengthSec": v.get("durationSeconds")} for v in top]
        elif kind == "thumbnail":
            entry["topThumbnails"] = [{"title": v["title"], "thumbnailText": v.get("thumbnailText"),
                                       "thumbnailUrl": (v.get("thumbnails") or {}).get("high"),
                                       "views": v.get("viewCount"), "published": v.get("publishedAt")}
                                      for v in top[:24]]
        elif kind == "script":
            entry["topVideos"] = [{"title": v["title"], "views": v.get("viewCount"), "published": v.get("publishedAt"),
                                   "lengthSec": v.get("durationSeconds"),
                                   "scriptWords": (len(((v.get("transcript") or {}).get("text") or "").split()) or None)}
                                  for v in top[:30]]
            for v in vids_sorted:
                if ((v.get("transcript") or {}).get("text") or "").strip():
                    script_candidates.append((_views(v), cname, v))
        channels.append(entry)
        all_titles += [v["title"] for v in vids]

    summary = {
        "channels": len(channels),
        "totalVideos": sum(c["videosInPack"] for c in channels),
        "avgTitleChars": round(st.mean([len(t) for t in all_titles])) if all_titles else None,
        "avgTitleWords": round(st.mean([len(t.split()) for t in all_titles]), 1) if all_titles else None,
    }
    result = {"summary": summary, "channels": channels}

    if kind == "script":
        script_candidates.sort(key=lambda x: x[0], reverse=True)
        with_transcript = len(script_candidates)
        full, capped_any = [], False
        for _, cname, v in script_candidates[:max(0, int(script_depth or 0))]:
            txt = ((v.get("transcript") or {}).get("text") or "").strip()
            capped = len(txt) > script_char_cap
            capped_any = capped_any or capped
            full.append({"channel": cname, "title": v["title"], "views": v.get("viewCount"),
                         "published": v.get("publishedAt"), "lengthSec": v.get("durationSeconds"),
                         "wordCount": len(txt.split()), "complete": not capped,
                         "script": txt[:script_char_cap]})
        result["fullScripts"] = full
        result["summary"]["competitorVideosWithTranscript"] = with_transcript
        result["summary"]["fullScriptsIncluded"] = len(full)
        note = (f"{len(full)} competitor script(s) are included IN FULL below"
                + (f" (a few were capped at {script_char_cap:,} characters)" if capped_any else "")
                + f". {with_transcript} competitor video(s) have transcripts in total; the rest are listed by "
                  "title and stats only (breadth), to keep this prompt pasteable. Judge full structure, climax, "
                  "pacing and ending from the FULL scripts; use the titles list only for breadth and trends.")
        result["fullScriptNote"] = note
    return result


# ---------------------------------------------------------------- prompt building
AI_RULES = [
    "You are an expert YouTube content strategist. Reply with ONE JSON object only — no markdown, no text before or after.",
    "This is an EDITORIAL review, not a prediction. Never estimate CTR, retention, watch time, views or probability of going viral.",
    "Base every judgement on the competitor data provided (reverse-engineer it). Do not use generic YouTube advice or invent facts, numbers, dates or search volumes.",
    "Prioritise relevant, recent and high-performing competitor videos. Distinguish verified performance data from estimated potential.",
    "Do not give unnecessarily positive feedback — clearly identify weaknesses even if major changes are required.",
    "Do not recommend copying competitors. Understand why they perform and improve on it while keeping originality.",
    "If any required data is missing, say so in the relevant field instead of inventing it.",
    "Score every criterion from 0 to 10 (one decimal allowed). Give an overall score from 0 to 10.",
]

SCHEMA = {
    "title": {
        "overall": 0, "scores": {"length": 0, "...": "one entry per rubric key, 0-10"},
        "strengths": ["..."], "weaknesses": ["..."], "competitorComparison": ["evidence-based insights vs competitor titles"],
        "trends": ["current title trends relevant to this video, from the competitor data"],
        "templateImprovements": ["specific weaknesses in the user's title template + fixes"],
        "alternatives": [{"title": "optimized title", "why": "why it is stronger"}],
        "bestTitle": {"title": "the single best recommended title", "why": "clear explanation"},
        "policyRecheck": [{"id": "t1", "applies": "yes|no|unsure", "evidence": "short reason"}],
    },
    "script": {
        "overall": 0, "scores": {"openingHook": 0, "...": "one entry per rubric key, 0-10"},
        "strengths": ["..."], "weaknesses": ["..."], "competitorBetter": ["areas competitors do better"],
        "scriptBetter": ["areas this script does better"],
        "sections": [{"section": "chapter or section name/number", "score": 0, "issue": "...", "rewrite": "recommended rewrite of a weak part"}],
        "retentionRisks": [{"where": "section", "why": "likely drop-off reason"}],
        "templateImprovements": ["improvements for the script-generation template"],
        "actionPlan": ["prioritised fixes, most important first"],
        "finalVerdict": "competitive | requires improvement | needs major rewrite",
        "policyRecheck": [{"id": "s1", "applies": "yes|no|unsure", "evidence": "short reason"}],
    },
    "thumbnail": {
        "overall": 0, "perThumbnail": [{"id": "T1", "score": 0, "scores": {"trends": 0, "...": "rubric keys"},
                                         "strengths": ["..."], "weaknesses": ["..."], "verdict": "one of the 4 bands"}],
        "ranking": ["T2", "T1", "..."], "best": {"id": "T1", "why": "why it beats the others", "improvements": ["before final approval"]},
        "competitorComparison": ["evidence from competitor thumbnails in Phase 1"], "trends": ["current thumbnail trends in the niche"],
        "textIdeas": [{"text": "2-5 words", "why": "..."}], "improvementPrompt": "a prompt to regenerate/edit the chosen thumbnail",
        "templateImprovements": ["improvements for the thumbnail-generation template"],
        "policyRecheck": [{"id": "n1", "applies": "yes|no|unsure", "evidence": "short reason"}],
    },
}

KIND_INTRO = {
    "title": "Compare MY video title(s) against my competitors' titles to show what I do well, what I lack, and whether my titles match current niche trends.",
    "script": "Compare MY video script against my competitors' scripts to show what they do better, what my script is missing, where my script is stronger, and whether it meets the niche's quality bar.",
    "thumbnail": "Analyse MY thumbnail(s) against my competitors' thumbnails to show why theirs perform, what mine lack, whether they match trends, and how to increase click potential.",
}
KIND_ASPECTS = {
    "title": ["Title length (avg words & characters of competitors, especially best performers)", "Title structure", "Trending patterns (formats, keywords, angles)",
              "Performance comparison (highest-view titles, considering upload date & channel size)", "Curiosity gap", "Emotional triggers (conflict, suspense, urgency, surprise)",
              "Conflict presentation", "Title readability", "Audience relevance", "Originality vs competitors", "Title template weaknesses + fixes", "Content alignment (no misleading promise)"],
    "script": ["Opening hook (first 30/60/90 s vs competitors)", "Story structure", "Story beats", "Main conflict", "Conflict escalation", "Reveal strategy", "Pacing",
               "Narration speed / WPM (only where reliable)", "Writing style", "English complexity", "Readability", "Audience-retention potential (sections that lose viewers)",
               "Curiosity & suspense", "Emotional engagement", "Repetition & filler", "Dialogue quality", "Transitions", "Realism & logic (plot holes)", "Climax & resolution",
               "Title-to-script alignment", "Niche & audience relevance", "Originality & competitive adaptation (adopt proven patterns without copying)"],
    "thumbnail": ["Thumbnail trends in the niche", "Performance comparison (high-view competitor thumbnails, considering date & channel size)", "Visual composition", "Main conflict",
                  "Curiosity gap", "Emotional impact (expressions, body language, tension)", "Colour grading", "Character presentation", "Typography", "Thumbnail text (necessary? adds curiosity vs repeating title)",
                  "Visual hierarchy", "Mobile readability", "Visual clutter", "Visual quality (AI glitches, distorted faces, anatomy)", "Title–thumbnail alignment", "Script–thumbnail alignment",
                  "Opening-hook alignment (first 90 s)", "Audience relevance", "Click potential (ESTIMATED only — never claim CTR)", "Thumbnail template weaknesses + fixes"],
}


def build_prompt(p, kind, docs, ai_name="ChatGPT"):
    _depth = p.get("scriptDepth")
    _depth = 100000 if str(_depth).lower() == "all" else int(_depth or 8)
    comp = competitor_pack(docs, kind, script_depth=_depth)
    ctx = {"niche": p.get("niche") or "", "audience": p.get("audience") or "", "channel": p.get("name") or ""}
    mine = {}
    if kind == "title":
        titles = _title_list(p)
        mine = {"titles": titles}
    elif kind == "script":
        scripts = _script_list(p)
        # the creator's OWN script is the subject of the review — always sent in full (never truncated)
        mine = {"scripts": [{"name": s["name"], "wordCount": len(s["text"].split()), "complete": True, "text": s["text"]} for s in scripts]}
    elif kind == "thumbnail":
        thumbs = p.get("thumbs") or []
        mine = {"thumbnails": [{"id": t["id"], "name": t.get("name"), "width": t.get("w"), "height": t.get("h")} for t in thumbs],
                "title": (_title_list(p) or [""])[0]}
    recheck = [{"id": r["id"], "condition": r["condition"]} for r in POLICY[kind]]
    lines = []
    lines.append(f"# TASK: {kind.title()} Analysis & Competitor Comparison")
    lines.append(KIND_INTRO[kind])
    lines.append("")
    lines.append("## My context")
    lines.append(json.dumps(ctx, ensure_ascii=False))
    lines.append("")
    lines.append("## My content to review")
    lines.append(json.dumps(mine, ensure_ascii=False))
    if kind == "thumbnail":
        lines.append("IMPORTANT: the thumbnail image files are ATTACHED to this message. Judge the attached images — the JSON above only lists their ids/sizes. If no images are attached, say so and do not invent visual details.")
    lines.append("")
    lines.append("## Competitor data from Phase 1 (reverse-engineer this — it is the primary evidence)")
    if kind == "script" and comp.get("fullScriptNote"):
        lines.append("NOTE: " + comp["fullScriptNote"])
    lines.append(json.dumps(comp, ensure_ascii=False))
    lines.append("")
    lines.append("## What to analyse")
    for a in KIND_ASPECTS[kind]:
        lines.append(f"- {a}")
    if kind == "thumbnail":
        lines.append("If multiple thumbnails are given: analyse each independently, score each, rank strongest→weakest, pick the best and say why, and recommend improvements to the winner before approval. Classify each into: 9–10 Approved; 8–8.9 Minor improvements; 6–7.9 Significant improvements; below 6 Rejected.")
    lines.append("")
    lines.append("## Policy re-check — for each condition say whether it applies to my content")
    lines.append(json.dumps(recheck, ensure_ascii=False))
    lines.append("")
    lines.append("## Rules")
    for r in AI_RULES:
        lines.append(f"- {r}")
    lines.append("")
    lines.append("## Reply with EXACTLY this JSON shape (fill every field; scores are 0-10)")
    lines.append(json.dumps(SCHEMA[kind], ensure_ascii=False, indent=1))
    return "\n".join(lines)


def _title_list(p):
    out = []
    if (p.get("title") or "").strip():
        out.append(p["title"].strip())
    for t in re.split(r"[\r\n]+", p.get("titles") or ""):
        t = t.strip()
        if t:
            out.append(t)
    seen, uniq = set(), []
    for t in out:
        if t not in seen:
            seen.add(t); uniq.append(t)
    return uniq


def _script_list(p):
    out = []
    if (p.get("script") or "").strip():
        out.append({"name": "Script", "text": p["script"].strip()})
    for s in (p.get("scripts") or []):
        if (s.get("text") or "").strip():
            out.append({"name": s.get("name") or "Script", "text": s["text"].strip()})
    return out


# ---------------------------------------------------------------- parse the AI answer
def _extract_json(text):
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", t)
    if m:
        t = m.group(1).strip()
    else:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise ValueError("No JSON object found in the answer.")
        t = t[a:b + 1]
    # 1) Parse AS-IS first. Valid JSON often contains curly quotes “ ” ‘ ’ *inside* string
    #    values (e.g. the AI quoting on-thumbnail text); we must NOT rewrite those.
    try:
        return json.loads(t)
    except Exception:
        pass
    # 2) Fallback: drop trailing commas only.
    t2 = re.sub(r",\s*([}\]])", r"\1", t)
    try:
        return json.loads(t2)
    except Exception:
        pass
    # 3) Normalise curly quotes used as structural quotes (can corrupt quotes inside
    #    strings, so only when the real JSON genuinely won't parse otherwise).
    t3 = t2.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    try:
        return json.loads(t3)
    except Exception:
        pass
    # 4) Repair common copy/paste corruption: HTML entities (&#x20;, &amp;, &quot;…) and
    #    line-continuation backslashes (a "\" at the end of a line) that appear when the
    #    answer is copied from a rendered/escaped view instead of the code block.
    import html as _html
    t4 = _html.unescape(t3)
    t4 = re.sub(r"\\[ \t]*(\r?\n)", r"\1", t4)   # drop backslash before a line break
    t4 = re.sub(r",\s*([}\]])", r"\1", t4)
    return json.loads(t4)


def _clamp10(x):
    n = _num(x)
    if n is None:
        return None
    return round(max(0.0, min(10.0, n)), 1)


def parse_answer(text, p, kind):
    obj = _extract_json(text)
    warnings = []
    report = {"kind": kind, "overall": _clamp10(obj.get("overall")), "raw": obj}

    # scores
    if kind == "thumbnail":
        per = []
        ids = {t["id"] for t in (p.get("thumbs") or [])}
        for row in (obj.get("perThumbnail") or []):
            sc = {k: _clamp10(v) for k, v in (row.get("scores") or {}).items() if k in RUBRIC[kind]}
            per.append({"id": row.get("id"), "score": _clamp10(row.get("score")), "scores": sc,
                        "strengths": _strlist(row.get("strengths")), "weaknesses": _strlist(row.get("weaknesses")),
                        "verdict": row.get("verdict") or verdict_band(_clamp10(row.get("score")))})
        report["perThumbnail"] = per
        report["ranking"] = [x for x in (obj.get("ranking") or []) if not ids or x in ids]
        best = obj.get("best") or {}
        report["best"] = {"id": best.get("id"), "why": best.get("why") or "", "improvements": _strlist(best.get("improvements"))}
        report["textIdeas"] = [{"text": str(x.get("text") or "")[:60], "why": str(x.get("why") or "")} for x in (obj.get("textIdeas") or []) if isinstance(x, dict)]
        report["improvementPrompt"] = str(obj.get("improvementPrompt") or "")
        if report["overall"] is None and per:
            report["overall"] = _clamp10(st.mean([x["score"] for x in per if x["score"] is not None]) if any(x["score"] is not None for x in per) else None)
    else:
        scores = {k: _clamp10(v) for k, v in (obj.get("scores") or {}).items() if k in RUBRIC[kind]}
        missing = [k for k in RUBRIC[kind] if k not in scores]
        if missing:
            warnings.append(f"{len(missing)} criteria not scored by the AI: " + ", ".join(RUBRIC_LABEL.get(m, m) for m in missing[:6]) + ("…" if len(missing) > 6 else ""))
        report["scores"] = scores
        if report["overall"] is None and scores:
            report["overall"] = _clamp10(st.mean([v for v in scores.values() if v is not None]))

    report["strengths"] = _strlist(obj.get("strengths"))
    report["weaknesses"] = _strlist(obj.get("weaknesses"))
    report["trends"] = _strlist(obj.get("trends"))
    report["templateImprovements"] = _strlist(obj.get("templateImprovements"))
    if kind == "title":
        report["competitorComparison"] = _strlist(obj.get("competitorComparison"))
        report["alternatives"] = [{"title": str(x.get("title") or "")[:200], "why": str(x.get("why") or "")} for x in (obj.get("alternatives") or []) if isinstance(x, dict)][:5]
        bt = obj.get("bestTitle") or {}
        report["bestTitle"] = {"title": str(bt.get("title") or ""), "why": str(bt.get("why") or "")}
    if kind == "script":
        report["competitorBetter"] = _strlist(obj.get("competitorBetter"))
        report["scriptBetter"] = _strlist(obj.get("scriptBetter"))
        report["sections"] = [{"section": str(x.get("section") or ""), "score": _clamp10(x.get("score")), "issue": str(x.get("issue") or ""), "rewrite": str(x.get("rewrite") or "")} for x in (obj.get("sections") or []) if isinstance(x, dict)]
        report["retentionRisks"] = [{"where": str(x.get("where") or ""), "why": str(x.get("why") or "")} for x in (obj.get("retentionRisks") or []) if isinstance(x, dict)]
        report["actionPlan"] = _strlist(obj.get("actionPlan"))
        report["finalVerdict"] = str(obj.get("finalVerdict") or "")
    if kind == "thumbnail":
        report["competitorComparison"] = _strlist(obj.get("competitorComparison"))

    # policy re-check: merge AI verdicts onto the fixed table
    ai_rc = {}
    for x in (obj.get("policyRecheck") or []):
        if isinstance(x, dict) and x.get("id"):
            ai_rc[str(x["id"])] = x
    rows = []
    for r in POLICY[kind]:
        a = ai_rc.get(r["id"], {})
        applies = str(a.get("applies") or "unsure").lower()
        if applies not in ("yes", "no", "unsure"):
            applies = "unsure"
        rows.append({**r, "applies": applies, "evidence": str(a.get("evidence") or "")})
    report["policyRecheck"] = rows
    report["policyFlags"] = sum(1 for r in rows if r["applies"] == "yes")
    report["verdictBand"] = verdict_band(report["overall"])
    report["warnings"] = warnings
    return report


def _strlist(x):
    if isinstance(x, list):
        return [str(i).strip() for i in x if str(i).strip()]
    if isinstance(x, str) and x.strip():
        return [x.strip()]
    return []


# ================================================================ Full-coverage (batched) script comparison
# The creator's ONE script can't be compared against ALL competitor scripts in a single prompt
# (hundreds of full scripts = millions of tokens). So we split the competitors into batches that each
# fit a prompt, compare the same own-script against each batch, then COMBINE every batch into one verdict
# that represents every competitor script — the way the title analyzer already covers all titles at once.

SCRIPT_CHAR_CAP = 60000          # per competitor script
BATCH_BUDGET_CHARS = 520000      # competitor-script chars per batch (~130k tokens; fits Claude/Gemini, big GPT)


def transcript_candidates(docs):
    """Every competitor video that has a transcript, newest-highest-views first."""
    cands = []
    for d in docs:
        ch = (d.get("channel") or {}).get("title") or d.get("key")
        for v in d.get("videos") or []:
            if ((v.get("transcript") or {}).get("text") or "").strip() and v.get("videoId"):
                cands.append((_views(v), ch, v))
    cands.sort(key=lambda x: x[0], reverse=True)
    return cands


def plan_batches(docs, scope="all", budget_chars=BATCH_BUDGET_CHARS):
    """Return a list of batches; each batch is a list of videoIds. `scope` = int (top-N) or 'all'."""
    cands = transcript_candidates(docs)
    if str(scope).lower() != "all":
        try:
            cands = cands[: int(scope)]
        except Exception:
            pass
    batches, cur, cur_chars = [], [], 0
    for _, ch, v in cands:
        c = min(len(((v.get("transcript") or {}).get("text") or "")), SCRIPT_CHAR_CAP)
        if cur and cur_chars + c > budget_chars:
            batches.append(cur); cur, cur_chars = [], 0
        cur.append(v["videoId"]); cur_chars += c
    if cur:
        batches.append(cur)
    return batches, len(cands)


def build_script_batch_prompt(p, batch_videos, idx, total):
    """batch_videos: list of (channel, video) tuples for this batch."""
    scripts = _script_list(p)
    mine = {"scripts": [{"name": s["name"], "wordCount": len(s["text"].split()), "complete": True, "text": s["text"]} for s in scripts]}
    comp = []
    for ch, v in batch_videos:
        txt = ((v.get("transcript") or {}).get("text") or "").strip()
        comp.append({"channel": ch, "title": v.get("title"), "views": v.get("viewCount"), "published": v.get("publishedAt"),
                     "lengthSec": v.get("durationSeconds"), "wordCount": len(txt.split()),
                     "complete": len(txt) <= SCRIPT_CHAR_CAP, "script": txt[:SCRIPT_CHAR_CAP]})
    lines = [
        f"# TASK: Script Analysis & Competitor Comparison — BATCH {idx} of {total}",
        "Compare MY video script against the FULL competitor scripts in THIS batch only. Later batches cover the other "
        "competitors; the tool will merge every batch into one verdict, so judge my script fairly against these competitors.",
        "", "## My context", json.dumps({"niche": p.get("niche") or "", "audience": p.get("audience") or "", "channel": p.get("name") or ""}, ensure_ascii=False),
        "", "## My script (complete — the subject of the review)", json.dumps(mine, ensure_ascii=False),
        "", f"## Competitor FULL scripts in this batch ({len(comp)}) — reverse-engineer these", json.dumps({"scripts": comp}, ensure_ascii=False),
        "", "## What to analyse (score each 0-10 for MY script relative to these competitors)",
    ]
    for a in KIND_ASPECTS["script"]:
        lines.append(f"- {a}")
    lines += ["", "## Policy re-check — for each condition say whether it applies to MY script",
              json.dumps([{"id": r["id"], "condition": r["condition"]} for r in POLICY["script"]], ensure_ascii=False),
              "", "## Rules"]
    for r in AI_RULES:
        lines.append(f"- {r}")
    lines += ["", "## Reply with EXACTLY this JSON shape (fill every field; scores 0-10)", json.dumps(SCHEMA["script"], ensure_ascii=False, indent=1)]
    return "\n".join(lines)


def _worst_verdict(vs):
    order = ["needs major rewrite", "requires improvement", "competitive"]
    for o in order:
        if any(o in (v or "").lower() for v in vs):
            return o
    return next((v for v in vs if v), "")


def combine_script_reports(reports, compared, batches_done, batches_total):
    """Merge per-batch script reports into one verdict covering every competitor compared so far."""
    import statistics as _st
    def nums(key, rep):
        v = rep.get(key)
        return v if isinstance(v, (int, float)) else None
    overalls = [r["overall"] for r in reports if isinstance(r.get("overall"), (int, float))]
    overall = round(_st.mean(overalls), 1) if overalls else None
    scores = {}
    for k in RUBRIC["script"]:
        vals = [r["scores"][k] for r in reports if isinstance((r.get("scores") or {}).get(k), (int, float))]
        if vals:
            scores[k] = round(_st.mean(vals), 1)

    def merge(key):
        seen, out = set(), []
        for r in reports:
            for x in (r.get(key) or []):
                s = str(x).strip()
                if s and s.lower() not in seen:
                    seen.add(s.lower()); out.append(s)
        return out

    sections, seen_sec = [], set()
    for r in reports:
        for sec in (r.get("sections") or []):
            name = (sec.get("section") or "").strip()
            if name and name.lower() not in seen_sec:
                seen_sec.add(name.lower()); sections.append(sec)
    retention, seen_r = [], set()
    for r in reports:
        for x in (r.get("retentionRisks") or []):
            k = (str(x.get("where")) + str(x.get("why"))).lower()
            if k not in seen_r:
                seen_r.add(k); retention.append(x)
    # policy union
    rows = []
    for base in POLICY["script"]:
        verdicts = [next((pr for pr in (r.get("policyRecheck") or []) if pr.get("id") == base["id"]), {}) for r in reports]
        applies = "no"
        if any((v.get("applies") == "yes") for v in verdicts):
            applies = "yes"
        elif any((v.get("applies") == "unsure") for v in verdicts):
            applies = "unsure"
        ev = next((v.get("evidence") for v in verdicts if v.get("evidence")), "")
        rows.append({**base, "applies": applies, "evidence": ev})

    rep = {"kind": "script", "overall": overall, "scores": scores,
           "strengths": merge("strengths"), "weaknesses": merge("weaknesses"),
           "competitorBetter": merge("competitorBetter"), "scriptBetter": merge("scriptBetter"),
           "sections": sections, "retentionRisks": retention,
           "templateImprovements": merge("templateImprovements"), "actionPlan": merge("actionPlan"),
           "trends": merge("trends"),
           "finalVerdict": _worst_verdict([r.get("finalVerdict") for r in reports]),
           "policyRecheck": rows, "policyFlags": sum(1 for r in rows if r["applies"] == "yes"),
           "verdictBand": verdict_band(overall), "warnings": [],
           "batched": True, "coverage": {"comparedScripts": compared, "batchesDone": batches_done, "batchesTotal": batches_total}}
    return rep


# ================================================================ Script Ledger — all competitors in one paste
# Instead of pasting hundreds of full scripts, the tool computes objective metrics for EVERY competitor
# script once (no AI), aggregates them into a niche "ledger", and sends the creator's full script + that
# compact ledger in a single prompt. The AI then judges against whole-niche numbers, not just a few scripts.
from collections import Counter as _Counter

_LEDGER_FIELDS = ["words", "wpm", "avgSentenceWords", "avgWordLen", "questionsPer1k", "repetitionPct"]
_LEDGER_LABELS = {"words": "Length (words)", "wpm": "Pace (words/min)", "avgSentenceWords": "Avg sentence length",
                  "avgWordLen": "Word complexity (chars)", "questionsPer1k": "Curiosity questions /1k words", "repetitionPct": "Repetition %"}


def script_metrics(text, duration=None):
    text = (text or "").strip()
    w = text.split()
    words = len(w)
    sents = [s for s in re.split(r"[.!?]+", text) if s.strip()]
    nsent = len(sents) or 1
    grams = [" ".join(w[i:i + 3]).lower() for i in range(max(0, words - 2))]
    rep = 0.0
    if grams:
        c = _Counter(grams)
        rep = round(sum(v - 1 for v in c.values() if v > 1) / len(grams) * 100, 1)
    return {"words": words, "durationSec": duration,
            "wpm": (round(words / (duration / 60)) if duration else None),
            "sentences": nsent, "avgSentenceWords": round(words / nsent, 1),
            "avgWordLen": round(sum(len(x) for x in w) / (words or 1), 2),
            "questionsPer1k": round(text.count("?") / (words or 1) * 1000, 1),
            "repetitionPct": rep}


def _agg(rows, field):
    vals = [r[field] for r in rows if isinstance(r.get(field), (int, float))]
    if not vals:
        return None
    return {"median": round(st.median(vals), 1), "avg": round(st.mean(vals), 1), "min": min(vals), "max": max(vals)}


def _sample_n(total):
    """How many top videos to use as the representative set — scales with the total, per the brief:
    ~100→30, 500→100, 1000→500, 2000→700, then ~35% beyond (capped so the prompt stays pasteable)."""
    if total <= 100:
        n = min(total, 30)
    elif total <= 500:
        n = 30 + (total - 100) * (100 - 30) / 400
    elif total <= 1000:
        n = 100 + (total - 500) * (500 - 100) / 500
    elif total <= 2000:
        n = 500 + (total - 1000) * (700 - 500) / 1000
    else:
        n = round(total * 0.35)
    return min(total, min(900, round(n)))


def build_ledger(docs):
    rows = []
    for d in docs:
        ch = (d.get("channel") or {}).get("title") or d.get("key")
        for v in d.get("videos") or []:
            txt = ((v.get("transcript") or {}).get("text") or "").strip()
            if not txt:
                continue
            rows.append({"channel": ch, "title": v.get("title"), "views": v.get("viewCount"),
                         "published": v.get("publishedAt"), **script_metrics(txt, v.get("durationSeconds"))})
    rows.sort(key=lambda r: r.get("views") or 0, reverse=True)
    n = _sample_n(len(rows))
    topN = rows[:n] if rows else []
    return {"count": len(rows), "fields": _LEDGER_FIELDS,
            "niche": {f: _agg(rows, f) for f in _LEDGER_FIELDS},
            "topPerformers": {f: _agg(topN, f) for f in _LEDGER_FIELDS},
            "topPerformerCount": len(topN),
            "sample": [{k: r.get(k) for k in ("channel", "title", "views", "published", "words", "wpm", "avgSentenceWords", "repetitionPct", "questionsPer1k")} for r in topN]}


def ledger_compare(own, ledger):
    out = []
    for f in ledger["fields"]:
        o = own.get(f)
        tp = (ledger["topPerformers"].get(f) or {}).get("avg")
        nm = (ledger["niche"].get(f) or {}).get("median")
        note = ""
        if o is not None and tp:
            if f == "wpm":
                note = "slower than top performers — tighten pacing" if o < tp * 0.9 else ("faster-paced than top performers" if o > tp * 1.1 else "on pace with top performers")
            elif f == "repetitionPct":
                note = "more repetition than top performers — cut filler" if o > tp * 1.2 else "repetition in line with the niche"
            elif f == "questionsPer1k":
                note = "fewer curiosity hooks than top performers" if o < tp * 0.8 else "good use of curiosity questions"
            elif f == "avgSentenceWords":
                note = "longer, denser sentences than top performers" if o > tp * 1.15 else "sentence length in range"
            elif f == "words":
                note = "shorter than top performers" if o < tp * 0.8 else ("longer than top performers" if o > tp * 1.2 else "length in range")
            else:
                note = "in range"
        out.append({"field": f, "label": _LEDGER_LABELS.get(f, f), "you": o, "nicheMedian": nm, "topAvg": tp, "note": note})
    return out


def build_ledger_prompt(p, docs):
    scripts = _script_list(p)
    own_text = "\n\n".join(s["text"] for s in scripts)
    own = script_metrics(own_text, None)
    led = build_ledger(docs)
    lines = [
        "# TASK: Script Analysis & Competitor Comparison — WHOLE-NICHE LEDGER",
        "Judge MY full script against my competitors. Instead of every full competitor script, you are given a "
        f"LEDGER: objective metrics computed by the tool from ALL {led['count']} competitor scripts (niche medians, "
        "top-performer averages) plus a sample of the top videos. Compare my script's craft AND its numbers against "
        "this whole-niche picture.",
        "", "## My context", json.dumps({"niche": p.get("niche") or "", "audience": p.get("audience") or "", "channel": p.get("name") or ""}, ensure_ascii=False),
        "", "## My script (complete — the subject)", json.dumps({"metrics": own, "text": own_text}, ensure_ascii=False),
        "", f"## Competitor LEDGER — computed from ALL {led['count']} competitor scripts (the primary evidence)", json.dumps(led, ensure_ascii=False),
        "", "## What to analyse (score each 0-10 for MY script vs this whole-niche picture)",
    ]
    for a in KIND_ASPECTS["script"]:
        lines.append(f"- {a}")
    lines += ["", "Use the ledger numbers to ground pacing, length, sentence-complexity, repetition and curiosity judgments across the WHOLE niche, and the sample titles/videos for structure and topic trends. Do not invent competitor script text you were not given.",
              "", "## Policy re-check — for each condition say whether it applies to MY script",
              json.dumps([{"id": r["id"], "condition": r["condition"]} for r in POLICY["script"]], ensure_ascii=False),
              "", "## Rules"]
    for r in AI_RULES:
        lines.append(f"- {r}")
    lines += ["", "## Reply with EXACTLY this JSON shape (fill every field; scores 0-10)", json.dumps(SCHEMA["script"], ensure_ascii=False, indent=1)]
    return "\n".join(lines)


# ================================================================ Thumbnail Ledger — all competitor thumbnails in one paste
# Competitor thumbnail IMAGES can't all be pasted into one AI chat, so the tool turns each into a compact
# VISUAL FINGERPRINT (brightness, contrast, saturation, colourfulness, busyness, dominant colours, on-thumbnail
# text), computed locally from the cached image. All fingerprints become a niche "ledger"; the AI then judges
# the creator's own thumbnail (which it SEES, attached) against the whole-niche numbers + text patterns.
_THUMB_FIELDS = ["brightness", "contrast", "saturation", "colorfulness", "busyness", "textWords"]
_THUMB_LABELS = {"brightness": "Brightness", "contrast": "Contrast", "saturation": "Saturation",
                 "colorfulness": "Colourfulness", "busyness": "Busyness / clutter", "textWords": "Words on thumbnail"}


def thumb_fingerprint(path, thumbnail_text=None):
    """Objective visual description of ONE thumbnail image (0-100 scales), computed with Pillow only."""
    out = {"hasText": bool((thumbnail_text or "").strip()), "textWords": len((thumbnail_text or "").split())}
    if not path:
        out["visual"] = False
        return out
    try:
        from PIL import Image, ImageStat, ImageFilter
        im = Image.open(path).convert("RGB")
        im.thumbnail((200, 120))
    except Exception:
        out["visual"] = False
        return out
    try:
        lum = im.convert("L")
        s = ImageStat.Stat(lum)
        out["brightness"] = round(s.mean[0] / 255 * 100, 1)
        out["contrast"] = round(s.stddev[0] / 255 * 100, 1)
        out["saturation"] = round(ImageStat.Stat(im.convert("HSV").split()[1]).mean[0] / 255 * 100, 1)
        out["busyness"] = round(ImageStat.Stat(lum.filter(ImageFilter.FIND_EDGES)).mean[0] / 255 * 100, 1)
        rs, gs, bs = ImageStat.Stat(im).mean
        out["colorfulness"] = round((max(rs, gs, bs) - min(rs, gs, bs)) / 255 * 100, 1)
        q = im.convert("P", palette=Image.ADAPTIVE, colors=4).convert("RGB")
        cols = sorted(q.getcolors(30000) or [], reverse=True)
        out["dominantColors"] = ["#%02x%02x%02x" % c[1] for c in cols[:3]]
        out["visual"] = True
    except Exception:
        out["visual"] = False
    return out


def thumb_candidates(docs):
    rows = []
    for d in docs:
        ch = (d.get("channel") or {}).get("title") or d.get("key")
        for v in d.get("videos") or []:
            if v.get("videoId"):
                rows.append((ch, v))
    rows.sort(key=lambda cv: _views(cv[1]), reverse=True)
    return rows


def assemble_thumb_ledger(fps, total_candidates):
    """fps: list of fingerprint dicts (already the top-N selected). Build niche aggregates + patterns."""
    def agg(field):
        vals = [f[field] for f in fps if isinstance(f.get(field), (int, float))]
        if not vals:
            return None
        return {"median": round(st.median(vals), 1), "avg": round(st.mean(vals), 1), "min": min(vals), "max": max(vals)}
    wc = _Counter()
    for f in fps:
        for w in re.findall(r"[A-Za-z']{3,}", (f.get("thumbnailText") or "").lower()):
            wc[w] += 1
    text_rate = round(sum(1 for f in fps if f.get("hasText")) / len(fps) * 100) if fps else 0
    visual_n = sum(1 for f in fps if f.get("visual"))
    sample = [{k: f.get(k) for k in ("channel", "title", "views", "brightness", "contrast", "saturation",
                                      "colorfulness", "busyness", "hasText", "textWords", "thumbnailText", "dominantColors")} for f in fps]
    return {"count": len(fps), "candidates": total_candidates, "visualCount": visual_n, "fields": _THUMB_FIELDS,
            "niche": {f: agg(f) for f in _THUMB_FIELDS}, "textUsageRate": text_rate,
            "commonWords": [w for w, _ in wc.most_common(25)], "sample": sample}


def thumb_compare(own, ledger):
    out = []
    for f in _THUMB_FIELDS:
        o = own.get(f)
        avg = (ledger["niche"].get(f) or {}).get("avg")
        med = (ledger["niche"].get(f) or {}).get("median")
        note = ""
        if o is not None and avg:
            hi, lo = o > avg * 1.15, o < avg * 0.85
            note = {
                "brightness": "brighter than the niche" if hi else ("darker than the niche" if lo else "in range"),
                "contrast": "higher contrast — pops more" if hi else ("low contrast — may look flat" if lo else "in range"),
                "saturation": "more saturated/vivid" if hi else ("muted vs the niche" if lo else "in range"),
                "colorfulness": "more colourful" if hi else ("less colourful than rivals" if lo else "in range"),
                "busyness": "busier/more cluttered than rivals — simplify" if hi else ("cleaner than the niche" if lo else "in range"),
                "textWords": "more words than rivals — cut to 1-3" if hi else ("fewer words than rivals" if lo else "in range"),
            }[f]
        out.append({"field": f, "label": _THUMB_LABELS[f], "you": o, "nicheMedian": med, "nicheAvg": avg, "note": note})
    out.append({"field": "textUsage", "label": "Uses on-thumb text?", "you": ("yes" if own.get("hasText") else "no"),
                "nicheMedian": f"{ledger['textUsageRate']}% of rivals", "nicheAvg": "", "note": ""})
    return out


def build_thumb_ledger_prompt(p, ledger, own_fps):
    lines = [
        "# TASK: Thumbnail Analysis & Competitor Comparison — WHOLE-NICHE LEDGER",
        f"Judge MY thumbnail(s) against my competitors. My thumbnail image(s) are ATTACHED to this message — look at "
        f"them. For the competitors, you are given a LEDGER: a visual fingerprint (brightness, contrast, saturation, "
        f"colourfulness, busyness, on-thumbnail text) computed by the tool from {ledger['count']} competitor thumbnails "
        f"(out of {ledger['candidates']}), with niche averages, text-usage rate and the most common thumbnail words. "
        "Compare my attached thumbnail's craft AND its numbers against this whole-niche picture. If no image is attached, say so.",
        "", "## My context", json.dumps({"niche": p.get("niche") or "", "audience": p.get("audience") or "", "channel": p.get("name") or ""}, ensure_ascii=False),
        "", "## My thumbnail(s) — attached images; here are their ids and computed fingerprints", json.dumps(own_fps, ensure_ascii=False),
        "", f"## Competitor thumbnail LEDGER — from {ledger['count']} thumbnails (primary evidence)", json.dumps(ledger, ensure_ascii=False),
        "", "## What to analyse (score each 0-10 for MY thumbnail vs this whole-niche picture)",
    ]
    for a in KIND_ASPECTS["thumbnail"]:
        lines.append(f"- {a}")
    lines += ["", "Use the ledger numbers to ground brightness, contrast, saturation, colourfulness, busyness and text-usage "
              "judgments across the WHOLE niche, and the common words for text patterns. Estimated click potential only — never claim CTR.",
              "", "## Policy re-check — for each condition say whether it applies to MY thumbnail(s)",
              json.dumps([{"id": r["id"], "condition": r["condition"]} for r in POLICY["thumbnail"]], ensure_ascii=False),
              "", "## Rules"]
    for r in AI_RULES:
        lines.append(f"- {r}")
    lines += ["", "## Reply with EXACTLY this JSON shape (fill every field; scores 0-10)", json.dumps(SCHEMA["thumbnail"], ensure_ascii=False, indent=1)]
    return "\n".join(lines)


# ================================================================ Thumbnail TEXT & typography (AI reads real images)
# The local OCR is unreliable, so we do NOT trust it for text. Instead the tool downloads the top competitor
# thumbnails and the AI (vision) reads the real images — far better than OCR — to recommend the best text + style.
THUMB_TEXT_N = 12  # how many top competitor thumbnails to hand to the AI as attached images


def thumb_text_schema():
    return {
        "recommendedText": [{"text": "1-4 words to put on the thumbnail", "why": "why it fits this video + the niche"}],
        "style": {"case": "ALL CAPS | Title Case | lowercase", "weight": "heavy/bold | regular",
                  "colors": [{"role": "fill | outline | highlight", "hex": "#RRGGBB", "name": "white"}],
                  "placement": "top-left | centre | bottom-third | ...", "size": "small | medium | large",
                  "lines": 1, "outline": True},
        "patternsAcrossCompetitors": ["what the high-performing thumbnails consistently do with text"],
        "avoid": ["text mistakes to avoid for this niche"],
        "fontGuidance": "closest freely-available fonts (Google Fonts) that match the winning look; say 'not certain' rather than inventing a name",
        "policyRecheck": [{"id": "n1", "applies": "yes|no|unsure", "evidence": "short reason"}],
    }


def build_thumb_text_prompt(p, own_fps, comp_meta, ledger=None):
    lines = [
        "# TASK: Thumbnail TEXT & typography recommendation (read the images yourself — ignore any OCR)",
        "ATTACHED images, in order: [0] MY thumbnail(s), then the TOP competitor thumbnails (highest views first). "
        "READ the on-image text yourself from the pictures. From the HIGH-PERFORMING competitor thumbnails, work out the "
        "winning TEXT patterns — the words/angle, ALL-CAPS vs mixed, fill & outline colour, placement, size, number of "
        "words and lines — and recommend the BEST text + style for MY thumbnail, for this one video.",
        "", "## My context", json.dumps({"niche": p.get("niche") or "", "audience": p.get("audience") or "", "channel": p.get("name") or "", "title": (_title_list(p) or [""])[0]}, ensure_ascii=False),
        "", "## My thumbnail(s) (attached first)", json.dumps(own_fps, ensure_ascii=False),
        "", f"## Top competitor thumbnails attached ({len(comp_meta)}) — highest views first", json.dumps(comp_meta, ensure_ascii=False),
    ]
    if ledger:
        lines += ["", "## Whole-niche colour/visual context (computed from all competitors, for reference)",
                  json.dumps({"textUsageRate": ledger.get("textUsageRate"), "niche": ledger.get("niche"), "commonWords": ledger.get("commonWords", [])[:20]}, ensure_ascii=False)]
    lines += ["", "## Rules",
              "- Reply with ONE JSON object only, matching the schema below.",
              "- Read the text from the attached images; do NOT rely on provided OCR (it is unreliable).",
              "- Base the recommendation on the high-performing competitors, not generic advice. Keep my niche and title in mind.",
              "- For fonts: name the exact font only if confident; otherwise give 2-3 close freely-available (Google Fonts) matches and say you are not certain. Never invent a font name.",
              "- This is editorial guidance, not a CTR/views prediction.",
              "", "## Reply with EXACTLY this JSON shape", json.dumps(thumb_text_schema(), ensure_ascii=False, indent=1)]
    return "\n".join(lines)


def build_font_finder_prompt(recommended_text=None):
    extra = f"\nThe text I want to put on my thumbnail is: \"{recommended_text}\". Tell me the exact font/style to set it in to match the look." if recommended_text else ""
    return (
        "You are a thumbnail typography expert. I have ATTACHED one YouTube thumbnail image. Read and analyse ONLY the "
        "main text on it. This is for recreating the text style on one of my own videos." + extra + "\n\n"
        "Tell me, for the biggest/main text:\n"
        "1. FONT: the exact font name if you are confident. If NOT sure, say \"not certain\" and give 2-3 closest freely-"
        "available matches (prefer Google Fonts) — do NOT invent a name you are unsure of.\n"
        "2. STYLE: weight (heavy/bold/black), ALL CAPS or not, condensed or wide, rounded or sharp, italic or upright.\n"
        "3. COLOUR: fill colour as a hex code, outline/stroke colour as a hex code (\"none\" if no outline), plus any shadow/glow.\n"
        "4. PLACEMENT: where the text sits (top-left, centre, bottom-third, ...) and its size relative to the image (small/medium/large).\n"
        "5. LINES & WORDS: how many lines and words.\n"
        "6. PLAIN DESCRIPTION: 2-3 sentences describing the look in simple words so a non-designer can recreate it in Canva/Photoshop.\n\n"
        "If you truly cannot identify the exact font, give the closest free alternatives and tell me how to find it myself "
        "(which letter shapes to look at, or tools like WhatTheFont / Matcherator). Never claim a font name you are not sure about. "
        "Reply in clear bullet points."
    )


# ================================================================ Competitor pack → Word doc + JSON compare prompt
# New thumbnail flow: pick the top-N most-viewed competitor thumbnails, hand them to the user's own AI as a Word
# document (images + data + whole-niche numbers), plus a JSON prompt that asks the AI to compare the user's own
# thumbnail against them and return a verdict. No API key needed — the user uses their own ChatGPT/Claude/Gemini.
THUMB_DOC_IMG_MAX_PX = 640          # competitor thumbnails downscaled before embedding
THUMB_DOC_IMG_Q = 72                # JPEG quality for embedded copies
THUMB_DOC_BUDGET = 45 * 1024 * 1024  # keep the .docx well under the 50 MB limit
THUMB_DOC_HARD_CAP = 150            # most images embedded even when "All" is chosen (doc stays openable)


def _compress_thumb_jpeg(path, max_px=THUMB_DOC_IMG_MAX_PX, q=THUMB_DOC_IMG_Q):
    try:
        import io as _io
        from PIL import Image
        im = Image.open(path).convert("RGB")
        im.thumbnail((max_px, max_px))
        b = _io.BytesIO(); im.save(b, "JPEG", quality=q, optimize=True)
        return b.getvalue()
    except Exception:
        try:
            return open(path, "rb").read()
        except Exception:
            return None


def _tt_str(v):
    t = v.get("thumbnailText")
    if isinstance(t, list):
        return " ".join(str(x) for x in t if x)
    return str(t or "")


def build_thumb_compare_docx(p, items, ledger):
    """items: list of (channel, video, image_bytes-or-None), highest views first. Returns .docx bytes."""
    import io as _io
    from docx import Document
    from docx.shared import Inches
    doc = Document()
    doc.add_heading("Competitor Thumbnail Pack — " + (p.get("name") or "project"), 0)
    doc.add_paragraph("Niche: %s    Audience: %s" % (p.get("niche") or "-", p.get("audience") or "-"))
    doc.add_paragraph("How to use: give your AI (ChatGPT / Claude / Gemini) YOUR own thumbnail image + this document, "
                      "then paste the JSON prompt from the tool. The AI compares your thumbnail against these top "
                      "competitors and returns a verdict. Editorial only — not a CTR/views prediction.")
    if ledger:
        doc.add_heading("Whole-niche numbers (measured from %d of %d competitor thumbnails)"
                        % (ledger.get("count", 0), ledger.get("candidates", 0)), level=1)
        doc.add_paragraph("On-thumbnail text used by %s%% of competitors." % ledger.get("textUsageRate"))
        niche = ledger.get("niche") or {}
        for f in (ledger.get("fields") or []):
            a = niche.get(f) or {}
            if a:
                doc.add_paragraph("%s — median %s, avg %s (range %s–%s)"
                                  % (f, a.get("median"), a.get("avg"), a.get("min"), a.get("max")))
        cw = ", ".join((ledger.get("commonWords") or [])[:20])
        if cw:
            doc.add_paragraph("Most common thumbnail words: " + cw)
    doc.add_heading("Top competitor thumbnails (highest views first)", level=1)
    for i, (ch, v, img) in enumerate(items, 1):
        doc.add_heading("%d. %s" % (i, (v.get("title") or "")[:90]), level=2)
        meta = "Channel: %s   |   Views: %s   |   Published: %s" % (ch, v.get("viewCount"), v.get("publishedAt"))
        tt = _tt_str(v)
        if tt:
            meta += "   |   On-thumb text: " + tt
        doc.add_paragraph(meta)
        if img:
            try:
                doc.add_picture(_io.BytesIO(img), width=Inches(5.2))
            except Exception:
                pass
    out = _io.BytesIO(); doc.save(out); return out.getvalue()


def build_thumb_compare_json(p, ledger, n_in_doc):
    """A ready-to-paste JSON prompt: compare MY thumbnail vs the competitor Word doc → verdict."""
    schema = {
        "perCriterion": [{"criterion": "composition | hook/curiosity | emotion | colour & contrast | typography & phone readability | subject clarity | title alignment | originality",
                          "yourScore": 0, "nicheTypical": "what the winning competitors do", "note": "what to change"}],
        "overall": {"verdict": "use it | fix first | redo", "score": 0, "summary": "one-paragraph verdict"},
        "topFixes": ["the most important concrete fixes, in order"],
        "textSuggestions": ["1-4 word headline ideas that fit this niche"],
        "policy": [{"id": "n1", "applies": "yes|no|unsure", "evidence": "short reason"}],
    }
    obj = {
        "task": "Compare MY thumbnail against the top competitor thumbnails in the attached Word document and give a verdict.",
        "instructions": [
            "I will attach TWO things: (1) MY own thumbnail image, and (2) a Word document containing the top %d competitor "
            "thumbnails (highest views first) with their data and whole-niche numbers." % n_in_doc,
            "Treat the competitor thumbnails and numbers in the document as the standard for this niche.",
            "Judge MY thumbnail against them on: composition, hook/curiosity, emotion, colour & contrast, typography & "
            "readability at phone size, subject clarity, alignment with my title, and originality.",
            "Score each 0-10 for MY thumbnail, state the niche-typical level, and give concrete fixes.",
            "Editorial judgment only — never predict CTR, views or virality, and never invent data.",
            "Reply with ONE JSON object only, matching responseSchema.",
        ],
        "myContext": {"niche": p.get("niche") or "", "audience": p.get("audience") or "",
                      "channel": p.get("name") or "", "title": (_title_list(p) or [""])[0]},
        "nicheNumbers": ({"textUsageRate": ledger.get("textUsageRate"), "niche": ledger.get("niche"),
                          "commonWords": (ledger.get("commonWords") or [])[:20]} if ledger else {}),
        "responseSchema": schema,
    }
    return json.dumps(obj, ensure_ascii=False, indent=1)
