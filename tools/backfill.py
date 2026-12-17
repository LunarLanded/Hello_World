#!/usr/bin/env python3
"""Build the historical series the launch reading needs.

    python tools/backfill.py --from 2015-01

Writes one JSON series per metric to data/history/series/. A first reading with
no history is an opinion; a first reading with a decade behind it is an
instrument (plan §11).

Not every source backfills. Some carry their whole history in the file they
serve, so the backfill is free; UCDP's monthly handler reads a one-month file,
so its history comes from UCDP's separate full release instead; the rest return
a point-in-time value and would need per-month API paging, which is Phase 2b.
This script is explicit about which is which rather than quietly emitting a
one-point "series".

    python tools/backfill.py --only ucdp_ged     # rebuild one series
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ingest import (HANDLERS, UCDP_DOWNLOADS, UCDP_GED_COLUMNS,  # noqa: E402
                    UCDP_GED_LINK, Fetched, Observation, SourceError,
                    aei_releases, aiid_election_rule, assert_not_html, _congress_of,
                    don_priority_rule, fetch, flunet_years, gta_count,
                    GTA_EVALUATION_IDS, gta_records_left, gta_window, GTABudgetSpent,
                    impeachment_resolutions, secret, spar_years, ucdp_ged_by_month,
                    vdem_years, warhead_years, wto_imports_by_month,
                    wto_imports_full_months, _wto_rows)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "history" / "series"

# Sources whose single response contains the full history.
BACKFILLABLE = ["gistemp", "owid_co2", "epoch_models", "unsc_vetoes", "unsc_votes",
                "ucdp_prio", "gpr", "owid_h5n1", "epoch_benchmarks", "tpu",
                "wto_imports", "wto_tariffs", "indeed_postings", "aiid", "who_gho", "who_spar", "vdem", "fas_warheads",
                "cisa_kev", "cve_list"]
# Sources whose history lives in a different file from the one ingest reads.
SEPARATE_HISTORY = ["ucdp_ged", "who_flunet", "anthropic_aei", "gta",
                    "congress_impeach"]

# Epoch catalogues models RETROSPECTIVELY — a training run enters the dataset
# when someone publishes a compute estimate for it, months after release. So the
# most recent months are systematically under-filled: 65 models carried a compute
# figure for 2023, 40 for 2025, and 1-5 per month across the last year.
#
# Left uncorrected this manufactures a collapse. The trailing-2-year count of
# organisations training near the frontier fell 13 -> 3 across 2022-2026 in the
# first backfill run, which reads as dramatic concentration and is mostly an
# artifact of the newest models not being catalogued yet.
#
# Points inside the lag window are still emitted — suppressing them would hide
# the gap — but flagged provisional so nothing downstream scores them.
EPOCH_REPORTING_LAG_MONTHS = 9

# KEV opened on 2021-11-03 by loading a backlog of flaws exploited over the
# years before; listings in its first months are history, not news. Declared
# from the catalogue's launch, not measured.
KEV_BACKLOG_END = "2022-07"
# A CVE record's credits can be added after publication. Declared, not yet
# measured: compare two extracts a few months apart to measure it.
CVE_CREDIT_LAG_MONTHS = 3


def monthly_12m_mean(obs: list[Observation], start: str) -> dict[str, float]:
    """12-month trailing mean, which is what the climate dial actually reads —
    a single month's anomaly is weather."""
    by_month = {o.as_of: float(o.value) for o in obs if len(o.as_of) == 7}
    keys = sorted(by_month)
    out = {}
    for i, m in enumerate(keys):
        if m < start or i < 11:
            continue
        window = [by_month[k] for k in keys[i - 11:i + 1]]
        out[m] = round(sum(window) / len(window), 4)
    return out


def annual(obs: list[Observation], start: str) -> dict[str, float]:
    return {o.as_of: float(o.value) for o in obs
            if len(o.as_of) == 4 and o.as_of >= start[:4]}


def _shift_month(month: str, delta: int) -> str:
    y, m = int(month[:4]), int(month[5:7])
    total = y * 12 + (m - 1) + delta
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _months(start: str, end: str) -> list[str]:
    out, cur = [], start
    while cur <= end:
        out.append(cur)
        cur = _shift_month(cur, 1)
    return out


def trailing_12mo_veto_count(obs: list[Observation], start: str) -> dict[str, int]:
    """Trailing 12-month UN Security Council veto count, ending each month — the
    same windowing convention as the climate dial's 12-month trailing mean.

    Vetoes are dated events, not monthly readings, so unlike monthly_12m_mean
    this builds a synthetic monthly index: every month from `start` to the
    latest vetoed draft gets a value, including months with zero vetoes, by
    summing the raw dated events falling in the trailing 12-month window.

    TESTED AGAINST THE FOUR HELD-OUT COORDINATION ANCHORS AND DOES NOT DRIVE THE
    DIAL — see method/v0.1/sources.yml (multilateral_function) and
    docs/series.md. A linear fit on 2016-11/2020-03 missed the other two anchors
    by 5-7 points, and 2022-02 (2 recent vetoes, scored 58) shows why: the hand
    score there is genuinely mixed, weighing Council paralysis against a
    coordination SUCCESS (Western sanctions cohesion) that a veto count has no
    way to represent. One indicator cannot stand in for a five-indicator dial;
    kept as a real sub-index series, same role the three democratic_integrity
    series already play.
    """
    events = [(o.as_of, int(o.value)) for o in obs if len(o.as_of) == 10]
    if not events:
        return {}
    latest_month = max(d[:7] for d, _ in events)
    out = {}
    for m in _months(start, latest_month):
        window_start = _shift_month(m, -11) + "-01"
        window_end = m + "-31"  # ISO dates compare lexically; safe upper bound
        out[m] = sum(n for d, n in events if window_start <= d <= window_end)
    return out


# ---- UCDP GED: full release + this year's candidate files ------------------
#
# ingest's ucdp_ged reads ONE month's candidate file. The history comes from
# UCDP's full GED release (1989 to the end of last year), and the months since
# then from the candidate files still on the downloads page: a January-to-M
# roll-up plus the monthly files after it. Candidate files re-issue some earlier
# events with corrections, so events are de-duplicated by `id`, the newest file
# winning.
#
# Candidate months are marked provisional: UCDP revises them when the next full
# release lands. They are also coded coarser — fewer, larger events — so event
# counts drop by about half at the seam while deaths stay level. Found on the
# first run (2026-09-23); see PROVISIONAL_NOTES. A month no file on the page covers is null, never zero — a
# zero would claim a month of peace nobody measured.
UCDP_FULL_LINK = re.compile(r'href="(https://ucdp\.uu\.se/downloads/ged/'
                            r'ged(\d+)-csv\.zip)"')
UCDP_ROLLUP_LINK = re.compile(r'href="(https://ucdp\.uu\.se/downloads/candidateged/'
                              r'GEDEvent_v(\d{2})_01_\d{2}_(\d{2})\.csv)"')


def _csv_stream(raw: io.RawIOBase | bytes, what: str):
    stream = io.BytesIO(raw) if isinstance(raw, bytes) else raw
    reader = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig"))
    missing = (UCDP_GED_COLUMNS | {"id"}) - set(reader.fieldnames or [])
    if missing:
        raise SourceError(f"{what}: missing columns {sorted(missing)} — format changed")
    return reader


