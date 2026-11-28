# Nuclear & Great-Power War

**Weight 20.** Kept from the original because it remains the fastest available
route to losing everything at once.

## Indicators

- Deployed and stockpiled warhead counts — FAS Nuclear Notebook, SIPRI Yearbook
- Arms-control architecture standing: treaties in force, in lapse, or abandoned;
  inspection regimes active vs. suspended
- Active state-on-state conflicts involving a nuclear power, and battle-death
  trend — UCDP, read from its public file downloads (no key). (ACLED is a *licensed* fallback, not an available one: its API
  needs a paid membership tier. The handler exists; the licence does not.)
- Doctrinal signalling: declared first-use posture changes, alert-level changes,
  exercises adjacent to another nuclear power's borders
- Launch-decision timeline compression, including any move toward automated or
  AI-assisted early-warning or launch authority *(cross-loads to
  [AI Shock](ai-shock.md))*

## Bands

| Band | Definition | Historical instance |
| ---- | ---------- | ------------------- |
| 0–19 | Arms-control architecture in force and verified, inspections running. No direct confrontation between nuclear-armed states. Stockpiles declining under treaty. | 1994–1997 — START I in force, Nunn-Lugar dismantlement, Ukraine/Kazakhstan/Belarus denuclearised |
| 20–39 | Treaties in force but eroding: modernisation underway, ratification stalling, verification narrowing. Friction political rather than military. | 2005–2009 — Moscow Treaty in force, New START under negotiation |
| 40–59 | Major treaties lapsed or abandoned. Nuclear-armed states in proxy conflict or sustained standoff. Doctrinal loosening. | 1984 — Euromissile crisis; 2019–2021 — INF and Open Skies withdrawals |
| 60–79 | A nuclear-armed state at war, with explicit nuclear signalling. Inspection regimes suspended, arms control effectively dead. No functioning crisis-management channel. | 2022-02 onward |
| 80–100 | Nuclear use a live operational option under active consideration, two nuclear powers in direct sustained combat, or a detonation has occurred. Or: launch authority delegated or automated past reliable human veto. | 1962-10 Cuban Missile Crisis; 1983-11 Able Archer |

> **Open question: the bands cannot see arsenals growing**
>
> Only band 0–19 says which way stockpiles are going. The higher bands are
> defined by treaties, war, signalling and inspections, so arsenals growing
> outside any treaty limit cannot by themselves move a reading between bands.
> FAS's estimates put the nine states' stockpile at its low in 2017 (9,272)
> and at 9,745 in 2026, rising every year since but 2024; China accounts for
> 350 of that rise. 2026 is the first year since 1974 in which no state's
> estimate fell, though that rests on an unchanged US figure. Writing stockpile
> direction into the higher bands would change scores, so it waits for a v0.2
> with a full rescore; until then the trend is evidence a reading may cite, not
> a band condition. The note is on `warhead_inventory` in
> `method/v0.1/rubric.yml`; the data is in [series](../series.md).

> **Why the top band matters**
>
> The Cuban Missile Crisis scores 80+ here — and the original clock did not
> move at all, because October 1962 fell between its annual announcements.
> That case is the whole argument for monthly cadence and
> [triggers](../triggers.md).

## Reversibility

See the [reversibility ledger](../reversibility.md).
