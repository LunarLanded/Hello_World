# Hello_World

**A monthly civilizational-risk index, built as a successor to the Doomsday Clock.**

## Latest reading: November 2026 — 63.9 out of 100

> **Draft. Not reviewed. Do not cite.** This reading's judgements were drafted
> from public sources and have not yet been confirmed by the project's author
> or checked by outside reviewers. The method is a v0.1 draft, and about 65%
> of the headline's weight still rests on estimates rather than measured data.

<img src="docs/assets/faces/2026-11.svg" alt="Hello_World November 2026 reading: headline 63.9 out of 100. Nuclear and great-power war 74; climate and Earth systems 70.9; biological 59; AI and automation shock 51.6 (low confidence); democratic integrity 64; global coordination capacity 63. Draft reading, not reviewed.">

| Dial | Weight | Score | Band |
| ---- | -----: | ----: | ---- |
| Nuclear & great-power war | 20 | 74 | 60–79 |
| Climate & Earth systems | 15 | 70.9 | 60–79 |
| Biological | 10 | 59 | 40–59 |
| AI & automation shock | 20 | 51.6 | 40–59 (low confidence) |
| Democratic integrity | 20 | 64 | 60–79 |
| Global coordination capacity | 15 | 63 | 60–79 |

The previous reading was September 2026, at 62.7 (there was no October
reading). Full reasons and sources for every score are in
[`data/indicators/2026-11.yml`](data/indicators/2026-11.yml); the face above is
drawn by `python tools/render.py --month 2026-11` and never edited by hand.
More on how to read it: [`docs/index.md`](docs/index.md).

## What this is

The Doomsday Clock moves once a year, does not publish how it is scored, has
only ever moved toward midnight, and was designed around nuclear war. Hello_World
keeps the clock face but changes three things:

- **Midnight means something different.** Not extinction, but *the loss of the
  capacity to correct course*. That lets slow, partly reversible failures, such
  as runaway warming or an election that no longer changes who governs, sit on
  the same scale as sudden ones.
- **The rules are written down.** Six areas ("dials") are each scored 0–100
  against a public rulebook, and combined into one headline. The aim is that a
  hostile critic, given the same rules and the same data, gets the same number.
- **It is monthly and pre-committed.** Readings come every month, events that
  force an immediate re-reading are listed in advance, and every change is
  recorded with its reason.

The full argument and build plan is
[`plan/successor-clock.md`](plan/successor-clock.md). A shorter case is in
[`docs/why.md`](docs/why.md).

## Where to start reading

| If you want… | Read |
| ------------ | ---- |
| The idea in a few minutes | [`docs/why.md`](docs/why.md) |
| How a score is worked out | [`docs/method.md`](docs/method.md) |
| What each of the six dials measures | [`docs/dials/index.md`](docs/dials/index.md) |
| Whether the rules give sensible answers for past crises | [`docs/calibration.md`](docs/calibration.md) |
| Where the data comes from | [`docs/sources.md`](docs/sources.md) |
| The ten-year history, and what the data can and can't show | [`docs/series.md`](docs/series.md) |
| Events that force an immediate re-reading | [`docs/triggers.md`](docs/triggers.md) |
| A printable overview | [`docs/summary/hello-world-executive-summary.pdf`](docs/summary/hello-world-executive-summary.pdf) (as of October 2026) |

## Where the project stands

| Phase | State |
| ----- | ----- |
| 0 — Frame: name, what midnight means, dials, weights | done |
| 1 — Method: scoring bands, historical test dates | done for v0.1 (nine historical dates scored; see `docs/calibration.md`) |
| 2 — Data: collect, score, rebuild 2015 to now | in progress: 29 of 32 data feeds return data; 125 months of dial history; 65% of headline weight still estimated |
| 3 — Face: the clock image | first version done; the month-on-month change and trend arrow wait for two consecutive months |
| 4 — Outside review | started 2026-11-28 with a review pack for November 2026 ([`review/phase4/`](review/phase4/README.md)); no reviewers yet |
| 5 — Launch | not started |

