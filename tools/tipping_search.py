#!/usr/bin/env python3
"""Find the papers the tipping-element literature log still has to read.

    python tools/tipping_search.py              # list candidates not yet in the log
    python tools/tipping_search.py --all        # every candidate, read or not
    python tools/tipping_search.py --json out   # also write candidates to a file

The rule is data/reference/tipping_literature_search.yml: a fixed journal
list, a date, and title terms per element. This applies it to Crossref and
compares the result with data/events/tipping_literature.yml, where every
candidate must appear once, as an entry or as excluded. The annual review is:
run this, read what it lists, add each to the log, move coverage forward.

Network: Crossref's public API, no key. Not run in CI.

Every article of every listed journal since `from` is fetched (titles and
dates only) and the rule is applied here. Crossref's own relevance query was
tried as a prefilter and returned nothing on the journals route, so it is
not used: a rule that depends on a search engine's ranking is not one anyone
can rerun. The body is checked, not the status: a page without a
`message.items` list stops the run.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RULE = ROOT / "data/reference/tipping_literature_search.yml"
LOG = ROOT / "data/events/tipping_literature.yml"
USER_AGENT = "Hello_World-tipping-search/1 (private research index)"


def term_re(terms: list[str]) -> re.Pattern:
    """Whole words, case-insensitive; a trailing * matches any ending; a
    space or hyphen inside a term matches either."""
    parts = []
    for t in terms:
        stem, star = (t[:-1], True) if t.endswith("*") else (t, False)
        body = r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", stem))
        parts.append(body + (r"\w*" if star else r"\b"))
    return re.compile(r"\b(?:" + "|".join(parts) + ")", re.I)


def clean_title(t: str) -> str:
    """Crossref titles carry JATS/MathML markup and entities."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(t))).strip()


def pub_date(item: dict) -> str | None:
    for k in ("published-online", "published-print", "published", "issued"):
        parts = ((item.get(k) or {}).get("date-parts") or [[None]])[0]
        if parts and parts[0]:
            y, m, d = (parts + [1, 1])[:3]
            return f"{y:04d}-{m:02d}-{d:02d}"
    return None


def fetch_journal(issn: str, since: str) -> list[dict]:
    items, cursor = [], "*"
    while True:
        q = urllib.parse.urlencode({
            "filter": f"from-pub-date:{since},type:journal-article",
            "select": "DOI,title,container-title,published,published-online,"
                      "published-print,issued",
            "rows": 1000, "cursor": cursor})
        url = f"https://api.crossref.org/journals/{issn}/works?{q}"
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                body = json.load(urllib.request.urlopen(req, timeout=120))
                break
            except Exception as e:  # network or JSON — retry, then stop
                if attempt == 3:
                    sys.exit(f"{issn}: {e}")
                time.sleep(2 ** (attempt + 1))
        page = (body.get("message") or {}).get("items")
        if not isinstance(page, list):
            sys.exit(f"{issn}: Crossref answered without message.items — not a works page")
        items += page
        cursor = body["message"].get("next-cursor")
        if not page or not cursor:
            return items


def candidates(rule: dict) -> list[dict]:
    signal = term_re(rule["signal_any"])
    elements = {k: term_re(v["title_any"]) for k, v in rule["elements"].items()}
    found: dict[str, dict] = {}
    for j in rule["journals"]:
        items = fetch_journal(j["issn"], rule["from"])
        n = 0
        for it in items:
            title = clean_title(" ".join(it.get("title") or []))
            if not signal.search(title):
                continue
            hit = sorted(k for k, r in elements.items() if r.search(title))
            if not hit:
                continue
            doi = it["DOI"].lower()
            found.setdefault(doi, {"doi": doi, "title": title, "journal": j["name"],
                                   "date": pub_date(it), "elements": hit})
            n += 1
        print(f"  {j['name']}: {len(items)} articles, {n} candidates",
              file=sys.stderr)
    return sorted(found.values(), key=lambda c: (c["date"] or "", c["doi"]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--all", action="store_true", help="list read candidates too")
    ap.add_argument("--json", type=Path, help="write candidates to this file")
    args = ap.parse_args()

    rule = yaml.safe_load(RULE.read_text())
    cands = candidates(rule)
    log = yaml.safe_load(LOG.read_text()) if LOG.exists() else {}
    read = {str(e.get("doi", "")).lower() for e in (log.get("events") or [])}
    read |= {str(e.get("doi", "")).lower() for e in (log.get("excluded") or [])}
    todo = [c for c in cands if c["doi"] not in read]
    stray = sorted(read - {c["doi"] for c in cands})
    if args.json:
        args.json.write_text(json.dumps(cands, indent=1))
    for c in (cands if args.all else todo):
        mark = " " if c["doi"] in read else "*"
        print(f"{mark} {c['date']}  {c['doi']}  [{','.join(c['elements'])}]  {c['title']}")
    print(f"{len(cands)} candidates under rule v{rule['version']}, {len(todo)} not yet in "
          f"{LOG.relative_to(ROOT)}", file=sys.stderr)
    if stray:
        print(f"in the log but not a candidate (rule changed, or added by hand): {stray}",
              file=sys.stderr)


if __name__ == "__main__":
    main()
