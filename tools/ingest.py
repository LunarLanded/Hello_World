#!/usr/bin/env python3
"""Pull automatable indicator sources into data/raw/, hashed, and extract values.

    python tools/ingest.py                    # all handlers, current month
    python tools/ingest.py --only gistemp     # one handler
    python tools/ingest.py --month 2026-09    # archive under a specific month
    python tools/ingest.py --no-archive       # extract without writing raw/

Contract (settled in Phase 1, enforced here):

  * The raw response is archived BEFORE extraction, always, with a .meta.json
    sidecar carrying url, UTC fetch time, sha256, status and handler version.
    Readings must stay reproducible after upstream data is revised, relicensed
    or deleted — government datasets do disappear.
    THREE EXCEPTIONS. anthropic_aei, whose source files (up to 219 MB) exceed
    GitHub's 100 MB limit. It archives the rows it uses plus each file's
    commit-pinned URL, size and a SHA-256 verified against the published hash,
    so the exact bytes can still be re-fetched and proven. See that handler.
    aiid is the second: its weekly snapshot is 108 MB. It archives an extract
    with the snapshot's URL, size and SHA-256, and each member file's hash.
    vdem is the third: its R data file is 34 MB but 1 GB unpacked, of which
    it uses 22 columns. It archives those with the commit-pinned URL, size
    and SHA-256 of the file.

  * VALIDATE THE BODY, NEVER THE STATUS CODE ALONE. The source triage found two
    endpoints returning HTTP 200 without returning data: the BLS API with an
    exhausted quota, and a Census soft-404 serving an HTML error page as .xlsx.
    Every handler asserts something about the shape of what came back before it
    returns a value. `expect` in sources.yml is not documentation, it is the
    assertion.

  * A handler that fails does NOT abort the run. It records the failure and the
    month's file carries the gap explicitly. A silently stale value is worse
    than a visible hole.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import io
import json
import math
import os
import re
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field, asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
HANDLER_VERSION = "1"
USER_AGENT = "hard-deck-ingest/1 (+https://github.com/LunarLanded/Hello_World)"
TIMEOUT = 60
SECRETS_FILE = ROOT / ".env"


# --------------------------------------------------------------------------
# credentials
#
# Keys live in the environment, or in a gitignored .env at the repo root. They
# are NEVER committed, NEVER passed on the command line (argv is world-readable
# in /proc), and NEVER written into data/raw/. That last one is not theoretical:
# data/raw/**/*.meta.json IS committed and records the resolved URL, so a source
# that authenticates by query string would archive its own key into git history
# on the first run. redact() is what stops that.
# --------------------------------------------------------------------------

_SECRETS: dict[str, str] = {}


def load_secrets() -> None:
    """Read .env into _SECRETS. Real environment variables win over the file."""
    if SECRETS_FILE.exists():
        for line in SECRETS_FILE.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            _SECRETS[k.strip()] = v.strip().strip("\'\"")
    for k in list(_SECRETS) + [k for k in os.environ if k.startswith(("BLS_", "ACLED_", "UCDP_", "WTO_", "GTA_", "CONGRESS_", "COURTLISTENER_"))]:
        if os.environ.get(k):
            _SECRETS[k] = os.environ[k]


def secret(name: str) -> str | None:
    """Fetch a credential, and guarantee redact() can scrub whatever we hand out.

    The environment is the primary path in a cloud session, where variables are
    injected at container startup rather than read from .env. Registering the
    value here closes the gap: a var that reached us straight from os.environ
    would otherwise be usable but not redactable, which is the worst pairing."""
    value = _SECRETS.get(name) or os.environ.get(name) or None
    if value:
        _SECRETS[name] = value
    return value


def redact(text: str) -> str:
    """Replace every known secret value with a named placeholder.

    Applied to anything that leaves the process: archived URLs, printed logs and
    error strings. Upstream error bodies echo request parameters back more often
    than you would like.
    """
    for name, value in _SECRETS.items():
        if value and len(value) >= 8:
            text = text.replace(value, f"<{name}>")
    return text


class MissingCredential(Exception):
    """A handler needs a key that is not configured. Not a source failure."""


# --------------------------------------------------------------------------
# plumbing
# --------------------------------------------------------------------------

class SourceError(Exception):
    """A source could not be fetched or did not return what it promised."""


@dataclass
class Fetched:
    source_id: str
    url: str
    status: int
    content_type: str
    body: bytes
    fetched_at: str
    sha256: str

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


@dataclass
class Observation:
    source_id: str
    dial: str
    metric: str
    value: object
    unit: str = ""
    as_of: str = ""
    notes: str = ""
    provenance: dict = field(default_factory=dict)


HANDLERS: dict[str, dict] = {}


def handler(source_id: str, *, dial: str, url: str, expect: str, cadence: str,
            ext: str = "txt", note: str = "", requires: tuple[str, ...] = (),
            fetcher=None):
    """Register an extractor. `expect` is the assertion, in prose, for the log.

    `requires` names the environment variables the handler needs. A handler whose
    keys are absent is SKIPPED, not failed — an unconfigured source and a broken
    source are different facts and the month's file must not conflate them.

    `fetcher` overrides the default GET for sources that need a POST body or a
    token exchange. It takes (source_id, url) and returns a Fetched.
    """
    def deco(fn):
        HANDLERS[source_id] = {
            "fn": fn, "dial": dial, "url": url, "expect": expect,
            "cadence": cadence, "ext": ext, "note": note,
            "requires": requires, "fetcher": fetcher,
        }
        return fn
    return deco


def fetch(source_id: str, url: str, *, headers: dict | None = None,
          data: bytes | None = None) -> Fetched:
    """GET, or POST when `data` is given. Secrets belong in `headers` or `data`,
    never in `url` — the URL is archived and committed.

    Records the URL we ASKED for, not resp.geturl() — a redirect to a
    signed-storage backend (S3, Azure Blob) commonly appends its own temporary
    access token to the query string, and that resolved URL is exactly the
    kind of thing this function's own docstring warns against committing."""
    hdrs = {"User-Agent": USER_AGENT}
    hdrs.update(headers or {})
    req = urllib.request.Request(url, headers=hdrs, data=data)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read()
            return Fetched(
                source_id=source_id,
                url=url,
                status=resp.status,
                content_type=resp.headers.get("Content-Type", ""),
                body=body,
                fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                sha256=hashlib.sha256(body).hexdigest(),
            )
    except urllib.error.HTTPError as e:
        # The body of an error response is the diagnostic content, and this repo's
        # whole rule is that bodies beat status codes. Recording "HTTP 403" alone
        # cost a session: ACLED's refusal names its own cause in the body, and the
        # run log was throwing it away. Redacted and truncated — upstream errors
        # echo request parameters back more often than is comfortable.
        try:
            detail = e.read()[:300].decode("utf-8", "replace").strip()
        except Exception:
            detail = ""
        detail = " ".join(detail.split())
        raise SourceError(redact(
            f"HTTP {e.code} {e.reason}" + (f" — body: {detail}" if detail else " — empty body")
        )) from e
    except Exception as e:  # network, TLS, timeout
        raise SourceError(redact(f"{type(e).__name__}: {e}")) from e


def archive(f: Fetched, month: str, ext: str) -> Path:
    """An `ext` ending in .gz stores the body gzipped (data/README.md, "Archive
    growth"); sha256 and bytes stay those of the body as fetched, so the hash
    still proves the upstream file, and `stored` says how to get back to it."""
    out = RAW / month
    out.mkdir(parents=True, exist_ok=True)
    blob = out / f"{f.source_id}.{ext}"
    gz = ext.endswith(".gz")
    blob.write_bytes(gzip.compress(f.body, mtime=0) if gz else f.body)
    (out / f"{f.source_id}.meta.json").write_text(json.dumps({
        "source_id": f.source_id, "url": redact(f.url), "status": f.status,
        "content_type": f.content_type, "fetched_at": f.fetched_at,
        "sha256": f.sha256, "bytes": len(f.body),
        **({"stored": "gzip; sha256 and bytes are of the uncompressed body"} if gz else {}),
        "handler_version": HANDLER_VERSION,
    }, indent=2) + "\n")
    return blob


def assert_not_html(f: Fetched, expecting: str) -> None:
    """The soft-404 guard. A 200 carrying an HTML error page is the failure mode
    that cost the triage twice; refuse it explicitly rather than parsing on."""
    if "text/html" in f.content_type.lower() and "html" not in expecting.lower():
        raise SourceError(
            f"expected {expecting} but content-type is {f.content_type!r} "
            f"({len(f.body)} bytes) — almost certainly a soft-404 error page"
        )


_SSML_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_DOCREL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKGREL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _xlsx_sheet_rows(z: zipfile.ZipFile, sheet_name: str) -> dict[str, dict[str, str]]:
    """Read a worksheet by its tab NAME (resolved via workbook.xml + rels, not
    by guessing sheetN.xml) into {row_number: {col_letter: cell_text}}.

    Handles inline strings only (no sharedStrings.xml part) — the format this
    workbook actually ships in, checked against a live pull rather than assumed."""
    try:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rid = next((s.get(f"{_DOCREL_NS}id") for s in wb.iter(f"{_SSML_NS}sheet")
                    if s.get("name") == sheet_name), None)
        if rid is None:
            raise SourceError(f"no sheet named {sheet_name!r} in workbook")
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next((r.get("Target") for r in rels.iter(f"{_PKGREL_NS}Relationship")
                       if r.get("Id") == rid), None)
        if target is None:
            raise SourceError(f"sheet {sheet_name!r} (rId {rid}) has no relationship target")
        target = target.lstrip("/")
        if not target.startswith("xl/"):
            target = f"xl/{target}"
        sheet_xml = ET.fromstring(z.read(target))
    except KeyError as e:
        raise SourceError(f"xlsx missing expected part: {e}") from e
    except ET.ParseError as e:
        raise SourceError(f"malformed sheet XML: {e}") from e

    rows: dict[str, dict[str, str]] = {}
    for row in sheet_xml.iter(f"{_SSML_NS}row"):
        cells = {}
        for c in row.iter(f"{_SSML_NS}c"):
            ref = c.get("r")
            if not ref:
                continue
            col = "".join(ch for ch in ref if ch.isalpha())
            text_el = c.find(f"{_SSML_NS}is/{_SSML_NS}t")
            if text_el is None:
                text_el = c.find(f"{_SSML_NS}v")
            cells[col] = text_el.text or "" if text_el is not None else ""
        rows[row.get("r")] = cells
    return rows


# --------------------------------------------------------------------------
# handlers
# --------------------------------------------------------------------------

@handler("gistemp", dial="climate", ext="csv", cadence="monthly",
         url="https://data.giss.nasa.gov/gistemp/tabledata_v4/GLB.Ts+dSST.csv",
         expect="CSV whose header row begins Year,Jan,Feb",
         note="Carries the full monthly series from 1880 — the entire backfill.")
def _gistemp(f: Fetched) -> list[Observation]:
    assert_not_html(f, "CSV")
    lines = [ln for ln in f.text.splitlines() if ln.strip()]
    header_idx = next((i for i, ln in enumerate(lines)
                       if ln.startswith("Year,Jan,Feb")), None)
    if header_idx is None:
        raise SourceError("no 'Year,Jan,Feb' header row — format changed")
    rows = list(csv.DictReader(lines[header_idx:]))
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    obs = []
    for row in rows:
        year = (row.get("Year") or "").strip()
        if not year.isdigit():
            continue
        for i, m in enumerate(months, start=1):
            raw = (row.get(m) or "").strip()
            if not raw or set(raw) <= {"*"}:
                continue
            try:
                obs.append(Observation(
                    "gistemp", "climate", "temperature_anomaly",
                    float(raw), "degC vs 1951-1980", f"{year}-{i:02d}"))
            except ValueError:
                continue
    if len(obs) < 1000:
        raise SourceError(f"only {len(obs)} monthly values — series looks truncated")
    return obs


@handler("owid_co2", dial="climate", ext="csv", cadence="annual",
         url="https://ourworldindata.org/grapher/annual-co2-emissions-per-country.csv",
         expect="CSV with Entity, Year and an annual CO2 emissions column")
def _owid(f: Fetched) -> list[Observation]:
    assert_not_html(f, "CSV")
    rows = list(csv.DictReader(io.StringIO(f.text)))
    if not rows:
        raise SourceError("empty CSV")
    col = next((c for c in rows[0] if "emissions" in c.lower()), None)
    if col is None or "Entity" not in rows[0]:
        raise SourceError(f"unexpected columns: {list(rows[0])}")
    obs = []
    for r in rows:
        if r.get("Entity") != "World":
            continue
        try:
            obs.append(Observation("owid_co2", "climate", "global_co2_emissions",
                                   float(r[col]), "tonnes", r["Year"]))
        except (ValueError, KeyError):
            continue
    if not obs:
        raise SourceError("no 'World' rows found")
    return obs


@handler("epoch_models", dial="ai_shock", ext="csv", cadence="monthly",
         url="https://epoch.ai/data/notable_ai_models.csv",
         expect="CSV containing 'Training compute (FLOP)' and 'Publication date'",
         note="Also feeds top3_frontier_compute_share and independent_frontier_trainers.")
def _epoch(f: Fetched) -> list[Observation]:
    assert_not_html(f, "CSV")
    rows = list(csv.DictReader(io.StringIO(f.text)))
    if not rows:
        raise SourceError("empty CSV")
    cols = set(rows[0])
    need = {"Training compute (FLOP)", "Publication date", "Organization"}
    if not need <= cols:
        raise SourceError(f"missing columns {sorted(need - cols)}")
    obs = []
    for r in rows:
        flop, date = r.get("Training compute (FLOP)"), r.get("Publication date")
        if not flop or not date:
            continue
        try:
            obs.append(Observation(
                "epoch_models", "ai_shock", "training_compute",
                float(flop), "FLOP", date[:7],
                notes=(r.get("Organization") or "").strip()))
        except ValueError:
            continue
    if len(obs) < 50:
        raise SourceError(f"only {len(obs)} models with compute — looks truncated")
    return obs


@handler("federal_register", dial="democratic_integrity", ext="json", cadence="monthly",
         url=("https://www.federalregister.gov/api/v1/documents.json"
              "?per_page=1&conditions%5Btype%5D%5B%5D=PRESDOCU"),
         expect="JSON object with an integer 'count' and a 'results' list")
def _fedreg(f: Fetched) -> list[Observation]:
    assert_not_html(f, "JSON")
    d = json.loads(f.text)
    if not isinstance(d.get("count"), int) or not isinstance(d.get("results"), list):
        raise SourceError(f"unexpected payload keys: {sorted(d)[:8]}")
    return [Observation("federal_register", "democratic_integrity",
                        "presidential_documents_total", d["count"], "documents",
                        datetime.now(timezone.utc).strftime("%Y-%m"))]


def courtlistener_headers() -> dict:
    """CourtListener's v4 search answered anonymously when this was wired
    (2026-09-12: 29,881 results, no auth). By the health check of 2026-11-16 it
    answered HTTP 401 "Authentication credentials were not provided." The key
    is free (a courtlistener.com account, then the profile's API page) and
    travels as the header "Authorization: Token <key>", never in the URL."""
    key = secret("COURTLISTENER_API_KEY")
    return {"Authorization": f"Token {key}"} if key else {}


def _courtlistener_fetch(source_id: str, url: str) -> Fetched:
    return fetch(source_id, url, headers=courtlistener_headers())


@handler("courtlistener", dial="democratic_integrity", ext="json", cadence="monthly",
         url="https://www.courtlistener.com/api/rest/v4/search/?q=impoundment&type=o",
         requires=("COURTLISTENER_API_KEY",), fetcher=_courtlistener_fetch,
         expect="JSON object with an integer 'count' and a 'results' list",
         note="Narrows the haystack. Coding non-compliance still needs a person.")
def _courtlistener(f: Fetched) -> list[Observation]:
    assert_not_html(f, "JSON")
    d = json.loads(f.text)
    if not isinstance(d.get("count"), int):
        raise SourceError(f"no integer 'count' in payload: {sorted(d)[:8]}")
    return [Observation("courtlistener", "democratic_integrity",
                        "impoundment_opinions", d["count"], "opinions",
                        datetime.now(timezone.utc).strftime("%Y-%m"))]


@handler("press_freedom", dial="democratic_integrity", ext="json", cadence="monthly",
         url="https://pressfreedomtracker.us/api/edge/incidents/?limit=100",
         expect="JSON list of incidents, each carrying 'title'")
def _press(f: Fetched) -> list[Observation]:
    assert_not_html(f, "JSON")
    d = json.loads(f.text)
    items = d if isinstance(d, list) else d.get("results", [])
    if not items or "title" not in items[0]:
        raise SourceError("no incidents with a 'title' field")
    return [Observation("press_freedom", "democratic_integrity",
                        "press_incidents_returned", len(items), "incidents",
                        datetime.now(timezone.utc).strftime("%Y-%m"),
                        notes="page size capped; full counts need date-range paging")]


# ---- Congress.gov: impeachment resolutions, filed vs acted on --------------
#
# Articles of impeachment are ordinary House resolutions titled "Impeaching
# NAME, OFFICE, for ...". Congress.gov has no keyword search, so every House
# resolution of a Congress is listed (title and latest action come inline, 250
# a page) and matched client-side; each match's typed action history then says
# how far it got. Checked 2026-10-02 against all 8,166 House resolutions of the
# 114th-119th Congresses: every set of articles starts "Impeaching"; the other
# titles that mention impeachment are rules, inquiries, managers and
# expungements, and are listed in the archive as excluded rather than dropped
# unseen.
#
# Two numbers, never one (sources.yml, dem_impeachment_resolutions): a
# resolution that gets a hearing or a vote is the check WORKING; the risk
# signal is the gap — filed, then nothing after referral. And the target
# matters as much as the stage: from 2025 most resolutions name federal JUDGES
# who ruled against the executive, which is pressure on the courts, not a
# check on the executive. So each resolution is emitted with its target class
# (executive / judicial / unclassified) and the furthest stage it reached.

CONGRESS_API = "https://api.congress.gov/v3/bill"
CONGRESS_PAGE = 250
IMPEACH_TITLE = re.compile(r"^Impeaching\b")
# Titles that would mean the "Impeaching ..." convention has changed: refuse
# rather than silently miss articles filed under a new wording.
IMPEACH_DRIFT = re.compile(r"^(Articles? of impeachment|Impeachment of)\b", re.I)
# The office is named before the charges: "Impeaching NAME, OFFICE, for ...".
IMPEACH_CHARGE = re.compile(
    r",? (for|of) (the )?(high|abuse|usurping|endangering|dereliction|facilitating)\b|, for ")
IMPEACH_JUDICIAL = re.compile(r"\b(judge|justice|court)\b", re.I)
IMPEACH_EXECUTIVE = re.compile(
    r"\b(President|Secretary|Attorney|Director|Administrator|Commissioner)\b")
IMPEACH_STAGES = ("referred", "committee", "floor", "adopted")
# A title can name the person and no office ("Impeaching Joseph R. Biden.",
# H.Res.1532, 117th). Naming the sitting president is then an executive
# target; terms are fixed public fact, start date inclusive.
PRESIDENTS = (("Obama", "2009-01-20"), ("Trump", "2017-01-20"),
              ("Biden", "2021-01-20"), ("Trump", "2025-01-20"))
# A privileged resolution can be disposed of through a separate one. H.Res.503
# (118th, Biden) was sent to two committees when the House adopted H.Res.529,
# "Relating to the resolution (H. Res. 503) impeaching ...", 219-208; 503's own
# history shows only the re-referral. That adoption is a recorded House vote on
# the articles, so it counts as floor, never as adoption. "Providing for
# consideration" rules are not companions: the articles carry their own vote.
IMPEACH_COMPANION = re.compile(
    r"^Relating to the resolution \(H\. ?Res\. ?(\d+)\) impeaching", re.I)


def _congress_of(d: date) -> int:
    """The Congress sitting on a date (a new one starts 3 January of odd years)."""
    return (d.year - 1789) // 2 + 1 - (1 if d.year % 2 == 1 and d < date(d.year, 1, 3) else 0)


def _congress_get(source_id: str, url: str) -> tuple[Fetched, dict]:
    """GET one Congress.gov JSON page, key in the header. Retries a dropped
    connection (seen on 3 of ~50 requests while probing); never an HTTP error,
    whose body is the diagnosis."""
    for attempt in range(4):
        try:
            f = fetch(source_id, url, headers={"X-Api-Key": secret("CONGRESS_API_KEY") or ""})
            break
        except SourceError as e:
            if str(e).startswith("HTTP ") or attempt == 3:
                raise
            time.sleep(2 ** attempt)
    assert_not_html(f, "JSON")
    try:
        d = json.loads(f.text)
    except ValueError as e:
        raise SourceError(f"{redact(url)}: body is not JSON ({len(f.body)} bytes)") from e
    if "error" in d:
        raise SourceError(f"{redact(url)}: {str(d['error'])[:200]}")
    return f, d


def _president_on(day: str) -> str:
    return [name for name, start in PRESIDENTS if start <= day][-1]


def impeach_target(title: str, introduced: str) -> str:
    office = title[len("Impeaching "):]
    m = IMPEACH_CHARGE.search(office)
    office = office[:m.start()] if m else office
    judicial, executive = IMPEACH_JUDICIAL.search(office), IMPEACH_EXECUTIVE.search(office)
    if judicial and not executive:
        return "judicial"
    if executive and not judicial:
        return "executive"
    if not judicial and re.search(rf"\b{_president_on(introduced)}\b", office):
        return "executive"
    return "unclassified"


def impeach_stage(actions: list[dict]) -> str:
    """Furthest stage reached. Subcommittee referrals, sponsor remarks and a
    notice of intent to offer are not action on the resolution; a markup,
    hearing or report is (committee); consideration or a recorded vote on the
    floor, including a vote to table or refer it, is (floor); passing the House
    is impeachment (adopted)."""
    stage = 0
    for a in actions:
        if a.get("via"):                 # a companion's adoption: floor, not adoption
            stage = max(stage, 2)
            continue
        kind, text, code = a.get("type"), a.get("text") or "", str(a.get("actionCode") or "")
        if not kind or not a.get("actionDate"):
            raise SourceError(f"action without type or date: {str(a)[:150]}")
        if code == "8000" or text.startswith("Passed/agreed to in House"):
            stage = max(stage, 3)
        elif kind == "Floor" and text.startswith(("Considered", "On motion", "On agreeing",
                                                  "Failed of passage")):
            stage = max(stage, 2)
        elif kind == "Committee" and not text.startswith(("Referred to", "Rereferred")):
            stage = max(stage, 1)
    return IMPEACH_STAGES[stage]


