# Log: 2026-12-11-load-model-assumptions

Append-only, newest last: what was tried, what it showed, what was dropped and why. Exploratory results are
labelled exploratory. Numbers that are an athlete's own values stay in the private folder (research/README.md,
"Data"); this log says where they are.

## 2026-12-11, orientation (about 25 min)

Read research/README.md, the session file, findings.md and agenda.md (both empty), lenses.md (assumption-audit),
taste.md; then the seed: traen/analytics/load.py, load_basis.py, load_calibration.py, monotony.py,
estimate_labels.py, the forecast package's docstrings, audit/ramp.py's docstring, the HR load code in
traen/transformers/garmin.py (TRIMP normalised to one hour at LTHR = 100), the training_load and
training_forecast docstrings in traen/app/tools/reads.py, and science/evidence.md E-S20, E-S35, E-S94, E-S95,
E-S96, E-S97, E-S107, E-S130, E-S136, E-S142, E-S193, E-S195, E-S196, E-S197, E-S211, E-S213.

### Assumptions the load model encodes, with their stated support

| # | Assumption | Stated support | Consequence if wrong |
|---|---|---|---|
| A1 | `load_score` is one scale whatever produced it: power (NP/FTP)^2, pace (speed/threshold speed)^2, HR TRIMP normalised so 1 h at LTHR = 100, RPE ladder, flat duration rates; so a day's load is a sum and CTL/ATL/TSB are EWMAs of it | method definitions per basis (Coggan; Banister TRIMP); none for the cross-basis equivalence below threshold; E-S94/E-S107 none for the flat rates | every load number the coach reads: weekly load, CTL/ATL/TSB, the forecast's planned_tss, monotony, strain |
| A2 | 42/7-day time constants | PMC convention; E-S95 says parameters are unidentifiable | none as a description; misleads only if read as fitness |
| A3 | TSB = same-day CTL - ATL describes "how the last days compare with the longer average" | definition (E-S96, E-S197) | definitional |
| A4 | each activity is costed on the anchors of its own day (moving yardstick); a stale or provisional anchor still scores | TSS convention | a load step when an anchor changes |
| A5 | a day with no stored activity is a rest day | none stated | CTL low when sessions go unrecorded; untestable here without ground truth |
| A6 | swims 50/h of elapsed time, strength 30/h, other 15/h | none (E-S94, E-S107) | about a fifth to over a quarter of this athlete's yearly load is the swim rate (private count) |
| A7 | the run HR-load / pace-load gap outside 0.8-1.25 is "a signal to corroborate" (fitness, fatigue, illness, heat, hills) | a policy band, wider than a pace instrument's 10 % error | the coach is told of state changes that may be the formulas' shapes |
| A8 | CTL "is not a measure of fitness and not a prediction of performance" (estimate_labels) | E-S95, which shows the FATIGUE term adds little; it does not show a fitness-only EWMA carries nothing | the coach may discard information, or not |
| A9 | the forecast's planned load is on the recorded scale | E-S211: runs read 0.87 recorded/planned; other sports unmeasured | the planned dose; planned loads are not in the snapshot, so untestable here |

Structural look (exploratory, counts only; values private): the athlete's load is a patchwork of bases that change
over time. 2016-2020 an imported log on the duration basis; runs on HR (2021 to April 2026), then pace; rides on
the duration fallback (2023-2024), HR with a provisional, model-estimated LTHR (2025 to early 2026), then power
(from April 2026); swims always the flat rate. The run threshold pace is one protocol test (April 2026), stale since
August, still scoring. So in the last 20 months the run and ride loads each changed instrument once or twice.

### Candidate questions

1. A1 across measured bases: on the same sessions, does the HR load equal the output (pace or power) load, and is
   their ratio independent of the session's duration and intensity? If not, a change of instrument moves CTL and
   the weekly load with no change in training, and the run gap reading (A7) is partly the formulas' shapes.
   Data: 77 runs on the pace basis carry traen's own HR load beside it (both computed by traen); the public
   cyclist's 5-s streams carry power and HR on the same rides. Falsifiable: a median ratio near 1 with no
   duration or intensity slope would let A1 stand. CHOSEN.
2. A8: does run or ride CTL predict the next performance marker (peak efforts, protocol tests) better than the last
   marker carried forward? Set aside: performance markers here are sparse and selection-biased (a month's best
   depends on whether a maximal effort happened), the question is well trodden (Banister-model fits), and the
   latent-state lens is the one built for it.
