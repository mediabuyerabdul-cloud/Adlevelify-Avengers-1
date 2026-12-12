"""Exports for Video Analyzer reports: HTML (self-contained, printable → PDF), XLSX, CSV, SRT/VTT."""
from __future__ import annotations

import base64
import csv
import html as H
import io
import time
from pathlib import Path

from PIL import Image

from analyzer.media import fmt_ts

STATUS_COL = {"YouTube-Confirmed Violation": "#b42318", "Potential Violation": "#d92d20", "Needs Human Review": "#b54708",
              "No Issue Detected": "#067647", "Not Assessed": "#475467"}


def _thumb_b64(path, w=320):
    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((w, w))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=72)
            return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
    except Exception:
        return None


def _span(f):
    a, b = f.get("start") or 0, f.get("end") or 0
    return fmt_ts(a) + (f"–{fmt_ts(b)}" if b and b - a > 0.5 else "")


def findings_csv(rep):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["#", "Time", "Start (s)", "End (s)", "Area", "Type", "Category", "Severity", "Confidence", "Finding", "Explanation", "Suggested fix"])
    for f in rep["findings"]:
        w.writerow([f["id"], _span(f), round(f.get("start") or 0, 2), round(f.get("end") or 0, 2), f["module"], f["type"], f.get("category"),
                    f["severity"], f["confidence"], f["title"], f.get("explanation", ""), f.get("suggestion", "")])
    return ("﻿" + out.getvalue()).encode("utf-8")


def subtitles(segs, fmt):
    def ts(t, sep):
        h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
        return f"{h:02d}:{m:02d}:{int(s):02d}{sep}{int(round((s % 1) * 1000)) % 1000:03d}"
    lines = ["WEBVTT", ""] if fmt == "vtt" else []
    for i, s in enumerate(segs, 1):
        if fmt == "srt":
            lines.append(str(i))
        lines.append(f"{ts(s['start'], ',' if fmt == 'srt' else '.')} --> {ts(s['end'], ',' if fmt == 'srt' else '.')}")
        lines.append(s["text"])
        lines.append("")
    return "\n".join(lines)


