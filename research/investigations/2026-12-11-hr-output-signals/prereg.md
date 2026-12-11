# Preregistration

Frozen with `python -m research.lab register <id>` before any confirmatory analysis; never edited after.
A change of plan is a new file (`prereg-amendment-1.md`), registered on its own, saying what changed and why.

## Hypothesis

Exercise HR rises with output along a line with a large intercept, so a ratio of output to HR (traen's efficiency
factor, EF) is not constant across the outputs of one athlete's easy sessions. An intercept-aware reading, the
median of HR − slope × output over recent sessions, therefore describes the athlete's HR at a given output better
than the median EF does.

- **H1 (the owner's runs).** Predicting each held-out easy strap run's mean HR from its speed with a level estimated
  on the easy strap runs of the 56 days before it, traen's HR-at-pace level (median of HR − k·v, k from traen's
  anchors, `traen/analytics/hr_at_pace.py`) has a lower error than traen's EF-trend level (median of the stored EF,
  prediction = the speed that EF divides / level, `traen/analytics/efficiency.py`).
- **H2 (another athlete and sport: the public cyclist's rides).** The same with the level median(HR − b·AP), b the
  HR-per-watt slope fitted on the exploration rides, against traen's bike EF level, median(NP / mean HR).

## What would refute it

For each of H1 and H2: the mean paired difference d = |err_EF| − |err_intercept| is ≤ 0, or the RMSE ratio
EF / intercept is below 1.00. Either means the EF level describes the athlete's HR at an output at least as well,
and the intercept argument does not hold in these data.

## Data and split

- **Owner (athlete tier, through `query_training_data`).** Outdoor road runs (`sub_sport` = running, `indoor` = 0,
  not `athlete_flagged`, at least 20 min, with an efficiency factor). Exploration: 2021-04-01 to 2025-12-31 (already
  fetched and analysed, log.md). Held out: every such run from 2026-01-01 to 2026-12-11, fetched only after this
  file is registered, never looked at before the confirmatory run. Targets: held-out runs that are easy
  (`hr_at_pace`'s band, 0.70-0.88 of the threshold speed on raw speed, at least 30 min) on a paired sensor (not
  `wrist_optical`); predictor runs: easy strap runs of the 56 days before the target's day (December 2025 runs serve
  as predictors, never as targets); at least 3. k: traen's formula (LTHR − (28-night median resting HR + 26)) /
  threshold speed, with the anchors in force on 2026-04-15 (the first day traen holds a threshold speed), one k for
  the whole year; the same threshold speed sets the band. Values in the private `data/anchors.csv`.
- **Public cyclist (GoldenCheetah OpenData example athlete, cached zip sha256 9f3b5a86…e409f).** Rides with HR on
  ≥ 80 % and power on > 50 % of samples (`gc_summarise.py`). Exploration: rides before 2013-01-01 (they fix b and
  the cohort's NP band, P10-P90 of exploration rides ≥ 30 min). Held out: rides from 2013-01-01 (100 rides, never
  analysed before the confirmatory run). Targets: held-out cohort rides with at least 3 cohort rides in the 56 days
  before.
- Excluded throughout: indoor, treadmill, track and trail runs (their speed or terrain differs), sessions under
  30 min (traen's floor), wrist-sensor runs (traen's HR at pace leaves them out; a secondary below reads them).

## Baseline

traen's own EF-trend figure is the comparator for each hypothesis (its level is the EF trend's median). The naive
baseline is the median HR of the same predictor sessions, output ignored. traen's HR-at-pace reading is itself
traen's (D235); the claim is about which of traen's two readings is the better instrument, not a new method.

## Analysis

- Scripts: `prequential.py` (H1) and `gc_prequential.py` (H2), in this folder; seed 20261211; the lab's
  `paired_sign_flip_test` (20,000 draws, default block length n^(1/3), one-sided "greater": EF worse) on the
  time-ordered d, and the RMSE ratio with a moving-block bootstrap 95 % interval (5,000 draws).
- Two primary tests (H1, H2), each its own confirmatory run; Holm's correction across their two p-values.
- Pre-specified secondaries, reported and not claimed, no correction: naive against each level; EF against the
  intercept level on the same output basis (runs: HR − k·v on the EF's own speed; rides: EF on mean power); EF on
  its own trend band (0.78-0.88) against HR − k·v on targets in that band; wrist-sensor easy runs' |error| against
  strap runs' (only if at least 6 wrist targets); the short-lag session noise of each run reading and their ratio
  with intervals; the HR-at-pace figure's 95 % noise band at the held-out median run counts and the chance a true
  change of 2, 3, 5 and 8 bpm reads outside it; the run EF trend's ±5 % band in noise SDs and its chance of reading
  a true change of 2, 3 and 5 % outside it; and H1 repeated on targets from 2026-04-15 (the days traen's reading
  exists).
- Commands: H1 `prequential.py <held-out runs csv> anchors.csv 2026-01-01 2026-12-11` (the held-out csv joins the
  exploration file's runs from 2025-11-01 on as predictors); H2 `gc_prequential.py gc_rides_explore.csv
  gc_rides_holdout.csv 2013-01-01 2017-12-31`.

## Decision rule

For each hypothesis: **supported** when the Holm-adjusted p < 0.05 and the RMSE ratio EF / intercept is at least
1.15 (a practical margin: about a quarter less error variance); **refuted** when d ≤ 0 or the RMSE ratio is below
1.00; **undecided** otherwise. The finding claimed is H1 (the owner) with H2 as its replication on another athlete
and sport; if H1 is supported and H2 is not, the claim is individual only.