3. A4: how much of CTL's movement over the last 24 months is anchor changes rather than training? Folded into 1 as
   a consequence (the same mechanism: the unit moves when the instrument or anchor moves).
4. A9: the forecast's calibration beyond runs. Set aside: the snapshot holds planned minutes, not planned loads.
5. A6: the swim rate. Set aside: swims are typed in without HR or pace streams; no second instrument.
6. A5: unrecorded sessions. Set aside: no ground truth in these data.

Overlap noted: the measurement researcher's seed (EF, decoupling, HR at pace) sits close to question 1's mechanism.
This investigation stays on the LOAD SCALE (summing bases, CTL across an instrument change), not on HR-output
efficiency as a fitness signal.

### Split, fixed before looking at any ratio

Owner's runs on the pace basis, ordered by date: exploration = dated before 2026-09-01 (36 runs); held out =
2026-09-01 onward (41 runs). The public cyclist: exploration = rides before 2012-01-01; held out = 2012 onward
(counts to be read from the archive's summary before any stream is opened).

## 2026-12-11, exploration (about 30 min), EXPLORATORY

Code read first: traen's run pace load is hours x (average speed, or Garmin's grade-adjusted average when present,
/ threshold speed)^2 x 100 (`_run_pace_load`), not a normalised pace; the HR load is Banister's TRIMP normalised
so one hour at LTHR = 100 (`_compute_hr_load_score`), published HRmax model or the LTHR variant. Thresholds table
(structure only): one run protocol test in April 2026 sets both threshold pace and LTHR for every pace-basis run
(the pace anchor stale since August, still scoring); before it, run and ride HR loads rested on provisional,
model-estimated LTHRs.

**Owner's runs, exploration window (36 pace-basis runs, April-August 2026; values private,
`data/runs_pace_explore.json`).** Median hr_load / load 0.93 (block-bootstrap 95 % interval 0.88-0.97); robust SD
of the log ratio 0.10; no detectable dependence on log duration, intensity ratio or temperature (OLS, all
|t| < 0.75), none on days since the anchor test (Spearman 0.02). 6 runs below traen's gap band (0.8), none above
1.25. The sessions are homogeneous (almost all easy and of similar length), so a structure effect could not show here.

**Public cyclist, exploration window (rides 2005-2011).** `gc_loads.py` recomputes both figures from the 5 s (in
fact 1 s) streams with traen's formulas. First run kept 87 of 267 rides: stream files are named in local time and
the summary in UTC; fixed by trying the UK offsets, then 261 kept. Implementation check against GoldenCheetah's
own figures on the same rides: my power load / GC's coggan_tss median 1.000 (Spearman 0.93; GC uses each ride's
configured CP, I use the year's median), my published-model TRIMP / GC's TRIMP(100) median 0.98 (Spearman 0.97).
Result: log(HR load / power load) has robust SD 0.40 per ride; OLS with month-clustered SEs: VI coefficient -1.65
(95 % CI -2.63 to -0.67), log-hours +0.24 (0.13 to 0.36), IF +0.89 (n.s.); R2 0.31. As inter-quartile contrasts:
x0.79 for VI, x1.11 for duration. Top-VI quartile rides: HR load about two thirds of what the other quartiles'
ratio would give. Weekly sums over the same rides: 15 % (8-24 %) of week-to-week changes go the opposite way under
the two instruments. The published HRmax model gives the same signs. The median ratio itself (0.70) depends on
anchors this athlete never stored and is not claimed.

Interpretation (plausible hypothesis): on varied cycling the two instruments are not one scale (structure-dependent
and widely scattered); on this athlete's homogeneous easy runs they are close (7 % apart, 10 % scatter). Whether
the run agreement holds out of sample, and whether the ride structure effect replicates in later years with other
equipment, are the two confirmatory questions. Both scripts were dry-run on the exploration windows only.

## 2026-12-11, confirmation (prereg sha256 57fb8eaf..., registered 21:31Z)

The held-out runs were fetched after registration (dates, load, basis, hr_load, flags, temperature only), saved to
the private folder and passed straight to `confirm_runs.py`; the held-out rides were first computed inside the
`gc` confirmatory run. Each ran once (ledger). Logs: the private folder, `confirm-runs-*.log`, `confirm-gc-*.log`.

