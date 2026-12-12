"""Gemini bridge for the Thumbnail and Description analyzers (copy a prompt → paste the answer into your own Gemini
account → paste Gemini's answer back), plus: YouTube notice reader (appeal vs reapply) and HTML exports.

Gemini's answer is never taken on trust: thumbnail text ideas go through the same checker as the tool's own
suggestions, and a rewritten description is checked for new links, numbers/names the video doesn't state,
sensational wording and the guardrails — chapter times are always replaced by the tool's verified ones."""
from __future__ import annotations

import base64
import html as H
import io
import json
import re
import time

from . import desc_an, policy, textkit as tk, thumbs_an
from .gemini_bridge import _extract_json

STATUS_COL = {"YouTube-Confirmed Violation": "#b42318", "Potential Violation": "#d92d20", "Needs Human Review": "#b54708",
              "No Issue Detected": "#067647", "Not Assessed": "#475467"}


def _transcript(rep_va, limit=30000):
    segs = (rep_va or {}).get("transcript") or []
    out, n = [], 0
    for s in segs:
        line = f"[{tk.ts(s['start'])}] {s['text'].strip()}"
        n += len(line)
        if n > limit:
            out.append("[… transcript shortened …]")
            break
        out.append(line)
    return "\n".join(out)


# ================================================================ thumbnails
def thumb_order(rep):
    return [o for o in rep["options"]]


def thumb_prompt(p, rep, rep_va):
    from . import lite
    opts = thumb_order(rep)
    if lite.ON:
        lab = "\n".join(f"T{i + 1} = “{o['name']}”" for i, o in enumerate(opts))
    else:
        lab = "\n".join(f"T{i + 1} = “{o['name']}” — text read by the tool: “{(o['features'].get('text') or {}).get('text') or '(no text)'}”" for i, o in enumerate(opts))
    obs = []
    for c in (rep.get("niche") or {}).get("observations") or []:
        for it in c["items"][:3]:
            obs.append(f"- {c['label']}: {it['text']} ({it['link']})")
    hook = " ".join(s["text"] for s in ((rep_va or {}).get("transcript") or []) if s.get("start", 0) < 90)
    fmt = lite.TA_KEYS.replace("{{", "{").replace("}}", "}") if lite.ON else (
        '{"thumbnails": [{"label": "T1", "ratings": {"clarity": 0, "text": 0, "emotion": 0, "curiosity": 0, "titleFit": 0, "overall": 0},\n'
        '   "strengths": ["..."], "weaknesses": ["..."], "defects": ["..."], "misleading": "no | maybe | yes", "misleadingWhy": "", "fixes": ["concrete change"]}],\n'
        ' "pick": "T1 | none", "pickWhy": "...",\n "textIdeas": [{"text": "...", "why": "..."}]}')
    extra = ("\nThis tool runs without any text reader or face detector on this PC, so YOUR reading of each thumbnail is the measurement: "
             "write down the text exactly as it appears (keep its capitals and its spelling mistakes — never silently correct them), "
             "count the people and estimate sizes honestly.\n") if lite.ON else ""
    return f"""You are an experienced YouTube thumbnail designer and reviewer. I am attaching {len(opts)} thumbnail option(s) for ONE video, as images, in this order:
{lab}

Video title: "{p.get('title') or ''}"
What the video's first 90 seconds say: "{hook[:1800]}"
Script excerpt: "{(p.get('script') or '')[:1500]}"

Patterns measured on this niche's thumbnails (top performers = videos that beat their own channel's median views; correlation is not proof of cause):
{chr(10).join(obs[:15]) or '- (no reference channels selected)'}

For EACH thumbnail judge: visual clarity & focal point, composition, contrast/colour/lighting, text readability at phone size, spelling,
subject & facial expression and whether the emotion fits the story, clutter, visual defects (distorted faces/hands, AI artefacts),
curiosity, how well it works WITH the title (complements, doesn't just repeat it), and whether it promises anything the video doesn't deliver.
Then say which one you'd use — or "none" if none is good enough. Don't force a winner.
Then suggest up to 6 thumbnail texts (2–5 words) that only claim what the video states.

Ratings are your editorial judgement on a 0–10 scale, NOT a prediction of click-through rate or views.{extra}
Reply with ONE JSON code block only, exactly in this shape:
```json
{fmt}
```"""


