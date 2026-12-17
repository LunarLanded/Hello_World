# Sources

Every indicator in the rubric, classified by whether it can actually be
collected on its stated cadence. Probed **2026-09-09**; the machine-readable
version is
[`method/v0.1/sources.yml`](https://github.com/LunarLanded/Hello_World/blob/main/method/v0.1/sources.yml),
and `tools/check_sources.py` fails the build if a rubric indicator has no entry.

> **The rule this triage enforces**
>
> An indicator you hand-collect monthly is one you stop collecting in month
> four. Tier D at event or annual cadence is fine. **Tier D at monthly cadence
> is how this project dies**, so it gets cut or downgraded — not merely noted.

## Tiers

| Tier | Meaning | Count |
| ---- | ------- | ----: |
| **A** | Open endpoint, no key, **response body verified** | 18 |
| **B** | Real API, free registration key required | 7 |
| **C** | Bulk file or periodic publication; manual, but annual or slower | 11 |
| **D** | No systematic source — original coding at the reading cadence | 8 |

Forty-four entries covering 32 rubric indicators — democratic integrity is triaged by
sub-index. `tools/check_sources.py` is what keeps the two in step.

## What the monthly reading rests on

Seven verified open endpoints, no keys, bodies checked:

| Source | Feeds | Verified |
| ------ | ----- | -------- |
| **NASA GISTEMP** CSV | temperature anomaly | monthly anomalies from **1880** — the backfill comes free |
| **Our World in Data** CSV | emissions | full historical series |
| **Federal Register** API | policy reversibility, pardons/clemency | 8,560 presidential documents, paginated |
| **WHO Disease Outbreak News** feed | outbreaks | every bulletin since 2015, paged; the endpoint is undocumented (handler `who_gho`, re-pointed from WHO's GHO catalogue on 2026-10-05) |
| **Epoch AI** CSV | compute, concentration ×3 | carries `Training compute (FLOP)` + `Publication date` |
| **CourtListener** API v4 | judicial constraint | 29,881 results on a test query, no auth (2026-09); a free token required since 2026-11 |
| **US Press Freedom Tracker** API | press freedom | structured incidents — arrests, denied credentials |

The last is the best find of the triage: a purpose-built structured database of
precisely the incidents the press sub-index names, open and unkeyed.

## Why "verified" means the body, not the status code

**Two** endpoints in this triage returned HTTP 200 without returning data.

The BLS API returned **HTTP 200** with a body reading `REQUEST_NOT_PROCESSED —
the daily threshold for the user with registration key has been reached`.

A handler trusting the status code would have recorded a quota error as an
observation, and the resulting reading would have been wrong in a way nothing
downstream could detect. Every entry in `SOURCES` now carries an `expect` field
describing the shape of a valid response, and `tools/ingest.py` documents body
validation as a contract rather than a nicety.

The second instance caught the author rather than a source: a guessed Census
filename, `AI Supplement.xlsx`, returned **200 with `content-type: text/html` at
4 KB** — a soft-404 error page wearing a success code. The real file
(`National.xlsx`, correct MIME, 87 KB) was confirmed by opening the workbook and
finding the AI questions inside it. Don't guess filenames; enumerate them.

A third instance turned up while wiring the BLS handler (2026-09-12), and it is
the one most likely to catch the next person. `data.bls.gov/timeseries/<id>` was
an obvious way to confirm a series ID without spending API quota. It returns
**HTTP 200 for a series ID that does not exist**: `TOTALLYBOGUS999` came back
200 with the same 54 KB page shell as a valid series. Any check that treated
that page as confirmation would have blessed a typo'd series ID, and the handler
would then have reported an empty series as a clean run. `bls_labour` therefore
raises rather than returns when a requested series comes back without
observations, and the IDs stayed marked **unverified** until an authenticated
run could validate them.

That run happened on **2026-09-13**, and all five IDs were correct as shipped.
The three CES IDs were confirmed by their official titles via the v2 `catalog`
flag. The two JOLTS IDs could not be confirmed that way — `catalog` returns a
null title for `JTS000000000000000JOR` and fails the request outright for
`JTS000000000000000QUR` — so they were confirmed by internal consistency
instead: quits level ÷ total nonfarm, and openings ÷ (employment + openings),
reproduce the published rates to BLS's own 0.1pp rounding. The standing
prediction that the JOLTS IDs were the likely breakage, because their layout
changed at a redesign, **did not hold**: both are current.

## What is actually running

`tools/ingest.py` registers **thirty-two handlers**: the seven verified open
endpoints above, Census BTOS, the UN Security Council veto and voting datasets,
the two UCDP file downloads, the Geopolitical Risk and Trade Policy Uncertainty
indices, OWID's H5N1 case counts and WHO's own H5N1 running total, WHO FluNet, WHO's IHR self-assessments, V-Dem's democracy indices, FAS's warhead estimates (via Our World in Data), Epoch's benchmarking hub, the
Anthropic Economic Index, Indeed Hiring Lab's job postings, the AI Incident
Database, CISA's Known Exploited Vulnerabilities catalogue and the CVE
Program's record list (both context only, see below), and six key-gated sources (BLS, ACLED, Global Trade
Alert, Congress.gov impeachment resolutions, and two from the WTO Timeseries
API). Every handler archives the raw response to
`data/raw/YYYY-MM/` with a `.meta.json` carrying URL, UTC fetch time, sha256,
status and handler version — **before** extraction, so readings stay
reproducible after upstream data is revised or deleted. Two exceptions:
`anthropic_aei`'s source files exceed GitHub's 100 MB limit, so it archives the
rows it uses with each file's commit-pinned URL and verified SHA-256 instead;
`aiid`'s weekly snapshot is 108 MB, so it archives one row per incident with
the snapshot's URL, size and SHA-256. `who_gho` assembles its archive from
ten pages of 100 bulletins, the server's limit, into one file.
`who_spar` likewise assembles one file from three WHO tables, one per
version of the questionnaire. `vdem` keeps 22 of the 4,618 columns in V-Dem's
34 MB R data file, with the file's commit-pinned URL and SHA-256.
`fas_warheads` assembles Our World in Data's two warhead CSVs whole, with the
table extracted from FAS's own page (and that page's SHA-256) to check them
against.
`indeed_postings` archives its 12 MB file gzipped, with the SHA-256 of the file
as downloaded.
`cve_list` reads the CVE Program's daily baseline zip (671 MB, every record
in CVE JSON 5) and archives an extract: monthly counts, every record whose
credits name an AI finder with the credits that matched, and the
publication date of every flaw in CISA's catalogue, with the zip's URL,
size and SHA-256. Setting `CVELIST_DIR` to a local cvelistV5 checkout reads
that instead and records its commit; the first extract (2026-12-17) was
made that way. `cisa_kev` and `cve_list` feed no dial: they are context
for a possible v0.2 cyber indicator (`docs/series.md`, "AI and cyber").

