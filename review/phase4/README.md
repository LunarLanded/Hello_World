# Phase 4 — Adversarial review

What `plan/successor-clock.md` Phase 4 and §9 ask for, turned into steps.

> **Three to five outside readers, including at least one who disagrees with
> you politically and at least one methodologist. Give them the rubric and the
> data and ask them to reproduce a reading. Whatever they can't reproduce is a
> bug. Fix it before launch.** (plan, Phase 4)

The question being tested is integrity rule 2 (`docs/method.md`): *a hostile
analyst applying the rubric to the same data gets the same number.* Agreement
with us is not the goal. A reader who reaches our number for different reasons
has found a bug too.

## Status

| | |
| - | - |
| Month under review | **2026-11** (headline 63.5, `draft: true`) |
| Readers | none recruited yet |
| Standing critic (plan §9) | none named yet |
| Started | 2026-11-28 |

Before sending the pack out, the author should confirm the 2026-11 band
judgements as their own and drop `draft: true`. Otherwise the readers are
checking a draft Claude wrote, not the author's reading.

## What's in this folder

| File | Who it's for | What it is |
| ---- | ------------ | ---------- |
| `reviewer-guide.md` | readers | what to do, in order, and the rules |
| `score-sheet.md` | readers | blank sheet, one copy per reader |
| `evidence-2026-11.md` | readers | the month's evidence with our scores removed (`python tools/review_pack.py --month 2026-11`) |
| `findings.md` | us | every disagreement, its cause, and what was done |

Also sent to readers: `method/v0.1/rubric.yml`, `docs/method.md`,
`docs/calibration.md`. On request: the archived files in `data/raw/2026-11/`.

## Steps

1. **Recruit** three to five readers. At least one politically opposed to the
   author, at least one methodologist. Record each in the table below with
   which role they fill. Pay them if possible (plan §9).
2. **Name a standing critic.** May be one of the readers. Their job, every
   month from now on, is to argue the reading is too high. Their dissent is
   published with it.
3. **Send the pack**: the guide, a blank score sheet, the evidence sheet and
   the rubric. Do **not** send `data/indicators/2026-11.yml`, the README, or any
   rendered face: they carry our number.
4. **Readers score independently** and return the sheet. No conferring
   between readers before sheets are in, so the spread is real.
5. **Reveal.** Send each reader our reading only after their sheet is in.
   Ask whether anything in our rationale changes their view, and record that
   separately from their blind score.
6. **Log** every gap in `findings.md` (rule for what counts is below).
7. **Fix and record.** A fix to band text, weights or rules is a method change:
   per CLAUDE.md that is a new `method/v0.2/` and a full rescore, never an
   in-place edit. A wrong fact in a reading is a `docs/ledger.md` correction.
8. **Publish the spread**, not an averaged consensus (plan §9): each reader's
   headline beside ours.

### What counts as a disagreement

- **Different band** on any dial: always a finding. The rubric's own header
  says this means the band definition is buggy. Fix the definition, don't
  split the difference.
- **Same band, more than 5 points apart**: a finding. Position within a band
  is meant to come from data or a stated rule, so a wide gap means the rule
  isn't written down where the reader can find it.
- **Same score, different reasons**: a finding.
- **Different confidence** where it changes whether the peak rule fires: a
  finding.

## Readers

| Reader | Role (opposed / methodologist / other) | Sent | Sheet back | Revealed |
| ------ | -------------------------------------- | ---- | ---------- | -------- |
| | | | | |

## Gaps we already know about

Checked before sending, so readers aren't spent finding them. Each is logged
in `findings.md` as a pre-review entry.

- Climate's position within its band uses endpoints of 1.0°C and 1.5°C that
  are written in the reading, not in `rubric.yml`. A reader with only the
  rubric can pick the band but not the number.
- ai_shock's position comes from `ai_score()` in `tools/score_series.py`, not
  from rubric text. Same problem, and the reader needs the code to reproduce it.
