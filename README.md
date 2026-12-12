# Adlevelify Avenger 1 — LITE

**A local, competitor-grounded workflow for faceless YouTube channels: research your niche, QC a video before upload, and build its full SEO + schedule package — all on your own PC, using your own AI by copy-paste.**

> **Repo description (one line):**
> Local YouTube content-distribution funnel — scrape competitors, benchmark your title/script/thumbnail against them, pre-upload QC, SEO & schedule. Bring-your-own-AI (copy-paste), honest editorial scoring, 100% local.

---

## What it is

Adlevelify Avenger 1 is a self-hosted toolkit that takes a video from **idea → research → quality control → SEO → upload schedule → final checklist**, with every judgment grounded in **real data scraped from the competitor channels you choose** — not generic internet advice.

It runs as a small **local web app** (FastAPI on `localhost`) plus a **Chrome extension** that does the scraping. The **LITE** edition keeps your computer light: no Whisper, no OCR, no local AI models, no GPU. The heavy reading is done by **your own AI** (ChatGPT, Claude, or Gemini) through **copy-paste prompts** — so there are no API keys and no per-call costs required to use it.

---

## What makes it different

Most "YouTube AI tools" give you generic tips or invented numbers. This one is built on four principles:

1. **Grounded in YOUR niche, not clichés.** Every analysis compares your work against the **actual** titles, scripts, thumbnails, tags, descriptions and upload times of the competitor channels you scraped. It reverse-engineers what works *in your specific niche*.
2. **Bring your own AI — copy-paste, no cost.** The tool prepares a precise prompt and the exact data; you paste it into whatever AI you already pay for, then paste the answer back. It re-scores and checks that answer against its own rules. Runs on low-spec PCs.
3. **Honest by design.** Editorial scores out of 10 **with reasons** — and deliberately **no CTR / views / virality predictions**, **no fabricated search volumes**, **no forced "winner"**, and no advice that would break YouTube policy. Attention-grabbing is encouraged; deceptive claims are not.
4. **Everything is local and private.** Your files, scraped packs and reports stay on your machine. Nothing leaves your PC except what *you* choose to paste into your own AI.

---

## The full workflow

### Phase 1 — Competitor scraping (the data foundation)
Point the Chrome extension at any set of channel URLs and it collects, per channel, kept separate:
- **Channel JSON Scraper** — full channel packs with progress + management.
- **Title & Transcript Scraper** — every video's title, script and transcript, with a publish-date breakdown.
- **Thumbnail Scraper** — every thumbnail as a sortable sheet or visual grid, with bulk image download.
- **Backend Tags & Description Scraper** — hidden tags, descriptions, hashtags, and the most-used words across titles, thumbnail text, tags, descriptions and transcripts.

### Content Comparison — benchmark your draft against the niche
- **Title Analysis** — your title(s) vs competitor titles: length, structure, trending patterns, curiosity, emotion, originality, content alignment. Score /10, five optimized alternatives, a recommended best title, and a policy re-check.
- **Script Analysis** — your script vs competitor scripts: hook, structure, beats, conflict, pacing, writing, retention risks, originality. Per-criterion /10, section rewrites, a prioritised action plan, a verdict, and a policy re-check.
- **Thumbnail Analysis** — 1–10 options vs competitor thumbnails: composition, curiosity, emotion, colour, typography, mobile readability, alignment, originality. Scores /10, ranking, best pick with fixes, text ideas, policy re-check.

### Phase 2 — Pre-upload quality control
- **Video Analyzer** — check the finished video before upload: repeated images, image timing, glitches, audio/voiceover, **script vs narration word-by-word**, on-screen text, stock/reused footage, hook & pacing against your niche, and a policy review with official sources.
- **Thumbnail Analyzer** — rank 1–10 options for the finished video: clarity, colour, text & phone readability, alignment with the title and the actual video, what top performers in your niche do, text ideas, policy review.
- **Description Analyzer** — grammar/spelling, opening lines, keywords, claims checked against the narration, competitor patterns, **verified chapter timestamps**, truthful disclosures, policy review, and a revised description ready to paste.

### Phase 3 — SEO
- **SEO Analyzer** — reverse-engineers your reference channels (individually and together) and builds the full SEO package: keywords grouped by intent **with evidence**, ranked titles, description, verified chapters, tags, hashtags, thumbnail text, file names, consistency checks and an upload checklist. No invented search volumes.

### Phase 4 — Scheduling
- **Upload Schedule** — reverse-engineers when your reference channels upload and which days/times tracked with better performance — judged **fairly against each channel's own typical video**. Per-channel and combined cadence, crowded vs open slots, your own audience hours, and one clear verdict in local + UTC time.

### Final
- **Final Output** — everything in one place: readiness status with reasons, the upload package, one merged issue list, a consolidated policy review, preview, history, and exports to **PDF, XLSX, CSV, JSON, TXT, SRT/VTT, ZIP**.

---

## How the copy-paste AI bridge works

For any analysis page in LITE:
1. Fill in your inputs (title / script / thumbnails / etc.).
2. Click **Analyse** → **Copy prompt** (and download any images it asks you to attach).
3. Open your AI (ChatGPT / Claude / Gemini), paste the prompt, attach anything requested.
4. Copy the AI's full answer back into the tool → **Build the report**.

The tool then re-scores and validates that answer with its own rules, so the output is consistent regardless of which AI you used.

---

## Install & run

**Requirements:** Python 3.9+ and Google Chrome. (FFmpeg optional — only used to read a video's length; your AI can supply it otherwise.)

**Windows:** double-click `start-lite-windows.bat`
**Mac / Linux:** `./start-lite-mac-linux.sh`

First run creates a small local Python environment automatically (no OCR/speech/AI packages). Then open **http://localhost:8765**.

**Load the scraper extension:** Chrome → `chrome://extensions` → enable **Developer mode** → **Load unpacked** → select the `extension/` folder.

---

## Project layout

```
dashboard/     local web UI (plain JS, no build step) + fonts/logo
extension/     Chrome scraper extension (Phase 1)
server/        FastAPI backend, per-feature analyzers, exports
start-lite-*   launchers (Windows / Mac-Linux)
```

Runtime data (scraped packs, projects, caches) is written to a local `data/` folder that is **git-ignored** and never leaves your machine.

---

## Privacy & honesty

- **Local-first:** the app binds to `localhost`; your data stays on your PC.
- **No telemetry.** The only outbound data is what you personally paste into your own AI.
- **No fabrication:** the reports avoid CTR/virality predictions, invented search volumes, and forced winners — scores are editorial guidance, with reasons, for *you* to decide.

---

## Status

LITE edition, v4.5.7 — Phases 1–4 + Content Comparison + Final Output complete.

> Note: this is open Python running on the user's PC. For distribution lock-down (access codes / compiled build), a separate license-server setup exists; it is **off by default** (`server/license_config.json` has an empty `serverUrl`).