def xlsx(rep):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    bold = Font(bold=True)
    head = PatternFill("solid", fgColor="1F2937")
    hfont = Font(bold=True, color="FFFFFF")
    wrap = Alignment(wrap_text=True, vertical="top")

    def header(ws, cols, widths):
        ws.append(cols)
        for i, c in enumerate(ws[ws.max_row], 1):
            c.fill, c.font = head, hfont
            ws.column_dimensions[c.column_letter].width = widths[i - 1]
        ws.freeze_panes = ws.cell(row=ws.max_row + 1, column=1)

    ws = wb.active
    ws.title = "Summary"
    v = rep["verdicts"]
    info = rep["info"]
    rows = [("Project", rep["project"].get("name")), ("Title", rep["project"].get("title")), ("Analysed", time.strftime("%Y-%m-%d %H:%M", time.localtime(rep["createdAt"]))),
            ("Duration", fmt_ts(info["duration"])), ("Resolution", f"{info.get('width')}×{info.get('height')} @ {info.get('fps')} fps"),
            ("Production assessment", v["production"]), ("Policy assessment", v["policy"]), ("Items needing human review", v["needsReview"]),
            ("Production issues (high/medium/low)", f"{v['productionCounts']['high']} / {v['productionCounts']['medium']} / {v['productionCounts']['low']}"),
            ("Note", "Policy statuses are assessments from the checks that ran — only YouTube can confirm a violation. " + rep["policy"].get("heuristicNote", ""))]
    for r in rows:
        ws.append(r)
        ws.cell(ws.max_row, 1).font = bold
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 100
    ws.append([])
    ws.append(["Coverage"])
    ws.cell(ws.max_row, 1).font = bold
    for c in rep["coverage"]:
        ws.append([c["module"], f"{c['status']} — {c['detail']}"])

    ws = wb.create_sheet("Findings")
    header(ws, ["#", "Frame", "Time", "Area", "Severity", "Confidence", "Finding", "Explanation", "Suggested fix"], [5, 24, 16, 10, 10, 11, 40, 70, 60])
    for f in rep["findings"]:
        ws.append([f["id"], "", _span(f), f["module"], f["severity"], f["confidence"], f["title"], f.get("explanation", ""), f.get("suggestion", "")])
        r = ws.max_row
        for c in ws[r]:
            c.alignment = wrap
        fr = ((f.get("evidence") or {}).get("frames") or [None])[0]
        if fr and Path(fr).exists():
            try:
                with Image.open(fr) as im:
                    im = im.convert("RGB")
                    im.thumbnail((160, 90))
                    b = io.BytesIO()
                    im.save(b, "PNG")
                img = XLImage(io.BytesIO(b.getvalue()))
                ws.add_image(img, f"B{r}")
                ws.row_dimensions[r].height = 72
            except Exception:
                pass

    ws = wb.create_sheet("Policy review")
    header(ws, ["Area", "Check", "Status", "Severity", "Confidence", "Explanation", "Evidence", "Corrections", "Missing information", "Official source (date checked)"],
           [22, 34, 24, 10, 11, 70, 40, 60, 50, 60])
    for r_ in rep["policy"]["rows"] + rep["policy"]["adRows"] + rep["policy"]["copyrightRows"]:
        ws.append([r_["group"], r_["title"], r_["status"], r_["severity"], r_["confidence"], r_["explanation"] + (f" Note: {r_['note']}" if r_.get("note") else ""),
                   "\n".join(f"{e['time']}: {e['text']}" for e in r_["evidence"]), "\n".join(r_["corrections"]), "\n".join(r_["missing"]),
                   "\n".join(f"{s['name']}: {s['url']} ({s['checked']})" for s in r_["sources"])])
        for c in ws[ws.max_row]:
            c.alignment = wrap
        ws.cell(ws.max_row, 3).font = Font(bold=True, color=STATUS_COL.get(r_["status"], "#000000").lstrip("#"))
        for s in r_.get("subChecks", []):
            ws.append(["", "↳ " + s["title"], s["status"], "", "", s["explanation"], "", "\n".join(s["corrections"]), "",
                       "\n".join(f"{x['name']}: {x['url']} ({x['checked']})" for x in s["sources"])])
            for c in ws[ws.max_row]:
                c.alignment = wrap

    if rep.get("gemini"):
        ws = wb.create_sheet("Outside AI")
        header(ws, ["Time", "Section", "Severity", "Check", "Finding", "Explanation", "Fix"], [16, 12, 10, 22, 40, 80, 60])
        for f in rep["gemini"].get("findings", []):
            ws.append([_span(f), f["section"], f["severity"], f.get("check", ""), f["title"], f.get("explanation", ""), f.get("suggestion", "")])
            for c in ws[ws.max_row]:
                c.alignment = wrap

    ws = wb.create_sheet("Checklist")
    header(ws, ["Priority", "Time", "Area", "Action"], [9, 12, 26, 120])
    for it in rep["checklist"]:
        ws.append([it["priority"] + 1, fmt_ts(it["time"]) if it.get("time") is not None else "—", it["area"], it["text"]])
        ws.cell(ws.max_row, 4).alignment = wrap

    if rep.get("sentences"):
        ws = wb.create_sheet("Script vs narration")
        header(ws, ["#", "Time", "Narrated", "Script sentence"], [5, 16, 10, 120])
        for s in rep["sentences"]:
            ws.append([s["i"] + 1, fmt_ts(s["start"]), f"{s['coverage']:.0%}", s["text"]])
    if rep.get("transcript"):
        ws = wb.create_sheet("Transcript")
        header(ws, ["Start", "End", "Text"], [12, 12, 120])
        for s in rep["transcript"]:
            ws.append([fmt_ts(s["start"]), fmt_ts(s["end"]), s["text"]])
    ws = wb.create_sheet("Shots")
    header(ws, ["#", "Start", "End", "Seconds"], [6, 12, 12, 10])
    for s in rep["shots"]:
        ws.append([s["i"] + 1, fmt_ts(s["start"]), fmt_ts(s["end"]), s["dur"]])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _srcs(sources):
    return "".join('<div><a href="' + H.escape(s["url"]) + '">' + H.escape(s["name"]) + '</a> <span class="dim">(' + H.escape(s["checked"]) + ')</span></div>' for s in sources)


