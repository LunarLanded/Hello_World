#!/usr/bin/env python3
"""Score the historical calibration set and report the series.

    python tools/calibrate.py
    python tools/calibrate.py --check     # non-zero exit if a sanity rule fails

Calibration is not decoration: it is the test suite for the rubric. It proved
the original plain-mean headline ranked the Cuban Missile Crisis 4th of 9, which
is what produced the peak rule now in method/*/rubric.yml.

The --check sanity rules encode what any working civilizational-risk index must
say about the historical record. If a rubric change breaks one, the rubric is
wrong until argued otherwise in the ledger.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from score import composite, load_rubric  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def load_calibration(version: str) -> dict:
    path = ROOT / "data" / "history" / f"calibration-v{version}.yml"
    if not path.exists():
        sys.exit(f"no calibration set at {path.relative_to(ROOT)}")
    return yaml.safe_load(path.read_text())


def series(rubric: dict, cal: dict) -> list[dict]:
    weights = rubric["weights"]
    agg = rubric.get("headline_aggregation")
    out = []
    for date, entry in cal["dates"].items():
        scores = {k: v["score"] for k, v in entry["dials"].items()}
        mean = composite(scores, weights)
        out.append({
            "date": str(date),
            "label": entry["label"],
            "headline": round(composite(scores, weights, agg), 1),
            "weighted_mean": round(mean, 1),
            "peak": max(scores.values()),
            "peak_dial": max(scores, key=scores.get),
        })
    return sorted(out, key=lambda r: r["date"])


# What the historical record must produce, whatever the rubric says.
SANITY = [
    ("Cuban Missile Crisis is the highest reading in the set",
     lambda s: max(s, key=lambda r: r["headline"])["date"] == "1962-10"),
    ("Dissolution of the USSR is the lowest reading in the set",
     lambda s: min(s, key=lambda r: r["headline"])["date"] == "1991-12"),
    ("Both nuclear near-misses rank in the top three",
     lambda s: {"1962-10", "1983-11"} <= {
         r["date"] for r in sorted(s, key=lambda r: -r["headline"])[:3]}),
    ("The scale spans at least 40 points across the set",
     lambda s: max(r["headline"] for r in s) - min(r["headline"] for r in s) >= 40),
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", default="0.1")
    parser.add_argument("--check", action="store_true",
                        help="exit non-zero if a sanity rule fails")
    args = parser.parse_args()

    rows = series(load_rubric(args.method), load_calibration(args.method))

    print(f"{'date':<9} {'headline':>9} {'mean':>7} {'peak':>6}  {'peak dial':<22} label")
    print("-" * 95)
    for r in sorted(rows, key=lambda r: -r["headline"]):
        fired = "*" if r["headline"] > r["weighted_mean"] + 1e-9 else " "
        print(f"{r['date']:<9} {r['headline']:>8.1f}{fired} {r['weighted_mean']:>7.1f} "
              f"{r['peak']:>6}  {r['peak_dial']:<22} {r['label']}")
    print("\n* = peak rule fired (headline led by a single dial, not the mean)")

    print("\nsanity checks:")
    failed = 0
    for label, rule in SANITY:
        ok = rule(rows)
        failed += not ok
        print(f"  [{'ok ' if ok else 'FAIL'}] {label}")

    if failed and args.check:
        sys.exit(f"\n{failed} sanity check(s) failed — the rubric is wrong until argued otherwise")


if __name__ == "__main__":
    main()
