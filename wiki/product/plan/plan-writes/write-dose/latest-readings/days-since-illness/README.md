---
summary: "A closed illness in latest and session_context carries the days since its last day and the activities recorded since."
intent: active
built: done
depends_on: [illness-record]
---

# Days since an illness

A recorded illness that closed on a dated day carries, in the dose's latest, the days from that day to
today and the activities recorded on the days after it: `i_x 2026-11-28 to 2026-12-06, 4d ago, 2 activities
since`. session_context names each recorded illness of the 28 days to the session's day, the same window,
by id and days, a closed one with the days to the session and the activities on the days between its last
day and the session's. Both count whole days, never a clock time. An open illness, or one with no dated
last day, carries neither. Facts only, never a word on the sessions themselves (WORKLOG D237). On a role
that cannot read the plan store neither read names an illness, and each says it was not read.

## Works when

- AC-1: WHEN an illness closed THEN latest prints the days since its last day and the activities recorded after it.
  verified: tests/traen/analytics/test_latest_readings.py::test_a_closed_illness_carries_the_days_from_its_last_day_and_the_activities_recorded_after_it, tests/traen/test_dose_render.py::test_latest_names_a_closed_illnesss_days_and_activities_since_and_a_late_evening_after_the_readings
- AC-2: WHEN session_context is read THEN it names the illnesses of the 28 days to the session, a closed one with days and activities since.
  verified: tests/traen/app/test_session_context_wellness.py::test_the_illnesses_of_the_28_days_to_the_session_name_their_days_and_the_activities_since
- AC-3: WHEN the session's own day holds other activities, timed or not THEN none of them is counted: whole days only.
  verified: tests/traen/app/test_session_context_wellness.py::test_the_activities_since_count_whole_days_and_never_a_logs_placeholder
- AC-4: WHEN the role cannot read the plan store THEN session_context lists no illness and says it was not read.
  verified: tests/traen/app/test_session_context_wellness.py::test_on_a_role_that_cannot_read_the_plan_store_the_illnesses_are_not_read
