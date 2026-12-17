#!/usr/bin/env python3
"""Validate the hand-kept event logs in data/events/.

    python tools/check_events.py

A hand-kept list has no ingest handler asserting on its shape, so this is
that assertion. It covers ten files:

  * gao_ica_decisions.yml — every entry names its GAO decision, date, finding
    and product page, quotes GAO's own conclusion, and says when it was read.
  * treaty_events.yml — every event names a watchlisted instrument, a P5
    party or none, a known type, a quote, a source URL and a read date.
  * alliance_events.yml — every event has a known type, its parties, a
    quote, a source URL and a read date.
  * nuclear_events.yml — every event has a known type, nuclear-armed
    parties, a quote, a source URL and a read date; a doctrine change carries
    the issuing government's own words for its direction, and a reciprocal
    measure names what it answers.
  * pheic_events.yml — every WHO emergency decision has a known type, an
    event key, a quote, a source URL and a read date; per event, nothing ends
    before it starts or is "not declared" while in force, and every
    emergency still open has a continuation no more than six months old.
  * election_admin_events.yml — every event has a known type, a
    jurisdiction, a quote, a source URL and a read date; a refusal names the
    body and the election and says when it is known to have been certified
    (or null), quoting the page that shows it; a penalty names the refusal.
  * transfer_events.yml — every event has a known type, an office, an
    election year, a quote, a source URL and a read date; a presidential
    count records its objections and the votes on every one debated; a
    governor or Senate race is entered only as a late or missing concession,
    dated inside its election-to-swearing-in window, a late one more than
    seven days after election day.
  * tipping_literature.yml — every paper has a known element, finding and
    scope, a DOI whose doi.org address is its url, a quote from the paper and
    a read date; every excluded candidate has a known reason; no DOI is read
    twice; a no_signal that disputes an earlier paper names one on its
    element; the coverage names the search rule's current version.
  * ai_evaluation_access_events.yml — every event has a known type, a
    quote, a source URL and a read date; a duty names its jurisdiction and
    instrument, a revocation names the duty it revokes, and a published
    pre-release evaluation names its evaluator, developer and model.
  * ai_provenance_events.yml — every event has a known type, a quote, a
    source URL and a read date; a mandate names its jurisdiction and
    instrument, and an adoption event is one of the fixed watchlist's
    (organisation, role) cells.
  * ai_governance_events.yml — every event names a watchlisted
    instrument and has a known type, a quote, a source URL and a read date;
    a signature or ratification names its party, and a non-binding
    instrument carries only non-binding events.
  * ai_bio_events.yml — every event has a known type, a quote, a source
    URL and a read date; a biology evaluation names its developer or
    evaluator and a finding from the fixed set, and a screening event names
    its jurisdiction and instrument.
  * ai_cyber_events.yml — every event has a known type, a quote, a source
    URL and a read date; a cyber evaluation names its developer or
    evaluator and a finding from the fixed set; a reported operation names
    its reporter, an actor and an AI role from the fixed sets.

A typo in a finding, a type or a date is a build failure, the same as a typo
in a method file.

It also prints the counts a reading would use, by published rules: a GAO
decision "found a violation" if its finding is violation or mixed, and a
reconsideration is not a separate decision; a treaty event binds or unbinds
by its TYPE (TREATY_DIRECTION below), never by a per-entry judgement, and a
withdrawal_effective is not counted again; an alliance event strengthens,
weakens or uses a commitment by its type (ALLIANCE_EFFECT); a nuclear event
erodes or restrains by its type (NUCLEAR_DIRECTION), and the arms-control
events in the treaty log are added to that tally rather than entered twice.
For WHO emergencies it prints the decisions by year and the months with a
PHEIC in force on any day, with and without polio, which has been one
continuously since 2014-05-05. An election-administration event erodes or
upholds by its type (ELECTION_ADMIN_DIRECTION), and a transfer-of-power event
likewise (TRANSFER_DIRECTION); federal actions and electoral counts are
recorded with no direction. AI evaluation-access events are tallied by
TIER (EVAL_ACCESS_TIER) — binding access, binding reporting, voluntary,
unbinding, withdrawn, used — printed apart, because the rubric's question is
the gap between binding and voluntary. Provenance events bind, unbind, adopt
or narrow by type (PROVENANCE_DIRECTION), and the watchlist prints how many
of its cells have announced adoption. International AI governance events
bind, unbind or are non-binding by type (AI_GOV_DIRECTION), and the checker
prints the furthest stage any binding AI instrument had reached at each
calibration anchor. AI-biology events are uplift or screening by type and
finding (AI_BIO_DIRECTION); the checker prints the two halves side by side
at each anchor and never nets them. For the tipping literature it prints
findings by year and element, and the first paper reporting an
early-warning signal and a crossed threshold for each element: the two
facts the climate bands 60-79 and 80-100 ask for. Biosecurity events set a
BWC verification STAGE or a research-oversight STATUS by type
(BIOSEC_STAGE, BIOSEC_STATUS); the checker prints both at each anchor,
beside the synthesis-screening status it reads from the AI-biology log
rather than from a second copy.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
GAO_ICA = ROOT / "data/events/gao_ica_decisions.yml"
TREATIES = ROOT / "data/events/treaty_events.yml"
ALLIANCES = ROOT / "data/events/alliance_events.yml"
NUCLEAR = ROOT / "data/events/nuclear_events.yml"
PHEIC = ROOT / "data/events/pheic_events.yml"
ELECTION_ADMIN = ROOT / "data/events/election_admin_events.yml"
TRANSFER = ROOT / "data/events/transfer_events.yml"
TIPPING = ROOT / "data/events/tipping_literature.yml"
TIPPING_RULE = ROOT / "data/reference/tipping_literature_search.yml"
EVAL_ACCESS = ROOT / "data/events/ai_evaluation_access_events.yml"
PROVENANCE = ROOT / "data/events/ai_provenance_events.yml"
AI_GOV = ROOT / "data/events/ai_governance_events.yml"
AI_BIO = ROOT / "data/events/ai_bio_events.yml"
BIOSEC = ROOT / "data/events/biosecurity_events.yml"
AI_CYBER = ROOT / "data/events/ai_cyber_events.yml"

REQUIRED = ["id", "date", "agency", "subject", "finding", "conclusion", "url", "checked"]
FINDINGS = {"violation", "no_violation", "mixed"}
B_NUMBER = re.compile(r"^B-\d{6}(\.\d+)?$")


def _date(v) -> date | None:
    """YAML reads 2025-09-29 as a date and "2025-09-29" as a string; take both."""
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        return None


def check_gao_ica(doc: dict) -> tuple[list[str], list[dict]]:
    problems = []
    decisions = doc.get("decisions") or []
    cov = doc.get("coverage") or {}
    start, as_of = _date(cov.get("from")), _date(cov.get("complete_as_of"))
    if not (start and as_of):
        problems.append("coverage.from and coverage.complete_as_of must be dates")
    if not decisions:
        problems.append("no decisions")

    ids = [d.get("id") for d in decisions]
    for dup, n in Counter(ids).items():
        if n > 1:
            problems.append(f"{dup} appears {n} times")

    for d in decisions:
        who = d.get("id", "<no id>")
        missing = [k for k in REQUIRED if not d.get(k)]
        if missing:
            problems.append(f"{who}: missing {missing}")
            continue
        if not B_NUMBER.match(d["id"]):
            problems.append(f"{who}: not a GAO B-number (B-NNNNNN or B-NNNNNN.N)")
        if d["finding"] not in FINDINGS:
            problems.append(f"{who}: finding {d['finding']!r} not one of {sorted(FINDINGS)}")
        # The product URL must be GAO's own page for this decision number.
        stem = d["id"].split(".")[0].lower()
        if not d["url"].startswith(f"https://www.gao.gov/products/{stem}"):
            problems.append(f"{who}: url {d['url']} is not GAO's page for {d['id']}")
        when, read = _date(d["date"]), _date(d["checked"])
        if not when or not read:
            problems.append(f"{who}: date or checked is not an ISO date")
            continue
        if read < when:
            problems.append(f"{who}: checked {read} before the decision date {when}")
        if as_of and when > as_of:
            problems.append(f"{who}: dated after coverage.complete_as_of {as_of}")
        if start and when < start:
            problems.append(f"{who}: dated before coverage.from {start} — widen coverage first")
        rec = d.get("reconsideration_of")
        if rec and rec not in ids:
            problems.append(f"{who}: reconsideration_of {rec} is not in the list")

    dated = [_date(d.get("date")) for d in decisions]
    if all(dated) and dated != sorted(dated, reverse=True):
        problems.append("decisions must be listed newest first")
    return problems, decisions


# Direction is a property of the event type. None = recorded, not counted.
TREATY_DIRECTION = {
    "adopted": "binds", "entered_into_force": "binds", "extended": "binds",
    "signed": "binds", "joined": "binds", "withdrawal_retracted": "binds",
    "withdrawal": "unbinds", "suspended": "unbinds", "signature_withdrawn": "unbinds",
    "ratification_revoked": "unbinds", "rejected": "unbinds", "expired": "unbinds",
    "terminated": "unbinds",
    "withdrawal_effective": None,
}
TREATY_LEVEL = {"adopted", "entered_into_force", "extended", "expired", "terminated"}
P5 = {"China", "France", "Russia", "United Kingdom", "United States"}

ALLIANCE_EFFECT = {
    "accession": "strengthens", "spending_commitment": "strengthens",
    "forward_forces": "strengthens", "mutual_defence_signed": "strengthens",
    "withdrawal": "weakens", "suspension": "weakens",
    "mutual_defence_terminated": "weakens",
    "consultation_invoked": "used", "collective_defence_invoked": "used",
}
EVENT_REQUIRED = ["id", "date", "type", "quote", "url", "checked"]

# None = recorded, not counted: a reciprocal measure answers an act already
# counted (Russia's CFE exit became four events in the treaty log that way).
NUCLEAR_DIRECTION = {
    "nuclear_test": "erodes", "test_preparation_ordered": "erodes",
    "use_conditions_widened": "erodes", "arsenal_increase": "erodes",
    "weapons_stationed_abroad": "erodes", "alert_raised": "erodes",
    "verification_refused": "erodes", "channel_suspended": "erodes",
    "test_moratorium_declared": "restrains", "use_conditions_narrowed": "restrains",
    "arsenal_reduction": "restrains", "weapons_withdrawn": "restrains",
    "alert_lowered": "restrains", "verification_restored": "restrains",
    "channel_opened": "restrains", "restraint_declared": "restrains",
    "limits_pledged": "restrains",
    "verification_reciprocated": None,
}
NUCLEAR_ARMED = {"China", "France", "India", "Israel", "North Korea", "Pakistan",
                 "Russia", "United Kingdom", "United States"}
# How a treaty-log event on an arms-control instrument enters the nuclear tally.
TREATY_TO_NUCLEAR = {"unbinds": "erodes", "binds": "restrains"}


def _check_dated_log(name: str, doc: dict, required: list[str]) -> tuple[list[str], list[dict]]:
    """What every hand-kept event log shares: coverage, unique ids, required
    fields, readable dates inside coverage, read on or after the event, a web
    source, newest first."""
    problems = []
    events = doc.get("events") or []
    cov = doc.get("coverage") or {}
    start, as_of = _date(cov.get("from")), _date(cov.get("complete_as_of"))
    if not (start and as_of):
        problems.append("coverage.from and coverage.complete_as_of must be dates")
    if not events:
        problems.append("no events")
    ids = [e.get("id") for e in events]
    for dup, n in Counter(ids).items():
        if n > 1:
            problems.append(f"{dup} appears {n} times")
    for e in events:
        who = e.get("id", "<no id>")
        missing = [k for k in required if e.get(k) in (None, "", [])]
        if missing:
            problems.append(f"{who}: missing {missing}")
            continue
        if not str(e["url"]).startswith(("https://", "http://")):
            problems.append(f"{who}: url {e['url']!r} is not a web address")
        when, read = _date(e["date"]), _date(e["checked"])
        if not when or not read:
            problems.append(f"{who}: date or checked is not an ISO date")
            continue
        if read < when:
            problems.append(f"{who}: checked {read} before the event date {when}")
        if as_of and when > as_of:
            problems.append(f"{who}: dated after coverage.complete_as_of {as_of}")
        if start and when < start:
            problems.append(f"{who}: dated before coverage.from {start}")
    dated = [_date(e.get("date")) for e in events]
    if all(dated) and dated != sorted(dated, reverse=True):
        first = next(i for i in range(1, len(dated)) if dated[i] > dated[i - 1])
        problems.append(f"events must be listed newest first (first out of order: "
                        f"{events[first].get('id')})")
    return problems, events


def check_treaties(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("treaties", doc, EVENT_REQUIRED + ["instrument"])
    watch = doc.get("watchlist") or {}
    by_id = {e.get("id"): e for e in events}
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in TREATY_DIRECTION:
            problems.append(f"{who}: type {t!r} not one of {sorted(TREATY_DIRECTION)}")
            continue
        inst = watch.get(e.get("instrument"))
        if inst is None:
            problems.append(f"{who}: instrument {e.get('instrument')!r} is not on the watchlist")
            continue
        party = e.get("party")
        if t in TREATY_LEVEL:
            if party is not None:
                problems.append(f"{who}: {t} is a treaty-level event; party must be null")
        else:
            if party not in P5:
                problems.append(f"{who}: party {party!r} is not a P5 state {sorted(P5)}")
            if inst.get("party_events") is False:
                problems.append(f"{who}: {e['instrument']} carries treaty-level events only")
        if t == "withdrawal_effective":
            notice = by_id.get(e.get("effect_of"))
            if not notice or notice.get("type") != "withdrawal":
                problems.append(f"{who}: effect_of must name a withdrawal in this file")
            elif (notice.get("instrument"), notice.get("party")) != (e.get("instrument"), party):
                problems.append(f"{who}: effect_of {notice['id']} is another instrument or party")
            elif _date(notice.get("date")) and _date(e.get("date")) and \
                    _date(e["date"]) < _date(notice["date"]):
                problems.append(f"{who}: takes effect before its notice {notice['id']}")
    return problems, events


def check_alliances(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("alliances", doc, EVENT_REQUIRED + ["parties", "bloc"])
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in ALLIANCE_EFFECT:
            problems.append(f"{who}: type {t!r} not one of {sorted(ALLIANCE_EFFECT)}")
        if not isinstance(e.get("parties"), list):
            problems.append(f"{who}: parties must be a list")
    return problems, events


def check_nuclear(doc: dict, treaty_ids: set[str]) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("nuclear", doc, EVENT_REQUIRED + ["parties"])
    own = {e.get("id") for e in events}
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in NUCLEAR_DIRECTION:
            problems.append(f"{who}: type {t!r} not one of {sorted(NUCLEAR_DIRECTION)}")
            continue
        parties = e.get("parties")
        if not isinstance(parties, list):
            problems.append(f"{who}: parties must be a list")
        else:
            stray = [p for p in parties if p not in NUCLEAR_ARMED]
            if stray:
                problems.append(f"{who}: {stray} not nuclear-armed {sorted(NUCLEAR_ARMED)}")
            if t in ("channel_suspended", "channel_opened", "restraint_declared") \
                    and len(parties) < 2:
                problems.append(f"{who}: {t} is between two or more nuclear-armed states")
        if t.startswith("use_conditions_") and not (e.get("basis_quote") and e.get("basis_url")):
            problems.append(f"{who}: {t} needs basis_quote and basis_url — the issuing "
                            "government's own words for the direction")
        if t == "weapons_stationed_abroad" and not e.get("host"):
            problems.append(f"{who}: weapons_stationed_abroad must name the host")
        if t == "verification_reciprocated":
            ans = e.get("response_to")
            if ans not in own and ans not in treaty_ids:
                problems.append(f"{who}: response_to {ans!r} is not an event here or in "
                                f"{TREATIES.relative_to(ROOT)}")
        elif e.get("response_to"):
            problems.append(f"{who}: only verification_reciprocated is a response; "
                            "a counted event cannot also answer another")
        prec = e.get("date_precision")
        if prec not in (None, "month"):
            problems.append(f"{who}: date_precision {prec!r} must be 'month' or absent")
        if prec == "month" and _date(e.get("date")) and _date(e["date"]).day != 1:
            problems.append(f"{who}: a month-precision date is the first of the month")
    return problems, events


PHEIC_TYPES = {"declared", "ended", "not_declared"}
# An open emergency with no continuation read inside this window is not known
# to be in force. Temporary recommendations lapse after three months unless
# renewed, so a live PHEIC is re-decided at least that often.
PHEIC_STALE_DAYS = 183


def check_pheic(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("pheic", doc, EVENT_REQUIRED + ["event", "pathogen"])
    as_of = _date((doc.get("coverage") or {}).get("complete_as_of"))
    by_event: dict[str, list[dict]] = {}
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in PHEIC_TYPES:
            problems.append(f"{who}: type {t!r} not one of {sorted(PHEIC_TYPES)}")
            continue
        if not str(e.get("url", "")).startswith("https://www.who.int/"):
            problems.append(f"{who}: url is not WHO's own page")
        if e.get("pandemic_emergency") not in (None, True, False):
            problems.append(f"{who}: pandemic_emergency must be true, false or absent")
        by_event.setdefault(e.get("event"), []).append(e)
    open_events = set()
    for key, evs in by_event.items():
        evs = sorted(evs, key=lambda e: (_date(e["date"]) or date.min))
        state = "closed"
        for e in evs:
            t = e["type"]
            if t == "declared":
                if state != "closed" or any(x["type"] == "ended" for x in evs
                                            if _date(x["date"]) < _date(e["date"])):
                    problems.append(f"{e['id']}: {key} declared twice — a new emergency "
                                    "from the same pathogen needs its own event key")
                state = "open"
            elif t == "ended":
                if state != "open":
                    problems.append(f"{e['id']}: {key} ended without being declared")
                state = "ended"
            elif t == "not_declared" and state != "closed":
                problems.append(f"{e['id']}: {key} is not_declared after it was declared")
        if state == "open":
            open_events.add(key)
    confirmed = {}
    for c in doc.get("in_force") or []:
        key = c.get("event")
        missing = [k for k in ("event", "last_confirmed", "quote", "url", "checked")
                   if c.get(k) in (None, "")]
        if missing:
            problems.append(f"in_force {key}: missing {missing}")
            continue
        if key not in open_events:
            problems.append(f"in_force {key}: not a declared, unended event in this file")
        when = _date(c["last_confirmed"])
        if not when or not _date(c["checked"]):
            problems.append(f"in_force {key}: last_confirmed or checked is not an ISO date")
            continue
        if _date(c["checked"]) < when:
            problems.append(f"in_force {key}: checked {c['checked']} before last_confirmed {when}")
        confirmed[key] = when
        if as_of and (as_of - when).days > PHEIC_STALE_DAYS:
            problems.append(f"in_force {key}: last confirmed {when}, more than "
                            f"{PHEIC_STALE_DAYS} days before complete_as_of {as_of} — "
                            "read the latest continuation or record the end")
    for key in sorted(open_events - set(confirmed)):
        problems.append(f"{key}: declared and never ended, but has no in_force entry")
    return problems, events


# None = recorded, not counted. A court removing an official after a hearing
# is the check working; federal action is outside the rubric's hard list until
# a method decision admits it (data/events/election_admin_events.yml header).
ELECTION_ADMIN_DIRECTION = {
    "certification_refused": "erodes", "official_removed": "erodes",
    "refusal_penalised": "upholds",
    "official_removed_by_court": None, "certification_withheld_for_fraud": None,
    "federal_directive": None, "federal_enforcement": None,
}


def check_election_admin(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("election_admin", doc,
                                        EVENT_REQUIRED + ["jurisdiction"])
    by_id = {e.get("id"): e for e in events}
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in ELECTION_ADMIN_DIRECTION:
            problems.append(f"{who}: type {t!r} not one of {sorted(ELECTION_ADMIN_DIRECTION)}")
            continue
        if t in ("certification_refused", "official_removed",
                 "certification_withheld_for_fraud") and not e.get("body"):
            problems.append(f"{who}: {t} must name the body that acted")
        if t == "certification_refused":
            if not e.get("election"):
                problems.append(f"{who}: a refusal must name the election")
            if "certified_by" not in e:
                problems.append(f"{who}: a refusal must say certified_by (a date, or null "
                                "when no primary page shows it)")
            elif e["certified_by"] is not None:
                when, by = _date(e.get("date")), _date(e["certified_by"])
                if not by:
                    problems.append(f"{who}: certified_by is not an ISO date")
                elif when and by < when:
                    problems.append(f"{who}: certified_by {by} before the refusal {when}")
                if not (e.get("certified_by_url") and e.get("certified_by_quote")):
                    problems.append(f"{who}: certified_by needs certified_by_url and "
                                    "certified_by_quote")
        if t == "refusal_penalised":
            ref = by_id.get(e.get("refers_to"))
            if not ref or ref.get("type") != "certification_refused":
                problems.append(f"{who}: refers_to must name a certification_refused here")
    return problems, events


TRANSFER_DIRECTION = {
    "concession": "upholds", "transfer": "upholds",
    "no_concession": "erodes", "count_obstructed": "erodes",
    "alternate_electors": "erodes",
    "late_concession": None, "electoral_count": None, "transition_acknowledged": None,
}
# Governor and Senate races are entered by exception only (the file's header):
# the loser had not conceded this many days after election day.
STATEWIDE_GRACE_DAYS = 7
STATEWIDE_TYPES = {"late_concession", "no_concession"}
OFFICES = {"president", "governor", "senate"}


def _check_president(who: str, t: str, e: dict) -> list[str]:
    problems = []
    y = e["election"]
    if y % 4:
        return [f"{who}: {y} is not a presidential election year"]
    if t == "late_concession":
        problems.append(f"{who}: late_concession is for governor and Senate races; a "
                        "president's concession is a concession whatever its date")
    when = _date(e.get("date"))
    if when and not (date(y, 11, 1) <= when <= date(y + 1, 1, 20)):
        problems.append(f"{who}: dated outside election {y}'s window "
                        f"(November {y} to inauguration day)")
    if t in ("no_concession", "transfer") and when and when != date(y + 1, 1, 20):
        problems.append(f"{who}: {t} is dated on inauguration day, {y + 1}-01-20")
    if t == "electoral_count":
        votes = e.get("objection_votes")
        raised, debated = e.get("objections_raised"), e.get("objections_debated")
        if not all(isinstance(v, int) for v in (raised, debated)) or not isinstance(votes, list):
            return problems + [f"{who}: a count needs objections_raised, objections_debated "
                               "(integers) and objection_votes (a list)"]
        if debated > raised or len(votes) != debated:
            problems.append(f"{who}: {debated} debated of {raised} raised, "
                            f"{len(votes)} with votes — must agree")
        for v in votes:
            for chamber in ("house", "senate"):
                yn = v.get(chamber)
                if not (isinstance(yn, list) and len(yn) == 2
                        and all(isinstance(n, int) for n in yn)):
                    problems.append(f"{who}: {v.get('state')} {chamber} must be [yeas, nays]")
    return problems


def _check_statewide(who: str, t: str, e: dict) -> list[str]:
    if t not in STATEWIDE_TYPES:
        return [f"{who}: a {e['office']} race is entered only as "
                f"{' or '.join(sorted(STATEWIDE_TYPES))}"]
    problems = []
    missing = [k for k in ("jurisdiction", "election_date", "took_office") if not e.get(k)]
    if missing:
        return [f"{who}: a {e['office']} race needs {missing}"]
    when, held, took = _date(e.get("date")), _date(e["election_date"]), _date(e["took_office"])
    if not (held and took):
        return [f"{who}: election_date or took_office is not an ISO date"]
    if held.year != e["election"]:
        problems.append(f"{who}: election_date {held} is not in election {e['election']}")
    if when and not (held <= when <= took):
        problems.append(f"{who}: dated outside {held}..{took}")
    if t == "no_concession" and when != took:
        problems.append(f"{who}: no_concession is dated on took_office, {took}")
    if t == "late_concession" and when and (when - held).days <= STATEWIDE_GRACE_DAYS:
        problems.append(f"{who}: conceded {(when - held).days} days after election day — "
                        f"inside the {STATEWIDE_GRACE_DAYS}-day week, so not entered")
    return problems


def check_transfer(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("transfer", doc,
                                        EVENT_REQUIRED + ["election", "office"])
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in TRANSFER_DIRECTION:
            problems.append(f"{who}: type {t!r} not one of {sorted(TRANSFER_DIRECTION)}")
            continue
        if e.get("office") not in OFFICES:
            problems.append(f"{who}: office {e.get('office')!r} not one of {sorted(OFFICES)}")
            continue
        if not isinstance(e.get("election"), int):
            problems.append(f"{who}: election {e.get('election')!r} is not a year")
            continue
        problems += (_check_president if e["office"] == "president" else _check_statewide)(who, t, e)
    return problems, events


# What an observation-based paper reports about an element, in its own words.
TIPPING_FINDINGS = ("early_warning", "weakening", "past_threshold", "no_signal")
# Why a candidate the search rule found is not an entry.
TIPPING_EXCLUDED = {"model_only", "paleo_only", "method_only", "impacts_only",
                    "process_only", "other_element", "off_topic", "review", "comment"}
# The 80-100 band is about elements: a basin past its threshold is not the
# element past it.
TIPPING_SCOPES = {"whole", "sector"}
DOI = re.compile(r"^10\.\d{4,9}/\S+$")


def check_tipping(doc: dict, rule: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("tipping", doc, EVENT_REQUIRED + [
        "element", "scope", "doi", "title", "journal"])
    elements = set(rule.get("elements") or {})
    cov = doc.get("coverage") or {}
    if cov.get("rule_version") != rule.get("version"):
        problems.append(f"coverage.rule_version {cov.get('rule_version')!r} is not the "
                        f"search rule's version {rule.get('version')!r} — rerun "
                        "tools/tipping_search.py under the new rule first")
    seen: Counter = Counter()
    by_id = {e.get("id"): e for e in events}
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in TIPPING_FINDINGS:
            problems.append(f"{who}: type {t!r} not one of {list(TIPPING_FINDINGS)}")
        if e.get("element") not in elements:
            problems.append(f"{who}: element {e.get('element')!r} not one of {sorted(elements)}")
        if e.get("scope") not in TIPPING_SCOPES:
            problems.append(f"{who}: scope {e.get('scope')!r} not one of {sorted(TIPPING_SCOPES)}")
        if e.get("quote_source") not in (None, "title"):
            problems.append(f"{who}: quote_source must be 'title' or absent (the abstract)")
        elif e.get("quote_source") == "title" and e.get("quote") != e.get("title"):
            problems.append(f"{who}: quote_source is title but quote is not the title")
        doi = str(e.get("doi", "")).lower()
        seen[doi] += 1
        if not DOI.match(doi):
            problems.append(f"{who}: doi {doi!r} is not a DOI")
        if str(e.get("url", "")).lower() != f"https://doi.org/{doi}":
            problems.append(f"{who}: url must be https://doi.org/<doi>")
        d = e.get("disputes")
        if d is not None:
            target = by_id.get(d)
            if t != "no_signal":
                problems.append(f"{who}: only a no_signal paper disputes another")
            elif not target or target.get("element") != e.get("element"):
                problems.append(f"{who}: disputes {d!r}, not a paper on {e.get('element')} here")
            elif _date(target.get("date")) and _date(e.get("date")) and \
                    _date(target["date"]) > _date(e["date"]):
                problems.append(f"{who}: disputes {d}, which was published after it")
    for x in doc.get("excluded") or []:
        doi = str(x.get("doi", "")).lower()
        seen[doi] += 1
        missing = [k for k in ("doi", "reason", "checked") if x.get(k) in (None, "")]
        if missing:
            problems.append(f"excluded {doi or '<no doi>'}: missing {missing}")
            continue
        if not DOI.match(doi):
            problems.append(f"excluded {doi!r}: not a DOI")
        if x["reason"] not in TIPPING_EXCLUDED:
            problems.append(f"excluded {doi}: reason {x['reason']!r} not one of "
                            f"{sorted(TIPPING_EXCLUDED)}")
        if not _date(x["checked"]):
            problems.append(f"excluded {doi}: checked is not an ISO date")
    for doi, n in seen.items():
        if n > 1:
            problems.append(f"{doi} read {n} times — each candidate is an entry or "
                            "excluded, once")
    return problems, events


# Tier is a property of the event type. None = recorded, not counted.
EVAL_ACCESS_TIER = {
    "access_duty_enacted": "binding_access", "access_duty_applies": "binding_access",
    "reporting_duty_enacted": "binding_reporting",
    "reporting_duty_applies": "binding_reporting",
    "testing_pledged": "voluntary", "access_agreement_signed": "voluntary",
    "duty_revoked": "unbinds", "duty_delayed": "unbinds",
    "access_withdrawn": "withdraws",
    "pre_release_evaluation_published": "used",
    "evaluator_reconstituted": None, "duty_challenged": None,
}
EVAL_TIERS = ["binding_access", "binding_reporting", "voluntary", "unbinds",
              "withdraws", "used"]

PROVENANCE_DIRECTION = {
    "mandate_enacted": "binds", "mandate_applies": "binds",
    "mandate_delayed": "unbinds", "mandate_repealed": "unbinds",
    "adoption_announced": "adopts",
    "display_narrowed": "narrows", "adoption_ended": "narrows",
}
PROVENANCE_ROLES = {"generator", "distributor", "capture"}
PROVENANCE_ADOPTION = {"adoption_announced", "display_narrowed", "adoption_ended"}


def _check_basis_and_precision(e: dict) -> list[str]:
    """The optional fields the AI logs share with the nuclear log: a second
    source travels as a pair, and a month-precision date is the 1st."""
    who, problems = e.get("id", "<no id>"), []
    if bool(e.get("basis_quote")) != bool(e.get("basis_url")):
        problems.append(f"{who}: basis_quote and basis_url go together")
    if e.get("basis_url") and not str(e["basis_url"]).startswith("https://"):
        problems.append(f"{who}: basis_url {e['basis_url']!r} is not a web address")
    prec = e.get("date_precision")
    if prec not in (None, "month"):
        problems.append(f"{who}: date_precision {prec!r} must be 'month' or absent")
    if prec == "month" and _date(e.get("date")) and _date(e["date"]).day != 1:
        problems.append(f"{who}: a month-precision date is the first of the month")
    return problems


def check_eval_access(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("eval_access", doc, EVENT_REQUIRED)
    by_id = {e.get("id"): e for e in events}
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in EVAL_ACCESS_TIER:
            problems.append(f"{who}: type {t!r} not one of {sorted(EVAL_ACCESS_TIER)}")
            continue
        problems += _check_basis_and_precision(e)
        if "duty" in t:
            missing = [k for k in ("jurisdiction", "instrument") if not e.get(k)]
            if missing:
                problems.append(f"{who}: {t} needs {missing}")
        if t == "duty_revoked":
            target = by_id.get(e.get("revokes"))
            if not target or not str(target.get("type", "")).endswith("_duty_enacted"):
                problems.append(f"{who}: revokes must name a *_duty_enacted event in this file")
        if t in ("pre_release_evaluation_published", "access_agreement_signed",
                 "evaluator_reconstituted") and not isinstance(e.get("evaluator"), list):
            problems.append(f"{who}: {t} needs evaluator as a list")
        if t == "pre_release_evaluation_published":
            missing = [k for k in ("developer", "model") if not e.get(k)]
            if missing:
                problems.append(f"{who}: {t} needs {missing}")
        if t == "access_agreement_signed" and not isinstance(e.get("developers"), list):
            problems.append(f"{who}: access_agreement_signed needs developers as a list")
    return problems, events


def check_provenance(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("provenance", doc, EVENT_REQUIRED)
    wl = doc.get("watchlist") or {}
    if not _date(wl.get("version")):
        problems.append("watchlist.version must be a date")
    cells = [(c.get("org"), c.get("role")) for c in wl.get("cells") or []]
    if not cells:
        problems.append("watchlist has no cells")
    for cell, n in Counter(cells).items():
        if n > 1:
            problems.append(f"watchlist cell {cell} appears {n} times")
    for org, role in cells:
        if not org or role not in PROVENANCE_ROLES:
            problems.append(f"watchlist cell ({org}, {role}): role not one of "
                            f"{sorted(PROVENANCE_ROLES)}")
    adopted = set()
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in PROVENANCE_DIRECTION:
            problems.append(f"{who}: type {t!r} not one of {sorted(PROVENANCE_DIRECTION)}")
            continue
        problems += _check_basis_and_precision(e)
        if t.startswith("mandate_"):
            missing = [k for k in ("jurisdiction", "instrument") if not e.get(k)]
            if missing:
                problems.append(f"{who}: {t} needs {missing}")
        if t in PROVENANCE_ADOPTION:
            cell = (e.get("org"), e.get("role"))
            if cell not in cells:
                problems.append(f"{who}: ({cell[0]}, {cell[1]}) is not a watchlist cell — "
                                "add a dated watchlist version first")
            if not e.get("product"):
                problems.append(f"{who}: {t} must name the product")
            if t == "adoption_announced":
                adopted.add(cell)
    for c in doc.get("not_found") or []:
        cell = (c.get("org"), c.get("role"))
        if cell not in cells:
            problems.append(f"not_found ({cell[0]}, {cell[1]}) is not a watchlist cell")
        if cell in adopted:
            problems.append(f"not_found ({cell[0]}, {cell[1]}) has an adoption event")
    return problems, events


def provenance_cells(events: list[dict], until: date) -> dict[tuple, str]:
    """(org, role) -> 'adopted' / 'narrowed' / 'ended' as of `until`, for
    every watchlist cell with an adoption event on or before that date."""
    out = {}
    for e in sorted(events, key=lambda e: _date(e["date"])):
        if e["type"] not in PROVENANCE_ADOPTION or _date(e["date"]) > until:
            continue
        cell = (e["org"], e["role"])
        out[cell] = {"adoption_announced": "adopted", "display_narrowed": "narrowed",
                     "adoption_ended": "ended"}[e["type"]]
    return out


# Direction is a property of the event type. None = recorded, not counted.
AI_GOV_DIRECTION = {
    "negotiation_opened": "binds", "adopted": "binds", "signed": "binds",
    "ratified": "binds", "entered_into_force": "binds",
    "withdrawn": "unbinds", "negotiation_ended": "unbinds",
    "nonbinding_adopted": "non_binding",
    "elements_in_preparation": None,
}
AI_GOV_PARTY = {"signed", "ratified", "withdrawn"}
# Furthest stage of a binding instrument an event type establishes.
AI_GOV_STAGE = {"negotiation_opened": 1, "adopted": 2, "signed": 2, "entered_into_force": 3}
AI_GOV_STAGES = ["none", "in_negotiation", "open", "in_force"]
# The calibration anchors the hand-scored series is pinned to (score_series.py).
CALIBRATION_ANCHORS = ["2016-11", "2020-03", "2021-01", "2022-02"]


def check_ai_governance(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("ai_governance", doc, EVENT_REQUIRED + ["instrument"])
    wl = doc.get("watchlist") or {}
    if not _date(wl.get("version")):
        problems.append("watchlist.version must be a date")
    insts = wl.get("instruments") or {}
    for key, inst in insts.items():
        if inst.get("binding") not in (True, False, "undecided"):
            problems.append(f"watchlist {key}: binding must be true, false or 'undecided'")
        if not inst.get("name"):
            problems.append(f"watchlist {key}: missing name")
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in AI_GOV_DIRECTION:
            problems.append(f"{who}: type {t!r} not one of {sorted(AI_GOV_DIRECTION)}")
            continue
        problems += _check_basis_and_precision(e)
        inst = insts.get(e.get("instrument"))
        if inst is None:
            problems.append(f"{who}: instrument {e.get('instrument')!r} is not on the watchlist")
            continue
        if (t == "nonbinding_adopted") != (inst["binding"] is False):
            problems.append(f"{who}: {t} on {e['instrument']} (binding: {inst['binding']}) — "
                            "non-binding instruments carry nonbinding_adopted and nothing else")
        if t in AI_GOV_PARTY and not e.get("party"):
            problems.append(f"{who}: {t} must name the party")
        if t not in AI_GOV_PARTY and e.get("party"):
            problems.append(f"{who}: {t} is an instrument-level event; no party")
    return problems, events


def ai_gov_stage(events: list[dict], insts: dict, month: str) -> tuple[str, list[str]]:
    """Furthest stage any binding instrument had reached by the end of
    `month`, and which instruments are at it. negotiation_ended resets."""
    y, m = int(month[:4]), int(month[5:7])
    end = date(y + (m == 12), m % 12 + 1, 1)
    stage: dict[str, int] = {}
    for e in sorted(events, key=lambda e: _date(e["date"])):
        if _date(e["date"]) >= end or insts[e["instrument"]]["binding"] is not True:
            continue
        if e["type"] == "negotiation_ended":
            stage[e["instrument"]] = 0
        elif e["type"] in AI_GOV_STAGE:
            stage[e["instrument"]] = max(stage.get(e["instrument"], 0), AI_GOV_STAGE[e["type"]])
    top = max(stage.values(), default=0)
    return AI_GOV_STAGES[top], sorted(k for k, v in stage.items() if v == top and top)


# A biology evaluation's direction is set by its finding; every other event's
# by its type. None = recorded, not counted.
AI_BIO_FINDING = {
    "threshold_not_ruled_out": "uplift_documented", "exceeds_experts": "uplift_documented",
    "below_threshold": "no_uplift_documented", "below_experts": "no_uplift_documented",
    "no_expert_comparison": None,
}
AI_BIO_DIRECTION = {
    "safeguards_activated": "model_control",
    "screening_rule_issued": "screening_required",
    "screening_guidance_issued": "screening_voluntary",
    "screening_rule_rescinded": "screening_weakened",
    "screening_revision_ordered": None,
}
AI_BIO_SCREENING_STATUS = {"required", "voluntary", "rescinded", "under revision"}
AI_BIO_SCREENING = {"screening_rule_issued", "screening_guidance_issued",
                    "screening_rule_rescinded", "screening_revision_ordered"}


def ai_bio_direction(e: dict) -> str | None:
    if e["type"] == "bio_evaluation_published":
        return AI_BIO_FINDING[e["finding"]]
    return AI_BIO_DIRECTION[e["type"]]


def check_ai_bio(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("ai_bio", doc, EVENT_REQUIRED)
    start = (doc.get("coverage") or {}).get("screening_at_start") or {}
    if start:
        if not (start.get("quote") and str(start.get("url", "")).startswith("https://")
                and _date(start.get("checked"))):
            problems.append("coverage.screening_at_start needs quote, url and checked")
        for k, v in start.items():
            if k not in ("quote", "url", "checked") and v not in AI_BIO_SCREENING_STATUS:
                problems.append(f"screening_at_start: {k} {v!r} not one of "
                                f"{sorted(AI_BIO_SCREENING_STATUS)}")
    by_id = {e.get("id"): e for e in events}
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t != "bio_evaluation_published" and t not in AI_BIO_DIRECTION:
            problems.append(f"{who}: type {t!r} not one of "
                            f"{sorted(AI_BIO_DIRECTION) + ['bio_evaluation_published']}")
            continue
        problems += _check_basis_and_precision(e)
        if t == "bio_evaluation_published":
            if e.get("finding") not in AI_BIO_FINDING:
                problems.append(f"{who}: finding {e.get('finding')!r} not one of "
                                f"{sorted(AI_BIO_FINDING)}")
            if not (e.get("developer") or e.get("evaluator")):
                problems.append(f"{who}: names neither developer nor evaluator")
            if e.get("finding") in ("threshold_not_ruled_out", "below_threshold") \
                    and not e.get("developer"):
                problems.append(f"{who}: a threshold finding is a developer's, under its framework")
            if e.get("finding") in ("exceeds_experts", "below_experts") and not e.get("evaluator"):
                problems.append(f"{who}: an expert-baseline finding is a public evaluator's")
        elif e.get("finding"):
            problems.append(f"{who}: only bio_evaluation_published carries a finding")
        if t == "safeguards_activated" and not (e.get("developer") and e.get("model")):
            problems.append(f"{who}: safeguards_activated names the developer and model")
        if t in AI_BIO_SCREENING:
            missing = [k for k in ("jurisdiction", "instrument") if not e.get(k)]
            if missing:
                problems.append(f"{who}: {t} needs {missing}")
        if t == "screening_revision_ordered":
            target = by_id.get(e.get("revises"))
            if not target or target.get("type") != "screening_rule_issued":
                problems.append(f"{who}: revises must name a screening_rule_issued event here")
    return problems, events


def ai_bio_status(events: list[dict], month: str,
                  start: dict | None = None) -> tuple[str, dict[str, str]]:
    """By the end of `month`: the first uplift_documented event's date (or
    'none'), and each jurisdiction's screening status, starting from
    coverage.screening_at_start."""
    y, m = int(month[:4]), int(month[5:7])
    end = date(y + (m == 12), m % 12 + 1, 1)
    upto = sorted((e for e in events if _date(e["date"]) < end), key=lambda e: _date(e["date"]))
    uplift = next((e["date"] for e in upto if ai_bio_direction(e) == "uplift_documented"), "none")
    screening = {k: v for k, v in (start or {}).items()
                 if k not in ("quote", "url", "checked")}
    for e in upto:
        if e["type"] in AI_BIO_SCREENING:
            screening[e["jurisdiction"]] = {
                "screening_rule_issued": "required", "screening_guidance_issued": "voluntary",
                "screening_rule_rescinded": "rescinded",
                "screening_revision_ordered": "under revision"}[e["type"]]
    return uplift, screening


# AI and cyber: a cyber evaluation's direction is set by its finding; every
# other event's by its type. None = recorded, not counted. Context only: no
# dial reads this log in method v0.1.
AI_CYBER_FINDING = {
    "threshold_not_ruled_out": "capability_documented",
    "end_to_end_attack_completed": "capability_documented",
    "expert_tasks_completed": "capability_documented",
    "below_threshold": "no_capability_documented",
    "trend_only": None,
}
AI_CYBER_DIRECTION = {
    "ai_operation_reported": "misuse_documented",
    "ai_found_flaw_exploited": "misuse_documented",
}
AI_CYBER_ACTORS = {"state", "criminal", "hacktivist", "unattributed"}
AI_CYBER_ROLES = ["assisted", "executed", "autonomous"]   # in rising order


def ai_cyber_direction(e: dict) -> str | None:
    if e["type"] == "cyber_evaluation_published":
        return AI_CYBER_FINDING[e["finding"]]
    return AI_CYBER_DIRECTION[e["type"]]


def check_ai_cyber(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("ai_cyber", doc, EVENT_REQUIRED)
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t != "cyber_evaluation_published" and t not in AI_CYBER_DIRECTION:
            problems.append(f"{who}: type {t!r} not one of "
                            f"{sorted(AI_CYBER_DIRECTION) + ['cyber_evaluation_published']}")
            continue
        problems += _check_basis_and_precision(e)
        if t == "cyber_evaluation_published":
            if e.get("finding") not in AI_CYBER_FINDING:
                problems.append(f"{who}: finding {e.get('finding')!r} not one of "
                                f"{sorted(AI_CYBER_FINDING)}")
            if not (e.get("developer") or e.get("evaluator")):
                problems.append(f"{who}: names neither developer nor evaluator")
            if e.get("finding") in ("threshold_not_ruled_out", "below_threshold") \
                    and not e.get("developer"):
                problems.append(f"{who}: a threshold finding is a developer's, under its framework")
            if e.get("finding") in ("end_to_end_attack_completed", "expert_tasks_completed") \
                    and not e.get("evaluator"):
                problems.append(f"{who}: a task finding is a public evaluator's")
        elif e.get("finding"):
            problems.append(f"{who}: only cyber_evaluation_published carries a finding")
        if t in AI_CYBER_DIRECTION and not e.get("reporter"):
            problems.append(f"{who}: {t} names its reporter")
        if t == "ai_operation_reported":
            if e.get("actor") not in AI_CYBER_ACTORS:
                problems.append(f"{who}: actor {e.get('actor')!r} not one of {sorted(AI_CYBER_ACTORS)}")
            if e.get("ai_role") not in AI_CYBER_ROLES:
                problems.append(f"{who}: ai_role {e.get('ai_role')!r} not one of {AI_CYBER_ROLES}")
        elif e.get("ai_role") or e.get("actor"):
            problems.append(f"{who}: only ai_operation_reported carries actor and ai_role")
    return problems, events


def ai_cyber_status(events: list[dict], month: str) -> tuple[str, str]:
    """By the end of `month`: the highest AI role reported in a real
    operation (or 'none'), and the first capability_documented date."""
    y, m = int(month[:4]), int(month[5:7])
    end = date(y + (m == 12), m % 12 + 1, 1)
    upto = [e for e in events if _date(e["date"]) < end]
    roles = [AI_CYBER_ROLES.index(e["ai_role"]) for e in upto
             if e["type"] == "ai_operation_reported"]
    cap = sorted(e["date"] for e in upto if ai_cyber_direction(e) == "capability_documented")
    return (AI_CYBER_ROLES[max(roles)] if roles else "none"), (cap[0] if cap else "none")


# Biosecurity governance: a BWC event sets the verification stage or is
# recorded; a research-oversight event sets the jurisdiction's status or is
# recorded. No direction: see the file's header.
BIOSEC_STRAND = {
    "mandate_without_verification": "bwc", "verification_discussion_mandated": "bwc",
    "verification_negotiation_mandated": "bwc", "verification_agreed": "bwc",
    "verification_in_force": "bwc", "no_consensus": "bwc",
    "compliance_procedure_invoked": "bwc",
    "funding_paused": "research_oversight", "pause_lifted": "research_oversight",
    "funding_prohibited": "research_oversight",
    "oversight_policy_issued": "research_oversight", "revision_ordered": "research_oversight",
}
BIOSEC_STAGES = ["none", "under discussion", "in negotiation", "agreed", "in force"]
BIOSEC_STAGE = {"mandate_without_verification": 0, "verification_discussion_mandated": 1,
                "verification_negotiation_mandated": 2, "verification_agreed": 3,
                "verification_in_force": 4}
BIOSEC_STATUS = {"funding_paused": "paused", "pause_lifted": "review",
                 "funding_prohibited": "prohibited"}


def check_biosecurity(doc: dict) -> tuple[list[str], list[dict]]:
    problems, events = _check_dated_log("biosecurity", doc, EVENT_REQUIRED + ["strand"])
    start = (doc.get("coverage") or {}).get("state_at_start") or {}
    if start.get("bwc_verification") not in BIOSEC_STAGES:
        problems.append(f"coverage.state_at_start.bwc_verification must be one of {BIOSEC_STAGES}")
    for where, status in (start.get("research_oversight") or {}).items():
        if status not in BIOSEC_STATUS.values():
            problems.append(f"state_at_start: {where} status {status!r} not one of "
                            f"{sorted(set(BIOSEC_STATUS.values()))}")
    if not (start.get("quote") and str(start.get("url", "")).startswith("https://")):
        problems.append("coverage.state_at_start needs the quote and url it was read from")
    by_id = {e.get("id"): e for e in events}
    for e in events:
        who, t = e.get("id", "<no id>"), e.get("type")
        if t not in BIOSEC_STRAND:
            problems.append(f"{who}: type {t!r} not one of {sorted(BIOSEC_STRAND)}")
            continue
        if e.get("strand") != BIOSEC_STRAND[t]:
            problems.append(f"{who}: {t} belongs to strand {BIOSEC_STRAND[t]!r}")
        problems += _check_basis_and_precision(e)
        need = ["body", "document"] if BIOSEC_STRAND[t] == "bwc" else ["jurisdiction", "instrument"]
        if t == "compliance_procedure_invoked":
            need += ["article", "outcome"]
            if e.get("article") not in ("V", "VI"):
                problems.append(f"{who}: article must be V or VI")
        if t == "oversight_policy_issued":
            need.append("effective")
        missing = [k for k in need if not e.get(k)]
        if missing:
            problems.append(f"{who}: {t} needs {missing}")
        if t == "oversight_policy_issued" and _date(e.get("effective")) and \
                _date(e.get("date")) and _date(e["effective"]) < _date(e["date"]):
            problems.append(f"{who}: effective before it was issued")
        if t == "revision_ordered":
            target = by_id.get(e.get("revises"))
            if not target or target.get("type") != "oversight_policy_issued":
                problems.append(f"{who}: revises must name an oversight_policy_issued event here")
    return problems, events


def biosec_status(doc: dict, month: str) -> tuple[str, dict[str, str]]:
    """By the end of `month`: the BWC verification stage, and each
    jurisdiction's research-oversight status."""
    y, m = int(month[:4]), int(month[5:7])
    end = date(y + (m == 12), m % 12 + 1, 1)
    start = doc["coverage"]["state_at_start"]
    stage, status = start["bwc_verification"], dict(start.get("research_oversight") or {})
    for e in sorted(doc["events"], key=lambda e: _date(e["date"])):
        if _date(e["date"]) >= end:
            break
        if e["type"] in BIOSEC_STAGE:
            stage = BIOSEC_STAGES[BIOSEC_STAGE[e["type"]]]
        elif e["type"] in BIOSEC_STATUS:
            status[e["jurisdiction"]] = BIOSEC_STATUS[e["type"]]
    return stage, status


