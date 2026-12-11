# Review: 2026-12-11-load-model-assumptions

Reviewer: the `research-reviewer` definition's body, run as a general-purpose agent (the pilot's deviation), 2026-12-11.
Read in the definition's order: `research/README.md`; the claim; `prereg.md` and ledger lines 1-3; the three scripts,
the private folder's file times and both confirmatory logs, re-running both scripts; then `log.md`, `finding.md` and
`README.md`. No model-API spend.

## Verdict

**unsupported.** The held-out number reproduces exactly and survived every perturbation I tried: traen's stored HR load
is a median 0.935 (0.888-0.978) of the pace load on the 41 held-out runs, and was 0.929 on the 36 exploration runs. The
claim's conclusion is not earned, though: "the assumption that the measured bases are one scale survives for this
athlete's runs" is the outcome the frozen decision rule calls *undecided at 10 %* (the interval reaches below 0.90).
And the ratio is not one factor. It rises with the run's duration (my test, below): about 0.88 on the shortest third of
runs and about 0.965 on the rest. What the data earn is the preregistered H2: on this athlete's easy outdoor runs, under
one anchor test, the HR load sits a systematic ~7 % below the pace load. A claim restated that way, with its duration
dependence and its scope, would earn survives-with-reservations.

## Scores

| Dimension | Score | Reason |
|---|---|---|
| Scientific validity | 2 | The primary statistic is sound, frozen, run once and reproduced byte for byte. The conclusion drawn from it exceeds the frozen rule, and the researcher left the structural alternative (a ratio that depends on the run) untested; my test found it. |
| Originality | 1 | That HR-based and output-based loads differ on the same session, and differ by the session's length and structure (HR lag, drift), is practitioner knowledge. This is an n = 1 measurement of traen's own two formulas: new to this setting, without a twist. |
| Strength of evidence | 2 | Held out in time; one athlete, one anchor test, homogeneous easy runs; the interval straddles the practical margin. |
| Practical significance | 2 | It would refine numbers traen shows: the run gap band's centre (every out-of-band reading falls below it) and the size of a load step at an instrument change (about 1-2 % of CTL). No coaching decision changes. |
| Robustness and generalisability | 2 | The median holds across the two windows, block lengths, seeds, sensors, flags and months. It does not hold across run durations, and nothing tests interval, long, treadmill or trail runs, or a second athlete. |
| Feasibility of further investigation | 3 | Cheap tests exist. One is the same comparison with preregistered duration and intensity terms once the runs vary more. Another is a counterfactual pace load for the 680 runs scored on HR before the switch, from their stored average speed against the test's threshold pace and an average-HR load on the test's LTHR; that also sizes the step at the switch. |

## Attacks

### Time and leakage: nothing found

- **Ledger.** The prereg was frozen at 21:31:04Z, and its hash `57fb8eaf…` still matches the file. Confirm `runs` ran at
  21:31:21Z and confirm `gc` at 21:31:28Z. There are no reruns, redactions or amendments.
- **Private folder file times.**
  - 21:25:50: the exploration export. It holds 36 runs, all dated before the split (checked).
  - 21:28:15 and 21:28:18: `gc_loads.py`, then `work/gc_explore.csv`.
  - 21:30:13: `prereg.md`.
  - 21:30:39: both confirm scripts. This is before the freeze, so the scripts that ran are the ones written with the
    plan, though the ledger hashes only the plan.
  - 21:30:48: `work/gc_explore_check.csv`, a dry run on exploration only (byte-identical to the exploration output).
  - 21:31:20: the held-out run export. That is 16 s after the freeze and within a second of the confirm run's start.
  - `work/gc_heldout.csv` was written by the confirm run itself.

  No held-out file predates the freeze. File times cannot show a held-out query read in context before the freeze and
  written to disk after it, but nothing points to one. The export holds only the six columns the script reads, which
  is what a query written for the confirm run would fetch, and 16 s is about the time one query and one write take.
- **Rides.** The public archive was extracted whole (every year) before the freeze. The anchor rule "at least five
  best-20-min pairs" admits a held-out year with exactly five pairs, whose LTHR estimate sits implausibly low against
  that year's HRmax. Five is also the natural cut that drops the exploration's two-ride year, so I cannot call it
  tuned. The log says the held-out ride counts were read from the summary before the freeze: those are counts, not
  outcomes.

### The plan

- **The confirmatory analyses are the frozen ones.** `runs` is the median with a moving-block bootstrap (block
  n^(1/3), 2,000 draws, seed 0). `gc` is OLS with month-clustered errors and Holm over its two primaries. That makes
  three primary tests in all, and the claim rests on one. The confirm runs have no forking paths.
