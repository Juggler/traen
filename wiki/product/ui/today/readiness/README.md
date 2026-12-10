---
summary: "The latest HRV, resting heart rate and sleep against the athlete's own range, said in lines, never marked."
intent: active
built: done
depends_on: [wellness-baselines]
---

# Overnight

The Overnight panel reads one day: the newest of the last three that holds all of HRV, resting heart rate
and sleep, else the newest with any, dated beside the heading when it is not today. Its three figures sit in
one row, each label under its figure; one from another night is dated, and greyed past two days. No figure
carries a mark (WORKLOG D234). The sentence under them says each 7-day reading outside the range (either
side) with its direction (and HRV's streak); one night beyond the band on the adverse side when its channel
has no 7-day line; each unscored channel and why (too few nights in the 4 weeks before the last 7, a short
week, no reading); and that the three are within range only when all three were scored. Sleep is its
duration. No score, advice or load balance (TSB).

## Works when

- AC-1: WHEN only part of last night is synced THEN the newest day with all three channels is read, with its date.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_one_metric_synced_early_does_not_move_the_day_read, tests/traen/pages/dashboard/test_readiness.py::test_a_night_not_synced_yet_reads_the_day_before_with_its_date
- AC-2: WHEN an HRV concern and a resting heart rate rise fall on the day read THEN both lines are said and no figure is marked.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_an_hrv_concern_with_a_resting_hr_rise_marks_no_row_and_says_both_lines, web-tests
- AC-3: WHEN a 7-day reading is outside the range on either side, or one night beyond the band THEN the sentence says it, with no mark.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_a_7_day_mean_on_the_side_that_is_not_adverse_is_a_line_and_withholds_the_all_clear, tests/traen/pages/dashboard/test_readiness.py::test_one_extreme_night_is_a_line_and_no_mark
- AC-4: WHEN a figure's night is not the day read THEN it is dated, and greyed when over two days old.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_a_row_whose_night_is_not_the_day_read_carries_its_own_date, tests/traen/pages/dashboard/test_readiness.py::test_build_readiness_stale_when_old
- AC-5: WHEN a channel has too few nights in the 4 weeks before the last 7 days, a short week or no reading on the day read THEN the sentence names it and why.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_a_seven_day_mean_needs_fourteen_nights_before_its_seven, tests/traen/pages/dashboard/test_readiness.py::test_a_channel_too_short_to_score_is_named_and_withholds_the_all_clear, tests/traen/pages/dashboard/test_readiness.py::test_a_week_with_three_nights_missing_is_a_short_week_not_a_short_history, tests/traen/pages/dashboard/test_readiness.py::test_a_channel_with_no_reading_on_the_day_read_is_named
- AC-6: WHEN the athlete has no wellness readings THEN Today shows no Overnight panel.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_build_readiness_none_on_empty_db