def ucdp_ged_history(start: str) -> tuple[dict[str, dict], dict]:
    page = fetch("ucdp_ged", UCDP_DOWNLOADS)
    fulls = [(m.group(1), int(m.group(2))) for m in UCDP_FULL_LINK.finditer(page.text)]
    if not fulls:
        raise SourceError("no full GED release (ged/gedNNN-csv.zip) on the downloads page")
    full_url, _ = max(fulls, key=lambda x: x[1])

    # 1. the full release, streamed — 270 MB of CSV once unzipped
    f = fetch("ucdp_ged", full_url)
    try:
        z = zipfile.ZipFile(io.BytesIO(f.body))
    except zipfile.BadZipFile as e:
        raise SourceError(f"full GED is not a zip ({len(f.body)} B, {f.content_type!r})") from e
    members = [n for n in z.namelist() if n.lower().endswith(".csv")]
    if len(members) != 1:
        raise SourceError(f"expected one CSV in {full_url}, found {members}")
    with z.open(members[0]) as raw:
        rows = _csv_stream(raw, full_url)
        full_months: set[str] = set()
        def seen(it):
            for e in it:
                full_months.add(str(e.get("date_start") or "")[:7])
                yield e
        counts = ucdp_ged_by_month(seen(rows))
    full_first, full_last = min(full_months), max(full_months)
    if full_first > "1990-01" or full_last < _shift_month(start, 12):
        raise SourceError(f"full GED spans {full_first}..{full_last} — not a full release")
    sources = [{"url": full_url, "sha256": f.sha256, "covers": f"{full_first}..{full_last}"}]

    # 2. candidate files after the full release, oldest first so newer wins
    cand: list[tuple[tuple[int, int, int], str, str, str]] = []  # (order, url, first, last)
    for m in UCDP_ROLLUP_LINK.finditer(page.text):
        y, mm = 2000 + int(m.group(2)), int(m.group(3))
        cand.append(((y, mm, 0), m.group(1), f"{y}-01", f"{y}-{mm:02d}"))
    for m in UCDP_GED_LINK.finditer(page.text):
        y, mm = 2000 + int(m.group(2)), int(m.group(3))
        cand.append(((y, mm, 1), m.group(1), f"{y}-{mm:02d}", f"{y}-{mm:02d}"))
    cand = sorted(c for c in cand if c[3] > full_last)

    events: dict[str, dict] = {}
    covered: dict[str, str] = {}
    for _, url, first, last in cand:
        cf = fetch("ucdp_ged", url)
        assert_not_html(cf, "CSV")
        for e in _csv_stream(cf.body, url):
            events[e["id"]] = e
        for mo in _months(max(first, _shift_month(full_last, 1)), last):
            covered[mo] = url.rsplit("/", 1)[1]
        sources.append({"url": url, "sha256": cf.sha256, "covers": f"{first}..{last}"})
    cand_counts = ucdp_ged_by_month(events.values())

    # 3. splice: full release up to full_last, candidates after, null for gaps
    latest = max(covered) if covered else full_last
    monthly: dict[str, dict | None] = {}
    for mo in _months("1989-01", latest):
        if mo <= full_last:
            c = counts.get(mo, {"events": 0, "deaths": 0})
            monthly[mo] = {**c, "provisional": False, "source": members[0]}
        elif mo in covered:
            c = cand_counts.get(mo, {"events": 0, "deaths": 0})
            monthly[mo] = {**c, "provisional": True, "source": covered[mo]}
        else:
            monthly[mo] = None

    out = {}
    for mo in _months(start, latest):
        window = [monthly[_shift_month(mo, -i)] for i in range(12)]
        row = monthly[mo]
        out[mo] = None if row is None else {
            **row,
            "deaths_12mo": (None if any(w is None for w in window)
                            else round(sum(w["deaths"] for w in window), 1)),
        }
    return out, {"url": full_url, "sha256": f.sha256, "fetched_at": f.fetched_at,
                 "files": sources}


def trailing_12mo_split_share(obs: list[Observation], start: str,
                              fetched_at: str) -> dict[str, dict]:
    """Of the resolutions adopted in the trailing 12 months, the share that
    were NOT unanimous — same windowing as trailing_12mo_veto_count.

    Failed drafts are counted alongside but kept out of the share: a vetoed
    draft is Council paralysis, which the veto series already measures, and
    folding it in here would count the same event twice under two names.

    The month the file was fetched in is not over, so its window is short by
    however many days remain. It is emitted, marked provisional.
    """
    adopted = [(o.as_of, int(o.value)) for o in obs if o.metric == "adopted_not_unanimous"]
    failed = [o.as_of for o in obs if o.metric == "draft_not_adopted"]
    if not adopted:
        return {}
    latest_month = max(d[:7] for d, _ in adopted + [(d, 0) for d in failed])
    out = {}
    for m in _months(start, latest_month):
        lo, hi = _shift_month(m, -11) + "-01", m + "-31"
        win = [v for d, v in adopted if lo <= d <= hi]
        split = sum(win)
        out[m] = {
            "adopted": len(win),
            "not_unanimous": split,
            "split_share": round(split / len(win), 4) if win else None,
            "failed_drafts": sum(1 for d in failed if lo <= d <= hi),
            "provisional": m >= fetched_at[:7],
        }
    return out


# WHO receives case reports with a lag and OWID republishes every month or two,
# so the newest months are the likeliest to be revised upward. The lag has not
# been MEASURED — there is one archived copy of the file — so this window is a
# declared judgement. Comparing successive monthly archives in data/raw/ is
# what will measure it; revise the constant then, on the record.
H5N1_PROVISIONAL_MONTHS = 3


def h5n1_trailing(obs: list[Observation], start: str) -> dict[str, dict]:
    """Monthly cases, trailing-12-month cases, and how many countries reported
    at least one case in the trailing 12 months — geographic spread, which a
    single country's testing campaign cannot inflate the way it inflates counts."""
    world = {o.as_of: int(o.value) for o in obs if o.metric == "h5n1_cases"}
    by_country = [(o.as_of, o.notes) for o in obs if o.metric == "h5n1_cases_country"]
    months = sorted(world)
    cutoff = _shift_month(months[-1], -H5N1_PROVISIONAL_MONTHS)
    out = {}
    for m in months:
        if m < start:
            continue
        lo = _shift_month(m, -11)
        out[m] = {
            "cases": world[m],
            "cases_12mo": sum(world.get(_shift_month(m, -i), 0) for i in range(12)),
            "countries_12mo": len({c for mm, c in by_country if lo <= mm <= m}),
            "provisional": m > cutoff,
        }
    return out


# FluNet weeks arrive late: on 2026-09-23 the last three weeks held 1, 22 and
# 93 countries against ~145 a year earlier, and weeks 5-10 back were still
# 10-20 short. Three months covers that measured shortfall. June-July 2026 sit
# ~8 below 2025 as well, and whether that is lag or decline is not yet known.
FLUNET_PROVISIONAL_MONTHS = 3


