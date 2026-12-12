"""Upload Schedule Analyzer (Phase 4).

Reverse-engineers WHEN competitors publish and WHICH publish days/times went with better performance — per channel
and across channels — and turns it into a publishing plan for your video.

Why it's more reliable than "rank by views, look at the top videos' publish times":
  • Fair performance measure: every video is compared with the SAME channel's typical video of similar age
    (rolling median of its 15 nearest uploads). Raw views favour old videos; views/day favours new ones; both mix
    up channel growth with timing. The relative score removes all three, and lets channels of any size be pooled.
  • Videos younger than 7 days are left out (their views are still climbing).
  • Every day/hour result shows its sample size and a 90 % bootstrap interval, is shrunk toward "typical" when the
    sample is small, and is called "clear" only when the interval excludes "typical".
  • "When they post" (habit) is kept apart from "what performed" (lift). If a channel nearly always posts at the
    same hour, its data cannot say whether other hours are better — the tool says so instead of guessing.
  • Cadence (uploads/week, gaps) and whether longer/shorter gaps went with better results.
  • Competition: slots where reference channels crowd their uploads vs open slots that still performed well.
Honest limit: a video's real peak-viewing hour lives only in the owner's YouTube Analytics; public data can't show it."""
from __future__ import annotations

import math
import random
import re
import statistics as st
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except Exception:                       # pragma: no cover
    ZoneInfo = None

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
FULL = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}
BLOCKS = [(0, 3), (3, 6), (6, 9), (9, 12), (12, 15), (15, 18), (18, 21), (21, 24)]
MIN_AGE = 7
SHRINK = 6            # pseudo-videos of "typical" (lift 1.0) added to every group: small groups can't look extreme
HONEST = ("Inferred from public publish times and view counts — not a guarantee of views. A video's true peak-viewing hour exists only "
          "in the channel owner's YouTube Analytics; the public API doesn't expose it for any channel.")


def tz(name):
    if not name or ZoneInfo is None:
        return timezone(timedelta(hours=5)) if (name or "Asia/Karachi") == "Asia/Karachi" else timezone.utc
    try:
        return ZoneInfo(name)
    except Exception:
        return timezone.utc