def html(rep):
    e = H.escape
    v = rep["verdicts"]
    info = rep["info"]
    css = """body{font:14px/1.5 -apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#101828;max-width:1100px;margin:24px auto;padding:0 20px}
h1{font-size:26px;margin:0}h2{font-size:19px;margin:28px 0 8px;border-bottom:2px solid #eaecf0;padding-bottom:4px}
.v{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0}.v div{border:1px solid #d0d5dd;border-radius:10px;padding:10px 14px}.v b{display:block;font-size:17px}
table{border-collapse:collapse;width:100%;margin:6px 0}td,th{border:1px solid #eaecf0;padding:6px 8px;vertical-align:top;text-align:left}th{background:#f9fafb}
.st{font-weight:700}.dim{color:#667085}.f{display:flex;gap:12px;border-bottom:1px solid #eaecf0;padding:10px 0;break-inside:avoid}.f img{width:200px;border-radius:6px}
.sev-high{color:#b42318}.sev-medium{color:#b54708}.sev-low{color:#475467}a{color:#155eef}@media print{a{color:inherit}}"""
    out = [f"<!doctype html><html><head><meta charset='utf-8'><title>Video analysis — {e(rep['project'].get('name') or '')}</title><style>{css}</style></head><body>"]
    out.append(f"<h1>Video Analyzer report</h1><div class='dim'>{e(rep['project'].get('name') or '')} · {e(rep['project'].get('title') or '')} · "
               f"{fmt_ts(info['duration'])} · {info.get('width')}×{info.get('height')} · analysed {time.strftime('%Y-%m-%d %H:%M', time.localtime(rep['createdAt']))}</div>")
    out.append(f"<div class='v'><div>Production<b>{e(v['production'])}</b></div><div>Policy<b>{e(v['policy'])}</b></div><div>Needs human review<b>{v['needsReview']}</b></div>"
               f"<div>Production issues<b>{v['productionCounts']['high']} high · {v['productionCounts']['medium']} medium · {v['productionCounts']['low']} low</b></div></div>")
    out.append("<p class='dim'>Policy statuses are assessments based on the checks that ran. Only YouTube can confirm a violation; “YouTube-Confirmed Violation” is used only when you reported YouTube's decision. "
               + e(rep["policy"].get("heuristicNote", "")) + "</p>")
    out.append("<h2>Prioritised checklist</h2><ol>" + "".join(f"<li>{('<b>' + fmt_ts(i['time']) + '</b> ') if i.get('time') is not None else ''}{e(i['text'])} <span class='dim'>({e(i['area'])})</span></li>" for i in rep["checklist"]) + "</ol>")
    out.append("<h2>Policy review</h2><table><tr><th>Area</th><th>Status</th><th>Explanation & evidence</th><th>Corrections / missing info</th><th>Source (checked)</th></tr>")
    for r_ in rep["policy"]["rows"] + rep["policy"]["adRows"] + rep["policy"]["copyrightRows"]:
        ev = "".join(f"<div class='dim'>{e(x['time'])}: {e(x['text'] or '')}</div>" for x in r_["evidence"][:8])
        sub = "".join(f"<div>↳ <b>{e(s['title'])}</b>: <span class='st' style='color:{STATUS_COL[s['status']]}'>{e(s['status'])}</span> — {e(s['explanation'])}</div>" for s in r_.get("subChecks", []))
        out.append(f"<tr><td><b>{e(r_['group'])}</b><div class='dim'>{e(r_['title'])}</div></td><td class='st' style='color:{STATUS_COL[r_['status']]}'>{e(r_['status'])}</td>"
                   f"<td>{e(r_['explanation'])}{('<div class=dim>' + e(r_['note']) + '</div>') if r_.get('note') else ''}{ev}{sub}</td>"
                   f"<td>{''.join('<div>• ' + e(c) + '</div>' for c in r_['corrections'])}{''.join('<div class=dim>Missing: ' + e(m) + '</div>' for m in r_['missing'])}</td>"
                   f"<td>{_srcs(r_['sources'])}</td></tr>")
    out.append("</table>")
    ap = rep["policy"]["appeal"]
    out.append("<h2>Appeal or reapply</h2><ul>" + "".join(f"<li>{e(p)}</li>" for p in ap["points"]) + "</ul><div class='dim'>" +
               " · ".join(f"<a href='{e(s['url'])}'>{e(s['name'])}</a> ({e(s['checked'])})" for s in ap["sources"]) + "</div>")
    out.append("<h2>All findings</h2>")
    for f in rep["findings"]:
        fr = ((f.get("evidence") or {}).get("frames") or [None])[0]
        img = _thumb_b64(fr) if fr else None
        imgtag = '<img src="' + img + '">' if img else ""
        out.append(f"<div class='f'>{imgtag}<div><b>{_span(f)}</b> · <span class='sev-{f['severity']}'>{e(f['severity'])}</span> · "
                   f"<span class='dim'>{e(f['module'])} · confidence {e(f['confidence'])}</span><div><b>{e(f['title'])}</b></div><div>{e(f.get('explanation', ''))}</div>"
                   f"<div class='dim'>Fix: {e(f.get('suggestion', ''))}</div></div></div>")
    G = rep.get("gemini")
    if G:
        out.append(f"<h2>Outside AI second opinion ({e(G.get('ai') or 'Gemini')})</h2><p class='dim'>Imported from {e(G.get('model') or G.get('ai') or 'Gemini')} — each item is checked against the tool's data.</p>")
        for f in G.get("findings", []):
            out.append(f"<div class='f'><div><b>{_span(f)}</b> · <span class='sev-{f['severity']}'>{e(f['severity'])}</span> · <span class='dim'>{e(f['section'])} · {e(f.get('check', ''))}</span>"
                       f"<div><b>{e(f['title'])}</b></div><div>{e(f.get('explanation', ''))}</div><div class='dim'>Fix: {e(f.get('suggestion', ''))}</div></div></div>")
    out.append("<h2>Coverage</h2><table>" + "".join(f"<tr><td>{e(c['module'])}</td><td>{e(c['status'])}</td><td class='dim'>{e(c['detail'])}</td></tr>" for c in rep["coverage"]) + "</table>")
    if rep["policy"].get("guardrails"):
        out.append("<h2>Advice removed by the safety filter</h2><ul>" + "".join(f"<li>{e(str(g['removed']))} <span class='dim'>— {e(g['reason'])}</span></li>" for g in rep["policy"]["guardrails"]) + "</ul>")
    out.append("</body></html>")
    return "".join(out)
