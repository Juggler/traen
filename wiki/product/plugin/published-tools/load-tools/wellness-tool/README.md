---
summary: "HRV, sleep, resting heart rate and more against the athlete's own baselines; a gap says why."
intent: active
built: done
depends_on: [wellness-baselines]
---

# wellness

The athlete's measured recovery signals over a look-back (four weeks by default): HRV, sleep, resting
heart rate, stress, Body Battery, weight and endurance score, each against the athlete's own baseline.
The HRV signal is the 7-day trend against the 28 days before it; Garmin's weekly average is context,
never a second signal. It returns one row per metric, or with detail every day's values and baselines.

A concern or alarm candidate needs an independent second signal before it means anything. A day without
data says why, from what the sync recorded (not worn, no signal, not available); that is never a fact
about the athlete. The baselines are Data's.

## Works when

- AC-1: WHEN no day in the window observed anything THEN the read still says why each day was missed.
  verified: tests/traen/app/test_wellness_reads.py::test_a_window_whose_rows_observed_nothing_still_reports_why
- AC-2: WHEN the window holds no wellness record at all THEN the read says so.
  verified: tests/traen/app/test_wellness_reads.py::test_a_window_with_no_row_at_all_still_says_so
