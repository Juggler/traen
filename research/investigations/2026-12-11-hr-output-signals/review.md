# Review: 2026-12-11-hr-output-signals

Reviewer: a fresh general-purpose subagent on Opus running the `research-reviewer` body (session
`research/sessions/2026-12-11-pilot.md`), 2026-12-11. Read in the prescribed order: `research/README.md`, the claim,
`prereg.md` and the ledger, the code, outputs and private logs, then `log.md`, `finding.md` and `README.md`. No
traen tool was called; every number below comes from the private exports the researcher saved, or from the public
cyclist's cached archive.

## Verdict

**unsupported.** The literal claim reproduces: neither preregistered test met its rule, and H2's verdict survives the
data fix below. But as a negative result it is not earned. The confirmatory design had about a 30 % chance of
"supported" even if the intercept model with traen's k were exactly true. The observed H1 ratio (1.145) is the modal
outcome under that model and lies above the ratio model's 95th percentile. On the held-out year, the out-of-sample
HR-speed slope is about half the slope the EF ratio implies, and its interval excludes the ratio's slope. H2's
"refuted" comes from comparing NP's ratio with a mean-power intercept: with the output measure held equal on NP, the
intercept level is ahead (1.11, 0.99-1.23). The data are inconclusive on the practical margin and lean toward the
intercept-aware level, not away from it.

## Scores

| Dimension | Score | Reason |
|---|---|---|
| Scientific validity | 1 | It reproduces exactly and follows the frozen plan. But the plan cannot support a negative: about 30 % power for its own margin; H2 confounds the output measure with the model form; H2's summariser reads 1 s streams as 5 s, though that does not change H2's verdict. |
| Originality | 2 | The ratio-with-an-intercept critique (Tanner 1949, Curran-Everett 2013) and the intercept-aware HR-speed index (Vesterinen 2014) are known. The twist is new to this setting: a held-out, prequential comparison of traen's two readings against a naive baseline. My search found no prior case of it. |
| Strength of evidence | 1 | The data are held out, but on both data sets the interval contains both "no gain" and the 1.15 margin. The design could not tell "no practical gain" from "a gain at the margin", and the replication on the cyclist is confounded. |
| Practical significance | 2 | Taken at face value, the negative would wrongly weaken the case for HR at pace (D235). The pre-specified detection bands would refine a number traen shows. |
| Robustness and generalisability | 1 | The "not supported" outcome held under every perturbation I tried, the smallest Holm p being 0.054. The direction did not hold: H1's ratio moves across the margin (1.05 to 1.23) under harmless choices, and the sign of H2's d reverses once the two sides use the same output measure. |
| Feasibility of further investigation | 3 | A clear next test exists. Freeze an equivalence-style test (the out-of-sample slope, or the ratio with the output gap as moderator, sized by a power analysis) on new runs. Run the like-for-like ride test on other OpenData riders. Both are cheap, but they wait for new data or for the OSF host to be allowed. |

## The audit

**Time and leakage.** The ledger holds one prereg (sha256 aa51dc32…, which matches `prereg.md` today) and two
confirm lines, H1 and H2, run once each, with no reruns, amendments or redactions for this investigation. Both
confirmatory scripts were last modified before the freeze (21:32 and 21:33 against 21:34:36). Re-run directly, both
reproduce their logs line for line.

- H1: the owner's held-out export was written 35 s after the freeze. `runs_confirm.csv` is exactly the 18 exploration
  runs from 2025-11-01 plus the 100 held-out runs.
- H2: the cyclist's held-out summary was written about 3 minutes before the freeze, so it was in hand before the plan.
  `log.md` says it was not read. None of the pre-freeze outputs touches it, and b and the NP band are computed from
  the exploration rides by code. I judge the leakage risk low.
- The anchors that set k come from inside the held-out year. They therefore look ahead for the 2025 exploration and
  for the held-out targets before the anchors' day. Look-ahead can only flatter the intercept level, so it cannot
  manufacture a negative.

