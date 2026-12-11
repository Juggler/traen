# Preregistration

Frozen with `python -m research.lab register <id>` before any confirmatory analysis; never edited after.
A change of plan is a new file (`prereg-amendment-1.md`), registered on its own, saying what changed and why.

The assumption under test (A1 in `log.md`): traen's `load_score` is one scale whatever measured instrument
produced it. Every "measured" basis is normalised so one hour at threshold = 100 (power: (NP/FTP)^2; run pace:
(average or grade-adjusted speed / threshold speed)^2; HR: Banister's TRIMP normalised at LTHR), and CTL, ATL,
TSB, the weekly load and the forecast add them up as if a unit of one were a unit of another. Two confirmatory
analyses, one per instrument pair. Exploration (log.md, 2026-12-11) saw only the windows named "exploration".

## Hypothesis

**H1 (rides, power against HR; public athlete).** On the same rides, the HR load over the power load is not a
constant: log(HR load / power load) falls as the ride's variability index (VI = NP / average power) rises and
rises with the ride's duration, so no single factor converts one basis into the other. Expected direction from
physiology: heart rate lags and averages out surges that NP's fourth power weights (VI), and drifts upward over
long steady work (duration).

**H2 (runs, pace against HR; the owner).** On the same runs, traen's stored HR load (`hr_load`) sits below its
pace load (`load`): the median of hr_load / load is below 1. Whether the two agree within the 10 % that traen
treats as the pace instrument's own error (`RUN_LOAD_GAP_BAND`'s docstring) is read off its interval.

## What would refute it

- H1: neither the VI coefficient nor the log-duration coefficient differs from zero in the predicted direction
  (Holm-adjusted p >= 0.05 for both), AND both inter-quartile contrasts (the factor between the 75th- and the
  25th-percentile ride on that covariate, the others held) have 95 % intervals inside 0.90-1.11. A significant
  coefficient in the opposite direction also refutes the stated direction.
- H2: the 95 % interval of the median ratio includes 1 or lies above it.

## Data and split

- **Public:** GoldenCheetah OpenData's example athlete (Liversedge 2020, doi:10.17605/OSF.IO/6HFPZ; the archive
  `033874ce-e20d-44ba-9cc9-125030b6662f.zip`, sha256 9f3b5a8667148a05203d9f3139422a5e1d9e40d4291124313b124289e10e409f,
  from github.com/GoldenCheetah/OpenData at 3fcad322), extracted in the private folder. Bike rides whose
  summary flags carry both power and HR, at least 20 min of timer, at least 80 % of samples with a power reading
  and 80 % with a heart-rate reading (traen's `MIN_HR_COVERAGE`), in a year with anchors (at least five
  best-20-min pairs). Exploration: rides before 2012-01-01 (261 kept). **Held out: rides 2012-01-01 onward**,
  never computed before this file was registered.
- **Athlete:** the owner's runs with `load_basis = 'pace'` and a non-null `hr_load` > 0, through
  `query_training_data`. Exploration: dated before 2026-09-01 (36 runs). **Held out: 2026-09-01 to the snapshot's
  today (2026-12-11)**, fetched only after this file is registered, saved to the private folder and passed straight
  to the confirmatory script. Runs with `athlete_flagged` in `flags` are excluded (none in exploration).

## Baseline

- H1: the null of traen's design, a constant factor (the log ratio independent of the ride's structure); the
  constant itself is not claimed, since it depends on the anchors the public athlete never stored.
- H2: the ratio 1 that traen's design implies (both bases normalised so one hour at threshold = 100, both anchors
  from the same protocol test), and the 10 % instrument error as the practical margin.

## Analysis

**C1, `gc` (script `confirm_gc.py`):** compute both loads for the held-out rides with `gc_loads.py` (traen's
formulas: NP over a 30 s rolling mean, (NP/FTP)^2 x hours x 100; TRIMP 0.64 x e^(1.92 x), the LTHR variant as
primary, resting HR = 0.5 x LTHR, per-year anchors as that file's docstring says). Fit OLS
`log(hr_load_lthr / power_load) ~ log(hours) + VI + IF` with standard errors clustered by calendar month. Two
primary tests (VI coefficient < 0, log-hours coefficient > 0), two-sided p-values, Holm-adjusted over the two.
Effect sizes: exp(coefficient x inter-quartile range of the covariate in the held-out rides), with the
coefficient's 95 % interval mapped the same way. Secondary, descriptive, not part of the decision: the same fit on
the published HRmax model; the per-ride robust SD of the log ratio (1.4826 x MAD); the weekly sums of the two
loads over the same rides, the share of week-to-week changes (weeks with a ride) whose sign differs between the
two instruments, with a moving-block bootstrap 95 % interval over the weekly series.

**C2, `runs` (script `confirm_runs.py`):** on the held-out runs in date order, the median of hr_load / load with
a moving-block bootstrap 95 % interval (`research/lab/stats.py`, `block_bootstrap_ci`, block length n^(1/3),
2,000 draws, seed 0). One primary test. Secondary, descriptive: the robust SD of the log ratio; the counts of
runs below 0.8 and above 1.25 (traen's `RUN_LOAD_GAP_BAND`) and a two-sided sign test between those counts;
Spearman's rank correlation of the log ratio with days since the anchors' protocol test (2026-04-15) and with
air temperature where recorded.

Three primary tests in all (two in C1, one in C2); each confirmatory analysis runs once.

## Decision rule

- **H1 supported** if at least one of the two coefficients is significant at Holm-adjusted 0.05 in the predicted
  direction and its inter-quartile contrast lies outside 0.90-1.11 at the point estimate; **refuted** as stated
  above; otherwise **undecided**. Supported means a session's load depends on which instrument scored it by more
  than the 10 % instrument error, in a way set by the session's structure.
- **H2 supported** if the median ratio's 95 % interval lies wholly below 1. Then: interval wholly below 0.90 =
  the run bases differ at the median by more than the instrument error (A1 fails at the level for this athlete);
  interval within 0.90-1.10 = they agree at the median within it (A1 survives at the level); otherwise
  undecided at 10 %. **H2 refuted** if the interval includes 1 or lies above it.
- Either result is recorded; neither tells anything about which instrument is right, only whether traen's sum
  treats unequal things as equal.
