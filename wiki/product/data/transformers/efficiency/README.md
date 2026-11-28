---
summary: Efficiency factor, decoupling, and the effort reported against what that output usually costs.
intent: active
built: done
depends_on: [perceived-effort]
---

# Efficiency

Three descriptions of how a session went, none a verdict on its own.

The efficiency factor is output per heartbeat: weighted power over heart rate on a ride, speed over heart
rate on a run, grade-adjusted where Garmin sends it. A swim or strength session has none. Its trend
compares only steady aerobic sessions of 30 minutes or more, since intervals read high, three a side.

Decoupling is how far output per heartbeat falls between the halves of a continuous effort: speed per
heartbeat on a run, power per heartbeat on a ride. A structured session or a swim has none.

The reported [effort](../../intensity/perceived-effort/README.md) is set against what that session's
output usually costs: a higher cost reads as possible overreach, a lower as headroom. A session measured
only by heart rate gets no expected effort.

## Works when

- AC-1: WHEN a session is a swim or strength session, or has no heart rate THEN it has no efficiency
  factor.
  verified: tests/traen/analytics/test_efficiency.py::test_ef_none_without_hr_or_for_other_sports
- AC-2: WHEN a week holds only interval sessions THEN no efficiency trend is claimed.
  verified: tests/traen/analytics/test_efficiency.py::test_a_week_of_intervals_no_longer_reads_improving_against_an_easy_base
- AC-3: WHEN a side holds fewer than three steady sessions THEN no trend is claimed.
  verified: tests/traen/analytics/test_efficiency.py::test_fewer_than_three_steady_sessions_on_a_side_is_insufficient_not_a_trend
- AC-4: WHEN a run's decoupling was stored on the older formula THEN it reads the figure today's formula
  gives.
  verified: tests/traen/analytics/test_efficiency.py::test_a_legacy_run_and_a_new_run_read_the_same_decoupling
