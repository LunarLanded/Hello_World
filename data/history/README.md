# data/history/

The record from January 2015 to the present, rebuilt in Phase 2.

| Path | What it is | Made by |
| ---- | ---------- | ------- |
| `series/*.json` | one file per source series, month by month or year by year | `tools/backfill.py`, `tools/backfill_ranged.py` |
| `series/manifest.json` | what each series covers and how many points are provisional | the backfill tools |
| `dial-series-v0.1.json` | the six dials scored for every month, each month labelled `measured`, `hand-scored` or `interpolated` | `tools/score_series.py` |
| `calibration-v0.1.yml` | the nine historical test dates, scored by hand | by hand; checked by `tools/calibrate.py` |

Most series here are context, not dial inputs. `docs/series.md` explains, for
each one, what it can and cannot show and why it is or isn't wired into a dial.
