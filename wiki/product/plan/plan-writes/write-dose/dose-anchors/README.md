---
summary: "The dose names each sport's thresholds with value, date and status, and recorded run load against planned."
intent: active
built: done
depends_on: [intensity-done]
---

# Dose anchors

Once per answer, after the time in zone done, the dose names each sport's load thresholds: the run's
threshold pace and heart rate, the ride's FTP and heart rate, the swim's CSS, each with its value, its own
date and how the threshold pipeline stands behind it, or none. Then, from five runs done as planned in the
last 60 days, the median of recorded over planned load, its spread and count, and what each side's load
rests on. A run outside the done band of its planned minutes does not count, nor a load from the duration
fallback. The brief prints it too. WORKLOG D230.

## Works when

- AC-1: WHEN thresholds are on record THEN each is named with value, date and status, a missing one none.
  verified: tests/traen/test_dose_anchors.py::test_each_anchor_with_its_value_date_and_status_and_none_when_nothing_is_on_record
- AC-2: WHEN five runs pair THEN it prints "median 0.87 of planned" with n, IQR and both sides' bases.
  verified: tests/traen/analytics/test_load_calibration.py::test_the_median_its_quartiles_and_both_sides_bases, tests/traen/test_dose_anchors.py::test_the_run_calibration_closes_the_line
- AC-3: WHEN fewer than five runs pair THEN nothing is printed.
  verified: tests/traen/analytics/test_load_calibration.py::test_below_five_pairs_nothing_is_printed, tests/traen/analytics/test_load_calibration.py::test_four_measured_pairs_print_nothing_whatever_else_was_run
- AC-4: WHEN a run was cut short or its load is the duration fallback or the plan's estimate THEN it does not pair.
  verified: tests/traen/analytics/test_load_calibration.py::test_only_runs_done_as_planned_on_a_measured_load_pair
- AC-5: WHEN the time in zone names a threshold this line names THEN by name alone; an earlier one with its value.
  verified: tests/traen/analytics/test_intensity_done.py::test_an_ftp_change_inside_the_window_names_both_anchors