**The plan.** The confirmatory analysis is the frozen one. Its forking paths before the freeze were narrow: seven
candidate questions were written down and one was chosen; the exploratory prequential runs v1 and v2 share the same
primary. The hypothesis was chosen for its large exploratory effect (1.51), so some shrinkage was expected. The
real flaw is in the frozen plan itself, and the log admits it (21:36): H2's primary compares NP/HR with HR − b·AP,
which changes the output measure and the model form at once.

**Baselines.** traen's EF level and the naive median HR are both present. The EF had a fair chance:

- On its own trend band it does worse (secondary, 1.34).
- On a common speed basis the result is unchanged (1.14).
- A k fitted on the exploration runs alone, in place of traen's anchors, gives the same result (RMSE ratio EF/fitted
  1.144) and errors equal to the anchors' (ratio 1.001, interval 0.98-1.02).

**Alternative explanations.**

- *A device change between exploration and confirmation.* The stored EF is grade-adjusted on none of the runs before
  2025, on 28 of 139 in 2025, and on all 100 held-out runs. The researcher's same-basis secondary (1.14) rules it out
  as the cause of the shrinkage.
- *A narrower output mix in the held-out year.* The researcher proposed this post hoc. My simulation (below) accounts
  for the whole drop from 1.51 to 1.145 with it, and needs no change in the HR-speed relation.
- *Season.* Targets before the anchors' day give 1.07 (n 20) and the rest give 1.23 (n 36). This is not resolvable
  with these data, and in both subperiods the out-of-sample slope is about half the ratio's.
- *Selection of sessions.* 56 of the held-out year's 59 eligible easy strap runs became targets, so the target rule
  selects little.

**Uncertainty.** The intervals use moving blocks of n^(1/3) = 4 targets. The predictor windows overlap for 56 days,
so errors correlate over more than 4 targets. With blocks of 8 and 12, the interval for 1.145 becomes 0.995-1.375 and
1.024-1.383, and the one-sided p becomes 0.054 and 0.122. The verdict does not move. Neither data set's interval
excludes the practical margin, and that, not the point estimate, decides whether a negative is earned.

**Robustness (H1's primary ratio, EF/HR − k·v).**

| Variant | Ratio | One-sided p |
|---|---|---|
| Lookback 28 days | 1.195 | 0.099 |
| Lookback 42 days | 1.154 | 0.041 |
| Lookback 84 days | 1.162 | 0.027 |
| At least 5 predictor runs | 1.154 | 0.0498 |
| Mean absolute error in place of RMSE | 1.144 | |
| The three largest \|d\| dropped | 1.051 | 0.26 |
| Targets from the anchors' day (the prereg's own secondary) | 1.232 (1.07-1.43) | 0.051 |

The estimate crosses the margin under choices that should not matter, and none of the variants reaches Holm
p < 0.05.

**Scope.** The finding claims nothing for a population, which is right.

- The cyclist's held-out rides are from 2014-2015, not 2013-2015 (`finding.md` line 7, `README.md` line 24,
  `log.md` line 102).
- `finding.md` line 8 says the EF level "never predicted a session's HR better than ignoring output". In fact naive/EF
  is 1.035 and 1.005 on held-out data and 0.995 and 1.10 in exploration, so the EF level was nominally ahead in three
  of the four sets. "Not detectably better, every interval including 1", as `README.md` puts it, is the accurate
  wording.

## The data fix (H2)

`gc_summarise.py` assumes 5 s samples, as the lab's README and the session brief state. The archive's 413 qualifying
rides are mostly sampled at 1 s (344 at 1 s, 53 at 1.26 s, 14 at 1.01-1.02 s, 2 at 5 s). Two things follow:

- Every ride's minutes are five times its length, and 14 rides shorter than 30 real minutes pass the 30-minute floor.
- The "NP" is a 6-second rolling mean's fourth-power mean. Its median is 7.9 % above GoldenCheetah's own
  `coggan_np`, with correlation 0.966, and the median variability index is 1.26 against 1.16. A 30 s time-based
  window matches GoldenCheetah within 0.1 %, with correlation 1.000.

Re-summarised correctly (`review/gc_recheck.py`, which first reproduces the confirm log's figures, to rounding, from
its own summaries):

