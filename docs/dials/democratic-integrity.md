# Democratic Integrity

**Weight 20.** Scored globally *and* for the US separately — the US is currently
the largest single mover and deserves a visible line rather than being averaged
into a global mean that hides it.

> **This dial never scores a person**
>
> It scores whether the office is bound. "The executive branch declined to
> comply with N final court orders this quarter" is both more measurable and
> more serious than any adjective — and it lands on readers who would dismiss
> the adjective on sight. It also still works in 2033.

> **This dial sets no era as a healthy baseline**
>
> It measures the **effective** franchise and effective constraint on office,
> not the formal existence of either. A state that holds regular elections
> while denying the franchise to a substantial population by law,
> administration or violence **cannot reach 0–39**, whatever its formal
> institutions.
>
> Applied honestly that puts the pre-1965 United States in the 40–59 range and
> scores **1962 worse than 2016**. That is the correct reading under the
> definition, not a defect — and it is stated here rather than left for a
> critic to find. See [calibration](../calibration.md), Finding 4.

## Sub-indices

Each has at least one **hard** indicator: a matter of public record, dateable,
countable, coded the same way by anyone.

| Sub-index | Hard indicator | Soft / contextual |
| --------- | -------------- | ----------------- |
| **Electoral administration** | Results certified on the statutory schedule; certifications refused or delayed; election officials removed outside normal turnover | MIT Election Data & Science Lab; EAC surveys |
| **Judicial constraint** | Final court orders with documented executive non-compliance; contempt findings against government officials | Litigation trackers; judicial-independence expert scores |
| **Legislative constraint** | GAO decisions finding Impoundment Control Act violations; subpoena non-compliance count; Senate-confirmed Inspectors General removed | Oversight hearing volume; appropriations-rider trends |
| **Rule-of-law symmetry** | Prosecutions and pardons of allies vs. opponents, coded by a published rule; domestic deployment of military or federalised force against protest | V-Dem rule-of-law indices |
| **Press freedom** | Journalists arrested; credentials revoked; outlets excluded from access; government suits or licence actions against outlets | RSF Press Freedom Index; CPJ database |
| **Transfer of power** | Whether losing parties concede and transfer; whether results are contested through law or outside it | Bright Line Watch expert surveys |

Three of these have no feed and are kept by hand in `data/events/`, checked
in CI by `tools/check_events.py`. They are electoral administration
(`election_admin_events.yml`), transfer of power (`transfer_events.yml`) and
the GAO half of legislative constraint (`gao_ica_decisions.yml`). They are
records a judgement is made from, not inputs to the dial. What the two
election logs can and cannot see is in [`../series.md`](../series.md).

## Baselines

V-Dem (Liberal Democracy Index; Episodes of Regime Transformation), Freedom
House, EIU Democracy Index, and Bright Line Watch for the US at roughly
quarterly cadence.

## Bands

The one worked example in v0.1. The other five dials get the same treatment in
Phase 1.

| Band | Definition | Historical instance |
| ---- | ---------- | ------------------- |
| 0–19 | Routine adversarial politics **under a universal effective franchise**. Losers concede, courts are obeyed, oversight functions. | US, 1998 |
| 20–39 | Serious strain, norms bent, institutions hold. | US, 2005 |
| 40–59 | Norms broken with impunity; institutions functioning but visibly contested. | US, 2017–2019 |
| 60–79 | Result-rejection is mainstream; court orders resisted; oversight non-compliance routine; officials removed for refusing unlawful instruction. | US, Jan 2021 |
| 80–100 | Elections no longer transmit preference into a change of government. Correction requires something other than voting. | Hungary post-2013; Venezuela post-2017 |

## Reversibility

See the [reversibility ledger](../reversibility.md).
