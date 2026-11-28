# Hello_World

*A successor to the Doomsday Clock.* The name is settled and it is the repo's
own — see `plan/successor-clock.md` §3 for the candidates it was chosen over.

A versioned, auditable civilizational-risk index covering nuclear and
great-power war, climate, biological risk, AI and automation shock, democratic
integrity, and global coordination capacity.

**Private while the method is drafted.** Nothing here is published yet, and the
method is not finished — do not cite a reading from this repo.

## The one-paragraph version

The Doomsday Clock is under-engineered for the job it is now asked to do: one
reading a year, no published rubric, a one-way ratchet that has run out of
room, and a metaphor built for thermonuclear exchange being stretched over
slow, partially-reversible failures. This project redefines midnight as **the
loss of the capacity to correct course** rather than extinction, which makes
those failures commensurable with the old ones, and rebuilds the instrument
around a public rubric, monthly cadence, pre-registered triggers, and a
reversibility ledger.

Full argument and build plan: [`plan/successor-clock.md`](plan/successor-clock.md).

## Status

Phase 2 — data. Method is complete and calibrated. Twenty-nine ingest handlers are
wired with raw archiving and **twenty-seven of them return observations**; twenty-five
historical series are backfilled, twenty from files carrying their whole history,
four reconstructed from date-filtered queries and one from Congress.gov's
complete resolution lists. Six handlers are key-gated, and they are in
different states:

- `bls_labour` **works** — run against the live API on 2026-09-13, all five
  series IDs confirmed, 638 observations.
- `wto_imports` and `wto_tariffs` **work** — WTO Timeseries API, run on
  2026-10-05. Context for `trade_regime` only: the tariff measure cannot see
  tariffs imposed outside the WTO schedule, and the import values fail the
  anchor test (see [`docs/series.md`](docs/series.md)).
- `acled_conflict` **is blocked and will stay blocked.** It mints a valid token
  and is refused at the read endpoint, because ACLED's API is a membership-tier
  feature this account's Open tier does not include. Not a bug; an access
  request. Its query has still never been validated.
- `congress_impeach` **works** — run on 2026-10-02 against every House
  resolution since 2015; 85 impeachment resolutions, sorted by who they name
  and how far they got. Context, not a dial input — see `docs/series.md`.
- `gta` (Global Trade Alert) **has its key and a complete 2021-2026 history.**
  The account counts every record against 1,000 a day, so most months were
  counted rather than downloaded (six spot-check months downloaded whole all
  agree), and it fails the anchor test (`docs/series.md`). The key sees nothing announced after
  2026-04-13, though GTA itself is still publishing — see `trade_regime` in `method/v0.1/sources.yml`. Its data is
  licensed for internal use only, so none of it is in this repo: it stays on
  the machine that pulled it (and in the private archive of the old history).

`ucdp_ged` and `ucdp_prio` used to wait on a UCDP token that is not
self-service. They now read UCDP's public file downloads, need no key, and
first returned data on 2026-09-23. UCDP is the declared *primary* for
`nuclear_power_conflicts`; its data reaches the ingest log but not yet the dial.

See `.env.example` and [`docs/sources.md`](docs/sources.md). Still outstanding:
per-month API paging for the point-in-time sources. A first
reading has now been scored — `data/indicators/2026-09.yml`, headline 62.7 —
and a second, `data/indicators/2026-11.yml`, headline 63.5, which moves only
the two data-positioned dials (climate, ai_shock) and carries the four
judgement dials forward after checking each against its written triggers.
Both are marked `draft`; the November judgements are unreviewed.

`tools/render.py` now renders that reading as the face plan §4 describes: one
hand on a clock (0 = noon, 100 = midnight), six dial gauges beneath it, and an
embeddable badge — see [`docs/index.md`](docs/index.md). The delta and 12-month
trend arrow are wired but idle: this is the first reading, so there is no prior
month and no headline history yet for either to say anything real, and the face
says so in place of a number rather than fake one.

| Phase | State |
| ----- | ----- |
| 0 — Frame: name, midnight definition, dials, weights | done |
| 1 — Method: rubric bands, anchors, historical calibration | done |
| 2 — Data: ingest, score, backfill 2015→present | 29 handlers (27 returning data, GTA history complete but its monthly pull empty past April 2026, 1 blocked on ACLED tier); 122-month dial series; 65% of weight still interpolated |
| 3 — Face: SVG render, embeds | first pass done: headline clock + six dial gauges + embed badge render from the one reading that exists; delta and trend have no second month yet to compute from |
| 4 — Adversarial review | started 2026-11-28: review pack for 2026-11 in [`review/phase4/`](review/phase4/README.md); no readers recruited yet |
| 5 — Launch | not started |

## Layout

```
plan/      the design document — read this first
method/    versioned rubric and pre-registered triggers (the instrument)
data/      indicator readings, archived raw pulls, backfilled history
tools/     ingest → score → render
review/    Phase 4 adversarial review: reviewer pack and findings
docs/      plain-markdown reference docs, read directly on GitHub
```

## Local development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python tools/score.py --month 2026-09     # compute a reading
python tools/calibrate.py --check         # run the rubric's test suite
python tools/check_sources.py             # every indicator triaged?
python tools/check_events.py              # hand-kept event logs valid?
python tools/ingest.py                    # pull + archive live sources
python tools/backfill.py --from 2015-01   # rebuild the whole-file series
python tools/backfill_ranged.py --from 2015-01  # page the date-filterable ones
python tools/score_series.py --check      # series vs its own calibration
```

## Method integrity

The rules that make this an instrument rather than an opinion, kept here
because they are easy to erode quietly:

1. **The rubric is public and versioned.** Every score change is a commit.
2. **A hostile analyst applying it to the same data must get the same number.**
   The commentary may be as sharp as it can defend; the rubric may not be.
3. **Triggers are pre-registered** in `method/*/triggers.yml`, before the events
   they would score.
4. **Every reading ships a sensitivity table** showing how the headline moves
   under alternate weightings.
5. **Raw pulls are archived** under `data/raw/` so readings stay reproducible
   after upstream sources change or vanish.
6. **Corrections are ledger entries, not silent edits.**
