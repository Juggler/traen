# Review: 2026-12-11-decision-information

Reviewer: the `research-reviewer` brief, run as a general-purpose agent (session `research/sessions/2026-12-11-pilot.md`),
2026-12-11, about 60 minutes, no model-API spend. Reading order kept: `research/README.md`; the claim
(`finding.md`, "Claim"); `prereg.md`, the frozen original in the private folder and the ledger's lines 7 to 11; the
code and every private output, with the confirmatory run repeated; the researcher's narrative last.

## Verdict

**survives-with-reservations.** The frozen analysis ran once, after the freeze, on data fetched after the freeze.
It reproduces byte for byte, and the F-test and its exact interval hold their promised error rates on the
held-out year's own dependence structure. No variant I tried detects any association between the readings and the
heart-rate cost. The reservations:

1. **The bound below 4 % rests on a low draw and does not hold up under other reasonable choices.** Three variants
   turn the frozen rule's verdict to "undecided", which is the outcome `finding.md` itself names as making the
   verdict fragile. None of them turns it to "reversed".
2. **The "traen's lines" baseline is not the panel's line set.** The plan counts adverse-side lines only, which
   flags 49 sessions; the panel as traen draws it flags 108 of the 156. The contrast still holds when the panel's
   own lines are used.
3. **Flagged mornings had less training beyond what the log explains.** The result therefore describes the
   sessions the athlete chose to do. By my sensitivity bound this selection is unlikely to hide a heart-rate-cost
   effect.
4. **The narrative has errors** (below), and **it missed prior work** that points the same way.

Resting HR and sleep carry the part of the claim that holds best: bounded in the held-out year, in six of the seven
variants run for them, and in the explored years pooled.

## Scores

| Dimension | Score | Reason |
|---|---|---|
| Scientific validity | 3 | Sound, frozen and run once; it reproduces exactly; the test is calibrated on the data's own dependence; my attacks did not show an association. The baseline's line set is mis-stated, but the result holds when corrected. |
| Originality | 2 | Known idea and known method (an R² non-inferiority test), new here with a twist: a value-of-information test beyond the training log, using traen's own scoring and lines and a margin derived from the decision. The researcher missed two close studies and the method's literature. |
| Strength of evidence | 2 | Held-out and preregistered, but one athlete and one year; the bound comes from a 6th-percentile F; the explored years agree for resting HR and sleep only. |
| Practical significance | 2 | It sharpens how much the Overnight readings can say about today's session and corroborates the existing evidence theme. On its own it changes no coaching decision: outcomes it did not test remain open, and the readings do relate to whether the athlete trains. |
| Robustness and generalisability | 1 | The "no association" result holds across every variant. The bounded verdict breaks under three reasonable perturbations on the same year. One athlete. |
| Feasibility of further investigation | 3 | A cheap and clear test exists, but it is slow: 2027 run through the same frozen code (about 290 sessions), with paired-sensor heart rate and the panel's lines, plus a preregistered pooled analysis of resting HR and sleep. |

## The attacks, one by one

**Time and leakage.** The prereg was frozen at 21:39:27Z (ledger line 7). The frozen original in the private
folder's `redacted/` still hashes to `eab294ff…`, so the plan as frozen is verifiable. The held-out files
(`daily_h.csv`, `sess_h.csv`) were written 32 s and 92 s after the freeze, and the one confirmatory run
(`heldout-2026`, line 8) came 107 s after it. Every exploration file and dry run is older than the freeze and reads
only 2021 to 2025: the dry runs are `dryrun_2025*.txt`, and `confirm.py` without `--holdout` reads only the
exploration files. `confirm.py` was last written in the second of the freeze and not afterwards; the code is not
hashed in the ledger. There was one confirmatory run and no reruns. The researcher states that the raw held-out
rows passed through the model's context while they were fetched, before the run. That is not leakage into anything
fitted, because the analysis was already frozen. Nothing was fitted on the held-out data beyond the frozen
in-sample nested OLS. The past-only outcome model and the recent level use earlier sessions only; I checked the
code. The day alignment is right: the daily file's January sums equal the wellness table's sums by
`morning_date`, not by `night_of` (one query).

**The plan.** The confirmatory analysis is the frozen one, and I reproduced it byte for byte (identical output,
log sha256 `5411052a…`, as in the ledger). The forking paths before the freeze were taken on exploration data only
and are disclosed in `log.md`:

