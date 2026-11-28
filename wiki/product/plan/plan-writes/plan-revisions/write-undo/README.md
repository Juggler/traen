---
summary: Undoes every session change of one write in one step, as a write of its own under the same guards.
intent: active
built: done
depends_on: [write-ids, revision-restore]
---

# Undo a write

Claude names a write by its id and every session that write changed goes back at once: to its revision
before the write, a session the write created is removed, one it removed comes back as its last state,
each at [its place in its week](undo-places/README.md). A week the write created stays. The undo is a
write of its own, with its own id, a reason, and the id of the write it undoes on each revision, so an
undo can be undone. It meets the session write's rules and the past and done guard, no way past, and
computes derived values again. When every session is as the write left it (changed and changed back is
no change), it is undone, whatever was undone before; otherwise a write already undone answers with the
undo in force, and any other is refused, naming the newer writes. Only a write with an id is undone.

## Works when

- AC-1: WHEN a write that replaced, created and removed sessions is undone THEN each is as it was before,
  at its place, and each revision the undo cut carries one new id and the id of the write undone.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_whole_write_is_undone_exactly_in_one_write_of_its_own
- AC-2: WHEN a session changed since THEN the undo is refused naming the newer write, and undoing that write
  first lets it through.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_session_changed_since_refuses_the_whole_undo_naming_it_and_the_newer_write, tests/traen/app/test_plan_undo_write.py::test_the_refusals_repair_works_undo_the_newer_write_then_the_write, tests/traen/app/test_plan_undo_write.py::test_a_session_changed_and_changed_back_by_hand_is_not_changed_since, tests/traen/app/test_plan_undo_write.py::test_the_repair_with_two_newer_writes_names_the_write_still_in_force_each_time, tests/traen/app/test_plan_undo_write.py::test_after_an_undo_its_undo_and_an_unrelated_edit_the_write_is_refused_naming_the_edit
- AC-3: WHEN a session of the write is past or done THEN nothing lands; one that only moves a done session
  to another place in its week lands, and the done session stays done.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_session_of_the_write_that_is_now_past_refuses_the_whole_undo, tests/traen/app/test_plan_undo_write.py::test_a_session_of_the_write_that_is_done_refuses_the_whole_undo, tests/traen/app/test_plan_undo_write.py::test_an_undo_that_moves_a_done_session_to_another_place_lands_and_it_stays_done, tests/traen/app/test_plan_undo_write.py::test_a_session_matched_to_an_activity_while_an_undo_is_checked_refuses_the_undo
- AC-4: WHEN a write is undone and a session of it differs THEN nothing changes and the undo in force is
  named; once its sessions are as it left them, it is undone again.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_repeated_undo_an_undo_of_the_undo_and_the_first_undo_again, tests/traen/app/test_plan_undo_write.py::test_two_undos_of_one_write_at_once_make_one_undo_and_the_other_answers_it, tests/traen/app/test_plan_undo_write.py::test_after_an_undo_and_an_unrelated_edit_the_write_answers_already_undone, tests/traen/app/test_plan_undo_write.py::test_an_undo_of_an_undone_undo_answers_the_undo_that_undid_it
- AC-5: WHEN a restored session's derived value or anchors moved THEN its values and prediction are new.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_restored_sessions_derived_values_are_recomputed_not_copied, tests/traen/app/test_plan_undo_write.py::test_a_restored_sessions_prediction_is_issued_under_todays_anchors_not_copied
- AC-6: WHEN the old season row holds an error THEN the undo still lands: it reads no season row.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_stored_season_row_error_no_longer_refuses_the_whole_write_undo
