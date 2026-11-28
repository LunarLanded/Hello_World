# AI & Automation Shock

**Weight 20.** The newest domain and the one needing the most method work. Five
sub-indices.

## Capability velocity

Frontier training compute and its doubling time (Epoch AI). METR-style
autonomous task-horizon measurements — the length of task a model completes
unaided at fixed reliability — currently the best available single proxy for
"can this operate without a person in the loop." METR's horizons now arrive through
Epoch's benchmarking hub — see [Series](../series.md#ai-capability-metr-task-horizons-and-the-epoch-capabilities-index).

Track the **doubling interval, not the level.** Acceleration is the signal.

## Deployment autonomy

What fraction of consequential agentic deployments run without a human in the
loop, in domains where the loop *was* the safeguard: finance, logistics,
targeting, hiring, benefits adjudication, content moderation.

> **Structural and under-measured — hold both facts at once**
>
> This is close to the whole midnight condition for the dial. It is **not
> cut** for being hard to measure: letting measurability decide what counts
> would quietly redefine the risk to fit the available spreadsheets.

It decomposes into **breadth × autonomy fraction**, and those have very
different data situations:

| Component | Status | Source |
| --------- | ------ | ------ |
| **Deployment breadth** — how much AI is operating in business functions at all | measurable, high confidence | US Census **BTOS**, biweekly: *"In the last two weeks, did this business use Artificial Intelligence in any of its business functions?"* |
| **Unsupervised-action incidents** — a *floor* on the autonomy fraction | measurable, medium confidence | AI Incident Database; OECD AI Incidents Monitor |
| **The autonomy fraction itself** | **no source exists** | — (nearest proxy, not the quantity: the Anthropic Economic Index's automation share — one vendor, and delegation is not absence of oversight; see [Series](../series.md#the-anthropic-economic-index-how-much-use-is-delegation)) |

BTOS measures breadth and **never asks about oversight**. The incident count is
a floor, not the quantity. The fraction proper is a named hole.

So the sub-index carries **low confidence**, which under the
[confidence gate](../method.md#the-confidence-gate) means it counts toward the
reading in full but cannot solo-drive it — and when it *would* have, the reading
says so. The gap is published rather than estimated away.

## Labour displacement velocity

**Velocity, not level.** A labour market can absorb almost any change slowly and
almost none of it quickly. The score is the gap between displacement rate and
absorption rate.

Leading edge shows up in entry-level hiring, so: job-postings volume for junior
roles in exposed occupations, sector employment (BLS CES), openings and quits
(BLS JOLTS), and the ratio of entry-level to senior postings.

## Epistemic integrity

Provenance-standard adoption (C2PA and successors). Documented synthetic-media
incidents in elections. Share of high-ranking search and social results that are
machine-generated. Underneath all of it: whether *shared evidentiary standards*
still exist, since they are what makes democratic correction possible at all.

## Concentration

Share of frontier compute held by the top three actors. Capital concentration
across the frontier lab set. Number of independent actors capable of training at
the frontier. Whether third-party evaluation access is contractual and
enforceable or discretionary and revocable.

A transition that ends with four entities holding decisive capability is a
midnight condition on this index's definition **even if nobody dies.**

## Aggregation

**This dial does not take a plain mean of its five sub-indices.**

Concentration, epistemic collapse, and displacement outrunning absorption are
each *separately sufficient* to be a midnight condition. Averaging five
sub-indices would let one catastrophic reading be washed out by four moderate
ones — exactly backwards for a risk index.

```
dial score = max(weighted_mean, highest_sub_index − 10)
```

The −10 margin stops a single merely-elevated sub-index from dominating while
still letting an extreme one drive the dial. Whether the same rule belongs on
the other five dials is an open Phase 1 question.

## Bands

> **Zero by absence is not zero by governance**
>
> A world with no AI does **not** score in the 0–19 band — that band describes
> a well-governed AI world. Absence scores a literal 0 under the
> *not_yet_a_factor* convention, and a reading must record which it means. The
> scorer enforces this: a null band with any score but 0 fails validation.
>
> [Calibration](../calibration.md) surfaced this — every pre-2016 date scored 0,
> which was the right answer for the wrong reason.

| Band | Definition | Historical instance |
| ---- | ---------- | ------------------- |
| **0** | **Not yet a material factor** — the domain does not exist at a scale capable of affecting any sub-index. Distinct from the band below. | every calibration date before 2016 |
| 0–19 | A **governed** transition, not an absent one. Capability advancing slowly relative to institutional adaptation. Binding governance with enforcement. Evaluation access guaranteed. Many independent frontier actors. Absorption exceeds displacement. | **Unoccupied** |
| 20–39 | Rapid capability growth, but human-in-the-loop is the norm in consequential domains. Commitments voluntary yet meaningfully audited. Displacement visible and absorbed. Epistemic pollution bounded. | 2019–2021 — pre-agentic era |
| 40–59 | Autonomous task horizon doubling on a scale of months. Agentic deployment expanding into consequential domains with inconsistent oversight. Commitments voluntary and revocable. Entry-level hiring in exposed occupations declining. Shared evidentiary standards holding. | 2024–2025 *(verify at calibration)* |
| 60–79 | Agentic deployment routine in consequential domains without reliable human veto. Displacement outrunning absorption in several sectors at once. Evaluation access discretionary and being withdrawn. Synthetic content degrading adjudication of factual disputes at scale. Frontier capability in ≤4 actors. No binding governance, none in negotiation. | *(verify at calibration)* |
| 80–100 | **Any one** of: decisive capability privately held and not subject to external constraint; displacement so fast that labour-market and fiscal institutions fail to absorb it; the epistemic commons degraded past the point where a shared factual basis for collective decision exists. | **Unoccupied** |

## Reversibility

See the [reversibility ledger](../reversibility.md).
