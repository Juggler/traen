---
summary: Each metric against the athlete's own usual range; a missing day says why.
intent: active
built: done
---

# Wellness baselines

Each reading is set against the athlete's own range: the median and a robust spread of the
last 28 days (the chronic band) and of the last 7 (the acute band), HRV on a log scale. Each metric's spread has
a floor, so a flat metric turns no ordinary dip extreme. A reading is normal, or
mildly, strongly or extremely high or low.

A band's standing grows with days observed: unavailable below 14 of 28, then provisional, established from
21, strong from 26. HRV also has a 7-day trend against its 28-day reference, (watch, concern,
alarm). A whole-day reading (stress, lowest Body Battery) waits for the day's end. A hole names its recorded
reason: not worn, no signal, not at Garmin, a vendor failure. A recorded
[illness](../../../plan/memory/illness-record/README.md)'s days leave the 28-day figures as an ill gap,
which reach back up to 56 days.

## Works when

- AC-1: WHEN a band holds 13, 14, 21 or 26 observed days THEN it reads unavailable, provisional, established or
  strong.
  verified: tests/traen/analytics/test_wellness_baselines.py::test_ladder_boundaries
- AC-2: WHEN a metric has had no spread for 28 days THEN a reading is scored against the metric's floor.
  verified: tests/traen/analytics/test_wellness_baselines.py::test_a_band_with_no_spread_is_scored_against_the_floor_neither_refused_nor_forced_normal
- AC-3: WHEN days in a row were not worn THEN the hole is one span naming that reason.
  verified: tests/traen/analytics/test_wellness_unobserved.py::TestTheHoleIsNamed::test_a_contiguous_hole_becomes_one_span_with_its_recorded_reason
- AC-4: WHEN a recorded illness's days fall in the 28 days THEN they leave the chronic band, counted as an ill
  gap, and the night after reads against the days outside it.
  verified: tests/traen/analytics/test_wellness_illness_baselines.py::test_left_out_the_night_after_reads_at_least_mild_and_seven_nights_are_counted_out, tests/traen/analytics/test_wellness_illness_baselines.py::test_the_reference_reaches_back_at_most_56_days
- AC-5: WHEN an ill day is read THEN its own reading, the 7-day mean, the acute band and the HRV trend keep it.
  verified: tests/traen/analytics/test_wellness_illness_baselines.py::test_the_ill_nights_stay_in_the_acute_band_and_the_seven_day_mean, tests/traen/analytics/test_wellness_illness_baselines.py::test_an_ill_night_keeps_its_own_reading_and_z_against_the_reference_without_illness, tests/traen/analytics/test_wellness_illness_baselines.py::test_the_hrv_reference_leaves_the_ill_nights_out_and_says_how_many
