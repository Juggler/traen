---
summary: Completed, partial, missed or modified, by what the plan asked for, decided on every read.
intent: active
built: done
depends_on: [claim-resolution, strength-set-log]
---

# Session status

Linked to an activity, a session is completed, else planned, today or missed by its day. A completion is
then judged on what the plan asked for:

- First, **within 20 %** of planned minutes or load is done ([page](done-within-20-percent/README.md)).
- **Strength** by its set log: partial under 85 % of planned sets done (a skip is not done).
- A **self-report** or a typed Garmin entry gets no minutes verdict.
- **Minutes** count the steps but the warm-up and cool-down (if one is untimed, the estimate less
  the ends): partial under 85 %.
- A **planned distance**, stated on every step that covers ground, is met at 90 %.
- **Modified**: a set with no rep paired, over 25 % longer with no distance planned, or 3+ reps found
  as one effort. Partial wins.

No status is stored; every screen and tool reads one ladder (D38–D40, D192).

## Works when

- AC-1: WHEN 17 of 20 planned sets are done THEN the session is completed, and 16 is partial.
  verified: tests/traen/analytics/test_status_ladder.py::test_the_strength_edge_is_85_percent_of_the_planned_sets
- AC-2: WHEN a self-report states half the planned minutes or more than double THEN it is completed.
  verified: tests/traen/analytics/test_status_ladder.py::test_a_self_report_is_not_judged_by_its_minutes
- AC-3: WHEN 9 of 10 planned km are covered THEN the session is completed, whatever its minutes.
  verified: tests/traen/analytics/test_status_ladder.py::test_the_distance_edge_is_90_percent_covered
- AC-4: WHEN 34 of 40 judged minutes are recorded THEN it is completed, and 33 is partial.
  verified: tests/traen/analytics/test_status_ladder.py::test_the_minutes_edge_is_85_percent_of_the_judged_minutes
- AC-5: WHEN 6 x 800 m with jogs between, a 15 min warm-up and a 10 min cool-down, estimated at 55 min, is
  recorded in 26 min THEN it is completed, and 25 min is partial whatever its distance.
  verified: tests/traen/analytics/test_status_ladder.py::test_untimed_reps_judge_the_estimate_less_the_timed_warm_up_and_cool_down
- AC-6: WHEN six reps are recorded as one continuous effort on threshold speed with no interval analysis THEN
  the session is modified.
  verified: tests/traen/analytics/test_status_ladder.py::test_reps_recorded_as_one_steady_effort_without_an_analysis_are_done_differently
