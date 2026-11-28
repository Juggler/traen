---
summary: Brings a session back to an earlier revision as a new one, under the same guards.
intent: active
built: done
depends_on: [past-done-guard]
---

# Restore

A restore brings one session back to an earlier revision by writing that content as a new revision. History
is kept, and the reason names the revision it went back to. A removed session comes back on its own id and
date. It takes no token: the content is the session's own history. It meets the past and done guard, with no
way past it, and may not land a session before today. The session keeps its place in its week or joins it
at the end. What it restores meets the session write's own rules, nothing else (WORKLOG D168). One that
changed the session tells the athlete's phone and, like any write, records a new
[prediction](../../../planned-sessions/prediction-record/README.md) only when it creates the session or
changes its sport or prescription. One that changed nothing sends nothing.

## Works when

- AC-1: WHEN a removed session is restored THEN it comes back on its own date at the end of its week, and a
  done session there stays done.
  verified: tests/traen/test_activity_link_places.py::test_a_revert_puts_a_removed_session_back_at_the_end_of_its_week
- AC-2: WHEN the revision asked for was never recorded THEN the restore is refused.
  verified: tests/traen/app/test_plan_revert_gates.py::test_a_revision_that_was_never_recorded_is_refused
- AC-3: WHEN the session is already done, even today, THEN the restore is refused.
  verified: tests/traen/app/test_plan_revert_gates.py::test_a_session_already_done_is_refused_even_today
- AC-4: WHEN a restore changes a session's prescription THEN it records a new prediction for it.
  verified: tests/traen/test_prediction_record.py::test_a_revert_records_a_new_prediction
- AC-5: WHEN the revision restored holds structure in prose, or a test with no protocol marker THEN the restore
  is refused and nothing lands.
  verified: tests/traen/app/test_plan_revert_gates.py::test_a_restored_session_the_write_would_refuse_is_refused
