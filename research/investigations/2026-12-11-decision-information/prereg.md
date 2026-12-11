# Preregistration

Frozen with `python -m research.lab register <id>` before any confirmatory analysis; never edited after.
A change of plan is a new file (`prereg-amendment-1.md`), registered on its own, saying what changed and why.

## Hypothesis

The decision: on a training morning the coach keeps, eases or moves the day's session, and traen puts the
Overnight readings in front of it for that (the Overnight panel, `wellness`, plan_brief's `latest`). A reading
can only improve that decision if it says something about how the day's session will go that the coach does not
already know from the training log. Claim, for this athlete, steady runs and rides:

**H1 (primary, a bounded negative).** Beyond what the training log tells the coach (the athlete's recent
heart-rate-cost level, the load curve's TSB, the loads of the two days before, a finish after 22:00 the evening
before, days since the last session, the sport), the six Overnight readings as traen scores them (resting HR
and sleep: the night's z and the 7-day z; HRV: the trend's 7-day z and the night's z) explain **less than 4 %**
of the variation in the day's heart-rate cost at the same output; and sessions on mornings with any Overnight
line differ in heart-rate cost from other sessions by **less than 2.5 %**.

Why these margins (the utility assumed, stated so it can be changed): a coach would act on a predicted shift in
the session's heart-rate cost of about 2.5 % (about 3.5 beats at 140), the order of the day-to-day variation of
heart rate at a fixed submaximal output; a line on a fifth of mornings that shifted the cost by 2.5 % explains
0.2 x 0.8 x 0.025² / 0.0024 = 4.2 % of the outcome's variance (its exploration variance after the log, 0.0024 log
units²). Below 4 % no use of the readings moves the expected cost by a decision-relevant amount on a
meaningful share of mornings. The result is reported against other margins too.

**H2 (secondary).** For runs with a session RPE, the same six readings explain some of the RPE left after the
session's intensity ratio, its log duration, TSB and the day-before load (association in the held-out year).

**H3** is H1's second clause (the any-line contrast), decided with it.

## What would refute it

H1 fails (the readings carry decision-relevant information, or this test cannot exclude it) when the upper
bound of the exact 95 % interval of the readings' partial R² is 4 % or more, or the 95 % interval of the any-line
contrast reaches beyond ±0.025 log units. It is reversed (informative) when the F-test's Holm-adjusted p is
below 0.05 and the partial R² is 4 % or more.

## Data and split

Athlete tier, `query_training_data` over the owner's snapshot (data read 2026-12-11). Exploration: [the record's first day] to
2025-12-31 (all of it explored: features, the outcome model, the clip, the margins, the dry runs). Held out, never
fetched before this file is registered: **2026-01-01 to 2026-12-10** (day index 1826 to 2169), the year with HRV
throughout and RPE on nearly every run. The prequential secondary fits on every earlier session, exploration
years included. Files: `daily_h.csv` (one row a day 2026-01-01 to 2026-12-10, the same columns and checks as the
exploration's) and `sess_h.csv` (every run and ride with an efficiency figure in that window), written to the
private folder from the tool's answer and checked against counts and sums from a second query before the run.

Included sessions (`features.steady`): no recording anomaly, full data tier, average HR at least 90, at least 20
min, intensity ratio 0.65 to 1.00, an efficiency figure; an outcome needs 25 earlier sessions of its stratum in
the 365 days before; resting HR and sleep scored for the morning (both z's). The outcome is clipped at ±0.15 log
units. HRV z's that cannot be scored are set to 0 (no information). Nothing else is excluded; any recorded illness
[dates redacted] stays in. Sessions the athlete did not do are not in the data: the test is conditional on a
session having happened.

## Baseline

- What the coach knows without the readings: the training-log model above (the readings' partial R² is measured
  beyond it).
- Naive: the stratum's mean (the log's own skill over it is reported).
- traen's current method: the Overnight panel's lines as traen draws them (the any-line contrast: a 7-day resting
  HR at z ≥ 1, a 7-day sleep at z ≤ −1, the HRV trend below −0.5, one night of resting HR at z ≥ 1.5 or of sleep
  at z ≤ −1.5).

## Analysis

`confirm.py --eval-from 1826 --eval-to 2169 --holdout`, run once through `python -m research.lab confirm`.

1. Outcome (`features.py`): log(average HR) minus its prediction from an OLS on the same stratum's sessions in the
   365 days before (log output, log duration, temperature with an indoor dummy, elevation per km for raw-speed
   runs, a start before 10:00); strata: raw-speed runs, grade-adjusted runs, power rides.
2. H1 primary: in the held-out sessions, nested OLS of the clipped outcome on the log features with and without
   the six readings; the readings' partial R², its F-test, and its exact 95 % interval by inverting the noncentral F
   (Steiger & Fouladi); the residuals' lag-1 autocorrelation printed beside it. H3: the mean clipped outcome on
   sessions with any line minus without, with a moving-block bootstrap 95 % interval (block n^(1/3), 2,000 draws,
   seed 20261211).
3. H2: runs with an RPE in the held-out year; the same nested OLS for RPE (base: intensity ratio, log duration,
   TSB, the day-before load); F-test and exact interval.
4. Multiplicity: Holm over the two primary F-test p-values (H1, H2).
5. Secondary, reported and not decided on: the partial R² of resting HR and sleep alone and of HRV alone; by
   stratum; the prequential forecast skill (expanding-window OLS over every earlier session; ridge for RPE) with
   block-bootstrap intervals and one-sided sign-flip p-values; the in-sample bootstrap interval of the partial R²
   (inflated: an in-sample R² is biased upward, which is why the exact interval decides).

## Decision rule

- **H1 supported (no decision-relevant same-day information):** exact upper bound < 0.04 **and** the any-line
  contrast's 95 % interval inside (−0.025, +0.025).
- **H1 reversed (informative):** Holm-adjusted p < 0.05 and partial R² ≥ 0.04.
- **Detectable but below the margin:** Holm-adjusted p < 0.05 and partial R² < 0.04 with the upper bound ≥ 0.04,
  or the line contrast's interval excluding 0 while inside the margin.
- **Undecided:** anything else (the test could neither bound nor detect the effect).
- **H2:** informative when its Holm-adjusted p < 0.05; otherwise "not shown", its exact interval reported. At about
  100 runs a negative cannot be bounded below 4 %, so no negative is claimed for H2.
