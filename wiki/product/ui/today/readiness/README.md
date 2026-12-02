---
summary: "The latest HRV, resting heart rate and sleep against the athlete's own range, marked by the week review's rule."
intent: active
built: done
depends_on: [wellness-baselines, adverse-wellness-day]
---

# Overnight

The Overnight panel reads one day: the newest of the last three that holds all of HRV, resting heart rate
and sleep, else the newest with any, dated beside the heading when it is not today. Its three figures sit in
one row, each label under its figure; one from another night is dated, and greyed past two days. Only on an
[adverse wellness day](../../../data/wellness/adverse-wellness-day/README.md) does a figure carry the words
Off range, on each channel that persists. The sentence under them says each 7-day reading outside the range
(either side) with its direction (and HRV's streak), one night beyond the band, and each channel it could not score
and why; that the three are within range only when all three were scored. No score, advice or load balance (TSB).

## Open questions

- How often does one channel off on its own show on a real athlete's days? The rate is unmeasured (E-S183).

## Works when

- AC-1: WHEN only part of last night is synced THEN the newest day with all three channels is read, with its date.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_one_metric_synced_early_does_not_move_the_day_read, tests/traen/pages/dashboard/test_readiness.py::test_a_night_not_synced_yet_reads_the_day_before_with_its_date
- AC-2: WHEN the week review reads the day as adverse THEN exactly its persistent channels carry Off range, and on no other day.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_the_chips_are_the_adverse_days_channels_on_every_day_of_a_series, tests/traen/pages/dashboard/test_readiness.py::test_an_hrv_concern_alone_is_a_line_and_with_a_resting_hr_rise_both_rows_chip
- AC-3: WHEN a 7-day reading is outside the range on either side, or one night beyond the band THEN the sentence says it, with no mark.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_a_7_day_mean_on_the_side_that_is_not_adverse_is_a_line_and_withholds_the_all_clear, tests/traen/pages/dashboard/test_readiness.py::test_one_extreme_night_is_a_line_and_no_chip
- AC-4: WHEN a figure's night is not the day read THEN it is dated, and greyed when over two days old.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_a_row_whose_night_is_not_the_day_read_carries_its_own_date, tests/traen/pages/dashboard/test_readiness.py::test_build_readiness_stale_when_old
- AC-5: WHEN a channel has a short history, a short week or no reading on the day read THEN the sentence names it and why.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_a_channel_too_short_to_score_is_named_and_withholds_the_all_clear, tests/traen/pages/dashboard/test_readiness.py::test_a_week_with_three_nights_missing_is_a_short_week_not_a_short_history, tests/traen/pages/dashboard/test_readiness.py::test_a_channel_with_no_reading_on_the_day_read_is_named
- AC-6: WHEN the athlete has no wellness readings THEN Today shows no Overnight panel.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_build_readiness_none_on_empty_db
