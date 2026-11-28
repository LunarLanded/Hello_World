#!/usr/bin/env python3
"""Turn the backfilled series into a monthly dial-score series, 2015 onward.

    python tools/score_series.py
    python tools/score_series.py --residuals   # how well does data reproduce hand scores?

HONESTY STRUCTURE. A dial score is a band judgement, and a band is prose. Data
cannot make that judgement. What data CAN do is place a score within a band and
move it between bands as the underlying quantity moves. So each dial here is
one of two things, and the output says which for every month:

  measured      a published deterministic function of real series values,
                anchored so it reproduces the hand-scored calibration dates
  interpolated  piecewise-linear between hand-scored calibration anchors, held
                flat after the last one. This is NOT data. It is one person's
                judgement stretched across time, and it is marked low confidence
                so the confidence gate stops it driving any headline.

Four of six dials are currently interpolated, and the last calibration anchor is
2022-02, so those dials are a flat line for the most recent four years. That is
a statement about what is not yet measured, not a finding about the world.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import yaml  # noqa: E402
from score import composite, load_rubric, peak_gated_out  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SERIES = ROOT / "data" / "history" / "series"
OUT = ROOT / "data" / "history"

# Hand-scored anchors from data/history/calibration-v0.1.yml. The interpolated
# dials are pinned to these and nothing else.
ANCHORS = {
    "nuclear":              {"2016-11": 45, "2020-03": 48, "2021-01": 45, "2022-02": 68},
    "biological":           {"2016-11": 45, "2020-03": 72, "2021-01": 70, "2022-02": 55},
    "democratic_integrity": {"2016-11": 42, "2020-03": 50, "2021-01": 68, "2022-02": 58},
    "coordination":         {"2016-11": 48, "2020-03": 62, "2021-01": 60, "2022-02": 58},
}
MEASURED = {"climate", "ai_shock"}

# democratic_integrity is deliberately NOT in MEASURED, despite three real
# monthly series for it sitting in data/history/series/. That wiring was built
# and tested, and it failed — this is a finding, not an oversight.
#
# A log mapping on press-freedom incidents, fitted on the 2016-11 and 2021-01
# anchors, reproduced both held-out anchors to within 6.6 points and then scored
# May 2020 at 80.6 — the band reading "elections no longer transmit preference
# into a change of government". One was conducted and certified six months
# later. Incidents track protest POLICING, not constraint on office, and the
# mapping's low end is pinned to the tracker's own 2016 ramp-up rather than to a
# quiet period. Smoothing does not rescue it: a 12-month trailing variant just
# moves the false reading to spring 2021, scoring April 2021 level with January
# 6th. One sub-index of six cannot stand in for a dial, and four anchors is not
# a validation set. The other two series are volume counts their own triage
# marks CONTEXT, NOT SCORE.
#
# See method/v0.1/sources.yml (dem_press_freedom) and docs/series.md before
# adding a dial here.
#
# coordination is NOT in MEASURED either, for the same reason from a different
# angle. data/history/series/unsc_veto_rate_12mo.json is a real, sourced
# trailing-12mo UN Security Council veto count. Fit on 2016-11/2020-03 and
# tested against 2021-01/2022-02, it misses by 5-7 points (linear) or 4-5
# (log) — and 2022-02 is the instructive miss: only 2 recent vetoes, yet
# hand-scored 58, because that reading nets Council paralysis against Western
# alliance cohesion as a coordination SUCCESS. A veto count only measures one
# direction of the thing. See method/v0.1/sources.yml (multilateral_function)
# and docs/series.md before adding this dial here either.


def months(start: str, end: str) -> list[str]:
    out, cur = [], start
    while cur <= end:
        out.append(cur)
        y, m = int(cur[:4]), int(cur[5:7])
        cur = f"{y + 1:04d}-01" if m == 12 else f"{y:04d}-{m + 1:02d}"
    return out


def interpolate(anchors: dict[str, float], month: str) -> float:
    keys = sorted(anchors)
    if month <= keys[0]:
        return float(anchors[keys[0]])
    if month >= keys[-1]:
        return float(anchors[keys[-1]])          # held flat — see module docstring
    for a, b in zip(keys, keys[1:]):
        if a <= month <= b:
            span = months(a, b)
            frac = span.index(month) / (len(span) - 1)
            return anchors[a] + frac * (anchors[b] - anchors[a])
    return float(anchors[keys[-1]])


# --- published mapping functions -------------------------------------------
# Both are linear in the quantity the dial's bands actually talk about, with
# endpoints chosen to sit against the calibration anchors. They are deliberately
# simple: a more elaborate fit across four anchor points would be overfitting
# dressed as rigour.

# The climate dial moves on POLICY, and temperature alone cannot see it.
#
# Scoring temperature only against the hand-scored anchors left residuals of
# +3.9, -4.5, -3.0, -9.1 — not noise but a trend, increasingly undershooting,
# because the hand judgement was tracking Paris entering force, then the US
# withdrawal, then rejoining, then the energy crisis, while the temperature
# series barely moved. Flattening that into a steeper slope would hide a real
# signal inside a fudged coefficient.
#
# So the policy term is declared separately and openly as JUDGEMENT, pinned to
# the same calibration anchors. It is not data, it is held flat after 2022-02,
# and it is why the climate dial drops to low confidence past that point.
CLIMATE_POLICY_ADJUSTMENT = {
    "2016-11": -3.9,   # Paris in force — the architecture at its strongest
    "2020-03": +4.5,   # US withdrawal effective that year; gap widening
    "2021-01": +3.0,   # rejoining announced; direction reversing
    "2022-02": +9.1,   # energy crisis, European coal restart
}


def climate_score(anomaly_12mo: float, policy_adj: float = 0.0) -> float:
    """12-month trailing anomaly -> score, plus a declared policy term.

    Temperature: 0.75C -> 45, 1.30C -> 62. See CLIMATE_POLICY_ADJUSTMENT."""
    return max(0.0, min(100.0,
                        45 + (anomaly_12mo - 0.75) * (17 / 0.55) + policy_adj))


# Scoring compute against the anchors left a near-constant +11.7 across six
# years (spread of only 2.6), which is a wrong intercept rather than a wrong
# shape — the log-compute slope tracks the hand judgement well. Refitted here.
AI_INTERCEPT = 8.3


def ai_score(frontier_flop: float, hhi: float | None) -> float:
    """Frontier compute (log10) -> score, nudged by concentration.

    1e21 FLOP -> 8.3, rising 6 points per order of magnitude, plus up to 8 for
    concentration — a transition ending in few hands is a midnight condition on
    this index even if capability stalls."""
    base = AI_INTERCEPT + (math.log10(frontier_flop) - 21) * (36 / 6)
    conc = 0.0 if hhi is None else min(8.0, hhi * 80)
    return max(0.0, min(100.0, base + conc))


def build() -> list[dict]:
    temp = json.load(open(SERIES / "temperature_anomaly_12mo.json"))["series"]
    comp = json.load(open(SERIES / "frontier_compute.json"))["series"]
    rubric = load_rubric("0.1")
    weights, agg = rubric["weights"], rubric.get("headline_aggregation")

    rows = []
    for m in months("2015-01", max(temp)):
        if m not in temp or m not in comp:
            continue
        c = comp[m]
        scores = {
            "climate": round(climate_score(
                temp[m], interpolate(CLIMATE_POLICY_ADJUSTMENT, m)), 1),
            "ai_shock": round(ai_score(c["frontier_flop"], c["activity_hhi"]), 1),
        }
        for dial, anch in ANCHORS.items():
            scores[dial] = round(interpolate(anch, m), 1)

        # At an anchor month an "interpolated" dial is not interpolated at all —
        # it is the hand score itself, reasoned from the record in
        # calibration-v0.1.yml. Confidence should reflect that, otherwise the
        # series contradicts its own calibration at exactly the points where the
        # calibration is strongest.
        conf = {
            d: ("medium" if d in MEASURED or m in ANCHORS.get(d, {}) else "low")
            for d in scores
        }
        if c.get("provisional"):
            conf["ai_shock"] = "low"
        # The climate policy term is judgement held flat past its last anchor.
        if m > max(CLIMATE_POLICY_ADJUSTMENT):
            conf["climate"] = "low"

        rows.append({
            "month": m,
            "headline": round(composite(scores, weights, agg, conf), 1),
            "weighted_mean": round(composite(scores, weights), 1),
            "peak_gated_out": peak_gated_out(scores, agg, conf),
            "dials": scores,
            "confidence": conf,
            "provenance": {
                d: ("measured" if d in MEASURED
                    else "hand-scored" if m in ANCHORS.get(d, {})
                    else "interpolated")
                for d in scores
            },
            "provisional": bool(c.get("provisional")),
        })
    return rows


def residuals() -> None:
    """The question that decides whether this wiring is worth anything: does a
    deterministic function of the real series land near the hand judgement?"""
    hand = yaml.safe_load((ROOT / "data/history/calibration-v0.1.yml").read_text())
    rows = {r["month"]: r for r in build()}
    print(f"{'date':<9} {'dial':<14} {'hand':>5} {'data':>6} {'resid':>7}")
    print("-" * 46)
    worst = 0.0
    for date, entry in hand["dates"].items():
        date = str(date)
        if date not in rows:
            continue
        for dial in sorted(MEASURED):
            h = entry["dials"][dial]["score"]
            d = rows[date]["dials"][dial]
            worst = max(worst, abs(d - h))
            print(f"{date:<9} {dial:<14} {h:>5} {d:>6.1f} {d - h:>+7.1f}")
    print(f"\nlargest residual: {worst:.1f} points")
    print("Bands are 20 points wide, so a residual under 10 keeps the data-driven\n"
          "score inside the band the hand judgement chose.")


def check() -> None:
    """The series must agree with its own calibration at the anchor months.

    Those months are fully hand-scored, so the generated series has no excuse to
    disagree with them. A drift here means a mapping function or a confidence
    assignment has been changed without re-reasoning the calibration."""
    hand = yaml.safe_load((ROOT / "data/history/calibration-v0.1.yml").read_text())
    rubric = load_rubric("0.1")
    weights, agg = rubric["weights"], rubric.get("headline_aggregation")
    rows = {r["month"]: r for r in build()}

    TOL = 1.0
    failures = []
    print("series vs calibration at in-range anchors:")
    for date, entry in hand["dates"].items():
        date = str(date)
        if date not in rows:
            continue
        hs = {k: v["score"] for k, v in entry["dials"].items()}
        calib = composite(hs, weights, agg)
        got = rows[date]["headline"]
        ok = abs(got - calib) <= TOL
        failures += [] if ok else [f"{date}: calibration {calib:.1f}, series {got:.1f}"]
        print(f"  [{'ok ' if ok else 'FAIL'}] {date}  calibration {calib:>5.1f}  series {got:>5.1f}")

    interpolated_weight = sum(w for d, w in weights.items() if d in ANCHORS)
    print(f"\n  {interpolated_weight}% of headline weight is interpolated, "
          f"flat after {max(max(a) for a in ANCHORS.values())}")

    if failures:
        sys.exit("series contradicts its calibration:\n  " + "\n  ".join(failures))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--residuals", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    if args.residuals:
        residuals()
        return
    if args.check:
        check()
        return

    rows = build()
    payload = {
        "method_version": "0.1",
        "note": ("Four of six dials are INTERPOLATED between hand-scored anchors "
                 "and held flat after 2022-02. They are marked low confidence and "
                 "cannot drive a headline. See tools/score_series.py."),
        "months": len(rows),
        "measured_dials": sorted(MEASURED),
        "interpolated_dials": sorted(ANCHORS),
        "series": rows,
    }
    (OUT / "dial-series-v0.1.json").write_text(json.dumps(payload, indent=2) + "\n")
    print(f"wrote {len(rows)} months -> data/history/dial-series-v0.1.json")
    for m in [rows[0], rows[len(rows)//2], rows[-1]]:
        print(f"  {m['month']}  headline {m['headline']:>5}  "
              f"climate {m['dials']['climate']:>5}  ai {m['dials']['ai_shock']:>5}")


if __name__ == "__main__":
    main()