def thumb_parse(text, rep, p, rep_va, ai_name="Gemini"):
    data = _extract_json(text)
    opts = thumb_order(rep)
    by = {f"T{i + 1}": o for i, o in enumerate(opts)}
    out, warn, glog = [], [], []
    for t in data.get("thumbnails") or []:
        o = by.get(str(t.get("label", "")).strip().upper())
        if not o:
            warn.append(f"Unknown label {t.get('label')!r} skipped.")
            continue
        ratings = {}
        for k, v in (t.get("ratings") or {}).items():
            try:
                ratings[k] = max(0.0, min(10.0, float(v)))
            except (TypeError, ValueError):
                pass
        out.append({"id": o["id"], "name": o["name"], "ratings": ratings,
                    "strengths": [str(x) for x in (t.get("strengths") or [])][:6], "weaknesses": [str(x) for x in (t.get("weaknesses") or [])][:6],
                    "defects": [str(x) for x in (t.get("defects") or []) if str(x).strip() and not re.search(r"^\s*(none|no)\b", str(x), re.I)][:5],
                    "misleading": str(t.get("misleading") or "").lower()[:10], "misleadingWhy": str(t.get("misleadingWhy") or "")[:300],
                    "fixes": policy.clean_advice([str(x) for x in (t.get("fixes") or [])][:6], glog), "raw": t})
    pick = str(data.get("pick") or "").strip().upper()
    pick_id = by[pick]["id"] if pick in by else None
    segs = (rep_va or {}).get("transcript") or []
    comp_texts = [e["text"] for e in ((rep.get("niche") or {}).get("examples") or []) if e.get("text")]
    ideas = []
    for x in (data.get("textIdeas") or [])[:8]:
        if isinstance(x, dict) and str(x.get("text", "")).strip():
            t_ = str(x["text"]).strip().upper()[:60]
            if policy.lint(t_):
                continue
            ideas.append({"text": t_, "why": str(x.get("why", ""))[:240], "check": thumbs_an.check_text(t_, p.get("title") or "", segs, p.get("script") or "", comp_texts)})
    # the tool's own policy status still rules
    tool = {o["id"]: o for o in rep["options"]}
    note = None
    if pick_id and tool[pick_id]["worstStatus"] in ("Potential Violation", "YouTube-Confirmed Violation"):
        note = f"{ai_name} picked {tool[pick_id]['name']}, but the tool's policy review marks it “{tool[pick_id]['worstStatus']}” — a high design rating doesn't override a policy concern."
    if not out:
        raise ValueError("The answer had no thumbnails in it. Ask the AI: “Reply again with only the JSON code block.”")
    return {"thumbnails": out, "pick": pick_id, "pickNone": pick == "NONE", "pickWhy": str(data.get("pickWhy") or "")[:500], "textIdeas": ideas,
            "warnings": warn + ([note] if note else []), "guardrails": glog}


# ================================================================ description
def desc_prompt(p, rep, rep_va):
    ch = rep["chapters"]["suggested"]
    ver = "\n".join(f"{tk.ts(c['time'])} {c['title']}" for c in ch.get("chapters") or [] if c.get("time") is not None)
    disc = [d["wording"] for d in rep.get("disclosures") or [] if d.get("default") and not d.get("alreadyThere")]
    norms = []
    for k, e in (rep.get("competitors") or {}).get("features", {}).items():
        if e.get("binary"):
            norms.append(f"- {e['label']}: {e['topShare']:.0%} of top performers")
        else:
            norms.append(f"- {e['label']}: top performers median {e['topMedian']}")
    issues = "\n".join(f"- {i['problem']}: “{i['text']}”" for i in rep["issues"][:25])
    return f"""You are an expert YouTube description editor. Improve the description of my video. Be accurate: describe only what the video contains.

Video title: "{p.get('title') or ''}"
Length: {tk.ts(rep.get('duration') or 0)}

CURRENT DESCRIPTION:
\"\"\"{rep.get('original') or ''}\"\"\"

Main topics of the video (measured from the narration): {', '.join(k['term'] for k in rep.get('keywords', [])[:12])}
Problems my tool already found:
{issues or '- none'}
How top-performing videos in my niche structure descriptions (correlation, not proof of cause):
{chr(10).join(norms) or '- (no reference channels)'}

VERIFIED CHAPTERS (times are measured from the narration — keep these times EXACTLY, you may only improve the titles):
{ver or '(none — do not add timestamps)'}

Statements I confirmed are true (include them as written): {' / '.join(disc) or 'none'}

TRANSCRIPT WITH TIMESTAMPS:
{_transcript(rep_va)}

Rules: fix grammar and spelling; make the first 1–2 sentences say what the video is about using the main topic words naturally;
keep my links, credits and sources exactly as they are and add NO new links, sources, sponsors or permissions; no keyword lists;
at most 3 relevant hashtags; no clickbait or claims the transcript doesn't support.
Reply with ONE JSON code block only:
```json
{{"corrections": [{{"original": "exact text from my description", "corrected": "...", "why": "..."}}],
 "openingOptions": ["...", "..."],
 "chapterTitles": [{{"time": "0:00", "title": "..."}}],
 "revisedDescription": "the full description, ready to paste",
 "notes": ["anything I should check"]}}
```"""