| Comparison (64 targets) | Ratio | Mean d | One-sided p |
|---|---|---|---|
| H2's primary as designed | 1.016 (0.87-1.18) | −0.08 bpm | 0.55 |
| Ratio on mean power against the intercept on mean power | 1.28 (1.14-1.44) | | |

H2's primary is still refuted under the rule. GoldenCheetah's own NP gives the same results to two decimals. The
README's "Data" section and the agenda item "(e) the public cyclist's 5-s streams" carry the same error.

## My own tests

Code: `review/h1_attack.py`, `review/h1_power_explore.py` and `review/gc_recheck.py`. The outputs are in the private
folder, under `review/`.

**1. The out-of-sample slope (H1).** For each held-out target, I took its HR's departure from the median HR of its
56-day predictor runs and regressed it on its speed's departure from their median speed, through the origin, with a
block bootstrap interval. This tests the hypothesis's mechanism directly, and it does not depend on the RMSE margin.

| Data | Slope as a share of the EF ratio's implied slope (1 / EF level) |
|---|---|
| Held-out year | 0.52 (0.27-0.77) |
| Held-out year, blocks of 8 | 0.52 (0.25-0.75) |
| Before the anchors' day | 0.53 |
| From the anchors' day | 0.51 |
| Exploration 2025 | 0.48 (0.40-0.56) |

The slope's interval contains traen's k in the held-out year; in the 2025 exploration it sat just below k. HR
therefore rises with speed at about half the rate a line through the origin implies: the intercept argument holds on
held-out data. This also explains why EF ties
naive, since each is off by about the same slope.

**2. The design's power (H1).** I built synthetic HR on the held-out runs' own dates, speeds and predictor windows,
with both readings on raw speed so that only the model form differs. The level L(t) is a 57-day centred median of the
observed HR − k·v, and the noise is normal with the observed short-lag session SD. Each of 400 draws per scenario
runs the confirmatory comparison and the prereg's decision rule. Holm against H2's p of 0.59 makes "supported" need
p < 0.025 and a ratio ≥ 1.15.

| Truth | Median ratio (P5-P95) | Supported | Undecided | Refuted |
|---|---|---|---|---|
| Intercept model, slope k | 1.160 (1.02-1.30) | 0.30 | 0.65 | 0.05 |
| Slope 0.7 k | 1.283 | 0.82 | | |
| Slope 1.3 k | 1.010 | 0.02 | | 0.51 |
| Ratio model (HR ∝ speed) | 0.898 (0.81-1.005) | 0.00 | 0.05 | 0.95 |

The same simulation on the 2025 exploration targets gives 1.555 (1.38-1.73) under slope k, against the observed
1.511, and 0.776 under the ratio model. So the drop from 1.51 to 1.145 is what the intercept model predicts for the
held-out year's narrower output spread and fewer runs. "Undecided" was the expected outcome if the hypothesis is
true; it is not evidence against it.

**3. The like-for-like ride comparison (H2).** This is the test the log names and set aside: HR − b·NP against NP/HR,
with b fitted on NP over the exploration rides exactly as gc_prequential.py fits b on mean power.

| Data | Ratio | Mean d | One-sided p |
|---|---|---|---|
| Corrected (64 targets) | 1.11 (0.99-1.23) | +0.55 bpm | 0.066 |
| As-run data (80 targets) | 1.115 (1.03-1.20) | +0.70 bpm | 0.031 |

With the output measure held equal, the sign of H2's result reverses. It does not reach the margin.

These are post hoc looks at spent held-out data. They claim nothing new; they show what the confirmatory result can
and cannot mean.

## Novelty search

**PubMed queries:**

1. "heart rate running speed index field monitoring"
2. "heart rate power relationship cycling field data fitness monitoring" (no hits)
3. "submaximal heart rate fixed speed training monitoring runners"
4. "heart rate power ratio cycling efficiency index"
5. "heart rate running speed relationship monitoring fitness Lamberts OR Vesterinen OR Nuuttila"
6. "\"cardiac cost\" running speed heart rate"
7. "heart rate prediction power output cycling model field"
8. "heart rate running speed index training adaptation"
9. "ratio index regression intercept physiology fallacy normalization" (no hits)

