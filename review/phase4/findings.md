# Findings

One row per disagreement. A finding is closed only when it says what was
done: a method change for v0.2 (never an in-place edit to `method/v0.1/`), a
`docs/ledger.md` correction, or a written reason it stands.

**Cause** is one of:

- `rubric-ambiguous`: the band text let two careful readers go different ways
- `rubric-silent`: the rubric doesn't say how to do the step at all
- `evidence-missing`: the reader used something material we didn't
- `evidence-wrong`: a fact on our sheet is wrong, weak or one-sided
- `judgement`: the rules were clear and we still disagree; publish both
- `reader-error`: the reader misapplied a clear rule (say how you know)

| # | Date | Reader | Dial | Ours | Theirs | Cause | What happened | Status |
| - | ---- | ------ | ---- | ---- | ------ | ----- | ------------- | ------ |
| P1 | 2026-11-28 | pre-review | climate | 69.3 | — | rubric-silent | Position within 60-79 uses GISTEMP endpoints 1.0°C and 1.5°C stated only in the reading's rationale, not in `rubric.yml`. A reader holding only the rubric can choose the band but not the number. | open, candidate for v0.2 |
| P2 | 2026-11-28 | pre-review | ai_shock | 51.0 | — | rubric-silent | Position within 40-59 comes from `ai_score()` in `tools/score_series.py` (frontier compute plus a concentration term). The rubric doesn't state the formula, so reproducing it needs the code. | open, candidate for v0.2 |
