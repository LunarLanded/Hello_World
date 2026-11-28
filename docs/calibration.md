# Calibration

The nine discrete historical dates in the rubric, scored by hand against method
v0.1. Raw scores and per-dial reasoning are in
[`data/history/calibration-v0.1.yml`](https://github.com/LunarLanded/Hello_World/blob/main/data/history/calibration-v0.1.yml);
regenerate this table with `python tools/calibrate.py`.

Calibration is the rubric's test suite, not a presentation exercise. It found
four bugs. **All four are now fixed** — the series below is the post-fix run;
each finding records what changed.

## The series

| Date | Headline | Mean alone | Peak dial | |
| ---- | -------: | ---------: | --------- | --- |
| 1962-10 Cuban Missile Crisis | **73.0** | 41.7 | nuclear 88 | ★ |
| 1983-11 Able Archer | **67.0** | 35.9 | nuclear 82 | ★ |
| 2020-03 COVID-19 onset | **57.0** | 50.4 | biological 72 | ★ |
| 2022-02 Invasion of Ukraine | **55.1** | 55.1 | nuclear 68 | |
| 2021-01 January 6th | **55.0** | 52.9 | biological 70 | ★ |
| 2016-11 US election | **41.0** | 41.0 | climate 50 | |
| 2001-09 September 11 | **31.2** | 31.2 | biological 52 | |
| 2008-09 Financial crisis | **29.1** | 29.1 | climate 52 | |
| 1991-12 Dissolution of the USSR | **16.9** | 16.9 | biological 35 | |

★ = the peak rule fired: the headline is led by a single dial rather than the mean.

## Finding 1 — the headline diluted acute extremes *(fixed)*

Under a plain weighted mean the instrument ranked the **Cuban Missile Crisis
4th of 9** — below February 2022, January 2021 and March 2020. Able Archer
ranked 6th, below a quiet November 2016.

An index that says October 1962 was safer than February 2022 is broken. The
cause is structural: one dial at 88 averaged against five quiet ones lands near
40. Averaging is exactly wrong for a risk index, because catastrophe is not a
mean-field property.

The fix, now in the rubric and the scorer:

```
headline = max(weighted_mean, highest_dial − 15)   if any dial ≥ 60
         = weighted_mean                            otherwise
```

The threshold sits on the 60–79 band boundary — the point at which a domain is
visibly failing to correct — so quiet periods are untouched and only a genuine
domain crisis leads the headline. Four candidate rules were tested against the
set; two unconditional variants also restored the ordering but inflated quiet
periods (1991 rose from 18.6 to 27), so the conditional form won on evidence
rather than taste.

This differs deliberately from the [AI dial's](dials/ai-shock.md) internal rule,
which has no threshold and a smaller margin. Within that dial any one sub-index
at the top is separately sufficient to be a midnight condition. Across dials
that isn't true — nuclear at 88 with everything else quiet is genuinely less bad
than everything at 88 — hence the threshold here.

## Finding 2 — the climate bands didn't work before ~1990 *(fixed)*

They are keyed to emissions trajectories, warming projections and a policy
architecture that did not exist before the IPCC. Scoring 1962 forces a choice
between two wrong answers: near-zero because the physical system was nowhere
near a threshold, or high because there was no correction capacity whatsoever.

The scores here take the physical reading (1962 → 5, 1983 → 12) on the grounds
that the correction *window* was wide open even though no one was correcting.
December 1991 is worse: it cannot score 20–39 at all, because that band requires
declining emissions, so it lands at 42 despite being the moment the architecture
was being built.

**Fixed.** The bands are rewritten as disjunctions that hold across eras — each
now admits either a pre-institutional case or a declining-emissions case — and
the rubric carries a `pre_institutional` scoring convention:

> Where a risk is not yet legible, score on physical proximity to the threshold
> alone and do not penalise the absence of correction machinery. The exemption
> covers ignorance, never neglect: once the risk *is* legible, missing
> correction machinery scores in full.

December 1991 now scores **30** rather than 42, landing in the newly-legible
band where it belongs, and it is that band's anchor. It is the only calibration
score the fix moved. The 1991 headline falls 18.6 → 16.9.

## Finding 3 — the AI bands assumed the technology exists *(fixed)*

Every date before 2016 scores 0, which is right, but the 0–19 band describes a
*well-governed AI world* — binding governance, guaranteed evaluation access,
many independent frontier actors — not a world without AI. A 1962 reading of 0
is therefore correct by accident rather than by the rubric.

**Fixed.** A `not_yet_a_factor` convention now sits alongside the bands:

> Score 0 where the domain does not yet exist at a scale capable of affecting
> any of its sub-indices. This is distinct from the 0–19 band, which describes a
> well-governed transition. A 0 from absence and a 5 from good governance are
> different facts about the world, and a reading must record which one it means.

Such readings carry `band: null` in the data, and `tools/score.py` rejects a
null band with any score other than 0 — so the convention is enforced rather
than merely documented. The 0–19 band now says explicitly that it describes a
*governed* transition, not an absent one.

## Finding 4 — the democracy dial's historical baseline was implicit *(fixed)*

The bands were written from a post-1965 US baseline. Applied honestly to October
1962 they produce **48**, not the 0–19 that "routine adversarial politics"
implies — because the franchise was denied to a large population by law and
violence, and an electoral system that does not transmit a population's
preference is precisely what the dial measures.

The score itself was right and stands. What was wrong was that the rubric left
this implicit, so an honest application produced a result the document hadn't
prepared anyone for.

**Fixed.** The dial now carries an explicit scope note, and the 0–19 band
requires a universal effective franchise in its own text:

> It measures the **effective** franchise and effective constraint on office,
> not the formal existence of either, and sets no era as a default-healthy
> baseline. A state holding regular elections while denying the franchise to a
> substantial population by law, administration or violence cannot reach 0–39,
> whatever its formal institutions.

So: **this dial does not treat the mid-century United States as healthy**, and
1962 scores worse on it than 2016. Said in the rubric, not discovered by a
critic.

## Two things that went right

**The scale converged independently.** December 1991 came out at 18.6, the
lowest in the set — matching the original clock's furthest-ever setting of 17
minutes in the same month, reached by an entirely different method.

**The top band stayed rare.** 80–100 is reached by one dial, nuclear, on two
dates. No other dial has ever touched it in the calibration set. A scale whose
extremes are nearly empty is a scale with room left — which is the specific
thing the original lost.

## Caveats

Scored with hindsight about facts, but scoring each situation as it stood in
that month. Nothing was machine-ingested; these are hand readings against the
public historical record, and they carry the biases of a single scorer, which is
what the [adversarial reviewer](method.md#integrity-rules) is for.

The annual 2015–2026 series is **not** included — that is Phase 2 backfill, and
its recent end falls past the point where it can be scored without primary-source
checking.
