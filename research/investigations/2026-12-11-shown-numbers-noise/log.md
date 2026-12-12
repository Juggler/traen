# Log: 2026-12-11-shown-numbers-noise

Append-only, newest last: what was tried, what it showed, what was dropped and why. Exploratory results are
labelled exploratory. Numbers that are an athlete's own values stay in the private folder (research/README.md,
"Data"); this log says where they are.

## 2026-12-11: orientation (reading, no data)

Read research/README.md, findings.md, agenda.md, lenses.md (measurement), the session file; the code that makes
the shown numbers: traen/coach/dose.py (docstring), traen/analytics/latest_readings.py, traen/analytics/wellness_view.py
(bands, floors, HRV trend), and science/evidence.md E-S29, E-S84, E-S98, E-S135, E-S144, E-S183, E-S187, E-S211,
E-S214, E-S217, E-S218. Called `wellness` (default) and `training_load` (56 days, weekly) once each to see exactly
what they print (values stay out of git).

What the coach is shown, sorted by what kind of error each number carries:

1. **Counts of recorded time** (planned and done minutes, sessions, longest, done of planned over 28 days, the
   difference columns vs_prev_week_min and vs_avg_28d_min, the overview's weekly and daily minutes). Device
   durations are exact to the second; their movement is behaviour, not noise. No noise band is needed; whether a
   difference is unusual for the athlete is a question about his training, not about the instrument. Out of this
   lens (and the dose already prints them as signed subtraction only, D232).
2. **Modelled load** (load per session, the week's load, CTL, ATL, TSB, monotony, strain, calibration). Errors are
   systematic (basis, anchor, flat rates: 25 % of the 56-day load is on the duration basis) more than random; the
   pilot's `load-model-assumptions` measured the HR-vs-pace offset. A random component exists (two bases on the
   same run disagree by a run-specific amount). Candidate below.
3. **Overnight readings against the athlete's own band** (the dose's `latest`, the `wellness` tool, the overview's
   daily rows): HRV 7-day ln-mean vs the 28 nights before (word at ±0.5 robust nightly spreads), resting HR and
   sleep 7-day means vs the 28 nights before their seven (word from |z| >= 1.0 nightly spreads), and beside each the
   last three nights' mean with no band. These are noisy measurements read for a change: the core of this lens.
4. **Ratings** (the three newest RPE and feel): discrete self-reports; their retest noise on similar sessions is
   measurable in principle.

What traen already knows (E-S183, E-S217): under *independent* Gaussian nights at a *generic* athlete's sizes the
shipped rules flag HRV concern (a 3-day streak) on 6.9 % of days, resting-HR 7-day high on 2.9 %, sleep 7-day low on
2.4 %; on the athlete's 2026 days the rates were 16.3 %, 9.9 % and 3.2 %. Not yet known: (a) the athlete's own
noise, separated from his slow real changes, rather than a generic size; (b) the single-endpoint HRV band word the
`latest` line prints (not the streak), whose threshold (0.5 spread) is narrower than the 7-day mean's own sampling
error under independence (0.38 spread from seven nights plus about 0.24 from the 28-night median); (c) the 3-night
mean beside each reading, which carries no band at all; (d) whether nights are independent (if the transient part
is autocorrelated, the independent-night null understates noise).

## Candidate questions

- **Q1 (chosen).** For the three overnight readings the brief's `latest` and `wellness` print (HRV band word,
  resting-HR and sleep 7-day words, and the 3-night means), what is the noise floor of each shown difference
  (7-day or 3-night mean minus its 28-night reference median) on this athlete's own data, and what share of the
  non-typical words, and of the shown 3-night gaps, lie within it? Consequence: these words sit first in the
  state the coach reads, and a word that is mostly noise invites a change of plan. Answerable: 4 years of resting HR
  and sleep, about 440 nights of HRV. Falsifiable: the share could come out small.
- Q2. Random disagreement between two load bases on the same run (hr_load vs pace load) as the noise of a week's run
  load and of week-over-week load differences. Set aside for now: the load gap is the pilot's thread 1 and the
  systematic part dominates; do it if time remains.
- Q3. Retest noise of session RPE on similar sessions (same workout type, similar minutes): about 100 rated runs a
  year (the pilot judged RPE too sparse to bound a negative); set aside.
- Q4. Sensitivity of time_in_zone_28d to its anchor's own typical error (E-S135: LTHR about 5 bpm): needs per-second
  streams the snapshot does not hold (zones are stored already binned); set aside.
- Q5. Whether CTL/ATL/TSB differences between weeks exceed the load model's error: dominated by the systematic
  basis question; set aside.

