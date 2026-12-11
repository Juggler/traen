# Log: 2026-12-11-decision-information

Append-only, newest last: what was tried, what it showed, what was dropped and why. Exploratory results are
labelled exploratory. Numbers that are an athlete's own values stay in the private folder (research/README.md,
"Data"); this log says where they are.

## 2026-12-11, orientation (about 20 min)

Read: research/README.md, the lenses, the session file, my folder; the athlete-notes skill; the docstrings of
athlete_overview, week_review, wellness, training_load, plan_brief; traen/pages/dashboard/readiness.py;
wellness_view.py's scoring (7-day mean z against the 28 nights before its seven, spread = max(1.4826 MAD, floor);
MILD at |z| >= 1; the HRV trend's band at z < -0.5, concern after 3 days, alarm after 5 days below -2);
execution_flags.py (the headroom veto); recovery-readiness.md; E-S80, E-S98, E-S183, E-S184, E-S215, E-S216,
E-S220, E-S221, E-S223. findings.md and agenda.md are empty (first session).

Structural profile of the athlete's snapshot (counts only, through query_training_data): HRV only from late 2025
(97 nights in 2025, 342 in 2026); resting HR and sleep near-daily from 2022 (partial 2021); session RPE on 52
sessions in 2025 and 130 in 2026 (nearly every 2026 run); planned sessions only from 2026-06 (about 50 missed);
illness records too few to use; threshold history of a handful of protocol tests (2026).

### Decisions an AI coach makes with traen, and what each rests on today

1. Today's session: keep, ease off or move. Rests on the Overnight readings (HRV trend, resting HR and sleep
   7-day lines; plan_brief's `latest`; the evening clause), check-ins, illness record, recent sessions.
2. The week's dose: raise, hold, unload. Rests on the brief's dose, training_load (CTL/ATL/TSB, "never readiness
   thresholds on their own"), plan_audit's ramp, week_review's execution flags (headroom vetoed by any
   persistently adverse channel).
3. When to retest a threshold. Rests on the threshold pipeline's staleness and execution_exceeds_zones.
4. How to treat missed sessions or a missed week. Rests on planned_sessions status and the load curve.
5. Whether to ask the athlete (a check-in). Rests on all of the above.

### Candidate questions

- C1. Do the Overnight readings, as traen scores them, forecast how that day's session goes (its heart-rate cost
  at the same output; its RPE for its intensity) better than what the coach already knows from the training log
  and the session's conditions? The prerequisite of any same-day readiness decision; a forecast-skill
  (value-of-information) test, sign-agnostic, data for it since 2021 (resting HR, sleep) and 2025-26 (HRV, RPE).
- C2. Does one short night change the next session ("moving a session after one short night": untested in
  recovery-readiness.md)? A special case of C1 (sleep only).
- C3. Do the readings anticipate training disruptions (unplanned multi-day gaps)? Rare events, confounded by
  travel; too few recorded illnesses for an illness outcome.
- C4. How often do the rules on offer (HRV band, resting-HR multi-night rise, sleep 7-day low, TSB, the
  execution flags) flip a keep decision, and do they agree beyond chance? Partly answered by E-S183's shares
  (any channel 23.7 % of days against 11.7 % under independent noise).
- C5. When is a threshold retest worth its hard day (expected drift against test noise)? Set aside: a handful of
  protocol tests, and the load-model researcher's seed holds the thresholds.
- C6. Does the athlete already self-regulate on his readings (less training after a bad night)? If so, a
  coach's ease-off advice duplicates him. Observational and confounded; descriptive at best.
- C7. What predicts a missed planned session? About 50 misses; small.
- C8. Does the readiness state at the time of a hard block change that block's fitness response (the premise of
  HRV-guided dosing)? The most consequential, but observational, an outcome as noisy as EF trends and power far
  too low for an interaction at n = 1.

