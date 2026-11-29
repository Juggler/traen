---
summary: "Writes sessions all or nothing; a refusal names the fault and the repair."
intent: active
built: done
depends_on: [plan-writes]
---

# put_sessions

Each item is a session's text and revision token, as plan_session or the full plan_week returns it, or a
new session without an id; a new date moves a session. Only the remove list deletes. The call carries the
brief's token and a reason that cites ids, kept with every revision it writes and pushed. The answer opens
with the [training dose](../../../../plan/plan-writes/write-dose/README.md), led by what the write changed. A
change returns its [write id](../../../../plan/plan-writes/plan-revisions/write-ids/README.md).

The call is all or nothing. No current brief, one stale token, one faulty session, a past or done
session, a new session that differs from a live one with the same date, sport and title (unless allowed),
or an unknown session or item id in the reason refuses the whole call, naming the fault and the repair.
Only the submitted sessions are judged. A retried create returns the live session.

## Works when

- AC-1: WHEN one item carries a stale token THEN the whole call is refused and no item lands.
  verified: tests/traen/app/test_put_sessions.py::test_one_stale_token_refuses_the_whole_call
- AC-2: WHEN one session packs a multi-part set into its description THEN the whole call is refused and
  nothing is written.
  verified: tests/traen/app/test_put_sessions.py::test_one_faulty_session_refuses_the_whole_call
- AC-3: WHEN an identical create is retried THEN the live session is returned, not a second one.
  verified: tests/traen/app/test_put_sessions.py::test_a_retried_create_returns_the_live_session_instead_of_minting_a_second
- AC-4: WHEN a session is removed THEN only that session goes, and it can be restored.
  verified: tests/traen/app/test_put_sessions.py::test_only_a_named_session_is_removed_and_a_removal_can_be_reverted
- AC-5: WHEN two calls change the plan THEN each returns its own write id, and a call that changes nothing returns none.
  verified: tests/traen/app/test_plan_write_ids.py::test_two_writes_get_different_ids_and_a_write_that_changed_nothing_returns_none
- AC-6: WHEN the call has no current brief, or an item changes while it runs THEN it is refused.
  verified: tests/traen/app/test_plan_tool_gate.py::test_the_gate_answers_before_the_writes_own_checks, tests/traen/app/test_session_write_lock.py::test_an_item_write_after_the_gate_refuses_the_session_write
