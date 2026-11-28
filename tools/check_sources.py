#!/usr/bin/env python3
"""Assert every rubric indicator has been triaged in sources.yml.

    python tools/check_sources.py

The point is to make untriaged indicators impossible to add quietly. An
indicator with no source assessment is an indicator that silently stops being
collected in month four, which is the documented way this project dies
(plan §12). Adding one to rubric.yml now fails the build until it carries a
tier in sources.yml.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def rubric_indicator_ids(rubric: dict) -> set[str]:
    found = set()

    def walk(node: dict) -> None:
        for ind in node.get("indicators", []) or []:
            if ind.get("id"):
                found.add(ind["id"])
        for sub in (node.get("sub_indices") or {}).values():
            if isinstance(sub, dict):
                walk(sub)

    for dial in rubric["dials"].values():
        walk(dial)
    return found


def main() -> None:
    rubric = yaml.safe_load((ROOT / "method/v0.1/rubric.yml").read_text())
    sources = yaml.safe_load((ROOT / "method/v0.1/sources.yml").read_text())

    triaged = {s["id"] for s in sources["indicators"]}
    declared = rubric_indicator_ids(rubric)
    missing = sorted(declared - triaged)

    valid_tiers = {"A", "B", "C", "D"}
    bad_tier = sorted(s["id"] for s in sources["indicators"]
                      if s.get("tier") not in valid_tiers)

    # A tier-D indicator on a monthly cadence is the failure mode the triage
    # exists to catch; it must be cut or downgraded, not merely noted.
    unresolved = sorted(
        s["id"] for s in sources["indicators"]
        if s.get("tier") == "D" and not s.get("recommendation")
    )

    problems = []
    if missing:
        problems.append(f"rubric indicators with no triage entry: {missing}")
    if bad_tier:
        problems.append(f"entries with an invalid tier: {bad_tier}")
    if unresolved:
        problems.append(f"tier-D entries with no recommendation: {unresolved}")

    if problems:
        sys.exit("source triage incomplete:\n  " + "\n  ".join(problems))

    print(f"ok — {len(declared)} rubric indicators, all triaged "
          f"({len(triaged)} entries incl. democratic_integrity sub-indices)")


if __name__ == "__main__":
    main()
