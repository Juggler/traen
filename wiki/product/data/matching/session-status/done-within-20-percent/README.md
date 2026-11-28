---
summary: A run, ride or swim within 20 % of its planned minutes or load reads done.
intent: active
built: done
depends_on: [session-status]
---

# Done within 20 %

A matched run, ride or swim is completed when its minutes, or its load, is 80 to 120 % of what the
plan estimated; one of the two is enough, and it wins over every partial or modified rule. The load
compared is the plan's prediction, only when it timed the whole plan, against a measured or stated load
(never a tick's copy of the plan's, nor a run's or ride's flat per-hour fallback). Strength keeps its set log.
A session of the planned length done otherwise therefore reads done; its comparison still shows how
(WORKLOG D192).

## Works when

- AC-1: WHEN a swim planned at 90 min is swum in 100 min with one set skipped THEN it is completed.
  verified: tests/traen/analytics/test_status_ladder.py::test_a_swim_that_skipped_a_set_but_swam_its_minutes_is_done
- AC-2: WHEN a run is 30 % short on minutes but at 90 % of its planned load THEN it is completed.
  verified: tests/traen/analytics/test_status_ladder.py::test_load_within_the_band_is_enough_on_its_own
- AC-3: WHEN a session is at 79.75 % or 120.25 % of its minutes THEN the rest of the ladder judges it.
  verified: tests/traen/analytics/test_status_ladder.py::test_the_band_edges_are_80_and_120_percent
- AC-4: WHEN a strength session's minutes match but under 85 % of its sets are done THEN it is partial.
  verified: tests/traen/analytics/test_status_ladder.py::test_the_band_never_overrides_a_strength_set_log
