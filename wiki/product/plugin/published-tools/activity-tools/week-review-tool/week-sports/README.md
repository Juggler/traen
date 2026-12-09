---
summary: "week_review gives one row per sport: planned minutes and load beside done and the time in zone."
intent: active
built: done
depends_on: [write-dose, intensity-done]
---

# Week per sport

Per sport, one row holds the week's planned minutes and load as the session write's dose counts them
(the commitments' minutes named, the load with what it rests on), beside the minutes, load, sessions
and distance done in every activity of the week, and the time in zone done through today, printed as
the dose prints it. Rehab has its own row on both sides; a sport with nothing planned or done that week
has none. A legend says once what the columns are, and no difference or ratio stands between them.
WORKLOG D232.

## Works when

- AC-1: WHEN a week is reviewed THEN each sport's row holds its planned minutes and load, commitments
  named, beside what was done and the time in zone, rehab on its own row.
  verified: tests/traen/test_week_sports.py::test_each_sport_reads_planned_beside_done_with_rehab_apart_and_the_time_in_zone, tests/traen/app/test_week_review_tool.py::test_each_sport_reads_planned_beside_done_in_one_row_with_its_legend
- AC-2: WHEN the week starts after today THEN its plan is read and nothing done or zoned.
  verified: tests/traen/test_week_sports.py::test_a_week_ahead_reads_its_plan_and_nothing_done
- AC-3: WHEN a stored session of the week no longer loads THEN the planned cells say so and the rest stands.
  verified: tests/traen/test_week_sports.py::test_a_stored_session_that_no_longer_loads_leaves_the_done_side_standing