**Twenty-nine of the thirty-two return observations.** The unkeyed handlers do,
`bls_labour` joined them on 2026-09-13, the two UCDP handlers,
`unsc_votes`, `gpr`, `owid_h5n1` and `who_flunet` on 2026-09-23,
`epoch_benchmarks`, `anthropic_aei` and `tpu` on 2026-09-24, and
`congress_impeach` on 2026-10-02, and `indeed_postings` and `aiid` on 2026-10-04, and `wto_imports`, `wto_tariffs`, `who_spar`, `vdem` and
`fas_warheads` on 2026-10-05, and `who_wpro_h5n1`, `cisa_kev` and `cve_list` on 2026-12-17.
`owid_h5n1` returned observations until its file stopped moving.
The three that do not:

| Handler | State | Why |
| ------- | ----- | --- |
| `gta` | **key works, history complete (2021-01 to 2026-04); monthly pull fails visibly** | Global Trade Alert API. The account counts every record returned against 1,000 a day, so most history months were counted with one-record probes and six spot-check months downloaded whole, all agreeing; fails the anchor test (`docs/series.md`); and the key sees nothing announced after 2026-04-13 (re-checked 2026-10-10) although GTA's own site lists measures from October 2026, so the cut-off is in what the key is served, not in GTA's publishing. The 3-month monthly window comes back empty and is recorded as a failure, not as zero. Internal Use licence — see `trade_regime` in `sources.yml`. |
| `owid_h5n1` | **fails on purpose: file stalled at 2026-07** | Traced 2026-12-17: OWID takes this series not from WHO but from a CDC chart, and CDC stopped updating that chart's data in July 2026 (data file last modified 2026-07-20; OWID last pulled 2026-07-27). WHO's own count carries on, so `who_wpro_h5n1` now carries the series forward. Kept, failing, so it recovers by itself if CDC resumes. |
| `acled_conflict` | **blocked, and will stay blocked** | Mints a valid token, then 403s at every read: the API is a membership-tier feature this account's Open tier does not include. An access request, not a bug. |

