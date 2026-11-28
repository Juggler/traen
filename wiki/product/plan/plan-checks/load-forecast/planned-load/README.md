---
summary: Each planned session's expected load, with how confident the estimate is.
intent: active
built: done
depends_on: [load]
---

# Planned load

Each planned session gets an estimated load on the same scale as a done activity's. A swim takes the flat swim
rate on its stored minutes, else the sum of those that can be timed, at low confidence. A run or ride is
scored bout by bout from its time and intensity relative to threshold; a bout targeting heart rate on the
measure the done side will use. Only a current threshold's value reaches the estimate; a target on another
is scored at its fraction. A bout with no usable intensity takes a fallback. Either lowers confidence, with
the reason. A bout with no time shares the rest of the session's typed total, else loads nothing and says so.
Strength takes its stated load, else 30 an hour, "other" 15, as recorded (E-S94); a structureless run or
ride 30.

## Works when

- AC-1: WHEN a bout has only an RPE THEN the session's estimate is low confidence.
  verified: tests/traen/analytics/forecast/test_estimator.py::test_rpe_only_segment_is_low_confidence
- AC-2: WHEN a strength session states no load THEN it is estimated at 30 an hour, what a recording of it
  without heart rate scores.
  verified: tests/traen/analytics/forecast/test_estimator.py::test_strength_estimate_defaults_to_the_executed_rate
- AC-3: WHEN a bout resolves above three times threshold THEN its intensity is capped and the estimate says
  so.
  verified: tests/traen/analytics/forecast/test_estimator.py::test_implausible_resolved_if_is_capped_and_flagged
- AC-4: WHEN a percent is written as 106 THEN it means 106 % of threshold, never 106 times it.
  verified: tests/traen/analytics/forecast/test_estimator.py::test_percent_is_a_whole_number_percent_not_a_fraction
- AC-5: WHEN a strength or "other" session states no load THEN its planned rate equals its executed rate.
  verified: tests/traen/analytics/forecast/test_estimator.py::test_planned_coarse_rate_equals_the_executed_rate
- AC-6: WHEN a run or ride has no structure THEN it is estimated at 30 an hour, at low confidence.
  verified: tests/traen/analytics/forecast/test_estimator.py::test_structureless_endurance_keeps_thirty_per_hour
