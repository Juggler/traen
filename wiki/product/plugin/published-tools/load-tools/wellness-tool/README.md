---
summary: "HRV, sleep, resting heart rate and more against the athlete's own baselines; a gap says why."
intent: active
built: done
depends_on: [wellness-baselines]
---

# wellness

The athlete's measured recovery signals over a look-back (four weeks by default): HRV, resting heart
rate, sleep duration and weight against the athlete's own baseline; Garmin's other metrics when named
(WORKLOG D234). The HRV signal is the 7-day trend against the 28 days before it. It returns one row per
metric and flags from multi-night readings, or with detail every day's values and baselines.

A concern or alarm candidate needs a second signal from another source (sessions, feel, check-ins), not
resting heart rate. A day without data says why, from what the sync recorded; that is never a fact about
the athlete. The baselines are Data's. Each recorded illness in the window or its baselines' reach is listed
by id and days, never words; a detail day inside one carries its id.

## Works when

- AC-1: WHEN no day in the window observed anything THEN the read still says why each day was missed.
  verified: tests/traen/app/test_wellness_reads.py::test_a_window_whose_rows_observed_nothing_still_reports_why
- AC-2: WHEN the window holds no wellness record at all THEN the read says so.
  verified: tests/traen/app/test_wellness_reads.py::test_a_window_with_no_row_at_all_still_says_so
- AC-3: WHEN a recorded illness overlaps the window or its baselines' reach THEN it is listed by id and days,
  also with no reading in the window, and the detail days inside it carry its id.
  verified: tests/traen/app/test_illness_tool_reads.py::test_the_wellness_tool_lists_illnesses_also_with_no_reading_in_the_window, tests/traen/app/test_illness_tool_reads.py::test_an_illness_the_references_left_out_is_listed_beside_the_window, tests/traen/app/test_illness_tool_reads.py::test_the_wellness_week_and_query_readers_agree_on_the_ill_days
- AC-4: WHEN the role cannot read the plan store THEN the read runs, lists no illness and says it was not read.
  verified: tests/traen/app/test_illness_tool_reads.py::test_the_tools_on_a_role_that_cannot_read_the_store_leave_illness_out_and_say_so
- AC-5: WHEN no metric is named THEN HRV, resting heart rate, sleep duration and weight are served; any other
  only when named.
  verified: tests/traen/app/test_wellness_reads.py::test_the_default_read_serves_the_overnight_readings_and_weight_and_any_metric_named
- AC-6: WHEN one night is beyond the band THEN no flag says it; a week of short nights flags, against the 28
  nights before its seven.
  verified: tests/traen/app/test_wellness_reads.py::test_one_night_never_flags_whatever_its_band, tests/traen/app/test_wellness_reads.py::test_the_default_table_and_its_flags_name_each_metrics_unit