def flunet_monthly(obs: list[Observation], start: str) -> dict[str, dict]:
    months = sorted({o.as_of for o in obs})
    cutoff = _shift_month(months[-1], -FLUNET_PROVISIONAL_MONTHS)
    out: dict[str, dict] = {}
    for o in obs:
        if o.as_of < start:
            continue
        row = out.setdefault(o.as_of, {"provisional": o.as_of > cutoff})
        row[o.metric] = o.value
        if o.metric == "h5_detections" and o.notes:
            row["h5_countries"] = o.notes
    return dict(sorted(out.items()))


# The rubric asks for the DOUBLING INTERVAL of capability, not its level. Fitted
# on the frontier-setting METR releases in the trailing 24 months, the same
# window compute_frontier uses; fewer than four such points and it is None, not
# a slope through two dots.
DOUBLING_WINDOW_MONTHS = 24
DOUBLING_MIN_POINTS = 4
# ECI scores for new models firm up as benchmark runs accumulate. Not measured —
# a declared judgement, as with H5N1, to revisit once successive archives exist.
ECI_PROVISIONAL_MONTHS = 3


def _frontier_doubling(records: list[tuple[str, float]], end: str) -> float | None:
    """Doubling time in months from a log2 fit to frontier records in the window."""
    def t(d):  # months since year 0, with the day as a fraction
        return int(d[:4]) * 12 + int(d[5:7]) - 1 + (int(d[8:10]) - 1) / 31
    lo = _shift_month(end, -DOUBLING_WINDOW_MONTHS)
    pts = [(t(d), math.log2(v)) for d, v in records if lo < d[:7] <= end]
    if len(pts) < DOUBLING_MIN_POINTS:
        return None
    mx = sum(x for x, _ in pts) / len(pts)
    my = sum(y for _, y in pts) / len(pts)
    slope = sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)
    return round(1 / slope, 1) if slope > 0 else None


def ai_capability_frontier(obs: list[Observation], start: str, now: str) -> dict[str, dict]:
    """Per month: the best METR horizon (50%, 80%) and ECI among models released
    by the end of that month, and the METR doubling time.

    After the newest METR-evaluated release, the carried-forward horizon is a
    FLOOR — newer models exist and have not been measured — so those months say
    metr_floor: true rather than presenting a flat line as a finding."""
    by = {m: sorted((o.as_of, o.value, o.notes) for o in obs if o.metric == m)
          for m in ("metr_horizon_50", "metr_horizon_80", "eci")}
    records: dict[str, list[tuple[str, float]]] = {}
    for m, pts in by.items():
        best, rec = 0.0, []
        for d, v, _ in pts:
            if v > best:
                best = v
                rec.append((d, v))
        records[m] = rec
    holder = {d: n for d, _, n in by["metr_horizon_50"]}
    last_metr = by["metr_horizon_50"][-1][0][:7]
    last_eci = by["eci"][-1][0][:7]
    first = min(by["metr_horizon_50"][0][0][:7], by["eci"][0][0][:7])

    def best_by(m, end):
        vals = [(d, v) for d, v in records[m] if d[:7] <= end]
        return vals[-1] if vals else (None, None)

    out = {}
    for m in _months(max(start, first), now):
        d50, h50 = best_by("metr_horizon_50", m)
        _, h80 = best_by("metr_horizon_80", m)
        _, e = best_by("eci", m)
        floor = m > last_metr
        out[m] = {
            "metr_horizon_50": h50,
            "metr_horizon_80": h80,
            "metr_frontier_model": holder.get(d50, "").split(";")[0] or None,
            # None past the newest evaluation: the fit would still drift as old
            # points slide out of the window, a number moving with no new data.
            "metr_doubling_months_50": None if floor else _frontier_doubling(records["metr_horizon_50"], m),
            "metr_doubling_months_80": None if floor else _frontier_doubling(records["metr_horizon_80"], m),
            "metr_floor": floor,
            "eci_frontier": e,
            "provisional": floor or m > _shift_month(last_eci, -ECI_PROVISIONAL_MONTHS),
        }
    return out


AEI_METHOD_BREAK = (
    "Points marked weekly-sample (releases 3-5: one sampled week each) and "
    "monthly (release 6 onward: calendar-month aggregates, Cowork added to "
    "claude_ai, Claude Code excluded from the API) are different measurements. "
    "Across the break API automation jumps ~80% -> ~94% while mean AI autonomy "
    "falls — a method change, not behaviour. Compare within a method only.")


def aei_points(obs: list[Observation]) -> dict[str, dict]:
    """One point per measured period, keyed by its start month. Irregular by
    design: nothing is interpolated between releases."""
    out: dict[str, dict] = {}
    for o in obs:
        release, method, span = o.notes.split(" ", 2)
        row = out.setdefault(o.as_of[:7], {"period": span, "method": method,
                                           "release": release, "provisional": False})
        surface = next(x for x in ("claude_ai", "1p_api") if o.metric.endswith("_" + x))
        metric = o.metric[:-len(surface) - 1]
        row.setdefault(surface, {})[metric] = o.value
    return dict(sorted(out.items()))


# GTA documents measures after the fact, so the newest months under-count.
# The lag is not yet measured — six months is a declared judgement, to revise
# on the record once successive monthly archives show how far back revisions
# reach.
GTA_PROVISIONAL_MONTHS = 6


GTA_STORE = ROOT / "data" / "raw" / "gta-history"
# The history is COUNTED, not fetched (ingest.gta_count: ~45 records a month
# against ~700), except in the months below and the provisional months, which
# are fetched whole so the counts stay checkable against real records. In the
# spot-check months both are done and must agree exactly, or the build fails.
GTA_SPOT_MONTHS = ["2021-01", "2021-02", "2022-07", "2023-07", "2024-07", "2025-07"]
GTA_COUNT_RESERVE = 80         # don't start counting a month with less left
GTA_REFETCH_DAYS = 28          # re-read a provisional month at most this often