**Web queries:**

1. "efficiency factor heart rate ratio intercept bias speed per heartbeat"
2. "heart rate to speed ratio versus regression intercept running fitness monitoring wearable field data
   out-of-sample"
3. "\"heart rate-running speed index\" OR \"HR-speed index\" validity monitoring runners intercept"
4. "cycling power to heart rate ratio efficiency factor validity field monitoring regression heart rate power
   relationship fitness study"
5. "ratio standard fallacy intercept … Tanner 1949 Kronmal 1993 Curran-Everett 2013"

One page could not be read: a Thieme abstract blocked the fetch.

**Closest prior work:**

- Vesterinen et al. 2014 (PMID 24345970, doi:10.1519/JSC.0000000000000349): the intercept-aware HR-running speed index
  that traen's reading adapts, validated against changes in performance and not compared with a ratio.
- Nuuttila et al. 2021, 2022 and 2024 (PMIDs 33804541, 35975912 and 38956784; doi:10.3390/ijerph18052401,
  10.1249/MSS.0000000000002968, 10.1002/ejsc.12115): the index used for monitoring and for individualising training,
  with cut-offs chosen in-sample.
- Schimpchen, Correia and Meyer's systematic review (Int J Sports Med 2023, PMC9940993): HR at a standardised
  submaximal speed tracks fitness, r 0.51-0.88. There is no comparison of a ratio with an intercept-aware index.
- Billat et al., Front Psychol 2019 (PMID 32140116, doi:10.3389/fpsyg.2019.03026): "cardiac cost", HR over speed,
  which is the ratio form without an intercept.
- Alda-Blanco et al. 2026 (PMID 41734090, doi:10.1123/ijspp.2025-0464): the slope and the intercept of the VO2-power
  line both change with training.
- The ratio-fallacy literature: Tanner 1949 (PMID 18133122), Kronmal 1993 (JRSS A 156:379) and Curran-Everett 2013.

Like the researcher, I found nothing that compares a speed/HR ratio with an intercept-aware level out of sample on
field sessions. "Not found" is not "novel". The idea is old, and its application here is careful engineering.

## Data rules

The slips below are listed by file and line, without repeating them, for the principal to redact.

- A date tied to the athlete's threshold record. It is the day traen first holds his threshold speed, which the lab
  README asks to be named by its rule. It appears at:
  - `prereg.md` lines 35 and 63 (the plan is frozen, so this needs `redact`)
  - `finding.md` line 60
  - `log.md` lines 51 and 115
  - `explore_variogram.py` line 29
  - the ledger's line 5 (H1's confirm command)

  The same date already appears in `science/evidence.md`, E-S219, outside this investigation.
- `log.md` line 79 gives a bpm figure that is 5 % of the athlete's median easy-run HR, so that HR can be derived
  from it.
- The ledger's lines 5 and 6 carry the private folder's absolute path. That is not personal, but the README asks for
  commands free of local paths.
- Borderline, for the principal's judgement: `log.md` line 65 and `explore_checks.py` lines 50-51 name the months of
  the athlete's wrist-sensor and strap use. That is equipment, not a value.

This review reports ratios, shares, probabilities, counts and differences only. It leaves out the k-to-ratio-slope
ratio and the fitted k, because together with E-S219's published k they would let the athlete's EF be computed.

## What would change the verdict

- **To `negative-confirmed`:** a plan frozen before new data and sized by a power analysis whose interval then excludes
  the practical margin. That could be an equivalence bound on the out-of-sample slope or on the ratio, with the output
  gap named as the moderator. A like-for-like ride test (HR − b·NP against NP/HR) failing on independent riders would
  also count.
- **To `refuted`:** a frozen, powered test on new data in which the intercept level beats EF by ≥ 1.15 with Holm
  p < 0.05.
- **To `survives-with-reservations`:** the finding restated as "inconclusive: the preregistered test was underpowered
  at the held-out year's output spread", with H2 marked as confounded, the summariser fixed and the "never better"
  wording corrected.
