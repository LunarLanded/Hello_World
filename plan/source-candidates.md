# Source candidates — first sweep, 2026-09-23

A search for sources that could reduce the 65% of headline weight that is
still interpolated. Nothing here is wired, and nothing here changes
`method/v0.1/`. Each candidate was downloaded and its **body** checked (not
its status code), and the ones that could plausibly feed a dial were run
against the hand-scored anchors in `tools/score_series.py` *and* against months
nobody chose as an anchor — the test `dem_press_freedom` and the UNSC veto
series both failed in different ways.

Priority order follows the weight that is frozen: nuclear (20), coordination
(15), biological (10), then the named holes on ai_shock and
democratic_integrity.

## Headline finding: UCDP does not need the token

`nuclear_power_conflicts` has been waiting on a UCDP API token that is free but
not self-service. **The same data is published as plain file downloads, no
token, no registration**, at <https://ucdp.uu.se/downloads/>:

| File | What | Verified 2026-09-23 |
| ---- | ---- | ------------------- |
| `candidateged/GEDEvent_v26_0_8.csv` | monthly candidate events | 200, `text/csv`, 1,806 rows, 1,774 dated 2026-08; standard GED columns (`side_a`, `side_b`, `type_of_violence`, `best`, `date_start`) |
| `ged/ged261-csv.zip` | full GED 1989–2025 | 200, 39 MB zip → 274 MB CSV, last month 2025-12 |
| `ucdpprio/ucdp-prio-acd-261-csv.zip` | UCDP/PRIO armed conflict (structure) | 200, 46 KB zip, one CSV of 2,816 conflict-years to 2025 (checked when the handler was switched) |

The monthly file name increments (`v26_0_7` → `v26_0_8`), so a handler must
enumerate from the downloads page rather than guess — the Census soft-404
lesson. It also answers the open question in `sources.yml` about field names:
they are observed now, not inferred.

**Anchor check (not a mapping, just a look).** State-based battle deaths
(`type_of_violence == 1`) in events where a side names the government of a
nuclear-armed state, trailing 12 months:

| Month | Nuclear hand score | Deaths, trailing 12 mo |
| ----- | -----------------: | ---------------------: |
| 2016-11 | 45 | 1,673 |
| 2020-03 | 48 | 1,263 |
| 2021-01 | 45 | 1,378 |
| 2022-02 | 68 | 24,714 |
| 2024-12 | — | 130,996 |
| 2025-12 | — | 115,627 |

The three quiet anchors sit together and 2022-02 jumps by an order of
magnitude, so the direction is right. But 2024 reads five times 2022-02 on
this count, and nobody would hand-score 2024 at five times the invasion month.
This is the "intensity without structure cannot tell a war starting from a war
continuing" warning already written into `sources.yml`, now visible in real
numbers. It is a sub-index (intensity), exactly as the handler design says —
not a dial. The PRIO structural file is the other half.

*Correction 2026-10-05:* the 2022-02 row was a dating artifact. Events UCDP
could date only as "from 24 February" were filed under February; spread over
their date windows (the counting rule since adopted in `tools/ingest.py`),
2022-02 reads 4,814 and the "order of magnitude" jump disappears — a
trailing-12-month window ending at the invasion holds five days of it. That
makes the war-starting-vs-continuing problem worse, not better. Other rows
move by under 2% (the adopted rule also counts a nuclear government's
attacks on civilians, type 3). See `docs/series.md`.

**Done 2026-09-23:** `ucdp_ged` and `ucdp_prio` now read the file downloads
and both return data; see `docs/sources.md`. The token is no longer needed.

## Candidates by dial

Tiers use the definitions at the top of `method/v0.1/sources.yml`.

### Nuclear

**Geopolitical Risk Index (Caldara & Iacoviello)** — tier A.
`https://www.matteoiacoviello.com/gpr_files/data_gpr_export.xls`, monthly
from 1900, current to 2026-08. Built by counting newspaper articles about
war, threats and nuclear tension, and split into *threats* (GPRT) and *acts*
(GPRA), which is close to the distinction the dial cares about.

3-month mean at the anchors: 2016-11 = 91, 2020-03 = 99, 2021-01 = 71,
2022-02 = 153. The order matches the hand scores. The month nobody chose is
the problem worth knowing about: **2026-03 scores 330, higher than any month
of the Ukraine invasion (peak 319)**. That was the start of the US/Israel
strikes on Iran. It may be right — two nuclear-armed states were belligerents
— or it may be the same trap as the press-incident series: an index built on
news *volume* measures attention, and attention spikes on a new war more than
on a nuclear-relevant one. Treat as a candidate sub-index, test against the
2026-09 reading's own rationale before any wiring.

