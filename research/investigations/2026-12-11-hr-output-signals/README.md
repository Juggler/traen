---
id: 2026-12-11-hr-output-signals
question: Is traen's easy runs' HR at pace (HR − k·v) a better reading of an athlete's HR at a given output than the EF trend's ratio, and what change can each run reading detect within its windows?
lens: measurement
topic: efficiency
status: inconclusive
data: athlete,public
started: 2026-12-11
---

# HR against output: the EF ratio against an intercept-aware reading, and what either can detect

**Review** (`review.md`, added by the principal): unsupported as a negative, so the status is `inconclusive`.
Neither preregistered test met its rule and both confirmatory logs reproduce, but the frozen design had about a
30 % chance of passing even if its hypothesis were true (a simulation on the held-out year's own runs), both
intervals contain the 1.15 margin, and on held-out runs the HR-speed slope is about half the slope the EF ratio
implies (0.52, 0.27-0.77): the intercept mechanism holds out of sample. H2 compared NP's ratio with a mean-power
intercept; like for like it leans the other way (1.11, 0.99-1.23). The summariser read 1 s streams as 5 s, as the
principal's brief said; corrected, H2's verdict is unchanged, and its held-out rides are 2014-2015. Scores V1 O2 E1
S2 R1 F3.

**Why it matters.** The coach reads two run efficiency signals each week: the EF trend (a week's median of speed per
beat against its 8-week baseline, "stable" inside ±5 %) and the easy runs' HR at pace (HR − k·v, 21 days against the
56 before, a bare number with no band). Exercise HR rises with output along a line with a large intercept, so a ratio
of output to HR moves with the session's pace mix (Curran-Everett 2013: a ratio is meaningful only for a line through
the origin). traen built HR at pace to take that out (WORKLOG D235, E-S219), but nobody had measured, out of sample,
whether it describes the athlete better than the EF ratio, nor what change either reading can detect.

**What was tested.** Prequential prediction: each easy session's mean HR predicted from its output with a level from
the previous 56 days, by traen's HR-at-pace level, by traen's EF level, and by a naive median HR, scored on errors
paired by session (`prequential.py`, `gc_prequential.py`). Explored on the owner's runs to 2025 and the public
cyclist's rides to 2012; preregistered (`prereg.md`, frozen before the held-out data were read) and confirmed once on
the owner's 2026 runs (H1) and the cyclist's 2013-2015 rides (H2).

**What was found** (`finding.md` has the numbers and limits).

- *Negative result (confirmatory).* The large exploratory advantage of the intercept-aware level (EF's error RMSE
  1.4-1.5×) did not hold on held-out data: undecided for the owner's runs (1.145, 95 % interval 0.98-1.36), refuted
  for the cyclist's rides (1.03, 0.88-1.20). The exploration overstated it; the held-out periods had a narrower
  output mix (post hoc), and H2's plan compared NP's ratio with a mean-power intercept, two changes at once.
- *Consistent observation (a pre-specified secondary, not a confirmed claim).* In all four data sets the EF level
  predicted a session's HR at its output no better than ignoring output altogether (naive/EF RMSE 0.995-1.10, every
  interval including 1). On the same output measure the ratio lost to the intercept level (runs 1.14, 0.98-1.34;
  rides on mean power 1.50, 1.32-1.74).
- *Detection (pre-specified secondaries on the owner's held-out year, normal theory).* The HR-at-pace figure at
  2026's run counts has a 95 % noise band of about ±5 bpm and catches a true 3 bpm change about one time in five,
  5 bpm half the time. The run EF trend's ±5 % band sits 2.3 noise SDs out and catches a true 3 % change about one
  time in six. Neither run reading can see a training adaptation of a few beats within its windows; both can see a
  change on the scale of two weeks off (11 bpm in Houmard 1992, E-S219).
- *Exploratory only.* Wrist-sensor runs carried 2.5-3× the strap runs' session noise (adjacent periods; the EF trend
  admits them, HR at pace does not); 2026 had too few to test. Temperature and duration differences explained under
  1 % of the differences between runs at most two weeks apart.

**Level.** The negative result and the detection bands are empirical observations on one athlete (the owner), with
one public athlete for H2; no population claim.

**Left open** (agenda): whether the intercept's advantage grows with the output gap, tested with the gap named as the
moderator in advance on new data; HR − b·NP against NP/HR on rides (the like-for-like comparison H2 missed); a band
for the HR-at-pace figure, and whether the run EF trend earns its place beside it; the wrist-sensor gate on the EF
trend; decoupling's pacing artefact (candidate 2 in the log), for which the owner's data hold only 40 runs and 30
rides with a figure.

Files: `log.md` (the record), `prereg.md` (frozen), `finding.md`; code `explore_variogram.py`, `explore_checks.py`,
`prequential.py`, `gc_summarise.py`, `gc_prequential.py`, `posthoc_spread.py`. Exports and outputs: the private
folder (`python -m research.lab private 2026-12-11-hr-output-signals`).
