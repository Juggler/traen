---
summary: Finds a doubtful heart-rate stretch and lays an undoable correction over it; the recording stays as sent.
intent: active
built: partial
---

# Heart-rate corrections

Code looks at every recording's heart rate against its own power and notes what looks off: a high
start that falls at steady output, a sudden change at steady output, a reading too low while working.
A finding only notes; nothing is changed by it.

A correction lies over a stretch of one recording: the heart rate there is either estimated from the
same recording's power, or has no reading. Only the load, zone minutes and the average read an
estimate; the maximum, efficiency, drift, lap heart rates and every threshold read measured seconds.
Pace, power and the watch's own figures never change, and undo brings every figure back.

Built so far: findings, the estimate and corrections the operator applies and undoes. The judging
model, the screens and switching it on are to come.

## Works when

- AC-1: WHEN a recording starts high and falls at steady output THEN a finding notes the stretch.
  verified: tests/traen/hr_quality/test_detector.py::test_a_start_plateau_ending_in_a_fall_at_steady_output_is_found
- AC-2: WHEN heart rate drifts late or follows a change of power THEN no finding is raised.
  verified: tests/traen/hr_quality/test_detector.py::test_late_drift_is_not_a_finding, tests/traen/hr_quality/test_detector.py::test_a_real_change_of_output_with_its_heart_rate_response_is_not_a_finding
- AC-3: WHEN a correction is applied and then undone THEN every stored figure is back as before.
  verified: tests/traen/hr_quality/test_corrections_service.py::test_apply_changes_only_the_allowed_columns_and_undo_restores_every_stored_figure
- AC-4: WHEN a stretch is corrected THEN pace and power figures stay identical.
  verified: tests/traen/hr_quality/test_layer_transform.py::test_pace_and_power_figures_are_identical
- AC-5: WHEN nothing has been applied THEN no recording carries a correction.
  verified: tests/traen/hr_quality/test_nothing_applies_by_itself.py::test_only_the_operator_command_calls_apply_and_withdraw, corrections-kept