**Done 2026-09-23:** pulled (`gpr` handler) and backfilled; the test is in
`docs/series.md`. It does not survive: context only, not a sub-index.

**FAS warhead estimates (via Our World in Data)** — tier A, re-tiered from
C. `sources.yml` planned to copy nine numbers off the FAS page each year;
OWID's grapher CSVs carry FAS's whole history since 1945, plus the newest
year's split into deployed, reserve and retired, and each run checks the
newest year against FAS's own table.

**Done 2026-10-05:** `fas_warheads` handler, backfilled; the test is in
`docs/series.md`. It does not survive: 62 more warheads across the 45-to-68
step in 2022, and the total inventory falls through every anchor. Context:
the military stockpile's low was 2017, and 2026 is the first year since
1974 with no state cutting.

**GDELT DOC 2.0 API** — tier A, but not recommended as a scoring input.
`api.gdeltproject.org/api/v2/doc/doc`, open, JSON, returns article-volume
timelines for any phrase. Useful as a context tool for a human coder
(`doctrinal_signalling` is tier D). As a number it is pure attention, with
the same problem as GPR and less method behind it.

### Coordination

**UN Security Council voting records** — tier A.
HDX dataset `dppa-scvotes`, same publisher as the veto series already in use
(UN DPPA via HDX), one row per resolution with the yes/no/abstain lists,
updated 2026-09-21, last vote 2026-09-17.

This measures something the veto count cannot: how often the Council *agrees*,
not only how often it is blocked. Share of adopted resolutions that were
**not** unanimous, trailing 12 months:

> **Correction, 2026-09-23, same day.** The table below overstates every share.
> The file also holds failed drafts (vetoed, or short of nine votes), and this
> sweep counted them as split adoptions. Built properly — adopted resolutions
> only — the figures are 13.9%, 21.8%, 20.4%, 17.0% and 43.2% (2026-08). The
> ordering and both findings below survive. The corrected series and its fuller
> test are in `docs/series.md`. The original table is kept as the record.

| Month | Coordination hand score | Split share | Resolutions |
| ----- | ----------------------: | ----------: | ----------: |
| 2016-11 | 48 | 16% | 74 |
| 2020-03 | 62 | 27% | 59 |
| 2021-01 | 60 | 30% | 61 |
| 2022-02 | 58 | 21% | 62 |
| 2026-08 | — | 49% | 41 |

Two findings, both honest. First, **2022-02 misses again**, in the same
direction and for the same reason as vetoes: the anchor credits Western
alliance cohesion, and nothing that counts Council votes can see that. Adding
this series does not fix the gap `alliance_coherence` names. Second, the
present sits **far outside the anchor range** (49% split, 41 resolutions a
year against 60–74), so any mapping fitted on the anchors would be
extrapolating, which is where the press-freedom mapping went wrong. Worth
having as a second real sub-index series next to vetoes; not a dial.

**Trade Policy Uncertainty Index (Caldara et al.)** — tier A, for
`trade_regime`. `https://www.matteoiacoviello.com/tpu_files/tpu_web_latest.xlsx`,
sheet `TPU_MONTHLY`, current to 2026-08 (210). Same news-count method and
same attention caveat as GPR. It is also US-centric, while the rubric's
`trade_regime` is about the multilateral regime.

**Done 2026-09-24:** pulled (`tpu`) and backfilled; see `docs/series.md`.
Context only — it fails the anchor test worse than any other series.

**Global Trade Alert** — still tier B, unchanged. The data center page loads;
access terms still not established. **Licensing checked 2026-09-24:** the website says CC BY-NC,
but the formal data and API terms (July 2026) grant Internal Use only by
default; publishing scores built from GTA data needs a separate written grant.
Not wired; the owner decides. Details under `trade_regime` in
`method/v0.1/sources.yml`. **WTO Timeseries API** needs a free
subscription key (401 without one) — self-service, so cheaper than GTA.

**Done 2026-10-05:** key obtained; pulled (`wto_imports`, `wto_tariffs`) and
backfilled; see `docs/series.md`. Context only — MFN tariffs cannot see
tariffs imposed outside the schedule, and monthly import values fail the
anchor test worse than TPU. GTA is still the route for the regime itself.

**Done 2026-10-12:** GTA history 2021-01 to 2026-04 built (counted, with six
whole-month spot checks that all agree). It fails the anchor test: only two
anchors fall inside it, and the months nobody chose put spring 2025 below both.
See `docs/series.md`. Not wired.

### Biological

**Our World in Data, H5N1 human cases (monthly)** — tier A.
`ourworldindata.org/grapher/h5n1-flu-reported-cases.csv`, monthly by region
from 1997. A real count of the leading pandemic-potential pathogen. It would
not have tracked the COVID-driven anchors (2020-03 = 72) at all, so it is one
input to `pandemic_potential_outbreaks`, never the dial.

