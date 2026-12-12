"""XLSX / CSV / DOCX / JSON exports for the Phase 1 pages."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import textstats as ts
import thumbs

NAVY, MINT = "1B1C30", "7CDEC7"
XL_CELL_MAX = 32000

BASE_COLS = [
    ("#", 5), ("Video ID", 14), ("Title", 48), ("URL", 30), ("Type", 8), ("Published", 12), ("Day", 11),
    ("Month", 11), ("Year", 7), ("Time", 9), ("Duration", 9), ("Views", 12), ("Likes", 10), ("Comments", 10),
    ("Category", 16),
]
PAGE_COLS = {
    "transcripts": [("Transcript status", 14), ("Language", 10), ("Auto-generated", 10), ("Words", 9), ("Script / transcript", 90)],
    "thumbnails": [("Thumbnail", 24), ("Max-res URL", 44), ("HQ URL", 44), ("Thumbnail text (OCR)", 40)],
    "tags": [("Tag count", 9), ("Tags", 60), ("Hashtags", 24), ("Description length", 11), ("Description", 80), ("Thumbnail text (OCR)", 30)],
    "channel": [("Tags", 50), ("Hashtags", 20), ("Chapters", 8), ("Captions", 18), ("Transcript status", 14), ("Thumbnail URL", 44)],
}
PAGE_TITLE = {"transcripts": "Titles & Transcripts", "thumbnails": "Thumbnails", "tags": "Tags & Descriptions", "channel": "Channel data"}


def base_row(i, v, tz):
    d = ts.date_parts(v, tz)
    return [i, v["videoId"], v.get("title") or "", v.get("url") or "", ts.vtype(v), d["date"], d["day"], d["month"],
            d["year"], d["time"], ts.fmt_dur(v.get("durationSeconds")), v.get("viewCount"), v.get("likeCount"),
            v.get("commentCount"), v.get("category") or ""]


def page_row(page, v, for_xlsx):
    t = v.get("transcript") or {}
    if page == "transcripts":
        txt = t.get("text") or ""
        return [t.get("status") or (v.get("fetched") or {}).get("transcript") or "not fetched", t.get("language") or "",
                {True: "yes", False: "no"}.get(t.get("auto"), ""), t.get("wordCount") or (len(txt.split()) if txt else ""),
                txt[:XL_CELL_MAX] if for_xlsx else txt]
    if page == "thumbnails":
        th = v.get("thumbnails") or {}
        return ["", th.get("maxres", ""), th.get("high", ""), v.get("thumbnailText") if v.get("thumbnailText") is not None else "not scanned"]
    if page == "tags":
        desc = v.get("description") or ""
        tag_txt = ", ".join(v.get("tags") or []) or ("(creator added no tags)" if (v.get("fetched") or {}).get("details") else "(not fetched)")
        return [len(v.get("tags") or []), tag_txt, " ".join(v.get("hashtags") or []), len(desc),
                desc[:XL_CELL_MAX] if for_xlsx else desc,
                v.get("thumbnailText") if v.get("thumbnailText") is not None else "not scanned"]
    return [", ".join(v.get("tags") or []), " ".join(v.get("hashtags") or []), len(v.get("chapters") or []),
            ", ".join(c.get("code", "") + ("(auto)" if c.get("auto") else "") for c in v.get("captionLanguages") or []),
            t.get("status") or "", (v.get("thumbnails") or {}).get("high", "")]


def _local(iso, tz):
    """ISO UTC timestamp → 'YYYY-MM-DD HH:MM' in the export timezone."""
    if not iso:
        return ""
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return iso


def headers(page):
    return [h for h, _ in BASE_COLS + PAGE_COLS[page]]


def _style_header(ws, ncols):
    fill = PatternFill("solid", fgColor=NAVY)
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(bold=True, color=MINT, name="Calibri")
        cell.fill = fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "D2"


def _safe_sheet(name, used):
    base = "".join(ch for ch in (name or "Channel") if ch not in '[]:*?/\\')[:28] or "Channel"
    n, i = base, 2
    while n in used:
        n = f"{base[:25]}_{i}"; i += 1
    used.add(n)
    return n


def xlsx(page, docs, sort, tz, include_images=True, wordfreq=None):
    wb = Workbook()
    ov = wb.active
    ov.title = "Overview"
    ov.append([f"Adlevelify Avenger 1 — {PAGE_TITLE[page]}", "", "", f"Exported {datetime.now():%Y-%m-%d %H:%M}", f"Sorted: {sort}", f"Timezone: {tz}"])
    ov["A1"].font = Font(bold=True, size=14, color=NAVY)
    ov.append([])
    ov.append(["Channel", "Handle", "Channel ID", "Subscribers", "Videos", "With transcript", "With tags", "Country", "Joined", "Scraped at", "Sheet"])
    for c in range(1, 12):
        ov.cell(row=3, column=c).font = Font(bold=True, color=MINT)
        ov.cell(row=3, column=c).fill = PatternFill("solid", fgColor=NAVY)
    used = {"Overview"}
    if page == "thumbnails" and include_images:
        thumbs.prefetch([v["videoId"] for d in docs for v in d["videos"]], "mqdefault")
    for doc in docs:
        ch = doc["channel"]
        sheet = _safe_sheet(ch.get("title"), used)
        st = doc.get("stats") or {}
        ov.append([ch.get("title"), ch.get("handle"), ch.get("id"), ch.get("subscriberCount") or ch.get("subscriberCountText"),
                   st.get("videos"), st.get("withTranscript"), st.get("withTags"), ch.get("country"),
                   ch.get("joinedAt") or ch.get("joinedDateText"), _local(doc.get("scrapedAt"), tz), sheet])
        ws = wb.create_sheet(sheet)
        cols = BASE_COLS + PAGE_COLS[page]
        ws.append([h for h, _ in cols])
        _style_header(ws, len(cols))
        for i, (_, w) in enumerate(cols, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        vids = ts.sort_videos(doc["videos"], sort)
        img_col = len(BASE_COLS) + 1
        for i, v in enumerate(vids, 1):
            ws.append(base_row(i, v, tz) + page_row(page, v, True))
            r = ws.max_row
            ws.cell(row=r, column=4).hyperlink = v.get("url")
            for c in range(1, len(cols) + 1):
                ws.cell(row=r, column=c).alignment = Alignment(vertical="top", wrap_text=c in (3,) or cols[c - 1][1] >= 60)
            if page == "thumbnails" and include_images:
                img = thumbs.xl_image(v["videoId"])
                if img is not None:
                    ws.row_dimensions[r].height = 72
                    ws.add_image(img, f"{get_column_letter(img_col)}{r}")
                else:
                    ws.cell(row=r, column=img_col).value = "image unavailable"
            elif page in ("transcripts", "tags"):
                ws.row_dimensions[r].height = 60
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{ws.max_row}"
    for i, w in enumerate([30, 18, 26, 12, 8, 14, 10, 10, 14, 24, 20], 1):
        ov.column_dimensions[get_column_letter(i)].width = w

    if wordfreq:
        _wordfreq_sheets(wb, wordfreq, used)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _wordfreq_sheets(wb, wf, used):
    def write(ws, block):
        ws.append(["Content type", "Rank", "Word", "Count", "Videos containing", "", "Rank", "2-word phrase", "Count"])
        _style_header(ws, 9)
        ws.freeze_panes = "A2"
        for f, res in block.items():
            n = max(len(res["words"]), len(res["phrases"]))
            for i in range(n):
                w = res["words"][i] if i < len(res["words"]) else None
                p = res["phrases"][i] if i < len(res["phrases"]) else None
                ws.append([res["label"], i + 1 if w else "", w["word"] if w else "", w["count"] if w else "", w["videos"] if w else "",
                           "", i + 1 if p else "", p["phrase"] if p else "", p["count"] if p else ""])
            if not n:
                ws.append([res["label"], "", "Not available" if not res["videosAnalysed"] else "no words", "", "", "", "", "", ""])
        for i, w in enumerate([22, 6, 22, 9, 12, 2, 6, 30, 9], 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    write(wb.create_sheet(_safe_sheet("Words - All channels", used)), wf["combined"])
    for title, block in wf["perChannelTitled"]:
        write(wb.create_sheet(_safe_sheet("Words - " + (title or "channel"), used)), block)


def csv_bytes(page, doc, sort, tz):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers(page))
    for i, v in enumerate(ts.sort_videos(doc["videos"], sort), 1):
        w.writerow(base_row(i, v, tz) + page_row(page, v, False))
    return ("﻿" + buf.getvalue()).encode("utf-8")


def wordfreq_csv(wf):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Scope", "Content type", "Kind", "Rank", "Word / phrase", "Count", "Videos containing"])
    blocks = [("All channels", wf["combined"])] + [(t, b) for t, b in wf["perChannelTitled"]]
    for scope, block in blocks:
        for res in block.values():
            if not res["videosAnalysed"]:
                w.writerow([scope, res["label"], "", "", "Not available", "", ""])
                continue
            for i, x in enumerate(res["words"], 1):
                w.writerow([scope, res["label"], "word", i, x["word"], x["count"], x["videos"]])
            for i, x in enumerate(res["phrases"], 1):
                w.writerow([scope, res["label"], "2-word phrase", i, x["phrase"], x["count"], ""])
            for i, x in enumerate(res.get("wholeTags") or [], 1):
                w.writerow([scope, res["label"], "whole tag", i, x["tag"], x["count"], ""])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def csv_export(page, docs, sort, tz, wordfreq=None):
    if len(docs) == 1 and not wordfreq:
        return csv_bytes(page, docs[0], sort, tz), "csv"
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for d in docs:
            name = "".join(c if c.isalnum() or c in " -_@" else "_" for c in (d["channel"].get("title") or "channel"))
            zf.writestr(f"{name}.csv", csv_bytes(page, d, sort, tz))
        if wordfreq:
            zf.writestr("word_frequency.csv", wordfreq_csv(wordfreq))
    return z.getvalue(), "zip"


def docx_export(page, docs, sort, tz, wordfreq=None):
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)
    h = doc.add_heading(f"Adlevelify Avenger 1 — {PAGE_TITLE[page]}", 0)
    doc.add_paragraph(f"Exported {datetime.now():%Y-%m-%d %H:%M} · sorted by {sort} · times in {tz}")
    for d in docs:
        ch = d["channel"]
        doc.add_page_break()
        doc.add_heading(ch.get("title") or "Channel", 1)
        doc.add_paragraph(" · ".join(str(x) for x in [ch.get("handle"), ch.get("subscriberCountText"), f'{len(d["videos"])} videos'] if x))
        for i, v in enumerate(ts.sort_videos(d["videos"], sort), 1):
            dp = ts.date_parts(v, tz)
            doc.add_heading(f"{i}. {v.get('title') or v['videoId']}", 2)
            meta = doc.add_paragraph()
            r = meta.add_run(" · ".join(str(x) for x in [
                f"{dp['day']} {dp['date']} {dp['time'] if dp['timeKnown'] else ''}".strip(),
                ts.fmt_dur(v.get("durationSeconds")),
                f"{v['viewCount']:,} views" if v.get("viewCount") is not None else None,
                v.get("url")] if x))
            r.font.size = Pt(9)
            r.font.color.rgb = RGBColor(0x55, 0x5A, 0x70)
            if page == "transcripts":
                t = v.get("transcript") or {}
                body = t.get("script") or t.get("text")
                if body:
                    for para in body.split("\n\n"):
                        doc.add_paragraph(para)
                else:
                    doc.add_paragraph(f"[Transcript {t.get('status') or 'not fetched'}]")
            else:
                p = doc.add_paragraph(); p.add_run("Tags: ").bold = True
                p.add_run(", ".join(v["tags"]) if v.get("tags") else ("(creator added no tags)" if (v.get("fetched") or {}).get("details") else "(not fetched)"))
                if v.get("thumbnailText"):
                    p = doc.add_paragraph(); p.add_run("Thumbnail text: ").bold = True; p.add_run(v["thumbnailText"])
                p = doc.add_paragraph(); p.add_run("Description:").bold = True
                doc.add_paragraph(v.get("description") or "[no description]")
    if wordfreq:
        doc.add_page_break()
        doc.add_heading("Most frequently used words — all channels", 1)
        for res in wordfreq["combined"].values():
            doc.add_heading(res["label"], 2)
            doc.add_paragraph(", ".join(f"{x['word']} ({x['count']})" for x in res["words"][:40]) or "Not available")
            if res["phrases"]:
                p = doc.add_paragraph(); p.add_run("2-word phrases: ").bold = True
                p.add_run(", ".join(f"{x['phrase']} ({x['count']})" for x in res["phrases"][:25]))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def json_export(page, docs, sort):
    out = []
    for d in docs:
        d = dict(d)
        d["videos"] = ts.sort_videos(d["videos"], sort)
        out.append(d)
    return json.dumps(out[0] if len(out) == 1 else out, ensure_ascii=False, indent=2).encode("utf-8")
