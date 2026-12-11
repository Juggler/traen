# Log: 2026-12-11-hr-output-signals

Append-only, newest last: what was tried, what it showed, what was dropped and why. Exploratory results are
labelled exploratory. Numbers that are an athlete's own values stay in the private folder (research/README.md,
"Data"); this log says where they are.

## 2026-12-11 21:20 UTC: orientation and candidate questions

Read: research/README.md, the lens (measurement), findings.md and agenda.md (both empty: the pilot), the seed
code (`traen/analytics/efficiency.py`: EF, `steady_aerobic_session`, `weekly_efficiency_from_rows` and the
±5 % / ±8 % stable band; `traen/analytics/hr_at_pace.py`: HR − k·v, 21 d against the 56 d before, k from the
anchors; `traen/transformers/garmin.py`: `_aerobic_decoupling`, `_decoupling_tail`), and science/evidence.md
E-S36, E-S63, E-S65, E-S87, E-S88, E-S117, E-S160, E-S186, E-S219, E-S224, E-S227.

The common physics: on submaximal steady work HR ≈ HR0 + b·output + drift + heat + noise, with an intercept HR0
well above zero (Vesterinen's HR_standing; traen's `k` model). Every traen signal is a functional of that line:
EF is a ratio (output/HR), so it moves with intensity whenever HR0 > 0; HR − k·v removes intensity if k ≈ b;
decoupling is a ratio of two halves' ratios.

Candidate questions (generated before choosing):

1. **Detectability of the weekly efficiency signals.** What change in aerobic efficiency can the EF trend (median
   of ≥3 steady sessions in the week against the 8-week baseline, ±5 % run / ±8 % ride) and the easy runs' HR at
   pace (21 d against 56 d, no band) detect for this athlete, once session noise is separated from real change
   (variogram / variance components, not draws from a pooled year)? E-S88 sized the band's false-alarm side only;
   nobody sized its power, and HR at pace has no band at all. Consequence: weekly; it is how the coach judges
   whether training works or the athlete is slipping.
2. **Decoupling's pacing artefact.** Because HR has an intercept, the ratio (EF1 − EF2)/EF1 moves by about
   (HR0/HR)·ΔP/P when output changes between halves with no drift at all, and the same physiological drift reads
   up to ~2× larger when the athlete holds HR than when they hold pace. How much of traen's stored decoupling is
   the between-half output change? Testable on the public 5-s streams and on the owner's laps.
3. **Known-groups validity (positive control).** Does any of the signals detect a change of known direction, e.g.
   the first runs after a ≥14-day break (detraining raised submaximal HR 11 bpm in 14 days, Houmard 1992)?
4. **Covariate adjustment.** Do temperature, duration and the intensity ratio explain enough session-level EF / HR
   at pace variance that adjusting for them (coefficients fit on the past, within season) shrinks the noise floor?
   E-S88's comment says the archive cannot size heat across years; a within-season model with a smooth level might.
5. **GAP against raw speed.** How much run-EF noise is terrain (EF uses grade-adjusted speed on a minority of runs)?
6. **Decoupling's test-retest reliability** on repeated similar long sessions, against Friel's 5 % reading line.
7. **Criterion validity** of EF / HR at pace against performance markers (peak efforts, threshold changes).

Choosing by consequence, answerability, falsifiability and whether it is settled: 1 is read every week and has no
measured power; 2 has a sharp mechanistic prediction but decoupling no longer drives a flag (E-S224, D239), so it
changes fewer decisions; 3 is the cheapest validity check for 1 and can sit inside it; 4 and 5 are ways to improve
1 if 1 shows the floor is too high; 6 overlaps 2; 7 lacks a reliable criterion in these data (peak efforts depend
on whether the athlete raced). Next: a feasibility look at the data for 1 and 2 before committing.

## 2026-12-11 21:24-21:34 UTC: data and EXPLORATORY analysis (2026 not read)

Data. Owner, through `query_training_data`: outdoor road runs (`sub_sport` running, not indoor, not athlete-flagged,
≥ 20 min, with an EF) from 2021-04-01 to 2025-12-31, 571 rows, private `data/runs_explore.csv` (sha256 166a9fb1…);
traen's run anchors on 2026-04-15 and the 28-night resting-HR median before it, private `data/anchors.csv` (k from
them, as `hr_at_pace.slope_k`; its value stays private). Counts seen (structure only): runs with EF by year and HR
source; the EF trend admits wrist-sensor runs (no `hr_source` gate in `efficiency.py`), `hr_at_pace` leaves them
out. Only 40 runs and 30 rides carry a decoupling figure, so candidate 2 is set aside for the owner's data.
Public cyclist: 660 stream files; 413 rides with HR (≥ 80 % of samples) and power (> 50 %), summarised per ride by
`gc_summarise.py` into private `data/gc_rides_explore.csv` (before 2013, 313 rides; sha256 a2e23633…) and
`data/gc_rides_holdout.csv` (from 2013, 100 rides; sha256 64d1ec71…; not analysed).