Hardest assumption of Q1: that the athlete's "noise" can be separated from real change in observational data with
no repeated measurement on the same night. Attack first: decompose each series into a persistent part and a
night-only part (local-level model; the successive-difference variance; the variogram), and see whether the
night-only part is stable across years and whether the persistent part is large enough that the 7-day words
mostly track it. If the decomposition is not identifiable, Q1 cannot be answered beyond E-S183's simulation.

## 2026-12-11: data (exploration window only)

Exported with `query_training_data` the three overnight readings for every day from 2022-01-01 to 2025-12-31 (the
exploration window; one string a month, `group_concat` of `hrv,rhr,sleep` per day over `days LEFT JOIN wellness`,
values cast to whole units as stored), saved in the private folder (`data/well_2022_2023.txt`,
`data/well_2024_2025.txt`). Every month's sums of the three columns were checked against a second query: all 48
match. Overnight HRV exists from late 2025 only (97 nights in the window); resting HR and sleep for all four years.
Recorded illness days (days.illness_id) were read for the window and left out as traen leaves them out. 2026 was **not** fetched before the prereg was frozen.

Known about 2026 before freezing (a leak to declare): E-S183 reports shares of 2026 days with an HRV concern (a 3-day
streak), a resting-HR 7-day high and a sleep 7-day low under the shipped rules, and the `wellness` call above showed
the latest 28 days' readings and words. Neither is the quantity tested below (single-endpoint word rates against a
null built from the year's own night deviations).

## 2026-12-11: exploration (exploratory, 2022-2025)

