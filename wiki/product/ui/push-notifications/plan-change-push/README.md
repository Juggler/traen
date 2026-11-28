---
summary: "Sent when a plan write changed something; a session's carries Claude's reason, an item's a fixed text."
intent: active
built: done
depends_on: [plan-writes]
---

# Training updated

When the athlete's Claude adds, changes, moves or removes a planned session, reverts one or undoes a write, the phone
gets "Training updated" with Claude's own reason for the change as its text, cut to one short line. A tap
opens [the Calendar](../../calendar/README.md) on the week that changed. A write that changes nothing sends nothing, and a burst of
changes within 10 minutes is one push, not several.

When a plan item changes, the text is only "Plan updated", never the item's text or the reason, and a tap
opens the Plan screen.

## Works when

- AC-1: WHEN a plan write changes a session THEN one push titled Training updated carries Claude's reason
  and opens that session's week.
  verified: tests/traen/app/test_push_producers.py::test_a_put_sessions_that_changes_the_plan_pushes_once_and_lands_on_its_week
- AC-2: WHEN a plan write changes nothing THEN no push is sent.
  verified: tests/traen/app/test_push_producers.py::test_a_put_sessions_that_changes_nothing_sends_nothing
- AC-3: WHEN a second plan change lands within 10 minutes of the first THEN only the first is pushed.
  verified: tests/traen/notifications/test_dispatch.py::test_plan_changes_are_coalesced_across_calls
- AC-4: WHEN a revert changes a session THEN it is pushed, and a revert that changes nothing is not.
  verified: tests/traen/app/test_push_producers.py::test_plan_revert_pushes_when_it_changed_the_session_and_not_when_it_did_not
- AC-5: WHEN an undo of a whole write changes several sessions THEN one push is sent, and a repeat sends none.
  verified: tests/traen/app/test_push_producers.py::test_an_undo_of_a_whole_write_pushes_once_and_a_repeat_does_not
- AC-6: WHEN a plan item is put, reverted or undone THEN the push says only Plan updated and opens the Plan screen.
  verified: tests/traen/app/test_plan_tool_push.py::test_an_item_put_revert_and_undo_each_push_the_fixed_body