- the clip;
- adding a recent-level term;
- switching the primary measure from prequential skill to in-year partial R² after the 2025 dry run;
- the exact interval in place of the bootstrap.

The plan's weakness is power, not forking. The margin was sized for about 300 sessions, and nobody counted the
held-out year's steady sessions before freezing. At 156 sessions the rule could reach "supported" under a true null
only about one time in six (below). The researcher disclosed this in `null_precision.py`, written at 21:45, after the run. One process slip: by its own privacy note, `log.md` was edited quietly in three lines before the
principal's redaction. The pre-edit text is not in the private folder, so those edits cannot be verified.

**Baselines.** There are two baselines.

- **The naive stratum mean.** The log beats it by 9.8 % out of sample; it is reported and fair.
- **"traen's current method".** It is mis-specified. The plan's any-line flag counts a 7-day resting HR at z ≥ 1
  and a 7-day sleep at z ≤ −1 only. The panel (`traen/pages/dashboard/readiness.py`, `_seven_day_line`,
  `HRV_STATE_COPY`) draws a line for a 7-day mean beyond MILD on either side, and for the HRV trend above its band
  as well as below. `features.py`'s comment says "either side for 7-day means", but its code and the prereg use the
  adverse side only. With the panel's own lines, 108 of 156 held-out sessions fall on a flagged morning, against 49
  with the plan's flag. The contrast is +0.0071 log units (95 % block interval −0.0036 to +0.0199): the same
  conclusion.

`finding.md` line 54 says "the Overnight panel's lines (on 31 % of these sessions' mornings)". That should read
"the adverse-side subset". The researcher's steady filter is also not traen's EF-trend gate, which needs the bout
detector's "continuous" verdict. The snapshot has no column for that gate, so I could not test it.

**Alternative explanations.** I tested four myself.

- **Selection** (`review/selection.py`). On held-out mornings with the readings scored, any training happened less
  often after a flagged morning. Given the training log and the weekday, the any-line coefficient of a linear
  probability model is −0.120 (95 % block interval −0.218 to −0.020). The 7-day resting-HR line alone gives −0.231
  (−0.459 to −0.045). In 2022 to 2025 the any-line figure is −0.051 (−0.109 to +0.006). For an evaluated steady
  session, the coefficient given the log is −0.012 (−0.127 to +0.110): the raw deficit of −0.162 is mostly the
  training pattern (a line follows a hard day, and so does a rest day). Sessions on flagged mornings were shorter
  (log duration −0.225, −0.344 to −0.061), which the outcome model adjusts for. Treat the steady-session deficit as
  missing sessions (rate ratio 0.66, about 22 sessions against the 49 observed). Those sessions would need a mean
  heart-rate cost about +0.073 log units (about 7.5 %) above unflagged sessions to move the line contrast to the
  2.5 % margin. That is plausible for illness, not for ordinary fatigue. So selection does not overturn H3. It
  does mean the readings relate to the day's training: whether and how long the athlete trains. That bears on
  the README's "a same-day rule built on them changes sessions for nothing".
- **A sensor change** (`review/sensor.py`). Wrist-optical heart rate rose from about 5 % of runs with an efficiency
  figure in 2025 to about 19 % in 2026. The outcome model does not know about it. 18 of the 156 evaluated
  sessions use it. Without them (n 138), the six readings' bound is 0.0372, but the line contrast's interval
  reaches +0.0268, beyond the margin: verdict undecided.
- **Outcome noise and the new grade-adjusted stratum.** The held-out residual variance after the log is 0.76 times
  the plan's exploration figure, so the outcome was less noisy, not more. Every held-out steady session entered the
  evaluation, and all 95 grade-adjusted runs had at least 28 earlier sessions of their stratum. `log.md` line 114 is
  therefore wrong when it says the grade-adjusted stratum reached its 25-session minimum "only some weeks into the
  year". The shortfall against 300 is simply the number of steady sessions in the year.
- **HRV zero-filling.** No held-out session had a zero-filled HRV z, so `finding.md` line 76 and `README.md` line 35
  overstate this open choice for H1 and H3. It touches only the prequential secondary's history.

Not tested: heat, terrain and season beyond the outcome model's own terms. Days marked as illness, if any, cover no evaluated session.

**Uncertainty.** The F-test's independence assumption holds up:

- residual lag-1 autocorrelation is +0.04;
- the HC3-robust Wald test of the six readings gives F 0.313, p 0.930;
- a circular-shift null that keeps both series' dependence puts the median F at 0.889 (theory 0.896), with 5.7 %
  of shifts at p < 0.05.

The exact interval honours its promise. With a signal injected at exactly the 4 % margin and block-resampled
residuals, 1.9 % of 2,000 simulations bounded under 4 % (nominal 2.5 % or less); at 6 %, 0.7 %. The interval is
short because the F was low, as the finding says: F sits at the 0.060 quantile of the shifted null (theory 0.068),
and the rule says "supported" on 15.5 % of null shifts.

**Robustness** (`review/robustness.py`, `review/rs_variants.py`; each run is a further look at the spent year, and
none decides anything).

- **Variants that keep the verdict "supported":** no clip, a clip of 0.10, 0.20 or 0.25; HRV complete cases; a
  3-session recent level; the base without the recent level, sport only, or sport and level; intensity ratio 0.60
  to 1.05; at least 30 min; conditions window 180 or 730 days; 15 or 40 minimum past sessions; one session a day;
  sessions before any recorded illness.
- **Variants that turn it "undecided":**
  - intensity ratio 0.70 to 0.95 (n 129; partial R² 0.057, F 1.16, p 0.33, upper bound 0.107);
  - a 10-session recent level (upper 0.0446);
  - paired-sensor heart rate only (line contrast above).

  Sub-samples (runs only, rides only, either half of the year) are undecided too, as their size predicts.

No variant reaches p < 0.3 for the six readings. Resting HR and sleep alone were run in seven variants. They stay
under 4 % in six of them (upper bounds 0.0050 to 0.0327); in the narrow intensity band the upper bound is 0.0997
(p 0.30). HRV alone is bounded under 4 % in only one of the seven (upper bounds 0.037 to 0.148). In the narrow band HRV's p is 0.055 to 0.067, with the 7-day trend's sign positive: a higher HRV trend goes
with a higher cost. That is not the direction the panel's line assumes, and with this many variants it is noise
until shown otherwise.

**Scope.** The claim is stated as individual-level, retrospective and conditional, and it keeps HRV and RPE open.
Two phrases reach further than the evidence:

- "traen's own lines" (see Baselines);
- the README's motivation that a same-day rule would change sessions "for nothing". The test covers the
  heart-rate cost of steady sessions the athlete chose to do, and the readings relate to whether he trains at all.

**Novelty.** See the search below. The idea and the method are known; the setting and its framing are traen's own.

**Data rules.** These are listed by file and line without repeating the text. All are borderline, for the
principal to judge:

- `prereg.md` line 21: an illustrative heart rate that may read as the athlete's typical session heart rate.
- `prereg.md` line 23: the athlete's outcome variance after the log model, a statistic of his own heart-rate
  variability at a given output; a symbol or ratio would serve the margin's derivation.
- `log.md` lines 16 to 18: when HRV recording began, the month planned sessions began and the yearly counts. The
  months are dates tied to his data.
- `log.md` line 89: the athlete's RPE residual spread.
- `confirm.py` line 45: when HRV recording began.
- The process slip on `log.md` lines 145 to 147, above.

The ledger lines carry hashes, times and the split's day indices only. My own files carry no athlete values. Athlete-tied
days and the wrist-optical session keys are read from the private folder's `review/`.

## My own tests

All code is in `review/`, run with `uv run --project research python research/investigations/2026-12-11-decision-information/review/<script>.py`.
The outputs are in the private folder's `review/`: `rerun_confirm.txt`, `robustness.txt`, `null_calibration.txt`,
`selection.txt`, `sensor.txt` and `rs_variants.txt`. The scripts reuse the researcher's `features.build` and
`confirm.exact_ci` unchanged.

