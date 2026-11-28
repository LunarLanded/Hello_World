# Method

Method version **v0.1 — draft**, tested against nine historical dates (see [Calibration](calibration.md)). Source of truth is
[`method/v0.1/rubric.yml`](https://github.com/LunarLanded/Hello_World/blob/main/method/v0.1/rubric.yml).
This page is a reading of that file; where they disagree, the file wins.

## The scale

Every dial scores **0–100, higher is worse**. Each 20-point band has a written
definition and at least one historical instance. The bands are the instrument:
a dial's score is the band whose definition the evidence satisfies, positioned
within it by the listed indicators.

If two people reading the same evidence land in different bands, the band
definition is buggy. Fix the definition; don't split the difference.

## Weights

| Dial | Weight |
| ---- | -----: |
| [Nuclear & Great-Power War](dials/nuclear.md) | 20 |
| [Climate & Earth Systems](dials/climate.md) | 15 |
| [Biological](dials/biological.md) | 10 |
| [AI & Automation Shock](dials/ai-shock.md) | 20 |
| [Democratic Integrity](dials/democratic-integrity.md) | 20 |
| [Global Coordination Capacity](dials/coordination.md) | 15 |

Headline = weighted sum **plus a peak rule**, rendered as the hand angle:

```
headline = max(weighted_mean, highest_dial − 15)   if any dial ≥ 60
         = weighted_mean                            otherwise
```

The peak rule exists because [calibration](calibration.md) showed a plain mean
ranked the Cuban Missile Crisis 4th of 9 historical dates. Catastrophe is not a
mean-field property: one dial at 88 must be able to lead the headline.

The weights are the honest arguable part, so **every reading ships a
sensitivity table** showing the headline under three alternate weightings
(nuclear-heavy, democracy-heavy, uniform). If the headline is robust across all
three, that gets said. If it isn't, the reader deserves to know the number
depends on the weights and not only on the world.

### The confidence gate

The peak rule is what lets one domain crisis lead the headline. That is right
for a real extreme and dangerous for a badly-measured one — a dial resting on a
guess wouldn't be averaged down, it would *drive the number*.

So a dial may only **trigger** the peak rule if its declared measurement
confidence is at least `medium`. A low-confidence dial still contributes to the
weighted mean in full: it counts, it moves the reading. It just cannot lead on
the strength of an estimate.

**And when a low-confidence dial would have driven the headline and was gated
out, the reading says so.** That is the whole point. It converts a measurement
gap from something hidden inside a number into a published, standing argument
that somebody should go and measure the thing properly.

Confidence is declared per dial in the indicator file. Absent, it is assumed
`medium` — a reading has to actively admit to being a guess rather than being
downgraded by omission.

## Scoring conventions

Two conventions sit alongside the bands, both produced by
[calibration](calibration.md) finding right answers reached for wrong reasons:

- **`not_yet_a_factor`** — score 0 where a domain does not yet exist at a scale
  capable of affecting any sub-index. Distinct from a low band score earned by
  good governance; the scorer enforces the difference.
- **`pre_institutional`** — where a risk is not yet legible, score physical
  proximity alone and don't penalise absent correction machinery. Covers
  ignorance, never neglect.

## Calibration

[Done for the nine discrete dates](calibration.md) — and it found one fatal bug
and three open ones. The fixed historical set is: 1962-10, 1983-11, 1991-12, 2001-09, 2008-09, 2016-11, 2020-03,
2021-01, 2022-02, and every year from 2015. Two purposes — it proves the scale
spans a real range, and it exposes rubric bugs while nobody is watching.

## Cadence

| Cadence | What happens |
| ------- | ------------ |
| Continuous | Automated ingest of everything with an API or a stable file |
| **Monthly** | Reading published: score, delta, dial breakdown, ledger entries, commentary |
| Quarterly | Method review; rubric bugs fixed; sensitivity refreshed |
| Annual | Method version bump; full historical rescore, both series published |
| On trigger | Off-cycle reading within 72 hours — see [Triggers](triggers.md) |

Monthly is deliberate. Annual is why the original slept through Cuba. Daily
would be noise.

## Integrity rules

These are easy to erode quietly, so they are written down:

1. **The rubric is public and versioned.** Every score change is a commit.
2. **A hostile analyst applying it to the same data gets the same number.** The
   commentary may be as sharp as it can defend. The rubric may not be. A rubric
   tuned to reach a predetermined conclusion cannot detect improvement — and one
   that cannot detect improvement cannot detect deterioration either. It just
   reports the author's priors at rising volume, which is precisely how the
   original lost its weight.
3. **A standing adversarial reviewer** argues each reading is too high, and
   their dissent publishes alongside it. Panel disagreement publishes as a
   spread, not a laundered consensus.
4. **Raw pulls are archived** with timestamp and hash, so readings stay
   reproducible after upstream sources change or vanish.
5. **Corrections are [ledger](ledger.md) entries, not silent edits.**