**C2 `runs` (41 held-out runs, September-December 2026).** PRIMARY: median hr_load / load 0.935, 95 %
moving-block interval 0.888-0.978 (block 3, 2,000 draws). Wholly below 1: **H2 supported** (traen's HR load sits
below its pace load on the same runs). Against the 10 % margin the interval straddles 0.90: **undecided at 10 %**;
the point estimate (6.5 %) is inside it. Secondary: robust SD of the log ratio 0.117 (per-run spread about 12 %);
5 runs below 0.8, none above 1.25 (sign test p 0.0625); Spearman with days since the anchor test 0.16 (p 0.31),
with air temperature -0.27 (p 0.09). The held-out runs were more varied than the exploration's (longer runs among
them), and the median barely moved (0.929 to 0.935).

**C1 `gc` (104 held-out rides, 2012-2015).** PRIMARY: VI coefficient -0.95 (95 % CI -2.82 to 0.91, Holm p 0.62),
log-hours -0.26 (-0.77 to 0.25, Holm p 0.62; the sign opposite to the prediction); R2 0.05. Inter-quartile
contrasts x0.94 (0.84-1.06) for VI, x0.97 (0.91-1.03) for duration. Neither coefficient significant, and the VI
contrast's interval reaches below 0.90, so by the frozen rule: **H1 undecided** (not supported, not refuted).
Why so weak: the held-out rides are far more alike than the exploration's (VI inter-quartile range 0.061 against
0.144; log-duration 0.128 against 0.445), so the test had little leverage; and 2012's anchors rest on five
best-20-min pairs, a noisy line. Secondary: the published HRmax model gives the same picture; the per-ride robust SD
of the log ratio stayed at 0.39 (0.40 in exploration); 6 % (2-13 %) of week-to-week changes went opposite ways
under the two instruments (15 % in exploration).

**Literature (stated search, 2026-12-11).** PubMed: "TRIMP TSS cyclists" (4 hits, abstracts read), the Wallace,
Slattery and Coutts comparison (abstract), two broader queries with no hits; WebSearch "hrTSS versus power TSS ...
intervals"; TrainingPeaks' "TSS vs hrTSS" article through a fetching tool's summary. Closest prior work:
- TrainingPeaks (practitioner): hrTSS suits steady efforts and under-reads hard, variable ones because heart rate
  responds too slowly above threshold; the direction of the exploratory VI effect is practitioner knowledge, not new.
- Sanders et al. 2018, J Sports Sci (doi:10.1080/02640414.2017.1388669): the TSS:iTRIMP ratio in professional
  cyclists changed trivially to small between baseline training and Grand Tours, small to moderate week to week;
  the closest published use of an external:internal load ratio as a monitoring signal (cf. traen's run gap).
- Sanders et al. 2017, IJSPP (doi:10.1123/ijspp.2016-0454) and Wallace et al. 2014, Eur J Appl Physiol
  (doi:10.1007/s00421-013-2745-1): HR-based, RPE-based and output-based loads all show large dose-response or
  model-fit relationships (runners: rTSS, sRPE and TRIMP inputs gave modelled-actual r 0.70, 0.60, 0.65). They
  compare the methods as predictors; none tests whether the methods are one interchangeable scale to sum.
No source found measures, on the same sessions, how far an HR-TRIMP normalised at LTHR sits from rTSS on average
speed, which is what traen sums; the run result is an n = 1 measurement of traen's own two formulas.

**Consequence, descriptive (after confirmation).** Over the 90 days to the snapshot, runs carried about a quarter
of the load, rides on power about two fifths, swims on the flat rate about a fifth and strength on the planned
estimate about a tenth (private: `data/basis_mix_90d.json`). A 6.5 % run offset is therefore about 1.7 % of the
total load and of CTL, small beside the third of the load that rests on flat or planned rates with no measured
intensity (which traen already names in `load_basis_note`). The run gap readings lean one way: across both windows,
11 of 77 runs read "internal below external" and none "internal above external"; the band is centred on 1 while
this athlete's ratio is centred near 0.93, so a below reading needs a 14 % dip and an above reading a 34 % rise.
Descriptive only (secondary in C2, exploratory before it).

Not done, and why: the 2025 ride HR loads rested on a provisional LTHR and the move to power in 2026 came with a
lower load per hour; same-ride HR loads for the power rides (from their average HR) would apportion it between
instrument, anchor and training, but traen's resting-HR and HRmax inputs are not in the snapshot and the
confirmatory budget was spent. Set aside for the agenda.
