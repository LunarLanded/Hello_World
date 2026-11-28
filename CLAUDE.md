# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

**The project is called Hello_World.** So is the repo — the name is the real
one, not a scaffold to be renamed later.

It is a civilizational-risk index, a successor to the Doomsday Clock. The design
argument lives in `plan/successor-clock.md`; read it before changing anything
structural.

"Hard Deck" was the name proposed in `plan/successor-clock.md` §3 and was not
chosen. It now survives only inside that document, deliberately: the candidate
table is the record of what the decision was weighed against. Everywhere else it
has been renamed. Don't reintroduce it, and don't "fix" the plan's candidate
table — erasing it would leave a document recommending a name the project
doesn't use, with no trace of why.

**The repo is private and nothing is published.** CI has no deploy job on
purpose — don't add one. Nothing here is a citable reading: the method is v0.1
draft and 65% of headline weight is still interpolated.

**There is no site build.** `docs/` is plain markdown, read directly on
GitHub — there used to be a MkDocs Material site and a `mkdocs build --strict`
CI check on top of it, both removed once it became clear the payoff (a public
site, embeds) was years off and the check was only ever validating its own
nav, not the method. `plan/successor-clock.md` §11 still describes the
MkDocs/gh-pages stack; leave that section as written, same as the Hard Deck
table — it's the record of what was tried, not instructions to restore. The
current way to look at a reading is a Claude Artifact built from
`data/indicators/YYYY-MM.yml`; nothing renders it automatically, so ask for a
fresh one instead of trusting an old one.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt

python tools/score.py --month EXAMPLE      # score one month from data/indicators/
python tools/render.py --month EXAMPLE     # render that reading's face into docs/assets/faces/
python tools/calibrate.py --check          # rubric's test suite (9 historical dates)
python tools/check_sources.py              # every rubric indicator triaged?
python tools/check_events.py               # hand-kept event logs valid?
python tools/check_publishable.py          # no keys, credential files, stray emails, undecided data licences
python tools/check_publishable.py --go-public   # gate before making the repo public (fails today, by design)
python tools/score_series.py --check       # generated series vs its own anchors
python tools/score_series.py --residuals   # do mapping functions match hand scores?

python tools/ingest.py                     # pull + archive live sources (network)
python tools/ingest.py --only gistemp      # one handler
python tools/backfill.py --from 2015-01    # whole-file sources -> data/history/series/
python tools/backfill_ranged.py --from 2015-01   # date-filterable sources, paged by month