def desc_parse(text, rep, p, rep_va):
    data = _extract_json(text)
    orig = rep.get("original") or ""
    segs = (rep_va or {}).get("transcript") or []
    narration = " ".join(s.get("text", "") for s in segs)
    said_nums = tk.spoken_numbers(narration + " " + (p.get("script") or "") + " " + (p.get("title") or "") + " " + orig)
    known = {tk.stem(w) for w in tk.content_words(narration + " " + (p.get("script") or "") + " " + (p.get("title") or "") + " " + orig)}
    glog = []
    corr = []
    for c in (data.get("corrections") or [])[:60]:
        if not isinstance(c, dict):
            continue
        o, n = str(c.get("original", "")), str(c.get("corrected", ""))
        if o and n and o != n:
            corr.append({"original": o, "corrected": n, "why": str(c.get("why", ""))[:200], "found": o in orig})
    rev = str(data.get("revisedDescription") or "")
    problems = []
    if rev:
        old_links = set(desc_an.URL.findall(orig))
        new_links = [l for l in desc_an.URL.findall(rev) if l not in old_links]
        if new_links:
            problems.append("New links that weren't in your description were removed: " + ", ".join(new_links))
            for l in new_links:
                rev = rev.replace(l, "")
        bad_nums = sorted({raw for v, m, pc, raw in tk.numbers(desc_an.URL.sub(" ", rev)) if not re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", raw.strip())
                           and not tk.number_supported(v, said_nums)})
        if bad_nums:
            problems.append("Numbers not stated in the video — check them: " + ", ".join(bad_nums))
        names = sorted({pn for pn in tk.proper_nouns(desc_an.URL.sub(" ", rev)) if tk.stem(pn) not in known})
        if names:
            problems.append("Names/places not in the video or your description — check them: " + ", ".join(names[:10]))
        if desc_an.MANIPULATIVE.search(rev):
            problems.append("Sensational wording: “" + desc_an.MANIPULATIVE.search(rev).group(0) + "”.")
        why = policy.lint(rev)
        if why:
            problems.append(f"Removed advice-like wording the tool blocks ({why}).")
        # chapters: always the tool's verified times
        verified = rep["chapters"]["suggested"].get("chapters") or []
        g_titles = {}
        for c in data.get("chapterTitles") or []:
            try:
                g_titles[tk.parse_ts(str(c.get("time", "")).strip())] = str(c.get("title", "")).strip()[:60]
            except Exception:
                pass
        lines = [l for l in rev.replace("\r", "").split("\n") if desc_an.line_kind(l) != "chapter"]
        if verified and rep["chapters"]["suggested"].get("verified"):
            chs = [{"time": c["time"], "title": g_titles.get(c["time"]) or c["title"]} for c in verified]
            block = desc_an.chapters_text(chs)
            # put the chapter list where Gemini put its chapters (or after the first paragraph)
            ins = next((i for i, l in enumerate(lines) if re.match(r"^\s*(chapters?|timestamps?)\s*:?\s*$", l, re.I)), None)
            if ins is not None:
                lines = lines[:ins + 1] + block.split("\n") + lines[ins + 1:]
            else:
                para_end = next((i for i, l in enumerate(lines) if i > 0 and not l.strip()), len(lines))
                lines = lines[:para_end] + ["", "Chapters:"] + block.split("\n") + lines[para_end:]
            if any(g_titles.get(c["time"]) is None for c in verified) and g_titles:
                problems.append("The AI's chapter times didn't all match the verified ones; the verified times were used.")
        rev = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"
        tags = desc_an.HASHTAG.findall(rev)
        if len(tags) > 3:
            problems.append(f"{len(tags)} hashtags — consider keeping 2–3.")
    opts = []
    for o in (data.get("openingOptions") or [])[:4]:
        o = str(o).strip()
        if o and not policy.lint(o):
            bad = [raw for v, m, pc, raw in tk.numbers(o) if not tk.number_supported(v, said_nums)]
            opts.append({"text": o, "ok": not bad and not desc_an.MANIPULATIVE.search(o), "problems": [f"numbers not in the video: {', '.join(bad)}"] if bad else []})
    return {"corrections": corr, "openingOptions": opts, "revised": rev, "problems": problems,
            "notes": [str(x)[:300] for x in (data.get("notes") or [])][:8], "guardrails": glog}


