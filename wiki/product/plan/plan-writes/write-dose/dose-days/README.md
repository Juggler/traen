---
summary: Each dose week day by day, rehab apart from strength, and the training days in a row over recorded days.
intent: active
built: done
depends_on: [write-dose, hard-days]
---

# Dose days

Each week of the dose prints its rest days and the training days in a row into it, then one line a day
from Monday: each session's sport and minutes, its effective class and `long`, a strength session's own
type and difficulty, rehab by its type, done or missed on a past day, a commitment named so, then the
day's minutes and load. A strength session typed rehab or mobility is rehab: a day holding only rehab is
a rest day, and rehab has its own row in the sports table and the 28-day state. A training day holds a
run, ride, swim or strength session that is neither rehab nor a commitment's, by one rule before today
(recorded) and from today (planned); a walk or hike never makes one. The run walks back to 90 days and
prints 90+. Not in `plan_audit`'s answer. WORKLOG D223.

## Works when

- AC-1: WHEN a session or an activity is rehab, a commitment's or an other sport THEN it makes no training day,
  before or after today.
  verified: tests/traen/test_audit_training_days.py::test_an_authored_session_and_a_recorded_activity_make_a_training_day_by_one_rule, tests/traen/test_audit_training_days.py::test_the_days_before_today_read_as_recorded_by_the_same_rule, tests/traen/test_dose_recorded_days.py::test_the_run_into_the_week_stops_at_a_commute_and_a_rehab_recording
- AC-2: WHEN Monday holds rehab 20 alone THEN it reads a rest day with rehab only and breaks the run.
  verified: tests/traen/test_audit_training_days.py::test_monday_rehab_alone_is_a_rest_day_and_breaks_the_run_of_training_days, tests/traen/test_audit_training_days.py::test_rehab_beside_a_run_is_a_training_day_and_the_run_reaches_back_through_it
- AC-3: WHEN 40 days in a row are recorded THEN the run reads 40; WHEN 95 THEN 90+; the seam at today counts once.
  verified: tests/traen/test_audit_training_days.py::test_recorded_days_run_into_the_week_past_two_weeks_and_stop_at_the_cap, tests/traen/test_audit_training_days.py::test_the_seam_at_today_is_counted_once, tests/traen/test_audit_training_days.py::test_the_changed_line_prints_the_cap_as_the_days_line_does
- AC-4: WHEN a day holds sessions THEN its line names each by its own type, strength with its difficulty, a past
  one done or missed.
  verified: tests/traen/test_audit_training_days.py::test_each_day_prints_its_sessions_by_their_own_types_and_the_commitments_apart, tests/traen/test_audit_training_days.py::test_a_past_day_names_each_session_done_or_missed_and_a_planned_one_nothing
- AC-5: WHEN a week holds rehab THEN it has its own row, done rehab included, and the totals hold.
  verified: tests/traen/test_audit_training_days.py::test_rehab_is_its_own_row_beside_strength_and_the_totals_hold, tests/traen/test_audit_training_days.py::test_a_previous_week_recording_that_completed_rehab_counts_on_the_rehab_row, tests/traen/test_dose_recorded_days.py::test_the_28_day_state_counts_rehab_apart_only_when_asked
- AC-6: WHEN `plan_audit` answers THEN the days are not in it.
  verified: tests/traen/test_audit_training_days.py::test_the_days_stay_out_of_plan_audits_answer