def pheic_spans(events: list[dict], until: date) -> dict[str, tuple[date, date]]:
    """event key -> (declared, ended or `until`), for every declared emergency."""
    start = {e["event"]: _date(e["date"]) for e in events if e["type"] == "declared"}
    end = {e["event"]: _date(e["date"]) for e in events if e["type"] == "ended"}
    return {k: (v, end.get(k, until)) for k, v in start.items()}


def pheic_months(spans: dict[str, tuple[date, date]], first: str, last: str,
                 skip: tuple[str, ...] = ()) -> dict[str, list[str]]:
    """YYYY-MM -> emergencies in force on any day of that month."""
    out = {}
    y, m = int(first[:4]), int(first[5:7])
    while f"{y:04d}-{m:02d}" <= last:
        lo = date(y, m, 1)
        hi = date(y + (m == 12), m % 12 + 1, 1)
        out[f"{y:04d}-{m:02d}"] = sorted(k for k, (a, b) in spans.items()
                                         if k not in skip and a < hi and b >= lo)
        y, m = y + (m == 12), m % 12 + 1
    return out


def nuclear_tally(nev: list[dict], tdoc: dict) -> list[tuple[date, str, str]]:
    """(date, direction, id) for every counted nuclear event, plus the treaty
    log's arms-control events mapped binds -> restrains, unbinds -> erodes."""
    out = [(_date(e["date"]), NUCLEAR_DIRECTION[e["type"]], e["id"])
           for e in nev if NUCLEAR_DIRECTION[e["type"]]]
    arms = {k for k, v in tdoc["watchlist"].items() if v.get("domain") == "arms_control"}
    out += [(_date(e["date"]), TREATY_TO_NUCLEAR[TREATY_DIRECTION[e["type"]]], e["id"])
            for e in tdoc["events"]
            if e["instrument"] in arms and TREATY_DIRECTION[e["type"]]]
    return sorted(out, reverse=True)


