---
summary: Each dose week day by day, rehab apart from strength, the rest days and the training days in a row.
intent: active
built: done
depends_on: [write-dose, hard-days]
---

# Dose days

Each week of the dose prints its planned rest days and the training days in a row into it, recorded to
yesterday and planned from today ([training days](training-days/README.md)), then one line a day from
Monday, dated ISO: each session's sport and minutes, its effective class and `long`, a strength
session's own type and difficulty, rehab by its type, done or missed on a past day, a commitment named
so, then the day's minutes and load, `≥` when a session's duration is unknown. A strength session typed
rehab or mobility is rehab: a day holding only rehab is a rest day, and rehab has its own row in the
sports table and the 28-day state. `plan_audit` leaves the day lines out and says how many rest days
held rehab only or an other session. WORKLOG D223.

## Works when

- AC-1: WHEN Monday holds rehab 20 alone THEN it reads a rest day with rehab only and breaks the run.
  verified: tests/traen/test_audit_training_days.py::test_monday_rehab_alone_is_a_rest_day_and_breaks_the_run_of_training_days, tests/traen/test_audit_training_days.py::test_rehab_beside_a_run_is_a_training_day_and_the_run_reaches_back_through_it
- AC-2: WHEN a day holds sessions THEN its line names each by its own type, strength with its difficulty, a past
  one done or missed.
  verified: tests/traen/test_audit_training_days.py::test_each_day_prints_its_sessions_by_their_own_types_and_the_commitments_apart, tests/traen/test_audit_training_days.py::test_a_past_day_names_each_session_done_or_missed_and_a_planned_one_nothing
- AC-3: WHEN a week holds rehab THEN it has its own row, done rehab included, and the totals hold.
  verified: tests/traen/test_audit_training_days.py::test_rehab_is_its_own_row_beside_strength_and_the_totals_hold, tests/traen/test_audit_training_days.py::test_a_previous_week_recording_that_completed_rehab_counts_on_the_rehab_row, tests/traen/test_dose_recorded_days.py::test_the_28_day_state_counts_rehab_apart_only_when_asked
- AC-4: WHEN `plan_audit` answers THEN the days are not in it, and its rest days say how many held rehab only or
  an other session.
  verified: tests/traen/test_audit_training_days.py::test_plan_audit_splits_the_rest_days_and_leaves_the_days_out
- AC-5: WHEN a session's duration is unknown THEN its day reads `≥` or `?`, never 0 min.
  verified: tests/traen/test_audit_training_days.py::test_a_day_with_a_session_of_unresolved_duration_prints_its_figures_as_lower_bounds