`ucdp_ged` and `ucdp_prio` used to be listed here as never run for want of a
token. They now read UCDP's public file downloads and both return data — see
[UCDP](#ucdp-the-primary-now-running) below.

The soft-404 guard is tested against the real failure: a hard 404 is
refused by the fetcher, and the Census `AI Supplement.xlsx` (200 + `text/html`
at 4 KB) is refused by the guard.

### The backfill

`tools/backfill.py` builds `data/history/series/` from the sources that carry
their whole history in a file:

| Series | Points | Span |
| ------ | -----: | ---- |
| Temperature anomaly, 12-month trailing mean | 143 | 2015-01 → 2026-11 |
| Global CO₂ emissions | 11 | 2015 → 2025 |
| Frontier compute & concentration | 125 | 2015-02 → 2026-11 |
| UN Security Council vetoes, trailing 12-month count | 142 | 2015-01 → 2026-10 |
| UN Security Council share of adopted resolutions not unanimous, trailing 12 months | 144 | 2015-01 → 2026-12 (current month provisional) |
| Geopolitical Risk Index (headline, threats, acts, nuclear-topic share) | 143 | 2015-01 → 2026-11 |
| H5N1 human cases reported to WHO (monthly, 12-month, countries) | 139 | 2015-01 → 2026-07 (last 3 provisional) |
| WHO FluNet: countries testing, specimens, A(H5) detections (fetched a year per request) | 144 | 2015-01 → 2026-12 (last 3 provisional) |
| AI capability frontier: METR task horizon (v1.1) and doubling time, Epoch Capabilities Index | 47 | 2023-02 → 2026-12 (METR a floor after 2026-04) |
| Anthropic Economic Index: automation share and AI autonomy, API and consumer | 5 | 2025-08 → 2026-05, irregular; method break after 2026-02 |
| Trade Policy Uncertainty Index, with article counts | 143 | 2015-01 → 2026-11 |
| WTO merchandise imports, monthly, fixed panel of economies | 143 | 2015-01 → 2026-11 (last 2 provisional) |
| WTO trade-weighted MFN applied tariffs (US, China, EU, median) | 11 | 2015 → 2025 |
| UCDP conflict involving a nuclear-armed state, monthly | 142 | 2015-01 → 2026-10 (last 10 provisional) |
| House impeachment resolutions by month filed: filed / acted on / adopted, executive vs judicial targets | 144 | 2015-01 → 2026-12 (last 6 provisional) |
| UCDP conflict-years with a nuclear-armed party | 11 | 2015 → 2025 |
| Indeed job postings, sectors most vs least exposed to AI (all levels, not entry-level) | 83 | 2020-02 → 2026-12 (current month provisional) |
| AI Incident Database: incidents by month, AI-caused vs misuse (MIT labels), election deepfakes (word rule), month entered | 144 | 2015-01 → 2026-12 (last 12 provisional) |
| WHO Disease Outbreak News bulletins by month: all, and priority pathogens (word rule) | 144 | 2015-01 → 2026-12 (current month provisional) |

The values check out against known reality: the 2020 emissions dip is COVID
(35.16 Gt), the 2016 and 2024 temperature peaks are the two El Niños, and
compute rises ~6.2 orders of magnitude in 11.5 years — a ~6.7-month doubling.
The veto count is a real sub-index series, not a dial score — see
[Series](series.md#a-second-sub-index-and-the-same-lesson-from-a-different-angle)
for why it doesn't drive `coordination` any more than the three democratic
integrity series drive that dial.

The remaining sources return a point-in-time value. Three of them answer
date-range queries, so `tools/backfill_ranged.py` reconstructs their history a
month at a time — presidential documents, executive-order opinions and press
freedom incidents, all on the democratic integrity dial. **They do not drive
that dial**, and [Series](series.md#why-none-of-them-drives-a-dial) is where the
test that rejected them is written down. `census_btos` still has no monthly
history and the manifest says so, rather than emitting a one-point "series".
`who_gho` has one since 2026-10-05: the feed takes a date filter, so the
handler pages every bulletin since 2015 and the backfill counts them.

### Two traps the backfill caught

**Retrospective cataloguing.** Epoch adds models as compute estimates get
published, months after release — 65 models carried a compute figure for 2023
but only 18 so far for 2026. Uncorrected, this manufactures a collapse. Points
within 9 months of the newest data are now emitted but flagged `provisional`,
so the gap is visible rather than scored.

**A moving denominator.** The first concentration metric counted organisations
training within 10× of the frontier. A single 7.6× frontier jump in 2025-02
pushed everyone previously inside that window out of it and the count fell
**15 → 4 in one month** — which reads as dramatic concentration and is one large
training run. Widening to 100× only softened it (30 → 17): *any* threshold
denominated against a moving frontier steps when the frontier steps.

The concentration sub-index now reads a **Herfindahl index** over frontier-class
training activity, which is bounded and denominated against total activity. It
moved 0.057 → 0.073 across the same event — a real signal instead of an
artifact. The proximity count is kept but renamed `frontier_proximity_orgs` so
nobody reads a frontier jump as a concentration event.

## Recommended cuts

### `human_in_loop_share` — **kept**, with a structural fix

Originally recommended for cutting. The leverage argument was real: no source
exists, and the peak rule means a badly-estimated component doesn't get averaged
down, it can **drive the dial**.

But cutting it would have let measurability decide what counts — and "AI acting
without a human in the loop" is close to the whole midnight condition here. The
fix is structural rather than surgical: the [confidence gate](method.md#the-confidence-gate),
enforced in `score.py`. A low-confidence component counts toward the reading in
full but cannot trigger the peak rule, and when it would have, the reading
announces it.

The hole stays visible, stays counted, and cannot shout.

Two real proxies came out of going back for it. **US Census BTOS** (biweekly,
verified) measures deployment *breadth* — it never asks about oversight, but
that is one factor of `breadth × autonomy fraction` rather than none. And
**unsupervised-action incident counts** give a *floor* on the autonomy fraction,
since every such incident is a deployment that had no effective veto.

### `synthetic_share_of_ranked_content` — cut

Original crawling and classification at monthly cadence, with classifier
accuracy that would itself need defending. The epistemic sub-index survives on
provenance adoption plus incident counts, both of which are real.

### Four downgrades

`tipping_element_warnings` quarterly → annual (tipping assessments don't move
quarterly). `provenance_adoption` → annual. `evaluation_access` → annual with an
event override. `alliance_coherence` quarterly → annual with an event override.

## Credentials

Keys are read from the environment, or from a gitignored `.env` at the repo root
(`cp .env.example .env`). They are never committed and never passed on the
command line.

This repo runs as a cloud project, so the environment is the real path: set the
variables on the cloud environment and start a **new** session. Sessions copy
the environment's values once at startup, so editing them leaves any running
session on its old values. Note also that anyone using the environment can read
them — this is configuration, not a vault.

Proxy-attached **API credentials**, which would keep the key out of the session
entirely, are ruled out for two of the three keyed sources here. The proxy
injects request *headers*, and those two secrets have to travel inside the
request *body* — BLS takes the key in its POST JSON, and ACLED needs a username
and password to mint a token. That is a property of those APIs, not a
configuration mistake. (UCDP no longer needs a credential at all — its handlers
read public file downloads.) Congress.gov is a confirmed exception: it
authenticates by header (`X-Api-Key`), and this was checked — a bogus value flips the response from
`API_KEY_MISSING` to `API_KEY_INVALID`, so the header path is live.

They are also never archived. `data/raw/**/*.meta.json` **is** committed and
records the resolved URL, so a source authenticating by query string would write
its own key into git history on the first run. `ingest.py` carries credentials in
headers or POST bodies, and `redact()` scrubs known secret values from archived
URLs, logs and error strings before they leave the process — upstream error
bodies echo request parameters back more often than is comfortable.

A handler whose keys are absent is **skipped, not failed**. An unconfigured
source and a broken endpoint are different facts, and a month's file that
conflates them is a month's file nobody can read.

| Key | Status |
|---|---|
| `BLS_API_KEY` | **working** — `bls_labour`, POST with the key in the body; first successful run 2026-09-13, 638 observations across all five series |
| `ACLED_USERNAME` / `ACLED_PASSWORD` | **wrong access level** — credentials are fine and the token works; the API is a Research/Partner/Enterprise feature and this account is Open, so every data read answers 403; see below |
| `GTA_API_KEY` | **working, rate-limited** — in the environment since 2026-10-02. Header `Authorization: APIKey`; the 1,000/day limit counts records, not requests; GTA's API Terms forbid the key in any public repository |
| `CONGRESS_API_KEY` | **working** — `congress_impeach`, header `X-Api-Key`; first run 2026-10-02, 85 impeachment resolutions since 2015. It still doesn't unfreeze `legislative_constraint`; see "The one that got away" below and `docs/series.md` |

ACLED's auth changed and the triage note was stale: the old `email` + `key`
query-string scheme is gone, replaced by an OAuth2 password grant at
`acleddata.com/oauth/token`. This was confirmed without a key — a token POST
carrying deliberately wrong credentials answers `400 invalid_grant`, which
proves the endpoint and the parameter shape.

With real credentials that grant **succeeds**: a Bearer token, 24 hours. The
read fails anyway. Every call to `/api/acled/read` returns
`403 {"message":"Access denied"}`, byte-identical with and without the Bearer
header — with no parameters, with `limit=1`, with a country filter, and on
`/api/deleted/read` too. The Authorization header survives the hop (checked
against a header echo), and the 403 carries ACLED's own Cloudflare and Drupal
headers rather than the egress proxy's, so it is ACLED refusing and not the
egress path.

Re-run **2026-09-14**: still refused, unchanged. That second attempt bought
evidence, and ACLED's own [myACLED FAQ](https://acleddata.com/myacled-faqs)
then supplied the answer outright. **API access is a membership tier, and the
account is on the tier that does not have it.** The FAQ's access-levels table
lists `API` as a feature of the **Research**, **Partner** and **Enterprise**
levels, and not of **Open**:

| Level | API |
| ----- | --- |
| Open | — |
| Research | ✓ |
| Partner | ✓ |
| Enterprise | ✓ |

Everything observed is exactly what that predicts. An Open account is a real,
fully logged-in account — so authentication succeeds by both documented
mechanisms — and the data route is gated on a feature the account does not
carry. There is no misconfiguration to find:

- **The token is genuinely accepted.** `GET /oauth/userinfo` with the Bearer
  header returns **200** and the account's own profile (`sub 218120`). The token
  is valid and the header is honoured; the refusal is specific to the data
  route, not to the credential.
- **Being logged in is not the problem.** ACLED's
  [API authentication guide](https://acleddata.com/reactivation/api-authentication)
  offers cookie authentication as the alternative to OAuth, and it works: `POST
  /user/login?_format=json` returns **200**, `current_user.uid` `218120` and a
  session cookie. Reusing that session on `/api/acled/read?limit=1` returns the
  identical `403 {"message":"Access denied"}`. Two supported authentication
  paths; one refusal.
- **The refusal is an access decision, not a bad route.** `/api/user/read` and
  `/api/client/read` return a *different* 403, in the API's own structured
  envelope: `{"status":403,"success":false,"count":0,"error":{"status":403,
  "message":"Invalid URL"}}`. `/api/acled/read` never says that, so it is a real
  route refused by an access check above it.

### One inference was wrong, and is withdrawn

An earlier pass here treated the access token's scope claim as evidence. The
token is an RS256 JWT (`iss https://acleddata.com/`, `aud acled`, `sub 218120`)
whose payload decodes without a secret, and its entire scope is
`["authenticated"]` — which looked like an account carrying no data-access role.

**That reasoning does not hold.** ACLED's API authentication guide instructs
every client to send `scope=authenticated` as a hardcoded parameter in the token
request. An entitled Research-level account's token would carry the same scope,
because that is the only scope ACLED's documented flow ever asks for. The claim
is a constant, not a signal, and it cannot distinguish an entitled account from
an unentitled one. It is recorded here rather than deleted because a rubric that
quietly drops its own wrong turns is not reproducible by a hostile analyst.

What the token probe did legitimately establish stands: the token is valid, and
`/oauth/userinfo` proves ACLED accepts it.

### What ACLED's error taxonomy does and doesn't tell you

Their [Elements of ACLED's API](https://acleddata.com/api-documentation/elements-acleds-api)
page separates three failures that all surface as a 403:

| Body | Documented cause |
| ---- | ---------------- |
| `Consent must be accepted in order to continue using the site when logged in.` | consent not accepted |
| `Please fill in all the required fields.` | profile incomplete |
| `Access denied` | not logged in, no administrator role, or no `API` access group |

We get the third, verbatim. The cookie test disposes of its first cause
directly — the account **is** logged in and is still denied — and consent and
incomplete profile each carry their own distinct message. What remains is the
`API` access group, which the FAQ now identifies for what it is: the mechanism
behind the membership tier. Open accounts are not in it. The same page documents
`_format`, which is honoured: `csv`, `json` and `xml` each return the refusal in
their own encoding. The endpoint routes and formats correctly; only the
authorisation fails.

The FAQ also confirms, independently, that the old scheme is genuinely gone
rather than merely undocumented: key-based access stopped on **2025-09-15**, and
no new keys are issued.

### The remedy: an access request, not a fix

This is not a bug to report and not a checkbox in the portal. It is a change of
membership level, and ACLED routes it to two addresses:

- **`access@acleddata.com`** — questions about your access level, and requests
  for a **trial** of extended access (their instruction: explain your business
  and use case).
- **`licensing@acleddata.com`** — organisations seeking a Partner or Enterprise
  licence.

The FAQ notes that once a new Partner or Enterprise licence is in place,
permissions take about **one working day** to propagate — so a read failing
immediately after an upgrade is not yet evidence of anything.

Research level is the cheapest tier that carries `API`, and is therefore the
thing to ask about first. Whether it is obtainable for this project — and at
what cost — is a decision for the account holder, not something this repo can
settle.

**What this means for the instrument:** ACLED is the declared *fallback* for
`nuclear_power_conflicts`; UCDP is the primary and now runs from free public
files. The fallback carries a membership cost the primary does not, so ACLED is
worth paying for only if UCDP proves insufficient.

### For ACLED, if the account holder wants to ask

Short, because it is a request rather than a bug report:

> **Account:** user ID 218120 (registered email on file), currently at the
> **Open** access level.
>
> We want programmatic access to `GET https://acleddata.com/api/acled/read`. The
> OAuth2 password grant at `/oauth/token` succeeds and returns a working token —
> `GET /oauth/userinfo` with it returns 200 and our correct profile — but every
> call to `/api/acled/read` returns `HTTP 403 {"message":"Access denied"}`.
> Cookie login via `/user/login?_format=json` also succeeds and receives the
> same refusal. We understand from the myACLED FAQ that this is expected: `API`
> is a Research, Partner and Enterprise feature and not an Open one.
>
> **Our question:** what is required to move this account to an access level
> that includes the API, and is a trial available? Our use case is a
> non-published, private research index of civilisational risk; we would use the
> API to count conflict events involving nuclear-armed states as primary or
> associated actors.

The honest consequence is worth stating plainly, because it is the opposite of
what a green-looking credential table would imply: **the read query has still
never been validated.** The parameter spelling (`actor1`, `actor1_where`,
`assoc_actor_1`, `assoc_actor_1_where`, `event_date`, `event_date_where`,
`limit`) is exactly as unverified as it was before the keys arrived — no read has
returned a body to check it against. An access level that carries the API is the
prerequisite; validating those parameters is the work after it, and nothing
these two runs did settles it.

Note what is **not** yet true: `acled_conflict` counts events per month with a
nuclear-armed state as a primary or associated actor. Associated-actor coding is
ACLED's judgement, inherited wholesale. It is a defensible proxy and it is not
the same thing as the rubric's `nuclear_power_conflicts`, which UCDP remains
primary for.

## UCDP — the primary, now running

ACLED turned out to be paywalled behind a membership tier. UCDP is the declared
**primary** for `nuclear_power_conflicts`, so it is the route that actually
unfreezes this dial. The triage's original ordering has been vindicated by cost
as well as by quality.

Two handlers, because one handler is one URL is one archived blob:

| Handler | File | Cadence | What it carries |
|---|---|---|---|
| `ucdp_ged` | newest `candidateged/GEDEvent_vYY_0_M.csv` | monthly | intensity — event counts and battle deaths |
| `ucdp_prio` | newest `ucdpprio/ucdp-prio-acd-NNN-csv.zip` | annual | structure — is a nuclear-armed state party to an active conflict |

Intensity without structure cannot tell a war starting from a war continuing,
which is exactly the distinction a nuclear dial has to make.

### No token needed — file downloads, not the API

Both handlers were first written against UCDP's API, which needs a free token
that is not self-service (requested by email from UCDP, 3–5 working days),
so for weeks neither had ever run. On 2026-09-23 it turned out UCDP publishes
the same releases as **plain files at <https://ucdp.uu.se/downloads/>, with no
token at all**. The handlers now read those. First runs, archived under
`data/raw/2026-09/`:

- `ucdp_ged` read `GEDEvent_v26_0_8.csv`: 1,806 events, 1,774 dated 2026-08.
  556 August events involve a nuclear-armed state, with 6,344 deaths.
  (Old counting rule. Since 2026-10-05 it counts state-based fighting with a
  nuclear-armed government on a side, or that government's attacks on
  civilians, UCDP's `best` deaths, spread over each event's date window:
  511.5 August events, 6,331 deaths. See
  [series.md](series.md#a-nuclear-sub-index-and-a-seam-in-the-source).)
- `ucdp_prio` read `ucdp-prio-acd-261-csv.zip`: 2,816 conflict-years to 2025,
  80 years with at least one nuclear-armed party, 15 such conflicts in 2025.

Field names are now observed rather than taken from documentation.

### The checks that replace the old ones

The API's hazard was a filter it silently ignored. A file has no filter, so the
hazard is a different one: **the wrong file**. The candidate file is renamed
every month, and the same page carries a January–June roll-up and `.xlsx`
twins that would all parse. So:

- Neither handler guesses a filename. Each reads the downloads page and takes
  the newest link matching an exact pattern; the archived `.meta.json` records
  which file that was. No match raises rather than falling back to a guess.
- `ucdp_ged` raises unless **most** events fall in the month the filename names.
  Tested against the January–June roll-up relabelled as a June file: refused
  (1,768 of 10,051).
- A candidate release also carries a few late revisions to earlier months.
  Those are reported, but labelled as partial revisions, never as that month's
  total.
- Both refuse an HTML body, a file missing the expected columns, and a result
  with no nuclear-armed party at all.

Nuclear-state matching happens in code, by name, on `side_a`, `side_b` and
`country` (`location` for the conflict list). A hostile analyst can read
exactly what was counted.

### What it is not yet

A handler feeding observations is not a wired dial. The anchor look in
`plan/source-candidates.md` shows why this must stay one sub-index: trailing
12-month deaths separate the quiet anchors from 2022-02 cleanly, then put 2024
at five times the invasion month. Nothing in `score_series.py` reads these yet.
History is backfilled from the full GED release plus this year's candidate
files — see [Series](series.md#a-nuclear-sub-index-and-a-seam-in-the-source),
including why event counts cannot be compared across that seam.

## The one that got away

**GAO Impoundment Control Act decisions** are arguably the best hard indicator in
the entire rubric: a nonpartisan legal finding that the executive unlawfully
withheld appropriated funds — dateable, countable, and damning when it fires.

There is no API, and gao.gov returned 403. It stays tier D, tracked by hand.
It is rare enough that this is survivable, and it is too good to drop.

The feed that looked like a way in, checked on 2026-09-24, is not one.
`gao.gov/rss/reports.xml` is live, but it carries audit reports only — none of
the B-numbered legal decisions — and only the latest 25 items, about a week.
Pulled monthly, it would see one week in four of the wrong documents, so it is
not wired. GAO's feed index and legal pages refuse scripts, and GovInfo's
"GAO Reports and Comptroller General Decisions" collection stops in 2008. That
last one is easy to misread: its collections endpoint filters on when a record
was last *modified*, so a "since 2020" query returns 1990s reports; filtering
by issue date through `/published` shows nothing after 2008.

So it is kept by hand, in `data/events/gao_ica_decisions.yml`: every decision
on GAO's Impoundment Control Act list from 2010 on, each confirmed against its
own GAO page and quoting GAO's conclusion, including the decisions that find
no violation. `tools/check_events.py` checks it in CI. On the first count: at
most one violation finding a year from 2010 to 2024, seven in 2025 — and
nothing on GAO's list after 29 September 2025, which is recorded as what the
list shows, not as a confirmed fact.

### Congress.gov: the key arrived, the dial didn't unfreeze

A `CONGRESS_API_KEY` became available 2026-09-21. The original triage note —
"Congress.gov API returned 403 (key-gated)" — turned out to describe exactly
what it said: the 403 body was `API_KEY_MISSING`, the same generic gate every
unauthenticated caller hits, not a tier wall like ACLED's. Re-probing with a
deliberately wrong key (no need to spend the real one) confirmed the header
path works: the error becomes `API_KEY_INVALID`, and `X-Api-Key` as a header
— never `api_key` in the query string — keeps the key out of the archived
URL, same discipline as everything else in this table.

That resolves the *auth* question. It does not resolve the *data* question,
because the two GAO/subpoena/IG-removal hard indicators aren't Congress.gov's
subject matter at all — Congress.gov covers what Congress does (bills,
committee activity, votes), not GAO's findings about the executive branch.

The closer candidate is the *soft* half of this sub_index — oversight hearing
volume — via `committee-meeting`. It looked promising enough to check against
the live OpenAPI spec (`api.congress.gov`, not just probed blind, the way the
UCDP field names had to be guessed at). Two facts killed it:

- The **list** endpoint (`/committee-meeting/{congress}/{chamber}`) returns
  only `chamber`, `congress`, `eventid`, `updateDate`, `url` per item. Whether
  a meeting is a `Hearing`, a `Markup`, or something else — the whole point —
  lives only on the **per-event detail** resource, one call per `eventId`.
- The list's only date filter, `fromDateTime`/`toDateTime`, filters
  `updateDate` — when the record last changed — not the meeting date. It
  cannot scope a calendar month of hearings either.

Getting a real monthly count means paging the entire ~2-year congress's
meeting list (hundreds to low thousands of events per chamber) and fetching
every event's detail to learn its type and date, and redoing that in full
every month rather than querying a month at a time. That is the
`who_gho`/`census_btos` failure mode from the working rules — an endpoint
that proves reachability, not the metric — with a real cost problem stacked
on top. **No handler is wired.** `dem_legislative_constraint` and the new
`dem_legislative_oversight_hearings` triage entry both stay tier D,
event-driven, in `method/v0.1/sources.yml`.

### A better lead, built 2026-10-02: impeachment resolutions that go nowhere

The user's own suggestion, checked before it was set aside for a later
session: does Congress.gov show articles of impeachment that get filed and
then simply die — referred to committee, no hearing, no vote, nothing?

Unlike `committee-meeting`, this one survives the same OpenAPI check that
killed the hearings idea. The `/bill` **list** response carries `title` and
`latestAction` inline — no per-item detail call needed just to find
candidates — and impeachment resolutions have a reliable tell: the title
starts `"Impeaching ..."`. (There is no keyword-search parameter anywhere in
this API — confirmed against every query parameter it defines — so this
match happens client-side, the same move this repo already makes for UCDP's
actor matching rather than trusting an unverified server-side filter.) For
the handful of resolutions that match in any given window, `/bill/.../
actions` gives a typed history — `IntroReferral`, `Committee`, `Floor`,
`Discharge`, `BecameLaw` — enough to tell "referred and never touched again"
from "got a hearing or a vote" without reading text by hand.

It's recorded as `dem_impeachment_resolutions`, tier B, in
`method/v0.1/sources.yml` — **promising, not validated**, since nothing above
has been run against a real key yet, and **not the same thing** as this
sub_index's declared hard indicators: it says whether Congress used its own
tool, not whether the executive conduct being impeached over was real. Folding
it into `rubric.yml` is a scored decision for later, not something this
session did quietly.

**The count itself is not the signal, and the user caught this before any
code got written.** This dial has been burned by exactly this shape of
mistake before: `press_freedom`'s incident count tracks protest *policing*,
not constraint on office, and a naive read of it would have scored May 2020
worse than a certified election six months later. A raw tally of impeachment
resolutions has the same failure mode — filing one is just Congress
complaining, and a high count could mean oversight is alive or that it has
curdled into theater; the number alone can't say which.

What distinguishes the two is what happens *after* filing. A resolution that
gets a real hearing or a real vote — win or lose — means the check fired;
that is evidence the score should hold or improve, not worsen. The actual
risk case is narrower: a resolution filed against documented misconduct that
gets referred to committee and then nothing, ever. So any future handler
here has to report filed-count and actioned-count as two separate numbers,
never collapse them into one "impeachments" figure — a single count would be
reproducing the press-freedom mistake with a new API.

**Built 2026-10-02, and the gap turned out to be the norm.** Handler
`congress_impeach`, history in `data/history/series/impeachment_resolutions.json`.
74 of 85 resolutions since 2015 were never acted on, whichever party filed,
so "filed then buried" is what usually happens, not a warning sign. The
three adoptions all came under divided government. The finding worth keeping
is the new target: 17 resolutions against federal judges since February 2025,
16 from the president's own party. Not wired into the dial; the anchor look is
in `docs/series.md`. One practical note: api.congress.gov answers Python's
default User-Agent with a bare 403, which looks like a key problem and isn't.
