# Finding (negative): the Overnight readings did not foretell a steady session's heart-rate cost beyond the training log

## Claim

For one athlete's steady runs and rides in a held-out year (156 sessions), traen's six Overnight readings explained
1.3 % of the variation in the session's heart-rate cost that the training log left unexplained (exact 95 %
interval 0 to 1.7 %; F(6, 142) = 0.31, p 0.93), and sessions on mornings with an Overnight line differed by +0.4 %
(95 % interval -1.2 % to +2.1 %), which the frozen rule reads as no decision-relevant same-day information. The
bound is short partly by chance (at the null's median F the same test bounds at 7.2 %), so the claim is firmest
for resting HR and sleep, whose out-of-sample forecast gain was at most 1.2 % of the log's error; HRV is not
bounded below the 4 % margin, and perceived effort was shown neither way.

**Evidence level:** empirical observation, individual level (one athlete, one wearable ecosystem), retrospective,
preregistered; a bounded negative. Not a population claim and not a causal one.

**Rests on:** `prereg.md` (ledger line 7, sha256 `eab294ff7581c701…`), the one confirmatory run `heldout-2026`
(ledger line 8, exit 0, output log in the private folder, its sha256 in the ledger). Code: `features.py` (outcome
and morning features), `confirm.py` (the frozen analysis), `null_precision.py` (the interval's precision under no
effect, from the degrees of freedom only). Data: the owner's snapshot through `query_training_data`, read
2026-12-11, exploration 2021 to 2025, held out 2026-01-01 to 2026-12-10, every file checked against a second
query's counts and sums (`log.md`).

## What was tested

The decision is the morning's keep, ease or move of the day's session, which traen supports with the Overnight
readings (the Overnight panel, `wellness`, plan_brief's `latest`). A reading can improve that decision only if it
says something about the day's session that the coach does not already know. The outcome is the session's
heart-rate cost: log average HR minus a past-only prediction from the same output and conditions (strata:
raw-speed runs, grade-adjusted runs, power rides; 365-day window; clipped at ±0.15). "What the coach knows" is a
training-log model: the athlete's recent cost level, TSB, the loads of the two days before, a late finish the
evening before, days since the last session, the sport. The readings are scored exactly as traen scores them
(robust z of the night and of the 7-day mean; the HRV trend), and traen's own lines are the second baseline.

## Key numbers (held-out year)

| Measure | Estimate | 95 % interval | Test |
|---|---|---|---|
| H1: six readings, partial R² beyond the log | 0.013 | 0 to 0.017 (exact) | F(6, 142) = 0.31, p 0.93 |
| H3: any-line contrast, heart-rate cost (log units) | +0.0039 | -0.0117 to +0.0206 | 49 of 156 sessions with a line |
| resting HR and sleep, partial R² | 0.004 | 0 to 0.007 | p 0.96 |
| HRV, partial R² | 0.011 | 0 to 0.057 | p 0.43 |
| grade-adjusted runs (95), partial R² | 0.020 | 0 to 0.023 | p 0.94 |
| rides (56), partial R² | 0.049 | 0 to 0.073 | p 0.90 |
| prequential: log over the stratum mean | +9.8 % | | |
| prequential: + six readings over the log | -5.9 % | -11.5 % to -1.0 % | sign-flip p 0.99 |
| prequential: + resting HR and sleep over the log | -1.7 % | -4.9 % to +1.2 % | sign-flip p 0.86 |
| H2: RPE (100 runs), partial R² | 0.075 | 0 to 0.137 | F(6, 89) = 1.20, p 0.31 |
| exact bound at the null's median F (six; RHR and sleep; HRV) | 0.072; 0.063; 0.052 | | 19 % of null samples bound under 0.04 |

Holm-adjusted p: H1 0.93, H2 0.63. Residual lag-1 autocorrelation +0.04. Prequential intervals: moving-block
bootstrap; sign-flip p one-sided for a gain. Decision by the frozen rule: **H1 supported; H2 not shown.**

Baselines: the naive stratum mean (the log model beats it by 9.8 % out of sample) and traen's current method, the
Overnight panel's lines (on 31 % of these sessions' mornings), which did not separate the cost.

## What would refute it

- New data (2027 onward, or another athlete) on which the readings' partial R² reaches 4 % with a Holm-adjusted
  p under 0.05, or the any-line contrast's interval reaches beyond ±2.5 %: the readings are then informative.
- A reasonable variant of the analysis on this year (no clip, a wider intensity band, complete-case HRV, dropping
  any illness days) whose exact upper bound reaches 4 % or more: the verdict is then fragile (undecided), not
  reversed. These variants were not run (log.md).

## Limits

- One athlete, one wearable's own overnight resting HR, sleep and HRV. Individual-level evidence only.
- One outcome: heart-rate cost at a fixed output in steady sessions (intensity ratio 0.65 to 1.00, at least 20
  min). Not interval quality, performance, injury, illness, how the session felt, or the training response of a
  block (the premise of HRV-guided dosing). A reading may matter to a decision through an outcome not tested.
- Conditional on sessions done: a session skipped or moved is absent, and in this year the athlete or his coach
  may already have eased sessions on flagged mornings; the outcome adjusts for output, not for a dropped session.
- Precision: 156 sessions, half what the margin was sized for. The joint bound is short partly because F fell at
  the 6.9th percentile of its null; at this size the design's typical bound is about 7 %. Resting HR and sleep are
  bounded independently by the prequential secondary; HRV only to 5.7 % in-year, and its prequential coefficients
  had about two months of history.
- HRV z's that could not be scored were set to 0; robustness to that and to the clip, the steady filter, the
  conditions window and the recent-level term was not tested on the held-out year.
- RPE: 100 runs, as stored (source and scale not checked run by run); the test can neither show nor exclude an
  association.
- Correlational and retrospective: an absent forecast signal does not show that acting on a reading is useless
  for a reason this test cannot see.

## Closest prior work

From a short PubMed search (2026-12-11; queries and counts in `log.md`; abstracts only) and the plugin's
recovery-readiness theme:

- Govus et al. 2018, PMID 28488913: pre-session wellness and that session's load and s-RPE within athletes;
  trivial associations (one wellness-z unit, +2.3 % player load). The nearest design, the same direction.
- Düking et al. 2021, PMID 34489178: HRV-guided against predefined endurance training, 8 studies, 198
  participants; submaximal physiological parameters g 0.30 (95 % CI 0.03 to 0.56), performance and VO2peak small
  and not significant. It tests a rule over weeks, not same-day information, and is not contradicted here.
- Buchheit 2014, PMID 24578692: submaximal exercise HR as a monitoring marker, read against its error and the
  smallest important change.
- Schaffarczyk & Sperlich 2026, PMID 42724227: the limit of HRV-guided training is the decision framework, not the
  data; this is one value-of-information check of such a framework.
- recovery-readiness.md: a 7-day signal speaks to the block more than to whether today's session goes ahead.

The search found no within-athlete test of whether a morning's readings carry information about that day's
submaximal heart rate beyond the training log; it was short and PubMed only.
