#!/usr/bin/env python3
"""Compute a Hello_World reading from a rubric and a month's indicator file.

This is the ONLY scorer. Nothing else computes a headline number — if a figure
appears on the site, it came from here, from files committed to this repo.

    python tools/score.py --month 2026-09
    python tools/score.py --month 2026-09 --json build/readings/2026-09.json

Output carries the composite, the per-dial breakdown, the delta against the
previous month, and the sensitivity table across alternate weightings. The
sensitivity table is not optional: a headline that is an artefact of the
weights rather than of the world is a fact the reader is owed (plan §6).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
INDICATORS = ROOT / "data" / "indicators"


def load_rubric(version: str) -> dict:
    return yaml.safe_load((ROOT / "method" / f"v{version}" / "rubric.yml").read_text())


def load_month(month: str) -> dict:
    path = INDICATORS / f"{month}.yml"
    if not path.exists():
        sys.exit(f"no indicator file for {month} at {path.relative_to(ROOT)}")
    return yaml.safe_load(path.read_text())


def composite(
    dial_scores: dict[str, float],
    weights: dict[str, float],
    aggregation: dict | None = None,
    confidence: dict[str, str] | None = None,
) -> float:
    """The headline reading.

    Weighted mean, normalised by total weight so alternate weightings that don't
    sum to exactly 100 stay comparable — then the peak rule, gated on confidence.

    The peak rule exists because calibration showed the mean alone ranks the
    Cuban Missile Crisis 4th of 9 historical dates: one dial at 88 diluted by
    five quiet ones. Above the threshold a single domain crisis leads the
    headline.

    The confidence gate exists because that same leverage is dangerous applied
    to a badly-measured dial. A low-confidence dial counts toward the mean in
    full, but may not solo-drive the reading. See peak_gated_out() for surfacing
    when the gate actually bites — a silently gated dial would be as dishonest
    as an ungated guess.
    """
    total = sum(weights.values())
    mean = sum(dial_scores[d] * w for d, w in weights.items()) / total
    if not aggregation:
        return mean
    peak_dial = _eligible_peak(dial_scores, aggregation, confidence)
    if peak_dial is None:
        return mean
    peak = dial_scores[peak_dial]
    if peak < aggregation.get("peak_threshold", 101):
        return mean
    return float(max(mean, peak - aggregation.get("peak_margin", 0)))


def _eligible_peak(
    dial_scores: dict[str, float],
    aggregation: dict,
    confidence: dict[str, str] | None,
) -> str | None:
    """Highest-scoring dial that is confident enough to trigger the peak rule."""
    order = aggregation.get("confidence_order", ["low", "medium", "high"])
    required = aggregation.get("peak_requires_confidence")
    confidence = confidence or {}

    def eligible(dial: str) -> bool:
        if not required:
            return True
        # Absent confidence is assumed `medium`: a reading must actively admit
        # to being a guess, rather than being downgraded by omission.
        declared = confidence.get(dial, "medium")
        if declared not in order or required not in order:
            return True
        return order.index(declared) >= order.index(required)

    candidates = [d for d in dial_scores if eligible(d)]
    return max(candidates, key=lambda d: dial_scores[d]) if candidates else None


def position_in_band(band: list[int], value: float, lo: float, hi: float) -> float:
    """Place a measurement inside a band a person already chose.

    The band is judgement: it encodes which of the rubric's written definitions
    the evidence satisfies. The measurement only says where inside that band the
    month sits, by linear position between `lo` and `hi`.

    This is the pattern that survived the paged-series experiment. Driving a dial
    directly from one measured sub-index looked fine against every calibration
    anchor and then claimed May 2020 belonged in band 80-100 — "elections no
    longer transmit preference" — on the strength of protest-policing incidents.
    Bounding the measurement inside a chosen band makes that failure
    structurally impossible: a spike can move press freedom to the top of 40-59,
    never into 80-100. See docs/series.md.
    """
    if hi <= lo:
        raise ValueError(f"degenerate range lo={lo} hi={hi}")
    frac = max(0.0, min(1.0, (value - lo) / (hi - lo)))
    return band[0] + frac * (band[1] - band[0])


def peak_gated_out(
    dial_scores: dict[str, float],
    aggregation: dict | None,
    confidence: dict[str, str] | None,
) -> str | None:
    """The dial that would have driven the headline but was gated for low
    confidence — or None. Published with the reading: an unmeasured risk that
    quietly fails to move the number is exactly the failure this index exists
    to avoid."""
    if not aggregation or not aggregation.get("peak_requires_confidence"):
        return None
    true_peak = max(dial_scores, key=lambda d: dial_scores[d])
    if _eligible_peak(dial_scores, aggregation, confidence) == true_peak:
        return None
    if dial_scores[true_peak] < aggregation.get("peak_threshold", 101):
        return None
    return true_peak


def previous_month(month: str) -> str | None:
    """Previous YYYY-MM, or None if `month` isn't a calendar month.

    Non-calendar labels are legitimate — EXAMPLE.yml is one — and they simply
    have no prior month to take a delta against.
    """
    try:
        year, mon = (int(part) for part in month.split("-"))
    except ValueError:
        return None
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


def validate(data: dict, rubric: dict) -> list[str]:
    """Structural checks only. The rubric bands are the real check and they are
    applied by a person; this catches typos and drift, not bad judgement."""
    problems = []
    expected = set(rubric["weights"])
    got = set(data.get("dials", {}))
    for missing in sorted(expected - got):
        problems.append(f"dial missing from indicator file: {missing}")
    for extra in sorted(got - expected):
        problems.append(f"dial not in rubric: {extra}")
    for name, dial in data.get("dials", {}).items():
        score = dial.get("score")
        if not isinstance(score, (int, float)) or not 0 <= score <= 100:
            problems.append(f"{name}: score must be 0-100, got {score!r}")
        if not dial.get("rationale"):
            problems.append(f"{name}: rationale is required — an unexplained score is a vibe")
        band = dial.get("band")
        if band is None and score != 0:
            # A null band means the not_yet_a_factor convention, which is only
            # ever a 0. Any other score means a band was forgotten.
            problems.append(
                f"{name}: null band is the not_yet_a_factor convention and must "
                f"score 0, got {score}"
            )
        if band and isinstance(score, (int, float)) and not band[0] <= score <= band[1]:
            problems.append(f"{name}: score {score} outside its declared band {band}")
    return problems


def build_reading(month: str, rubric: dict) -> dict:
    data = load_month(month)

    problems = validate(data, rubric)
    if problems:
        sys.exit("indicator file failed validation:\n  " + "\n  ".join(problems))

    scores = {name: dial["score"] for name, dial in data["dials"].items()}
    conf = {name: dial["confidence"] for name, dial in data["dials"].items()
            if dial.get("confidence")}
    agg = rubric.get("headline_aggregation")
    headline = composite(scores, rubric["weights"], agg, conf)
    mean_only = composite(scores, rubric["weights"])
    gated = peak_gated_out(scores, agg, conf)

    prior = previous_month(month)
    prior_path = INDICATORS / f"{prior}.yml" if prior else None
    delta = None
    if prior_path and prior_path.exists():
        prior_data = yaml.safe_load(prior_path.read_text())
        prior_scores = {n: d["score"] for n, d in prior_data["dials"].items()}
        if set(prior_scores) == set(rubric["weights"]):
            prior_conf = {n: d["confidence"] for n, d in prior_data["dials"].items()
                          if d.get("confidence")}
            delta = headline - composite(
                prior_scores, rubric["weights"], agg, prior_conf)

    return {
        "month": month,
        "method_version": rubric["version"],
        "method_status": rubric.get("status", "unknown"),
        "headline": round(headline, 1),
        "delta": None if delta is None else round(delta, 1),
        "dials": {
            name: {
                "score": dial["score"],
                "weight": rubric["weights"][name],
                "label": rubric["dials"][name]["label"],
                "band": dial.get("band"),
                # Same default as _eligible_peak: a reading must actively admit
                # to being a guess, rather than being downgraded by omission.
                "confidence": dial.get("confidence", "medium"),
                "rationale": dial["rationale"],
                "evidence": dial.get("evidence", []),
            }
            for name, dial in data["dials"].items()
        },
        "weighted_mean": round(mean_only, 1),
        "peak_rule_fired": headline > mean_only + 1e-9,
        "peak_gated_out": gated,
        "confidence": conf,
        "sensitivity": {
            label: round(composite(scores, w, agg, conf), 1)
            for label, w in rubric.get("sensitivity_weightings", {}).items()
        },
        "synthetic": bool(data.get("synthetic")),
        "draft": bool(data.get("draft")),
    }


def render_text(reading: dict) -> str:
    lines = []
    if reading["synthetic"]:
        lines.append("*** SYNTHETIC DATA — NOT A READING ***\n")
    # A draft is real evidence that no one has checked yet. It has to announce
    # itself for the same reason a gated dial does: a caveat the output does not
    # carry is a caveat the reader does not get.
    if reading["draft"]:
        lines.append("*** DRAFT — NOT REVIEWED. Band judgements unconfirmed. ***\n")
    delta = reading["delta"]
    move = "no prior month" if delta is None else f"{delta:+.1f} since previous month"
    lines.append(f"{reading['month']}  headline {reading['headline']}  ({move})")
    if reading.get("peak_rule_fired"):
        lines.append(f"  peak rule fired — weighted mean alone was {reading['weighted_mean']}")
    if reading.get("peak_gated_out"):
        g = reading["peak_gated_out"]
        lines.append(
            f"  !! {g} scored highest ({reading['dials'][g]['score']}) but is "
            f"low-confidence — GATED OUT of the peak rule, not reflected in the headline"
        )
    lines.append(f"method v{reading['method_version']} [{reading['method_status']}]")
    lines.append("")
    width = max(len(d["label"]) for d in reading["dials"].values())
    for dial in reading["dials"].values():
        bar = "#" * int(dial["score"] / 2.5)
        lines.append(f"  {dial['label']:<{width}}  {dial['score']:>3}  (w{dial['weight']:>5})  {bar}")
    lines.append("")
    lines.append("  sensitivity:")
    for label, value in reading["sensitivity"].items():
        lines.append(f"    {label:<18} {value}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM")
    parser.add_argument("--method", default="0.1", help="method version (default 0.1)")
    parser.add_argument("--json", type=Path, help="also write the reading as JSON here")
    args = parser.parse_args()

    reading = build_reading(args.month, load_rubric(args.method))
    print(render_text(reading))

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(reading, indent=2) + "\n")
        print(f"\nwrote {args.json}")


if __name__ == "__main__":
    main()