- `null_calibration.py`, the main test aimed at the claim.
  - **A.** A circular-shift null: each held-out session keeps its outcome and its log features but takes the
    readings of the morning 40 to 304 days later, wrapped within the held-out year (265 shifts). Result: the
    observed F is at the 0.060 quantile; the rule says "supported" on 15.5 % of shifts; the median null bound is
    0.0726.
  - **B.** An injected signal at the margin with block-resampled residuals, 2,000 simulations per level: 16.4 %
    bounded under 4 % with no signal, 1.9 % at 4 %, 0.7 % at 6 %. The procedure is valid; its power to reach
    "supported" is about one in six.
  - **C.** Selection, as above.
  - **D.** Resting HR and sleep year by year, with the frozen statistic (exploration years, so not confirmatory):

    | Year | n | Exact upper bound | p |
    |---|---|---|---|
    | 2022 | 123 | 0.060 | 0.68 |
    | 2023 | 97 | 0.141 | 0.24 |
    | 2024 | 136 | 0.063 | 0.60 |
    | 2025 | 249 | 0.039 | 0.52 |
    | 2026 | 156 | 0.0066 | 0.96 |
    | 2022 to 2025 pooled | 605 | 0.023 | 0.26 |
    | 2022 to 2026 pooled | 761 | 0.014 | 0.44 |

    The pooled line contrast for 2022 to 2026 is +0.0041 (−0.0055 to +0.0126). The year-level line contrasts are
    too wide to judge alone: they reach past ±0.025 in 2022, 2023 and 2024, and only at the edge in 2025. No year shows an association, so resting HR and sleep's
    negative holds across years.
- `robustness.py`, `rs_variants.py`, `sensor.py` and `selection.py`: the variant grid, the sensor check and the
  selection model, as reported above.

## Novelty search

Run on 2026-12-11.

**PubMed queries:**

- "heart rate variability submaximal exercise heart rate day-to-day runners" (1 hit, off point)
- "morning heart rate variability same-day training performance endurance" (0)
- "readiness wearable resting heart rate sleep predict exercise performance within-individual" (0)
- "HRV exercise heart rate submaximal daily monitoring" (8)
- "heart rate variability daily performance cyclists" (13)
- "resting heart rate exercise heart rate day-to-day variation athletes" (13)
- "pre-training heart rate variability session performance" (7)
- "non-inferiority test R squared regression" (0)

Abstracts were read for the hits that looked on point.

**Web queries:**

- "Campbell Lakens non-inferiority testing R squared multivariable linear regression omnibus"
- "morning HRV resting heart rate predict same-day running heart rate at given pace individual athlete analysis"
- "wearable readiness score HRV sleep does it predict workout performance n-of-1 study cyclists power heart rate"

Closest prior work:

- **Coates, Hammond and Burr 2018** (Eur J Sport Sci, PMID 29635969, doi 10.1080/17461391.2018.1458907). In 28
  cyclists and triathletes around an overload block, "same-day resting autonomic measures are insufficient in
  predicting alterations to performance or exercising HR measures". This is the same direction, at group level and
  in the lab. The researcher missed it.
- **Visagie, Coetzee and Kramer 2026** (J Strength Cond Res, PMID 42190109, doi 10.1519/JSC.0000000000005542).
  Daily morning HRV against weekly submaximal cycle tests in 13 elite cyclists: weak within-athlete correlations
  with exercise HR, judged of "low practical significance". This is the same outcome family and the same direction.
  Missed.
- **Govus et al. 2018** (PMID 28488913), cited by the researcher: pre-session wellness against that session's load,
  with trivial associations.
- **Method: Campbell and Lakens 2021**, "Can we disregard the whole model? Omnibus non-inferiority testing for R² in
  multivariable linear regression" (Br J Math Stat Psychol; arXiv 1905.11875), and Campbell's non-inferiority test
  for R² with random regressors (arXiv 2002.08476). The decision rule here (the upper end of the noncentral-F
  interval against a margin) is that established procedure, applied to a partial R². It is cited here only through
  Steiger and Fouladi.

No within-athlete test in free-living data of the readings' information beyond a training log was found. Not found
is not novel: the finding is an application of known methods to traen, consistent with the closest lab studies.

## What would change the verdict

- **Up to `survives`:** a fresh held-out year (2027) through the same frozen code, with paired-sensor heart rate and
  the panel's actual lines, that bounds the six readings under 4 % and keeps the contrast inside ±2.5 %. Or a
  preregistered pooled test for resting HR and sleep on data not yet looked at.
- **Down to `unsupported` or `refuted`:** new data on which the readings' partial R² reaches 4 % with p under 0.05
  (refuted). Or a properly powered fresh year whose bound stays above 4 % (the bound unsupported). Or evidence that
  the sessions missing on flagged mornings were high-cost days, such as illness, which would make the conditional
  test uninformative about the decision.