def _gta_month_bounds(m: str, today: date) -> tuple[date, date]:
    y, mo = int(m[:4]), int(m[5:7])
    return date(y, mo, 1), min(date(y + mo // 12, mo % 12 + 1, 1) - timedelta(days=1), today)


def gta_history(start: str) -> tuple[list[str], list[str]]:
    """Count, then fetch, every month from `start` still needing it, until the
    record allowance runs out. Resumable across days. Returns (done this run,
    still to do), each as "YYYY-MM count" / "YYYY-MM fetch"."""
    GTA_STORE.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    months = _months(start, now.strftime("%Y-%m"))
    recent = _shift_month(now.strftime("%Y-%m"), -GTA_PROVISIONAL_MONTHS)
    done, todo = [], []

    for m in months:                                    # 1. counts
        if m > recent or (GTA_STORE / f"{m}.counts.json").exists():
            continue
        if todo or gta_records_left() < GTA_COUNT_RESERVE:
            todo.append(f"{m} count")
            continue
        lo, hi = _gta_month_bounds(m, now.date())
        counts, probes = {}, {}
        try:
            for ev in GTA_EVALUATION_IDS:
                counts[ev], probes[ev] = gta_count("gta", lo, hi, ev)
        except GTABudgetSpent:
            todo.append(f"{m} count")
            continue
        (GTA_STORE / f"{m}.counts.json").write_text(json.dumps({
            "source_id": "gta", "window": m, "method": "counted",
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "counts": counts, "probes": probes}, indent=1) + "\n")
        done.append(f"{m} count")

    for m in months:                                    # 2. whole windows
        if m not in GTA_SPOT_MONTHS and m <= recent:
            continue
        meta = GTA_STORE / f"{m}.meta.json"
        if meta.exists():
            got = datetime.fromisoformat(json.loads(meta.read_text())["fetched_at"])
            if m <= _shift_month(got.strftime("%Y-%m"), -GTA_PROVISIONAL_MONTHS) \
                    or (now - got).days < GTA_REFETCH_DAYS:
                continue
        if gta_records_left() == 0:
            todo.append(f"{m} fetch")
            continue
        # A month can hold more records than a day's allowance (2021-01: 1,075),
        # so an unfinished window is kept and resumed on the next run.
        part = GTA_STORE / f"{m}.partial.json"
        resume = json.loads(part.read_text()) if part.exists() else None
        try:
            f = gta_window("gta", *_gta_month_bounds(m, now.date()), resume)
        except GTABudgetSpent as e:
            part.write_text(json.dumps(e.rows, separators=(",", ":")))
            todo.append(f"{m} fetch")
            continue
        except SourceError:
            part.unlink(missing_ok=True)      # shifted: next run starts it whole
            raise
        part.unlink(missing_ok=True)
        (GTA_STORE / f"{m}.json").write_bytes(f.body)
        meta.write_text(json.dumps({
            "source_id": "gta", "url": f.url, "window": m, "fetched_at": f.fetched_at,
            "sha256": f.sha256, "bytes": len(f.body),
            "records": len(json.loads(f.text)["value"])}, indent=2) + "\n")
        done.append(f"{m} fetch")
    return done, todo


def gta_monthly(start: str) -> dict[str, dict]:
    """Counts per month: from the whole window where one was fetched, else from
    the counted probes. Where both exist they must agree exactly. A month is
    provisional if it was within GTA_PROVISIONAL_MONTHS of when it was read."""
    out: dict[str, dict] = {}
    evs = list(GTA_EVALUATION_IDS)
    for meta in sorted(GTA_STORE.glob("*.meta.json")):
        mt = json.loads(meta.read_text())
        m = mt["window"]
        if m < start:
            continue
        row = {"method": "fetched", "fetched_at": mt["fetched_at"],
               **{f"gta_{e.lower()}": 0 for e in evs}}
        for r in json.loads((GTA_STORE / f"{m}.json").read_text())["value"]:
            ev = r.get("gta_evaluation")
            if ev not in evs:
                raise SourceError(f"{m}: intervention {r.get('intervention_id')} has "
                                  f"gta_evaluation {ev!r}")
            row[f"gta_{ev.lower()}"] += 1
        out[m] = row
    for cf in sorted(GTA_STORE.glob("*.counts.json")):
        c = json.loads(cf.read_text())
        m = c["window"]
        if m < start:
            continue
        counted = {f"gta_{e.lower()}": c["counts"][e] for e in evs}
        if m in out:
            fetched = {k: out[m][k] for k in counted}
            if fetched != counted:
                raise SourceError(f"{m}: counted {counted} but the fetched window "
                                  f"holds {fetched} — counting is not reliable")
            out[m]["method"] = "fetched; count agrees"
        else:
            out[m] = {"method": "counted", "fetched_at": c["fetched_at"], **counted}
    for m, row in out.items():
        got = row.pop("fetched_at")[:7]
        row["provisional"] = m > _shift_month(got, -GTA_PROVISIONAL_MONTHS)
        harmful = row["gta_red"] + row["gta_amber"]
        total = harmful + row["gta_green"]
        row["harmful_share"] = round(harmful / total, 4) if total else None
    # An empty month after the last month GTA has anything for is GTA not having
    # documented it yet, not a month without trade measures: a visible hole, not
    # a zero. The last month with data stopped part-way, so it is provisional too.
    full = [m for m, r in out.items() if r["harmful_share"] is not None]
    if full:
        end = max(full)
        out[end]["provisional"] = True
        for m, row in out.items():
            if m > end:
                row.update({f"gta_{e.lower()}": None for e in evs})
                row["beyond_data_end"] = True
    return dict(sorted(out.items()))


def compute_frontier(obs: list[Observation], start: str, latest: str) -> dict[str, dict]:
    """Frontier level, and how concentrated frontier-class training activity is.

    The first cut of this measured "organisations that trained within 10x of the
    running-max frontier in the trailing two years" and it was broken. The
    denominator moves: a single 7.6x frontier jump in 2025-02 pushed everyone
    previously inside the window out of it, and the count fell 15 -> 4 in one
    month. That reads as dramatic concentration and is an artifact of one large
    training run. The metric was answering "did somebody just do a huge run",
    which is the capability question, not the concentration question.

    Replaced with two measures that do not share a moving denominator:

      activity_hhi         THE CONCENTRATION METRIC. Herfindahl index over each
                           organisation's share of frontier-class runs in the
                           trailing 24 months. 0 = perfectly dispersed, 1 = one
                           actor doing all of it. Bounded, and denominated
                           against total activity rather than against the
                           frontier, so a single outlier run cannot drag it.
                           Verified smooth across the 2025-02 jump: .057 -> .073.

      frontier_proximity_orgs  NOT a concentration metric, despite looking like
                           one. Distinct organisations with a run within 2 orders
                           of magnitude of the frontier in the trailing 24
                           months. Widening the window from 10x to 100x reduced
                           the cliff but did not remove it — the count still
                           steps 30 -> 17 at 2025-02 — because ANY threshold
                           denominated against a moving frontier steps when the
                           frontier steps. Kept because it says something real
                           about frontier movement, renamed so nobody reads a
                           frontier jump as a concentration event. The
                           concentration sub-index reads activity_hhi.

    Points within EPOCH_REPORTING_LAG_MONTHS of the newest data are marked
    provisional — see the constant for why.
    """
    cutoff = _shift_month(latest, -EPOCH_REPORTING_LAG_MONTHS)
    by_month: dict[str, list[Observation]] = defaultdict(list)
    for o in obs:
        if len(o.as_of) == 7:
            by_month[o.as_of].append(o)
    months = sorted(by_month)
    out, running_max = {}, 0.0

    for m in months:
        for o in by_month[m]:
            running_max = max(running_max, float(o.value))
        if m < start:
            continue

        window_start = _shift_month(m, -24)
        runs_per_org: dict[str, int] = defaultdict(int)
        for mm in months:
            if not (window_start <= mm <= m):
                continue
            for o in by_month[mm]:
                if o.notes and float(o.value) >= running_max / 100:
                    runs_per_org[o.notes] += 1

        total = sum(runs_per_org.values())
        hhi = (sum((n / total) ** 2 for n in runs_per_org.values())
               if total else None)
        out[m] = {
            "frontier_flop": running_max,
            "frontier_proximity_orgs": len(runs_per_org),
            "activity_hhi": round(hhi, 4) if hhi is not None else None,
            "provisional": m > cutoff,
        }
    return out


def wto_imports_panel(f: Fetched, start: str) -> tuple[dict[str, dict], list[str]]:
    """Monthly imports, summed over a FIXED panel of economies.

    The reporting set shrinks — Belarus stops after 2022-03, Ukraine after
    2025-08, Serbia after 2025-12 — and the newest months are a ragged tail of
    late reporters, so a sum over whoever reported falls when a country goes
    quiet. The panel is every economy that reported in every month from
    `start` through the newest month at least half have reported; it is
    recomputed each build, so its membership is stored beside the series.
    Months after that are kept, flagged provisional, panel null."""
    by_month, extra_eu = wto_imports_by_month(_wto_rows(f, "ITS_MTV_MM"))
    end = wto_imports_full_months(by_month)[-1]
    window = [m for m in sorted(by_month) if start <= m <= end]
    panel = sorted(set.intersection(*(set(by_month[m]) for m in window)))
    out = {}
    for m in sorted(by_month):
        if m < start:
            continue
        v = by_month[m]
        out[m] = {
            "panel_total": round(sum(v[c] for c in panel), 1) if m <= end else None,
            "reported_total": round(sum(v.values()), 1),
            "reporters": len(v),
            "us": v.get("840"), "china": v.get("156"), "extra_eu": extra_eu.get(m),
            "provisional": m > end,
        }
    return out, panel


def wto_tariffs_annual(obs: list[Observation], start: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for o in obs:
        if o.as_of >= start[:4]:
            out.setdefault(o.as_of, {})[o.metric] = o.value
    return out


# A resolution's stage is read as of the fetch, so a recent one may still be
# acted on. Measured on the eleven since 2015 that got past referral: ten were
# acted on within 22 days of filing, one (Koskinen, 2016) after 146.
IMPEACH_PROVISIONAL_MONTHS = 6
IMPEACH_TARGETS = ("executive", "judicial", "unclassified")


def impeachment_monthly(obs: list[Observation], start: str, now: str) -> dict[str, dict]:
    """Per month of filing: resolutions filed, and how many were ACTED ON
    (committee, floor or adoption) or ADOPTED, by target. Plus trailing-12-month
    totals, because the monthly counts are mostly 0-3. Filed minus acted is the
    gap sources.yml names as the signal; it is stored as two numbers, never one."""
    by_month: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    for o in obs:
        target, m = o.metric.removeprefix("impeachment_"), o.as_of[:7]
        if target not in IMPEACH_TARGETS:
            raise SourceError(f"unknown target class {o.metric!r}")
        by_month[m][f"{target}_filed"] += 1
        if o.value != "referred":
            by_month[m][f"{target}_acted"] += 1
        if o.value == "adopted":
            by_month[m][f"{target}_adopted"] += 1
    months = _months(start, now)
    fields = [f"{t}_{k}" for t in IMPEACH_TARGETS for k in ("filed", "acted", "adopted")]
    out = {}
    for i, m in enumerate(months):
        row = {k: by_month[m].get(k, 0) for k in fields}
        window = months[max(0, i - 11):i + 1]
        for t in ("executive", "judicial"):
            filed = sum(by_month[w].get(f"{t}_filed", 0) for w in window)
            acted = sum(by_month[w].get(f"{t}_acted", 0) for w in window)
            row[f"{t}_filed_12mo"], row[f"{t}_unacted_12mo"] = filed, filed - acted
        if len(window) < 12:
            row["partial_window"] = True
        if m > _shift_month(now, -IMPEACH_PROVISIONAL_MONTHS):
            row["provisional"] = True
        out[m] = row
    return out


AIID_ENTRY_LAG_MONTHS = 12
AIID_MIN_LABELLED = 0.9


def aiid_monthly(obs: list[Observation], start: str, snapshot_month: str) -> dict:
    """Monthly counts by incident date, and trailing-12-month sums: one month
    holds 2-40 incidents, too few to read alone. Provisional when the month is
    inside the entry lag (measured 2026-10-04: of incidents dated 2024, 86% had
    entered within 12 months; 2025, 95%) or when MIT has labelled under 90% of
    the trailing year, so a labelling backlog is never read as a fall."""
    keys = ("incidents", "labelled", "ai_unintentional", "misuse", "entered",
            "election_synthetic")
    raw: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(keys, 0))
    for o in obs:
        raw[o.as_of][o.metric] += int(o.value)
    months, m = [], min(raw)
    while m <= snapshot_month:
        months.append(m)
        m = _shift_month(m, 1)
    out = {}
    for i, m in enumerate(months):
        if m < start:
            continue
        win = months[max(0, i - 11):i + 1]
        row = dict(raw[m])
        for k in keys:
            row[f"{k}_12mo"] = sum(raw[w][k] for w in win)
        lab = row["labelled_12mo"]
        row["ai_unintentional_share_12mo"] = (
            round(100 * row["ai_unintentional_12mo"] / lab, 1) if lab else None)
        if (m > _shift_month(snapshot_month, -AIID_ENTRY_LAG_MONTHS)
                or (row["incidents_12mo"]
                    and lab / row["incidents_12mo"] < AIID_MIN_LABELLED)):
            row["provisional"] = True
        out[m] = row
    return out


def don_monthly(obs: list[Observation], start: str, fetched_month: str) -> dict:
    """Monthly bulletin counts, all and priority-pathogen, with trailing-12-month
    sums: a month holds 0-20 bulletins, too few to read alone. Every month is
    filled, so a month with no bulletin is a 0, not a gap. Only the month of
    the fetch is provisional: a bulletin is counted when published, and WHO
    does not backdate them, but that month is not over."""
    keys = ("disease_outbreak_bulletins", "priority_pathogen_bulletins")
    raw: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(keys, 0))
    for o in obs:
        raw[o.as_of][o.metric] += int(o.value)
    months, m = [], min(min(raw), start)
    while m <= fetched_month:
        months.append(m)
        m = _shift_month(m, 1)
    out = {}
    for i, m in enumerate(months):
        if m < start:
            continue
        win = months[max(0, i - 11):i + 1]
        row = dict(raw[m])
        for k in keys:
            row[f"{k}_12mo"] = sum(raw[w][k] for w in win)
        a = row["disease_outbreak_bulletins_12mo"]
        row["priority_share_12mo"] = (
            round(100 * row["priority_pathogen_bulletins_12mo"] / a, 1) if a else None)
        if m == fetched_month:
            row["provisional"] = True
        out[m] = row
    return out


def spar_annual(f: Fetched, start: str) -> dict[str, dict]:
    """The newest year is provisional: a State Party can file late, and WHO's
    tables have been updated as late as July of the year after."""
    years = {y: r for y, r in spar_years(f).items() if y >= start[:4]}
    if years:
        years[max(years)]["provisional"] = True
    return years


def vdem_annual(f: Fetched, start: str) -> dict[str, dict]:
    """The newest year is provisional: each release re-estimates every year,
    and the newest moves most as more coders' ratings arrive."""
    years = {y: r for y, r in vdem_years(f).items() if y >= start[:4]}
    if years:
        years[max(years)]["provisional"] = True
    return years


def warheads_annual(f: Fetched, start: str) -> tuple[dict[str, dict], dict]:
    """The newest year is provisional: FAS revises its estimates backwards, and
    the newest year most."""
    years, newest = warhead_years(f)
    years = {y: r for y, r in years.items() if y >= start[:4]}
    if years:
        years[max(years)]["provisional"] = True
    return years, newest


def _months_between(first: str, last: str) -> list[str]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = _shift_month(m, 1)
    return out


def kev_monthly(obs: list[Observation], start: str, fetched_month: str) -> dict:
    """Flaws CISA listed as exploited, by month listed, with trailing-12-month
    sums. Every month from the catalogue's opening is filled, so a month with
    no listing is a 0. The month of the fetch is provisional (not over)."""
    keys = ("kev_added", "kev_ransomware_known")
    raw: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(keys, 0))
    for o in obs:
        raw[o.as_of][o.metric] += int(o.value)
    months = _months_between(min(raw), fetched_month)
    out = {}
    for i, m in enumerate(months):
        if m < start:
            continue
        win = months[max(0, i - 11):i + 1]
        row = dict(raw[m])
        for k in keys:
            row[f"{k}_12mo"] = sum(raw[w][k] for w in win)
        if m < KEV_BACKLOG_END:
            row["backlog"] = True
        if m == fetched_month:
            row["provisional"] = True
        out[m] = row
    return out


