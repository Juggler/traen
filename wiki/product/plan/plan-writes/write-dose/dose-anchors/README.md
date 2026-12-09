---
summary: "The dose names each sport's thresholds with value, date, status and age; the brief, recorded run load against planned."
intent: active
built: done
depends_on: [intensity-done]
---

# Dose anchors

Once per answer, after the time in zone done, the dose names each sport's load thresholds (the run's
threshold pace and heart rate, the ride's FTP and heart rate, the swim's CSS), each with its value, own date,
how the threshold pipeline stands behind it and, where it says more, how old its evidence is; unsupported when
none is selected. The brief adds a line: from five runs done as planned in the last 60 days, the median of
recorded over planned load, its spread and count, and the bases each side rests on. A run outside the done
band of its planned minutes does not count, nor one recorded on anything but power, heart rate or pace; a
session recorded twice counts once. A line that cannot be read says so, and the rest stands. WORKLOG D230.

## Works when

- AC-1: WHEN thresholds are on record THEN each is named with value, date, status and an aging band, a missing
  one unsupported.
  verified: tests/traen/test_dose_anchors.py::test_each_anchor_with_its_value_date_status_and_band_and_unsupported_when_nothing_is_selected
- AC-2: WHEN five runs pair THEN the brief prints "median 0.87 of planned" with n, IQR and two bases a side on
  its own line, and a session write's answer does not.
  verified: tests/traen/analytics/test_load_calibration.py::test_the_median_its_quartiles_and_both_sides_bases, tests/traen/analytics/test_load_calibration.py::test_each_side_names_two_bases_and_counts_the_rest_together, tests/traen/plan_items/test_brief.py::test_the_dose_and_the_weeks_back_and_ahead_fit_their_mark_at_their_largest, tests/traen/test_dose_anchors.py::test_the_calibration_is_the_brief_s_alone
- AC-3: WHEN fewer than five runs pair THEN nothing is printed.
  verified: tests/traen/analytics/test_load_calibration.py::test_below_five_pairs_nothing_is_printed, tests/traen/analytics/test_load_calibration.py::test_four_measured_pairs_print_nothing_whatever_else_was_run
- AC-4: WHEN a run was cut short or its load is the duration fallback, the plan's estimate, an RPE or a stated
  load THEN it does not pair, and a session recorded twice pairs once.
  verified: tests/traen/analytics/test_load_calibration.py::test_only_runs_done_as_planned_on_a_load_measured_on_the_run_pair_once
- AC-5: WHEN the time in zone names a threshold this line names THEN by name alone; an earlier one with its value.
  verified: tests/traen/analytics/test_intensity_done.py::test_an_ftp_change_inside_the_window_names_both_anchors
- AC-6: WHEN the anchors or the calibration cannot be read THEN that line says so and the rest of the state
  stands.
  verified: tests/traen/test_dose_anchors.py::test_an_anchors_read_that_raises_answers_its_own_line_and_the_state_stands, tests/traen/test_dose_anchors.py::test_a_calibration_read_that_raises_answers_its_own_line_and_the_state_stands
