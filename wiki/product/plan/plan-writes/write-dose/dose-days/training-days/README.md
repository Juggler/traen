---
summary: One training-day rule on both sides of today, and the training days in a row it counts.
intent: active
built: done
depends_on: [dose-days]
---

# Training days

A training day holds a run, ride, swim or strength session that is neither rehab nor a commitment's, by
one rule before today (recorded) and from today (planned). A recording counts as the session it
completed, whatever its own sport. A walk, a hike, rowing, an e-bike ride or a multisport file that
completed no session never makes one, so the count can read low. A session done counts on its
activity's day. The run of training days into a week walks back to 90 days and prints 90+. A stored
week that no longer loads leaves the dose and the audit answering. WORKLOG D223.

## Works when

- AC-1: WHEN a session or an activity is rehab, a commitment's or an other sport THEN it makes no training day,
  before or after today.
  verified: tests/traen/test_audit_training_days.py::test_an_authored_session_and_a_recorded_activity_make_a_training_day_by_one_rule, tests/traen/test_audit_training_days.py::test_the_days_before_today_read_as_recorded_by_the_same_rule, tests/traen/test_dose_recorded_days.py::test_the_run_into_the_week_stops_at_a_commute_and_a_rehab_recording
- AC-2: WHEN a recording completed a planned run THEN it makes a training day whatever its own sport; WHEN an other
  recording completed none THEN it breaks the run.
  verified: tests/traen/test_audit_training_days.py::test_a_recording_linked_to_a_session_counts_as_that_session_whatever_its_own_sport, tests/traen/test_audit_training_days.py::test_a_recording_before_today_counts_as_the_session_it_completed_and_an_unlinked_other_one_breaks_the_run, tests/traen/test_dose_recorded_days.py::test_a_recording_counts_on_its_own_day_as_the_session_it_completed
- AC-3: WHEN 40 days in a row are recorded THEN the run reads 40; WHEN 95 THEN 90+; the seam at today counts once.
  verified: tests/traen/test_audit_training_days.py::test_recorded_days_run_into_the_week_past_two_weeks_and_stop_at_the_cap, tests/traen/test_audit_training_days.py::test_the_seam_at_today_is_counted_once, tests/traen/test_audit_training_days.py::test_the_changed_line_prints_the_cap_as_the_days_line_does
- AC-4: WHEN today's session was done yesterday THEN it counts once, on yesterday.
  verified: tests/traen/test_audit_training_days.py::test_a_session_done_on_another_day_counts_on_its_activitys_day_alone
- AC-5: WHEN a stored week 2 to 5 weeks back no longer loads THEN the dose and the audit still answer.
  verified: tests/traen/test_dose_recorded_days.py::test_a_stored_week_that_no_longer_loads_leaves_the_dose_and_the_audit_answering
