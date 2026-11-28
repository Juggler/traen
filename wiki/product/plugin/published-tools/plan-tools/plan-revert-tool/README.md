---
summary: "Restores a session or plan item to an earlier revision, or undoes a whole write; history is kept."
intent: active
built: done
depends_on: [revision-restore, write-undo]
---

# plan_revert

Claude restores one session or plan item to an earlier revision from plan_history, or names a write id to
[undo that whole write](../../../../plan/plan-writes/plan-revisions/write-undo/README.md), giving a reason.
The write id finds its own trail. Mixing the forms, or giving none, is refused. Either is a new write, so
no history is lost. It needs no brief and hands out no brief token.

A session's is refused for a past or done session; an item's meets the item rules alone. A reason naming
an unknown id is refused. A restore says whether anything changed and its write id, and for a session its
new token. A repeat changes nothing.

## Works when

- AC-1: WHEN the session is dated before the athlete's today THEN the restore is refused.
  verified: tests/traen/app/test_plan_revert_gates.py::test_a_session_dated_before_today_is_refused
- AC-2: WHEN the session already has its matched activity THEN the restore is refused, even on its day.
  verified: tests/traen/app/test_plan_revert_gates.py::test_a_session_already_done_is_refused_even_today
- AC-3: WHEN a removed session is restored THEN it returns on its own id and date.
  verified: tests/traen/app/test_put_sessions.py::test_only_a_named_session_is_removed_and_a_removal_can_be_reverted
- AC-4: WHEN forms are mixed, or none given THEN the call is refused in one sentence naming them.
  verified: tests/traen/app/test_plan_undo_write.py::test_mixing_the_two_forms_or_giving_neither_is_refused_in_one_sentence
- AC-5: WHEN a write id names no write of the athlete's THEN the undo is refused alike for any such id.
  verified: tests/traen/app/test_plan_undo_write.py::test_an_unknown_write_id_is_refused_and_says_where_one_comes_from, tests/traen/app/test_plan_undo_write.py::test_another_athletes_write_id_is_refused_as_unknown
- AC-6: WHEN a restore changes the session THEN it returns its write id, and a repeat returns none.
  verified: tests/traen/app/test_plan_undo_write.py::test_the_single_session_form_is_unchanged_and_now_returns_its_write_id