def cve_monthly(obs: list[Observation], start: str, fetched_month: str) -> dict:
    """CVE records by publication month: all, the Linux kernel CNA's, those
    with any credit, and those crediting AI (named_ai, ai_program; a floor).
    Beside them, for flaws CISA listed as exploited in the month, the median
    days from the CVE's publication to the listing, and how many were listed
    within 30 days of publication (`kev_within_30d`): old flaws listed late
    and new flaws exploited fast are different facts. `kev_ai_credited`
    counts, by month listed, AI-credited flaws that CISA later listed as
    exploited."""
    keys = ("published", "linux_kernel", "with_credit", "named_ai", "ai_program",
            "kev_ai_credited")
    raw: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(keys, 0))
    lags: dict[str, list[int]] = defaultdict(list)
    for o in obs:
        if o.metric == "kev_days_after_publication":
            lags[o.as_of].append(int(o.value))
        else:
            raw[o.as_of][o.metric] += int(o.value)
    months = _months_between(min(start, min(raw)), fetched_month)
    out = {}
    for i, m in enumerate(months):
        if m < start:
            continue
        win = months[max(0, i - 11):i + 1]
        row = dict(raw[m])
        row["ai_credited"] = row["named_ai"] + row["ai_program"]
        for k in keys:
            row[f"{k}_12mo"] = sum(raw[w][k] for w in win)
        row["ai_credited_12mo"] = row["named_ai_12mo"] + row["ai_program_12mo"]
        cr = row["with_credit_12mo"]
        row["ai_share_of_credited_12mo"] = (
            round(100 * row["ai_credited_12mo"] / cr, 2) if cr else None)
        lag = sorted(lags.get(m, []))
        row["kev_listed"] = len(lag)
        row["kev_median_days_after_publication"] = (
            lag[len(lag) // 2] if len(lag) % 2 else
            (lag[len(lag) // 2 - 1] + lag[len(lag) // 2]) / 2) if lag else None
        row["kev_within_30d"] = sum(1 for x in lag if x <= 30)
        if m > _shift_month(fetched_month, -CVE_CREDIT_LAG_MONTHS):
            row["provisional"] = True
        out[m] = row
    return out


PROVISIONAL_NOTES = {
    "fas_warheads": ("the newest year is provisional: FAS revises earlier "
                     "estimates as information emerges, and OWID replaces the "
                     "whole history each update. Every year is as of the fetch "
                     "named in fetched_at; never mix fetches"),
    "vdem": ("the newest year is provisional: V-Dem's next release will "
             "re-estimate it. Every year is 'as of' the release named in "
             "file.package_version; never mix releases"),
    "who_spar": ("the newest reporting year is provisional: a State Party can "
                 "still file late, so not_filed may shrink. who_updated is the "
                 "latest date WHO changed any row for that year"),
    "aiid": (f"provisional inside the last {AIID_ENTRY_LAG_MONTHS} months (incidents "
             "keep entering: of those dated 2024, 14% entered more than a year "
             f"later) or where MIT has labelled under {AIID_MIN_LABELLED:.0%} of the "
             "trailing year's incidents. Separately, months before 2021 were "
             "catalogued years after the fact; see docs/series.md"),
    "congress_impeach": (f"last {IMPEACH_PROVISIONAL_MONTHS} months provisional: a "
                         "resolution's stage is read as of the fetch, and one filed "
                         "recently may still be acted on (measured: 10 of 11 acted on "
                         "within 22 days, one after 146)"),
    "epoch_models": (f"last {EPOCH_REPORTING_LAG_MONTHS} months are provisional — the "
                     "source catalogues models retrospectively and recent months are "
                     "under-filled; do not score them"),
    "gta": (f"last {GTA_PROVISIONAL_MONTHS} months provisional: GTA documents "
            "measures after the fact, so recent months under-count. Declared, "
            "not yet measured"),
    "epoch_benchmarks": ("months after METR's newest evaluated release carry the "
                         "last measured horizon as a FLOOR (metr_floor), not a "
                         "measurement; the last 3 months of ECI may still move as "
                         "benchmark runs accumulate"),
    "cisa_kev": ("the month of the fetch is provisional (not over). Months before "
                 f"{KEV_BACKLOG_END} are marked backlog: the catalogue opened by "
                 "listing flaws exploited in earlier years"),
    "cve_list": (f"last {CVE_CREDIT_LAG_MONTHS} months provisional: credits can be added "
                 "to a record after it is published (declared, not yet measured). "
                 "Separately, published volume roughly tripled in 2026 and the AI "
                 "counts are a floor set by which CNAs fill the credits field; see "
                 "docs/series.md"),
    "who_gho": ("the month of the fetch is provisional (not over). Separately, "
                "bulletins per year fell from 154 in 2015 to 40 in 2025 as WHO "
                "moved routine updates to situation reports; a fall in this "
                "series is WHO publishing less here, not necessarily fewer "
                "outbreaks. See docs/series.md"),
    "who_flunet": (f"last {FLUNET_PROVISIONAL_MONTHS} months provisional: countries "
                   "report weeks late, measured on 2026-09-23 as 10-20 countries "
                   "short 5-10 weeks back; the current month is also partial"),
    "owid_h5n1": (f"last {H5N1_PROVISIONAL_MONTHS} months provisional: WHO case "
                  "reports arrive late and recent months are the likeliest to be "
                  "revised. The window is a declared judgement, not yet measured"),
    "wto_imports": ("months after the newest one at least half the economies have "
                    "reported: a ragged tail of late reporters, so reported_total "
                    "is partial and panel_total is null"),
    "indeed_postings": ("a month with fewer days than the calendar month is "
                        "provisional. Separately, Indeed re-estimates seasonal "
                        "factors and revises its history (it did so in November "
                        "2024), so an old copy of this series is not comparable "
                        "with a new one; the archived raw file is the record"),
    "unsc_votes": ("the month the file was fetched in is not over, so its "
                   "trailing window is short by the days remaining"),
    "ucdp_ged": ("months after the full GED release come from UCDP's candidate "
                 "files, which UCDP revises when the next full release lands; "
                 "null months are ones no file on the downloads page covers. "
                 "EVENT COUNTS DO NOT CARRY ACROSS THAT SEAM: candidate files code "
                 "fewer, larger events (2026: 16 deaths per event against 9 in "
                 "2025, events roughly halved, deaths roughly level). Compare "
                 "deaths across it, never events"),
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from", dest="start", default="2015-01")
    ap.add_argument("--only", help="rebuild one source's series and its manifest "
                    "entry, leaving every other series untouched")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    built_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if args.only:
        if args.only not in BACKFILLABLE + SEPARATE_HISTORY:
            ap.error(f"{args.only} has no backfill")
        manifest = json.loads((OUT / "manifest.json").read_text())
    else:
        manifest = {"built_at": built_at, "from": args.start,
                    "series": {}, "not_backfillable": {}}
    prior = OUT / "manifest.json"
    old_series = json.loads(prior.read_text())["series"] if prior.exists() else {}

    for sid, spec in HANDLERS.items():
        if args.only and sid != args.only:
            continue
        if sid not in BACKFILLABLE + SEPARATE_HISTORY:
            manifest["not_backfillable"][sid] = (
                "point-in-time response; needs per-month API paging (Phase 2b)")
            continue
        manifest["not_backfillable"].pop(sid, None)

        try:
            print(f"  {sid} ...", end=" ", flush=True)
            extra = {}
            if sid == "ucdp_ged":
                # History lives in a different file from the one ingest reads.
                series, prov = ucdp_ged_history(args.start)
                f = Fetched(sid, prov["url"], 200, "application/zip", b"",
                            prov["fetched_at"], prov["sha256"])
                extra = {"files": prov["files"]}
                metric, unit = "nuclear_power_conflict_monthly", "events / deaths"
            elif sid == "anthropic_aei":
                # ingest reads the newest release; the history needs every one.
                f = aei_releases(sid, "all")
                series = aei_points(spec["fn"](f))
                extra = {"method_break": AEI_METHOD_BREAK,
                         "files": [{k: fl[k] for k in ("path", "url", "bytes", "sha256", "rows")}
                                   for fl in json.loads(f.text)["files"]]}
                metric, unit = ("ai_delegation_share",
                                "% of classified Claude conversations in the automation "
                                "bucket; mean AI autonomy (1-5)")
            elif sid == "gta":
                # GTA counts every RECORD against a 1,000/day allowance, so the
                # history is fetched a month at a time across days and stored under
                # data/raw/gta-history/; each run fetches what the allowance allows
                # and rebuilds the series from everything stored so far.
                if not secret("GTA_API_KEY"):
                    print("skipped — GTA_API_KEY not configured")
                    continue
                got, missing = gta_history(args.start)
                print(f"done {len(got)}, {len(missing)} still to do "
                      f"({gta_records_left()} records left today) ...", end=" ")
                series = gta_monthly(args.start)
                if not series:
                    continue
                last = max(GTA_STORE.glob("*.meta.json"))
                mt = json.loads(last.read_text())
                f = Fetched(sid, mt["url"], 200, "application/json", b"",
                            mt["fetched_at"], mt["sha256"])
                extra = {"still_to_do": missing,
                         "store": ("data/raw/gta-history/: {month}.json + .meta.json where "
                                   "fetched whole, {month}.counts.json (counts plus every "
                                   "probe's offset and intervention_id) where counted"),
                         "spot_check_months": GTA_SPOT_MONTHS,
                         "beyond_data_end_note": ("counts are null, not zero, for months "
                                                  "after the last month GTA returns anything "
                                                  "for (sources.yml trade_regime.data_end)")}
                metric, unit = ("trade_measures_monthly",
                                "GTA interventions announced per month, by evaluation")
            elif sid == "congress_impeach":
                # ingest reads two Congresses; the history needs every one from --from.
                if not secret("CONGRESS_API_KEY"):
                    print("skipped — CONGRESS_API_KEY not configured")
                    continue
                first = _congress_of(date(int(args.start[:4]), int(args.start[5:7]), 3))
                last = _congress_of(datetime.now(timezone.utc).date())
                f = impeachment_resolutions(sid, range(first, last + 1))
                series = impeachment_monthly(spec["fn"](f), args.start, f.fetched_at[:7])
                extra = {"congresses": [first, last],
                         "excluded_mentions": len(json.loads(f.text)["excluded_mentions"])}
                metric, unit = ("impeachment_resolutions",
                                "House impeachment resolutions by month filed: filed / "
                                "acted on (committee, floor or adopted) / adopted, by target")
            elif sid == "who_flunet":
                # ingest pulls two years; the history needs every year from --from.
                f = flunet_years(sid, int(args.start[:4]))
                series = flunet_monthly(spec["fn"](f), args.start)
                metric, unit = ("flunet_surveillance",
                                "countries testing; specimens tested; A(H5) detections")
            else:
                f = (spec["fetcher"] or fetch)(sid, spec["url"])
                obs = spec["fn"](f)
                if sid == "ucdp_prio":
                    series = {o.as_of: int(o.value) for o in obs if o.as_of >= args.start[:4]}
                    metric, unit = ("nuclear_power_active_conflicts",
                                    "conflict-years with a nuclear-armed party")
                elif sid == "gistemp":
                    series = monthly_12m_mean(obs, args.start)
                    metric, unit = "temperature_anomaly_12mo", "degC vs 1951-1980"
                elif sid == "owid_co2":
                    series = annual(obs, args.start)
                    metric, unit = "global_co2_emissions", "tonnes"
                elif sid == "tpu":
                    # Monthly as published, plus the article count behind it: the
                    # pool has shrunk by two-thirds since 1990, and a reader should
                    # see how many articles a given level rests on.
                    series = {}
                    for o in obs:
                        if o.as_of >= args.start:
                            series.setdefault(o.as_of, {})[o.metric] = o.value
                    metric, unit = ("trade_policy_uncertainty",
                                    "TPU index (100 = 1% of articles); tpu_articles = count")
                elif sid == "wto_imports":
                    series, panel = wto_imports_panel(f, args.start)
                    extra = {"panel": panel}
                    metric, unit = ("merchandise_imports_monthly",
                                    "million USD, current prices; panel_total over a fixed "
                                    "set of economies, reported_total over whoever reported")
                elif sid == "wto_tariffs":
                    series = wto_tariffs_annual(obs, args.start)
                    metric, unit = ("mfn_applied_tariffs",
                                    "% trade-weighted MFN applied tariff, all products")
                elif sid == "indeed_postings":
                    # Monthly means of the daily index, by exposure group. Starts
                    # 2020-02: Indeed's sector series begin at their own baseline.
                    series = {}
                    for o in obs:
                        row = series.setdefault(o.as_of, {})
                        row[o.metric] = o.value
                        if o.notes:
                            row["provisional"] = True
                            row["days"] = o.notes
                    metric, unit = ("ai_exposed_postings",
                                    "Indeed postings index (100 = 2020-02-01), sectors most "
                                    "and least exposed to AI; gap = exposed / least x 100; "
                                    "_gpt4 = groups from GPT-4 exposure ratings")
                elif sid == "aiid":
                    doc = json.loads(f.text)
                    snap = doc["snapshot"]
                    series = aiid_monthly(obs, args.start, snap["taken"][:7])
                    version, election = aiid_election_rule()
                    extra = {"snapshot": snap,
                             "election_rule": {
                                 "file": "data/reference/aiid_election_synthetic.yml",
                                 "version": version,
                                 "incident_ids": sorted(
                                     r[0] for r in doc["rows"]
                                     if election(dict(zip(doc["columns"], r))))}}
                    metric, unit = ("ai_incidents",
                                    "AI Incident Database incidents by month of incident "
                                    "(entered = by month first entered); MIT labels: "
                                    "ai_unintentional = Entity AI + Intent Unintentional, "
                                    "misuse = Entity Human + Intent Intentional; "
                                    "election_synthetic = word rule in election_rule")
                elif sid == "cisa_kev":
                    series = kev_monthly(obs, args.start, f.fetched_at[:7])
                    doc = json.loads(f.text)
                    extra = {"catalog_version": doc.get("catalogVersion"),
                             "count": doc.get("count")}
                    metric, unit = ("kev_exploited_monthly",
                                    "CVEs added to CISA's Known Exploited Vulnerabilities "
                                    "catalogue by month added; ransomware_known = CISA's "
                                    "knownRansomwareCampaignUse flag")
                elif sid == "cve_list":
                    doc = json.loads(f.text)
                    series = cve_monthly(obs, args.start, f.fetched_at[:7])
                    extra = {"source": doc["source"], "records_read": doc["records_read"],
                             "rule": doc["rule"], "kev": doc["kev"],
                             "ai_records": (f"{len(doc['ai_rows'])} records, each with the "
                                            "credits that matched: ai_rows in the "
                                            "archived extract data/raw/YYYY-MM/cve_list.json.gz")}
                    metric, unit = ("ai_found_vulnerabilities",
                                    "CVE records by month published; named_ai / ai_program "
                                    "= records whose credits match the word rule in rule "
                                    "(a floor); kev_* = flaws CISA listed as exploited that "
                                    "month, days from the CVE's publication")
                elif sid == "who_gho":
                    doc = json.loads(f.text)
                    series = don_monthly(obs, args.start, f.fetched_at[:7])
                    version, priority = don_priority_rule()
                    extra = {"count": doc["count"],
                             "priority_rule": {
                                 "file": "data/reference/don_priority_pathogens.yml",
                                 "version": version,
                                 "bulletins": [r[0] + " " + r[1] for r in doc["rows"]
                                               if priority(r[1])]}}
                    metric, unit = ("disease_outbreak_bulletins",
                                    "WHO Disease Outbreak News bulletins by month published; "
                                    "priority_pathogen = word rule in priority_rule")
                elif sid == "who_spar":
                    series = spar_annual(f, args.start)
                    extra = {"requests": json.loads(f.text)["_requests"]}
                    metric, unit = ("ihr_self_assessment",
                                    "States Parties filing the IHR annual self-assessment; "
                                    "mean and median self-assessed score (0-100, NOT "
                                    "comparable across editions); surveillance (C05) "
                                    "from 2021")
                elif sid == "fas_warheads":
                    series, newest = warheads_annual(f, args.start)
                    extra = {"newest_breakdown": newest}
                    metric, unit = ("warhead_inventory",
                                    "FAS estimated warheads at the start of each year: "
                                    "military_stockpile = sum of states; total_inventory "
                                    "adds retired warheads awaiting dismantlement")
                elif sid == "vdem":
                    series = vdem_annual(f, args.start)
                    extra = {"file": json.loads(f.text)["file"],
                             "indices": json.loads(f.text)["indices"]}
                    metric, unit = ("democracy_indices",
                                    "V-Dem indices, 0-1, as [estimate, 68% low, 68% high] "
                                    "for the US; world = countries by regime type and "
                                    "country-mean Liberal Democracy Index")
                elif sid == "epoch_benchmarks":
                    series = ai_capability_frontier(obs, args.start, f.fetched_at[:7])
                    metric, unit = ("ai_capability_frontier",
                                    "METR task horizon (minutes) and its doubling time "
                                    "(months); ECI frontier (unitless)")
                elif sid == "owid_h5n1":
                    series = h5n1_trailing(obs, args.start)
                    metric, unit = ("h5n1_human_cases",
                                    "human H5N1 cases reported to WHO; countries with >=1 case")
                elif sid == "gpr":
                    # Monthly values as published; no smoothing. docs/series.md
                    # compares 3-month means, and that choice belongs there, in the
                    # open, not baked into the stored series.
                    series = {}
                    for o in obs:
                        if o.as_of >= args.start:
                            series.setdefault(o.as_of, {})[o.metric] = o.value
                    metric, unit = ("geopolitical_risk",
                                    "GPR indices (1985-2019 = 100); nuclear_threat_share in %")
                elif sid == "unsc_votes":
                    series = trailing_12mo_split_share(obs, args.start, f.fetched_at)
                    metric, unit = ("unsc_split_share_12mo",
                                    "share of adopted resolutions not unanimous, trailing 12 months")
                elif sid == "unsc_vetoes":
                    series = trailing_12mo_veto_count(obs, args.start)
                    metric, unit = "unsc_veto_rate_12mo", "vetoes / trailing 12 months"
                else:
                    latest = max(o.as_of for o in obs if len(o.as_of) == 7)
                    series = compute_frontier(obs, args.start, latest)
                    metric, unit = "frontier_compute", "FLOP / count"

            provisional = sum(1 for v in series.values()
                              if isinstance(v, dict) and v.get("provisional"))
            payload = {
                "source_id": sid, "metric": metric, "unit": unit,
                "dial": spec["dial"], "url": f.url, "sha256": f.sha256,
                "fetched_at": f.fetched_at, "points": len(series),
                "provisional_points": provisional,
                "provisional_note": PROVISIONAL_NOTES.get(sid) if provisional else None,
                **extra,
                "series": series,
            }
            (OUT / f"{metric}.json").write_text(json.dumps(payload, indent=2) + "\n")
            manifest["series"][metric] = {
                "source_id": sid, "points": len(series), "provisional": provisional,
                "first": min(series) if series else None,
                "last": max(series) if series else None,
            }
            if args.only:
                manifest["series"][metric]["built_at"] = built_at
            print(f"{len(series)} points  {min(series) if series else '-'} → {max(series) if series else '-'}")
        except SourceError as e:
            # One source failing must not abort the run or drop the others
            # (ingest's rule: a visible hole beats a stale value). Its series
            # file is left as it was, and the manifest keeps its old entry
            # with the failure recorded beside it.
            print(f"FAILED — {e}")
            for metric, entry in old_series.items():
                if entry.get("source_id") == sid:
                    manifest["series"][metric] = {**entry, "last_failure": str(e),
                                                  "failed_at": built_at}

    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"\nwrote {len(manifest['series'])} series to {OUT.relative_to(ROOT)}")
    for sid, why in manifest["not_backfillable"].items():
        print(f"  not backfilled: {sid} — {why}")


if __name__ == "__main__":
    main()
