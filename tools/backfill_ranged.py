#!/usr/bin/env python3
"""Page date-filterable sources month by month to build real historical series.

    python tools/backfill_ranged.py --from 2015-01 --to 2026-08
    python tools/backfill_ranged.py --only pft_incidents --from 2020-01 --to 2021-06
    python tools/backfill_ranged.py --only cl_eo_opinions --to 2026-10 --fill

--fill keeps an existing series and fetches only the months it lacks: months
past its end, and months recorded as fetch failures. A full re-pull of a
rate-limited source can otherwise overwrite good months with failures.

Three of the eight ingest sources answer date-range queries, so their history can
be reconstructed a month at a time rather than sampled once. This is what
unfreezes the democratic_integrity dial, which was interpolated between four
hand-placed anchors.

TWO TRAPS THIS GUARDS AGAINST, both of which produce a plausible-looking flat or
zero series that is really an absence of data:

  Ignored filters. An API that silently drops an unrecognised date parameter
  returns the same payload every month. Each source is verified to return
  DIFFERENT counts for different windows before its series is trusted;
  --verify-filters runs that check on its own.

  Coverage start. The Press Freedom Tracker holds 2 incidents for all of 2016
  and 45 for January 2021 alone, because it launched in 2017. Zero before a
  source existed means "no data", never "nothing happened". Months before a
  source's first data are emitted as null with `coverage_start` recorded, so
  nothing downstream can read them as quiet.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ingest import SourceError, courtlistener_headers, fetch, load_secrets  # noqa: E402


def fetch_backoff(sid: str, url: str, tries: int = 4) -> str:
    """Fetch with exponential backoff on rate limiting.

    Paging 140 months is exactly the access pattern anonymous API tiers throttle.
    A 429 is not a source failure, it is a pacing failure, and retrying slower is
    the correct response — but only a bounded number of times, so a hard limit
    surfaces as an error instead of an infinite polite loop."""
    delay = 2.0
    for attempt in range(tries):
        try:
            # CourtListener's search needs a token since 2026-11 (see
            # courtlistener_headers in ingest.py); other sources get no header.
            hdrs = courtlistener_headers() if "courtlistener.com" in url else None
            return fetch(sid, url, headers=hdrs).text
        except SourceError as e:
            if "429" not in str(e) or attempt == tries - 1:
                raise
            time.sleep(delay)
            delay *= 2
    raise SourceError("unreachable")

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "history" / "series"


def month_bounds(month: str) -> tuple[str, str]:
    y, m = int(month[:4]), int(month[5:7])
    last = [31, 29 if (y % 4 == 0 and (y % 100 or y % 400 == 0)) else 28,
            31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return f"{month}-01", f"{month}-{last:02d}"


def months(start: str, end: str) -> list[str]:
    out, cur = [], start
    while cur <= end:
        out.append(cur)
        y, m = int(cur[:4]), int(cur[5:7])
        cur = f"{y + 1:04d}-01" if m == 12 else f"{y:04d}-{m + 1:02d}"
    return out


def _count_json(payload: str) -> int:
    """Federal Register / CourtListener both return {'count': N, ...}."""
    d = json.loads(payload)
    if not isinstance(d.get("count"), int):
        raise SourceError(f"no integer 'count' in payload: {sorted(d)[:6]}")
    return d["count"]


def _count_list(payload: str) -> int:
    """Press Freedom Tracker returns a bare list."""
    d = json.loads(payload)
    items = d if isinstance(d, list) else d.get("results", [])
    if not isinstance(items, list):
        raise SourceError("payload is neither a list nor {'results': [...]}")
    return len(items)


# Hoisted: Python <3.12 forbids backslashes inside an f-string expression.
EO_QUERY = quote('"executive order"')

RANGED: dict[str, dict] = {
    "fr_presidential_docs": {
        "dial": "democratic_integrity",
        "metric": "presidential_documents_monthly",
        "url": lambda a, b: (
            "https://www.federalregister.gov/api/v1/documents.json?per_page=1"
            "&conditions%5Btype%5D%5B%5D=PRESDOCU"
            f"&conditions%5Bpublication_date%5D%5Bgte%5D={a}"
            f"&conditions%5Bpublication_date%5D%5Blte%5D={b}"),
        "count": _count_json,
        "note": "Volume of presidential documents. A rate, not a judgement — "
                "high volume is not itself bad, but it tracks rule by decree.",
    },
    "cl_eo_opinions": {
        "dial": "democratic_integrity",
        # Search is capped at 5 requests a minute, 50 an hour and 125 a day
        # even with a token (429 bodies and the account's API page,
        # 2026-11-19). A full 142-month pull cannot finish in one day: it fails
        # past request 125, recorded as failures, not zeros. Use --fill to top
        # up an existing series, and rerun --fill the next day for the rest.
        "pause": 75.0,
        "metric": "executive_order_opinions_monthly",
        "url": lambda a, b: (
            "https://www.courtlistener.com/api/rest/v4/search/?type=o"
            f"&q={EO_QUERY}"
            f"&filed_after={a}&filed_before={b}"),
        "count": _count_json,
        "note": "Opinions mentioning executive orders. Narrows the haystack; "
                "coding non-compliance from them still needs a person.",
    },
    "pft_incidents": {
        "dial": "democratic_integrity",
        "metric": "press_freedom_incidents_monthly",
        "url": lambda a, b: (
            "https://pressfreedomtracker.us/api/edge/incidents/?limit=500"
            f"&date_lower={a}&date_upper={b}"),
        "count": _count_list,
        "note": "Arrests, assaults, denied credentials, equipment seizure. "
                "US-scoped. Launched 2017 — see coverage_start.",
    },
}


def verify_filters() -> bool:
    """A filter that is silently ignored yields one number repeated forever.
    Prove each source answers differently for different windows."""
    ok = True
    probes = [("2016-06", "2021-01"), ("2021-01", "2024-06")]
    for sid, spec in RANGED.items():
        counts = {}
        for m in {m for pair in probes for m in pair}:
            a, b = month_bounds(m)
            counts[m] = spec["count"](fetch_backoff(sid, spec["url"](a, b)))
            time.sleep(spec.get("pause", 0.5))
        distinct = len(set(counts.values()))
        good = distinct > 1
        ok &= good
        print(f"  [{'ok ' if good else 'FAIL'}] {sid:<22} "
              + "  ".join(f"{m}={c}" for m, c in sorted(counts.items())))
    return ok


def pull(sid: str, spec: dict, start: str, end: str, pause: float) -> dict:
    raw: dict[str, int] = {}
    failures: dict[str, str] = {}
    ms = months(start, end)
    for i, m in enumerate(ms, 1):
        a, b = month_bounds(m)
        try:
            raw[m] = spec["count"](fetch_backoff(sid, spec["url"](a, b)))
        except SourceError as e:
            # A fetch failure and a pre-coverage gap are DIFFERENT FACTS and
            # must not both land as a bare null. One means the source had
            # nothing to say; the other means we failed to ask it properly.
            print(f"\n    {m} failed: {e}")
            raw[m] = None
            failures[m] = str(e)
        if i % 12 == 0:
            print(f"    {m} ({i}/{len(ms)})", flush=True)
        time.sleep(spec.get("pause", pause))

    # Coverage start: the first month with a non-zero count. Everything before
    # is null, not zero — see module docstring.
    nonzero = [m for m, v in sorted(raw.items()) if v]
    coverage_start = nonzero[0] if nonzero else None
    series = {m: (v if coverage_start and m >= coverage_start else None)
              for m, v in raw.items()}

    return {
        "source_id": sid, "dial": spec["dial"], "metric": spec["metric"],
        "note": spec["note"], "coverage_start": coverage_start,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "points": sum(1 for v in series.values() if v is not None),
        "null_before_coverage": sum(
            1 for m, v in series.items() if v is None and m not in failures),
        "fetch_failures": failures,
        "series": series,
    }


def fill(sid: str, spec: dict, path: Path, end: str, pause: float) -> dict:
    """Fetch only the months an existing series lacks; keep every other value."""
    old = json.loads(path.read_text())
    series, failures = dict(old["series"]), dict(old.get("fetch_failures", {}))
    todo = sorted(set(failures) | {m for m in months(min(series), end) if m not in series})
    print(f"    {len(todo)} months to fetch: {', '.join(todo)}")
    for m in todo:
        a, b = month_bounds(m)
        try:
            series[m] = spec["count"](fetch_backoff(sid, spec["url"](a, b)))
            failures.pop(m, None)
        except SourceError as e:
            print(f"\n    {m} failed: {e}")
            series[m] = None
            failures[m] = str(e)
        time.sleep(spec.get("pause", pause))
    series = dict(sorted(series.items()))
    return {**old, "series": series, "fetch_failures": failures,
            "filled_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "filled_months": [m for m in todo if m not in failures],
            "points": sum(1 for v in series.values() if v is not None)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from", dest="start", default="2015-01")
    ap.add_argument("--to", dest="end", default="2026-08")
    ap.add_argument("--only")
    ap.add_argument("--pause", type=float, default=0.3)
    ap.add_argument("--verify-filters", action="store_true")
    ap.add_argument("--fill", action="store_true",
                    help="keep the existing series; fetch only missing or failed months")
    args = ap.parse_args()
    load_secrets()

    if args.verify_filters:
        sys.exit(0 if verify_filters() else "a date filter is being ignored")

    OUT.mkdir(parents=True, exist_ok=True)
    for sid, spec in RANGED.items():
        if args.only and sid != args.only:
            continue
        path = OUT / f"{spec['metric']}.json"
        if args.fill and path.exists():
            print(f"  {sid}: fill gaps -> {args.end}")
            payload = fill(sid, spec, path, args.end, args.pause)
        else:
            print(f"  {sid}: {args.start} -> {args.end}")
            payload = pull(sid, spec, args.start, args.end, args.pause)
        path.write_text(json.dumps(payload, indent=2) + "\n")
        vals = [v for v in payload["series"].values() if v is not None]
        print(f"    {payload['points']} points, coverage from "
              f"{payload['coverage_start']}, range {min(vals)}..{max(vals)}\n")


if __name__ == "__main__":
    main()
