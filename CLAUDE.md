# CLAUDE.md

Guidance for Claude Code (claude.ai/code), and for any contributor, working in
this repository. For what the project is and where it stands, read
`README.md` first; for the design argument, `plan/successor-clock.md`.

## Ground rules

- **The project is called Hello_World**, and so is the repo. The name is final.
  "Hard Deck" was a rejected candidate and survives only in the candidate table
  in `plan/successor-clock.md` §3. Don't reintroduce it, and don't edit that
  table: it is the record of what the choice was weighed against.
- **`plan/` is a historical record.** §11 still describes a MkDocs/gh-pages
  site that was later removed; leave it as written. There is no site build:
  `docs/` is plain markdown read on GitHub. CI has no deploy job, on purpose.
- **Nothing here is a citable reading.** Method v0.1 is a draft, both readings
  (`data/indicators/2026-09.yml`, `2026-11.yml`) are `draft: true`, and 65% of
  headline weight is interpolated. The way to look at a reading is
  `tools/render.py`, or a fresh Claude Artifact built from the month's YAML.
- **Global Trade Alert data is never committed.** Its licence is internal use
  only. `.gitignore` covers its files and `check_publishable.py` fails CI if one
  appears. A new ingest handler needs an entry in
  `data/reference/redistribution.yml` before its archive can be committed.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt

python tools/score.py --month EXAMPLE      # score one month from data/indicators/
python tools/render.py --month EXAMPLE     # draw that reading into docs/assets/faces/
python tools/calibrate.py --check          # rubric's test suite (9 historical dates)
python tools/check_sources.py              # every rubric indicator triaged?
python tools/check_events.py               # hand-kept event logs valid?
python tools/check_publishable.py          # no keys, credential files, stray emails, undecided licences
python tools/check_publishable.py --go-public   # gate before making the repo public
python tools/score_series.py --check       # generated series vs its own anchors
python tools/score_series.py --residuals   # diagnostic, run by hand: mappings vs hand scores

python tools/ingest.py                     # pull + archive live sources (network)
python tools/ingest.py --only gistemp      # one handler
python tools/backfill.py --from 2015-01    # whole-file sources -> data/history/series/
python tools/backfill_ranged.py --from 2015-01   # date-filterable sources, paged by month
python tools/review_pack.py --month 2026-11   # blind evidence sheet for Phase 4 reviewers
```

There is no test framework, so **CI is the test suite**: method YAML parses,
`score.py --month EXAMPLE`, `check_sources.py`, `calibrate.py --check`,
`score_series.py --check`, `check_events.py`, `check_publishable.py`, and a
gitleaks secret scan. Ingest and backfill make network calls and are not in CI.
`--go-public` runs only in the hand-triggered `go-public.yml` workflow.

## Architecture

### The method is the source of truth, not the code

`method/v0.1/*.yml` defines the instrument: `rubric.yml` (dials, weights,
bands, aggregation), `sources.yml` (per-indicator data triage), `triggers.yml`
(pre-registered events), `reversibility.yml`. `docs/` is a reading of those
files: change one and you must change the other by hand, since nothing checks
for drift.

Method versions are directories. A v0.2 means a new directory and a full
historical rescore, never edits in place. That includes band anchors still
marked `VERIFY AT CALIBRATION`: findings about them go in a reading's
rationale until v0.2.

### Data flow

```
tools/ingest.py    → data/raw/YYYY-MM/{id}.{ext} + {id}.meta.json  (archive first)
tools/backfill.py  → data/history/series/*.json                    (whole-file sources)
tools/backfill_ranged.py → data/history/series/*_monthly.json      (date-filterable sources)
tools/score_series.py → data/history/dial-series-v0.1.json          (122 months)
tools/score.py     → one month's reading from data/indicators/YYYY-MM.yml
data/events/*.yml  ← hand-kept event logs, checked by tools/check_events.py
```

`score.py` is the **only** thing that computes a headline; `score_series.py`
and `calibrate.py` import `composite()` from it. `render.py` takes a
`build_reading()` dict and draws it as inline SVG; it never scores. It shows
no delta or trend until there are two consecutive months, and says so in text
rather than inventing a number.

### The headline is not a weighted mean

Both rules exist because calibration found the plain mean broken. Don't
simplify them away.

1. **Peak rule.** `max(weighted_mean, highest_dial − 15)` when any dial ≥ 60.
   Without it the Cuban Missile Crisis ranks 4th of 9 historical dates.
2. **Confidence gate.** Only a dial with confidence ≥ `medium` can trigger the
   peak rule. Low-confidence dials still count in the mean. When a gated dial
   would have driven the headline, the reading must say so.

### Scoring conventions that look like edge cases and aren't

- `band: null` is the `not_yet_a_factor` convention (a domain that doesn't
  exist yet, e.g. AI before 2016) and must score 0. Zero-by-absence and
  low-score-by-good-governance are different facts.
- `pre_institutional`: where a risk isn't yet legible, score physical
  proximity alone. The exemption covers ignorance, never neglect.
- Every dial-month in the series is labelled `measured`, `hand-scored` or
  `interpolated`. Interpolated is judgement stretched across time and is
  marked low confidence.

## Working rules

**Validate response bodies, never status codes.** Two endpoints here returned
HTTP 200 with no data (BLS with an exhausted quota; a Census soft-404 serving
HTML as `.xlsx`). Every handler asserts on body shape; `assert_not_html()` is
the guard. A failing handler records the failure and doesn't abort the run: a
visible hole beats a stale value.

**The CI checks encode findings, not preferences.** If `calibrate.py --check`
or `score_series.py --check` starts failing, a change has probably
reintroduced a bug already diagnosed once. Read `docs/calibration.md` and
`docs/series.md` before "fixing" the check.

**Test a series on the months nobody chose before wiring it into a dial.**
Every sub-index series collected so far has been checked this way and kept as
context rather than wired in; `docs/series.md` records each one and why. The
pattern that survives is *band chosen by judgement, position within band by
data*. Don't tune a coefficient to erase a residual trend: the climate
residuals were an unmeasured policy signal, fixed by declaring a separate
judgement term.

**Prefer bounded measures.** Counts against a moving frontier collapse when the
frontier moves (use the Herfindahl index for concentration). Sources that
catalogue retrospectively (Epoch, the AI Incident Database) under-fill recent
months: mark those points `provisional`.

**Fixed rules are versioned, not edited.** Word rules and watchlists in
`data/reference/` and the event logs were fixed before counting; change one
only as a new dated version. Event-log direction is fixed by event *type* in
`check_events.py`, never per entry.

**Source quirks worth knowing before touching a handler** (details in
`method/v0.1/sources.yml` and `docs/sources.md`): Congress.gov rejects
Python's default User-Agent; the WTO API body is Latin-1 and `max` truncates
silently, so check against `/data_count`; WHO FluNet must be fetched a year
per request; use METR v1.1 rows only; V-Dem and FAS releases re-estimate all
history, so never splice releases; the WHO Disease Outbreak News endpoint is
undocumented; the Anthropic Economic Index and AI Incident Database archive
extracts with pinned hashes because the files exceed GitHub's limit.

**The rubric must be reproducible by a hostile analyst.** Commentary may be as
sharp as it can defend; the rubric may not. A rubric tuned to reach a
conclusion can't detect improvement, and so can't detect deterioration either.

## Open state

`README.md` carries the phase table and feed status; `docs/sources.md` and
`docs/series.md` carry the detail. Phase 4 (outside review) is set up in
`review/phase4/`. Before going public: confirm or replace the draft band
judgements, and settle the WTO licence entries in `redistribution.yml`.
