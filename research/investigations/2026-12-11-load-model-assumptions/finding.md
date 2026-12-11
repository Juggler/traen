# Finding: traen's run HR load and pace load are nearly one scale for this athlete

## Claim

On the owner's runs, traen's two run loads agree at the median to within about 2-11 %: on 41 held-out runs the
stored HR load (Banister's TRIMP normalised so one hour at LTHR = 100) was a median 0.935 of the pace load that
scores the run (hours x (average speed / threshold speed)^2 x 100), 95 % interval 0.888-0.978, with a per-run
robust spread of about 12 %. A change of the run load's basis therefore moves it by about the pace instrument's own
error, so the assumption that the measured bases are one scale survives for this athlete's runs. For rides (power
against HR, the public cyclist) it was not decided.

## Evidence level

Empirical observation, one athlete, one anchor test (both run anchors from the same April 2026 protocol test),
confirmed on a later window than the one it was explored on. Not a population claim.

## What it rests on

- Frozen plan: `prereg.md`, sha256 57fb8eaf1d3bea19261159afed358deababf20c876876b39b430e2dbfb15b080 (ledger,
  2026-12-11T21:31Z).
- Confirmatory run `runs` (`confirm_runs.py` on the held-out runs, 2026-09-01 to 2026-12-11; ledger), once.
  H2 supported (interval wholly below 1); against the 10 % margin undecided (the interval straddles 0.90).
- Confirmatory run `gc` (`confirm_gc.py` on the public cyclist's 2012-2015 rides; ledger), once. H1 undecided.
- Exploration and its numbers: `log.md`.

## Key numbers

| | Exploration | Held out |
|---|---|---|
| Runs: median HR load / pace load (95 % block-bootstrap interval) | 0.929 (0.883-0.969), n 36 | **0.935 (0.888-0.978), n 41** |
| Runs: robust SD of log(HR / pace) | 0.104 | 0.117 |
| Runs below / above traen's gap band (0.8 / 1.25) | 6 / 0 | 5 / 0 (sign test p 0.06) |
| Rides: VI coefficient on log(HR / power), month-clustered 95 % CI | -1.65 (-2.63 to -0.67) | -0.95 (-2.82 to 0.91), Holm p 0.62 |
| Rides: log-hours coefficient | +0.24 (0.13 to 0.36) | -0.26 (-0.77 to 0.25), Holm p 0.62 |
| Rides: robust SD of log(HR / power) per ride | 0.40 | 0.39 |
| Rides: week-to-week changes of opposite sign | 15 % (8-24 %) | 6 % (2-13 %) |

Baselines: traen's design implies a ratio of 1 with no structure dependence; the 10 % instrument error is the
practical margin. The public cyclist's recomputation reproduces GoldenCheetah's own figures on the same rides
(power load / coggan_tss median 1.00; published-model TRIMP / TRIMP(100) median 0.98).

## What would refute it

A later held-out stretch of this athlete's runs (after the next protocol test, or with more interval sessions)
whose median ratio's interval includes 1 or lies above it, or lies wholly below 0.90; or a dependence of the ratio
on session type once sessions vary more (average-speed rTSS should under-read intervals against a per-second TRIMP).

## Limits

- n = 1, and mostly easy, steady runs; interval runs, where average speed under-reads the work, are few.
- Both anchors come from one protocol test, so this measures the formulas' agreement under consistent anchors. The
  runs before April 2026 were scored on HR with provisional, model-estimated LTHRs; the step at that switch is not
  measured here.
- The pace anchor has been stale since August and the season cooled through the held-out window; the ratio's
  correlations with days since the test (0.16) and temperature (-0.27) were small and not significant.
- The ride question (H1) is undecided: the held-out rides were too alike (VI inter-quartile range 0.06 against 0.14)
  to test the exploratory structure effect, and the public cyclist's LTHR had to be estimated from his best-20-min
  efforts. The wide per-ride disagreement (robust SD about 0.4 in log units in both windows) is descriptive.
- Nothing here says which instrument is right; only whether traen's sum treats unequal things as equal.

## Practical reading

Over the 90 days to the snapshot, runs carried about a quarter of this athlete's load, so the run offset is about
2 % of CTL; about a third of the load rests on flat or planned rates (swims, strength) with no measured intensity,
which traen already names. The run gap band (0.8-1.25) is centred on 1 while this athlete's ratio sits near 0.93, so
its readings lean one way: 11 of 77 runs read "internal below external", none "above" (descriptive).

## Closest prior work

From the search in `log.md`: TrainingPeaks' TSS-vs-hrTSS article (hrTSS under-reads hard, variable efforts; the
exploratory ride direction is practitioner knowledge); Sanders et al. 2018 (doi:10.1080/02640414.2017.1388669),
the TSS:iTRIMP ratio as a monitoring signal in professional cyclists; Sanders et al. 2017
(doi:10.1123/ijspp.2016-0454) and Wallace et al. 2014 (doi:10.1007/s00421-013-2745-1), HR-, RPE- and output-based
loads compared as predictors of fitness and performance. None found measures how far a TRIMP normalised at LTHR
sits from an average-speed rTSS on the same runs.