def impeachment_resolutions(source_id: str, congresses) -> Fetched:
    """Every House resolution of each Congress, paged whole and checked whole,
    plus the action history of each set of articles, assembled into one
    archived document."""
    parts: list = []
    resolutions: list = []
    excluded: list = []
    for c in congresses:
        bills: list = []
        count = None
        while count is None or len(bills) < count:
            url = (f"{CONGRESS_API}/{c}/hres?format=json&limit={CONGRESS_PAGE}"
                   f"&offset={len(bills)}")
            f, d = _congress_get(source_id, url)
            page, n = d.get("bills"), (d.get("pagination") or {}).get("count")
            if not isinstance(page, list) or not isinstance(n, int):
                raise SourceError(f"{c}th Congress: no bills[]/pagination.count")
            if count is not None and n != count:
                raise SourceError(f"{c}th Congress: count moved {count} -> {n} while paging")
            if not page:
                raise SourceError(f"{c}th Congress: empty page at offset {len(bills)} of {n}")
            count = n
            bills.extend(page)
            parts.append({"url": url, "rows": len(page), "sha256": f.sha256})
        numbers = [b.get("number") for b in bills]
        if len(set(numbers)) != len(numbers) or len(bills) != count:
            raise SourceError(f"{c}th Congress: {len(bills)} rows, {len(set(numbers))} distinct, "
                              f"count {count} — paging repeated or skipped rows")
        stray = [b for b in bills if b.get("congress") != c or b.get("type") != "HRES"]
        if stray:
            raise SourceError(f"{c}th Congress: {len(stray)} rows not H.Res. of this Congress")
        companions: dict[str, list[str]] = {}
        for b in bills:
            m = IMPEACH_COMPANION.match(b.get("title") or "")
            if m:
                companions.setdefault(m.group(1), []).append(str(b["number"]))
        for b in bills:
            title = b.get("title") or ""
            if IMPEACH_DRIFT.search(title):
                raise SourceError(f"H.Res.{b['number']} ({c}th) is titled {title[:80]!r} — "
                                  "the 'Impeaching ...' title convention has changed")
            if not IMPEACH_TITLE.search(title):
                if "impeach" in title.lower():
                    excluded.append({"congress": c, "number": b["number"], "title": title})
                continue
            url = f"{CONGRESS_API}/{c}/hres/{b['number']}/actions?format=json&limit={CONGRESS_PAGE}"
            f, d = _congress_get(source_id, url)
            actions, n = d.get("actions"), (d.get("pagination") or {}).get("count")
            if not isinstance(actions, list) or n != len(actions):
                raise SourceError(f"H.Res.{b['number']} ({c}th): got "
                                  f"{len(actions or [])} of {n} actions")
            parts.append({"url": url, "rows": n, "sha256": f.sha256})
            for cn in companions.get(str(b["number"]), []):
                url = f"{CONGRESS_API}/{c}/hres/{cn}/actions?format=json&limit={CONGRESS_PAGE}"
                f, d = _congress_get(source_id, url)
                ca, n = d.get("actions"), (d.get("pagination") or {}).get("count")
                if not isinstance(ca, list) or n != len(ca):
                    raise SourceError(f"companion H.Res.{cn} ({c}th): got "
                                      f"{len(ca or [])} of {n} actions")
                parts.append({"url": url, "rows": n, "sha256": f.sha256})
                actions = actions + [{**a, "via": f"H.Res.{cn}"} for a in ca
                                     if str(a.get("actionCode")) == "8000"
                                     or (a.get("text") or "").startswith("Passed/agreed to in House")]
            # Who filed it: the list omits the sponsor, and a resolution from the
            # House majority's side is a different fact from a minority protest.
            url = f"{CONGRESS_API}/{c}/hres/{b['number']}?format=json"
            f, d = _congress_get(source_id, url)
            bill = d.get("bill") or {}
            if str(bill.get("number")) != str(b["number"]) or bill.get("congress") != c:
                raise SourceError(f"H.Res.{b['number']} ({c}th): detail returned "
                                  f"{bill.get('congress')}/{bill.get('number')}")
            sponsors = bill.get("sponsors") or []
            if len(sponsors) != 1 or not sponsors[0].get("party"):
                raise SourceError(f"H.Res.{b['number']} ({c}th): sponsors {str(sponsors)[:120]}")
            parts.append({"url": url, "rows": 1, "sha256": f.sha256})
            resolutions.append({
                "congress": c, "number": b["number"], "title": title,
                "introducedDate": b.get("introducedDate"),
                "sponsor": sponsors[0].get("fullName"),
                "sponsor_party": sponsors[0]["party"],
                "latestAction": b.get("latestAction"), "actions": actions})
    body = json.dumps({"_assembled_by": "tools/ingest.py", "_requests": parts,
                       "resolutions": resolutions, "excluded_mentions": excluded},
                      separators=(",", ":")).encode()
    return Fetched(source_id=source_id, url=f"{CONGRESS_API}/{{congress}}/hres",
                   status=200, content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


def _impeach_fetch(source_id: str, url: str) -> Fetched:
    # This Congress and the last, so a trailing two years is always whole.
    now = _congress_of(datetime.now(timezone.utc).date())
    return impeachment_resolutions(source_id, (now - 1, now))


@handler("congress_impeach", dial="democratic_integrity", ext="json", cadence="monthly",
         url=f"{CONGRESS_API}/{{congress}}/hres", requires=("CONGRESS_API_KEY",),
         fetcher=_impeach_fetch,
         expect=("every H.Res. of the current and previous Congress, paged to "
                 "pagination.count with no repeats; each 'Impeaching ...' resolution "
                 "with its full action history and one sponsor with a party; every "
                 "one dated and target-classified"),
         note=("Impeachment resolutions by target (executive / judicial) and furthest "
               "stage reached. Two numbers, never one — see sources.yml."))
def _congress_impeach(f: Fetched) -> list[Observation]:
    d = json.loads(f.text)
    obs = []
    for r in d["resolutions"]:
        when = r.get("introducedDate") or ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", when):
            raise SourceError(f"H.Res.{r['number']} ({r['congress']}th): introducedDate {when!r}")
        target = impeach_target(r["title"], when)
        obs.append(Observation(
            "congress_impeach", "democratic_integrity", f"impeachment_{target}",
            impeach_stage(r["actions"]), "furthest stage", when,
            notes=(f"H.Res.{r['number']}, {r['congress']}th Congress, sponsor "
                   f"{r['sponsor_party']}: {r['title'][:120]}")))
    return sorted(obs, key=lambda o: o.as_of)


# ---- V-Dem: expert-coded democracy indices, annual --------------------------
#
# Varieties of Democracy (V-Dem Institute, Gothenburg) is the first baseline the
# rubric names for democratic_integrity, and its indices sit under four of the
# dial's sub-indices as the "soft" input: judicial constraints on the executive
# (judicial_constraint), legislative constraints (legislative_constraint), rule
# of law (rule_of_law_symmetry), freedom of expression and alternative sources
# of information (press_freedom). Plus the Liberal Democracy Index itself, the
# electoral democracy index, and the four-way regime type (Regimes of the
# World: 0 closed autocracy, 1 electoral autocracy, 2 electoral democracy,
# 3 liberal democracy). Every index is 0-1, and V-Dem publishes a 68% interval
# (_codelow, _codehigh) for each; those are kept, because a year-on-year move
# smaller than the interval is not a move.
#
# WHERE IT COMES FROM. V-Dem's website hands out its files only through a form
# asking for an email address and acceptance of terms; this handler does not
# fill that form in on anyone's behalf. V-Dem also publishes the same data, its
# Country-Year Full+Others file, in its own R package on GitHub
# (vdeminstitute/vdemdata, GPL-3), and GitHub's raw-file host is reachable. So
# the handler reads HEAD's commit from the repository's git refs, fetches
# data/vdem.RData AT THAT COMMIT (a URL that will always return the same
# bytes), and records the commit, the file's SHA-256 and the package version.
#
# EXTRACT, NOT RAW. The .RData is 34 MB compressed and 1 GB in memory, 4,618
# columns; reading it needs the `rdata` package and about 4.5 GB of RAM for
# half a minute (measured 2026-10-05). Archived: the columns above, every
# country, from VDEM_FIRST_YEAR, as gzipped JSON.
#
# ANNUAL, AND REWRITTEN EVERY RELEASE. Each yearly release (v16: March 2026,
# data to the end of 2025) re-runs V-Dem's measurement model over the whole
# history, so the 2016 figure in v16 is not the 2016 figure in v15. A series
# built from this file is "as of v16", whole; never splice releases. Most
# indicators are coded as of 31 December of the year.
VDEM_REPO = "https://github.com/vdeminstitute/vdemdata"
VDEM_RAW = "https://raw.githubusercontent.com/vdeminstitute/vdemdata/{commit}/{path}"
VDEM_INDICES = {
    # V-Dem variable: what it is in this rubric
    "v2x_libdem": "Liberal Democracy Index",
    "v2x_polyarchy": "Electoral Democracy Index",
    "v2x_jucon": "judicial constraints on the executive (judicial_constraint)",
    "v2xlg_legcon": "legislative constraints on the executive (legislative_constraint)",
    "v2x_rule": "rule of law (rule_of_law_symmetry)",
    "v2x_freexp_altinf": "freedom of expression and alternative information (press_freedom)",
}
VDEM_REGIMES = {0: "closed autocracy", 1: "electoral autocracy",
                2: "electoral democracy", 3: "liberal democracy"}
VDEM_FIRST_YEAR = 1990
VDEM_MAX_LAG_YEARS = 2     # a March release covers last year; older means stalled
VDEM_MIN_COUNTRIES = 170   # in the newest year; v16 has 179 every year since 2011
VDEM_MAX_FALL = 2          # countries lost in one year (1990-2025: never any)


def _vdem_head(source_id: str) -> str:
    """HEAD's commit, from git's own smart-HTTP ref advertisement."""
    f = fetch(source_id, VDEM_REPO + "/info/refs?service=git-upload-pack")
    if "git-upload-pack-advertisement" not in f.content_type:
        raise SourceError(f"refs: content-type {f.content_type!r}, not a git ref list")
    m = re.search(rb"([0-9a-f]{40}) HEAD\x00", f.body)
    if not m:
        raise SourceError("refs: no HEAD in the advertisement")
    return m.group(1).decode()


def vdem_extract(source_id: str) -> Fetched:
    """Fetch V-Dem's country-year file at a pinned commit; return the extract."""
    try:
        import rdata  # only this handler needs it; the rest of ingest is stdlib
    except ImportError as e:
        raise SourceError("the rdata package is not installed (pip install -r requirements.txt)") from e
    commit = _vdem_head(source_id)
    desc = fetch(source_id, VDEM_RAW.format(commit=commit, path="DESCRIPTION"))
    m = re.search(r"^Version:\s*(\S+)", desc.text, re.MULTILINE)
    if not m or not re.search(r"^Package:\s*vdemdata\s*$", desc.text, re.MULTILINE):
        raise SourceError("DESCRIPTION is not vdemdata's, or carries no Version")
    version = m.group(1)

    url = VDEM_RAW.format(commit=commit, path="data/vdem.RData")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            raw = resp.read()
            declared = resp.headers.get("Content-Length")
    except urllib.error.HTTPError as e:
        raise SourceError(f"HTTP {e.code} {e.reason} for {url}") from e
    except Exception as e:
        raise SourceError(f"{type(e).__name__}: {e}") from e
    if declared and int(declared) != len(raw):
        raise SourceError(f"vdem.RData: {len(raw)} bytes of {declared} — a short read")
    if raw[:2] != b"\x1f\x8b":
        raise SourceError(f"vdem.RData is not gzip ({raw[:16]!r}) — LFS pointer or error page")

    try:
        df = rdata.conversion.convert(rdata.parser.parse_data(raw))["vdem"]
    except Exception as e:
        raise SourceError(f"vdem.RData unreadable: {type(e).__name__}: {e}") from e
    cols = ["country_text_id", "country_name", "year", "v2x_regime"] + [
        v + s for v in VDEM_INDICES for s in ("", "_codelow", "_codehigh")]
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise SourceError(f"columns missing from vdem: {missing}")
    df = df[df["year"] >= VDEM_FIRST_YEAR][cols]

    def cell(x):
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return None
        return x.item() if hasattr(x, "item") else x
    rows = [[cell(x) for x in r] for r in df.itertuples(index=False)]
    for r in rows:
        r[2] = int(r[2])
        r[3] = None if r[3] is None else int(r[3])
    body = json.dumps({
        "_assembled_by": "tools/ingest.py",
        "_note": ("EXTRACT, NOT RAW: the columns below from V-Dem's Country-Year "
                  "Full+Others dataset, every country, from "
                  f"{VDEM_FIRST_YEAR}. The file's commit-pinned url, byte count "
                  "and sha256 are recorded so it can be re-fetched and checked."),
        "file": {"url": url, "commit": commit, "package_version": version,
                 "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()},
        "license": "V-Dem data: CC BY-SA 4.0 (v-dem.net); vdemdata package: GPL-3",
        "indices": VDEM_INDICES, "regimes": {str(k): v for k, v in VDEM_REGIMES.items()},
        "columns": cols, "rows": sorted(rows, key=lambda r: (r[0], r[2]))},
        separators=(",", ":")).encode()
    return Fetched(source_id=source_id, url=url, status=200,
                   content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


def _vdem_fetch(source_id: str, url: str) -> Fetched:
    return vdem_extract(source_id)


def vdem_years(f: Fetched) -> dict[str, dict]:
    """Per year: the US on every index with its interval, and the world as a
    count of countries by regime type and the mean Liberal Democracy Index."""
    doc = json.loads(f.text)
    rows = [dict(zip(doc["columns"], r)) for r in doc["rows"]]
    seen: set = set()
    for r in rows:
        key = (r["country_text_id"], r["year"])
        if key in seen:
            raise SourceError(f"{key}: two rows for one country-year")
        seen.add(key)
        if r["v2x_regime"] is not None and r["v2x_regime"] not in VDEM_REGIMES:
            raise SourceError(f"{key}: regime {r['v2x_regime']!r} not 0-3")
        for v in VDEM_INDICES:
            x, lo, hi = r[v], r[v + "_codelow"], r[v + "_codehigh"]
            if x is None:
                continue
            if not 0 <= x <= 1:
                raise SourceError(f"{key} {v}: {x} outside 0-1")
            if lo is not None and hi is not None and not lo - 1e-9 <= x <= hi + 1e-9:
                raise SourceError(f"{key} {v}: {x} outside its own interval {lo}-{hi}")
    out: dict[str, dict] = {}
    prev = 0
    for y in sorted({r["year"] for r in rows}):
        yr = [r for r in rows if r["year"] == y]
        lib = [r["v2x_libdem"] for r in yr if r["v2x_libdem"] is not None]
        if len(lib) < prev - VDEM_MAX_FALL:
            raise SourceError(f"{y}: {len(lib)} countries scored, {prev} the year before "
                              f"— the file is partial")
        prev = len(lib)
        us = [r for r in yr if r["country_text_id"] == "USA"]
        if len(us) != 1 or us[0]["v2x_libdem"] is None:
            raise SourceError(f"{y}: no US row")
        u = us[0]
        out[str(y)] = {
            "us": {v: [u[v], u[v + "_codelow"], u[v + "_codehigh"]] for v in VDEM_INDICES}
                  | {"regime": VDEM_REGIMES[u["v2x_regime"]]},
            "world": {"countries": len(lib),
                      "mean_libdem": round(sum(lib) / len(lib), 3)}
                     | {VDEM_REGIMES[k].replace(" ", "_"): sum(1 for r in yr if r["v2x_regime"] == k)
                        for k in VDEM_REGIMES},
        }
    newest = max(out)
    if int(newest) < datetime.now(timezone.utc).year - VDEM_MAX_LAG_YEARS:
        raise SourceError(f"newest year is {newest} — the package has stopped updating")
    if out[newest]["world"]["countries"] < VDEM_MIN_COUNTRIES:
        raise SourceError(f"{newest}: only {out[newest]['world']['countries']} countries "
                          f"scored — the file is partial")
    return out


@handler("vdem", dial="democratic_integrity", ext="json.gz", cadence="annual",
         url=VDEM_REPO, fetcher=_vdem_fetch,
         expect=("vdem.RData at a commit read from the repo's refs, gzip, full length; "
                 "all named columns present; one row per country-year; every index "
                 "in 0-1 and inside its own interval; a US row every year; no year losing "
                 "more than 2 countries; 170+ countries and within 2 years at the newest"),
         note=("V-Dem expert-coded indices, annual, as of one release (each release "
               "re-estimates all history). The rubric's named baseline for "
               "democratic_integrity; see docs/series.md."))
def _vdem(f: Fetched) -> list[Observation]:
    rel = json.loads(f.text)["file"]["package_version"]
    obs = []
    for y, r in vdem_years(f).items():
        for v, (x, lo, hi) in ((k, r["us"][k]) for k in VDEM_INDICES):
            obs.append(Observation("vdem", "democratic_integrity", f"us_{v}", x,
                                   "V-Dem index, 0-1", y,
                                   notes=f"68% interval {lo}-{hi}; v{rel}"))
        obs.append(Observation("vdem", "democratic_integrity", "us_regime",
                               r["us"]["regime"], "Regimes of the World", y,
                               notes=f"v{rel}"))
        w = r["world"]
        obs.append(Observation("vdem", "democratic_integrity", "world_mean_libdem",
                               w["mean_libdem"], "V-Dem index, 0-1, country mean", y,
                               notes=f"{w['countries']} countries; v{rel}"))
        obs.append(Observation("vdem", "democratic_integrity", "world_liberal_democracies",
                               w["liberal_democracy"], "countries", y, notes=f"v{rel}"))
    return obs


# ---- H5N1 human cases (WHO, via Our World in Data) -----------------------
#
# Monthly human H5N1 cases reported to WHO since 1997, by country and region.
# OWID republishes WHO Global Influenza Programme's case table as a clean CSV;
# the original is a PDF. Cross-checked 2026-09-23: OWID's World total for
# 2003-01..2026-01 is 998, against 993 in WHO's own cumulative table to
# 2026-01-26 — close, not exact, and the gap is not in January 2026 (one case),
# so it is month assignment or revision, not the cut-off date.
#
# A CASE COUNT IS PARTLY A TESTING COUNT. OWID's own subtitle: only a small
# fraction of potential cases are tested. The 2024 peak (82, of which 67 US) was
# mostly mild illness in dairy and poultry workers under active testing. And the
# United States left WHO on 2026-01-22: no US case appears after 2025-02, and
# from 2026 an absent US case cannot be told apart from an unreported one.
#
# It also cannot see what the biological dial actually turns on: sustained
# human-to-human transmission. It is one pathogen's spillover count.
#
# STALLED AT 2026-07, AND THE STALL IS UPSTREAM OF OWID. Traced 2026-12-17:
# OWID's indicator metadata (api.ourworldindata.org/v1/indicators/904798)
# says it last pulled on 2026-07-27, and its origin is not WHO directly but
# CDC's chart "Global Human Cases with Avian Influenza A(H5N1), 1997-2026"
# (cdc.gov/bird-flu/php/surveillance/chart-epi-curve-ah5n1.html), whose data
# file, past-reported-global-cases_2.json, was last modified 2026-07-20. The
# page still says "updated biweekly on Fridays" and is dated 2026-07-13. So
# the chain is WHO -> CDC -> OWID, and CDC stopped republishing in July — six
# months after the US left WHO. WHO's own figures carry on: see who_wpro_h5n1
# below, which now carries the series forward. This handler is kept, and
# still fails on purpose, so that it starts working again if CDC resumes.
#
# The licence is WHO's, CC BY-NC-SA 3.0 IGO per OWID's origin record, not
# OWID's usual CC BY 4.0 (data/reference/redistribution.yml).
H5N1_URL = "https://ourworldindata.org/grapher/h5n1-flu-reported-cases.csv"
H5N1_COLUMN = "Human cases with highly pathogenic avian influenza A/H5N1 (monthly)"
H5N1_REGIONS = ["Africa", "Asia", "Europe", "North America", "South America", "Oceania"]
H5N1_MAX_LAG_MONTHS = 4   # OWID updates every month or two; older means stalled


@handler("owid_h5n1", dial="biological", ext="csv", cadence="monthly", url=H5N1_URL,
         expect=("CSV Entity,Code,Month,<cases column>; World equal to the sum of "
                 "the six regions every month; consecutive months to within 4 of today"),
         note=("One pathogen's spillover count, partly a testing count — see "
               "pandemic_potential_outbreaks in sources.yml and docs/series.md."))
def _owid_h5n1(f: Fetched) -> list[Observation]:
    assert_not_html(f, "CSV")
    rows = list(csv.DictReader(io.StringIO(f.text.lstrip("\ufeff"))))
    if not rows or list(rows[0]) != ["Entity", "Code", "Month", H5N1_COLUMN]:
        raise SourceError(f"unexpected columns: {list(rows[0]) if rows else 'no rows'}")
    cases: dict[str, dict[str, int]] = {}
    for r in rows:
        try:
            n = int(float(r[H5N1_COLUMN]))
        except ValueError as e:
            raise SourceError(f"non-numeric count for {r['Entity']} {r['Month']}") from e
        if n < 0 or len(r["Month"]) != 7:
            raise SourceError(f"bad row: {r['Entity']} {r['Month']} {n}")
        cases.setdefault(r["Month"], {})[r["Entity"]] = n

    months = sorted(cases)
    if any("World" not in cases[m] for m in months):
        raise SourceError("a month has no World row")
    for a, b in zip(months, months[1:]):
        if _shift(a, 1) != b:
            raise SourceError(f"months not consecutive: {a} then {b}")
    # The internal-consistency check: OWID's World must be the sum of its
    # regions. A partial file, or a region silently dropped, breaks it.
    for m in months:
        regional = sum(cases[m].get(r, 0) for r in H5N1_REGIONS)
        if cases[m]["World"] != regional:
            raise SourceError(f"{m}: World {cases[m]['World']} != regions {regional}")
    now = datetime.now(timezone.utc).strftime("%Y-%m")
    if months[-1] < _shift(now, -H5N1_MAX_LAG_MONTHS):
        raise SourceError(f"latest month is {months[-1]} — the file has stopped updating")

    obs = []
    for m in months:
        obs.append(Observation("owid_h5n1", "biological", "h5n1_cases",
                               cases[m]["World"], "human cases", m))
        for country, n in sorted(cases[m].items()):
            if n and country not in H5N1_REGIONS and country != "World":
                obs.append(Observation("owid_h5n1", "biological", "h5n1_cases_country",
                                       n, "human cases", m, notes=country))
    return obs


# ---- H5N1 human cases: WHO's own running total ---------------------------
#
# Replaces owid_h5n1 going forward (that file stalled at 2026-07 because CDC,
# its upstream, stopped updating; see above). WHO's Western Pacific office
# publishes an Avian Influenza Weekly Update every Friday, and each one
# restates WHO's GLOBAL tally in one fixed sentence:
#
#   "Globally, from 1 January 2003 to 18 November 2026, 1 009 cases of human
#    infection with avian influenza A(H5N1) virus were reported from 25
#    countries. Of these 1 009 cases, 480 were fatal (CFR of 47.6%)."
#
# The handler takes that sentence: cumulative cases, deaths, countries, and
# the cut-off date WHO gives. Monthly new cases are the difference between
# successive monthly archives.
#
# NOT THE SAME COUNT AS owid_h5n1, so the two must never be spliced. OWID/CDC
# assign a case to its month of onset and add cases as soon as they are
# known; WHO's tally moves only when WHO HQ re-issues its cumulative table,
# which happens every one to two months (the cut-off date can stand still for
# eight weeks), and lags publication by three to eight weeks. Checked against
# OWID on 2026-12-17 over 15 monthly updates (2025-02 to 2026-12): WHO's
# total sat 1 to 12 cases BELOW OWID's at the same month, the gap narrowing
# from 12 (2024-12) to 1 (2026-10) as WHO caught up. Both moved together.
#
# The update's own number and date are in the index page's links; the PDF's
# link (with a version query) is on the publication's page. Three requests,
# each checked: the index must list at least one update, the page must carry
# exactly one cdn.who.int ai_YYYYMMDD.pdf, and the body must be a PDF.
WPRO_AI_INDEX = "https://www.who.int/westernpacific/emergencies/surveillance/avian-influenza"
WPRO_AI_ITEM = "https://www.who.int/westernpacific/publications/m/item/"
WPRO_AI_SLUG = re.compile(r"avian-influenza-weekly-update---(\d+)--(\d{1,2})-([a-z]+)-(\d{4})")
WPRO_AI_PDF = re.compile(r"https://cdn\.who\.int/media/docs/default-source/wpro---documents/"
                         r"emergency/surveillance/avian-influenza/ai_\d{8}\.pdf")
WPRO_H5N1_SENTENCE = re.compile(
    r"Globally, from 1 January 2003 to (\d{1,2} [A-Z][a-z]+ \d{4}) ?, ([\d ]+?) cases of human "
    r"infection with avian influenza A\(H5N1\) virus were reported from (\d+) countries\. "
    r"Of these ([\d ]+?) cases, ([\d ]+?) were fatal")
WPRO_H5N1_FLOOR = 1009          # WHO's total to 2026-11-18; a running total cannot fall
WPRO_H5N1_MAX_LAG_DAYS = 120    # cut-off can stand still ~8 weeks and lags ~8 more


def _wpro_ai_fetch(source_id: str, url: str) -> Fetched:
    """Index page -> newest weekly update's page -> that update's PDF."""
    idx = fetch(source_id, url)
    slugs = {int(m.group(1)): m.group(0) for m in WPRO_AI_SLUG.finditer(idx.text)}
    if not slugs:
        raise SourceError("index page lists no Avian Influenza Weekly Update")
    newest = slugs[max(slugs)]
    page = fetch(source_id, WPRO_AI_ITEM + newest)
    pdfs = sorted(set(WPRO_AI_PDF.findall(page.text)))
    if len(pdfs) != 1:
        raise SourceError(f"{newest}: expected one update PDF on its page, found {pdfs}")
    return fetch(source_id, pdfs[0])


@handler("who_wpro_h5n1", dial="biological", ext="pdf", cadence="weekly",
         url=WPRO_AI_INDEX, fetcher=_wpro_ai_fetch,
         expect=("the newest WPRO Avian Influenza Weekly Update as a PDF, holding WHO's "
                 "global H5N1 sentence once; total not below the last known; cut-off "
                 f"within {WPRO_H5N1_MAX_LAG_DAYS} days"),
         note=("WHO's own cumulative H5N1 tally; carries the series on after owid_h5n1 "
               "stalled. A different count from OWID's — never splice the two."))
def _who_wpro_h5n1(f: Fetched) -> list[Observation]:
    assert_not_html(f, "PDF")
    if not f.body.startswith(b"%PDF"):
        raise SourceError(f"not a PDF (first bytes {f.body[:8]!r})")
    try:
        import pypdf  # only this handler needs it
    except ImportError as e:
        raise SourceError("pypdf not installed — pip install -r requirements.txt") from e
    try:
        reader = pypdf.PdfReader(io.BytesIO(f.body))
        text = " ".join(pg.extract_text() or "" for pg in reader.pages)
    except Exception as e:  # pypdf raises a zoo of types on a damaged file
        raise SourceError(f"PDF could not be read: {e}") from e
    text = re.sub(r"\s+", " ", text)
    found = WPRO_H5N1_SENTENCE.findall(text)
    if len({m for m in found}) != 1:
        raise SourceError(f"expected WHO's global H5N1 sentence once, found {len(found)} — "
                          "the update's wording has changed")
    cutoff_s, cases_s, countries_s, again_s, deaths_s = found[0]
    num = lambda x: int(x.replace(" ", ""))
    cases, countries, deaths = num(cases_s), int(countries_s), num(deaths_s)
    if num(again_s) != cases:
        raise SourceError(f"sentence disagrees with itself: {cases} then {num(again_s)} cases")
    try:
        cutoff = datetime.strptime(cutoff_s, "%d %B %Y").date()
    except ValueError as e:
        raise SourceError(f"unreadable cut-off date {cutoff_s!r}") from e
    if cases < WPRO_H5N1_FLOOR:
        raise SourceError(f"global total {cases} is below {WPRO_H5N1_FLOOR}, WHO's total "
                          "to 2026-11-18 — a running total cannot fall")
    if not (0 <= deaths <= cases) or not (20 <= countries <= 60):
        raise SourceError(f"implausible: {cases} cases, {deaths} deaths, {countries} countries")
    lag = (datetime.now(timezone.utc).date() - cutoff).days
    if lag > WPRO_H5N1_MAX_LAG_DAYS:
        raise SourceError(f"WHO's cut-off is {cutoff} ({lag} days ago) — stalled")

    as_of = cutoff.isoformat()
    note = f"WHO global tally 2003-01-01..{as_of}, via WPRO weekly update"
    return [
        Observation("who_wpro_h5n1", "biological", "h5n1_cumulative_cases", cases,
                    "human cases since 2003", as_of, notes=note),
        Observation("who_wpro_h5n1", "biological", "h5n1_cumulative_deaths", deaths,
                    "deaths since 2003", as_of, notes=note),
        Observation("who_wpro_h5n1", "biological", "h5n1_countries_ever", countries,
                    "countries with >=1 case since 2003", as_of, notes=note),
    ]


# ---- WHO FluNet: who is still testing ------------------------------------
#
# FluNet is the Global Influenza Surveillance and Response System's weekly
# report: specimens tested and influenza detected, per country, since 1995,
# served as OData by WHO's xMart. What it measures here is not flu. It is how
# many countries are still doing the surveillance at all — the rubric's
# "reporting-obligation compliance" for surveillance_capacity, at a cadence the
# rubric's own sources (GHS Index, IHR self-assessments: annual) cannot reach.
# COVID shows in it plainly: countries testing fell 142 -> 88 from 2020-03 to
# 2020-05.
#
# FETCHED ONE CALENDAR YEAR PER REQUEST. Checked 2026-09-23: the server pages at
# 120,000 rows, refuses to page at all without $orderby, and timed out (504)
# fetching page two with one. A year is ~9-14k rows, one page, so each request
# can be checked whole: row count equal to @odata.count, no nextLink, every row
# inside the year asked for. Filters were verified to be honoured (counts move
# with the filter; an unknown field is an error, not ignored).
#
# Bhutan's 2025 weeks arrive twice, byte-identical (77 rows). Exact duplicates
# are collapsed; two rows for the same country, week and source that DISAGREE
# raise, because there is no honest way to pick one.
#
# Recent weeks fill in late — measured 2026-09-23: the last three weeks held
# 1, 22 and 93 countries against ~145 a year earlier, and weeks 5-10 back are
# still 10-20 short. Even June-July 2026 sit ~8 below the same weeks of 2025,
# which is late reporting or a real decline; successive monthly archives will
# separate the two. tools/backfill.py marks the newest months provisional.
FLUNET_URL = "https://xmart-api-public.who.int/FLUMART/VIW_FNT"
FLUNET_FIELDS = ["COUNTRY_CODE", "ISO_WEEKSTARTDATE", "ORIGIN_SOURCE",
                 "SPEC_PROCESSED_NB", "INF_ALL", "AH5"]
FLUNET_MAX_LAG_DAYS = 28   # newest week older than this: the feed has stalled


FLUNET_RETRY_PAUSES = (20, 60)   # seconds before the 2nd and 3rd attempt


def _flunet_get(source_id: str, url: str, year: int) -> Fetched:
    """One year's request, retried only on a timeout or a 5xx gateway error.

    The weekly health check of 2026-11-16 recorded FluNet timing out on two
    runs; on 2026-11-19 the same requests answered in 0.4-1.6 s each, so the
    outage was WHO's and passing. A retry rides out that kind of blip. Anything
    else (a 4xx, a body of the wrong shape) is not retried: it is not going to
    fix itself, and the checks after this call must see it."""
    for attempt, pause in enumerate((0, *FLUNET_RETRY_PAUSES), start=1):
        if pause:
            time.sleep(pause)
        try:
            return fetch(source_id, url)
        except SourceError as e:
            msg = str(e)
            transient = ("timed out" in msg.lower() or "timeout" in msg.lower()
                         or any(f"HTTP {c}" in msg for c in (500, 502, 503, 504)))
            if not transient or attempt == len(FLUNET_RETRY_PAUSES) + 1:
                raise SourceError(f"{year}: {msg} (attempt {attempt})") from e
            print(f"        who_flunet {year}: {msg[:80]} — retrying in "
                  f"{FLUNET_RETRY_PAUSES[attempt - 1]} s")
    raise AssertionError("unreachable")


def flunet_years(source_id: str, first_year: int) -> Fetched:
    """Fetch FluNet from `first_year` to now, one year per request, each checked
    whole, assembled into one archived document."""
    rows: list = []
    parts: list = []
    for y in range(first_year, datetime.now(timezone.utc).year + 1):
        q = urllib.parse.urlencode({
            "$filter": f"ISO_WEEKSTARTDATE ge {y}-01-01 and ISO_WEEKSTARTDATE lt {y + 1}-01-01",
            "$select": ",".join(FLUNET_FIELDS),
            "$count": "true",
        })
        f = _flunet_get(source_id, f"{FLUNET_URL}?{q}", y)
        assert_not_html(f, "JSON")
        try:
            d = json.loads(f.text)
        except ValueError as e:
            raise SourceError(f"{y}: body is not JSON ({len(f.body)} bytes)") from e
        v, n = d.get("value"), d.get("@odata.count")
        if not isinstance(v, list) or not isinstance(n, int):
            raise SourceError(f"{y}: no value[]/@odata.count — {str(d.get('error', d))[:200]}")
        if len(v) != n or "@odata.nextLink" in d:
            raise SourceError(f"{y}: got {len(v)} of {n} rows — the year no longer fits one page")
        stray = [r for r in v if not str(r.get("ISO_WEEKSTARTDATE", "")).startswith(str(y))]
        if stray:
            raise SourceError(f"{y}: {len(stray)} rows outside the year — the date filter was ignored")
        rows.extend(v)
        parts.append({"year": y, "rows": n, "sha256": f.sha256})
    body = json.dumps({"_assembled_by": "tools/ingest.py", "_requests": parts,
                       "value": rows}, separators=(",", ":")).encode()
    return Fetched(source_id=source_id, url=FLUNET_URL, status=200,
                   content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


def _flunet_fetch(source_id: str, url: str) -> Fetched:
    # Last year as well as this one, so every month of a trailing year is whole.
    return flunet_years(source_id, datetime.now(timezone.utc).year - 1)


@handler("who_flunet", dial="biological", ext="json", cadence="monthly",
         url=FLUNET_URL, fetcher=_flunet_fetch,
         expect=("OData JSON, one request per year, each with row count equal to "
                 "@odata.count and every row inside its year; newest week within 4 weeks"),
         note=("Countries still testing for influenza, per month — reporting "
               "compliance for surveillance_capacity. See docs/series.md."))
def _who_flunet(f: Fetched) -> list[Observation]:
    rows = json.loads(f.text).get("value") or []
    if not rows or set(FLUNET_FIELDS) - set(rows[0]):
        raise SourceError(f"missing fields: {sorted(set(FLUNET_FIELDS) - set(rows[0] if rows else {}))}")
    unique: dict[tuple, dict] = {}
    for r in rows:
        key = (r["COUNTRY_CODE"], r["ISO_WEEKSTARTDATE"], r["ORIGIN_SOURCE"])
        if key in unique and unique[key] != r:
            raise SourceError(f"conflicting rows for {key}: {unique[key]} vs {r}")
        unique[key] = r
    newest = max(r["ISO_WEEKSTARTDATE"] for r in unique.values())
    age = (datetime.now(timezone.utc).date() - date.fromisoformat(newest)).days
    if age > FLUNET_MAX_LAG_DAYS:
        raise SourceError(f"newest week is {newest}, {age} days old — the feed has stalled")

    by_month: dict[str, dict] = {}
    for r in unique.values():
        m = r["ISO_WEEKSTARTDATE"][:7]
        acc = by_month.setdefault(m, {"countries": set(), "specimens": 0,
                                      "h5": 0, "h5_countries": set()})
        if (r["SPEC_PROCESSED_NB"] or 0) > 0:
            acc["countries"].add(r["COUNTRY_CODE"])
            acc["specimens"] += r["SPEC_PROCESSED_NB"]
        if (r["AH5"] or 0) > 0:
            acc["h5"] += r["AH5"]
            acc["h5_countries"].add(r["COUNTRY_CODE"])
    obs = []
    for m, a in sorted(by_month.items()):
        obs += [
            Observation("who_flunet", "biological", "countries_testing", len(a["countries"]),
                        "countries with >=1 specimen tested", m),
            Observation("who_flunet", "biological", "specimens_tested", a["specimens"],
                        "specimens", m),
            Observation("who_flunet", "biological", "h5_detections", a["h5"],
                        "influenza A(H5) detections in routine testing", m,
                        notes=",".join(sorted(a["h5_countries"]))),
        ]
    return obs


# ---- WHO Disease Outbreak News -------------------------------------------
#
# Every DON bulletin since DON_FROM, paged 100 at a time (the server refuses a
# larger $top). The feed is UNDOCUMENTED: reverse-engineered from the DON
# page's own search widget, not a published API, so it can change without
# notice and this handler should then fail loudly, not silently.
#
# Bulletins are keyed on the page's own Id. WHO's DonId is typed by hand and
# reused (13 ids appear more than once since 2015, and "2019DON" stands for 22
# different bulletins), so it is kept for reference only. EmergencyEvent is a
# year bucket before 2018 and a real outbreak id after, so outbreaks cannot be
# counted consistently across the series; bulletins can.
#
# Which bulletins concern a pathogen with pandemic potential is decided by the
# word rule in data/reference/don_priority_pathogens.yml, fixed before any
# bulletin was counted.
DON_API = ("https://www.who.int/api/emergencies/diseaseoutbreaknews"
           "?sf_provider=dynamicProvider372&sf_culture=en")
DON_FROM = "2015-01-01"
DON_PAGE = 100
DON_QUERY = (DON_API
             + f"&%24filter=PublicationDateAndTime%20ge%20{DON_FROM}T00:00:00Z"
             + "&%24count=true&%24orderby=PublicationDateAndTime%20asc,Id%20asc"
             + "&%24select=Id,Title,PublicationDateAndTime,DonId,UrlName"
             + "&%24expand=EmergencyEvent(%24select=EventId)"
             + f"&%24top={DON_PAGE}")
DON_RULE = ROOT / "data" / "reference" / "don_priority_pathogens.yml"


def don_priority_rule():
    """Return (version, matcher). The matcher takes a bulletin title."""
    import yaml  # ingest otherwise runs on the standard library alone
    spec = yaml.safe_load(DON_RULE.read_text())
    if spec.get("fields") != ["Title"]:
        raise SourceError(f"{DON_RULE.name}: fields {spec.get('fields')} — only Title is read")
    pat = _term_pattern(spec["terms"])
    return str(spec["version"]), lambda title: bool(pat.search(title or ""))


def don_bulletins(source_id: str, url: str = DON_QUERY) -> Fetched:
    """Every bulletin since DON_FROM in one body. Each page must report the
    same total, and the pages together must hold exactly that many distinct
    bulletins, or the run fails: a page that shifted under us is a hole."""
    rows: dict[str, list] = {}
    total = None
    pages = 0
    while True:
        f = fetch(source_id, f"{url}&%24skip={pages * DON_PAGE}")
        assert_not_html(f, "JSON")
        d = json.loads(f.text)
        vals, n = d.get("value"), d.get("@odata.count")
        if not isinstance(vals, list) or not isinstance(n, int):
            raise SourceError(f"no 'value' list or '@odata.count' in DON page: {sorted(d)[:8]}")
        if total is not None and n != total:
            raise SourceError(f"bulletin count changed while paging ({total} -> {n})")
        total = n
        for v in vals:
            if not {"Id", "Title", "PublicationDateAndTime"} <= v.keys():
                raise SourceError(f"unexpected bulletin shape: {sorted(v)[:8]}")
            when = str(v["PublicationDateAndTime"])
            if not re.match(r"\d{4}-\d{2}-\d{2}T", when) or when < DON_FROM:
                raise SourceError(f"bulletin {v['Id']} dated {when!r}, outside the filter")
            rows[v["Id"]] = [when[:10], v["Title"].strip(), v.get("DonId") or None,
                             (v.get("EmergencyEvent") or {}).get("EventId"),
                             v.get("UrlName") or None, v["Id"]]
        pages += 1
        if len(vals) < DON_PAGE:
            break
    if len(rows) != total:
        raise SourceError(f"DON reports {total} bulletins, pages held {len(rows)} distinct")
    body = json.dumps({
        "_assembled_by": "tools/ingest.py",
        "_note": (f"Every Disease Outbreak News bulletin published since {DON_FROM}, "
                  f"assembled from {pages} pages of {DON_PAGE}; one row per bulletin, "
                  "keyed on the page's own Id (WHO's DonId is reused)."),
        "query": url,
        "count": total,
        "columns": ["published", "title", "don_id", "event_id", "url_name", "id"],
        "rows": sorted(rows.values(), key=lambda r: (r[0], r[5]))},
        ensure_ascii=False).encode()
    return Fetched(source_id=source_id, url=url, status=200,
                   content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


@handler("who_gho", dial="biological", ext="json", cadence="weekly",
         url=DON_QUERY, fetcher=don_bulletins,
         expect=("JSON 'value' pages of Disease Outbreak News bulletins since "
                 f"{DON_FROM}, each page reporting the same @odata.count and the "
                 "pages together holding that many distinct bulletins"),
         note=("GHO's indicator catalogue turned out to be annual country health "
               "statistics with no live outbreak signal -- the same shape of "
               "indicator surveillance_capacity already covers, not this one. "
               "Switched to the DON feed sources.yml already names as fallback. "
               "UNDOCUMENTED: reverse-engineered from the DON page's own search "
               "widget, not a published API. Monthly bulletin counts, all and "
               "priority-pathogen by the rule in "
               "data/reference/don_priority_pathogens.yml. Counts WHO's "
               "publishing as much as outbreaks; see docs/series.md."))
def _who(f: Fetched) -> list[Observation]:
    doc = json.loads(f.text)
    rows = [dict(zip(doc["columns"], r)) for r in doc["rows"]]
    if not rows:
        raise SourceError("no bulletins since DON_FROM")
    _, priority = don_priority_rule()
    by: dict[str, list[int]] = {}
    for r in rows:
        c = by.setdefault(r["published"][:7], [0, 0])
        c[0] += 1
        c[1] += priority(r["title"])
    obs = []
    for m in sorted(by):
        obs.append(Observation("who_gho", "biological", "disease_outbreak_bulletins",
                               by[m][0], "bulletins", m))
        obs.append(Observation("who_gho", "biological", "priority_pathogen_bulletins",
                               by[m][1], "bulletins", m))
    return obs


# ---- WHO SPAR: which countries still report on their IHR duties ---------
#
# Every State Party to the International Health Regulations must report each
# year on its own core capacities (IHR Article 54; the State Party
# Self-Assessment Annual Report, SPAR). WHO's Global Health Observatory serves
# the scores as open OData, no key, in three tables because the questionnaire
# changed twice:
#
#   SDGIHR      2010-2017  IHR monitoring questionnaire, 13 capacities
#   SDGIHR2018  2018-2020  SPAR 1st edition, 13 capacities
#   SDGIHR2021  2021-      SPAR 2nd edition, 15 capacities (C05 = surveillance)
#
# Scores DO NOT CARRY ACROSS EDITIONS: the global mean fell 71 -> 61 at the
# 2018 change with nothing else happening. What does carry is who filed.
#
# What this measures is what states SAY about themselves. The scores held or
# rose through COVID (2019 63.5, 2020 64.8 on SPAR 1st edition) while FluNet
# showed surveillance collapsing, and the US rated its surveillance 100 every
# year. So the scores are reported as published and never read as capacity;
# the filing record is the measurement, of the rubric's "reporting obligations"
# in the plainest sense. A State Party that did not file appears with no
# number and Value "No data" (1st edition) or "Not applicable" (2nd); the
# 2010-2017 table mostly omits non-filers, so "not filed" is listed from 2018.
#
# Checked 2026-10-05: $filter is honoured (an unknown Dim1 returns 0 rows),
# @odata.count matches the rows returned, and no table pages. The 2nd edition
# table is 33 MB whole, so only the total and the surveillance capacity are
# requested from it. Each table's rows must all carry its own IndicatorCode
# and fall inside its edition's years.
GHO_API = "https://ghoapi.azureedge.net/api/"
SPAR_TABLES = [
    # (indicator code, edition, first year, last year or None, $filter)
    ("SDGIHR", "IHR monitoring questionnaire", 2010, 2017, None),
    ("SDGIHR2018", "SPAR 1st edition", 2018, 2020, None),
    ("SDGIHR2021", "SPAR 2nd edition", 2021, None,
     "(Dim1 eq 'IHRSPARCAPACITYLEVEL_TOTL' and Dim2 eq 'IHRSPARINDICATORSCORE_TOTL')"
     " or (Dim1 eq 'IHRSPARCAPACITYLEVEL_C05' and Dim2 eq 'IHRSPARINDICATORSCORE_C05')"),
]
SPAR_TOTAL = ("IHRSPARCAPACITYLEVEL_TOTL", "IHRSPARINDICATORSCORE_TOTL")
SPAR_SURVEILLANCE = ("IHRSPARCAPACITYLEVEL_C05", "IHRSPARINDICATORSCORE_C05")
SPAR_MAX_LAG_YEARS = 2
SPAR_FIELDS = {"IndicatorCode", "SpatialDimType", "SpatialDim", "TimeDim",
               "Dim1", "Dim2", "Value", "NumericValue", "Date"}


def spar_tables(source_id: str, url: str = GHO_API) -> Fetched:
    """Fetch the three SPAR tables, each checked whole, as one archived document."""
    tables: dict[str, list] = {}
    parts: list = []
    for code, edition, first, last, flt in SPAR_TABLES:
        q = {"$count": "true"}
        if flt:
            q["$filter"] = flt
        f = fetch(source_id, f"{GHO_API}{code}?" + urllib.parse.urlencode(q))
        assert_not_html(f, "JSON")
        try:
            d = json.loads(f.text)
        except ValueError as e:
            raise SourceError(f"{code}: body is not JSON ({len(f.body)} bytes)") from e
        v, n = d.get("value"), d.get("@odata.count")
        if not isinstance(v, list) or not isinstance(n, int) or not v:
            raise SourceError(f"{code}: no value[]/@odata.count — {str(d.get('error', d))[:200]}")
        if len(v) != n or "@odata.nextLink" in d:
            raise SourceError(f"{code}: got {len(v)} of {n} rows — the table now pages")
        missing = SPAR_FIELDS - set(v[0])
        if missing:
            raise SourceError(f"{code}: missing fields {sorted(missing)}")
        for r in v:
            if r["IndicatorCode"] != code:
                raise SourceError(f"{code}: row for {r['IndicatorCode']!r} — wrong table")
            y = r["TimeDim"]
            if not isinstance(y, int) or y < first or (last and y > last):
                raise SourceError(f"{code}: year {y!r} outside {edition} ({first}-{last or 'now'})")
            if flt and (r["Dim1"], r["Dim2"]) not in (SPAR_TOTAL, SPAR_SURVEILLANCE):
                raise SourceError(f"{code}: row {r['Dim1']}/{r['Dim2']} — the filter was ignored")
        tables[code] = v
        parts.append({"table": code, "rows": n, "sha256": f.sha256})
    body = json.dumps({"_assembled_by": "tools/ingest.py", "_requests": parts,
                       "tables": tables}, separators=(",", ":")).encode()
    return Fetched(source_id=source_id, url=GHO_API + "{SDGIHR,SDGIHR2018,SDGIHR2021}",
                   status=200, content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


def spar_years(f: Fetched) -> dict[str, dict]:
    """Per reporting year: edition, who filed, the published scores, and (from
    2018) who was listed but did not file."""
    tables = json.loads(f.text)["tables"]
    out: dict[str, dict] = {}
    for code, edition, *_ in SPAR_TABLES:
        total: dict[int, dict[str, float]] = {}
        listed: dict[int, set] = {}
        surv: dict[int, dict[str, float]] = {}
        updated: dict[int, str] = {}
        for r in tables[code]:
            if r["SpatialDimType"] != "COUNTRY":
                continue
            y = r["TimeDim"]
            updated[y] = max(updated.get(y, ""), r["Date"] or "")
            is_surv = (r["Dim1"], r["Dim2"]) == SPAR_SURVEILLANCE
            if r["NumericValue"] is None:
                if r["Value"] not in (None, "", "No data", "Not applicable"):
                    raise SourceError(f"{code} {r['SpatialDim']} {y}: unexpected value {r['Value']!r}")
                if not is_surv:
                    listed.setdefault(y, set()).add(r["SpatialDim"])
                continue
            x = float(r["NumericValue"])
            if not 0 <= x <= 100:
                raise SourceError(f"{code} {r['SpatialDim']} {y}: score {x} outside 0-100")
            (surv if is_surv else total).setdefault(y, {})
            book = surv[y] if is_surv else total[y]
            if r["SpatialDim"] in book and book[r["SpatialDim"]] != x:
                raise SourceError(f"{code} {r['SpatialDim']} {y}: two different scores")
            book[r["SpatialDim"]] = x
            if not is_surv:
                listed.setdefault(y, set()).add(r["SpatialDim"])
        for y in sorted(total):
            vals = sorted(total[y].values())
            mid = len(vals) // 2
            row = {
                "edition": edition,
                "filed": len(vals),
                "mean_score": round(sum(vals) / len(vals), 1),
                "median_score": vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2,
                "filed_codes": sorted(total[y]),
                "who_updated": updated[y][:10],
            }
            if code != "SDGIHR":
                row["listed"] = len(listed[y])
                row["not_filed"] = sorted(listed[y] - set(total[y]))
                s = surv.get(y, {})
                if s:
                    row["surveillance_mean_score"] = round(sum(s.values()) / len(s), 1)
            out[str(y)] = row
    if not out:
        raise SourceError("no country scores in any table")
    newest = max(out)
    if int(newest) < datetime.now(timezone.utc).year - SPAR_MAX_LAG_YEARS:
        raise SourceError(f"newest reporting year is {newest} — the tables have stopped updating")
    # Who stopped: filed the year before, in the same edition, and not this year.
    years = sorted(out)
    for prev, y in zip(years, years[1:]):
        if out[prev]["edition"] == out[y]["edition"]:
            out[y]["stopped_filing"] = sorted(set(out[prev]["filed_codes"])
                                              - set(out[y]["filed_codes"]))
    return out


@handler("who_spar", dial="biological", ext="json", cadence="annual",
         url=GHO_API + "SDGIHR2021", fetcher=spar_tables,
         expect=("three GHO OData tables (SDGIHR, SDGIHR2018, SDGIHR2021), each with "
                 "row count equal to @odata.count, every row its own IndicatorCode "
                 "and inside its edition's years; newest year within 2 years"),
         note=("IHR self-assessment annual reports: who filed, and the scores as "
               "published. Self-assessed scores held through COVID; the filing "
               "record is the measurement. Context for surveillance_capacity; "
               "see docs/series.md."))
def _who_spar(f: Fetched) -> list[Observation]:
    obs = []
    for y, r in spar_years(f).items():
        ed = r["edition"]
        obs.append(Observation("who_spar", "biological", "spar_states_filed", r["filed"],
                               "States Parties", y, notes=ed))
        obs.append(Observation("who_spar", "biological", "spar_mean_score", r["mean_score"],
                               "self-assessed, 0-100; not comparable across editions", y,
                               notes=ed))
        if "surveillance_mean_score" in r:
            obs.append(Observation("who_spar", "biological", "spar_surveillance_mean_score",
                                   r["surveillance_mean_score"],
                                   "self-assessed, 0-100", y, notes=ed))
        if r.get("not_filed"):
            obs.append(Observation("who_spar", "biological", "spar_not_filed",
                                   len(r["not_filed"]), "States Parties", y,
                                   notes=",".join(r["not_filed"])))
    return obs


@handler("census_btos", dial="ai_shock", ext="xlsx", cadence="monthly",
         url="https://www.census.gov/hfp/btos/downloads/National.xlsx",
         expect="xlsx 'Response Estimates' sheet with the AI-use question answered 'Yes'",
         note="Measures deployment BREADTH, never oversight.")
def _btos(f: Fetched) -> list[Observation]:
    assert_not_html(f, "xlsx")
    try:
        z = zipfile.ZipFile(io.BytesIO(f.body))
    except zipfile.BadZipFile as e:
        raise SourceError(f"not a valid xlsx ({len(f.body)} bytes) — {e}") from e

    rows = _xlsx_sheet_rows(z, "Response Estimates")
    header = rows.get("1")
    if not header:
        raise SourceError("'Response Estimates' sheet has no header row")

    # Census renamed the term in the 202622 workbook: "Artificial Intelligence
    # (AI)" became "Super Intelligence or SI (formerly referred to as Artificial
    # Intelligence or AI)", and the examples were rewritten to lead with
    # generative uses. Same question ID, and every cycle the two workbooks share
    # carries the same figure, so Census treats it as one series; the handler
    # accepts either wording and records which one it read. A third wording
    # fails loudly rather than being guessed at.
    def _is_current_use(q: str) -> bool:
        q = q.lower()
        return ("in the last two weeks, did this business use" in q
                and "in any of its business functions" in q
                and ("artificial intelligence" in q or "super intelligence" in q))

    target = next(
        (r for r in rows.values()
         if _is_current_use(r.get("B", ""))
         and r.get("D", "").strip().lower() == "yes"),
        None)
    if target is None:
        raise SourceError(
            "no row answers 'Yes' to the current-use AI question — "
            "workbook layout has changed since this handler was written")

    # Columns are survey cycles (YYYYCC); sort by that value, not position, so a
    # reordered export can't silently swap in a stale one.
    cycles = sorted(
        ((col, header[col].strip()) for col in header if header[col].strip().isdigit()),
        key=lambda pair: int(pair[1]), reverse=True)
    if not cycles:
        raise SourceError("no numbered survey-cycle columns in header row")

    for col, cycle in cycles:
        raw = target.get(col, "").strip()
        if raw and raw != ".":
            try:
                pct = float(raw.rstrip("%"))
            except ValueError:
                continue
            stale = cycle != cycles[0][1]
            return [Observation(
                "census_btos", "ai_shock", "ai_deployment_breadth_pct", pct, "%",
                datetime.now(timezone.utc).strftime("%Y-%m"),
                notes=(f"BTOS cycle {cycle}"
                       + (" [question worded 'Super Intelligence or SI (formerly "
                          "AI)'; first seen in the 202622 workbook]"
                          if "super intelligence" in target.get("B", "").lower() else "")
                       + (f" (latest cycle {cycles[0][1]} was suppressed/gapped)" if stale else "")
                       + ": share of firms reporting AI use in any business "
                       "function in the prior two weeks. Breadth proxy, never "
                       "oversight — human_in_loop_share is the uncounted autonomy "
                       "fraction (see method/v0.1/rubric.yml).")
            )]
    raise SourceError(
        f"all {len(cycles)} BTOS cycles are suppressed or gapped ('.') for the AI-use question")


@handler("unsc_vetoes", dial="coordination", ext="csv", cadence="monthly",
         url=("https://data.humdata.org/dataset/f67cf146-1cda-44e3-b468-2b086d85cb5a/"
              "resource/12377ab6-e4de-46cb-98b5-7c89ba18115b/download/dppa-scvetoes.csv"),
         expect=("CSV with year,date,draft_res#,china,russian_federation_ussr,france,"
                 "united_states,united_kingdom columns, one row per vetoed draft"),
         note=("UN Peace & Security Data Hub's own structured dataset (served via "
               "HDX), not a rendered page. That distinction is the whole finding: an "
               "AI-summarized read of a rendered veto-list page silently dropped a "
               "2015 veto and a 2023 amendment veto; parsing this CSV directly and "
               "cross-totalling against Security Council Report's published figures "
               "(37 drafts / 47 vetoes, 2015-2024) closed the gap exactly. Does NOT "
               "drive the coordination dial alone — see multilateral_function in "
               "sources.yml and docs/series.md."))
def _unsc_vetoes(f: Fetched) -> list[Observation]:
    assert_not_html(f, "CSV")
    rows = list(csv.DictReader(io.StringIO(f.text)))
    pm_cols = ["china", "russian_federation_ussr", "france", "united_states", "united_kingdom"]
    if not rows or not set(pm_cols) <= set(rows[0]) or "date" not in rows[0]:
        raise SourceError(f"missing expected columns: {sorted(rows[0]) if rows else 'no rows'}")

    obs = []
    for r in rows:
        try:
            vetoers = [pm for pm in pm_cols if int(r[pm])]
        except ValueError as e:
            raise SourceError(f"non-integer PM column in row id={r.get('id')}: {e}") from e
        if not vetoers:
            continue
        obs.append(Observation(
            "unsc_vetoes", "coordination", "vetoes_cast", len(vetoers), "vetoes",
            r["date"], notes=f"{'+'.join(vetoers)} — {r.get('short_agenda') or r.get('agenda', '')}"))
    if not obs:
        raise SourceError("parsed 0 vetoed drafts from CSV — schema likely changed")
    return sorted(obs, key=lambda o: o.as_of)


# ---- UN Security Council: how often it agrees ----------------------------
#
# The veto count measures how often the Council is blocked. This measures the
# other side: of the resolutions it does adopt, how many pass unanimously. Same
# publisher (UN DPPA via HDX), one row per draft put to a vote since 1992.
#
# THE FILE HOLDS FAILED DRAFTS TOO — vetoed, or short of nine votes — so
# "not unanimous" is not the same as "split adoption". Rules, checked against
# every row on 2026-09-23:
#   adopted    the row carries a resolution number. More reliable than the
#              outcome text, which has three messy rows: two multi-valued
#              ("Adopted by majority,Not adopted - veto") and one empty.
#   unanimous  outcome is exactly "Adopted unanimously" — the UN's own coding.
#              Six 1994-2003 resolutions have no votes against or abstentions
#              yet are coded "by majority", because a member did not take part.
#              The UN's label is kept; recounting from the vote lists would
#              quietly overrule it.
# A row coded unanimous that lists a no or an abstention is a contradiction,
# and raises rather than picking a side.
@handler("unsc_votes", dial="coordination", ext="csv", cadence="monthly",
         url=("https://data.humdata.org/dataset/247debe6-dba4-49ea-bb42-85f9a84ea5c7/"
              "resource/1ee0af24-709d-45ce-b638-444ba902c36e/download/dppa-scvotes.csv"),
         expect=("CSV with date,resolution,draft,outcome,yes,no,abstain columns, "
                 "one row per draft put to a vote"),
         note=("Share of adopted resolutions that were not unanimous. A sub-index "
               "series next to the veto count, not a dial — see "
               "multilateral_function in sources.yml and docs/series.md."))
def _unsc_votes(f: Fetched) -> list[Observation]:
    assert_not_html(f, "CSV")
    rows = list(csv.DictReader(io.StringIO(f.text.lstrip("﻿"))))
    need = {"date", "resolution", "draft", "outcome", "no", "abstain"}
    if not rows or not need <= set(rows[0]):
        raise SourceError(f"missing expected columns: {sorted(rows[0]) if rows else 'no rows'}")

    obs = []
    for r in rows:
        date = r["date"].strip()
        if len(date) != 10:
            raise SourceError(f"undated vote row: draft {r['draft']!r}")
        dissent = bool(r["no"].strip() or r["abstain"].strip())
        unanimous = r["outcome"].strip() == "Adopted unanimously"
        if unanimous and dissent:
            raise SourceError(
                f"{r['resolution']} coded unanimous but lists no={r['no']!r} "
                f"abstain={r['abstain']!r} — the file contradicts itself")
        if r["resolution"].strip():
            obs.append(Observation(
                "unsc_votes", "coordination", "adopted_not_unanimous", int(not unanimous),
                "resolution", date,
                notes=f"{r['resolution'].strip()} — {r['outcome'].strip() or 'outcome blank'}"))
        else:
            obs.append(Observation(
                "unsc_votes", "coordination", "draft_not_adopted", 1, "draft", date,
                notes=f"{r['draft'].strip()} — {r['outcome'].strip() or 'outcome blank'}"))
    if not any(o.metric == "adopted_not_unanimous" for o in obs):
        raise SourceError("no adopted resolutions parsed — schema likely changed")
    return sorted(obs, key=lambda o: o.as_of)


# ---- Epoch AI benchmarking hub: METR task horizons + Epoch Capabilities Index
#
# One zip (CC BY 4.0, Epoch AI) carrying ~85 benchmark CSVs. Two of them are
# read, because they are the two that do not saturate:
#
#   metr_time_horizons_external.csv  METR's task horizon — the length of task,
#       in minutes of skilled-human time, a model completes unaided at 50% (and
#       80%) reliability. That is the rubric's autonomous_task_horizon
#       verbatim, previously tier C for want of a feed.
#   epoch_capabilities_index/eci_scores.csv  Epoch's composite index, stitched
#       across benchmarks, so it keeps rising after any one benchmark hits 100%.
#
# ONLY METR-Horizon-v1.1 ROWS ARE USED. The file mixes v1.1 (24 rows, the only
# ones with an 80% horizon), v1.0 (3) and an unlabelled older method (23), and
# they disagree about the same models: o3 91 vs 120 minutes, GPT-5 137 vs 203.
# Mixing them would put a method change inside the series.
#
# METR evaluates selectively and late. On 2026-09-24 its newest scored model
# was released 2026-04-07, while the ECI already lists 2026-09 releases. So the
# METR frontier after its newest evaluation is a floor, not a measurement —
# tools/backfill.py marks it so. And the frontier estimate is wide: 1,045
# minutes with a 509-3,304 interval at the top.
EPOCH_BENCH_URL = "https://epoch.ai/data/benchmark_data.zip"
METR_FILE = "metr_time_horizons_external.csv"
METR_VERSION = "METR-Horizon-v1.1"
METR_COLUMNS = {"Model version", "Time horizon", "Time Horizon (80%)", "CI_low",
                "CI_high", "Release date", "Organization", "METR version"}
ECI_FILE = "epoch_capabilities_index/eci_scores.csv"
ECI_COLUMNS = {"Model", "eci", "date", "Organization"}
EPOCH_BENCH_MAX_LAG_DAYS = 120   # newest ECI model older than this: stalled


def _zip_csv(z: zipfile.ZipFile, name: str, required: set[str]) -> list[dict]:
    try:
        text = z.read(name).decode("utf-8-sig")
    except KeyError as e:
        raise SourceError(f"{name} missing from the zip — layout changed") from e
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or required - set(rows[0]):
        raise SourceError(f"{name}: missing columns {sorted(required - set(rows[0] if rows else {}))}")
    return rows


@handler("epoch_benchmarks", dial="ai_shock", ext="zip", cadence="monthly",
         url=EPOCH_BENCH_URL,
         expect=("zip with README (CC BY), METR time horizons and ECI scores; "
                 "v1.1 horizons positive and inside their own intervals; newest "
                 "ECI model within 120 days"),
         note=("METR task horizon (autonomous_task_horizon) and the Epoch "
               "Capabilities Index — see docs/series.md."))
def _epoch_benchmarks(f: Fetched) -> list[Observation]:
    assert_not_html(f, "zip")
    try:
        z = zipfile.ZipFile(io.BytesIO(f.body))
    except zipfile.BadZipFile as e:
        raise SourceError(f"not a zip ({len(f.body)} bytes)") from e
    readme = z.read("README.md").decode("utf-8", "replace") if "README.md" in z.namelist() else ""
    if "Creative Commons Attribution" not in readme:
        raise SourceError("README no longer states the CC BY licence — check terms before use")

    obs = []
    metr = [r for r in _zip_csv(z, METR_FILE, METR_COLUMNS) if r["METR version"] == METR_VERSION]
    if len(metr) < 10:
        raise SourceError(f"only {len(metr)} {METR_VERSION} rows — version renamed or data dropped")
    for r in metr:
        try:
            h50, h80 = float(r["Time horizon"]), float(r["Time Horizon (80%)"])
            lo, hi = float(r["CI_low"]), float(r["CI_high"])
            released = date.fromisoformat(r["Release date"]).isoformat()
        except ValueError as e:
            raise SourceError(f"unparseable METR row {r['Model version']!r}: {e}") from e
        if not (0 < lo <= h50 <= hi) or not (0 < h80 <= h50):
            raise SourceError(f"{r['Model version']}: horizon {h50} outside its own "
                              f"interval {lo}-{hi}, or 80% {h80} above 50%")
        note = f"{r['Model version']} ({r['Organization']}); 50% CI {lo:.0f}-{hi:.0f} min"
        obs.append(Observation("epoch_benchmarks", "ai_shock", "metr_horizon_50",
                               round(h50, 1), "minutes", released, notes=note))
        obs.append(Observation("epoch_benchmarks", "ai_shock", "metr_horizon_80",
                               round(h80, 1), "minutes", released, notes=note))

    eci = [r for r in _zip_csv(z, ECI_FILE, ECI_COLUMNS) if r["date"]]
    newest = max(r["date"] for r in eci)
    age = (datetime.now(timezone.utc).date() - date.fromisoformat(newest)).days
    if age > EPOCH_BENCH_MAX_LAG_DAYS:
        raise SourceError(f"newest ECI model dated {newest}, {age} days ago — stalled")
    for r in eci:
        obs.append(Observation("epoch_benchmarks", "ai_shock", "eci", float(r["eci"]),
                               "ECI (unitless)", r["date"],
                               notes=f"{r['Model']} ({r['Organization']})"))
    return sorted(obs, key=lambda o: o.as_of)


# ---- Anthropic Economic Index: how much use is delegation -----------------
#
# Anthropic's own classification of Claude usage (CC BY), published on Hugging
# Face in irregular releases. It is the only published number found that comes
# near the rubric's declared hole, human_in_loop_share: the share of
# conversations in the "automation" bucket (directive or feedback-loop — the
# user hands over a task) rather than "augmentation" (iterating, learning,
# validating together), plus a 1-5 AI-autonomy rating. It is NOT the oversight
# fraction: a directive conversation still has a human who asked, and who may
# check the result. And it is one vendor's traffic, from a frontier lab whose
# own conduct the ai_shock dial scores. Both limits go wherever the number goes.
#
# NOT ARCHIVED RAW — THE FIRST DEVIATION FROM THIS FILE'S CONTRACT (aiid is the second). The newest
# release's consumer file is 219 MB and GitHub refuses files over 100 MB, so
# the raw bytes cannot be committed. What is archived instead: the worldwide
# rows actually used, each file's commit-pinned URL, byte count and SHA-256 —
# checked against the LFS hash Hugging Face publishes for it. Anyone can fetch
# the identical file and prove it is identical. That check is not decoration:
# on 2026-09-24 one streamed read ended early without an error, 6,000 rows
# short, and only the hash mismatch showed it.
#
# THE AUTOMATION SHARE IS DERIVED, AND RE-VERIFIED EVERY RUN. Release 6
# (2026-06-26) publishes it directly; releases 3-5 publish only the six
# collaboration patterns. Checked against release 6: automation =
# (directive + feedback loop) / (100 - none), e.g. API 2026-04 88.29 / 94.27 =
# 93.66, exactly as published. The handler recomputes it from the patterns in
# every release-6-style file and raises if the two disagree.
#
# METHOD BREAK AT RELEASE 6. Releases 3-5 are one sampled week each; release 6
# is calendar-month aggregates, adds Cowork to claude_ai and explicitly
# excludes Claude Code from the API. Across it, API automation jumps 80% -> 94%
# while mean AI autonomy FALLS (claude_ai 3.41 -> 2.72 in two months) — the
# signature of a measurement change, not behaviour. Observations carry their
# method so the two are never joined into one line. Releases 1-2 give no dates
# for their data and are not used.
AEI_API = "https://huggingface.co/api/datasets/Anthropic/EconomicIndex"
AEI_RESOLVE = "https://huggingface.co/datasets/Anthropic/EconomicIndex/resolve/{sha}/{path}"
AEI_FILE = re.compile(r"^release_(\d{4}_\d{2}_\d{2})/data/(?:intermediate/)?"
                      r"aei_(?:raw_)?(claude_ai|1p_api)_[\d-]+(?:_to_[\d-]+)?\.csv$")
AEI_PATTERNS = ["directive", "feedback_loop", "task_iteration", "learning", "validation", "none"]
AEI_MAX_AGE_DAYS = 240   # releases have come every 2-6 months


def _aei_keep(r: dict) -> bool:
    if r.get("geo_id") != "GLOBAL":
        return False
    if "metric_id" in r:   # release 6 schema
        return r["category_name"] == "overall"
    return r.get("facet") in ("collaboration", "ai_autonomy") and r.get("level") == "0"


def _stream_filter(source_id: str, url: str) -> tuple[list[dict], int, str, int]:
    """Stream a CSV, keeping only the rows _aei_keep wants, and hash every byte.
    Returns (kept rows, total rows, sha256, bytes). Never holds the file."""
    h, seen = hashlib.sha256(), [0]
    try:
        resp = urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=600)
    except urllib.error.HTTPError as e:
        raise SourceError(f"HTTP {e.code} {e.reason} for {url}") from e
    except Exception as e:
        raise SourceError(f"{type(e).__name__}: {e}") from e

    class _Hashing(io.RawIOBase):
        def readable(self):
            return True

        def readinto(self, b):
            chunk = resp.read(len(b))
            h.update(chunk)
            seen[0] += len(chunk)
            b[:len(chunk)] = chunk
            return len(chunk)

    with resp:
        text = io.TextIOWrapper(io.BufferedReader(_Hashing(), 1 << 20), encoding="utf-8")
        kept, n = [], 0
        for r in csv.DictReader(text):
            n += 1
            if _aei_keep(r):
                kept.append(r)
    return kept, n, h.hexdigest(), seen[0]


def aei_releases(source_id: str, which: str = "latest") -> Fetched:
    """Fetch the newest release (or all of them), verified against the LFS
    hashes Hugging Face publishes, and return the extract as one document."""
    repo = fetch(source_id, AEI_API)
    try:
        sha = json.loads(repo.text)["sha"]
        tree = json.loads(fetch(source_id, f"{AEI_API}/tree/{sha}?recursive=true").text)
    except (ValueError, KeyError, TypeError) as e:
        raise SourceError(f"repo or tree listing unreadable: {e}") from e
    files = [(m.group(1), m.group(2), x) for x in tree if x.get("type") == "file"
             for m in [AEI_FILE.match(x.get("path", ""))] if m]
    if not files:
        raise SourceError("no release data files match — the repo layout changed")
    releases = sorted({r for r, _, _ in files})
    wanted = releases if which == "all" else releases[-1:]

    out = []
    for rel, surface, x in sorted(files, key=lambda t: t[2]["path"]):
        if rel not in wanted:
            continue
        lfs = x.get("lfs") or {}
        url = AEI_RESOLVE.format(sha=sha, path=x["path"])
        # One retry: through this environment's proxy, 2 of ~20 full reads on
        # 2026-09-24 ended early without an error. The hash still decides.
        for attempt in (1, 2):
            kept, n, digest, size = _stream_filter(source_id, url)
            if digest == lfs.get("oid") and size == x.get("size"):
                break
        else:
            raise SourceError(
                f"{x['path']}: got {size} bytes sha256 {digest[:12]}, published "
                f"{x.get('size')} bytes {str(lfs.get('oid'))[:12]} — a short or altered read")
        out.append({"release": rel, "surface": surface, "path": x["path"], "url": url,
                    "bytes": size, "sha256": digest, "rows": n, "reads": attempt,
                    "kept": kept})
    body = json.dumps({
        "_assembled_by": "tools/ingest.py",
        "_note": ("EXTRACT, NOT RAW: worldwide rows only. Each file's commit-pinned "
                  "url, byte count and verified sha256 are recorded so the exact "
                  "source can be re-fetched and checked."),
        "repo_sha": sha, "files": out}).encode()
    return Fetched(source_id=source_id, url=f"{AEI_API} @ {sha}", status=200,
                   content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


def _aei_fetch(source_id: str, url: str) -> Fetched:
    return aei_releases(source_id, "latest")


@handler("anthropic_aei", dial="ai_shock", ext="json", cadence="monthly",
         url=AEI_API, fetcher=_aei_fetch,
         expect=("newest release's files, each matching its published LFS sha256 "
                 "and size; collaboration patterns summing to ~100; derived "
                 "automation share equal to any published one; newest period "
                 "within 240 days"),
         note=("Share of Claude use that is delegation (automation) and mean AI "
               "autonomy. One vendor, and not the oversight fraction — see "
               "human_in_loop_share in sources.yml and docs/series.md."))
def _anthropic_aei(f: Fetched) -> list[Observation]:
    doc = json.loads(f.text)
    obs, newest = [], ""
    for fl in doc.get("files") or []:
        periods: dict[tuple, dict] = {}
        for r in fl["kept"]:
            key = (r["date_start"], r["date_end"])
            p = periods.setdefault(key, {"pat": {}, "published": None, "autonomy": None})
            if "metric_id" in r:
                mid, v = r["metric_id"], float(r["value"])
                if mid.startswith("collaboration_") and not mid.startswith("collaboration_bucket"):
                    p["pat"][mid[len("collaboration_"):-len("_pct")]] = v
                elif mid == "collaboration_bucket_automation_pct":
                    p["published"] = v
                elif mid == "ai_autonomy_mean":
                    p["autonomy"] = v
            elif r["variable"] == "collaboration_pct" and r["cluster_name"] != "not_classified":
                p["pat"][r["cluster_name"].replace(" ", "_")] = float(r["value"])
            elif r["variable"] == "ai_autonomy_mean":
                p["autonomy"] = float(r["value"])
        for (start, end), p in sorted(periods.items()):
            pat = p["pat"]
            if set(AEI_PATTERNS) - set(pat):
                raise SourceError(f"{fl['path']} {start}: patterns missing "
                                  f"{sorted(set(AEI_PATTERNS) - set(pat))}")
            total = sum(pat[k] for k in AEI_PATTERNS)
            if not 98.5 <= total <= 101.5:
                raise SourceError(f"{fl['path']} {start}: patterns sum to {total:.2f}, not ~100")
            share = round(100 * (pat["directive"] + pat["feedback_loop"])
                          / (total - pat["none"]), 2)
            if p["published"] is not None and abs(share - p["published"]) > 0.15:
                raise SourceError(f"{fl['path']} {start}: derived automation {share} != "
                                  f"published {p['published']} — the definition changed")
            days = (date.fromisoformat(end) - date.fromisoformat(start)).days
            method = "weekly-sample" if days <= 8 else "monthly"
            note = f"{fl['release']} {method} {start}..{end}"
            s = fl["surface"]
            obs.append(Observation("anthropic_aei", "ai_shock", f"automation_share_{s}",
                                   share, "% of classified conversations", start, notes=note))
            obs.append(Observation("anthropic_aei", "ai_shock", f"directive_pct_{s}",
                                   round(pat["directive"], 2), "% of conversations", start, notes=note))
            if p["autonomy"] is not None:
                obs.append(Observation("anthropic_aei", "ai_shock", f"ai_autonomy_mean_{s}",
                                       round(p["autonomy"], 2), "1-5 scale", start, notes=note))
            newest = max(newest, end)
    if not obs:
        raise SourceError("no worldwide collaboration rows in any file")
    age = (datetime.now(timezone.utc).date() - date.fromisoformat(newest)).days
    if age > AEI_MAX_AGE_DAYS:
        raise SourceError(f"newest period ends {newest}, {age} days ago — releases have stopped")
    return sorted(obs, key=lambda o: (o.as_of, o.metric))


# ---- AI Incident Database (Responsible AI Collaborative) -----------------
#
# For unsupervised_action_incidents: documented cases of an AI system causing
# harm. The site's GraphQL API refuses requests from outside its own origin, so
# this reads the weekly full snapshot listed on its research page — a 108 MB
# tar.bz2, too big to archive raw (the anthropic_aei exception again). The
# archive is an extract: one row per incident, plus the snapshot's URL, size
# and SHA-256 and the SHA-256 of every member file read. There is no published
# hash to check against; bzip2's own per-block CRC is what catches a short or
# corrupted read, and the tar stream is read to its end so the hash covers it.
# Licence: CC BY-SA 4.0 (license.txt in the snapshot, kept in the extract).
#
# THE LABELS ARE MIT'S, NOT OURS. Each incident's "Entity" (who caused it: the
# AI, a human, other) and "Intent" come from the MIT AI Risk Repository
# classifications the database publishes. ai_unintentional = Entity AI and
# Intent Unintentional: the system itself did the harm and nobody meant it to.
# That is the nearest published label to "acted with no human intervention",
# and it is not that — a human may have been in the loop and failed to stop it.
# misuse = Entity Human, Intent Intentional: someone used AI to do harm. MIT
# labels arrive in batches and lag the incidents (measured 2026-10-04: none on
# incident ids above 1,509, so most of 2026 is unlabelled); `labelled` is
# carried so a reader can see coverage rather than mistake it for a fall.
#
# THE LABELS ARE MOSTLY MACHINE-MADE. The 2026-12-07 snapshot added "Prompt
# Version", "Revision" and "Human Corrected": MIT's labels are produced by a
# language-model prompt (aiid.v2, v2.1, v2.2) and only 1 of 1,865 had been
# corrected by a person. All published labels are kept (decided 2026-12-15);
# `mit_human_corrected` and `mit_prompt_version` ride along in the extract so
# the counts can be re-run on corrected labels alone if that ever matters.
#
# THE COUNTS MEASURE THE CATALOGUE AS MUCH AS THE WORLD. The database opened in
# 2020 and filled its past in afterwards: incidents dated 2016 entered a median
# 3.4 years late, incidents dated 2025 a median 17 days. And the number entered
# per year grew from 22 (2020) to 440 (2025). `entered` (incidents by month of
# their first report's submission) is carried so curation effort can be read
# next to the counts it inflates.
AIID_PAGE = "https://incidentdatabase.ai/research/snapshots/"
AIID_LINK = re.compile(r"https://[\w.-]+/backup-(\d{14})\.tar\.bz2")
AIID_MEMBERS = {"incidents.csv", "classifications_MIT.csv", "reports.csv", "license.txt"}
AIID_INCIDENT_COLUMNS = {"incident_id", "date", "reports", "title", "description"}
# The columns read. Checked as a subset, not an exact header: on 2026-12-07
# the file gained "Additional Subdomains", "Prompt Version", "Revision" and
# "Human Corrected", and an exact match stopped the run. The full header is
# kept in the extract (`mit_header`) so the next change is visible.
AIID_MIT_COLUMNS = ["Namespace", "Incident ID", "Published", "Risk Domain",
                    "Risk Subdomain", "Entity", "Timing", "Intent",
                    "Prompt Version", "Human Corrected"]
AIID_MAX_AGE_DAYS = 21   # snapshots are weekly
# synthetic_media_election_incidents: a word rule fixed before any count was
# made, kept outside the code so it can be argued with. See that file.
AIID_ELECTION_RULE = ROOT / "data" / "reference" / "aiid_election_synthetic.yml"


def _term_pattern(terms: list[str]) -> re.Pattern:
    """Whole words, case-insensitive; a trailing * matches any ending, and a
    hyphen or space inside a term matches either."""
    alts = []
    for t in terms:
        stem, star = (t[:-1], True) if t.endswith("*") else (t, False)
        body = r"[-\s]+".join(re.escape(w) for w in re.split(r"[-\s]+", stem))
        alts.append(body + (r"\w*" if star else r"\b"))
    return re.compile(r"\b(?:" + "|".join(alts) + ")", re.IGNORECASE)


def aiid_election_rule():
    """Return (version, matcher). The matcher takes an extract row (a dict)."""
    import yaml  # ingest otherwise runs on the standard library alone
    spec = yaml.safe_load(AIID_ELECTION_RULE.read_text())
    syn, ele = _term_pattern(spec["synthetic"]), _term_pattern(spec["election"])

    def matches(row: dict) -> bool:
        text = " ".join(row.get(k) or "" for k in spec["fields"])
        return bool(syn.search(text)) and bool(ele.search(text))
    return str(spec["version"]), matches


def _aiid_read(url: str) -> tuple[dict[str, bytes], int, str]:
    """Stream the tar.bz2 once, hashing every byte and keeping AIID_MEMBERS.
    Raises SourceError on a short or corrupt read."""
    h, seen = hashlib.sha256(), [0]
    try:
        resp = urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=600)
    except urllib.error.HTTPError as e:
        raise SourceError(f"HTTP {e.code} {e.reason} for {url}") from e
    except Exception as e:
        raise SourceError(f"{type(e).__name__}: {e}") from e

    class _Hashing(io.RawIOBase):
        def readable(self):
            return True

        def readinto(self, b):
            chunk = resp.read(len(b))
            h.update(chunk)
            seen[0] += len(chunk)
            b[:len(chunk)] = chunk
            return len(chunk)

    got: dict[str, bytes] = {}
    try:
        with resp, tarfile.open(fileobj=io.BufferedReader(_Hashing(), 1 << 20), mode="r|bz2") as tar:
            for m in tar:
                parts = m.name.split("/")
                if len(parts) == 2 and parts[1] in AIID_MEMBERS and m.isfile():
                    got[parts[1]] = tar.extractfile(m).read()
        while resp.read(1 << 20):   # anything after the tar end still gets hashed
            pass
    except (tarfile.TarError, EOFError, OSError) as e:
        raise SourceError(f"snapshot unreadable after {seen[0]} bytes: {e}") from e
    return got, seen[0], h.hexdigest()


def aiid_snapshot(source_id: str) -> Fetched:
    """Fetch the newest weekly snapshot and return the per-incident extract."""
    page = fetch(source_id, AIID_PAGE)
    links = {m.group(1): m.group(0) for m in AIID_LINK.finditer(page.text)}
    if not links:
        raise SourceError("no backup-*.tar.bz2 links on the snapshots page — the page changed")
    stamp = max(links)
    url = links[stamp]
    taken = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - taken).days
    if age > AIID_MAX_AGE_DAYS:
        raise SourceError(f"newest snapshot is {stamp}, {age} days old — snapshots have stopped")

    # One retry: on 2026-10-04 one read ended 0.9 MB short without a network
    # error, and only bzip2's end-of-stream check caught it.
    for attempt in (1, 2):
        try:
            got, size, digest = _aiid_read(url)
            break
        except SourceError:
            if attempt == 2:
                raise
    if set(got) != AIID_MEMBERS:
        raise SourceError(f"snapshot is missing {sorted(AIID_MEMBERS - set(got))}")

    csv.field_size_limit(1 << 30)
    entered: dict[str, str] = {}
    reports = csv.DictReader(io.StringIO(got["reports.csv"].decode("utf-8")))
    if not {"report_number", "date_submitted"} <= set(reports.fieldnames or []):
        raise SourceError(f"reports.csv header changed: {reports.fieldnames}")
    for r in reports:
        entered[r["report_number"]] = r["date_submitted"][:10]

    mit_reader = csv.DictReader(io.StringIO(got["classifications_MIT.csv"].decode("utf-8")))
    mit_header = list(mit_reader.fieldnames or [])
    mit = list(mit_reader)
    if not mit or not set(AIID_MIT_COLUMNS) <= set(mit_header):
        raise SourceError(f"classifications_MIT.csv header changed: missing "
                          f"{sorted(set(AIID_MIT_COLUMNS) - set(mit_header))} in {mit_header}")
    # Every published label is kept, machine-made or not; `mit_human_corrected`
    # says which ones a person corrected, so a reader can filter later.
    labels = {r["Incident ID"]: r for r in mit if r["Published"] == "True"}
    corrected = {"True": True, "False": False}
    for i, r in labels.items():
        if r["Human Corrected"] not in corrected and r["Human Corrected"] != "":
            raise SourceError(f"incident {i}: Human Corrected is {r['Human Corrected']!r}")

    incidents = csv.DictReader(io.StringIO(got["incidents.csv"].decode("utf-8")))
    if not AIID_INCIDENT_COLUMNS <= set(incidents.fieldnames or []):
        raise SourceError(f"incidents.csv header changed: {incidents.fieldnames}")
    rows = []
    for r in incidents:
        try:
            nums = [str(n) for n in json.loads(r["reports"])]
        except ValueError as e:
            raise SourceError(f"incident {r['incident_id']}: reports list unreadable") from e
        dates = sorted(entered[n] for n in nums if entered.get(n))
        lab = labels.get(r["incident_id"], {})
        rows.append([int(r["incident_id"]), r["date"], dates[0] if dates else None,
                     lab.get("Entity"), lab.get("Intent"), lab.get("Timing"),
                     lab.get("Risk Subdomain"), r.get("title", ""), r.get("description", ""),
                     corrected.get(lab.get("Human Corrected")), lab.get("Prompt Version") or None])
    body = json.dumps({
        "_assembled_by": "tools/ingest.py",
        "_note": ("EXTRACT, NOT RAW: one row per incident. The snapshot's url, byte "
                  "count and sha256, and each member file's sha256, are recorded so "
                  "the exact source can be re-fetched and checked."),
        "snapshot": {"url": url, "taken": taken.isoformat(), "bytes": size,
                     "sha256": digest, "reads": attempt},
        "members": {k: {"bytes": len(v), "sha256": hashlib.sha256(v).hexdigest()}
                    for k, v in sorted(got.items())},
        "license": got["license.txt"].decode("utf-8").strip(),
        "mit_header": mit_header,
        "columns": ["incident_id", "date", "first_entered", "mit_entity",
                    "mit_intent", "mit_timing", "mit_subdomain", "title",
                    "description", "mit_human_corrected", "mit_prompt_version"],
        "rows": sorted(rows)}).encode()
    return Fetched(source_id=source_id, url=url, status=200,
                   content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


def _aiid_fetch(source_id: str, url: str) -> Fetched:
    return aiid_snapshot(source_id)


@handler("aiid", dial="ai_shock", ext="json.gz", cadence="weekly",
         url=AIID_PAGE, fetcher=_aiid_fetch,
         expect=("newest snapshot within 21 days, read to the end of its bzip2 "
                 "stream; incidents, reports and MIT classification headers as "
                 "known; incident ids unique; every incident dated"),
         note=("Monthly AI incident counts by MIT label, with the month each "
               "entered the database, and election deepfakes by the word rule "
               "in data/reference/aiid_election_synthetic.yml. Measures the "
               "catalogue as much as the world; see docs/series.md."))
def _aiid(f: Fetched) -> list[Observation]:
    doc = json.loads(f.text)
    rows = [dict(zip(doc["columns"], r)) for r in doc["rows"]]
    if not rows:
        raise SourceError("no incidents in the snapshot")
    ids = [r["incident_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise SourceError("incident ids repeat — the export changed")
    _, election = aiid_election_rule()
    zero = {"incidents": 0, "labelled": 0, "ai_unintentional": 0, "misuse": 0,
            "election_synthetic": 0}
    by: dict[str, dict[str, int]] = {}
    for r in rows:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"] or ""):
            raise SourceError(f"incident {r['incident_id']} has no usable date: {r['date']!r}")
        c = by.setdefault(r["date"][:7], dict(zero))
        c["incidents"] += 1
        if election(r):
            c["election_synthetic"] += 1
        if r["mit_entity"]:
            c["labelled"] += 1
            if r["mit_entity"] == "AI" and r["mit_intent"] == "Unintentional":
                c["ai_unintentional"] += 1
            if r["mit_entity"] == "Human" and r["mit_intent"] == "Intentional":
                c["misuse"] += 1
        if r["first_entered"]:
            e = by.setdefault(r["first_entered"][:7], dict(zero))
            e["entered"] = e.get("entered", 0) + 1
    obs = []
    for m in sorted(by):
        for k, v in by[m].items():
            obs.append(Observation("aiid", "ai_shock", k, v, "incidents", m))
    return obs


# ---- AI and cyber: exploited flaws (CISA KEV) and AI-found flaws (CVE) -----
#
# CONTEXT, NOT SCORED. Method v0.1 has no cyber indicator; these two feeds
# are collected so a v0.2 can decide whether to add one, after the series
# are tested on the months nobody chose (docs/series.md). The hand-kept
# record of AI used in real attacks is data/events/ai_cyber_events.yml.
#
# CISA's Known Exploited Vulnerabilities catalogue: every flaw CISA has
# evidence of attackers using, with the date it was listed. One JSON file
# with the whole history. The catalogue opened in November 2021 by loading
# a backlog, so 2021-22 additions are mostly old flaws listed late, not new
# exploitation; see docs/series.md.
KEV_URL = ("https://www.cisa.gov/sites/default/files/feeds/"
           "known_exploited_vulnerabilities.json")
KEV_FIELDS = {"cveID", "dateAdded", "knownRansomwareCampaignUse"}
KEV_MAX_AGE_DAYS = 30    # CISA adds entries most weekdays
KEV_MIN_ENTRIES = 1500   # 1,850 on 2026-12-16; it only grows


def kev_entries(f: Fetched) -> list[dict]:
    """The catalogue's entries, after checking its shape and freshness."""
    assert_not_html(f, "JSON")
    try:
        doc = json.loads(f.text)
        rows = doc["vulnerabilities"]
    except (ValueError, KeyError, TypeError) as e:
        raise SourceError("KEV feed is not the catalogue JSON") from e
    if len(rows) != doc.get("count"):
        raise SourceError(f"KEV says count {doc.get('count')} but lists {len(rows)}")
    if len(rows) < KEV_MIN_ENTRIES:
        raise SourceError(f"KEV lists only {len(rows)} entries — truncated?")
    for r in rows:
        if not KEV_FIELDS <= set(r):
            raise SourceError(f"KEV entry missing {sorted(KEV_FIELDS - set(r))}: {r.get('cveID')}")
        if not re.fullmatch(r"CVE-\d{4}-\d{4,}", r["cveID"]) or \
                not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["dateAdded"]):
            raise SourceError(f"KEV entry unreadable: {r['cveID']!r} {r['dateAdded']!r}")
        if r["knownRansomwareCampaignUse"] not in ("Known", "Unknown"):
            raise SourceError(f"{r['cveID']}: ransomware flag {r['knownRansomwareCampaignUse']!r}")
    newest = max(date.fromisoformat(r["dateAdded"]) for r in rows)
    if (datetime.now(timezone.utc).date() - newest).days > KEV_MAX_AGE_DAYS:
        raise SourceError(f"newest KEV entry is {newest} — the catalogue has stalled")
    return rows


@handler("cisa_kev", dial="ai_shock", ext="json.gz", cadence="weekly", url=KEV_URL,
         expect=("JSON catalogue whose count matches its entries, at least "
                 f"{KEV_MIN_ENTRIES}, each with a CVE id, a date added and a ransomware "
                 f"flag; newest entry within {KEV_MAX_AGE_DAYS} days"),
         note=("CONTEXT, not scored: flaws CISA lists as exploited, by month listed, and "
               "how many are known to be used in ransomware. Says nothing about AI on "
               "its own; read beside cve_list. See docs/series.md."))
def _cisa_kev(f: Fetched) -> list[Observation]:
    by: dict[str, dict[str, int]] = {}
    for r in kev_entries(f):
        c = by.setdefault(r["dateAdded"][:7], {"kev_added": 0, "kev_ransomware_known": 0})
        c["kev_added"] += 1
        c["kev_ransomware_known"] += r["knownRansomwareCampaignUse"] == "Known"
    return [Observation("cisa_kev", "ai_shock", k, v, "CVEs", m)
            for m in sorted(by) for k, v in by[m].items()]


# The CVE List (CVE Program, cvelistV5): every CVE record, in CVE JSON 5,
# published daily as one baseline zip on GitHub (671 MB on 2026-12-17, a zip
# holding cves.zip). Two things are read from it:
#
#   * which records credit an AI system as finder, by the fixed word rule in
#     data/reference/cve_ai_credit.yml (named_ai = a model or product is
#     named; ai_program = an AI-driven research programme is named). A FLOOR:
#     most records carry no credit at all.
#   * the publication date of every CVE in CISA's KEV catalogue, fetched in
#     the same run, so the gap from publication to "known exploited" can be
#     measured without a second source.
#
# Volumes are not comparable across 2026: published records went from 48,150
# in 2025 to over 120,000 in 2026, and Google's threat team notes that
# automated numbering for open-source projects alone (the Linux kernel CNA
# assigned about 5,000 in January-August 2026) inflates the base. The kernel
# CNA's records are counted separately so they can be set aside.
#
# EXTRACT, NOT RAW: the zip is far beyond GitHub's file limit, so the archive
# keeps monthly counts, every AI-credited record with its matching credits,
# and the KEV join, plus the zip's url, size and sha256 so the exact file can
# be re-fetched and checked. Set CVELIST_DIR to a local checkout of cvelistV5
# to read that instead of downloading (recorded in the extract).
CVE_RELEASES = "https://api.github.com/repos/CVEProject/cvelistV5/releases/latest"
CVE_ASSET = re.compile(r"^\d{4}-\d{2}-\d{2}_all_CVEs_at_midnight\.zip(\.zip)?$")
CVE_RULE = ROOT / "data" / "reference" / "cve_ai_credit.yml"
CVE_MIN_RECORDS = 400_000      # 448,943 files on 2026-12-17
CVE_MAX_AGE_DAYS = 3           # the baseline is rebuilt every midnight
CVE_KERNEL_CNA = "Linux"
CVE_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def cve_ai_rule():
    """Return (version, classify). classify takes a list of credit values and
    returns ('named_ai' | 'ai_program' | None, the values that matched)."""
    import yaml  # ingest otherwise runs on the standard library alone
    spec = yaml.safe_load(CVE_RULE.read_text())
    named, program = _term_pattern(spec["named_ai"]), _term_pattern(spec["ai_program"])
    whole = {v.lower() for v in spec.get("named_ai_whole_value") or []}

    def classify(values: list[str]) -> tuple[str | None, list[str]]:
        hit = [v for v in values if v.strip().lower() in whole or named.search(v)]
        if hit:
            return "named_ai", hit
        hit = [v for v in values if program.search(v)]
        return ("ai_program", hit) if hit else (None, [])
    return str(spec["version"]), classify


def _cve_records(z: zipfile.ZipFile):
    for info in z.infolist():
        name = info.filename.rsplit("/", 1)[-1]
        if name.startswith("CVE-") and name.endswith(".json"):
            yield info.filename, z.read(info)


def _cve_local(root: Path):
    for p in root.rglob("CVE-*.json"):
        yield str(p.relative_to(root)), p.read_bytes()


def cve_extract(source_id: str, url: str = CVE_RELEASES) -> Fetched:
    """Read every CVE record once and return the extract (see above)."""
    import tempfile
    version, classify = cve_ai_rule()
    kev_f = fetch(source_id, KEV_URL)
    kev = {r["cveID"]: r["dateAdded"] for r in kev_entries(kev_f)}

    local = os.environ.get("CVELIST_DIR")
    tmp = None
    if local:
        root = Path(local)
        if not (root / "cves").is_dir():
            raise SourceError(f"CVELIST_DIR={local} has no cves/ folder")
        records = _cve_local(root / "cves")
        head = root / ".git" / "HEAD"
        commit = None
        try:   # a checkout's commit identifies the exact records read
            import subprocess
            commit = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                    capture_output=True, text=True, check=True).stdout.strip()
        except Exception:
            commit = head.read_text().strip() if head.exists() else None
        origin = {"local_checkout_commit": commit,
                  "url": f"https://github.com/CVEProject/cvelistV5/tree/{commit}" if commit else None,
                  "note": "read from a local cvelistV5 checkout (CVELIST_DIR), not the "
                          "release zip; the commit identifies the records read"}
    else:
        rel = fetch(source_id, url, headers={"Accept": "application/vnd.github+json"})
        assert_not_html(rel, "JSON")
        try:
            rdoc = json.loads(rel.text)
            asset = next(a for a in rdoc["assets"] if CVE_ASSET.match(a["name"]))
        except (ValueError, KeyError, StopIteration) as e:
            raise SourceError("cvelistV5 latest release has no all_CVEs_at_midnight zip") from e
        stamp = date.fromisoformat(asset["name"][:10])
        if (datetime.now(timezone.utc).date() - stamp).days > CVE_MAX_AGE_DAYS:
            raise SourceError(f"newest baseline zip is {stamp} — releases have stopped")
        zurl = asset["browser_download_url"]
        tmp = tempfile.TemporaryDirectory()
        outer = Path(tmp.name) / "outer.zip"
        h, size = hashlib.sha256(), 0
        try:
            req = urllib.request.Request(zurl, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=600) as resp, outer.open("wb") as out:
                while chunk := resp.read(1 << 20):
                    h.update(chunk)
                    size += len(chunk)
                    out.write(chunk)
        except Exception as e:
            raise SourceError(f"baseline zip download failed after {size} bytes: {e}") from e
        if size != asset.get("size"):
            raise SourceError(f"baseline zip is {size} bytes, the release says {asset.get('size')}")
        try:
            z = zipfile.ZipFile(outer)
            inner = [n for n in z.namelist() if n.endswith(".zip")]
            if inner:   # the .zip.zip holds cves.zip
                z.extract(inner[0], tmp.name)
                z = zipfile.ZipFile(Path(tmp.name) / inner[0])
        except zipfile.BadZipFile as e:
            raise SourceError(f"baseline zip unreadable: {e}") from e
        records = _cve_records(z)
        origin = {"release": rdoc.get("tag_name"), "asset": asset["name"], "url": zurl,
                  "bytes": size, "sha256": h.hexdigest(), "inner": inner[:1]}

    zero = {"published": 0, "linux_kernel": 0, "with_credit": 0,
            "named_ai": 0, "ai_program": 0}
    months: dict[str, dict[str, int]] = {}
    ai_rows, kev_rows, seen, rejected = [], [], 0, 0
    try:
        for name, raw in records:
            try:
                d = json.loads(raw)
                meta = d["cveMetadata"]
            except (ValueError, KeyError) as e:
                raise SourceError(f"{name}: not a CVE JSON 5 record") from e
            seen += 1
            if meta.get("state") == "REJECTED":
                rejected += 1
                continue
            if meta.get("state") != "PUBLISHED":
                raise SourceError(f"{name}: state {meta.get('state')!r}")
            cid, pub = meta["cveId"], (meta.get("datePublished") or "")[:10]
            if cid in kev:
                kev_rows.append([cid, pub or None, kev[cid]])
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub):
                continue   # a few old records have no publication date
            cna = (d.get("containers") or {}).get("cna") or {}
            credits = [str(c.get("value") or "") for c in cna.get("credits") or []]
            c = months.setdefault(pub[:7], dict(zero))
            c["published"] += 1
            c["linux_kernel"] += meta.get("assignerShortName") == CVE_KERNEL_CNA
            c["with_credit"] += bool(credits)
            tier, hit = classify(credits)
            if tier:
                c[tier] += 1
                # Credits carry researchers' email addresses; the archive keeps
                # who was credited, never how to reach them.
                hit = [CVE_EMAIL.sub("<email>", v) for v in hit]
                ai_rows.append([cid, pub, meta.get("assignerShortName"), tier, hit])
    finally:
        if tmp:
            tmp.cleanup()
    if seen < CVE_MIN_RECORDS:
        raise SourceError(f"only {seen} CVE records read — the zip is incomplete")
    missing = sorted(set(kev) - {r[0] for r in kev_rows})
    body = json.dumps({
        "_assembled_by": "tools/ingest.py",
        "_note": ("EXTRACT, NOT RAW: monthly counts by publication month, every "
                  "AI-credited record with the credits that matched, and the "
                  "publication date of every KEV entry. The source's url, size and "
                  "sha256 are recorded so the exact file can be re-fetched and checked."),
        "source": origin,
        "records_read": seen, "rejected": rejected,
        "rule": {"file": "data/reference/cve_ai_credit.yml", "version": version},
        "kev": {"url": KEV_URL, "sha256": kev_f.sha256,
                "catalog_version": json.loads(kev_f.text).get("catalogVersion"),
                "not_in_cve_list": missing},
        "months": dict(sorted(months.items())),
        "ai_columns": ["cve", "published", "assigner", "tier", "matched_credits"],
        "ai_rows": sorted(ai_rows),
        "kev_columns": ["cve", "published", "kev_added"],
        "kev_rows": sorted(kev_rows)}).encode()
    return Fetched(source_id=source_id, url=origin.get("url") or url, status=200,
                   content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


def _cve_fetch(source_id: str, url: str) -> Fetched:
    return cve_extract(source_id, url)


@handler("cve_list", dial="ai_shock", ext="json.gz", cadence="monthly",
         url=CVE_RELEASES, fetcher=_cve_fetch,
         expect=(f"newest baseline zip within {CVE_MAX_AGE_DAYS} days and its full "
                 f"size; at least {CVE_MIN_RECORDS:,} CVE JSON 5 records, each "
                 "PUBLISHED or REJECTED"),
         note=("CONTEXT, not scored: CVE records published per month, those crediting "
               "an AI finder by the word rule in data/reference/cve_ai_credit.yml (a "
               "floor), and days from publication to CISA's exploited list. See "
               "docs/series.md."))
def _cve_list(f: Fetched) -> list[Observation]:
    doc = json.loads(f.text)
    if not doc.get("months"):
        raise SourceError("no months in the CVE extract")
    obs = [Observation("cve_list", "ai_shock", k, v, "CVE records", m)
           for m, row in doc["months"].items() for k, v in row.items()]
    ai = {r[0] for r in doc["ai_rows"]}
    for cid, pub, added in doc["kev_rows"]:
        if cid in ai:   # an AI-credited flaw that CISA later listed as exploited
            obs.append(Observation("cve_list", "ai_shock", "kev_ai_credited", 1,
                                   "CVE records", added[:7], notes=cid))
        if pub:
            lag = (date.fromisoformat(added) - date.fromisoformat(pub)).days
            obs.append(Observation("cve_list", "ai_shock", "kev_days_after_publication",
                                   lag, "days", added[:7], notes=cid))
    return obs


# ---- Nuclear warhead inventories (FAS, via Our World in Data) -------------
#
# The rubric's warhead_inventory: the Federation of American Scientists'
# "Status of World Nuclear Forces", which Our World in Data republishes as two
# CSVs: every state's military stockpile each year since 1945, and the newest
# year split into deployed strategic, deployed nonstrategic, reserve and
# retired. FAS dates each estimate to the beginning of its year, so 2026 is
# January 2026. sources.yml had this as tier C, "transcribe ~9 numbers once a
# year"; the CSVs make it a file.
#
# THESE ARE ESTIMATES OF SECRETS. No state but the US and (until 2023) Russia
# publishes a number, and FAS revises past years as information emerges. OWID
# replaces the whole history on each update, so, as with V-Dem, never splice
# one fetch's history onto another's.
#
# OWID's "minor processing" is checked against FAS's own page in the same run:
# FAS's headline sentence gives the total inventory and the military stockpile
# for its year, and its table gives each state's row. When FAS's year is the
# newest in the CSVs, every state's stockpile and both totals must agree.
#
# FAS'S OWN TABLE DOES NOT ADD UP FOR INDIA (checked 2026-10-05): its
# components sum to 178 and its stockpile reads 190, and the deployed column's
# total (~3,912) is 12 more than its rows. OWID copies the table faithfully.
# Recorded per state as `component_gap`, never corrected and never a failure:
# the gap is the publisher's, and hiding it would be inventing a number.
#
# "World" in the stockpile CSV is the total inventory: military stockpiles
# plus retired warheads awaiting dismantlement, which OWID counts only in the
# world row. In the newest year World - sum of states must equal the inventory
# CSV's retired column. It is NOT read as retired in earlier years: before the
# mid-1980s the world total and the state rows were estimated separately, and
# World falls below the states' sum in seven years (1967-69, 1976-78, 1980).
# Stored as world_minus_states, as a difference and nothing more.
WARHEAD_STOCKPILES = "https://ourworldindata.org/grapher/nuclear-warhead-stockpiles"
WARHEAD_INVENTORIES = "https://ourworldindata.org/grapher/nuclear-warhead-inventories"
WARHEAD_QUERY = "?v=1&csvType=full&useColumnShortNames=true"
FAS_STATUS_PAGE = "https://fas.org/initiative/status-world-nuclear-forces/"
WARHEAD_STATES = ["China", "France", "India", "Israel", "North Korea", "Pakistan",
                  "Russia", "United Kingdom", "United States"]
WARHEAD_FORMER = ["South Africa"]   # dismantled by 1991; kept, always 0 since
WARHEAD_PARTS = ["deployed_strategic", "deployed_nonstrategic", "reserve_nondeployed"]
WARHEAD_MAX_LAG_YEARS = 1    # FAS updates each spring; older than last year means stalled


def _fas_status(page: str) -> dict:
    """FAS's headline totals and per-state table, from the page text."""
    t = re.sub(r"<[^>]+>", " ", page)
    t = " ".join(html.unescape(t).split())
    m = re.search(r"possessed roughly ([\d,]+) warheads as of the beginning of (\d{4})", t)
    s = re.search(r"roughly ([\d,]+) are in military stockpiles", t)
    head = t.find("Military Stockpile")
    if not (m and s) or head < 0:
        raise SourceError("FAS status page: headline totals or table not found — "
                          "the page has changed shape")
    num = r"(~?[\d,]+|n\.a\.)(?:\([a-z]\))?"
    rows = {}
    for st in WARHEAD_STATES:
        r = re.compile(re.escape(st) + r"\s+" + r"\s+".join([num] * 5)).search(t, head)
        if not r:
            raise SourceError(f"FAS status page: no table row for {st}")
        rows[st] = [None if v == "n.a." else int(v.lstrip("~").replace(",", ""))
                    for v in r.groups()]
    return {"year": int(m.group(2)),
            "total_inventory": int(m.group(1).replace(",", "")),
            "military_stockpile": int(s.group(1).replace(",", "")),
            "columns": WARHEAD_PARTS + ["military_stockpile", "total_inventory"],
            "rows": rows}


def warhead_files(source_id: str, url: str = WARHEAD_STOCKPILES) -> Fetched:
    """Both OWID CSVs, the stockpile file's metadata and FAS's own table,
    assembled into one archived document. The CSVs are kept whole; of FAS's
    page (HTML, ~120 KB) the extracted table and the page's hash."""
    parts, doc = [], {"_assembled_by": "tools/ingest.py"}
    for key, u, kind in [("stockpiles_csv", WARHEAD_STOCKPILES + ".csv" + WARHEAD_QUERY, "CSV"),
                         ("inventories_csv", WARHEAD_INVENTORIES + ".csv" + WARHEAD_QUERY, "CSV"),
                         ("metadata", WARHEAD_STOCKPILES + ".metadata.json" + WARHEAD_QUERY, "JSON"),
                         ("fas", FAS_STATUS_PAGE, "HTML")]:
        f = fetch(source_id, u)
        assert_not_html(f, kind)
        parts.append({"url": u, "sha256": f.sha256, "bytes": len(f.body)})
        if key == "metadata":
            try:
                col = json.loads(f.text)["columns"]["number_of_warheads"]
            except (ValueError, KeyError) as e:
                raise SourceError("OWID metadata: no number_of_warheads column") from e
            doc[key] = {k: col.get(k) for k in ("lastUpdated", "nextUpdate", "citationLong")}
        elif key == "fas":
            doc[key] = _fas_status(f.text)
        else:
            doc[key] = f.text.lstrip("﻿")
    doc["_requests"] = parts
    body = json.dumps(doc, separators=(",", ":")).encode()
    return Fetched(source_id=source_id, url=WARHEAD_STOCKPILES, status=200,
                   content_type="application/json", body=body,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(body).hexdigest())


def warhead_years(f: Fetched) -> tuple[dict[str, dict], dict]:
    """Per year: each state's military stockpile, their sum, the total
    inventory and retired warheads. Plus the newest year's breakdown and the
    FAS cross-check."""
    doc = json.loads(f.text)
    rows = list(csv.DictReader(io.StringIO(doc["stockpiles_csv"])))
    if not rows or list(rows[0]) != ["entity", "code", "year", "number_of_warheads"]:
        raise SourceError(f"stockpiles: unexpected columns {list(rows[0]) if rows else 'no rows'}")
    by: dict[str, dict[int, int]] = {}
    for r in rows:
        try:
            y, n = int(r["year"]), int(r["number_of_warheads"])
        except ValueError as e:
            raise SourceError(f"stockpiles: non-integer row {r}") from e
        if n < 0 or y in by.get(r["entity"], {}):
            raise SourceError(f"stockpiles: bad or duplicate row {r['entity']} {y} {n}")
        by.setdefault(r["entity"], {})[y] = n
    expected = set(WARHEAD_STATES + WARHEAD_FORMER + ["World"])
    if set(by) != expected:
        raise SourceError(f"stockpiles: entities {sorted(set(by) ^ expected)} added or missing")
    years = sorted(by["World"])
    for e, ys in by.items():
        if sorted(ys) != years:
            raise SourceError(f"stockpiles: {e} does not cover {years[0]}-{years[-1]} every year")
    newest = years[-1]
    if newest < datetime.now(timezone.utc).year - WARHEAD_MAX_LAG_YEARS:
        raise SourceError(f"newest year is {newest} — the file has stopped updating")

    out: dict[str, dict] = {}
    for y in years:
        states = {s: by[s][y] for s in WARHEAD_STATES + WARHEAD_FORMER if by[s][y]}
        stock = sum(states.values())
        out[str(y)] = {"military_stockpile": stock, "total_inventory": by["World"][y],
                       "world_minus_states": by["World"][y] - stock, "states": states}
    for prev, y in zip(years, years[1:]):
        a, b = out[str(prev)]["states"], out[str(y)]["states"]
        out[str(y)]["states_increasing"] = sorted(s for s in b if b[s] > a.get(s, 0))
        out[str(y)]["states_decreasing"] = sorted(s for s in a if b.get(s, 0) < a[s])

    inv = list(csv.DictReader(io.StringIO(doc["inventories_csv"])))
    cols = ["entity", "code", "year"] + WARHEAD_PARTS + ["retired"]
    if not inv or list(inv[0]) != cols:
        raise SourceError(f"inventories: unexpected columns {list(inv[0]) if inv else 'no rows'}")
    if {int(r["year"]) for r in inv} != {newest}:
        raise SourceError(f"inventories: years {sorted({r['year'] for r in inv})}, "
                          f"expected only {newest}")
    if sorted(r["entity"] for r in inv) != WARHEAD_STATES:
        raise SourceError("inventories: states differ from the nine")
    breakdown = {}
    for r in inv:
        v = {k: int(r[k]) for k in WARHEAD_PARTS + ["retired"]}
        gap = by[r["entity"]][newest] - sum(v[k] for k in WARHEAD_PARTS)
        if gap:
            v["component_gap"] = gap
        breakdown[r["entity"]] = v
    retired = sum(v["retired"] for v in breakdown.values())
    if retired != out[str(newest)]["world_minus_states"]:
        raise SourceError(f"{newest}: retired column sums to {retired}, World minus "
                          f"states gives {out[str(newest)]['world_minus_states']}")
    out[str(newest)]["retired"] = retired

    fas = doc["fas"]
    check = {"fas_year": fas["year"], "url": FAS_STATUS_PAGE}
    if fas["year"] == newest:
        n = out[str(newest)]
        wrong = [s for s in WARHEAD_STATES if fas["rows"][s][3] != by[s][newest]]
        if wrong or fas["total_inventory"] != n["total_inventory"] \
                or fas["military_stockpile"] != n["military_stockpile"]:
            raise SourceError(f"{newest}: OWID disagrees with FAS's own table "
                              f"({', '.join(wrong) or 'totals'})")
        check["agrees"] = True
    else:
        # OWID lags FAS by weeks each spring; a year apart is a fact, not a failure.
        check["agrees"] = None
        check["note"] = f"FAS page is for {fas['year']}, OWID's newest year is {newest}"
    return out, {"year": newest, "states": breakdown, "fas_check": check,
                 "owid": doc["metadata"], "requests": doc["_requests"]}


@handler("fas_warheads", dial="nuclear", ext="json", cadence="annual",
         url=WARHEAD_STOCKPILES, fetcher=warhead_files,
         expect=("two OWID CSVs with fixed columns and the nine states plus South "
                 "Africa every year; World minus the states' sum equal to the newest "
                 "year's retired column; newest year within 1 year and "
                 "equal to FAS's own table when FAS's page is for the same year"),
         note=("FAS estimates of each state's warheads, as of the start of each "
               "year. Estimates of secrets, revised backwards; never splice "
               "fetches. Context for warhead_inventory; see docs/series.md."))
def _fas_warheads(f: Fetched) -> list[Observation]:
    years, newest = warhead_years(f)
    obs = []
    for y, r in years.items():
        obs.append(Observation("fas_warheads", "nuclear", "warheads_military_stockpile",
                               r["military_stockpile"], "warheads", y))
        obs.append(Observation("fas_warheads", "nuclear", "warheads_total_inventory",
                               r["total_inventory"], "warheads, incl. retired", y))
        for s, n in r["states"].items():
            obs.append(Observation("fas_warheads", "nuclear", "warheads_state_stockpile",
                                   n, "warheads", y, notes=s))
    y = str(newest["year"])
    for s, v in newest["states"].items():
        for k in WARHEAD_PARTS:
            obs.append(Observation("fas_warheads", "nuclear", f"warheads_{k}", v[k],
                                   "warheads", y, notes=s))
    return obs


# ---- Geopolitical Risk Index (Caldara & Iacoviello) ----------------------
#
# Monthly, from newspaper text: the share of articles about war, military
# threats, nuclear threats and terrorism, indexed to 1985-2019 = 100. The
# authors publish it only as legacy .xls or Stata .dta, so this is the one
# handler that needs a library (xlrd) rather than the standard library.
#
# IT MEASURES ATTENTION, NOT DANGER. An index built on article counts rises
# with how much the press writes about a war, which is not the same as how
# close anything is to nuclear use. docs/series.md tests it against the anchors
# and against months nobody chose before anything is built on it.
#
# The file's own codebook names the eight category-share columns only
# "Cat.1".."Cat.8". Caldara & Iacoviello (AER 2022) order them war threats,
# peace threats, military buildups, NUCLEAR THREATS, terror threats, beginning
# of war, escalation of war, terror acts. Checked against the data on
# 2026-09-23 rather than taken on trust: each category peaks where that order
# predicts (Cat.1 1938-09 Munich, Cat.6 1939-09, Cat.7 1944-06, Cat.8 2001-09).
# Cat.4 peaks in 1961-09 and 1963-08, the test resumption and the test-ban
# treaty, NOT at the Cuban Missile Crisis (which tops Cat.3, buildups): it
# tracks nuclear news topics, not nuclear danger. The handler re-runs two of
# those peak checks every time, so a reordered file fails instead of silently
# relabelling the nuclear column.
GPR_URL = "https://www.matteoiacoviello.com/gpr_files/data_gpr_export.xls"
GPR_COLUMNS = ["month", "GPR", "GPRT", "GPRA", "SHAREH_CAT_4", "SHAREH_CAT_8"]
GPR_MAX_LAG_MONTHS = 3   # older than this and the file has stopped updating


def _excel_month(serial: float) -> str:
    """Excel serial -> YYYY-MM. Serials below 61 predate Excel's phantom
    1900-02-29, so they count from one day later; xlrd refuses them as
    ambiguous, and 1900-01 is this file's first row."""
    base = date(1899, 12, 31) if serial < 61 else date(1899, 12, 30)
    d = base + timedelta(days=int(serial))
    if d.day != 1:
        raise SourceError(f"month cell {serial} is {d}, not the first of a month")
    return d.strftime("%Y-%m")


@handler("gpr", dial="nuclear", ext="xls", cadence="monthly", url=GPR_URL,
         expect=("legacy .xls with month,GPR,GPRT,GPRA and SHAREH_CAT_1..8 columns, "
                 "consecutive months from 1900 to within 3 months of today"),
         note=("Attention, not danger — a candidate sub-index; see docs/series.md. "
               "Emits the headline index, its threats/acts split, and the "
               "nuclear-threat article share."))
def _gpr(f: Fetched) -> list[Observation]:
    assert_not_html(f, "xls")
    if not f.body.startswith(b"\xd0\xcf\x11\xe0"):
        raise SourceError(f"not a legacy Excel file (first bytes {f.body[:8]!r})")
    try:
        import xlrd
    except ImportError as e:
        raise SourceError("xlrd not installed — pip install -r requirements.txt") from e
    try:
        sh = xlrd.open_workbook(file_contents=f.body).sheet_by_index(0)
    except xlrd.XLRDError as e:
        raise SourceError(f"unreadable workbook: {e}") from e
    hdr = [str(c.value) for c in sh.row(0)]
    missing = [c for c in GPR_COLUMNS if c not in hdr]
    if missing:
        raise SourceError(f"missing columns {missing} — format changed")
    col = {c: hdr.index(c) for c in GPR_COLUMNS}

    rows = []
    for r in range(1, sh.nrows):
        serial = sh.cell_value(r, col["month"])
        if serial == "":
            continue
        rows.append((_excel_month(float(serial)),
                     {c: sh.cell_value(r, i) for c, i in col.items() if c != "month"}))
    months = [m for m, _ in rows]
    for a, b in zip(months, months[1:]):
        if _shift(a, 1) != b:
            raise SourceError(f"months not consecutive: {a} then {b}")
    now = datetime.now(timezone.utc).strftime("%Y-%m")
    if months[-1] < _shift(now, -GPR_MAX_LAG_MONTHS):
        raise SourceError(f"latest month is {months[-1]} — the index has stopped "
                          f"updating; a stale value is worse than a visible hole")

    # The label check (see the comment above the URL). Cheap, and it is the
    # only thing standing between a reordered file and a mislabelled series.
    def peak(c):
        return max((v[c], m) for m, v in rows if v[c] != "")[1]
    if not ("1955" <= peak("SHAREH_CAT_4")[:4] <= "1965"):
        raise SourceError(f"Cat.4 peaks in {peak('SHAREH_CAT_4')}, not in the 1955-65 "
                          f"test-ban years — it may no longer be the nuclear column")
    if peak("SHAREH_CAT_8")[:4] != "2001":
        raise SourceError(f"Cat.8 peaks in {peak('SHAREH_CAT_8')}, not 2001 — the "
                          f"category order has changed")

    obs = []
    for m, v in rows:
        for c, metric in (("GPR", "gpr"), ("GPRT", "gpr_threats"), ("GPRA", "gpr_acts")):
            if v[c] != "":
                obs.append(Observation("gpr", "nuclear", metric, round(float(v[c]), 2),
                                       "index, 1985-2019 = 100", m))
        if v["SHAREH_CAT_4"] != "":
            obs.append(Observation("gpr", "nuclear", "nuclear_threat_share",
                                   round(float(v["SHAREH_CAT_4"]), 4),
                                   "% of articles, 3 historical newspapers", m,
                                   notes="Cat.4 — nuclear news topics, not danger"))
    return obs


def _shift(month: str, delta: int) -> str:
    y, m = int(month[:4]), int(month[5:7])
    t = y * 12 + (m - 1) + delta
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


# ---- Global Trade Alert: harmful and liberalising measures ---------------
#
# trade_regime asks for "tariff escalation and retaliation cycles". GTA
# documents government trade-policy measures and rates each one Red (harmful),
# Amber (likely harmful) or Green (liberalising). This counts them per month
# of announcement. Counting is done HERE, from each record's gta_evaluation,
# not by GTA's server-side evaluation filter, whose name-vs-ID semantics its
# docs leave open; the counting rule stays reviewable, as for UCDP.
#
# LICENCE (sources.yml, trade_regime, licensing_check): data from the API is
# Internal Use by default. Storing raw pulls in this PRIVATE repo is within
# that; making the repo public with them in it, or publishing a reading built
# on them, is not without GTA's written Derived Use grant. The key travels in a
# header and must never be committed (API Terms s2.1).
#
# Written 2026-10-02 from GTA's own API reference (github.com/global-trade-
# alert/docs, .api/gta-data.md); first live run the same day held every check.
# This key sees nothing announced after 2026-04-05 (sources.yml, data_end).
# The response is a BARE LIST with no total count, so completeness cannot be
# checked against the server the way FluNet's is. Instead every page is
# checked for the two ways a filter or pager fails silently:
#   * an ignored offset returns the same page again — any intervention_id
#     seen on an earlier page raises;
#   * an ignored date filter returns everything — any record announced
#     outside the requested window raises.
# Paging stops at a short page and raises rather than truncating at the cap.
GTA_URL = "https://api.globaltradealert.org/api/v1/data/"
GTA_PAGE = 1000
GTA_MAX_PAGES = 40             # bounds the loop; the record allowance binds first
GTA_PAUSE_S = 1.0              # pace requests; see the limits below
# The owner's GTA account shows "Rate limit: 1000/day, 4000/week" — rolling
# windows, per its 429 body ("within 24h"). Measured
# 2026-10-02: it counts RECORDS RETURNED, not requests — two requests, one
# returning 0 rows and one returning 10, moved the counter by exactly 10. So a
# page of 1,000 rows spends a whole day's allowance, and the original design (a
# 13-month window every month, ~100 requests of history) was impossible.
#
# Every record fetched is written to a usage ledger committed beside the
# archive, so the allowance is tracked across runs and sessions, not just
# within one process. Each request asks for no more rows than the ledger says
# are left today and this week, with headroom under GTA's own limits. When
# nothing is left the window raises GTABudgetSpent: the backfill treats that
# as "resume tomorrow", ingest as an ordinary failure. Rows already fetched for
# a window that did not finish are spent and not kept — windows are one month
# so that loss is bounded.
GTA_DAILY_RECORDS = 900        # of 1,000/day
GTA_WEEKLY_RECORDS = 3600      # of 4,000/week, as a rolling 7 days (GTA's week
                               # boundary is not documented)
GTA_LEDGER = RAW / "gta_usage.json"
GTA_LEDGER_MARGIN_MIN = 10
GTA_EVALUATIONS = ("Red", "Amber", "Green")


class GTABudgetSpent(SourceError):
    """The record allowance ran out before the window was complete. Carries the
    rows fetched so far, so a caller can store them and resume."""
    def __init__(self, msg: str, rows: list):
        super().__init__(msg)
        self.rows = rows


def _gta_ledger() -> dict[str, int]:
    return json.loads(GTA_LEDGER.read_text()) if GTA_LEDGER.exists() else {}


def gta_records_left() -> int:
    # GTA's windows ROLL ("not more than 1000 entries ... within 24h", its 429
    # body, 2026-10-04): a calendar-day ledger let a run at 04:00 spend on top
    # of 900 records fetched at 08:00 the day before. Usage is logged by UTC
    # minute and counted for 24 hours plus a margin.
    now = datetime.now(timezone.utc)
    def within(hours: int) -> int:
        return sum(n for t, n in _gta_ledger().items()
                   if now - datetime.fromisoformat(t + "+00:00")
                   < timedelta(hours=hours, minutes=GTA_LEDGER_MARGIN_MIN))
    return max(0, min(GTA_DAILY_RECORDS - within(24), GTA_WEEKLY_RECORDS - within(24 * 7)))


def _gta_spend(n: int) -> None:
    led, minute = _gta_ledger(), datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    led[minute] = led.get(minute, 0) + n
    GTA_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    GTA_LEDGER.write_text(json.dumps(dict(sorted(led.items())), indent=2) + "\n")


def _gta_post(source_id: str, hdrs: dict, body: dict) -> Fetched:
    """One request. GTA answers an exhausted allowance with 429, which is the
    allowance running out, not the source breaking — raised as such."""
    try:
        return fetch(source_id, GTA_URL, headers=hdrs, data=json.dumps(body).encode())
    except SourceError as e:
        if "HTTP 429" in str(e):
            raise GTABudgetSpent(f"GTA refused: {e}", []) from e
        raise


def gta_window(source_id: str, start: date, end: date,
               resume: list | None = None) -> Fetched:
    """Every intervention announced in [start, end], paged and checked, as
    one archived document.

    `resume` is the rows of an earlier, unfinished pass over the same window.
    Paging restarts one row early and the overlapping row must be the same
    record, or the window has shifted underneath (GTA added or removed a record
    in between) and the resume is refused rather than risk a silent gap."""
    hdrs = {"Authorization": f"APIKey {secret('GTA_API_KEY')}",
            "Content-Type": "application/json"}
    rows: list = []
    seen: set = set()
    parts: list = []
    lo, hi = start.isoformat(), end.isoformat()
    offset = 0
    if resume:
        rows = list(resume[:-1])
        seen = {r.get("intervention_id") for r in rows}
        offset = len(rows)
        parts.append({"resumed_rows": len(rows)})
    for page in range(GTA_MAX_PAGES):
        limit = min(GTA_PAGE, gta_records_left())
        if limit == 0:
            raise GTABudgetSpent(f"GTA record allowance used up with {lo}..{hi} "
                                 f"incomplete after {len(rows)} rows — resume tomorrow",
                                 rows)
        # intervention_id breaks ties, so the order is total and paging stable.
        body = {"limit": limit, "offset": offset,
                "sorting": "date_announced,intervention_id",
                "request_data": {"announcement_period": [lo, hi]}}
        try:
            f = _gta_post(source_id, hdrs, body)
        except GTABudgetSpent as e:
            raise GTABudgetSpent(str(e), rows) from e
        assert_not_html(f, "JSON")
        try:
            d = json.loads(f.text)
        except ValueError as e:
            raise SourceError(f"page {page}: body is not JSON ({len(f.body)} bytes)") from e
        if not isinstance(d, list):
            raise SourceError(redact(f"page {page}: expected a list, got {str(d)[:200]}"))
        _gta_spend(len(d))
        if resume and page == 0 and (not d or d[0].get("intervention_id")
                                     != resume[-1].get("intervention_id")):
            raise SourceError(f"{lo}..{hi} shifted since the partial pass — "
                              f"discard it and fetch the window whole")
        if len(d) > limit:
            raise SourceError(f"page {page}: asked for {limit} rows, got {len(d)} — "
                              f"the limit was ignored")
        ids = [r.get("intervention_id") for r in d]
        if seen & set(ids):
            raise SourceError(f"page {page} repeats records from earlier pages — "
                              f"the offset was ignored; counts would double")
        outside = [r for r in d if not (lo <= str(r.get("date_announced") or "") <= hi)]
        if outside:
            raise SourceError(f"page {page}: {len(outside)} records announced outside "
                              f"{lo}..{hi} — the announcement_period filter was ignored")
        seen.update(ids)
        rows.extend(d)
        parts.append({"offset": offset, "limit": limit, "rows": len(d), "sha256": f.sha256})
        offset += len(d)
        if len(d) < limit:
            break
        time.sleep(GTA_PAUSE_S)
    else:
        raise SourceError(f"still paging after {GTA_MAX_PAGES} pages — refusing to "
                          f"report a truncated window as a complete one")
    doc = json.dumps({"_assembled_by": "tools/ingest.py", "_window": [lo, hi],
                      "_requests": parts, "value": rows}, separators=(",", ":")).encode()
    return Fetched(source_id=source_id, url=GTA_URL, status=200,
                   content_type="application/json", body=doc,
                   fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   sha256=hashlib.sha256(doc).hexdigest())


# COUNTING WITHOUT FETCHING. A 1-row request at offset k returns a row only if
# more than k records match, so doubling then halving k finds the count while
# only the probes that land on a record cost anything: ~15 records per
# evaluation for a month of ~1,000, against ~1,000 to fetch it. Verified
# 2026-10-03 on 2021-01 against the fully fetched window: 987 / 9 / 79 both
# ways. GTA's own evaluation filter selects the rating (IDs from its value
# mappings); every probe row is checked to carry the rating asked for and a
# date inside the window, so an ignored filter raises rather than miscounts.
GTA_EVALUATION_IDS = {"Red": 1, "Amber": 2, "Green": 3}


def gta_count(source_id: str, start: date, end: date, evaluation: str) -> tuple[int, list]:
    """Records announced in [start, end] rated `evaluation`, and the probes
    that found it: [offset, intervention_id or None] for each request."""
    hdrs = {"Authorization": f"APIKey {secret('GTA_API_KEY')}",
            "Content-Type": "application/json"}
    lo, hi = start.isoformat(), end.isoformat()
    probes: list = []

    def has(k: int) -> bool:
        if gta_records_left() == 0:
            raise GTABudgetSpent(f"GTA record allowance used up counting {lo}..{hi}", [])
        body = {"limit": 1, "offset": k, "sorting": "date_announced,intervention_id",
                "request_data": {"announcement_period": [lo, hi],
                                 "gta_evaluation": [GTA_EVALUATION_IDS[evaluation]]}}
        f = _gta_post(source_id, hdrs, body)
        assert_not_html(f, "JSON")
        try:
            d = json.loads(f.text)
        except ValueError as e:
            raise SourceError(f"probe {k}: body is not JSON ({len(f.body)} bytes)") from e
        if not isinstance(d, list) or len(d) > 1:
            raise SourceError(redact(f"probe {k}: expected a list of at most 1, "
                                     f"got {str(d)[:200]}"))
        _gta_spend(len(d))
        for r in d:
            if r.get("gta_evaluation") != evaluation:
                raise SourceError(f"asked for {evaluation}, got {r.get('gta_evaluation')!r} "
                                  f"— the evaluation filter was ignored")
            if not lo <= str(r.get("date_announced") or "") <= hi:
                raise SourceError(f"probe {k}: record outside {lo}..{hi} — the "
                                  f"announcement_period filter was ignored")
        probes.append([k, d[0].get("intervention_id") if d else None])
        time.sleep(GTA_PAUSE_S / 2)
        return bool(d)

    if not has(0):
        return 0, probes
    a, b = 0, 1                      # invariant: record at offset a, none at b
    while has(b):
        a, b = b, b * 2
    while b - a > 1:
        c = (a + b) // 2
        a, b = (c, b) if has(c) else (a, c)
    return a + 1, probes


# Re-read only the newest months each run: that is where GTA is still adding
# late-documented measures. Older months are the backfill's job, fetched once.
GTA_INGEST_MONTHS = 3


def _gta_fetch(source_id: str, url: str) -> Fetched:
    today = datetime.now(timezone.utc).date()
    start = date.fromisoformat(_shift(today.strftime("%Y-%m"), 1 - GTA_INGEST_MONTHS) + "-01")
    return gta_window(source_id, start, today)


@handler("gta", dial="coordination", ext="json", cadence="monthly", url=GTA_URL,
         requires=("GTA_API_KEY",), fetcher=_gta_fetch,
         expect=("bare JSON list per page; no intervention_id repeated across pages; "
                 "every record announced inside the window; gta_evaluation Red, "
                 "Amber or Green"),
         note=("Harmful (Red, Amber) and liberalising (Green) measures per month of "
               "announcement, for trade_regime. Internal Use licence — see sources.yml."))
def _gta(f: Fetched) -> list[Observation]:
    rows = json.loads(f.text).get("value") or []
    if not rows:
        raise SourceError(f"no interventions in the last {GTA_INGEST_MONTHS} months — "
                          f"implausible even allowing for GTA's documentation lag")
    by_month: dict[str, dict[str, int]] = {}
    for r in rows:
        ev, d = r.get("gta_evaluation"), str(r.get("date_announced") or "")
        if ev not in GTA_EVALUATIONS:
            raise SourceError(f"intervention {r.get('intervention_id')}: gta_evaluation "
                              f"{ev!r} not one of {GTA_EVALUATIONS} — the coding changed")
        if len(d) != 10:
            raise SourceError(f"intervention {r.get('intervention_id')}: no date_announced")
        acc = by_month.setdefault(d[:7], {e: 0 for e in GTA_EVALUATIONS})
        acc[ev] += 1
    obs = []
    for m, acc in sorted(by_month.items()):
        for ev in GTA_EVALUATIONS:
            obs.append(Observation("gta", "coordination", f"gta_{ev.lower()}", acc[ev],
                                   "interventions announced", m))
    return obs


# ---- Trade Policy Uncertainty Index (Caldara et al., Federal Reserve Board)
#
# Monthly since 1960: the share of articles in 7 newspapers (Boston Globe,
# Chicago Tribune, Guardian, LA Times, NYT, WSJ, Washington Post) that discuss
# trade policy uncertainty, scaled so 100 = 1% of articles. Like the GPR it is
# built from article counts, so it measures ATTENTION, and six of its seven
# papers are American, so it is mostly attention to US trade policy — the
# rubric's trade_regime is about the multilateral regime.
#
# Checked against the file on 2026-09-24:
#   * The workbook's own ReadMe is stale ("monthly from 1985-2020"; the data
#     runs 1960-01..2026-08) and mislabels TPU_SHARE as a percent — it is a
#     fraction. What holds instead, and is checked every run: TPU_SHARE =
#     TPU_RAW / N7 and TPU = 10,000 x TPU_SHARE.
#   * The quarterly TARIFFVOL column — the one measure built from actual
#     tariff data rather than news — ends in 2018Q4. Not used.
#   * The article pool has shrunk by two-thirds (N7 ~46,000 a month in 1990,
#     ~14,000 now), so the same index level rests on far fewer articles.
TPU_URL = "https://www.matteoiacoviello.com/tpu_files/tpu_web_latest.xlsx"
TPU_HEADER = ["DATE", "N7", "TPU_RAW", "TPU_SHARE", "TPU"]
TPU_MAX_LAG_MONTHS = 3


@handler("tpu", dial="coordination", ext="xlsx", cadence="monthly", url=TPU_URL,
         expect=("xlsx with sheet TPU_MONTHLY headed DATE,N7,TPU_RAW,TPU_SHARE,TPU; "
                 "consecutive months; SHARE = RAW/N7 and TPU = 10,000 x RAW/N7"),
         note=("Attention to (mostly US) trade policy uncertainty — context for "
               "trade_regime, not a sub-index; see docs/series.md."))
def _tpu(f: Fetched) -> list[Observation]:
    assert_not_html(f, "xlsx")
    try:
        z = zipfile.ZipFile(io.BytesIO(f.body))
    except zipfile.BadZipFile as e:
        raise SourceError(f"not an xlsx ({len(f.body)} bytes)") from e
    sheet = _xlsx_sheet_rows(z, "TPU_MONTHLY")
    rows = [sheet[k] for k in sorted(sheet, key=int)]
    cols = {v: c for c, v in rows[0].items()}
    if [v for v in TPU_HEADER if v not in cols]:
        raise SourceError(f"TPU_MONTHLY header is {sorted(cols)}, expected {TPU_HEADER}")

    obs, months = [], []
    for r in rows[1:]:
        if not r.get(cols["DATE"]):
            continue
        try:
            m = _excel_month(float(r[cols["DATE"]]))
            n7, raw = float(r[cols["N7"]]), float(r[cols["TPU_RAW"]])
            share, tpu = float(r[cols["TPU_SHARE"]]), float(r[cols["TPU"]])
        except (KeyError, ValueError) as e:
            raise SourceError(f"unreadable TPU row {r}: {e}") from e
        # The index checked against its own parts. A file where these stop
        # agreeing has changed definition, and the ReadMe will not say so.
        # Checked against the raw counts, not the stored share: some rows store
        # the share rounded to 4 decimals (2025-07: 0.0555) while TPU is built
        # from the unrounded value (784 / 14,130 x 10,000 = 554.85).
        if n7 <= 0 or abs(share - raw / n7) > 1e-4 or abs(tpu - 10000 * raw / n7) > 0.05:
            raise SourceError(f"{m}: TPU {tpu}, share {share}, raw {raw}, N7 {n7} "
                              f"do not agree — the index definition changed")
        months.append(m)
        obs.append(Observation("tpu", "coordination", "tpu", round(tpu, 2),
                               "index, 100 = 1% of articles", m))
        obs.append(Observation("tpu", "coordination", "tpu_articles", int(raw),
                               "articles", m, notes=f"of {int(n7)} in 7 papers"))
    if not months:
        raise SourceError("no monthly rows parsed")
    for a, b in zip(months, months[1:]):
        if _shift(a, 1) != b:
            raise SourceError(f"months not consecutive: {a} then {b}")
    now = datetime.now(timezone.utc).strftime("%Y-%m")
    if months[-1] < _shift(now, -TPU_MAX_LAG_MONTHS):
        raise SourceError(f"latest month is {months[-1]} — the index has stopped updating")
    return obs


# ---- WTO Timeseries API: trade values and MFN tariffs --------------------
#
# Free subscription key (WTO_API_KEY), sent as a header — the API also takes it
# on the query string, which would archive it into git via the meta sidecar.
# Without a key every endpoint answers 401.
#
# Two handlers, one URL each, sharing a fetcher:
#   wto_imports  monthly total merchandise imports, every reporting economy,
#                from 2015 — the only monthly measure the API has for trade
#   wto_tariffs  annual trade-weighted MFN applied tariff, every reporter
#
# Checked against the API on 2026-10-05:
#   * fmt=csv answers a ZIP holding one CSV (application/zip) — ~120 KB
#     against ~7 MB for the same rows as JSON.
#   * The body is Latin-1, not UTF-8 ("Türkiye" is byte 0xFC). Names are
#     decoded as Latin-1 and never used for matching; codes are.
#   * `max` silently truncates. Each run asks /data_count for the same query
#     and refuses a file holding fewer rows than that.
#   * There is no World aggregate in the monthly table; the total here is the
#     sum over whichever economies have reported, and the reporter count travels
#     beside it. The EU (918) reports alongside its own members, so it is left
#     out of the total and its extra-EU imports are carried separately.
#   * MFN APPLIED RATES ARE THE SCHEDULE, NOT WHAT IS CHARGED. US trade-weighted
#     MFN reads 2.2-2.4% every year 2015-2025: tariffs imposed outside MFN
#     (2018 Section 301, 2025) never appear in it. That is the finding, not a
#     defect to correct — see docs/series.md.
WTO_API = "https://api.wto.org/timeseries/v1/"
WTO_COLUMNS = {"IndicatorCode", "ReportingEconomyCode", "PartnerEconomyCode",
               "ProductOrSectorCode", "PeriodCode", "UnitCode", "Year", "Value"}
WTO_FIRST_YEAR = 2015
WTO_IMPORTS_MAX_LAG_MONTHS = 6     # newest month most economies have reported
WTO_TARIFFS_MAX_LAG_YEARS = 2
WTO_EU = "918"
WTO_FOCUS = {"840": "us", "156": "china"}


def _wto_fetch(source_id: str, url: str) -> Fetched:
    """One indicator, every reporter, WTO_FIRST_YEAR to now, as zipped CSV —
    and the row count it should hold, from /data_count, checked before return."""
    indicator = {"wto_imports": "ITS_MTV_MM", "wto_tariffs": "TP_A_0030"}[source_id]
    key = {"Ocp-Apim-Subscription-Key": secret("WTO_API_KEY")}
    q = {"i": indicator, "r": "all", "lang": "1",
         "ps": f"{WTO_FIRST_YEAR}-{datetime.now(timezone.utc).year}"}
    count = fetch(source_id, f"{WTO_API}data_count?{urllib.parse.urlencode(q)}", headers=key)
    try:
        expected = int(count.text.strip())
    except ValueError as e:
        raise SourceError(f"data_count is not a number: {count.text[:120]!r}") from e
    q.update(fmt="csv", head="M", max=str(max(expected * 2, 1000)))
    f = fetch(source_id, f"{WTO_API}data?{urllib.parse.urlencode(q)}", headers=key)
    rows = _wto_rows(f, indicator)
    if len(rows) != expected:
        raise SourceError(f"{len(rows)} rows against data_count {expected} — "
                          f"truncated, or the query was not the one counted")
    return f


def _wto_rows(f: Fetched, indicator: str) -> list[dict]:
    assert_not_html(f, "zip")
    try:
        z = zipfile.ZipFile(io.BytesIO(f.body))
    except zipfile.BadZipFile as e:
        # An error answers JSON ({"title":..., "errors":...}) with status 200
        # on some paths; show it rather than "bad zip".
        raise SourceError(redact(f"not a zip ({len(f.body)} bytes): {f.text[:200]!r}")) from e
    members = [n for n in z.namelist() if n.lower().endswith(".csv")]
    if len(members) != 1:
        raise SourceError(f"expected one CSV in the zip, found {z.namelist()}")
    rows = _csv_rows(z.read(members[0]).decode("latin-1"), WTO_COLUMNS, f"WTO {indicator}")
    wrong = {r["IndicatorCode"] for r in rows} - {indicator}
    if wrong:
        raise SourceError(f"asked for {indicator}, got rows for {sorted(wrong)}")
    return rows


def wto_imports_by_month(rows: list[dict]) -> tuple[dict[str, dict[str, float]], dict[str, float]]:
    """Imports per month per reporting economy (EU excluded), and extra-EU imports.

    THE counting rule for this series, shared with tools/backfill.py so the
    history and each month's live run are the same measurement."""
    by_month: dict[str, dict[str, float]] = {}
    extra_eu: dict[str, float] = {}
    for r in rows:
        if r["ProductOrSectorCode"] != "TO" or r["UnitCode"] != "USM":
            raise SourceError(f"row is not total merchandise in million USD: "
                              f"{r['ProductOrSectorCode']}/{r['UnitCode']}")
        p = r["PeriodCode"]
        if not re.fullmatch(r"M(0[1-9]|1[0-2])", p):
            raise SourceError(f"unexpected period code {p!r} in a monthly table")
        m, rep, partner = f"{r['Year']}-{p[1:]}", r["ReportingEconomyCode"], r["PartnerEconomyCode"]
        try:
            v = float(r["Value"])
        except ValueError as e:
            raise SourceError(f"{rep} {m}: value {r['Value']!r} is not a number") from e
        if rep == WTO_EU:
            if partner == "EUT":
                extra_eu[m] = v
            continue  # members report themselves; adding the EU double-counts
        if partner != "000":
            raise SourceError(f"{rep} {m}: partner {partner!r}, expected World (000)")
        by_month.setdefault(m, {})[rep] = v
    return by_month, extra_eu


def wto_imports_full_months(by_month: dict[str, dict]) -> list[str]:
    """Months at least half the economies have reported — the rest are the
    ragged tail of late reporters, not a fall in trade."""
    most = max(len(v) for v in by_month.values())
    return sorted(m for m, v in by_month.items() if len(v) * 2 >= most)


@handler("wto_imports", dial="coordination", ext="zip", cadence="monthly",
         url=WTO_API + "data", fetcher=_wto_fetch, requires=("WTO_API_KEY",),
         expect=("zip of one CSV, all rows ITS_MTV_MM total merchandise in million USD, "
                 "row count equal to /data_count; newest month within 6 months"),
         note=("Dollar value of imports: prices and the business cycle as much as "
               "the regime. Context for trade_regime; see docs/series.md."))
def _wto_imports(f: Fetched) -> list[Observation]:
    by_month, extra_eu = wto_imports_by_month(_wto_rows(f, "ITS_MTV_MM"))
    if not by_month:
        raise SourceError("no monthly rows parsed")
    most = max(len(v) for v in by_month.values())
    full = wto_imports_full_months(by_month)
    now = datetime.now(timezone.utc).strftime("%Y-%m")
    if full[-1] < _shift(now, -WTO_IMPORTS_MAX_LAG_MONTHS):
        raise SourceError(f"newest month most economies report is {full[-1]} — "
                          f"the table has stopped updating")
    for a, b in zip(full, full[1:]):
        if _shift(a, 1) != b:
            raise SourceError(f"months not consecutive: {a} then {b}")

    obs = []
    for m in sorted(by_month):
        v = by_month[m]
        obs.append(Observation("wto_imports", "coordination", "merchandise_imports_reported",
                               round(sum(v.values()), 1), "million USD", m,
                               notes=f"sum over {len(v)} reporting economies (most in any month: {most})"))
        obs.append(Observation("wto_imports", "coordination", "reporters", len(v), "economies", m))
        for code, name in WTO_FOCUS.items():
            if code in v:
                obs.append(Observation("wto_imports", "coordination", f"imports_{name}",
                                       v[code], "million USD", m))
        if m in extra_eu:
            obs.append(Observation("wto_imports", "coordination", "imports_extra_eu",
                                   extra_eu[m], "million USD", m))
    return obs


@handler("wto_tariffs", dial="coordination", ext="zip", cadence="annual",
         url=WTO_API + "data", fetcher=_wto_fetch, requires=("WTO_API_KEY",),
         expect=("zip of one CSV, all rows TP_A_0030 annual percent, row count equal "
                 "to /data_count; newest year within 2 years"),
         note=("MFN schedule rates — blind by construction to tariffs imposed "
               "outside MFN. Context for trade_regime; see docs/series.md."))
def _wto_tariffs(f: Fetched) -> list[Observation]:
    rows = _wto_rows(f, "TP_A_0030")
    by_year: dict[str, dict[str, float]] = {}
    for r in rows:
        if r["PeriodCode"] != "A" or r["UnitCode"] != "PCT":
            raise SourceError(f"row is not an annual percent: {r['PeriodCode']}/{r['UnitCode']}")
        try:
            by_year.setdefault(r["Year"], {})[r["ReportingEconomyCode"]] = float(r["Value"])
        except ValueError as e:
            raise SourceError(f"{r['ReportingEconomyCode']} {r['Year']}: "
                              f"value {r['Value']!r} is not a number") from e
    if not by_year:
        raise SourceError("no annual rows parsed")
    newest = max(by_year)
    if int(newest) < datetime.now(timezone.utc).year - WTO_TARIFFS_MAX_LAG_YEARS:
        raise SourceError(f"newest year is {newest} — the table has stopped updating")
    for y, v in by_year.items():
        bad = {c: x for c, x in v.items() if not 0 <= x <= 100}
        if bad:
            raise SourceError(f"{y}: tariff averages outside 0-100%: {bad}")

    obs = []
    for y in sorted(by_year):
        v = by_year[y]
        vals = sorted(v.values())
        mid = len(vals) // 2
        median = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
        obs.append(Observation("wto_tariffs", "coordination", "mfn_tariff_median",
                               round(median, 2), "% trade-weighted", y,
                               notes=f"median over {len(v)} reporters; the set changes year to year"))
        obs.append(Observation("wto_tariffs", "coordination", "reporters", len(v), "economies", y))
        for code, name in {**WTO_FOCUS, WTO_EU: "eu"}.items():
            if code in v:
                obs.append(Observation("wto_tariffs", "coordination", f"mfn_tariff_{name}",
                                       v[code], "% trade-weighted", y))
    return obs


# ---- Indeed Hiring Lab: postings in AI-exposed sectors -------------------
#
# The nearest published thing to entry_level_postings_exposed, and not it:
# Indeed publishes postings by sector at every level, with no entry-level split.
# Each sector's index is seasonally adjusted, 100 = 1 February 2020.
#
# Which sectors count as exposed is fixed in data/reference/
# indeed_sector_exposure.yml from an outside measure (Eloundou et al. 2023)
# and was set before any postings figure was computed; the groups are derived
# here, never stored, so moving a sector means changing a code in plain sight.
# The gap is exposed / least-exposed (geometric means, sectors equal-weighted
# because Indeed publishes no sector sizes), x 100: below 100, the exposed
# sectors have done worse since February 2020 than the least exposed.
#
# It fails the anchor test: see docs/series.md. Context, not a sub-index.
INDEED_URL = ("https://raw.githubusercontent.com/hiring-lab/job_postings_tracker/"
              "master/US/job_postings_by_sector_US.csv")
INDEED_HEADER = ["date", "jobcountry", "indeed_job_postings_index", "variable",
                 "display_name"]
INDEED_EXPOSURE = ROOT / "data" / "reference" / "indeed_sector_exposure.yml"
INDEED_MAX_LAG_DAYS = 21   # refreshed weekly; three missed weeks means it stopped


def indeed_exposure_groups() -> tuple[dict[str, tuple[list[str], list[str]]], set[str]]:
    """({column: (exposed, least_exposed)}, every mapped sector), for the primary
    and robustness columns, recomputed from the committed table and exposure
    file every time."""
    import yaml  # ingest otherwise runs on the standard library alone
    spec = yaml.safe_load(INDEED_EXPOSURE.read_text())
    path = ROOT / spec["exposure_file"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != spec["exposure_sha256"]:
        raise SourceError(f"{path.name} does not match its recorded sha256")
    occ = {r["O*NET-SOC Code"]: r for r in csv.DictReader(io.StringIO(path.read_text()))}
    out = {}
    for col in (spec["primary_column"], spec["robustness_column"]):
        score = {}
        for sector, s in spec["sectors"].items():
            missing = [c for c in s["onet"] if c not in occ]
            if missing:
                raise SourceError(f"{sector}: O*NET codes {missing} not in {path.name}")
            score[sector] = sum(float(occ[c][col]) for c in s["onet"]) / len(s["onet"])
        order = sorted(score, key=lambda k: (-score[k], k))
        n = len(order) // 3
        out[col] = (order[:n], order[-n:])
    return out, set(spec["sectors"])


def _geomean(xs: list[float]) -> float:
    return math.exp(sum(math.log(x) for x in xs) / len(xs))


@handler("indeed_postings", dial="ai_shock", ext="csv.gz", cadence="weekly",
         url=INDEED_URL,
         expect=("csv headed date,jobcountry,indeed_job_postings_index,variable,"
                 "display_name; every sector = 100 on 2020-02-01; the sector set "
                 "equals the exposure table's; latest date within 21 days"),
         note=("All-level postings in AI-exposed against least-exposed sectors, "
               "US. Not entry-level. Context for labour_displacement, not a "
               "sub-index; see docs/series.md."))
def _indeed_postings(f: Fetched) -> list[Observation]:
    assert_not_html(f, "csv")
    rows = csv.DictReader(io.StringIO(f.text))
    if rows.fieldnames != INDEED_HEADER:
        raise SourceError(f"header is {rows.fieldnames}, expected {INDEED_HEADER}")
    daily: dict[str, dict[str, list[float]]] = {}
    days: dict[str, set[str]] = {}
    base: dict[str, float] = {}
    for r in rows:
        if r["jobcountry"] != "US":
            raise SourceError(f"non-US row in the US file: {r}")
        if r["variable"] != "total postings":
            continue
        try:
            v = float(r["indeed_job_postings_index"])
        except ValueError as e:
            raise SourceError(f"unreadable index in {r}") from e
        if r["date"] == "2020-02-01":
            base[r["display_name"]] = v
        m = r["date"][:7]
        daily.setdefault(m, {}).setdefault(r["display_name"], []).append(v)
        days.setdefault(m, set()).add(r["date"])
    if not daily:
        raise SourceError("no total-postings rows")

    groups, mapped = indeed_exposure_groups()
    if set(base) != mapped:
        # Indeed has renamed sectors before (its own examples file predates the
        # current names). A rename must stop the run, not quietly shrink a group.
        raise SourceError(f"sectors differ from the exposure table: "
                          f"new {sorted(set(base) - mapped)}, gone {sorted(mapped - set(base))}")
    off = {k: v for k, v in base.items() if abs(v - 100) > 1e-6}
    if off:
        raise SourceError(f"baseline is not 100 on 2020-02-01 for {off} — "
                          f"the index has been rebased")
    latest = max(max(d) for d in days.values())
    lag = (datetime.now(timezone.utc).date() - date.fromisoformat(latest)).days
    if lag > INDEED_MAX_LAG_DAYS:
        raise SourceError(f"latest date is {latest}, {lag} days old — the file has stopped updating")

    obs = []
    tag = {"human_rating_beta": "", "dv_rating_beta": "_gpt4"}
    for m in sorted(daily):
        mean = {s: sum(v) / len(v) for s, v in daily[m].items()}
        y, mo = int(m[:4]), int(m[5:])
        in_month = ((date(y + mo // 12, mo % 12 + 1, 1) - date(y, mo, 1)).days)
        partial = len(days[m]) < in_month
        note = f"{len(days[m])} of {in_month} days" if partial else ""
        for col, (hi, lo) in groups.items():
            e, l = _geomean([mean[s] for s in hi]), _geomean([mean[s] for s in lo])
            t = tag[col]
            obs += [Observation("indeed_postings", "ai_shock", f"exposed{t}", round(e, 2),
                                "index, 100 = 2020-02-01", m, notes=note),
                    Observation("indeed_postings", "ai_shock", f"least_exposed{t}", round(l, 2),
                                "index, 100 = 2020-02-01", m, notes=note),
                    Observation("indeed_postings", "ai_shock", f"gap{t}", round(100 * e / l, 2),
                                "exposed / least exposed x 100", m, notes=note)]
        obs.append(Observation("indeed_postings", "ai_shock", "software_development",
                               round(mean["Software Development"], 2),
                               "index, 100 = 2020-02-01", m, notes=note))
    return obs


# ---- BLS: labour displacement -------------------------------------------
#
# UNVERIFIED SERIES IDS. These were not confirmable without a key: the keyless
# v2 quota is exhausted, and data.bls.gov/timeseries/<id> returns HTTP 200 with
# the same page shell for a deliberately bogus id (checked: TOTALLYBOGUS999),
# so the HTML route proves nothing. The handler therefore refuses any series
# that comes back without observations rather than reporting a short series as
# success — the first authenticated run is what validates this table.
BLS_ENDPOINT = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
BLS_SERIES = {
    # exposed sectors, and the economy-wide baseline they are read against:
    # the sub-index scores the GAP, and a gap needs a denominator.
    "CES0000000001": ("total_nonfarm_employment", "thousands of jobs"),
    "CES5000000001": ("information_employment", "thousands of jobs"),
    "CES6000000001": ("prof_business_employment", "thousands of jobs"),
    "JTS000000000000000JOR": ("job_openings_rate", "percent"),
    "JTS000000000000000QUR": ("quits_rate", "percent"),
}


def _bls_fetch(source_id: str, url: str) -> Fetched:
    """POST, with the key in the body. BLS v2 takes no key on the query string,
    which is just as well — the URL is archived and committed."""
    payload = {
        "seriesid": sorted(BLS_SERIES),
        "startyear": str(datetime.now(timezone.utc).year - 10),
        "endyear": str(datetime.now(timezone.utc).year),
        "registrationkey": secret("BLS_API_KEY"),
    }
    return fetch(source_id, url,
                 headers={"Content-Type": "application/json"},
                 data=json.dumps(payload).encode())


@handler("bls_labour", dial="ai_shock", ext="json", cadence="monthly",
         url=BLS_ENDPOINT, requires=("BLS_API_KEY",), fetcher=_bls_fetch,
         expect="JSON with status REQUEST_SUCCEEDED and every requested series populated",
         note="The canonical body-validation case: quota exhaustion returns HTTP 200.")
def _bls(f: Fetched) -> list[Observation]:
    assert_not_html(f, "JSON")
    d = json.loads(f.text)

    # THE assertion this repo exists to remember. An exhausted quota answers
    # HTTP 200 with REQUEST_NOT_PROCESSED and an empty Results object; reading
    # the status code alone records the quota error as data.
    if d.get("status") != "REQUEST_SUCCEEDED":
        msg = "; ".join(d.get("message") or []) or "no message"
        raise SourceError(redact(f"BLS status {d.get('status')!r}: {msg}"))

    series = (d.get("Results") or {}).get("series")
    if not isinstance(series, list) or not series:
        raise SourceError("REQUEST_SUCCEEDED but no series in Results")

    obs, empty = [], []
    for entry in series:
        sid = entry.get("seriesID")
        rows = entry.get("data") or []
        if sid not in BLS_SERIES:
            raise SourceError(f"unrequested series in response: {sid!r}")
        if not rows:
            # A bad series id comes back as a named-but-empty series. Silence
            # here would ship a hole as a clean run.
            empty.append(sid)
            continue
        metric, unit = BLS_SERIES[sid]
        for r in rows:
            period = (r.get("period") or "")
            if not period.startswith("M") or period == "M13":  # M13 = annual avg
                continue
            try:
                obs.append(Observation(
                    "bls_labour", "ai_shock", metric, float(r["value"]), unit,
                    f"{r['year']}-{int(period[1:]):02d}", notes=sid))
            except (ValueError, KeyError, TypeError):
                continue

    missing = sorted(set(BLS_SERIES) - {e.get("seriesID") for e in series})
    if missing or empty:
        raise SourceError(
            f"series returned no data: {sorted(set(missing) | set(empty))} — "
            f"ids are unverified, confirm against the catalogue before trusting them")
    return obs


# ---- ACLED: conflict involving nuclear-armed states ----------------------
#
# UCDP is the primary for nuclear_power_conflicts; ACLED is its declared
# fallback. Auth is OAuth2 password grant, confirmed live 2026-09-12: the old
# email+key query-string scheme is gone (ACLED retired it on 2025-09-15).
#
# THIS HANDLER CANNOT SUCCEED ON THE CURRENT ACCOUNT, and that is not a bug in
# the code. ACLED's API is a membership-tier feature: their myACLED FAQ lists it
# under the Research, Partner and Enterprise levels and not under Open. The
# token exchange works, /oauth/userinfo accepts the token, cookie login works —
# and every read still answers 403 {"message":"Access denied"}, which is exactly
# what an Open-level account should expect. The fix is an access request to
# ACLED, not a change here. docs/sources.md carries the detail and the wording.
# The read parameters below therefore remain UNVALIDATED against a real body.
ACLED_TOKEN_URL = "https://acleddata.com/oauth/token"
ACLED_READ_URL = "https://acleddata.com/api/acled/read"
NUCLEAR_STATES = [
    "United States", "Russia", "China", "France", "United Kingdom",
    "India", "Pakistan", "Israel", "North Korea",
]


def _acled_fetch(source_id: str, url: str) -> Fetched:
    """Exchange credentials for a bearer token, then read.

    The token response is deliberately NOT archived — data/raw/ is committed.
    Only the read response is, and the token never appears in its URL.
    """
    form = urllib.parse.urlencode({
        "username": secret("ACLED_USERNAME"),
        "password": secret("ACLED_PASSWORD"),
        "grant_type": "password",
        "client_id": "acled",
        # Hardcoded, per ACLED's API authentication guide, which lists it as a
        # required token parameter. It is NOT a signal about entitlement: every
        # client sends this exact value, so an entitled account's token carries
        # the same scope as ours. An earlier session read it as evidence of a
        # missing role; that inference is withdrawn in docs/sources.md.
        "scope": "authenticated",
    }).encode()
    tok = fetch(source_id, ACLED_TOKEN_URL, data=form,
                headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        access = json.loads(tok.text)["access_token"]
    except (ValueError, KeyError) as e:
        raise SourceError("token exchange returned no access_token") from e
    _SECRETS["ACLED_ACCESS_TOKEN"] = access  # so redact() scrubs it from logs

    # Direct AND proxy involvement, per the scoping decision: a nuclear state
    # named as a primary actor, or as an associated (supporting) actor. The
    # proxy half inherits ACLED's own actor coding — that judgement is theirs,
    # not the rubric's, and docs/sources.md says so out loud.
    since = f"{datetime.now(timezone.utc).year - 1}-01-01"
    query = urllib.parse.urlencode({
        "actor1": "|".join(NUCLEAR_STATES),
        "actor1_where": "like",
        "assoc_actor_1": "|".join(NUCLEAR_STATES),
        "assoc_actor_1_where": "like",
        "event_date": since,
        "event_date_where": ">=",
        "limit": "0",
    })
    return fetch(source_id, f"{ACLED_READ_URL}?{query}",
                 headers={"Authorization": f"Bearer {access}"})


@handler("acled_conflict", dial="nuclear", ext="json", cadence="weekly",
         url=ACLED_READ_URL, fetcher=_acled_fetch,
         requires=("ACLED_USERNAME", "ACLED_PASSWORD"),
         expect="JSON with success true and a data list of coded events",
         note="Fallback for UCDP. Direct + proxy actor involvement.")
def _acled(f: Fetched) -> list[Observation]:
    assert_not_html(f, "JSON")
    d = json.loads(f.text)
    if d.get("success") is not True:
        raise SourceError(redact(f"ACLED success={d.get('success')!r}: {d.get('error')}"))
    events = d.get("data")
    if not isinstance(events, list) or not events:
        raise SourceError("no 'data' list of events — query or auth shape changed")
    if "event_date" not in events[0]:
        raise SourceError(f"events carry no event_date: {sorted(events[0])[:8]}")

    by_month: dict[str, int] = {}
    for e in events:
        month = (e.get("event_date") or "")[:7]
        if len(month) == 7:
            by_month[month] = by_month.get(month, 0) + 1
    if not by_month:
        raise SourceError("no parseable event_date values")
    return [Observation("acled_conflict", "nuclear", "nuclear_power_conflict_events",
                        n, "events", m,
                        notes="direct + associated actor involvement; ACLED actor coding")
            for m, n in sorted(by_month.items())]


# ---- UCDP: conflict involving nuclear-armed states -----------------------
#
# UCDP is the PRIMARY for nuclear_power_conflicts; ACLED is its fallback, and
# ACLED is paywalled behind a membership tier this project does not hold. So
# this is the route that actually unfreezes the dial.
#
# Two handlers, because one handler is one URL is one archived blob:
#   ucdp_ged   monthly candidate release — the live signal, event counts and
#              battle deaths, which is what a weekly-cadence dial needs
#   ucdp_prio  annual UCDP/PRIO conflict list — the structural fact, whether a
#              nuclear-armed state is party to an active state-based conflict
#              at all. An intensity series with no structure cannot tell a war
#              starting from a war continuing.
#
# FILE DOWNLOADS, NOT THE API. Both used to go through ucdpapi.pcr.uu.se, which
# needs a free token that is not self-service (3-5 working days by email), and
# so neither handler had ever run. Found 2026-09-23: UCDP publishes the same
# releases as plain files at UCDP_DOWNLOADS with no token at all. The API route
# is recorded in sources.yml; nothing here needs it.
#
# NEVER GUESS A FILENAME. The candidate file's name increments every month
# (GEDEvent_v26_0_7.csv -> _0_8.csv) and a guessed Census filename once came
# back as a 200 HTML error page. Both handlers read the downloads page and take
# the newest matching link, and the archived meta records which file that was.
UCDP_DOWNLOADS = "https://ucdp.uu.se/downloads/"
# v{YY}_0_{month}.csv. Deliberately does NOT match GEDEvent_v26_01_26_06.csv, a
# January-June roll-up published alongside the monthly files, nor the .xlsx twins.
UCDP_GED_LINK = re.compile(r'href="(https://ucdp\.uu\.se/downloads/candidateged/'
                           r'GEDEvent_v(\d{2})_0_(\d{1,2})\.csv)"')
UCDP_PRIO_LINK = re.compile(r'href="(https://ucdp\.uu\.se/downloads/ucdpprio/'
                            r'ucdp-prio-acd-(\d+)-csv\.zip)"')
UCDP_GED_COLUMNS = {"date_start", "date_end", "side_a", "side_b", "country",
                    "type_of_violence", "best"}
UCDP_PRIO_COLUMNS = {"year", "side_a", "side_b", "location"}


def _ucdp_latest(source_id: str, pattern: re.Pattern) -> tuple[str, tuple[int, ...]]:
    """The newest file on the downloads page matching `pattern`, and its version."""
    page = fetch(source_id, UCDP_DOWNLOADS)
    found = {(m.group(1), tuple(int(g) for g in m.groups()[1:]))
             for m in pattern.finditer(page.text)}
    if not found:
        raise SourceError(
            f"no link matching {pattern.pattern!r} on {UCDP_DOWNLOADS} — the "
            f"page layout or the file naming changed; find the file, don't guess it")
    return max(found, key=lambda x: x[1])


def _ucdp_ged_fetch(source_id: str, url: str) -> Fetched:
    link, _ = _ucdp_latest(source_id, UCDP_GED_LINK)
    return fetch(source_id, link)


def _ucdp_prio_fetch(source_id: str, url: str) -> Fetched:
    link, _ = _ucdp_latest(source_id, UCDP_PRIO_LINK)
    return fetch(source_id, link)


def _nuclear_party(*fields: object) -> bool:
    """Does any named party match a nuclear-armed state?

    Matching is done in code rather than trusted to anyone else's filter, so
    the scope decision is reviewable and a hostile analyst can see exactly what
    was counted.
    """
    hay = " | ".join(str(x) for x in fields if x).lower()
    return any(state.lower() in hay for state in NUCLEAR_STATES)


def _csv_rows(text: str, required: set[str], what: str) -> list[dict]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise SourceError(f"{what}: no rows")
    missing = required - set(rows[0])
    if missing:
        raise SourceError(f"{what}: missing columns {sorted(missing)} — format changed")
    return rows


def _ucdp_gov_party(*sides: object) -> bool:
    """Is a nuclear-armed state's GOVERNMENT one of the sides?

    Stricter than _nuclear_party: UCDP names states as "Government of X", and a
    side can list several ("Government of Mali, Government of Russia (Soviet
    Union)"). Matching the government, not any mention of the country, keeps
    out fighting that merely happens on a nuclear state's territory.
    """
    hay = " | ".join(str(x) for x in sides if x).lower()
    return any(f"government of {state.lower()}" in hay for state in NUCLEAR_STATES)


def _ucdp_month_shares(e: dict) -> dict[str, float]:
    """How one event's weight splits across the months its dates span.

    UCDP dates are estimates: date_prec says how precise, and date_start and
    date_end bound the window the event fell in. Most windows are one day. Some
    are a week, a month or a year ("2026-01-01 .. 2026-08-21" for an event known
    only to have happened this year). Filing those under date_start's month
    piles them into the first month of their window — the codebook's artificial
    spikes. So each event is spread over its window in proportion to days.
    """
    try:
        start = date.fromisoformat(str(e.get("date_start") or "")[:10])
        end = date.fromisoformat(str(e.get("date_end") or "")[:10] or start.isoformat())
    except ValueError:
        return {}
    if end < start:
        end = start
    total = (end - start).days + 1
    shares: dict[str, float] = {}
    d = start
    while d <= end:
        nxt = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
        stop = min(end, nxt - timedelta(days=1))
        shares[d.strftime("%Y-%m")] = ((stop - d).days + 1) / total
        d = nxt
    return shares


def ucdp_ged_by_month(events) -> dict[str, dict]:
    """Events and deaths per month in fighting or attacks on civilians by a
    nuclear-armed government.

    THE counting rule for this sub-index, shared with tools/backfill.py so the
    backfilled history and each month's live run are the same measurement.

    - Scope: a nuclear-armed government on side_a or side_b, in either
      type_of_violence 1 (state-based conflict: a nuclear state fighting
      another state, or insurgents at home (Pakistan v TTP) or abroad (Russia
      in Mali)) or 3 (one-sided violence: that government attacking
      civilians, where side_b is "Civilians"). Type 2, non-state conflict,
      never has a government on a side, so it is out. Until 2026-10 this
      counted all three types and matched on `country` too, which pulled in
      violence merely located in a nuclear state.
    - Deaths: UCDP's `best` estimate (deaths_a + deaths_b + deaths_civilians +
      deaths_unknown). Until 2026-10 deaths_unknown was left out, without a
      recorded reason; the codebook names `best` as the most reliable figure.
    - Dates: each event is spread over the months its date window covers
      (_ucdp_month_shares), so events and deaths can be fractional.
    """
    by_month: dict[str, dict] = {}
    for e in events:
        if str(e.get("type_of_violence")) not in ("1", "3"):
            continue
        if not _ucdp_gov_party(e.get("side_a"), e.get("side_b")):
            continue
        try:
            best = float(e.get("best") or 0)
        except (TypeError, ValueError):
            best = 0.0
        for mo, share in _ucdp_month_shares(e).items():
            acc = by_month.setdefault(mo, {"events": 0.0, "deaths": 0.0})
            acc["events"] += share
            acc["deaths"] += best * share
    return {mo: {"events": round(acc["events"], 1), "deaths": round(acc["deaths"], 1)}
            for mo, acc in by_month.items()}


@handler("ucdp_ged", dial="nuclear", ext="csv", cadence="monthly",
         url=UCDP_DOWNLOADS, fetcher=_ucdp_ged_fetch,
         expect="CSV of georeferenced events, most dated in the release's own month",
         note="Primary for nuclear_power_conflicts. Monthly candidate release, file download.")
def _ucdp_ged(f: Fetched) -> list[Observation]:
    assert_not_html(f, "CSV")
    m = re.search(r"GEDEvent_v(\d{2})_0_(\d{1,2})\.csv$", f.url)
    if not m:
        raise SourceError(f"cannot read a release month from {f.url!r}")
    release = f"20{m.group(1)}-{int(m.group(2)):02d}"
    events = _csv_rows(f.text, UCDP_GED_COLUMNS, "UCDP GED candidate")

    # The wrong-file guard. A candidate release is one month of events plus a
    # handful of late revisions to earlier ones (2026-08's file: 1,774 of 1,806
    # rows in August). If most rows are NOT in the month the filename names,
    # this is some other file — a roll-up, or a renamed series — and its counts
    # would look entirely plausible while meaning something else.
    in_month = sum(1 for e in events if e["date_start"][:7] == release)
    if in_month * 2 < len(events):
        raise SourceError(
            f"only {in_month} of {len(events)} events fall in {release}, the month "
            f"the filename names — this is not a monthly candidate release")

    by_month = ucdp_ged_by_month(events)
    if release not in by_month:
        raise SourceError(
            f"no {release} events involve a nuclear-armed government — implausible "
            f"for any month since 2014; the party-matching is wrong")

    # Revisions to earlier months are reported too, but labelled: they are a
    # partial correction to a month already archived, not that month's total.
    obs = []
    for mo, acc in sorted(by_month.items()):
        note = "" if mo == release else f"; late revision carried in the {release} release, partial"
        obs.append(Observation("ucdp_ged", "nuclear", "nuclear_power_conflict_events",
                               acc["events"], "events", mo,
                               notes="nuclear-armed government fighting or attacking civilians; "
                                     "spread over each event's date window" + note))
        obs.append(Observation("ucdp_ged", "nuclear", "nuclear_power_battle_deaths",
                               acc["deaths"], "deaths", mo,
                               notes="UCDP best estimate, spread over each event's date window" + note))
    return obs


@handler("ucdp_prio", dial="nuclear", ext="zip", cadence="annual",
         url=UCDP_DOWNLOADS, fetcher=_ucdp_prio_fetch,
         expect="zip holding one CSV of conflict-years carrying year and side_a",
         note="Structural half: is a nuclear-armed state party to an active conflict.")
def _ucdp_prio(f: Fetched) -> list[Observation]:
    assert_not_html(f, "zip")
    try:
        z = zipfile.ZipFile(io.BytesIO(f.body))
    except zipfile.BadZipFile as e:
        raise SourceError(f"not a zip ({len(f.body)} bytes, {f.content_type!r})") from e
    members = [n for n in z.namelist() if n.lower().endswith(".csv")]
    if len(members) != 1:
        raise SourceError(f"expected one CSV in the zip, found {members}")
    rows = _csv_rows(z.read(members[0]).decode("utf-8", "replace"),
                     UCDP_PRIO_COLUMNS, "UCDP/PRIO")

    by_year: dict[str, int] = {}
    for r in rows:
        if not _nuclear_party(r.get("side_a"), r.get("side_b"), r.get("location")):
            continue
        y = str(r.get("year") or "")
        if y.isdigit():
            by_year[y] = by_year.get(y, 0) + 1
    if not by_year:
        raise SourceError(
            "no conflict-years involve a nuclear-armed state — implausible "
            "across the full UCDP/PRIO series; party-matching is wrong")
    return [Observation("ucdp_prio", "nuclear", "nuclear_power_active_conflicts",
                        n, "conflict-years", y,
                        notes="state-based conflicts with a nuclear-armed party")
            for y, n in sorted(by_year.items())]


# --------------------------------------------------------------------------
# runner
# --------------------------------------------------------------------------

def run(only: str | None, month: str, do_archive: bool) -> dict:
    results = {"month": month, "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "ok": {}, "failed": {}, "skipped": {}}
    for sid, spec in HANDLERS.items():
        if only and sid != only:
            continue
        try:
            absent = [k for k in spec["requires"] if not secret(k)]
            if absent:
                raise MissingCredential(f"not configured: {', '.join(absent)}")
            f = (spec["fetcher"] or fetch)(sid, spec["url"])
            if do_archive:
                archive(f, month, spec["ext"])
            obs = spec["fn"](f)
            results["ok"][sid] = {
                "dial": spec["dial"], "observations": len(obs),
                "sha256": f.sha256, "bytes": len(f.body),
                "latest": asdict(obs[-1]) if obs else None,
            }
            print(f"  ok    {sid:<18} {len(obs):>6} obs  {len(f.body):>9,} B  {f.sha256[:12]}")
        except MissingCredential as e:
            # Not a failure. A source nobody gave a key to has not broken, and
            # recording it as broken would make a configuration gap look like a
            # data gap for as long as nobody reads the log carefully.
            results["skipped"][sid] = {"dial": spec["dial"], "reason": str(e)}
            print(f"  skip  {sid:<18} {e}")
        except SourceError as e:
            # A failure is recorded, never fatal: a visible hole beats a stale value.
            results["failed"][sid] = {"dial": spec["dial"], "error": redact(str(e))}
            print(f"  FAIL  {sid:<18} {redact(str(e))}")
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only")
    ap.add_argument("--month", default=datetime.now(timezone.utc).strftime("%Y-%m"))
    ap.add_argument("--no-archive", action="store_true")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    load_secrets()
    print(f"ingest {args.month}  ({len(HANDLERS)} handlers registered)")
    res = run(args.only, args.month, not args.no_archive)
    print(f"\n{len(res['ok'])} ok, {len(res['failed'])} failed, "
          f"{len(res['skipped'])} skipped (no key)")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(res, indent=2) + "\n")
        print(f"wrote {args.json}")
    if res["failed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