- **The forking path that matters runs the other way.** `log.md` states A1's falsifier as "a median ratio near 1 with
  no duration or intensity slope". The runs' confirmatory plan dropped the slope test because the exploration runs were
  homogeneous. The held-out runs were more varied (the log says so), and there the slope shows (my test).
- **The claim departs from the frozen decision rule.** `prereg.md` says an interval inside 0.90-1.10 means "A1 survives
  at the level", and one that straddles 0.90 means "undecided at 10 %". The interval is 0.888-0.978.
  - `finding.md` reports "undecided" under "What it rests on", but its Claim, its title and the README's summary say
    the assumption "survives".
  - "Agree at the median to within about 2-11 %" describes an interval that excludes agreement: the HR load is 2-11 %
    *below* the pace load.

### Baselines

- **The baseline is right.** It is traen's design: ratio 1, no structure, with the 10 % instrument margin. An
  agreement question needs no naive model besides that.
- **A load-weighted ratio is the more relevant summary for a load sum.** Summed HR load over summed pace load on the
  held-out runs is 0.948. That is closer to 1 than the median, because longer runs carry more load and a higher ratio
  (below).

### Alternative explanations

| Explanation | What I checked | Result |
|---|---|---|
| Anchors drifting | The thresholds table, structure only | One LTHR value and one threshold-pace value through both windows. The pace anchor changed status to stale with its value unchanged, and scored every run. No anchor drift. |
| HR sensor change (wrist optical to chest strap, mostly inside the exploration window) | Median ratio by sensor | 0.901 wrist (n 16) against 0.939 chest (n 61), Mann-Whitney p 0.13. Held-out chest-strap runs alone: 0.937 (0.888-0.997). The sensor is not why the median is low. But 5 of the 11 out-of-band readings come from the 16 wrist runs (Fisher p 0.044, post hoc). |
| Temperature and season | The researcher's held-out Spearman; my fit on all 77 runs with intensity and duration | Held out: -0.27 (p 0.09). All runs: ×0.953 per 10 °C (p 0.019). The ratio is higher on colder runs, opposite to the heat-drift expectation. Post hoc; a season or conditions effect, not a fixed scale. |
| Time since the anchor test | Spearman | +0.02 in exploration, +0.16 held out, +0.11 on all runs (p 0.37). No drift. |
| Recording flags | Held-out runs with no flag | 0.939 (0.891-0.991). |
| Pace formula | The stored pace load against hours × intensity_ratio² × 100 | 17 of 77 stored loads lie more than 3 % above it and none below, and the excess rises with climb per km (Spearman 0.70). That fits traen scoring those runs on Garmin's grade-adjusted speed (`_run_pace_speed`). The claim's formula leaves it out; the log names it. The duration result holds on the plain-speed formula (+0.08, p 0.03). |
| Run duration | My main test | The ratio rises with duration (below). |

### Uncertainty

- **Autocorrelation.** The held-out log ratio has lag-1 autocorrelation -0.12, so the effective n is 41.
- **Other interval choices.** Block lengths 1-8 give lower bounds of 0.886-0.920 and upper bounds of 0.978-0.991.
  Twenty seeds give 0.888 for the lower bound and 0.978-0.991 for the upper. The order-statistic interval, which
  assumes independent runs, is 0.886-0.983.
- **The 10 % call.** 7.8 % of bootstrap medians fall below 0.90. The interval is honest, and the call is genuinely
  undecided.

### Robustness

- **Across windows and months the median holds.** Exploration 0.929 against held-out 0.935 (Mann-Whitney p 0.61).
  Leaving one month out of the held-out window gives 0.924-0.949. The robust SD of the log ratio is 0.10-0.12.
- **Across durations it does not.** Split into thirds of all 77 runs by duration, the median is 0.883 for the shortest
  23, 0.967 for the middle 29 and 0.963 for the longest 25 (Kruskal-Wallis p 0.035). A basis change moves a short run
  by more than the 10 % margin and a longer one by less.
- **Untested by anyone:** interval sessions, long runs, treadmill and trail runs, another athlete.

### Scope

- **The data.** n = 1, one anchor test. The 77 runs are all outdoor, all fully recorded and mostly easy, and every
  run since the switch has been scored on pace. The finding says most of this.
- **Missing: the switch itself.** The pace-scored runs are on average much shorter than the 680 runs scored on HR
  before the switch. By the duration dependence, the median measured here is not the ratio at that switch, and the
  finding agrees the step was not measured.
- **The practical reading.** Every run after the switch is on pace and nearly every one before it is on HR (a handful
  fall back to duration). So no 42-day window mixes the two run bases except around the switch: "about 2 % of CTL" is
  the size of a step in the long trend, not a property of today's CTL.