python tools/review_pack.py --month 2026-11   # blind evidence sheet for Phase 4 reviewers
```

CI runs the first block and nothing else — `ingest` and both backfills make
network calls. There is no test framework, so **CI is the test suite**: method
YAML parses, `score.py --month EXAMPLE`, `check_sources.py`, `calibrate.py
--check`, `score_series.py --check`, `check_events.py`, `check_publishable.py`,
plus a gitleaks secret scan. `--go-public` is not in CI: it lives in the
hand-run `go-public.yml` workflow and is expected to fail until Global Trade
Alert data is out of the repo *and its history*, every `check` source in
`data/reference/redistribution.yml` has a confirmed licence, and commit
emails are dealt with. A new ingest handler needs an entry in that file
before its archive can be committed. Note that `--residuals` is a diagnostic
you run by hand; nothing enforces it.

## Architecture

### The method is the source of truth, not the code

`method/v0.1/*.yml` defines the instrument: `rubric.yml` (dials, weights, bands,
aggregation), `sources.yml` (per-indicator data triage), `triggers.yml`
(pre-registered events), `reversibility.yml`. `docs/` is a *reading* of those
files — change one and you must change both. There is no automated check that
catches the drift; it's caught by hand.

Method versions are directories. A v0.2 means a new directory plus a full
historical rescore, not edits in place.

### Data flow

```
tools/ingest.py    → data/raw/YYYY-MM/{id}.{ext} + {id}.meta.json  (archive first)
tools/backfill.py  → data/history/series/*.json                    (whole-file sources + UCDP history)
tools/backfill_ranged.py → data/history/series/*_monthly.json      (3 date-filterable sources)
tools/score_series.py → data/history/dial-series-v0.1.json          (122 months)
tools/score.py     → a single month's reading from data/indicators/YYYY-MM.yml
data/events/*.yml  ← hand-kept event logs (GAO ICA decisions, treaties, alliances, nuclear, WHO emergencies, AI evaluation access, AI provenance, AI governance, AI-biology, tipping literature, biosecurity), checked by tools/check_events.py
```

`score.py` is the **only** thing that computes a headline. `score_series.py` and
`calibrate.py` both import `composite()` from it rather than reimplementing.
`tools/render.py` takes a `build_reading()` dict and draws it — the clock face
plus six dial gauges plan §4 specifies — as inline SVG written into
`docs/assets/faces/`; it never scores anything itself. It has no delta or trend
arrow to draw yet: those need a second scored month and a headline history
respectively, and until then the face says so in text rather than inventing a
number.

### The headline is not a weighted mean

Two rules sit on top, and both exist because calibration found the plain mean
broken. Don't simplify them away.

1. **Peak rule.** `max(weighted_mean, highest_dial − 15)` when any dial ≥ 60.
   Without it the Cuban Missile Crisis ranks 4th of 9 historical dates, below
   February 2022 — one dial at 88 diluted by five quiet ones. Catastrophe is not
   a mean-field property.
2. **Confidence gate.** A dial may only *trigger* the peak rule if its declared
   confidence is ≥ `medium`. Low-confidence dials still count toward the mean in
   full. When a low-confidence dial would have driven the headline, the reading
   says so explicitly — a silently gated dial is as dishonest as an ungated
   guess.

### Scoring conventions that look like edge cases and aren't

- `band: null` means the `not_yet_a_factor` convention (a domain that doesn't
  exist yet, e.g. AI before 2016) and must score 0. `score.py` enforces it.
  Zero-by-absence and low-score-by-good-governance are different facts.
- `pre_institutional`: where a risk isn't yet legible, score physical proximity
  alone. The exemption covers ignorance, never neglect.
- Every dial-month in the series is labelled `measured`, `hand-scored` or
  `interpolated`. Interpolated is one person's judgement stretched across time,
  not data, and is marked low confidence accordingly.

## Working rules specific to this repo

**Validate response bodies, never status codes.** Two endpoints in this repo's
history returned HTTP 200 without returning data: the BLS API with an exhausted
quota, and a Census soft-404 serving HTML as `.xlsx`. Every ingest handler
asserts on body shape; `assert_not_html()` is the guard. A handler that fails
records the failure and does not abort the run — a visible hole beats a stale
value.

**The CI checks encode findings, not preferences.** If `calibrate.py --check` or
`score_series.py --check` starts failing, the likely cause is that a rubric or
mapping change has reintroduced a bug that was already diagnosed once. Read
`docs/calibration.md` and `docs/series.md` before "fixing" the check.

**Beware metrics denominated against a moving frontier.** A concentration metric
counting orgs within 10× of frontier compute fell 15 → 4 in one month because a
single training run moved the frontier. Use bounded measures (the Herfindahl
index) for concentration. Similarly, sources that catalogue retrospectively
(Epoch) under-fill recent months — mark those points `provisional`.

**Don't tune a coefficient to erase a residual trend.** Climate residuals
weren't noise, they were the unmeasured policy signal. The fix was declaring a
separate judgement term, not steepening the slope until it looked clean.

**One sub-index is not a dial, and four anchors are not a validation set.**
Three real monthly series for `democratic_integrity` sit in
`data/history/series/`, and that dial is still interpolated. This is a finding,
not a gap: a log mapping on press-freedom incidents reproduced both held-out
anchors within 6.6 points, then scored May 2020 at 80.6 — the band saying
elections no longer transmit preference — six months before one was certified.
Incidents track protest *policing*, not constraint on office. Before wiring any
series into a dial, apply the mapping to the months nobody chose as an anchor
and look at what it says about them. The pattern that survives is *band chosen
by judgement, position within band by data*.

The same test now exists for `coordination`: `data/history/series/
unsc_veto_rate_12mo.json` is a real, sourced trailing-12-month UN Security
Council veto count (`method/v0.1/sources.yml`, `multilateral_function`).
Fitted on two anchors and checked against the other two, it misses by 4-7
points depending on the functional form — and 2022-02 is the instructive
miss from inside the anchor set rather than outside it: only 2 recent vetoes,
among the lowest in the series, yet hand-scored 58, because that reading
weighs Council paralysis against Western alliance cohesion as a coordination
*success*. A veto count has no way to represent the thing offsetting it. Kept
as a real sub-index series, not wired into the dial — see `docs/series.md`.
A second coordination series, `unsc_split_share_12mo.json` (share of adopted
resolutions not unanimous), makes the point harder: a two-anchor fit
reproduces 2021-01 to 0.6 points, then scores 2026-08 at 99.8 against a hand
score of 63. The best held-out fit in the repo is also its worst extrapolation.
The Geopolitical Risk Index (`geopolitical_risk.json`, nuclear) fails the same
test from another direction: it counts newspaper articles, so it runs hot when
a war is new and cools as it becomes familiar — context, not a sub-index.
H5N1 case counts (`h5n1_human_cases.json`, biological) are near zero at the
dial's COVID-era peak anchors, and since the US left WHO in January 2026 a
falling count cannot tell less virus from less reporting.
WHO FluNet (`flunet_surveillance.json`) is the first biological series that
measures what its indicator names — countries still testing, for
`surveillance_capacity` — and it shows COVID as a collapse (142 → 88 countries,
2020-03 to 2020-05). It is fetched a year per request: the server times out
paging past 120,000 rows.
METR task horizons (`ai_capability_frontier.json`, via Epoch's benchmarking
hub) double every ~3.5 months, steady, and grew 8.7x from 2025-06 to 2026-04
while the compute-driven ai_shock dial moved half a point. No anchor falls
inside the data, so it cannot be tested the way the others were. Use METR v1.1
rows only — the file mixes three methods that disagree about the same models.
The Anthropic Economic Index (`ai_delegation_share.json`) is the nearest proxy
for the `human_in_loop_share` hole and does not fill it: delegation is not
absence of oversight, and it is one vendor's traffic. It has a method break at
its June 2026 release. It was the first handler not archived raw — files
exceed GitHub's 100 MB limit — so it archives an extract with commit-pinned
URLs and SHA-256s verified against Hugging Face's published hashes.
The Trade Policy Uncertainty Index (`trade_policy_uncertainty.json`) fails the
anchor test worst of all — held-out misses of 6 and 20 points, spring 2025
mapped to 399 on a 0-100 scale. It dates escalation episodes; it cannot score
them. Its workbook ReadMe is wrong, so the handler checks the index against
its own article counts.
Impeachment resolutions (`impeachment_resolutions.json`, democratic integrity)
are stored as filed / acted on / adopted by target, never one count, and
still cannot see the gap they were built for: 74 of 85 since 2015 were never
acted on whichever party filed, and 2023-12, near the high, is a majority
over-using the power. The adoptions all came under divided government, so
acted-on mostly reads which party holds the House against the president.
What they show cleanly is resolutions naming federal judges, none before 2024
and 17 since February 2025, 16 of them from the president's own party — a
`judicial_constraint` fact, not a `legislative_constraint` one. Read
outcomes from `actionCode`, not `type`, and send a User-Agent: Congress.gov
403s Python's default one.
V-Dem (`democracy_indices.json`, democratic integrity) is the rubric's named
baseline, read from V-Dem's own R package on GitHub at a pinned commit because
the website download sits behind an email form. It is annual, year-end, and
each release re-estimates all history, so never splice releases. v16 puts the
US 2025 Liberal Democracy Index at 0.571 from 0.751, the largest one-year fall
of any country that year and of the US since 1789, outside V-Dem's own
interval, with legislative constraint falling most and judicial constraint
least. It fails the anchor test (2020-03 and 2021-01 are 0.006 apart, 18
points apart by hand) and a two-anchor fit scores 2025 at 105. Context, not a
sub-index. Its disagreement with the 2026-09 reading's 58 prompted a
re-judgement on lower-court records, not on V-Dem: 64, in 60-79 (headline
61.5 to 62.7), drafted by Claude 2026-10-05 and kept by the author.
The hand-kept treaty and alliance logs (`data/events/treaty_events.yml`,
`alliance_events.yml`, coordination) fix direction by event TYPE in
`tools/check_events.py`, never per entry, and both fail the same look. Treaty
counts order the extremes but not the middle, and multiply one decision
through its responses (Russia's CFE exit becomes four events). The alliance
log, formal acts only, shows no weakening at all, because the weakening has
been speech and US force posture, which it excludes or cannot reach
(`pending`). Its one clean signal is four mutual-defence pacts outside NATO
since 2024 and none before.
The nuclear log (`data/events/nuclear_events.yml`) follows the same rules,
adds the treaty log's arms-control events to its tally rather than entering
them twice, records a reciprocal measure without counting it, and admits a
doctrine as widened only in its author's own words. It fails the same look:
2016-11 (two North Korean tests, the Iran deal taking effect) nets the same
as 2022-02, because the invasion is not a formal act and nuclear signalling
is speech. Since 2022
every eroding event is an act and every restraining one but one a statement.
The election logs (`data/events/election_admin_events.yml`,
`transfer_events.yml`, democratic integrity) follow the same rules. A
certification refusal counts only when the body fails to certify, never for a
lone dissent. Federal action (executive orders, voter-roll suits, the Fulton
County seizure) is recorded with no direction, because the rubric's hard
list does not name it; admitting it is a method decision, like force posture
in the alliance log. The transfer log covers every presidential election, plus
governor and Senate races (midterms included) by exception: only when the loser
had not conceded a week after election day.
Both fail the look in their own way. The transfer log orders 2021-01 and is
silent at every anchor between elections. The admin log counts attempts, not
outcomes: the year to 2024-08 out-counts 2021-01, and every refusal with a
confirmed outcome was certified within ten days. Everything the 2026-09 reading cites on elections is
federal, which neither log counts.
FAS warhead estimates (`warhead_inventory.json`, nuclear, via Our World in
Data) are estimates of secrets that FAS revises backwards, so each fetch
replaces the history and fetches are never spliced. The total inventory falls
through every anchor (dismantling of retired warheads) and so points the
wrong way; the military stockpile has risen 5% since its 2017 low, and 2026 is
the first year since 1974 with no state cutting. It fails the anchor test:
62 more warheads across the 45-to-68 step in 2022. FAS's 2026 India row does
not add up and is kept as published (`component_gap`). The UK and France sit
flat through announced increases: a state that stops publishing looks like a
state that stopped building. The bands above 0-19 never say which way
stockpiles are going, so the rise cannot move a reading between bands; that
is an open question noted on `warhead_inventory` in `rubric.yml` for a v0.2,
not a reason to edit the band text.
Indeed job postings (`ai_exposed_postings.json`, ai_shock) compare sectors
most and least exposed to AI, with the groups fixed from an outside exposure
measure in `data/reference/indeed_sector_exposure.yml` before any postings
figure was computed. There is no entry-level split. It fails the anchor test
inside the anchors: 101, 88, 111 across three months hand-scored with no
labour effects, and its fall from the 2022-02 peak starts nine months before
ChatGPT. It dates the tech hiring cycle and cannot attribute it.
The AI Incident Database (`ai_incidents.json`, ai_shock) is the second handler
archived as an extract (a 108 MB weekly snapshot). Its counts measure the
catalogue: anchor-era incidents were entered years late, and since 2022
incidents per year track entries per year. The MIT label "AI caused it,
unintended" is not "no human in the loop", and a count has no denominator, so
`sources.yml`'s hope that it floors the autonomy fraction does not hold. It
fails the anchor test (2021-01 above 2022-02). What survives is the mix: AI
acting alone fell from most labelled incidents to about a quarter by 2025, as
fraud and scams rose past it. The same snapshot gives election deepfakes
(`election_synthetic`), picked by a word rule in
`data/reference/aiid_election_synthetic.yml` fixed before counting; change it
only as a new dated version. All four anchors score 0 or 1, so there is
nothing to fit. It peaks in the 2024 election year, and 10 of its 18 matches
since August 2025 are Kosovo, entered by one cataloguer in June 2026.
WHO Disease Outbreak News (`disease_outbreak_bulletins.json`, biological) is
the declared source for `pandemic_potential_outbreaks`, and `who_gho` now
pages every bulletin since 2015. Pandemic-potential bulletins are picked by a
word rule from WHO's own priority list, `data/reference/
don_priority_pathogens.yml`, committed before counting. It fails the anchor
test in order: the COVID anchors have fewer bulletins than 2016-11. It counts
WHO's publishing (154 bulletins in 2015, 40 in 2025), and COVID has 11 in
total because WHO reported it in situation reports. Good for dating an
outbreak's first WHO report, not for scoring.
The WHO emergency log (`data/events/pheic_events.yml`, biological) holds
every IHR decision since 2014 on whether an event is a PHEIC, including the
14 committee meetings that declined, and fails CI if an open emergency's
latest continuation is over six months old. Polio has been a PHEIC
continuously since 2014-05-05, so "Active PHEIC" (band 60-79) holds in every
month of the series read literally; without polio, all four anchors still
have one in force, two scored in 40-59. It caught the 2026-09 reading saying
no PHEIC was active when polio and Bundibugyo Ebola (declared 2026-05-17)
both were; the sentence was corrected, and the score re-judged 55 to 59,
confirmed by the author over 60, kept below 60-79 because WHO rates global risk low.
WHO's IHR self-assessments (`ihr_self_assessment.json`, biological) are each
State Party's yearly report on its own capacities. The scores are what states
say about themselves: the mean rose in 2020, the year FluNet collapsed, and
falls 11 points at the 2018 questionnaire change for no other reason, so it
never crosses an edition. Who files is the measurement, and filing became
near-universal (194 of 195 for 2024) — except that for 2025 the US, which had
filed every year since 2010, did not. Context, not a sub-index.
Two hand-kept AI logs cover the ai_shock indicators no feed reaches.
`data/events/ai_evaluation_access_events.yml` (`evaluation_access`) fixes a
TIER by event type — binding access, binding reporting, voluntary, unbinds,
withdraws, used — and prints them apart, never summed. Binding third-party
access exists only in the EU (AI Act Article 92, usable from 2026-08-02);
every other binding duty is self-reporting, and the one US federal duty was
revoked. "Used" means the evaluator's own words that it tested a named model
before release, never a lab's. `data/events/ai_provenance_events.yml`
(`provenance_adoption`) keeps mandates apart from adoption, and reads
adoption against a fifteen-cell watchlist of (organisation, role) fixed
before searching, because a C2PA announcement count has no denominator;
change the watchlist only as a new dated version. 7 of 15 by 2026-10-05,
flat since 2024. Both logs start in 2023, so every anchor reads zero and
there is nothing to fit. Context, not sub-indices.
The AI governance log (`data/events/ai_governance_events.yml`, coordination,
`ai_governance_bindingness`) marks each watchlisted instrument binding,
non-binding or undecided; non-binding ones carry only `nonbinding_adopted`,
never counted with the binding tally. The checker prints the furthest
binding stage at each anchor: none, none, none, then in negotiation at
2022-02 (EU AI Act proposed 2021-04); in force since 2024-08-01. The Council
of Europe Convention's signatures are here, not in the treaty log, read on
the EU's and UK's own pages because coe.int is unreadable. The CCW
autonomous-weapons process is "with a view to future negotiations" in the
General Assembly's own words, so it is not counted as a negotiation.
The AI-biology log (`data/events/ai_bio_events.yml`, `ai_bio_convergence`)
splits band 60-79's "documented model uplift [...] without corresponding
screening controls" into its two halves and never nets them. An evaluation
is filed under a fixed finding in the evaluator's own words: a threshold
finding must be a developer's under its own framework, an expert-baseline
finding a public evaluator's, and a result compared only with other models
is `no_expert_comparison`, not counted. Uplift is documented from 2024-11;
screening is UK guidance (voluntary) and a US funding condition ordered
rewritten in May 2025 with no replacement found. Uplift reads zero at
every anchor; screening reads the voluntary 2010 US guidance
(`coverage.screening_at_start`, added with the biosecurity log).
The biosecurity log (`data/events/biosecurity_events.yml`,
`biosecurity_governance`) keeps the BWC and US gain-of-function funding
apart and reads screening from the AI-biology log rather than copying it.
BWC verification is a STAGE fixed by decision type and read from the UN
document's own text: none at every anchor, "under discussion" since the
Ninth Review Conference's Working Group (2022-12), which is mandated to
recommend by consensus, not to negotiate. The dormant 1994 Ad Hoc Group is
not read as a negotiation. US oversight is a STATUS (paused, review,
prohibited) with no direction fixed, federal funding only: it reads the
same at three of four anchors, and changed in 2017, 2025 and 2026. BWC
documents are read at documents.un.org: the UNODA sites refuse automated
requests.
The WTO series (`merchandise_imports_monthly.json`, `mfn_applied_tariffs.json`)
are worse. US trade-weighted MFN tariffs read 2.2-2.4% every year 2015-2025
because tariffs imposed outside the MFN schedule never enter that measure.
Monthly dollar import values miss the held-out anchors by 23 and 63 points:
they track prices and the business cycle. Import totals sum a fixed panel of
economies, because Belarus, Ukraine and Serbia stop reporting partway through.
The API body is Latin-1 and `max` truncates silently, so the handler checks
the row count against `/data_count`.
Global Trade Alert (`trade_measures_monthly.json`, `trade_regime`) is mostly
counted, not downloaded, under a records-per-day limit; six spot-check months
downloaded whole all match their counts. Its test is weak by construction:
only 2021-01 and 2022-02 fall inside it, so nothing is held out. It fails the
months nobody chose: spring 2025 maps calmer than both anchors, because Red
counts fall from 2022 to 2025 (likely GTA back-filling old years, which the
series cannot separate from change), a January spike sits under the 2021-01
anchor, and a count gives a universal tariff the weight of a small subsidy.
Months past the key's April 2026 data end are holes, never zeros.

The tipping-element log (`data/events/tipping_literature.yml`, climate) is
a list of papers, because the bands ask what the literature says. Which
papers is fixed by `data/reference/tipping_literature_search.yml` and found
by `tools/tipping_search.py` (Crossref, network, not CI); every candidate is
an entry or excluded with a reason, and the checker fails on a DOI read
twice. Change the rule only as a new version and a rerun. Europe PMC was
dropped: it lacks Nature Climate Change and the AGU journals. It orders the
anchors (first observation-based warning 2021-05) but can only accumulate,
so it records `no_signal` papers and what they dispute: since 2023 they
outnumber new warnings 10 to 5. `scope: sector` keeps Pine Island Glacier's
crossed threshold from reading as the ice sheet's.

**The rubric must be reproducible by a hostile analyst.** Commentary may be as
sharp as it can defend; the rubric may not. A rubric tuned to reach a conclusion
can't detect improvement, and one that can't detect improvement can't detect
deterioration either.

## Open state

`README.md` carries the phase table. Currently Phase 2: twenty-nine ingest handlers
are wired and **twenty-seven return observations**; `gta` (Global Trade Alert)
has its key but is rate-limited by records (1,000 per rolling 24 hours), so
most of its history is counted rather than fetched, with six spot-check
months fetched whole to keep the counts honest, and its data is
Internal Use only — never publish a reading built on it without GTA's grant.
**GTA data is not in this repo or its history.** On 2026-11-28 the repo was
restarted from one clean commit; the old history, GTA files included, is kept
in the private archive `LunarLanded/Hello_World_Archive`. GTA files
(`data/raw/gta-history/`, `data/raw/*/gta*.json`,
`data/history/series/trade_measures_monthly.json`) stay on the machine that
pulled them: `.gitignore` covers them and `check_publishable.py` fails CI if
one is committed. Where this file or `docs/` cites a GTA series, it is a
local file, not one you will find in a fresh clone. `who_gho` and `census_btos` used
to be two of those that returned values proving reachability rather than
the metric the dial needs; both are now fixed — `census_btos` reads the actual
AI-use survey response instead of counting mentions of the phrase, and
`who_gho` was re-pointed from GHO's indicator catalogue (annual country health
stats, no live outbreak signal) to WHO's Disease Outbreak News feed, which
`method/v0.1/sources.yml` already named as the fallback. The DON endpoint is
undocumented, reverse-engineered from the page's own search widget rather than
a published API — recorded in `sources.yml` as a caution, not a reason to
avoid it. `ucdp_ged` and `ucdp_prio`, UCDP being the declared primary for
`nuclear_power_conflicts`, were long blocked on a token that is not
self-service; they now read UCDP's public file downloads instead and both
return data. They feed observations only — nothing in `score_series.py` reads
them, and the anchor look in `plan/source-candidates.md` says why that should
stay a sub-index decision. The one handler returning nothing is
`acled_conflict`, refused at the read endpoint because the account's
membership tier does not include API access — an access request, not a bug.

Per-month API paging used to be described here as the work that unfreezes most
of the instrument. It has since run for three sources and did not do that: it
produced one genuine measurement of one sub-index and proved the obvious wiring
wrong (see the sub-index rule above, and `docs/series.md`). 65% of headline
weight is still interpolated, and the dials that would move it — nuclear,
biological, coordination — are waiting on sources and human coding rather than
on paging.

The four rubric anchors marked `VERIFY AT CALIBRATION` were checked against
primary sources while scoring 2026-09, because they sit in the bands a 2026
reading lands in. Climate 60-79 holds on all four of its conditions; ai_shock
40-59 still describes the present and ai_shock 60-79 is still unoccupied on two
independently checkable grounds. Coordination 60-79 is the exception worth
knowing about: five of its six conditions hold decisively and the sixth, "no
binding governance for emerging risks and none in negotiation", is false — the
WHO Pandemic Agreement was adopted in May 2025 with its annex under active
negotiation. The dial is scored at the bottom of that band to carry the split.
Fixing the band is a v0.2 with a rescore, so the anchor text in `rubric.yml`
still reads `VERIFY AT CALIBRATION` and the finding lives in the reading's
rationale. Don't quietly edit the anchors in place.

`data/indicators/2026-09.yml` is the first reading, and it is `draft: true` —
the band judgements were drafted, not authored, and `score.py` prints a banner
saying so until that changes.
