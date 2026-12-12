# Preregistration

Frozen with `python -m research.lab register <id>` before any confirmatory analysis; never edited after.
A change of plan is a new file (`prereg-amendment-1.md`), registered on its own, saying what changed and why.

## Hypothesis

The overnight readings the dose's `latest` line and the `wellness` tool print first (traen/analytics/latest_readings.py,
wellness_view.py) carry a word scored on a 7-day mean against the 28 nights before its seven, and beside it the last
three nights' mean with no band. On this athlete's held-out nights:

- **H1 (primary).** The HRV band's non-typical word (`low_outside` or `high_outside`, at ±0.5 robust nightly
  spreads) is mostly what noise alone produces: NOR, the non-typical rate under the noise-only null divided by the
  non-typical rate on the real days, is at least 0.5.
- **H3 (primary).** The 3-night means of HRV and of sleep duration mostly lie inside their own noise: E3, the share of
  real days whose 3-night mean minus the reference median lies outside the noise-only null's central 95 % interval,
  is below 0.15 for both (noise alone gives 0.05).
- **H2 (pre-specified control, secondary).** The resting-HR 7-day word stands mostly above noise: its NOR is below
  0.5. It shows that the method can find a number above its noise; it is not a claim the investigation rests on.

(The numbering keeps the exploration's; H2 moved to the secondaries after the power check, `log.md`.)

## What would refute it

- H1: the upper bound of NOR's interval below 0.5 (most HRV words would then be more than noise).
- H3: either metric's E3 lower bound above 0.15 (its 3-night mean leaves its noise band on more than about one day
  in seven).
- H2: NOR's lower bound above 0.5 (the control fails: the method then finds even resting HR's words to be noise, and
  H1 and H3 lose their contrast).

## Data and split

Athlete tier, the owner's own data through `query_training_data`, read only: for every day, `overnight_hrv_ms`,
`resting_hr_bpm` and `sleep_duration_min` (`days LEFT JOIN wellness`, cast to whole units as stored), and the days with
a recorded illness (`days.illness_id IS NOT NULL`). Saved privately as `data/well_2026.txt` (same format as the
exploration files) and `data/ill_2026.txt`; monthly sums checked against a second query before the run.

- Exploration (spent): every night to 2025-12-31.
- Held-out (confirmatory): the days from 2026-01-01 to the last day the snapshot holds when it is fetched; the 34
  nights before 2026-01-01 serve as history only (they are exploration nights).
- Excluded: every day that is a recorded illness day or has one among the 34 nights before it (traen's references
  then reach back further, which rules_np does not re-implement), and days with no scored reading (traen's own
  scoring rules: 5 of 7 nights; the reference's 14 nights, HRV's 21; the 3-night mean only with all three nights).

## Baseline

traen's current method is the object measured: its words and means, computed by `code/rules_np.py`, which must agree
with traen's own functions (`code/traen_rules.py`, run first with traen's .venv) on every held-out scored day with zero
word disagreements, or the analysis uses traen's words instead and says so. The naive baseline is the noise-only
null itself: a constant level plus the year's own night deviations, under which every word and every 3-night gap is
noise by construction; 5 % is E's rate under it. Secondary nulls: `gauss` (independent Gaussian nights at the
night-only SD of a local-level fit on the window) and `weekly` (deviations resampled within weekday).

## Analysis

`code/confirm.py`, run once under `python -m research.lab confirm 2026-12-11-shown-numbers-noise --name heldout-2026`:

0. Validity: rules_np against traen's functions on the held-out scored days (word sign disagreements per metric).
1. Primaries, `resample` null (`code/nulls.py`: the night deviations from the centred 29-night rolling median of
   the held-out window and its 34-night history, drawn independently with replacement, the real missing nights
   kept, device rounding to whole ms, bpm and minutes; 400 simulated windows, seed 11), on the held-out scored days:
   - NOR = null non-typical rate / real non-typical rate; interval: the real rate's moving-block bootstrap
     (`research.lab.stats.block_bootstrap_ci`, block 28 scored days, 4,000 draws, seed 0), the null rate held fixed
     (its Monte-Carlo error printed from an independent 100-window run);
   - E3 per metric, its moving-block bootstrap interval (block 28, 4,000 draws, seed 2);
   - Two primaries, Bonferroni: each interval at alpha 0.025 (97.5 %).
2. Secondaries at alpha 0.05 (95 %), descriptive except the control's rule: H2; the sleep word's NOR (S1, NOR >= 0.5);
   E7 (the 7-day mean's share outside its null 95 % interval) and E3 for every metric; low and high word rates apart;
   all of it again under the `gauss` and `weekly` nulls (200 windows).

## Power

- H1: synthetic HRV years from the local-level model fitted on the exploration nights (`code/power_hrv.py`, 40 years
  each, 340 nights, 2 % missing): supported in 38 of 40 at the fitted rate of real level change (median NOR 0.82), in
  17 of 40 at twice it (0.62), 4 of 40 at three times it (0.52); never refuted. If 2026 holds much more real HRV
  change than the exploration autumn, H1 will likely end undecided, which is then its result.
- H3: the sleep test decided in 3 of 4 exploration years at alpha 0.05/3 (upper bounds 0.13, 0.08, 0.11; 0.17 in the
  fourth); HRV's E3 was 0.05 on 75 exploration days, and the held-out year has about four times as many.
- H2: decided in 3 of 4 exploration years at alpha 0.05, 2 of 4 at alpha 0.05/3.

## Decision rule

- H1 supported if NOR's 97.5 % lower bound exceeds 0.5; refuted if its upper bound is below 0.5; else undecided.
- H3 supported if both metrics' E3 97.5 % upper bounds are below 0.15; refuted if either lower bound exceeds 0.15;
  else undecided.
- H2 (control) supported if NOR's 95 % upper bound is below 0.5; failed if its lower bound exceeds 0.5; else
  undecided. A failed control is reported beside H1 and H3 and weakens both.
- A step-0 disagreement is reported and the analysis is rerun on traen's words, once, with that reason in the ledger.
- What a supported H1 or H3 would mean, and what it would not: on this athlete's nights in 2026, that number's
  movement is mostly the size noise alone produces, so shown without a band it invites the reader to read noise; it
  does not show that a different band would change a coaching decision, nor anything about another athlete.