Two readings exist: September 2026 (62.7) and November 2026 (63.9). Both are
drafts. November updated the two dials that move with data (climate and AI)
and carried the other four forward after checking each against its listed
triggers. On 16 December those two dials were moved again to November's own
data, which was not out when the reading was first scored on 20 November:
63.5 became 63.9.

A few data feeds are worth knowing about:

- **ACLED** (conflict events) is blocked: the account's membership level does
  not include access to its data service.
- **Global Trade Alert** is used for one indicator, but its licence is for
  internal use only. None of its data is in this repository, and no reading
  built on it can be published without its permission.
- **H5N1 human cases** (Our World in Data) stopped updating after July 2026.
  The stall is upstream: Our World in Data copies the figures from a US CDC
  chart, and CDC stopped updating it in July, six months after the US left
  WHO. WHO itself still publishes, so a new feed (`who_wpro_h5n1`) now reads
  WHO's running total from its weekly bird flu update. The old feed still
  fails on purpose, and its history up to July is kept; the two count
  differently and are not joined.
- **UCDP** (conflict data) now reads public file downloads and works, but does
  not yet feed a dial.
- **AI and cyber attacks** are not yet scored: method v0.1 has no cyber
  measure. Two new feeds collect the evidence for adding one in v0.2: the
  official list of software flaws, counting those credited to AI finders
  (about 2,100 in 2026 against 149 in 2025), and the US government's list
  of flaws attackers are using. A hand-kept log records reported attacks
  that used AI. See "AI and cyber" in [`docs/series.md`](docs/series.md).

The full feed-by-feed picture is in [`docs/sources.md`](docs/sources.md). Most
series that have been collected turned out *not* to be safe to wire straight
into a dial; [`docs/series.md`](docs/series.md) explains why for each one.

## How the repository is laid out

```
plan/      the design document and source research
method/    the rulebook, versioned (method/v0.1/): dials, weights, bands, triggers
data/      monthly readings, archived source pulls, history, hand-kept event logs
tools/     scripts that collect data, score a month, and draw the clock
review/    outside review: the reviewer pack and what reviewers find
docs/      plain-markdown reference pages, read directly on GitHub
```

The rulebook in `method/` is the source of truth. The pages in `docs/` explain
it; where they disagree, `method/` wins.

## Running it yourself

Needs Python 3.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python tools/score.py --month 2026-11     # score one month
python tools/render.py --month 2026-11    # draw that month's clock
python tools/calibrate.py --check         # re-score the historical test dates
python tools/check_sources.py             # every indicator has a data plan?
python tools/check_events.py              # hand-kept event logs valid?
python tools/score_series.py --check      # history consistent with its anchors?
```

Collecting fresh data needs network access, and a few sources need free API
keys (see [`.env.example`](.env.example)):

```bash
python tools/ingest.py                          # pull and archive this month's sources
python tools/backfill.py --from 2015-01         # rebuild history from whole-file sources
python tools/backfill_ranged.py --from 2015-01  # rebuild history month by month
```

Every push runs the checks above (except data collection) plus a scan for
secrets and for files that must not be published; see
[`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## Ground rules

These are what make it a measurement rather than an opinion, and they are
easy to wear away quietly:

1. **The rulebook is public and versioned.** Every score change is a commit.
   A change to the rules is a new version and a full re-score, never an edit
   in place.
2. **A hostile analyst applying it to the same data must get the same number.**
   Commentary may be as sharp as it can defend; the rules may not be.
3. **Triggers are listed in advance** in `method/*/triggers.yml`, before the
   events they would score.
4. **Every reading shows how sensitive it is** to different weightings.
5. **Raw data is archived** under `data/raw/` so readings can be reproduced
   after sources change or disappear.
6. **Corrections are logged in [`docs/ledger.md`](docs/ledger.md),** not made
   silently.

## Reporting a problem

See [`SECURITY.md`](SECURITY.md) for anything that should not be here, such as
a credential or data that can't be republished. For mistakes in a reading or
the method, open an issue.