def _yearly(events: list[dict], label) -> dict[int, Counter]:
    out: dict[int, Counter] = {}
    for e in events:
        k = label(e)
        if k:
            out.setdefault(_date(e["date"]).year, Counter())[k] += 1
    return out


def main() -> None:
    doc = yaml.safe_load(GAO_ICA.read_text())
    problems, decisions = check_gao_ica(doc)
    if problems:
        sys.exit(f"{GAO_ICA.relative_to(ROOT)} invalid:\n  " + "\n  ".join(problems))
    tdoc, adoc = yaml.safe_load(TREATIES.read_text()), yaml.safe_load(ALLIANCES.read_text())
    ndoc = yaml.safe_load(NUCLEAR.read_text())
    pdoc = yaml.safe_load(PHEIC.read_text())
    eldoc, xdoc = yaml.safe_load(ELECTION_ADMIN.read_text()), yaml.safe_load(TRANSFER.read_text())
    kdoc = yaml.safe_load(TIPPING.read_text())
    krule = yaml.safe_load(TIPPING_RULE.read_text())
    edoc = yaml.safe_load(EVAL_ACCESS.read_text())
    vdoc = yaml.safe_load(PROVENANCE.read_text())
    gdoc = yaml.safe_load(AI_GOV.read_text())
    bdoc = yaml.safe_load(AI_BIO.read_text())
    sdoc = yaml.safe_load(BIOSEC.read_text())
    cdoc = yaml.safe_load(AI_CYBER.read_text())
    treaty_ids = {e.get("id") for e in tdoc.get("events") or []}
    for path, (bad, _) in ((TREATIES, check_treaties(tdoc)), (ALLIANCES, check_alliances(adoc)),
                           (NUCLEAR, check_nuclear(ndoc, treaty_ids)),
                           (PHEIC, check_pheic(pdoc)),
                           (ELECTION_ADMIN, check_election_admin(eldoc)),
                           (TRANSFER, check_transfer(xdoc)),
                           (TIPPING, check_tipping(kdoc, krule)),
                           (EVAL_ACCESS, check_eval_access(edoc)),
                           (PROVENANCE, check_provenance(vdoc)),
                           (AI_GOV, check_ai_governance(gdoc)),
                           (AI_BIO, check_ai_bio(bdoc)),
                           (BIOSEC, check_biosecurity(sdoc)),
                           (AI_CYBER, check_ai_cyber(cdoc))):
        if bad:
            sys.exit(f"{path.relative_to(ROOT)} invalid:\n  " + "\n  ".join(bad))

    counted = [d for d in decisions if not d.get("reconsideration_of")]
    by_year: dict[int, Counter] = {}
    for d in counted:
        y = _date(d["date"]).year
        by_year.setdefault(y, Counter())[
            "violation" if d["finding"] in ("violation", "mixed") else "no_violation"] += 1
    print(f"ok — {GAO_ICA.relative_to(ROOT)}: {len(decisions)} entries, "
          f"{len(counted)} decisions ({len(decisions) - len(counted)} reconsideration), "
          f"complete as of {doc['coverage']['complete_as_of']}")
    for y in sorted(by_year):
        c = by_year[y]
        print(f"  {y}: {c['violation']} found a violation, {c['no_violation']} found none")

    tev = tdoc["events"]
    print(f"ok — {TREATIES.relative_to(ROOT)}: {len(tev)} events on "
          f"{len(tdoc['watchlist'])} instruments, complete as of "
          f"{tdoc['coverage']['complete_as_of']} (binds / unbinds, by type)")
    for y, c in sorted(_yearly(tev, lambda e: TREATY_DIRECTION[e["type"]]).items()):
        print(f"  {y}: {c['binds']} bind, {c['unbinds']} unbind")

    aev = adoc["events"]
    print(f"ok — {ALLIANCES.relative_to(ROOT)}: {len(aev)} events, "
          f"{len(adoc.get('pending') or [])} pending a primary source, complete as of "
          f"{adoc['coverage']['complete_as_of']}")
    for y, c in sorted(_yearly(aev, lambda e: ALLIANCE_EFFECT[e["type"]]).items()):
        print(f"  {y}: {c['strengthens']} strengthen, {c['weakens']} weaken, {c['used']} used")

    nev = ndoc["events"]
    tally = nuclear_tally(nev, tdoc)
    own = sum(1 for e in nev if NUCLEAR_DIRECTION[e["type"]])
    print(f"ok — {NUCLEAR.relative_to(ROOT)}: {len(nev)} events ({own} counted), "
          f"{len(ndoc.get('pending') or [])} pending a primary source, complete as of "
          f"{ndoc['coverage']['complete_as_of']}; tally adds {len(tally) - own} arms-control "
          f"treaty events (erodes / restrains, by type)")
    by_year: dict[int, Counter] = {}
    for when, direction, _ in tally:
        by_year.setdefault(when.year, Counter())[direction] += 1
    for y, c in sorted(by_year.items()):
        print(f"  {y}: {c['erodes']} erode, {c['restrains']} restrain")

    pev = pdoc["events"]
    as_of = _date(pdoc["coverage"]["complete_as_of"])
    spans = pheic_spans(pev, as_of)
    last = as_of.isoformat()[:7]
    every = pheic_months(spans, "2015-01", last)
    nopolio = pheic_months(spans, "2015-01", last, skip=("polio-2014",))
    print(f"ok — {PHEIC.relative_to(ROOT)}: {len(pev)} decisions on "
          f"{len({e['event'] for e in pev})} events, {len(spans)} declared, "
          f"{len(pdoc.get('in_force') or [])} in force, complete as of {as_of}; "
          f"months 2015-01..{last} with a PHEIC in force: "
          f"{sum(1 for v in every.values() if v)} of {len(every)}, "
          f"{sum(1 for v in nopolio.values() if v)} leaving out polio")
    yearly = _yearly(pev, lambda e: e["type"])
    since = pheic_months(spans, pdoc["coverage"]["from"][:7], last, skip=("polio-2014",))
    for y in range(int(pdoc["coverage"]["from"][:4]), as_of.year + 1):
        c = yearly.get(y, Counter())
        months = [m for m in since if m.startswith(str(y)) and since[m]]
        print(f"  {y}: {c['declared']} declared, {c['ended']} ended, "
              f"{c['not_declared']} not declared; {len(months)} months with a "
              f"non-polio PHEIC in force")

    elev = eldoc["events"]
    print(f"ok — {ELECTION_ADMIN.relative_to(ROOT)}: {len(elev)} events "
          f"({sum(1 for e in elev if ELECTION_ADMIN_DIRECTION[e['type']])} counted), "
          f"{len(eldoc.get('pending') or [])} pending a primary source, complete as of "
          f"{eldoc['coverage']['complete_as_of']} (erodes / upholds / recorded, by type)")
    for y, c in sorted(_yearly(elev, lambda e: ELECTION_ADMIN_DIRECTION[e["type"]] or "recorded").items()):
        print(f"  {y}: {c['erodes']} erode, {c['upholds']} uphold, {c['recorded']} recorded")
    for e in elev:
        if e["type"] == "certification_refused":
            by = e["certified_by"]
            late = f"certified within {(_date(by) - _date(e['date'])).days} days" if by \
                else "certification not yet read on a primary page"
            print(f"    refused {e['date']}: {e['jurisdiction']}, {e['election']} — {late}")

    xev = xdoc["events"]
    pres = [e for e in xev if e["office"] == "president"]
    state = [e for e in xev if e["office"] != "president"]
    print(f"ok — {TRANSFER.relative_to(ROOT)}: {len(pres)} presidential events on "
          f"{len({e['election'] for e in pres})} elections, {len(state)} governor/Senate "
          f"exceptions, {len(xdoc.get('pending') or [])} pending a primary source, "
          f"complete as of {xdoc['coverage']['complete_as_of']}")
    for y in sorted({e["election"] for e in pres}):
        evs = [e for e in pres if e["election"] == y]
        c = Counter(TRANSFER_DIRECTION[e["type"]] for e in evs)
        count = next((e for e in evs if e["type"] == "electoral_count"), None)
        line = f"  {y} president: {c['upholds']} uphold, {c['erodes']} erode"
        if count:
            most = max((v["house"][0] for v in count["objection_votes"]), default=0)
            line += (f"; count: {count['objections_raised']} objections, "
                     f"{count['objections_debated']} debated, most House votes to "
                     f"sustain one: {most}")
        print(line)
    for e in sorted(state, key=lambda e: e["election_date"]):
        days = (_date(e["date"]) - _date(e["election_date"])).days
        what = (f"conceded after {days} days" if e["type"] == "late_concession"
                else f"no concession when the winner took office, {days} days on")
        print(f"  {e['election']} {e['office']}, {e['jurisdiction']}: {what}")

    kev = kdoc["events"]
    print(f"ok — {TIPPING.relative_to(ROOT)}: {len(kev)} papers, "
          f"{len(kdoc.get('excluded') or [])} candidates excluded, search rule "
          f"v{krule['version']}, complete as of {kdoc['coverage']['complete_as_of']} "
          f"(findings by year)")
    for y, c in sorted(_yearly(kev, lambda e: e["type"]).items()):
        print("  " + f"{y}: " + ", ".join(f"{c[t]} {t}" for t in TIPPING_FINDINGS))
    for el in krule["elements"]:
        mine = sorted((e for e in kev if e["element"] == el), key=lambda e: _date(e["date"]))
        def first(t, scope=None):
            e = next((e for e in mine if e["type"] == t
                      and (scope is None or e["scope"] == scope)), None)
            return f"{e['date']} ({e['id']})" if e else "none"
        disputed = sorted({e["disputes"] for e in mine if e.get("disputes")})
        print(f"  {el}: {len(mine)} papers; first early_warning {first('early_warning')}; "
              f"first past_threshold, whole element {first('past_threshold', 'whole')}, "
              f"any sector {first('past_threshold', 'sector')}"
              + (f"; disputed: {', '.join(disputed)}" if disputed else ""))

    eev = edoc["events"]
    print(f"ok — {EVAL_ACCESS.relative_to(ROOT)}: {len(eev)} events "
          f"({sum(1 for e in eev if EVAL_ACCESS_TIER[e['type']])} counted), "
          f"{len(edoc.get('pending') or [])} pending a primary source, complete as of "
          f"{edoc['coverage']['complete_as_of']} (by tier, never summed)")
    for y, c in sorted(_yearly(eev, lambda e: EVAL_ACCESS_TIER[e["type"]]).items()):
        print(f"  {y}: " + ", ".join(f"{c[t]} {t}" for t in EVAL_TIERS if c[t]))

    vev = vdoc["events"]
    as_of = _date(vdoc["coverage"]["complete_as_of"])
    cells = vdoc["watchlist"]["cells"]
    state = provenance_cells(vev, as_of)
    print(f"ok — {PROVENANCE.relative_to(ROOT)}: {len(vev)} events, "
          f"{len(vdoc.get('pending') or [])} pending a primary source, complete as of "
          f"{as_of} (binds / unbinds / adopts / narrows, by type)")
    for y, c in sorted(_yearly(vev, lambda e: PROVENANCE_DIRECTION[e["type"]]).items()):
        print(f"  {y}: {c['binds']} bind, {c['unbinds']} unbind, {c['adopts']} adopt, "
              f"{c['narrows']} narrow")
    for y in range(int(min(e["date"] for e in vev)[:4]), as_of.year + 1):
        n = sum(1 for v in provenance_cells(vev, date(y, 12, 31)).values() if v != "ended")
        print(f"  watchlist cells announced by end of {y}: {n} of {len(cells)}")
    print(f"  as of {as_of}: " + ", ".join(
        f"{k[0]} {k[1]} {v}" for k, v in sorted(state.items())) +
          f"; {len(vdoc.get('not_found') or [])} cells with nothing found")

    gev = gdoc["events"]
    insts = gdoc["watchlist"]["instruments"]
    as_of = gdoc["coverage"]["complete_as_of"]
    print(f"ok — {AI_GOV.relative_to(ROOT)}: {len(gev)} events on {len(insts)} instruments "
          f"({sum(1 for v in insts.values() if v['binding'] is True)} binding), "
          f"{len(gdoc.get('pending') or [])} pending a primary source, complete as of {as_of} "
          "(binds / unbinds / non-binding, by type)")
    for y, c in sorted(_yearly(gev, lambda e: AI_GOV_DIRECTION[e["type"]]).items()):
        print(f"  {y}: {c['binds']} bind, {c['unbinds']} unbind, {c['non_binding']} non-binding")
    for month in CALIBRATION_ANCHORS + [as_of[:7]]:
        stage, which = ai_gov_stage(gev, insts, month)
        print(f"  binding AI instrument at {month}: {stage}"
              + (f" ({', '.join(which)})" if which else ""))
    for key in sorted(k for k, v in insts.items() if v["binding"] is not False):
        stage, _ = ai_gov_stage([e for e in gev if e["instrument"] == key], insts, as_of[:7])
        print(f"    {key} (binding: {insts[key]['binding']}): {stage}")

    bev = bdoc["events"]
    as_of = bdoc["coverage"]["complete_as_of"]
    print(f"ok — {AI_BIO.relative_to(ROOT)}: {len(bev)} events "
          f"({sum(1 for e in bev if ai_bio_direction(e))} counted), "
          f"{len(bdoc.get('pending') or [])} pending a primary source, complete as of {as_of} "
          "(uplift and screening side by side, never netted)")
    for y, c in sorted(_yearly(bev, ai_bio_direction).items()):
        print(f"  {y}: " + ", ".join(f"{n} {k}" for k, n in sorted(c.items())))
    for month in CALIBRATION_ANCHORS + [as_of[:7]]:
        uplift, screening = ai_bio_status(bev, month, bdoc["coverage"].get("screening_at_start"))
        print(f"  at {month}: uplift documented since {uplift}; screening "
              + (", ".join(f"{k} {v}" for k, v in sorted(screening.items())) or "none"))

    sev = sdoc["events"]
    as_of = sdoc["coverage"]["complete_as_of"]
    print(f"ok — {BIOSEC.relative_to(ROOT)}: {len(sev)} events "
          f"({sum(1 for e in sev if e['strand'] == 'bwc')} BWC, "
          f"{sum(1 for e in sev if e['strand'] == 'research_oversight')} research oversight), "
          f"{len(sdoc.get('pending') or [])} pending a primary source, complete as of {as_of}; "
          f"screening read from {AI_BIO.relative_to(ROOT)}")
    for y, c in sorted(_yearly(sev, lambda e: e["type"]).items()):
        print(f"  {y}: " + ", ".join(f"{n} {k}" for k, n in sorted(c.items())))
    for month in CALIBRATION_ANCHORS + [as_of[:7]]:
        stage, status = biosec_status(sdoc, month)
        _, screening = ai_bio_status(bev, month, bdoc["coverage"].get("screening_at_start"))
        print(f"  at {month}: BWC verification {stage}; research oversight "
              + ", ".join(f"{k} {v}" for k, v in sorted(status.items()))
              + "; screening " + (", ".join(f"{k} {v}" for k, v in sorted(screening.items()))
                                  or "none"))
    for where, now in sorted(sdoc["coverage"]["state_at_start"]["research_oversight"].items()):
        changes = []
        for e in sorted(sev, key=lambda e: _date(e["date"])):
            if e["type"] in BIOSEC_STATUS and e["jurisdiction"] == where \
                    and BIOSEC_STATUS[e["type"]] != now:
                now = BIOSEC_STATUS[e["type"]]
                changes.append(f"{e['date']} {now}")
        print(f"  {where} research oversight changed {len(changes)} times since "
              f"{sdoc['coverage']['from']}: {', '.join(changes)}")

    cev = cdoc["events"]
    as_of = cdoc["coverage"]["complete_as_of"]
    print(f"ok — {AI_CYBER.relative_to(ROOT)}: {len(cev)} events "
          f"({sum(1 for e in cev if ai_cyber_direction(e))} counted), "
          f"{len(cdoc.get('pending') or [])} pending a primary source, complete as of {as_of} "
          "(context only; capability and use in the wild side by side, never netted)")
    for y, c in sorted(_yearly(cev, ai_cyber_direction).items()):
        print(f"  {y}: " + ", ".join(f"{n} {k}" for k, n in sorted(c.items())))
    for month in ["2024-12", "2025-06", "2025-12", as_of[:7]]:
        role, cap = ai_cyber_status(cev, month)
        print(f"  at {month}: highest AI role in a reported operation {role}; "
              f"capability documented since {cap}")

if __name__ == "__main__":
    main()
