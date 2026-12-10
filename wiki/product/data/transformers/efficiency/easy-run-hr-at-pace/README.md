---
summary: "The newest three weeks' easy runs' heart rate against a line fitted on the eight weeks before, in bpm."
intent: active
built: done
depends_on: [perceived-effort]
---

# Easy runs' HR at pace

An easy run is one recorded outdoors, 30 minutes or more, at 0.70 to 0.88 of the athlete's threshold
pace, its heart rate not from the wrist sensor. A straight line of heart rate on speed is fitted over the
easy runs of the 56 days before the newest 21; the figure is how many beats the newest runs sit above or
below it at their own speeds, their median. Beside it, each side's runs, median effort and feel, pace and
minutes. No word and no band: a higher figure can be fatigue, heat, illness or a break, a lower one
fitness or overload. With fewer than three runs a side, or a line that does not rise, there is no figure.
The dose's latest readings and week_review print it. WORKLOG D235.

## Works when

- AC-1: WHEN the newest runs sit a known number of beats above the line THEN that number prints, whatever their pace.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_runs_four_bpm_above_a_known_line_print_plus_four, tests/traen/analytics/test_hr_at_pace.py::test_a_slower_mix_on_the_same_line_reads_zero_where_the_speed_hr_ratio_falls
- AC-2: WHEN a side holds fewer than three runs, or the line does not rise THEN no figure prints, and the line says why.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_fewer_than_three_runs_a_side_print_no_figure, tests/traen/analytics/test_hr_at_pace.py::test_a_slope_not_positive_prints_no_figure_and_says_so, tests/traen/analytics/test_hr_at_pace.py::test_reference_runs_all_at_one_speed_fit_no_line, tests/traen/analytics/test_hr_at_pace.py::test_no_threshold_speed_says_so
- AC-3: WHEN a run is outside the pace band, under 30 minutes, indoors, self-reported, flagged or on the wrist sensor THEN it is not an easy run.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_the_speed_band_holds_both_its_ends, tests/traen/analytics/test_hr_at_pace.py::test_a_run_shorter_than_thirty_minutes_is_out, tests/traen/analytics/test_hr_at_pace.py::test_a_run_not_recorded_outdoors_is_out, tests/traen/analytics/test_hr_at_pace.py::test_a_run_on_the_wrist_sensor_is_out_and_moves_no_figure, tests/traen/analytics/test_hr_at_pace.py::test_a_flagged_run_one_without_hr_or_speed_and_a_ride_are_out
- AC-4: WHEN it prints THEN each side's runs, median effort and feel, pace and minutes stand beside it.
  verified: tests/traen/analytics/test_hr_at_pace.py::test_each_side_carries_its_runs_rpe_feel_pace_and_minutes
- AC-5: WHEN a week is reviewed THEN the figure reads to its last day, or today, and says what it is; with no easy run, nothing.
  verified: tests/traen/app/test_week_review_hr_at_pace.py::test_a_past_week_reads_to_its_sunday_and_says_what_the_line_is, tests/traen/app/test_week_review_hr_at_pace.py::test_the_running_week_reads_to_today, tests/traen/app/test_week_review_hr_at_pace.py::test_no_easy_run_on_either_side_adds_nothing, tests/traen/analytics/test_hr_at_pace.py::test_the_store_reads_21_days_against_the_56_before_on_the_pipelines_threshold