### Rides (C1)

- **Reproduced exactly**, with a byte-identical CSV. The frozen rule says undecided, and I agree.
- **The per-year anchors are weak.** On the same rides, the recomputed published-model TRIMP against GoldenCheetah's
  own TRIMP(100) has a median of 0.98 in exploration (the figure `finding.md` quotes), but 0.73-1.18 year by year.
  Held out it is 1.39, and 1.08-2.68 year by year.
- **The exploratory ride structure did not replicate.** I refit with a fixed effect per anchor year, which absorbs a
  year's anchor error:
  - Held out, R² rises from 0.05 to 0.50, but VI stays null (-0.02, -1.44 to 1.41) and so does log-hours (-0.13, -0.44
    to 0.18).
  - In exploration both stay strong (VI -1.31, p 1e-7; log-hours +0.20, p 0.004).
- **Reading.** The held-out anchors were too noisy for the test to say much, so "not decided" is right. `finding.md`'s
  "reproduces GoldenCheetah's own figures" holds for the exploration window's median only.

## My own test

**Code.** `review/attack_runs.py` (sections 1-5), `review/attack_duration.py` (the duration result's robustness) and
`review/attack_gc.py` (rides with a fixed effect per anchor year). Each takes the private data as an argument and prints
statistics only.

**Data.** One `query_training_data` read of all 77 pace-scored runs. Its rows match the researcher's two exports
(identical dates and loads, checked). It is saved in the private folder's `review/`, with the three logs.

**Hypothesis aimed at the claim.** One scale means the HR load is proportional to the pace load whatever the run. If
log(hr_load / load) depends on the run's duration or intensity, the median is a property of this athlete's mix of runs,
not a conversion factor.

**Results.** The model is log(hr_load / load) ~ log(intensity ratio) + log(hours), with Newey-West errors (3 lags).

| Window | Log-hours coefficient | Robustness checks |
|---|---|---|
| Held out (41 runs) | +0.11 (+0.03 to +0.19), p 0.006; inter-quartile contrast ×1.08 (1.02-1.14); R² 0.23 | Spearman with duration +0.35 (p 0.024). Huber fit +0.10 (p 0.03). Leave-one-run-out +0.10 to +0.13. Chest strap only +0.11 (p 0.012). With temperature +0.10 (p 0.024). |
| All 77 runs | +0.11 (+0.04 to +0.18), p 0.003; contrast ×1.05 (1.02-1.09); across the observed range of durations the fit implies ×1.18 | Huber p 0.026. Chest strap only p 0.004. With temperature p 0.019. |
| Exploration (36 runs) | +0.07, p 0.24: same sign, not significant | On chest-strap runs alone +0.18 (p 0.010, n 25). |

- **Intensity has no consistent sign:** +0.07 in exploration, -0.94 held out (p 0.055), -0.18 on all runs. The medians
  by intensity third fall (0.973, 0.935, 0.887; p 0.26), but the narrow intensity range cannot settle it.
  - Regressing a ratio on a term of its own denominator couples the two. Without the coupling, the log-log slope of HR
    load per hour on pace load per hour (all runs) is 0.90 (0.60-1.20) by OLS and 1.34 (1.15-1.54) by reduced major
    axis. The two bracket the slope of 1 that one scale implies.
- **Reading.** The duration dependence runs the way two known mechanisms predict:
  - HR on-kinetics: a short run spends a larger share of its time at a low, still-rising heart rate.
  - Cardiovascular drift: heart rate rises at constant pace over a longer run.

  It is a structural difference between a per-second exponential HR weighting and an average-speed square, and the
  claim's "one scale" sets it aside.
- **Multiplicity.** I made about a dozen structural looks. The held-out duration result survives Bonferroni over six
  primary looks (0.006 × 6 = 0.035) and every robustness variant. It is still a reviewer's post-hoc result, and it needs
  its own preregistered test.

## Novelty search

**PubMed** (`mcp__PubMed__search_articles`), 2026-12-11:

| # | Query | Hits | What they hold |
|---|---|---|---|
| 1 | "training impulse training stress score running agreement" | 0 | |
| 2 | "TRIMP rTSS runners" | 1 | Wallace, Slattery, Coutts 2014, Eur J Appl Physiol, doi:10.1007/s00421-013-2745-1: rTSS, sRPE and TRIMP as model inputs in 7 runners; not a same-session scale comparison. |
| 3 | "internal external training load ratio runners heart rate speed" | 1 | Staunton et al. 2027, Eur J Sport Sci, doi:10.1002/ejsc.70302: at constant speed over 90 min, HR and VO2 drift up; at constant HR, speed falls. |
| 4 | "training impulse power training stress score comparison cyclists" | 1 | van Erp, Sanders, de Koning 2020, IJSPP, doi:10.1123/ijspp.2019-0320: descriptive TSS and TRIMP. |
| 5 | "training load quantification methods agreement endurance heart rate external load" | 0 | |
| 6 | "TRIMP training stress score correlation" | 4 | Among them de Groot et al. 2018, J Rehabil Med, doi:10.2340/16501977-2316 (internal against external handcycling load, r 0.81-0.85 pooled, 0.48-0.99 by individual) and Gallo et al. 2023, Biol Sport, doi:10.5114/biolsport.2023.114284. |
| 7 | "cardiovascular drift running heart rate" | 14 (8 read) | Wingo, Stone, Ng 2020, MSSE, doi:10.1249/MSS.0000000000002324 (HR +17-19 % between minutes 15 and 45 at fixed intensity in heat); Papini, Bonomi, Sartor 2024, Front Physiol, doi:10.3389/fphys.2024.1358785 (HR-drift correction in a TRIMP-like computation). |
| 8 | "Sanders TSS iTRIMP ratio professional cyclists" | 1 | Sanders et al. 2018, J Sports Sci, doi:10.1080/02640414.2017.1388669: the TSS:iTRIMP ratio as a monitoring signal. |
| 9 | "heart rate kinetics onset exercise training impulse underestimation short sessions" | 0 | |
| 10 | "heart rate based training load external load runners agreement session" | 0 | |

**Web** (WebSearch, then WebFetch on the hits named):

| Query | What it found |
|---|---|
| "hrTSS vs rTSS same run comparison difference heart rate stress score pace" | TrainingPeaks' TSS-vs-hrTSS article; Slowtwitch threads. |
| "intervals.icu HRSS pace load difference same activity which load to use running" | Two intervals.icu forum threads. "Running load threshold intervals vs easy runs": one user's same-run table puts HR load at about half the pace load on easy runs and nearer it on intervals, with no consensus. "Comparing power HR pace load per activity": HR load is usually below pace load and diverges on intervals, hills and treadmills; a chronic mismatch is read as a threshold to re-test. |
| "Bland-Altman agreement heart rate TRIMP versus speed-based training stress score runners same sessions" | No same-session agreement study among the hits read. One Sports Medicine Open article failed to load. |
| "HRSS heart rate stress score Elevate TRIMP normalized one hour at lactate threshold heart rate 100 compared with TSS" | A practitioner article (ctyeh.com, unsourced table): the HR-based score is lower on intervals (lag) and higher on long and hot sessions (drift). |

**Closest prior work:**

- practitioner reports that HR- and output-based loads on the same session diverge systematically, by session type and
  length;
- the physiology of HR kinetics and cardiovascular drift;
- Sanders 2018, for an external:internal load ratio used as a signal.

I found no peer-reviewed same-session agreement study of an LTHR-normalised TRIMP against average-speed rTSS. "Not
found" is not "novel". The finding is engineering: a measurement of traen's own formulas on one athlete.

## Data rules

Slips, each a date tied to the athlete's threshold test or anchors, listed here without repeating them:

- `prereg.md` line 70: the test's exact date. The file is frozen, so this needs `python -m research.lab redact`.
- `confirm_runs.py` line 25: the same date as a constant. The README asks a script to find such a date by rule in the
  private data, for example the first day a run was scored on pace.
- `finding.md` lines 14, 52 and 54: the test's month, and the month since which the pace anchor has been stale.
- `log.md` lines 31-34, 69-70 and 73: the test's month, the month the anchor went stale, and the periods each sport's
  instrument and anchor applied.
- `README.md` line 23: the exploration window named by months that start at the test's month.

Not athlete data, but against the README's ledger rule: ledger lines 2 and 3 record the private folder's absolute path
in the confirm commands. They were written before `public_command` existed in the lab's tooling.

My own files carry no athlete values: the scripts take the split day as an argument and find the anchor day by rule.

## What would change the verdict

- **To survives-with-reservations:** restate the claim as the frozen rule reads it. H2 is supported: the HR load sits a
  median ~7 % below the pace load, and whether that is within 10 % is undecided. Scope it to this athlete's short and
  medium easy outdoor runs under one anchor test, and state the duration dependence.
- **To survives:** a fresh held-out stretch, after the next protocol test and holding long and interval runs, whose
  median interval lies inside 0.90-1.10 and whose preregistered duration and intensity contrasts stay inside
  0.95-1.05.
- **To refuted:** that stretch's interval wholly below 0.90, or a preregistered duration effect confirming that a basis
  change moves runs of ordinary length by more than 10 %.
