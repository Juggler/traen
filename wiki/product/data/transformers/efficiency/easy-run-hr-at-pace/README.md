---
summary: "Easy runs' heart rate at pace, the newest three weeks against the eight before, on the athlete's own slope, in bpm."
intent: active
built: done
depends_on: [perceived-effort]
---

# Easy runs' HR at pace

An easy run is one recorded outdoors with a GPS fix, not on a trail, 30 minutes or more, at 0.70 to
0.88 of threshold pace, its heart rate not from the wrist sensor. Each run's heart rate is read less its
speed times the athlete's own slope, in beats per metre a second: resting heart rate plus 26 to
threshold heart rate, over threshold pace. The figure is the newest 21 days' median of it against the 56 days' before, in
beats, an older run on a recorded ill day left out; beside it each side's runs, effort, feel, pace and
minutes. No word: higher can be heat, illness, a break or a block not absorbed, lower fitness or
overload. With fewer than three runs a side, no threshold or resting heart rate, or that slope at 0 or
below, no figure. The brief and week_review print it. WORKLOG D235.

## Works when

- AC-1: WHEN the newest runs sit a known number of beats above the anchors' line THEN that number prints, whatever their pace or how long the older runs were.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_runs_four_bpm_above_the_anchors_line_print_plus_four, tests/traen/analytics/test_hr_at_pace.py::test_a_slower_mix_on_the_same_line_reads_zero_where_the_speed_hr_ratio_falls, tests/traen/analytics/test_hr_at_pace.py::test_a_long_runs_drift_the_fitted_line_took_up_reads_zero_on_k, tests/traen/analytics/test_hr_at_pace.py::test_the_figure_is_minus_k_times_the_published_index_change
- AC-2: WHEN a side holds fewer than three runs, no lactate threshold or resting heart rate stands, or the first is not over 26 above the second THEN no figure prints, and the line says why.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_fewer_than_three_runs_a_side_print_no_figure, tests/traen/analytics/test_hr_at_pace.py::test_no_lthr_or_no_resting_hr_prints_no_figure_and_says_why, tests/traen/analytics/test_hr_at_pace.py::test_an_lthr_at_or_below_the_hr_standing_is_no_k_and_says_why, tests/traen/analytics/test_hr_at_pace.py::test_the_store_says_which_anchor_is_missing, tests/traen/analytics/test_hr_at_pace.py::test_no_threshold_speed_says_so
- AC-3: WHEN a run is outside the pace band, under 30 minutes, indoors, without a GPS fix, self-reported, on a trail, flagged or on the wrist sensor THEN it is not an easy run.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_the_speed_band_holds_both_its_ends, tests/traen/analytics/test_hr_at_pace.py::test_a_run_shorter_than_thirty_minutes_is_out, tests/traen/analytics/test_hr_at_pace.py::test_a_run_not_recorded_outdoors_is_out, tests/traen/analytics/test_hr_at_pace.py::test_a_run_without_a_position_fix_is_out_and_moves_no_figure, tests/traen/analytics/test_hr_at_pace.py::test_a_trail_run_is_not_an_easy_run_and_moves_no_figure, tests/traen/analytics/test_hr_at_pace.py::test_a_run_on_the_wrist_sensor_is_out_and_moves_no_figure, tests/traen/analytics/test_hr_at_pace.py::test_a_flagged_run_one_without_hr_or_speed_and_a_ride_are_out
- AC-4: WHEN it prints THEN each side's runs, median effort and feel, pace and minutes stand beside it.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_each_side_carries_its_runs_rpe_feel_pace_and_minutes
- AC-5: WHEN a week is reviewed THEN it reads to its last day, or today, and says what it is; nothing with no easy run or before the week; a read that raises says so here and in the brief.
  verified: tests/traen/app/test_week_review_hr_at_pace.py::test_a_past_week_reads_to_its_sunday_and_says_what_the_line_is, tests/traen/app/test_week_review_hr_at_pace.py::test_the_running_week_reads_to_today, tests/traen/app/test_week_review_hr_at_pace.py::test_no_easy_run_on_either_side_adds_nothing, tests/traen/app/test_week_review_hr_at_pace.py::test_a_week_not_begun_has_none, tests/traen/app/test_week_review_hr_at_pace.py::test_a_read_that_raises_costs_that_line_alone, tests/traen/test_dose_anchors.py::test_an_hr_at_pace_read_that_raises_answers_its_own_line_and_the_state_stands, tests/traen/analytics/test_hr_at_pace.py::test_the_store_reads_21_days_against_the_56_before_on_the_pipelines_anchors, tests/traen/analytics/test_hr_at_pace.py::test_k_on_the_store_is_25_3_from_an_lthr_of_171_and_a_median_of_46_5
- AC-6: WHEN an older run falls on a recorded ill day THEN it is left out and the figure reads as without it; where illness cannot be read, it stays.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_a_reference_run_on_a_recorded_ill_day_is_left_out_and_moves_no_figure, tests/traen/analytics/test_hr_at_pace.py::test_a_reference_without_the_ill_run_reads_the_same, tests/traen/analytics/test_hr_at_pace.py::test_a_role_that_cannot_read_the_plan_store_keeps_every_run_and_night