# ================================================================ notice reader (appeal vs reapply)
REASONS = [
    ("reused", r"reused content|reused|re-?uploaded|compilation", "Reused content", "monetization"),
    ("inauthentic", r"inauthentic|repetitive content|mass[- ]produced|repetitious|template", "Inauthentic / repetitive content", "monetization"),
    ("spam", r"spam|deceptive|misleading metadata|scam", "Spam, deceptive practices & scams", "spam"),
    ("copyright", r"copyright (strike|claim)|content id|takedown|infring", "Copyright", "strike"),
    ("cg", r"community guidelines|strike for|harmful|dangerous|hate|harass", "Community Guidelines", "cg"),
    ("ads", r"limited (or no )?ads|limited ads|not suitable for (most )?advertisers|yellow (icon|dollar)", "Advertiser-friendly guidelines (limited ads)", "limited_ads"),
    ("ypp", r"partner program|ypp|monetization (application|was not approved|rejected|disabled)|not eligible", "YouTube Partner Program decision", "ypp_rejected"),
]


def read_notice(text):
    t = (text or "").lower()
    found = [{"id": i, "label": l, "source": policy.src(s)[0]} for i, rx, l, s in REASONS if re.search(rx, t)]
    dates = re.findall(r"\b(?:\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})\b", text or "", re.I)
    days = re.findall(r"\b(\d{1,3})\s+days?\b", t)
    ids = {f["id"] for f in found}
    steps = {"appeal": [], "reapply": [], "other": []}
    if ids & {"reused", "inauthentic", "ypp"}:
        steps["appeal"] += ["Appeal only if you believe the decision is wrong — follow the instructions in your notice / YouTube Studio (there's a time limit, shown there).",
                            "Prepare a short, truthful video explaining what you create and how (your own research, script, narration, editing). Don't claim steps you didn't do.",
                            "Don't delete videos before appealing — reviewers look at the channel as it is."]
        steps["reapply"] += ["Use the reapply date shown in your notice / YouTube Studio — don't assume a fixed number of days.",
                             "Fix the issue across the channel (main theme, most viewed and newest videos), not in one video only."]
    if "copyright" in ids:
        steps["other"] += ["Copyright is separate from YPP: check the claim/strike in YouTube Studio → Copyright.",
                           "Options: let a strike expire, ask the claimant to retract, or file a counter notification only if you have the rights or a real fair-use case. Deleting the video doesn't remove a strike."]
    if "ads" in ids:
        steps["other"] += ["Limited ads is a per-video ad decision, not a YPP rejection: you can request human review from YouTube Studio for that video."]
    if "cg" in ids:
        steps["other"] += ["Community Guidelines strikes have their own appeal flow — follow the link in the notice."]
    if not found:
        steps["other"] += ["The tool couldn't recognise the reason. Paste the full notice text (from email or YouTube Studio)."]
    return {"reasons": found, "dates": dates[:5], "daysMentioned": sorted(set(days))[:5], "steps": steps,
            "sources": policy.src("ypp_rejected", "appeal", "strike", "limited_ads"),
            "note": "Appeal and reapplication are separate routes — pick the one that fits. Only YouTube's notice decides dates and reasons."}


