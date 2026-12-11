# Finding (negative): out of sample, an intercept-aware HR level did not beat the EF ratio by a practical margin

## Claim

On held-out data, a level of HR − slope × output (traen's easy runs' HR at pace) did not describe an athlete's HR at a
given output better than the EF ratio's level by the preregistered margin: undecided on the owner's 2026 runs (EF's
error RMSE 1.145 times, 95 % interval 0.98-1.36) and refuted on a public cyclist's 2013-2015 rides (1.03, 0.88-1.20),
although exploration had shown 1.51 and 1.42. Alongside, as pre-specified secondaries: the EF level never predicted a
session's HR better than ignoring output, and the run readings can detect only changes of about 5 bpm or more within
their windows.

## Evidence level

Empirical observation, one athlete (the owner) and one public athlete, held-out time periods. The negative result
rests on the confirmatory runs; the secondaries were pre-specified and run once on the same held-out data, reported
and not claimed; everything marked exploratory or post hoc in `log.md` is neither.

## What it rests on

- Preregistration: `prereg.md`, frozen 2026-12-11T21:34:36Z (ledger, sha256 aa51dc32d55bf16d…), before the owner's
  2026 runs were fetched and before the cyclist's held-out rides were read.
- Confirmatory runs, once each (ledger `confirm` lines, outputs private): `H1`, `prequential.py` on the owner's runs,
  targets 2026-01-01..2026-12-11; `H2`, `gc_prequential.py` on the cyclist's rides from 2013-01-01.
- Data: the owner's outdoor road runs through `query_training_data` (exploration 2021-04..2025-12, 571 rows; held out
  2026, 100 rows); GoldenCheetah OpenData's example athlete (cached zip sha256 9f3b5a86…e409f; Liversedge 2020,
  doi:10.17605/OSF.IO/6HFPZ), 413 rides with HR and power, split at 2013-01-01. Seeds 20261211.

## Key numbers

| | owner's runs, held out (56 targets) | cyclist's rides, held out (80 targets) |
|---|---|---|
| Primary: RMSE ratio EF / intercept level, 95 % block bootstrap | 1.145 (0.979-1.363) | 1.027 (0.878-1.198) |
| Mean paired d = \|err_EF\| − \|err_intercept\|, one-sided sign-flip p | +0.54 bpm, p 0.066 | −0.15 bpm, p 0.59 |
| Verdict (Holm-adjusted p 0.13 and 0.59) | undecided | refuted |
| Exploration, same statistic | 1.51 (1.35-1.79) | 1.42 (1.24-1.66), slope fitted in-sample |
| Secondary: naive (median HR) / EF | 1.035 (0.77-1.35) | 1.005 (0.88-1.18) |
| Secondary: same output basis, EF / intercept | 1.14 (0.98-1.34), grade-adjusted speed | 1.50 (1.32-1.74), mean power |

Detection on the owner's held-out year (pre-specified secondary; normal theory, runs independent): session noise of
HR − k·v from runs at most 7 days apart 3.7 bpm (2.6-5.0); the HR-at-pace figure at the year's median run counts (5
against 9) has a noise SD of 2.6 bpm and a 95 % noise band of ±5.0 bpm, and reads a true change of 3 / 5 / 8 bpm
outside it 22 / 50 / 88 % of the time. The run EF trend (3 sessions against 10) has a noise SD of 2.1 %; its ±5 % band
sits 2.3 SD out, and a true 3 / 5 % change reads outside it 17 / 50 % of the time.

## What would refute it

The negative result would be overturned by a held-out test, on new data with its plan frozen first, in which the
intercept-aware level beats the EF level by RMSE ≥ 1.15 with p < 0.05, using the same output measure on both sides.
The detection bands would be wrong if the run-to-run noise in a later stretch were materially smaller (the interval's
lower end, 2.6 bpm, would put the figure's band near ±3.6 bpm), or if consecutive runs' errors were correlated, which
would widen them.

## Limits

- n = 1 per data set; the owner's held-out year has 56 targets, and the intervals are wide.
- The exploration's effect shrank on held-out data; post hoc, the held-out output spread was a third (owner) to 40 %
  (cyclist) narrower, which fits the mechanism but was looked for after the verdict.
- H2's primary compared NP's ratio with a mean-power intercept, two changes at once (seen after the run); on mean
  power alone the ratio lost heavily. Its rider has no anchors, so its slope was fitted on 2005-2012 rides.
- traen's own k uses the anchors of 2026-04-15 for the whole held-out year; traen shows no HR-at-pace reading before
  then (from that day: 1.23, 1.07-1.43, 36 targets, p 0.051, a secondary).
- Cohorts follow traen's HR-at-pace gates, not the EF trend's: the bout detector's "continuous" verdict is not in
  the export, so the EF trend's own sessions were approximated by its speed band.
- The detection bands assume normal, independent session noise and a short-lag estimate that holds a little real
  change; they describe the instrument, not whether the athlete changed.

## Closest prior work

Searched PubMed and the web (log.md, 21:24-21:34). Vesterinen et al. 2014 (PMID 24345970) built the HR-running speed
index that traen's HR at pace adapts and found its change tracked peak-speed change (r 0.43-0.61); no comparison
with a ratio. Curran-Everett 2013 (PMID 24022766) states the general rule that a ratio misrepresents a relation not
through the origin. Buchheit 2014 (PMID 24578692) gives the typical error of submaximal exercise HR (about 3 %) and a
smallest worthwhile change (about 1 %) for standardised tests. Votyakov et al. 2025 (arXiv 2509.05961) track a
pace×HR ratio on one runner's decade, without an intercept. traen's own E-S88 sized the EF band's false alarms on
draws from one pool; E-S219 did the ratio arithmetic and tested a fitted slope against the anchors' k. No source found
measured a ratio against an intercept-aware level out of sample on field sessions, or the detection power of either.
