---
summary: "week_review gives one row per sport: planned minutes and load beside done and the time in zone."
intent: active
built: done
depends_on: [write-dose, intensity-done]
---

# Week per sport

Per sport, one row holds the week's planned minutes and load as the session write's dose counts them
(the commitments' minutes named, the load with what it rests on, estimated on today's thresholds, a
past week's too), beside the minutes, load, sessions and distance done in every activity of the week,
and the time in zone done through today, printed as the dose prints it. Rehab has its own row on both
sides; a sport with nothing planned or done that week has none. A part that cannot be read (the planned
side on the read-only role, which cannot read the plan store, or a read that fails) reads "not read",
and the done side and the rest of the review stand. A legend says once what the columns are and what
"not read" means, and no difference or ratio stands between them. WORKLOG D232.

## Works when

- AC-1: WHEN a week is reviewed THEN each sport's row holds its planned minutes and load, commitments
  named, beside what was done and the time in zone, rehab on its own row.
  verified: tests/traen/test_week_sports.py::test_each_sport_reads_planned_beside_done_with_rehab_apart_and_the_time_in_zone, tests/traen/app/test_week_review_tool.py::test_each_sport_reads_planned_beside_done_in_one_row_with_its_legend
- AC-2: WHEN the week starts after today THEN its plan is read and nothing done or zoned.
  verified: tests/traen/test_week_sports.py::test_a_week_ahead_reads_its_plan_and_nothing_done
- AC-3: WHEN a stored session of the week no longer loads THEN the planned cells say so and the rest stands.
  verified: tests/traen/test_week_sports.py::test_a_stored_session_that_no_longer_loads_leaves_the_done_side_standing
- AC-4: WHEN the review runs on the read-only role THEN the planned cells read "not read", never a failed
  review, and the done side and the rest of the review stand.
  verified: tests/traen/app/test_week_review_tool.py::test_on_the_read_only_role_the_planned_cells_read_not_read_and_the_review_stands, tests/traen/test_week_sports.py::test_a_role_that_cannot_read_the_plan_store_reads_no_planned_side_and_logs_nothing
- AC-5: WHEN the planned or the time-in-zone read fails, in the code or in the database THEN its cells read
  "not read", the failure is logged by its type alone, and the rest of the review stands.
  verified: tests/traen/test_week_sports.py::test_a_planned_read_that_raises_reads_not_read_logged_by_type_and_the_rest_stands, tests/traen/test_week_sports.py::test_a_time_in_zone_read_that_raises_reads_not_read_and_the_planned_side_stands, tests/traen/app/test_week_review_tool.py::test_a_planned_read_that_raises_in_the_database_leaves_the_review_standing
