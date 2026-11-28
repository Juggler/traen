---
summary: Scores a run from its pace against threshold pace, grade-adjusted where Garmin sends it.
intent: active
built: done
depends_on: [threshold-estimation, hr-load]
---

# Run load

A run is scored pace-first: its average speed against the threshold pace of its day, one hour at threshold
pace scoring 100. Where Garmin sends a grade-adjusted speed (few runs carry one), that speed is used; otherwise
a hilly run reads on raw speed, low. Without a threshold pace or a speed, the heart-rate load scores the run;
without that too, a flat rate per hour does.

Beside a pace load, the heart-rate load is kept as the run's internal load. A large gap between the two is
reported as something to corroborate, never as a load: hills, wind, heat, fatigue or a sensor reading high. On
a trail run a large gap is expected, not a signal. A trail run is scored the same way; its load is hard to get
right on any instrument, and that is accepted (session-stimulus D3).

## Works when

- AC-1: WHEN a run has a threshold pace, a speed and heart rate THEN pace scores it and the heart-rate load
  stands beside it.
  verified: tests/traen/transformers/test_run_load_pace_first.py::test_stream_run_with_hr_and_a_threshold_pace_scores_pace_first
- AC-2: WHEN a run has no threshold pace THEN its heart-rate load scores it.
  verified: tests/traen/transformers/test_run_load_pace_first.py::test_stream_run_without_a_threshold_pace_falls_to_hr
- AC-3: WHEN Garmin sends a grade-adjusted speed THEN the pace load reads it.
  verified: tests/traen/transformers/test_run_load_pace_first.py::test_stream_run_reads_grade_adjusted_speed_first
- AC-4: WHEN a trail run's two loads differ widely THEN the gap reads as expected, not as a signal.
  verified: tests/traen/analytics/test_run_load_gap.py::test_on_a_trail_run_a_large_gap_is_expected_not_a_signal