Chosen: C1 (C2 inside it), because it tests the assumption every same-day use of the readings rests on, has the
most data, can come out either way, and is open for an individual (group studies: one morning rating moves the
day's output by about 2 %, Govus 2018; "a 7-day signal speaks to the block more than to whether today's intervals
go ahead", recovery-readiness.md). Split fixed now, before any analysis: exploration 2021-01-01 to 2025-12-31;
held out 2026-01-01 to 2026-12-10 (the year with near-complete HRV and RPE). HRV is explored only on its late-2025
nights.

## 2026-12-11, exploration data (about 15 min)

Fetched through query_training_data, exploration window only (2021-01-01 to 2025-12-31), saved under the private
folder `data/`: `daily_p1.csv`, `daily_p2.csv` (one row a day from the first day with any load, in 2021:
resting HR, sleep minutes, overnight HRV, the day's load, the day's last finish in minutes after midnight) and
`sess_p1.csv`, `sess_p2.csv` (every run and ride with an efficiency figure: 855 sessions). Each file was written
from the tool's answer and checked against counts and column sums computed by a second SQL query over the same
range: all match exactly. Day index i = days since 2021-01-01; the held-out year starts at i = 1826.
Nothing from 2026 has been fetched beyond the structural counts in the orientation entry.

## 2026-12-11, exploration (exploratory, all on 2021-2025; about 25 min)

Code: `features.py` (the outcome and what the coach knew that morning), `explore.py`; diagnostics and their
outputs are in the private folder (`explore_1.txt`, `diag1.py`/`diag1.txt`, `diag2.py`/`diag2.txt`,
`dryrun_2025*.txt`).

- Outcome: the session's heart-rate cost anomaly (log average HR minus a past-only OLS prediction from its output
  and conditions). 644 steady sessions (514 raw-speed runs, 127 rides, 3 grade-adjusted runs). Rides carry heavy
  outliers (SD about 3.4 times the robust SD; runs 1.2 times): the outcome is clipped at ±0.15 log units from here.
- Is there signal to find? Runs: the mean of the previous 3 to 5 run residuals correlates about +0.22 with the
  next (a slow component the 365-day conditions model leaves); same-day and next-day pairs of sessions do not
  correlate (r about 0.02). So a recent-level term belongs to what the coach already knows.
- Prequential, expanding-window OLS, evaluated 2023-2025 (482 sessions): the recent level gives 6.3 % skill over
  the stratum mean; the training log adds nothing beyond it (6.2 %); the four resting-HR and sleep readings add
  -1.0 % (95 % block-bootstrap interval of the gain as a share of the log's MSE -3.0 % to +0.6 %; one-sided
  sign-flip p 0.86). Univariate correlations of the clipped outcome with any reading are below 0.09 in absolute
  value; with TSB and the day-before load about 0.11.
- Lines: sessions on mornings with any line (114 of 623) differ from the others by +0.0002 log units.
- RPE: only 39 runs with an RPE in 2021-2025 (RPE residual SD 1.7 points); exploratory correlations with the
  readings up to 0.27 in absolute value (short sleep with higher RPE, the literature's direction), none
  distinguishable from 0 at this n.
- Design changes made on the exploration data, before any held-out look: (1) the outcome clip; (2) the recent
  level added to the log; (3) a dry run of the confirmatory script on 2025 showed that prequential skill punishes
  HRV for estimation noise (its coefficients learned from about two months of sessions: skill -7 %), so the
  primary measure became the readings' in-year partial R², the most a forecast built on them could gain; (4) its
  block-bootstrap interval is inflated (an in-sample R² is biased upward; on 2025 the interval sat above the null
  expectation), so the decision uses the exact interval from the noncentral F; under no effect at about 300
  sessions its upper bound is near 3 %, so the rule can come out either way. On 2025 (249 sessions, two months of
  HRV) the dry run gave a partial R² of 3.6 %, exact interval 0 to 6.9 %, p 0.19: it would have been undecided.
- Margins fixed from a stated utility (prereg.md): 4 % of variance; 2.5 % heart-rate cost for the line contrast.

## 2026-12-11, held-out data (after registration)

prereg.md frozen (ledger, sha256 eab294ff7581c701…). Then, for the first time, fetched the held-out year
2026-01-01 to 2026-12-10: `daily_h.csv` (344 days) and `sess_h.csv` (228 runs and rides), both checked against a
second query's counts and sums (all match). The raw rows passed through the context once, when fetched and
written; nothing was computed on them before the confirmatory run below.

## 2026-12-11, confirmatory run (ledger `heldout-2026`) and what it is worth (about 25 min)

Run once through `python -m research.lab confirm` under prereg.md (exit 0; the output log is in the private folder,
its sha256 in the ledger). 156 sessions entered the evaluation (100 runs, 56 rides; 49 on a morning with an
Overnight line), about half the 300 the margins were sized for: many of the year's rides sit under the 0.65
intensity-ratio floor, and the grade-adjusted run stratum reaches its 25-session minimum only some weeks into the
year. Partial R² is a share of the outcome's variance left after the training-log model.

- H1: the six readings' partial R² 0.013, exact 95 % interval 0 to 0.017; F(6, 142) = 0.31, p 0.93. Residual
  lag-1 autocorrelation +0.04, so the F-test's independence assumption is not visibly broken. The in-sample
  block-bootstrap interval (0.010 to 0.116) is inflated, as the dry run showed.
- H3: sessions on a morning with any line minus the others, +0.0039 log units (95 % interval -0.0117 to +0.0206):
  inside the ±0.025 margin.
- **Decision by the frozen rule: H1 supported** (upper bound under 0.04 and the contrast inside the margin).
- Secondary, not decided on: resting HR and sleep alone 0.004 (0 to 0.007, p 0.96); HRV alone 0.011 (0 to 0.057,
  p 0.43); grade-adjusted runs (95 sessions) 0.020 (0 to 0.023); rides (56) 0.049 (0 to 0.073). Prequential: the
  log model beats the stratum mean by 9.8 %; adding the six readings makes the forecast worse by 5.9 % (95 %
  interval of the gain -11.5 % to -1.0 %; the HRV coefficients learned from about two months of earlier sessions,
  as the 2025 dry run foresaw); adding resting HR and sleep only, -1.7 % (-4.9 % to +1.2 %; sign-flip p 0.86).
- H2 (RPE, 100 runs): partial R² 0.075 (0 to 0.137), F(6, 89) = 1.20, p 0.31; ridge prequential -3.2 % (-34 % to
  +24 %, 38 earlier runs to learn from). Holm-adjusted p: H1 0.93, H2 0.63. **H2 not shown**, neither way.

What the verdict is worth, computed after the run from the degrees of freedom alone (`null_precision.py`, no data
read): F = 0.31 sits at the 6.9th percentile of its null distribution, and a low F makes the exact interval short.
At the null's median F the same procedure bounds the six readings at 0.072 (resting HR and sleep 0.063, HRV
0.052), and only 19 % of null samples give a bound under 0.04: at 156 sessions the design's typical resolution was
about 7 %, not the 4 % the margin asks; about 290 sessions bring the median null bound under 4 %. The verdict
stands by the rule and is reported as such, but it rests partly on a low draw. What supports it independently of
that draw is the prequential secondary for resting HR and sleep: a forecast learned on every earlier year gains at
most 1.2 % of the log's error in the held-out year (95 % upper end; at most 0.6 % in the exploratory 2023-2025
run). HRV has no such support (its in-year upper bound 5.7 %, and too little history to learn it).