def parse(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def clock(h, m=0):
    return f"{(h % 12) or 12}:{m:02d} {'AM' if h % 24 < 12 else 'PM'}"


def block_label(b):
    a, z = BLOCKS[b]
    return f"{clock(a)} – {clock(z % 24)}"


def _pub(slots):
    return {k: v for k, v in slots.items() if not k.startswith("_")}


def window_label(s):
    return f"{clock(s % 24)} – {clock((s + 3) % 24)}"


def in_window(h, w):
    """w: a block/window dict — hour h falls in its 3 hours (wraps past midnight)."""
    s = w["start"] if w.get("start") is not None else BLOCKS[w["block"]][0]
    return (h - s) % 24 < 3


# ---------------------------------------------------------------- per-video performance
def prepare(ch, content="long", recency_days=None):
    """ch: {channel, videos, fetchedAt}. Returns analysable videos with age, views/day and channel-relative score."""
    fetched = parse(ch.get("fetchedAt")) or datetime.now(timezone.utc)
    vids = []
    for v in ch.get("videos") or []:
        d = parse(v.get("publishedAt"))
        if not d or v.get("viewCount") is None or v.get("isLive"):
            continue
        dur = v.get("durationSeconds")
        short = bool(v.get("isShort")) or (dur is not None and dur <= 60)
        if content == "long" and short or content == "short" and not short:
            continue
        age = (fetched - d).total_seconds() / 86400
        vids.append({"videoId": v.get("videoId"), "title": v.get("title") or "", "publishedAt": d, "views": int(v["viewCount"]),
                     "likes": v.get("likeCount"), "comments": v.get("commentCount"), "duration": dur, "short": short, "age": age,
                     "vpd": v["viewCount"] / max(age, 0.5)})
    vids.sort(key=lambda x: x["publishedAt"])
    young = [x for x in vids if x["age"] < MIN_AGE]
    ok = [x for x in vids if x["age"] >= MIN_AGE]
    if recency_days:
        ok = [x for x in ok if x["age"] <= recency_days + MIN_AGE]
    # channel-relative score: views ÷ median views of the 15 nearest uploads by date (similar age, same channel era)
    for i, x in enumerate(ok):
        lo, hi = max(0, i - 7), min(len(ok), i + 8)
        ref = [y["views"] for j, y in enumerate(ok[lo:hi], start=lo) if j != i]
        med = st.median(ref) if len(ref) >= 4 else None
        x["rel"] = (x["views"] / med) if med else None
    for k, x in enumerate(vids):
        x["prevGap"] = (x["publishedAt"] - vids[k - 1]["publishedAt"]).total_seconds() / 86400 if k else None
    return ok, young


def stamp(x, zone):
    d = x["publishedAt"].astimezone(zone)
    return DAYS[d.weekday()], d.hour, d.minute, d


# ---------------------------------------------------------------- statistics
def _boot(vals, n=600, seed=7):
    """Median of log-relative score with a 90 % bootstrap interval (seeded: same data → same answer)."""
    r = random.Random(seed + len(vals))
    meds = sorted(st.median(r.choice(vals) for _ in vals) for _ in range(n))
    return meds[int(0.05 * n)], meds[int(0.95 * n)]


def group_stats(xs):
    vals = [math.log(x["rel"]) for x in xs if x.get("rel")]
    n = len(vals)
    if not n:
        return {"n": 0, "lift": None, "lo": None, "hi": None, "verdict": "no data"}
    med = st.median(vals)
    shrunk = med * n / (n + SHRINK)                      # pull toward "typical" (log 0) when n is small
    lo, hi = _boot(vals) if n >= 3 else (min(vals), max(vals))
    lift, lo_, hi_ = math.exp(shrunk), math.exp(lo), math.exp(hi)
    if n >= 8 and (lo_ > 1.0 or hi_ < 1.0):
        verdict = "clear"
    elif n >= 4:
        verdict = "suggestive"
    else:
        verdict = "too little data"
    return {"n": n, "lift": round(lift, 2), "rawLift": round(math.exp(med), 2), "lo": round(lo_, 2), "hi": round(hi_, 2), "verdict": verdict}


def analyse_slots(vids, zone):
    by_day = {d: [] for d in DAYS}
    by_hour = {h: [] for h in range(24)}
    by_block = {b: [] for b in range(8)}
    grid = {(d, b): [] for d in DAYS for b in range(8)}
    for x in vids:
        d, h, m, _ = stamp(x, zone)
        b = h // 3
        by_day[d].append(x); by_hour[h].append(x); by_block[b].append(x); grid[(d, b)].append(x)
    n = max(1, len(vids))
    # sliding 3-hour windows (every start hour) — the verdict uses these, so it doesn't depend on where fixed blocks happen to split
    windows = [{"start": s, "label": window_label(s), **group_stats([x for h in range(s, s + 3) for x in by_hour[h % 24]])} for s in range(24)]
    day_windows = {(d, s): group_stats([x for x in by_day[d] if (stamp(x, zone)[1] - s) % 24 < 3]) for d in DAYS for s in range(24)}
    days = [{"day": d, "posts": len(v), "share": round(len(v) / n, 3), **group_stats(v)} for d, v in by_day.items()]
    hours = [{"hour": h, "posts": len(v), "share": round(len(v) / n, 3), **group_stats(v)} for h, v in by_hour.items()]
    blocks = [{"block": b, "label": block_label(b), "posts": len(v), "share": round(len(v) / n, 3), **group_stats(v)} for b, v in by_block.items()]
    heat = [{"day": d, "block": b, "posts": len(v), **({k: s[k] for k in ("lift", "n", "verdict")} if (s := group_stats(v))["n"] else {"lift": None, "n": 0, "verdict": "no data"})}
            for (d, b), v in grid.items()]
    # habit concentration — if one hour block holds ≥ 80 % of uploads, hours can't be compared
    top_block = max(blocks, key=lambda r: r["posts"])
    top_day = max(days, key=lambda r: r["posts"])
    variation = {"hours": top_block["share"] < 0.8, "days": top_day["share"] < 0.6,
                 "habitBlock": top_block["label"], "habitBlockShare": top_block["share"], "habitDay": top_day["day"], "habitDayShare": top_day["share"]}
    return {"days": days, "hours": hours, "blocks": blocks, "heat": heat, "variation": variation, "windows": windows,
            "_dayWindows": day_windows}


def cadence(all_vids):
    """Uploads per week, gaps, and whether gap length went with performance."""
    v = sorted([x for x in all_vids if x.get("publishedAt")], key=lambda x: x["publishedAt"])
    if len(v) < 3:
        return None
    gaps = [(b["publishedAt"] - a["publishedAt"]).total_seconds() / 86400 for a, b in zip(v, v[1:])]
    last = v[-1]["publishedAt"]
    recent = [x for x in v if (last - x["publishedAt"]).days <= 90]
    span_w = max(1.0, (v[-1]["publishedAt"] - v[0]["publishedAt"]).days / 7)
    cv = (st.pstdev(gaps) / st.mean(gaps)) if st.mean(gaps) > 0 else None
    buckets = [("same day / next day (<2 days)", 0, 2), ("2–4 days", 2, 4), ("4–8 days", 4, 8), ("8+ days", 8, 1e9)]
    eff = []
    for label, a, b in buckets:
        g = [x for x in v if x.get("prevGap") is not None and a <= x["prevGap"] < b and x.get("rel")]
        eff.append({"gap": label, **group_stats(g)})
    return {"perWeekAll": round(len(v) / span_w, 2), "perWeek90d": round(len(recent) / (90 / 7), 2), "medianGapDays": round(st.median(gaps), 1),
            "consistency": None if cv is None else ("very regular" if cv < 0.35 else "fairly regular" if cv < 0.8 else "irregular"),
            "gapEffect": eff, "lastUpload": last.isoformat()}


# ---------------------------------------------------------------- verdict
def best_slot(slots, combined=True):
    """Best day, best 3-hour window (sliding, so the answer doesn't change with the display timezone) and best exact hour —
    ranked by the shrunk lift, preferring results backed by enough uploads."""
    rank = lambda r: (r["lift"] or 0) - (0.15 if r["verdict"] == "too little data" else 0)
    days = sorted([d for d in slots["days"] if d["n"]], key=rank, reverse=True)
    wins = sorted([w for w in slots.get("windows") or [] if w["n"]], key=lambda w: (rank(w), w["n"]), reverse=True)
    if not days or not wins:
        return None
    bd = days[0]
    bw = wins[0]
    dw = slots.get("_dayWindows") or {}
    cells = sorted([(s, c) for (d, s), c in dw.items() if d == bd["day"] and c["n"] >= 2], key=lambda sc: ((sc[1]["lift"] or 0) * min(1, sc[1]["n"] / 4), sc[1]["n"]), reverse=True)
    if cells:
        top_s, top_c = cells[0]
        cur = dw.get((bd["day"], bw["start"])) or {}
        if (top_c["lift"] or 0) * min(1, top_c["n"] / 4) > (cur.get("lift") or 0) * min(1, (cur.get("n") or 0) / 4):
            bw = next(w for w in slots["windows"] if w["start"] == top_s)
    hours = [h for h in slots["hours"] if in_window(h["hour"], bw) and h["n"]]
    bh = max(hours, key=lambda h: ((h["lift"] or 0), h["n"])) if hours else {"hour": bw["start"], "n": 0, "lift": None}
    runner = days[1] if len(days) > 1 else None
    worst = days[-1] if len(days) > 2 and (days[-1]["lift"] or 1) < 1 else None
    return {"day": bd, "block": {**bw, "block": None}, "hour": bh, "runner": runner, "worst": worst}


def confidence(best, slots, n_videos, n_channels):
    why = []
    score = 0
    if best["day"]["verdict"] == "clear":
        score += 2; why.append(f"{FULL[best['day']['day']]} is clearly above typical (90 % interval {best['day']['lo']}×–{best['day']['hi']}×, {best['day']['n']} videos)")
    elif best["day"]["verdict"] == "suggestive":
        score += 1; why.append(f"{FULL[best['day']['day']]} leans above typical but the interval still includes “typical” ({best['day']['n']} videos)")
    else:
        why.append(f"only {best['day']['n']} videos on {FULL[best['day']['day']]} — too few to be sure")
    if best["block"]["verdict"] == "clear":
        score += 2; why.append(f"the {best['block']['label']} window is clearly above typical ({best['block']['n']} videos)")
    elif best["block"]["verdict"] == "suggestive":
        score += 1
    if not slots["variation"]["hours"]:
        score -= 1; why.append(f"{round(slots['variation']['habitBlockShare'] * 100)}% of uploads are in one time window, so other hours can't be compared")
    if n_videos >= 150:
        score += 1
    if n_channels >= 2:
        why.append(f"pooled from {n_channels} channels on a fair, channel-relative scale")
    level = "High" if score >= 4 else "Medium" if score >= 2 else "Low"
    return level, why


def weekly_plan(slots, per_week, zone_name):
    """Spread N uploads over the best days (never two days in a row when it can be avoided)."""
    per_week = max(1, min(7, int(per_week or 1)))
    days = sorted([d for d in slots["days"] if d["n"]], key=lambda d: (d["lift"] or 0), reverse=True)
    chosen = []
    for d in days:
        i = DAYS.index(d["day"])
        if all(min((i - DAYS.index(c["day"])) % 7, (DAYS.index(c["day"]) - i) % 7) >= (2 if per_week <= 3 else 1) for c in chosen):
            chosen.append(d)
        if len(chosen) >= per_week:
            break
    for d in days:
        if len(chosen) >= per_week:
            break
        if d not in chosen:
            chosen.append(d)
    return sorted(chosen, key=lambda d: DAYS.index(d["day"]))


def next_slots(day, hour, minute, zone, n=3, now=None):
    now = (now or datetime.now(timezone.utc)).astimezone(zone)
    out = []
    target = DAYS.index(day)
    d = now
    while len(out) < n:
        cand = d.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if cand.weekday() == target and cand > now + timedelta(hours=2):
            out.append(cand)
        d += timedelta(days=1)
    return out


def tiers(vids, by="rel"):
    key = {"views": lambda x: x["views"], "vpd": lambda x: x["vpd"], "rel": lambda x: x.get("rel") or 0}[by]
    s = sorted(vids, key=key, reverse=True)
    n = len(s)
    if n <= 30:
        t = math.ceil(n / 3)
        parts = [("top", s[:t], 1), ("mid", s[t:n - t], t + 1), ("low", s[n - t:], n - t + 1)]
    else:
        m = n // 2 - 5
        parts = [("top", s[:10], 1), ("mid", s[m:m + 10], m + 1), ("low", s[n - 10:], n - 9)]
    return [{"tier": k, "from": f, "videos": lst} for k, lst, f in parts]


def _vrow(x, zone_list):
    row = {"videoId": x["videoId"], "title": x["title"], "views": x["views"], "vpd": round(x["vpd"], 1), "rel": round(x["rel"], 2) if x.get("rel") else None,
           "likes": x["likes"], "duration": x["duration"], "short": x["short"], "age": round(x["age"], 1), "publishedUtc": x["publishedAt"].isoformat()}
    for label, z in zone_list:
        d = x["publishedAt"].astimezone(z)
        row[label] = {"day": FULL[DAYS[d.weekday()]], "date": d.strftime("%d %b %Y"), "time": d.strftime("%H:%M")}
    return row


def crowding(channels_vids, zone, months=6):
    """How many reference-channel uploads land in each day × 3-hour slot (last N months): crowded vs open slots."""
    now = datetime.now(timezone.utc)
    grid = {(d, b): 0 for d in DAYS for b in range(8)}
    total = 0
    for vids in channels_vids:
        for x in vids:
            if (now - x["publishedAt"]).days <= months * 30.5:
                d, h, _, _ = stamp(x, zone)
                grid[(d, h // 3)] += 1
                total += 1
    return grid, total


# ---------------------------------------------------------------- the whole analysis
def analyse(datasets, opts):
    """datasets: [{channel:{id,title,handle,avatar,subs,videoCount}, videos:[...], fetchedAt, source}].
    opts: content, display tz, audience tz, audience peak hours, uploads/week capacity, recency days, rank by."""
    zone_name = opts.get("tz") or "Asia/Karachi"
    zone = tz(zone_name)
    aud_name = opts.get("audienceTz") or ""
    zones = [("utc", timezone.utc), ("local", zone)] + ([("audience", tz(aud_name))] if aud_name and aud_name != zone_name else [])
    content = opts.get("content") or "long"
    rank_by = opts.get("rankBy") or "rel"
    per_ch, pooled, notes = [], [], []
    all_for_crowd = []
    for ds in datasets:
        vids, young = prepare(ds, content, opts.get("recencyDays"))
        allv, _ = prepare(ds, content, None)
        ch = ds["channel"]
        if len(vids) < 10:
            notes.append(f"{ch.get('title')}: only {len(vids)} usable videos (older than {MIN_AGE} days, matching the content filter) — left out of the verdict.")
            per_ch.append({"channel": ch, "usable": len(vids), "skipped": True, "young": len(young)})
            continue
        slots = analyse_slots([x for x in vids if x.get("rel")], zone)
        best = best_slot(slots)
        conf, why = confidence(best, slots, len(vids), 1) if best else ("Low", ["not enough data"])
        cad = cadence(allv)
        pooled += [x for x in vids if x.get("rel")]
        all_for_crowd.append(vids)
        per_ch.append({
            "channel": ch, "source": ds.get("source"), "fetchedAt": ds.get("fetchedAt"), "usable": len(vids), "young": len(young),
            "medianViews": int(st.median([x["views"] for x in vids])), "slots": _pub(slots), "cadence": cad,
            "best": _best_out(best, zone, zones) if best else None, "confidence": conf, "why": why,
            "tiers": [{"tier": t["tier"], "from": t["from"], "videos": [_vrow(x, zones) for x in t["videos"]]} for t in tiers(vids, rank_by)],
        })
    usable = [c for c in per_ch if not c.get("skipped")]
    if not usable:
        return {"error": "Not enough data: every channel had fewer than 10 usable videos.", "notes": notes, "channels": per_ch}
    slots = analyse_slots(pooled, zone)
    best = best_slot(slots)
    conf, why = confidence(best, slots, len(pooled), len(usable))
    grid, total = crowding(all_for_crowd, zone)
    heat = []
    for c in slots["heat"]:
        crowd = grid[(c["day"], c["block"])]
        heat.append({**c, "crowd": crowd, "crowdShare": round(crowd / total, 3) if total else 0})
    avg_crowd = total / 56 if total else 0
    open_slots = sorted([c for c in heat if c["n"] >= 3 and (c["lift"] or 0) >= 1.1 and c["crowd"] <= avg_crowd],
                        key=lambda c: -(c["lift"] or 0))[:4]
    crowded = sorted([c for c in heat if c["crowd"] >= 2 * max(avg_crowd, 0.5)], key=lambda c: -c["crowd"])[:4]
    plan_n = int(opts.get("perWeek") or 0) or max(1, round(st.median([c["cadence"]["perWeek90d"] or c["cadence"]["perWeekAll"] for c in usable if c.get("cadence")]) or 1))
    plan = weekly_plan(slots, plan_n, zone_name)
    hour = best["hour"]["hour"]
    nexts = next_slots(best["day"]["day"], hour, _zmin(zone), zone)
    audience = None
    peaks = [int(h) for h in (opts.get("audiencePeaks") or []) if str(h).strip().lstrip("-").isdigit()]
    if peaks:
        az = tz(aud_name or zone_name)
        # convert the audience's peak hours (as shown in their Studio, in its timezone) to the display timezone
        ref = datetime.now(timezone.utc).astimezone(az).replace(minute=0, second=0, microsecond=0)
        local_peaks = sorted({(ref.replace(hour=h % 24)).astimezone(zone).hour for h in peaks})
        early = sorted({(h - 2) % 24 for h in local_peaks})
        overlap = [h for h in early if in_window(h, best["block"])]
        audience = {"peaksLocal": local_peaks, "publishBefore": early, "overlapsBest": bool(overlap),
                    "note": ("Your own audience (YouTube Studio → Analytics → Audience → “When your viewers are on YouTube”) is the strongest evidence for YOUR channel. "
                             "Publishing about 1–2 hours before your viewers' peak is a common practice, not a YouTube rule — it gives the video time to process and collect first views.")}
    days_full = [FULL[d["day"]] for d in plan]
    verdict = {
        "day": best["day"]["day"], "dayFull": FULL[best["day"]["day"]], "hour": hour, "block": best["block"]["label"],
        "times": {lbl: _conv(best["day"]["day"], hour, zone, z) for lbl, z in zones},
        "dayLift": best["day"]["lift"], "dayN": best["day"]["n"], "dayCi": [best["day"]["lo"], best["day"]["hi"]],
        "blockLift": best["block"]["lift"], "blockN": best["block"]["n"], "hourLift": best["hour"].get("lift"), "hourN": best["hour"].get("n"),
        "runner": {"day": FULL[best["runner"]["day"]], "lift": best["runner"]["lift"], "n": best["runner"]["n"]} if best["runner"] else None,
        "avoid": {"day": FULL[best["worst"]["day"]], "lift": best["worst"]["lift"], "n": best["worst"]["n"]} if best["worst"] else None,
        "confidence": conf, "why": why, "plan": {"perWeek": plan_n, "days": days_full, "time": clock(hour, _zmin(zone))},
        "next": [d.strftime("%a %d %b %Y, ") + clock(d.hour, d.minute) for d in nexts], "nextIso": [d.isoformat() for d in nexts],
        "openSlots": [{"day": FULL[c["day"]], "window": block_label(c["block"]), "lift": c["lift"], "n": c["n"], "crowd": c["crowd"]} for c in open_slots],
        "crowded": [{"day": FULL[c["day"]], "window": block_label(c["block"]), "crowd": c["crowd"], "lift": c["lift"]} for c in crowded],
        "audience": audience, "honest": HONEST,
    }
    if not slots["variation"]["hours"]:
        notes.append("Most uploads in the pool fall in one time window — the hour recommendation rests on few comparisons.")
    return {"zone": zone_name, "audienceTz": aud_name or None, "content": content, "rankBy": rank_by, "verdict": verdict, "slots": {**_pub(slots), "heat": heat},
            "pooledVideos": len(pooled), "channels": per_ch, "notes": notes, "method": METHOD, "crowdTotal": total}


METHOD = [
    "Performance = a video's views ÷ the median views of the same channel's 15 nearest uploads (similar age, same era of the channel). 1.0× = typical for that channel.",
    f"Videos younger than {MIN_AGE} days are left out; their views are still climbing. Live streams are left out.",
    "Each day / time window: median of the scores, pulled toward 1.0× when there are few videos, with a 90 % bootstrap interval.",
    "“Clear” = 8+ videos and the interval doesn't include 1.0×. “Suggestive” = 4+ videos. Fewer = too little data.",
    "Channels are pooled on this relative scale, so a big channel can't drown out a small one.",
    "Times are converted from the API's UTC publish time to your chosen timezone.",
]


def _zmin(zone):
    """Minutes past the hour of a half-/quarter-hour timezone (India +5:30 → 30), so :00 UTC uploads show as :30 there."""
    return int(datetime.now(timezone.utc).astimezone(zone).utcoffset().total_seconds() // 60) % 60


def _conv(day, hour, src, dst, minute=None):
    minute = _zmin(src) if minute is None else minute
    ref = datetime(2026, 1, 5, tzinfo=timezone.utc)          # a Monday
    base = ref.astimezone(src).replace(hour=0, minute=0, second=0, microsecond=0)
    d = base + timedelta(days=(DAYS.index(day) - base.weekday()) % 7, hours=hour, minutes=minute)
    t = d.astimezone(dst)
    return {"day": FULL[DAYS[t.weekday()]], "time": clock(t.hour, t.minute)}


def _best_out(best, zone, zones):
    return {"day": FULL[best["day"]["day"]], "dayLift": best["day"]["lift"], "dayN": best["day"]["n"], "block": best["block"]["label"],
            "hour": best["hour"]["hour"], "times": {lbl: _conv(best["day"]["day"], best["hour"]["hour"], zone, z) for lbl, z in zones},
            "runner": FULL[best["runner"]["day"]] if best["runner"] else None, "avoid": FULL[best["worst"]["day"]] if best["worst"] else None}


# ---------------------------------------------------------------- data: library packs or the API
def from_pack(doc, key):
    ch = doc.get("channel") or {}
    return {"channel": {"id": ch.get("id"), "title": ch.get("title") or key, "handle": ch.get("handle"), "avatar": ch.get("avatar"),
                        "subs": ch.get("subscriberCount"), "videoCount": ch.get("videoCount"), "key": key},
            "videos": doc.get("videos") or [], "fetchedAt": doc.get("statsUpdatedAt") or doc.get("scrapedAt"), "source": "library"}


def fetch_api(api, url, max_n=500, include_shorts=False, progress=lambda s: None):
    """Light API read (like the standalone tool): channel + uploads + stats. ~1 unit per 50 videos + 2."""
    from youtube_api import iso_dur, playlist_ids, resolve_channel_id
    cid = resolve_channel_id(api, url)
    c = api.get("channels", part="snippet,statistics,contentDetails", id=cid)["items"][0]
    sn, s = c["snippet"], c["statistics"]
    ch = {"id": cid, "title": sn["title"], "handle": sn.get("customUrl"), "avatar": (sn.get("thumbnails", {}).get("medium") or {}).get("url"),
          "subs": None if s.get("hiddenSubscriberCount") else int(s.get("subscriberCount", 0) or 0), "videoCount": int(s.get("videoCount", 0) or 0), "key": None}
    tabs = [("UULF", False)] + ([("UUSH", True)] if include_shorts else [])
    ids, short = [], {}
    for pre, is_s in tabs:
        progress(f"{ch['title']}: listing uploads")
        try:
            lst = playlist_ids(api, pre + cid[2:], max_n)
        except Exception:
            lst = playlist_ids(api, "UU" + cid[2:], max_n) if not is_s else []
        for i in lst:
            if i not in short:
                short[i] = is_s
                ids.append(i)
    videos = []
    for i in range(0, len(ids), 50):
        progress(f"{ch['title']}: video stats {i}/{len(ids)}")
        j = api.get("videos", part="snippet,statistics,contentDetails,liveStreamingDetails", id=",".join(ids[i:i + 50]), maxResults=50)
        for a in j.get("items", []):
            stt = a.get("statistics", {})
            videos.append({"videoId": a["id"], "title": a["snippet"]["title"], "publishedAt": a["snippet"]["publishedAt"],
                           "viewCount": int(stt["viewCount"]) if "viewCount" in stt else None, "likeCount": int(stt["likeCount"]) if "likeCount" in stt else None,
                           "commentCount": int(stt["commentCount"]) if "commentCount" in stt else None,
                           "durationSeconds": iso_dur(a["contentDetails"].get("duration")), "isShort": short.get(a["id"], False),
                           "isLive": bool(a.get("liveStreamingDetails"))})
    return {"channel": ch, "videos": videos, "fetchedAt": datetime.now(timezone.utc).isoformat(), "source": "api", "units": api.units}