Code: `code/load.py`, `code/traen_rules.py` (traen's own functions), `code/rules_np.py` (numpy re-implementation),
`code/explore.py`, `code/nulls.py`, `code/explore_nulls.py`, `code/analysis.py`. Outputs in the private folder
(`explore_out.txt`, `explore_nulls_out.txt`, `explore_by_year.txt`, `power_years.txt`, `power_hrv.txt`).

- **Step 0, the re-implementation.** rules_np agrees with traen's `daily_baselines` and `_compute_hrv_endpoint` on
  every scored day (z to 1e-14; 0 word disagreements over 70 HRV, 1,416 resting-HR and 1,383 sleep days). A few
  edge days at the start of the data are scored by traen on a shorter history and not by rules_np; none inside a
  later window.
- **Step 1, word rates on real days** (non-typical share of scored days): HRV band 0.34 (70 days, the last of 2025),
  resting HR 0.21, sleep 0.13 (four years).
- **Step 2, decomposition.** A local-level fit (random-walk level plus night-only noise) puts most of the nightly
  variance in the night-only part: its SD is 0.96 of the total SD for HRV (97 nights), 0.67 for resting HR, 0.99 for
  sleep; resting HR alone carries a sizeable slowly moving level (its variogram keeps rising from lag 1 to lag 56),
  sleep has almost none and a weekday cycle (lag-7 autocorrelation of the one-step errors 0.32, the variogram dips at
  lag 7). The night-only SD of resting HR and sleep is stable across the four years (resting HR's within 0.8-1.25 of
  its four-year value, sleep's within 0.98-1.01). The decomposition is identifiable enough for the question: the
  hardest assumption holds for resting HR and sleep; for HRV it rests on one autumn.
- **Step 3, noise-only nulls** (constant level, the athlete's missing nights, device rounding; `gauss` at the
  night-only SD, `resample` from the night deviations about a centred 29-night rolling median, `weekly` the same
  within weekday). Non-typical word rate under the nulls against the real rate:
  - HRV band (±0.5 spreads): 0.28-0.31 under every null against 0.34 real. Arithmetic says why: a 7-day mean
    differs from a 28-night median by about 0.45 nightly spreads from sampling alone (0.38 from seven nights, 0.24
    from the median), so a ±0.5 band is crossed about one day in four by noise.
  - Resting HR (|z| >= 1): 0.04 under the nulls against 0.21 real: most words stand above noise, and they follow
    the slow level the decomposition found.
  - Sleep (|z| >= 1): 0.07-0.11 against 0.13 real, nearly all of it on the high side: the night deviations sit above
    the median on average (their mean is +0.18 spreads), so a 7-day mean compared with a 28-night median reads high
    by construction. The asymmetry is the instrument's distribution, not a change.
  - The 3-night mean beside each reading (no band printed): share of real days outside the noise-only null's central
    95 % interval (5 % from noise alone): HRV 0.04-0.08, sleep 0.07-0.13, resting HR 0.15-0.19.
- **Per exploration year** (the analysis to be frozen, `analysis.py`, resample null): resting-HR NOR (null rate over
  real rate) 0.10-0.30, its 95 % upper bound below 0.5 in 3 of 4 years; sleep NOR 0.67-1.04, its lower bound above 0.5
  in 3 of 4; sleep E3 0.04-0.10, its upper bound below 0.15 in 3 of 4.
- **Literature** (stated search: PubMed "HRV-guided training smallest worthwhile change", "heart rate variability
  guided training endurance" (34 hits, 6 abstracts read), two queries with no hits; one web search; the AIS HRV
  best-practice guide read through a fetching tool's summary). HRV-guided training sets an individual band of 0.5 x
  the within-athlete SD or CV around a baseline (Vesterinen 2016, doi:10.1249/MSS.0000000000000910, abstract; AIS
  guide: SWC = 0.5 x a rolling 60-day CV, which SD unspecified, the 0.5 unsupported, no false-positive rate given).
  None found reports how often such a band is crossed by noise alone on a wearable's nights, nor the mean-against-
  median asymmetry. Closest prior work: traen's own E-S183/E-S217 simulation (independent Gaussian nights at a
  generic athlete's sizes, streak words, not the single-endpoint band and not the athlete's own noise).

Decision: freeze two primaries where the exploration and a power simulation say the design can decide (the HRV band
word; the 3-night means of HRV and sleep), and the resting-HR word as a pre-specified control (a number the method
should find above noise). Power: `code/power_hrv.py` (synthetic years from the fitted model): H1 supported in 38 of
40 years at the fitted level change, 17 of 40 at twice it, 4 of 40 at three times it, never refuted; the exploration
years decided the 3-night sleep test in 3 of 4 and the resting-HR control in 2 of 4 at alpha 0.05/3 (hence alpha
0.025 for two primaries and the control as a secondary at 0.05, where it decided 3 of 4).

## 2026-12-12: prereg frozen, held-out data, confirmatory run (once)

Prereg frozen (`python -m research.lab register`, sha256 1dab94a39de7497b...). Then, and only then, fetched 2026
(2026-01-01 to the last day the snapshot holds) and the recorded illness days with `query_training_data`; saved
privately (`data/well_2026.txt`, `data/ill_2026.txt`); all 12 monthly sums match a second query. The rule left
recorded illness days out as traen does. `traen_rules.py` run on the window first (step 0's input).

Confirmatory run `heldout-2026` (ledger; log kept privately), exit 0:

- **Step 0.** rules_np and traen's functions: 0 word disagreements on 338 HRV, 341 resting-HR, 338 sleep days.
- **H1, HRV band word, NOR >= 0.5: undecided.** Real non-typical rate 0.58 (97.5 %: 0.43-0.70; low 0.26, high 0.32),
  null rate 0.30 (Monte-Carlo check 0.29); NOR 0.53 (0.43-0.71). The held-out year held far more non-typical HRV
  days than the exploration autumn (0.34), the "twice to three times the level change" case of the power simulation,
  where it foresaw mostly undecided.
- **H3, 3-night means of HRV and sleep, E3 < 0.15 for both: undecided.** Sleep passes on its own: E3 0.06
  (0.02-0.11). HRV: E3 0.15 (0.07-0.22), on the cut.
- **H2, the control, resting-HR word NOR < 0.5: supported.** NOR 0.15 (95 %: 0.10-0.29); real rate 0.20, null 0.03.
  The method finds a number above its noise where one is.
- **S1, sleep word NOR >= 0.5: supported under the frozen null** (0.85, 0.55-1.76), **not robust to the null**:
  0.45 (0.29-0.93) under `gauss`, 0.55 (0.35-1.13) under `weekly`. What moves it is the high side: the resample
  null keeps the night deviations' asymmetry and reproduces nearly all high sleep words (0.067 of days against 0.071
  real), while the symmetric nulls give 0.025. The low (adverse) side: real 0.038, nulls 0.019-0.029.
- **E7 / E3 (secondaries, 95 %, resample null):** HRV 0.22 (0.13-0.27) / 0.16 (0.08-0.21); resting HR 0.22
  (0.11-0.31) / 0.17 (0.08-0.25); sleep 0.07 (0.02-0.12) / 0.06 (0.02-0.11). Under `gauss` and `weekly` within
  0.05 of these, except sleep's E3 under `gauss` (0.14): sleep's own distribution is not Gaussian.
- **Noise-alone rates, the same in both windows and under all three nulls** (a property of the rule on this
  athlete's night-to-night variation): the HRV band is crossed on 0.29-0.31 of scored days (exploration 0.28-0.31),
  the resting-HR word fires on 0.02-0.03 (0.03-0.04), the sleep word on 0.05-0.10 (0.07-0.11).
- **Post hoc arithmetic, not a test** (from the frozen run's numbers): the HRV band (±0.5) lies inside the 7-day
  mean's own noise interval (about ±1.0 spreads under every null), so every day outside the interval also carries
  a word, and of the 2026 days with a non-typical HRV word about 0.62 (1 - 0.22 / 0.58) had a 7-day mean inside its
  noise interval.

No second confirmatory analysis: the question is answered as far as one held-out year can, and a second look at 2026
would be a rerun on spent data. Stopped at about two hours.