Not done: robustness to the choices the plan did not need (no clip, a wider intensity band, complete-case HRV
rather than zero-filling, dropping any illness days, another conditions window). Each is another look at a spent
held-out year; left to the reviewer, or to new data. The second confirmatory slot is unused.

Privacy: three lines of the orientation and data entries above were edited after the fact (athlete-tied dates
and details). The frozen prereg.md still named two athlete-tied dates, which research/README.md's data rule keeps out of research/;
not edited, since an edit breaks the freeze; flagged to the principal.

### Closest prior work (literature search, about 10 min)

PubMed, 2026-12-11. Two long queries (same-day HRV and session performance; wearable resting HR, sleep and the
day's exercise HR) and "submaximal heart rate daily readiness runners" returned nothing. "HRV-guided training
endurance": 13 hits, titles screened, 8 abstracts read. "daily wellness questionnaire training performance
athletes": 677 hits, first 15 titles screened, 1 abstract read (Buchheit 2014); Govus 2018 fetched by its PMID,
known from recovery-readiness.md. "heart rate variability wearable free-living
exercise heart rate individual": 13 hits, 8 abstracts read, none on point. Abstracts only, no full texts; plus
recovery-readiness.md (the plugin's graded theme), read in full at orientation.

- Govus et al. 2018 (PMID 28488913): within athletes, pre-session wellness against that session's load and s-RPE;
  trivial associations (one wellness-z unit, +2.3 % player load). The nearest design, same direction.
- Düking et al. 2021 (PMID 34489178), meta-analysis of HRV-guided against predefined endurance training (8
  studies, 198 participants): submaximal physiological parameters g 0.30 (95 % CI 0.03 to 0.56), performance and
  VO2peak small and not significant. A decision rule over weeks, not same-day information: not contradicted here.
- Buchheit 2014 (PMID 24578692): submaximal exercise HR as a monitoring marker, read against its error and the
  smallest important change; the margin here follows that logic.
- Schaffarczyk & Sperlich 2026 (PMID 42724227): the limit of HRV-guided training is the decision framework that
  turns a reading into a prescription, not the data; this is one value-of-information check of such a framework.
- Figueiredo et al. 2023 (PMID 36940300): 36 recreational runners, 5 weeks; self-report-guided training improved
  5-km time more than HRV-guided or predefined training.

Not found: a within-athlete test of whether a morning's readings carry information about that day's submaximal
heart rate beyond the training log. The search was short and PubMed only, so "not found" is not "does not exist".