# ================================================================ HTML exports
CSS = """body{font:14px/1.5 -apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#101828;max-width:1100px;margin:24px auto;padding:0 20px}
h1{font-size:26px;margin:0}h2{font-size:19px;margin:28px 0 8px;border-bottom:2px solid #eaecf0;padding-bottom:4px}h3{margin:18px 0 6px}
table{border-collapse:collapse;width:100%;margin:6px 0}td,th{border:1px solid #eaecf0;padding:6px 8px;vertical-align:top;text-align:left}th{background:#f9fafb}
.dim{color:#667085}.st{font-weight:700}.card{border:1px solid #d0d5dd;border-radius:12px;padding:14px;margin:12px 0;break-inside:avoid}
.card img{width:360px;border-radius:8px;float:right;margin:0 0 8px 14px}.sev-high{color:#b42318}.sev-medium{color:#b54708}.sev-low{color:#475467}
.big{font-size:20px;font-weight:800}pre{white-space:pre-wrap;background:#f9fafb;border:1px solid #eaecf0;border-radius:8px;padding:12px}a{color:#155eef}"""


def _img(path, w=640):
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((w, w))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=80)
            return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
    except Exception:
        return ""


def _srcs(s):
    e = H.escape
    return "".join(f"<div><a href='{e(x['url'])}'>{e(x['name'])}</a> <span class='dim'>(checked {e(x['checked'])})</span></div>" for x in s)


def _policy_table(P):
    e = H.escape
    out = ["<table><tr><th>Area</th><th>Status</th><th>Explanation</th><th>Corrections / missing</th><th>Official source</th></tr>"]
    for r in P["rows"] + P["adRows"] + P["copyrightRows"]:
        sub = "".join(f"<div>↳ <b>{e(s['title'])}</b>: <span class='st' style='color:{STATUS_COL[s['status']]}'>{e(s['status'])}</span> — {e(s['explanation'])}</div>" for s in r.get("subChecks", []))
        out.append(f"<tr><td><b>{e(r['group'])}</b><div class='dim'>{e(r['title'])}</div></td><td class='st' style='color:{STATUS_COL[r['status']]}'>{e(r['status'])}</td>"
                   f"<td>{e(r['explanation'])}{sub}</td><td>{''.join('<div>• ' + e(c) + '</div>' for c in r['corrections'])}"
                   f"{''.join('<div class=dim>Missing: ' + e(m) + '</div>' for m in r.get('missing', []))}</td><td>{_srcs(r['sources'])}</td></tr>")
    out.append("</table>")
    return "".join(out)