**Done 2026-09-23:** pulled (`owid_h5n1`) and backfilled; see `docs/series.md`.
Confirmed as context only.

**WHO FluNet** — tier A. `xmart-api-public.who.int/FLUMART/VIW_FNT`, open
OData JSON, weekly flu surveillance by country from 1995. Better as a measure
of `surveillance_capacity` (how many countries are reporting) than of threat.

**Done 2026-09-23:** pulled (`who_flunet`) and backfilled; see `docs/series.md`.
A sub-index input for `surveillance_capacity`, not a dial.

**WHO IHR self-assessments (SPAR)** — tier A, annual. WHO's Global Health
Observatory OData API, no key. Whether each State Party filed its yearly
report on its own core capacities, and what it scored itself.

**Done 2026-10-05:** pulled (`who_spar`) and backfilled; see `docs/series.md`.
Context for `surveillance_capacity`, not a sub-index: the self-scores do not
see COVID, and filing is near-universal except, for 2025, the US and Iran.

**ECDC epidemiological updates** (RSS, verified) and **CDC travel notices**
(RSS, verified, served as `text/html` despite being XML — a content-type the
body guard needs to allow for). Both are event feeds a human reads; neither is
a number.

**WOAH WAHIS** (animal outbreaks, including H5N1 in mammals) — the API
exists but rejected an unparameterised request (400). Needs the right query
shape; undocumented, like the WHO DON endpoint.

**CDC H5 case CSV** — 403 from this environment (bot blocking). Unusable
unless that changes.

### AI shock

**Epoch AI benchmarking data** — tier A. `epoch.ai/data/benchmark_data.zip`,
200, 2.3 MB zip with a README. Same publisher as the compute series already
in use. Candidate for `capability_velocity` alongside compute, with the same
"retrospective cataloguing under-fills recent months" caution.

**Done 2026-09-24:** pulled (`epoch_benchmarks`) and backfilled. The zip also
carries METR's task horizons, so `autonomous_task_horizon` has a feed after
all, without reaching METR's GitHub. See `docs/series.md`.

**Anthropic Economic Index** — tier A (Hugging Face `Anthropic/EconomicIndex`,
directory listing verified, releases from 2025-02 to 2026). Publishes the
share of AI use that is *automation* versus *augmentation*. That is the only
published number found that comes near the `human_in_loop_share` hole —
"nobody publishes the oversight fraction". Two cautions a hostile analyst will
raise: it covers one vendor's traffic, and that vendor is a frontier lab
whose own conduct the dial scores. If used, it must be labelled as a
single-vendor proxy, and it should not be the only input.

**Done 2026-09-24:** pulled (`anthropic_aei`) and backfilled; see
`docs/series.md`. Labelled as above. It has a method break at its June 2026
release, and is the one source archived as a verified extract, not raw.

**Not checked from here:** Indeed Hiring Lab's job-postings repo and METR's
public eval data both live on GitHub, which this environment cannot reach
beyond this repo. They remain the best-known routes for
`entry_level_postings_exposed` and `autonomous_task_horizon`.

**Done 2026-10-04:** GitHub's raw-file host *is* reachable, only the site and
API are not. Hiring Lab pulled (`indeed_postings`) and backfilled; see
`docs/series.md`. No entry-level split exists in it.

**AI Incident Database** — tier A for `unsupervised_action_incidents`. The
site's API refuses outside requests, but it publishes a full weekly snapshot
(`incidentdatabase.ai/research/snapshots/`, 108 MB, CC BY-SA 4.0) carrying
MIT's labels for who caused each incident and whether it was intended.

**Done 2026-10-04:** pulled (`aiid`) and backfilled; see `docs/series.md`.
Context only. The counts follow the database's own growth, the anchor months
were filled in years later, and it fails the anchor test. The useful part is
the mix: AI acting alone has shrunk to about a quarter of labelled incidents
as fraud and scams grew.

### Democratic integrity

**GAO reports RSS** — `gao.gov/rss/reports.xml`, 200, valid RSS. The rubric
calls GAO Impoundment Control Act decisions "the best hard indicator in the
whole rubric" with "no feed". This is a feed of GAO reports generally; whether
legal decisions appear in it is not yet checked. The legal-decisions pages
themselves return 403 to scripts.

**Checked 2026-09-24 — not wired.** Audit reports only, no legal decisions,
and a rolling window of 25 items (about a week), so a monthly pull would miss
three weeks in four. GovInfo's GAO collection ends in 2008. Details in
`docs/sources.md` ("The one that got away").

**Congress.gov impeachment resolutions** — tier B (free key, already held).
Not part of this sweep's search; recorded in `sources.yml` on 2026-09-21.

