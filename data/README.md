# data/

| Path | What goes here |
| ---- | -------------- |
| `indicators/YYYY-MM.yml` | One month's dial scores, each with its reasons and evidence. Written by hand against the rubric bands, informed by `raw/`. This is what `tools/score.py` reads. `EXAMPLE.yml` is synthetic (see below). |
| `raw/YYYY-MM/` | Archived source pulls, each with a `.meta.json` sidecar (URL, UTC fetch time, SHA-256, status). Written by `tools/ingest.py`. Never edited. |
| `history/` | The rebuilt 2015-to-present record: one file per source series in `history/series/`, the scored dial history `dial-series-v0.1.json`, and the historical test dates in `calibration-v0.1.yml`. |
| `reference/` | Fixed lookup tables and rules, written down before the data they apply to was counted (listed below). |
| `events/` | Hand-kept event logs for indicators with no data feed (listed below). Every entry cites a primary page and quotes it. Checked by `tools/check_events.py` on every push. |

### Event logs (`events/`)

| File | What it records | Dial |
| ---- | --------------- | ---- |
| `nuclear_events.yml` | nuclear tests, doctrine, alerts, verification and hotlines | nuclear |
| `treaty_events.yml` | treaties entered and abandoned | coordination |
| `alliance_events.yml` | formal alliance acts | coordination |
| `ai_governance_events.yml` | how binding each watched AI governance instrument is | coordination |
| `pheic_events.yml` | WHO public health emergencies declared, continued, ended and declined | biological |
| `biosecurity_events.yml` | the Biological Weapons Convention's verification stage and US funding rules for gain-of-function research | biological |
| `ai_bio_events.yml` | biology evaluations of frontier AI models, and rules on screening synthetic DNA orders | biological / AI |
| `ai_evaluation_access_events.yml` | who may test AI models before release, and whether they did | AI |
| `ai_provenance_events.yml` | content-provenance mandates, and adoption across a fixed watchlist | AI |
| `gao_ica_decisions.yml` | US Government Accountability Office decisions on withheld funds | democratic integrity |
| `election_admin_events.yml` | refusals to certify election results, and federal action on election administration | democratic integrity |
| `transfer_events.yml` | presidential transfers of power, and other races where the loser had not conceded | democratic integrity |
| `tipping_literature.yml` | papers on four climate tipping elements, found by a fixed search rule | climate |

### Reference tables (`reference/`)

| File | What it fixes |
| ---- | ------------- |
| `redistribution.yml` | whether each source's data may be republished; a new source needs an entry before its archive can be committed |
| `indeed_sector_exposure.yml` | which job-postings sectors count as exposed to AI, from `gpts_are_gpts_occ_level.csv` |
| `aiid_election_synthetic.yml` | the word rule that picks election deepfakes out of the AI Incident Database |
| `don_priority_pathogens.yml` | the word rule that picks WHO outbreak bulletins about pathogens with pandemic potential, from WHO's own priority list |
| `tipping_literature_search.yml` | which papers the tipping-element log has to read |

Outside files these rules come from are pinned by SHA-256. A rule is changed
only as a new dated version, never edited after counting.

### Data that is not here

Global Trade Alert data is licensed for internal use only, so none of it is in
this repository or its history. The one series built from it is kept on the
machine that pulled it, and `tools/check_publishable.py` fails the build if a
Global Trade Alert file is committed.

**Why the history matters.** A first reading with no history is an opinion; a
first reading with ten years behind it is an instrument (plan §11, Phase 2).

**`EXAMPLE.yml` is synthetic.** It exists so `tools/score.py` has something to
run against and so the file format is legible. Its numbers are invented and
carry `synthetic: true`, which the scorer prints as a banner. Do not cite it,
and do not copy it into a real month without replacing every value.

## Archive growth

A full monthly pull is ~4.3 MB of raw responses, so roughly 50 MB a year. That
is the price of reproducibility and it is worth paying, but it is worth knowing
before year three. If it becomes a problem, gzip the archives — they are never
edited, only read back. One already is: Indeed's 12 MB sector file is stored
as `indeed_postings.csv.gz` (1.2 MB), and its `.meta.json` hash is of the file
as downloaded. The AI Incident Database extract is stored the same way
(`aiid.json.gz`, 300 KB; it carries each incident's title and description
so the election rule can be re-run from the archive). So is V-Dem's
(`vdem.json.gz`, 165 KB): 22 columns of a 34 MB R data file, with the file's
commit-pinned URL and SHA-256.
