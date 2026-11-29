---
summary: Creates, changes, moves and removes sessions in one all-or-nothing write, with a reason.
intent: active
built: done
---

# Plan writes

One write creates, changes, moves and removes any number of sessions: all of it lands, or none does. Each
session is sent whole, in the format the reads return, with the token its read gave; a new session has no id
and the token "new". A new date moves a session, across weeks too, and a session new to a week goes after
the ones already there. Only a named removal removes a session. The reason is kept with every revision the
write cuts. It answers the dose of its weeks first, then each session's new token and status: created,
updated, unchanged, existing or removed. A write that changed the plan tells the athlete's phone, its reason as the line.

The rule across this group: a write's guards all run before any of it lands, whoever writes. Today only the
athlete's Claude writes the plan.

## Works when

- AC-1: WHEN any session in a write is refused THEN nothing in the write lands.
  verified: tests/traen/app/test_put_sessions.py::test_one_faulty_session_refuses_the_whole_call, tests/traen/app/test_put_sessions.py::test_one_stale_token_refuses_the_whole_call
- AC-2: WHEN a session is not named in a removal THEN the write leaves it in place.
  verified: tests/traen/app/test_put_sessions.py::test_only_a_named_session_is_removed_and_a_removal_can_be_reverted
- AC-3: WHEN a session's new date is in another week THEN it is stored in that week, and the sessions it
  leaves stay in theirs.
  verified: tests/traen/app/test_put_sessions.py::test_a_date_in_another_week_moves_the_session_to_the_end_of_that_week
- AC-4: WHEN a write changed nothing THEN no message reaches the athlete's phone.
