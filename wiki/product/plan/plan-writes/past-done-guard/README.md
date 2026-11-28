---
summary: A session before today or already done cannot change; other sessions of its week still can.
intent: active
built: done
---

# Past and done guard

A session dated before the athlete's today is the record of what was planned, which the week review reads
against what was done. A session already matched to an activity is that record too, whatever its date. No
write and no restore changes either. Only what is authored counts: a faithful resubmission, or a difference
in derived values alone, is no change and stores nothing. A session's place in its week is no part of the record: an
activity's link names the session by its own id, so removing, moving or slotting in another session of a
done session's week lands, and the done session stays done. What happened goes
in the activity record or the session report, and missed work becomes a new session on a day to come. No tool
or command can lift the guard.

## Open questions

- Nothing can correct a past or done session today, short of a database edit (WORKLOG D84). Is a correction
  function wanted, and who may use it?

## Works when

- AC-1: WHEN a write changes or removes a session dated before the athlete's today, or moves one onto such a
  day, THEN it is refused and nothing is written.
  verified: tests/traen/test_past_done_guard.py::test_no_session_write_changes_a_session_dated_before_today
- AC-2: WHEN a session already has its matched activity, even one dated today, THEN a write that changes,
  moves or removes it is refused.
  verified: tests/traen/test_past_done_guard.py::test_a_session_with_its_matched_activity_is_done_even_today
- AC-3: WHEN a past or done session is sent back unchanged, even after the thresholds moved, THEN it is no
  change, is not refused and keeps its stored minutes and intensity.
  verified: tests/traen/test_past_done_guard.py::test_an_unchanged_resubmission_of_a_past_session_is_not_a_change, tests/traen/test_derived_only_writes.py::test_a_past_or_done_session_keeps_its_derived_values_and_one_to_come_is_refreshed
- AC-4: WHEN a write removes or moves out of its week a session placed before a done one THEN it lands,
  and the done session's activity still finds it.
  verified: tests/traen/test_activity_link_places.py::test_removing_or_moving_out_a_session_placed_before_a_done_one_lands_and_it_stays_done
- AC-5: WHEN today is judged THEN it is the athlete's calendar day, not the server's.
  verified: tests/traen/test_past_done_guard.py::test_today_is_the_athletes_day_not_the_servers
- AC-6: WHEN a restore would change a session dated before today THEN it is refused.
  verified: tests/traen/test_past_done_guard.py::test_a_revert_that_rewrites_a_past_session_is_refused
