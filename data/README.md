# data/

| Path | What goes here |
| ---- | -------------- |
| `indicators/YYYY-MM.yml` | The month's dial scores, each with a rationale and evidence. Hand-written against the rubric bands, informed by `raw/`. This is what `tools/score.py` reads. |
| `raw/YYYY-MM/` | Archived source pulls with `.meta.json` sidecars (URL, UTC timestamp, sha256, status). Written by `tools/ingest.py`. Never edited. |
| `history/` | Backfilled 2015→present, produced in Phase 2. |
| `reference/` | Fixed lookup tables a handler reads, with the outside files they come from, pinned by SHA-256. `indeed_sector_exposure.yml` says which job-postings sectors count as exposed to AI, from `gpts_are_gpts_occ_level.csv`. `aiid_election_synthetic.yml` is the word rule that picks election deepfakes out of the AI Incident Database. `don_priority_pathogens.yml` is the word rule that picks WHO outbreak bulletins about pathogens with pandemic potential, from WHO's own priority list. |
| `events/` | Hand-kept event logs for indicators with no feed, each entry sourced to a primary page and quoted. Validated by `tools/check_events.py` in CI. `gao_ica_decisions.yml` (GAO impoundment decisions), `treaty_events.yml` (treaties entered and abandoned), `alliance_events.yml` (formal alliance acts) `nuclear_events.yml` (nuclear tests, doctrine, alerts, verification and channels), `pheic_events.yml` (WHO public health emergencies declared, ended and declined) `tipping_literature.yml` (papers on four climate tipping elements, found by a fixed search rule in `reference/` and quoted from their abstracts), `ai_bio_events.yml` (biology evaluations of frontier models, and rules on screening synthetic DNA orders) and `biosecurity_events.yml` (the Biological Weapons Convention's verification stage and US funding rules for gain-of-function research; reads screening from `ai_bio_events.yml`). |

**Backfill before launch.** A first reading with no history is an opinion; a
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