def thumb_html(rep, imgs):
    e = H.escape
    v = rep["verdict"]
    out = [f"<!doctype html><html><head><meta charset='utf-8'><title>Thumbnail analysis</title><style>{CSS}</style></head><body>",
           f"<h1>Thumbnail Analyzer report</h1><div class='dim'>{e(rep.get('title') or '')} · {len(rep['options'])} option(s) · "
           f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(rep['createdAt']))}</div>",
           f"<div class='card'><div class='big'>{e(v['text'])}</div>{''.join('<div>• ' + e(w) + '</div>' for w in v.get('why', []))}"
           f"{('<div class=dim>' + e(v['selectedNote']) + '</div>') if v.get('selectedNote') else ''}</div>",
           f"<p class='dim'>{e(rep['disclaimer'])}</p><h2>Ranking</h2>"]
    for o in rep["options"]:
        c = o["components"]
        src = _img(imgs.get(o["id"])) if imgs.get(o["id"]) else ""
        out.append(f"<div class='card'>{f'<img src={src!r}>' if src else ''}<div class='big'>#{o['rank']} {e(o['name'])} — {o['overall']}/10</div>"
                   f"<div class='dim'>Policy: <span class='st' style='color:{STATUS_COL[o['worstStatus']]}'>{e(o['worstStatus'])}</span>"
                   f"{' · not eligible: ' + e('; '.join(o['blockers'])) if o['blockers'] else ''}</div>"
                   f"<div>Text read: “{e((o['features'].get('text') or {}).get('text') or '(none)')}”</div>"
                   "<table><tr>" + "".join(f"<th>{e(l)}</th>" for _, l, _ in thumbs_an.COMP) + "</tr><tr>" +
                   "".join(f"<td>{c.get(k) if c.get(k) is not None else '—'}</td>" for k, _, _ in thumbs_an.COMP) + "</tr></table>"
                   + (f"<div><b>Ranks above the next one on:</b> {e('; '.join(o['aboveNext']))}</div>" if o.get("aboveNext") else "") +
                   "<h3>Problems & improvements</h3>" + "".join(f"<div class='sev-{f['severity']}'>• <b>{e(f['title'])}</b> ({e(f['category'])}) — {e(f['explanation'])} <i>{e(f['suggestion'])}</i></div>" for f in o["findings"]) +
                   "<h3>Alignment with the title & video</h3>" +
                   "".join(f"<div>✓ “{e(s['what'])}” — {e(s['where'])}{(' at ' + ', '.join(tk.ts(t) for t in s['times'])) if s['times'] else ''}</div>" for s in o["alignment"]["supported"]) +
                   "".join(f"<div class='sev-medium'>✗ “{e(u['what'])}” — not found in the video</div>" for u in o["alignment"]["unsupported"]) +
                   "".join(f"<div class='dim'>Similar frame at {tk.ts(m['time'])} ({m['similarity']:.0%}, {e(m['region'])})</div>" for m in o["alignment"]["frameMatches"]) +
                   "<h3>Text suggestions</h3>" + "".join(f"<div>{'✓' if s['check']['ok'] else '⚠'} <b>{e(s['text'])}</b> <span class='dim'>({e(s['source'])})</span> — {e(s['check']['explanation'])}</div>" for s in o["suggestions"]) +
                   "<h3>Policy review</h3>" + _policy_table(o["policy"]) + "</div>")
    n = rep.get("niche")
    if n:
        out.append(f"<h2>Competitor thumbnail patterns</h2><p class='dim'>{n['measured']} thumbnails from {e(', '.join(n['channels']))}. Top performers = outlier score ≥ {n['threshold']}× "
                   f"their channel's median ({n['nTop']} videos).</p>")
        for c in n["observations"]:
            out.append(f"<h3>{e(c['label'])}</h3>" + "".join(f"<div>• {e(i['text'])} <span class='dim'>— {e(i['link'])}</span></div>" for i in c["items"]))
    g = rep.get("gemini")
    if g:
        out.append(f"<h2>{e(g.get('ai') or 'Gemini')}'s view</h2>" + "".join(f"<div class='card'><b>{e(t['name'])}</b> overall {t['ratings'].get('overall', '—')}/10<div>{e('; '.join(t['weaknesses']))}</div></div>" for t in g["thumbnails"]))
    ap = rep.get("appeal") or {}
    out.append("<h2>Appeal or reapply</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in ap.get("points", [])) + "</ul>" + _srcs(ap.get("sources", [])))
    out.append("</body></html>")
    return "".join(out)


def desc_html(rep):
    e = H.escape
    s = rep["score"]
    out = [f"<!doctype html><html><head><meta charset='utf-8'><title>Description analysis</title><style>{CSS}</style></head><body>",
           f"<h1>Description Analyzer report</h1><div class='dim'>{e(rep.get('title') or '')} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(rep['createdAt']))}</div>",
           f"<div class='card'><div class='big'>{s['overall']}/10</div><div>" + " · ".join(f"{e(k)} {v if v is not None else '—'}" for k, v in s["parts"].items()) +
           f"</div><div class='dim'>{e(s['note'])}</div></div>",
           "<h2>Things to fix</h2><table><tr><th>Where</th><th>Exact wording</th><th>Problem</th><th>Suggested correction</th></tr>"]
    for i in rep["issues"]:
        out.append(f"<tr><td class='sev-{i['severity']}'>{e(i['section'])}{(' · line ' + str(i['line'])) if i.get('line') else ''}</td><td>{e(i['text'])}</td><td>{e(i['problem'])}</td><td>{e(i['fix'])}</td></tr>")
    out.append("</table><h2>Revised description (ready to paste)</h2><pre>" + e(desc_an.assemble(rep, {})) + "</pre>")
    ch = rep["chapters"]["suggested"]
    out.append(f"<h2>Chapters</h2><div class='dim'>{e(ch.get('note') or '')}</div><pre>{e(rep['chapters'].get('pasteText') or '')}</pre>")
    out.append("<h2>Policy review</h2>" + _policy_table(rep["policy"]))
    out.append(f"<p class='dim'>{e(rep['disclaimerNote'])}</p></body></html>")
    return "".join(out)
