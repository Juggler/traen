---
summary: Notes a doubtful heart-rate stretch in a recording; the note changes no figure.
intent: active
built: done
---

# Heart-rate findings

Code looks at every recording's heart rate against its own power and notes what looks off: a high
start that falls at steady output, a sudden change at steady output, a reading too low while working.
A finding only notes: every figure of the recording is the same with it or without it, and nothing acts
on it. A recording transformed again keeps its findings once. The operator can count them over the
whole archive without writing anything.

The undoable correction that once answered a finding was dropped (WORKLOG D197).

## Works when

- AC-1: WHEN a recording starts high and falls at steady output THEN a finding notes the stretch.
  verified: tests/traen/hr_quality/test_detector.py::test_a_start_plateau_ending_in_a_fall_at_steady_output_is_found
- AC-2: WHEN heart rate drifts late or follows a change of power THEN no finding is raised.
  verified: tests/traen/hr_quality/test_detector.py::test_late_drift_is_not_a_finding, tests/traen/hr_quality/test_detector.py::test_a_real_change_of_output_with_its_heart_rate_response_is_not_a_finding
- AC-3: WHEN a recording with a finding is transformed again THEN the finding is kept once.
  verified: tests/traen/hr_quality/test_findings_store.py::test_the_transform_writes_one_finding_and_a_retransform_keeps_it_once
- AC-4: WHEN a recording carries a finding THEN every stored figure is its pinned one.
  verified: tests/traen/golden/test_transform_pinned.py::test_a_device_recording_transforms_to_its_pinned_figures[ride_with_a_high_start]
- AC-5: WHEN the operator counts findings as a dry run THEN nothing is written and no recording is named.
  verified: tests/traen/hr_quality/test_findings_store.py::test_the_dry_run_scan_writes_nothing_and_prints_counts_only