Exploratory results (outputs in the private folder, `explore_*.out`):

1. Semivariogram (`explore_variogram.py`), 144 easy strap runs (0.70-0.88 of the threshold speed, ≥ 30 min):
   the session noise (pairs ≤ 3 d) is most of the run-to-run variance at every lag; the semivariance grows only
   modestly to lags of 2-7 months. On a common bpm scale the EF ratio's short-lag noise SD is 1.5-1.6× that of
   HR − k·v on the same runs (1.19× inside the EF trend's own band, 0.78-0.88). With wrist-sensor runs in, the noise
   SD is 2.5-3× larger (wrist 2024-06..12 against strap 2024-10..2025-03, adjacent periods).
2. Temperature and duration differences explain under 1 % of the differences between runs ≤ 14 days apart (584
   pairs; correlations −0.09 and −0.04): no case here for a heat or duration adjustment of HR at pace (candidate 4
   dropped, consistent with `efficiency.py`'s stance).
3. Prequential test (`prequential.py`), 100 targets in 2025: predicting a run's HR at its speed from the previous
   56 days, the EF level's RMSE is 1.51× (block-bootstrap 95 % 1.35-1.79) that of the HR − k·v level, sign-flip
   one-sided p 0.0001; the EF level is no better than ignoring speed (naive/EF RMSE 0.995, 0.82-1.20). The speed
   basis does not explain it (HR − k·v on the EF's own speed: 1.52). Inside the EF trend's band: 1.24 (1.06-1.45).
4. The same on the public cyclist (`gc_prequential.py`), 227 targets 2008-2012 (b fitted on these same years, so
   in-sample and flattering HR − b·P): NP/HR's RMSE 1.42× (1.24-1.66) that of HR − b·P; naive/EF 1.10 (0.94-1.31);
   the ratio on mean power is worse still (1.66), so NP is not the cause.
5. Detection (normal theory on the short-lag noise, 2025): the HR-at-pace figure (median 5 against 16 runs) has a
   95 % noise band of about ±3.8 bpm and would read a true 3 bpm change outside it about a third of the time, 5 bpm
   about three times in four. The run EF trend (3 against 10 sessions) has a noise SD near 2 %, so its ±5 % band is
   2.6 SD wide, and a true 3 % change reads outside it about 15 % of the time.

Reading: the mechanism is the HR intercept (a ratio is meaningful only for a line through the origin,
Curran-Everett 2013): EF's proportional model over-states how much HR falls with speed, about as badly as the naive
model under-states it. Literature searched (PubMed, web): Vesterinen 2014 (the HR-speed index, PMID 24345970),
Buchheit 2014 (HRex typical error ~3 %, smallest worthwhile change ~1 %, PMID 24578692), Curran-Everett 2013
(PMID 24022766), Votyakov et al. 2025 (arXiv 2509.05961: a pace×HR ratio tracked for one runner, no intercept);
no source found comparing the ratio with an intercept-aware level out of sample on field data.

Decision: confirm (1) the run comparison on the owner's 2026 runs and (2) the ride comparison on the cyclist's
2013-2017 rides, under one frozen plan; the detection bands and the wrist comparison are pre-specified
secondaries, reported, not claimed.

## 2026-12-11 21:34-21:36 UTC: preregistration frozen, held-out data fetched, two confirmatory runs

- `prereg.md` frozen at 21:34:36 (ledger, sha256 aa51dc32…). Only then were the owner's 2026 runs fetched: 100 rows
  (private `data/runs_holdout.csv`, sha256 c221892c…), joined with the 18 exploration runs from 2025-11-01 on as
  predictors only (`data/runs_confirm.csv`, sha256 2a6dca9f…). The cyclist's held-out file had been written by
  `gc_summarise.py` before the freeze and was not read until H2.
- **H1** (`confirm H1`, log `confirm-H1-2026-12-11T213515Z.log`): 56 targets. EF against HR − k·v: mean
  d = |err_EF| − |err_hrk| = +0.54 bpm, one-sided sign-flip p 0.066 (block 4), RMSE ratio EF/hrk 1.145 (95 % block
  bootstrap 0.979-1.363). **Undecided** under the rule (refuted needs d ≤ 0 or ratio < 1.00; supported needs Holm
  p < 0.05 and ratio ≥ 1.15).
- **H2** (`confirm H2`, log `confirm-H2-2026-12-11T213533Z.log`): 80 cyclist targets 2013-2015. Mean d −0.15 bpm
  (EF slightly better), p 0.59, RMSE ratio 1.027 (0.878-1.198). **Refuted** under the rule (d ≤ 0).
- Holm across the two: adjusted p 0.13 and 0.59. The pre-registered claim does not stand.
- Secondaries (pre-specified, reported, not claimed):
  - naive (median HR, output ignored) against the EF level: RMSE ratio naive/EF 1.035 (0.77-1.35) runs 2026,
    1.005 (0.88-1.18) rides held out. With exploration (0.995; 1.10), the EF level was no better than ignoring
    output in all four data sets.
  - naive against HR − k·v, runs 2026: 1.18 (1.00-1.39); against HR − b·P, rides held out: 1.03 (0.93-1.16).
  - output basis held equal: runs, HR − k·v on the EF's own speed, 1.14 (0.98-1.34): the grade-adjusted speed is
    not why the gap shrank; rides, the ratio on mean power, 1.50 (1.32-1.74): the ratio form loses heavily on the
    same output, so in H2 NP rather than the intercept carried the EF level's parity.
  - EF on its own trend band (0.78-0.88), runs 2026: 1.34 (1.02-1.77), 23 targets.
  - wrist-sensor easy runs in 2026: 4 (< 6): not tested.
  - targets from 2026-04-15 (traen's reading exists): EF/hrk 1.23 (1.07-1.43), p 0.051, 36 targets.
  - session noise, runs 2026 (pairs ≤ 7 d): HR − k·v 3.66 bpm (2.61-5.01), EF 4.31 bpm-equivalent (3.22-5.84),
    ratio 1.18 (0.82-1.51); exploration had 1.59 (1.17-2.11).
  - detection, runs 2026: the HR-at-pace figure at the held-out median run counts (5 current, 9 reference) has a
    noise SD of 2.6 bpm, a 95 % noise band of ±5.0 bpm, and reads a true change of 2 / 3 / 5 / 8 bpm outside that band
    12 / 22 / 50 / 88 % of the time. The run EF trend (3 against 10 sessions, the EF-trend-band noise) has a noise
    SD of 2.1 %; its ±5 % band sits 2.3 SD out and reads a true 2 / 3 / 5 % change outside it 8 / 17 / 50 % of the time.

## 2026-12-11 21:36 UTC: POST HOC, EXPLORATORY (a second look at the held-out data, on the record)

Why did the advantage shrink? The ratio's bias grows with the gap between a target's output and its predictors'
(`posthoc_spread.py`, output private `posthoc_spread.out`). The SD of that gap fell by about a third for the owner
(as a share of the threshold speed, 0.047 in 2025 against 0.032 in 2026) and by 40 % for the cyclist (relative
mean-power gap 0.145 against 0.085), so the held-out periods offered less room for the intercept to matter.
Consistent with the mechanism, and not evidence for it: it was looked for after the verdict. A test of it needs
new data and a plan that names the gap as the moderator in advance.

Arithmetic worth keeping: EF's proportional model implies a slope of HR/v, the naive model a slope of 0. When the
intercept is about half the HR (HR0 ≈ k·v), HR/v ≈ 2k, so both are off by about k: the EF level's pace-mix error
equals ignoring pace altogether, which is what all four data sets showed.

Correction to the entry above (the sentence on H2's secondary): on the same output, mean power, the ratio loses to
the intercept level by 1.50 (1.32-1.74), yet NP/HR ties HR − b·AP. So EF's parity in H2 came from NP being the
better output for this rider's HR, offsetting the intercept's advantage: the primary compared two things at once
(output measure and model form). That is a flaw in my plan, seen after the run: HR − b·NP was the like-for-like
comparison. It is not re-run on these held-out rides (a second, chosen look); it goes to the agenda.

## 2026-12-11 21:39 UTC: write-up and stop

Wrote `README.md` (status negative) and `finding.md` (the negative result, its numbers and limits). Housekeeping after
the confirmatory runs, none touching them: the two quick diagnostics moved from a scratch folder into this one as
`explore_checks.py` and `posthoc_spread.py` (rewritten to the linter, outputs re-run and identical); the private
folder's resolution in `explore_variogram.py` now follows the lab's (LAB_PRIVATE, then TRAEN_RESEARCH_PRIVATE). The
confirmatory scripts `prequential.py` and `gc_prequential.py` are unchanged since their runs. Two confirmatory
analyses used of two; stopped within the budget.

Set aside for the agenda: (a) the intercept's advantage as a function of the output gap, the gap named as moderator
in a plan frozen before new data; (b) HR − b·NP against NP/HR on rides, the like-for-like test H2 missed; (c) a noise
band for the HR-at-pace figure (about ±5 bpm at 2026's run counts) and whether the run EF trend earns its place beside
it, both for the owner to weigh; (d) the wrist-sensor gate on the EF trend (exploratory 2.5-3× noise, 4 wrist easy
runs in 2026, untestable); (e) decoupling's pacing artefact (candidate 2), better attacked on the public cyclist's
5-s streams, the owner having 40 runs and 30 rides with a figure; (f) a positive control for the efficiency readings
(runs after a break of two weeks or more, candidate 3); (g) criterion validity against performance (candidate 7),
which needs a criterion these data lack.