**Done 2026-10-02:** pulled (`congress_impeach`) and backfilled from 2015; see
`docs/series.md`. Context only: "filed and never acted on" counts messaging
resolutions whichever party files. The new fact in it is resolutions naming
federal judges, from February 2025 — a `judicial_constraint` signal.

**V-Dem** — annual, reachable. Already the natural tier-C input.

**Done 2026-10-05:** pulled (`vdem`) from V-Dem's own R package on GitHub —
the website download asks for an email address — and backfilled; see
`docs/series.md`. Context, not a sub-index: annual year-end values cannot
separate the 2020-03 and 2021-01 anchors. v16 puts the US 2025 fall as the
largest of any country that year.

Nothing found that makes this dial monthly, which is consistent with what the
repo already concluded.

## Not usable from here

| Source | Result |
| ------ | ------ |
| IAEA press releases RSS | 403, Cloudflare bot challenge |
| Oversight.gov reports | 404 at the obvious path |
| GitHub repos outside this one | site and API blocked by this environment's access scope; raw files on raw.githubusercontent.com are reachable (found 2026-10-04) |

## Suggested order of work

1. ~~Move `ucdp_ged` / `ucdp_prio` to file downloads.~~ Done 2026-09-23.
   History backfilled the same day; see `docs/series.md`.
2. ~~Backfill UNSC split-vote share next to the veto series; document the
   2022-02 miss the same way the veto series does.~~ Done 2026-09-23.
3. ~~Pull GPR and decide what 2026-03 = 330 means before anything else is built
   on it.~~ Done 2026-09-23: context only.
4. ~~Check Hiring Lab and METR from a machine with GitHub access.~~ Done
   2026-10-04. METR's horizons came through Epoch (2026-09-24); Hiring Lab's
   raw files turned out to be reachable from here after all, and are pulled
   (`indeed_postings`). See `docs/series.md`. Context, not a sub-index: it
   has no entry-level split and it fails the anchor test.
5. ~~Hand-kept treaty and alliance logs for coordination.~~ Done 2026-10-04:
   `data/events/treaty_events.yml` and `alliance_events.yml`; see
   `docs/series.md`. Context, not a dial input.
6. ~~Hand-kept arms-control and nuclear-doctrine log for the nuclear dial.~~
   Done 2026-10-04: `data/events/nuclear_events.yml`; see `docs/series.md`.
   Context, not a dial input. Seven events wait on primary pages this
   environment cannot read.
7. ~~AI Incident Database for `unsupervised_action_incidents`.~~ Done
   2026-10-04 (`aiid`); see `docs/series.md`. Context, not a sub-index.
8. ~~Election deepfakes (`synthetic_media_election_incidents`) from the same
   snapshot.~~ Done 2026-10-04, by a word rule fixed before counting
   (`data/reference/aiid_election_synthetic.yml`). Context, not a sub-index.
9. ~~History for the WHO Disease Outbreak News feed (`who_gho`), the declared
   source for `pandemic_potential_outbreaks`.~~ Done 2026-10-05: every
   bulletin since 2015, with a priority-pathogen word rule fixed before
   counting (`data/reference/don_priority_pathogens.yml`); see
   `docs/series.md`. Context, not a sub-index: it counts WHO's publishing,
   and COVID barely appears in it.
10. ~~Hand-kept log of WHO public health emergencies (PHEICs), for band
    60-79's "Active PHEIC" and the `pheic` trigger.~~ Done 2026-10-05:
    `data/events/pheic_events.yml`; see `docs/series.md`. Context, not a
    sub-index: polio has kept one in force every month since 2014. It also
    corrected the 2026-09 reading, which said none was active.
11. ~~WHO IHR self-assessments (SPAR), for band 40-59's "reporting
    obligations inconsistently met".~~ Done 2026-10-05: `who_spar`; see
    `docs/series.md`. Context, not a sub-index. Filing is near-universal;
    the US did not file for 2025, its first gap since 2010.
12. ~~V-Dem, the rubric's named baseline for democratic integrity.~~ Done
    2026-10-05: `vdem`; see `docs/series.md`. Context, not a sub-index. The
    US 2025 fall (0.751 to 0.571) is the largest of any country that year;
    the 2026-09 reading's 58 was re-judged to 64 on 2026-10-05 on
    lower-court records rather than on V-Dem; the author kept 64.
13. ~~FAS warhead estimates for `warhead_inventory`, via Our World in
    Data.~~ Done 2026-10-05: `fas_warheads`; see `docs/series.md`. Context,
    not a sub-index. The stockpile has risen 5% since its 2017 low; FAS
    still shows the UK and France flat despite both announcing increases.
