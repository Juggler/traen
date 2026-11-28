---
summary: Every revision one write cuts carries that write's id; the ids a reason names must exist.
intent: active
built: done
---

# Write ids

Every revision one write cuts, its sessions, removals and new weeks alike, carries one id for that write,
for a session write and a restore. Two writes never share one, and revisions from before write ids have
none. A write that changed something returns its id, and a session's history shows it per revision.

A session id named in the reason must be one of the athlete's sessions: live, removed, or created by the
same write; an item id, one of their plan items. An unknown one refuses the whole write, naming the id and the repair, and nothing lands. The
ids named are kept as links beside the reason, which is stored word for word. A session id inside a longer
word is not one.

## Works when

- AC-1: WHEN one write creates, changes and removes sessions THEN every revision it cuts carries one write id.
  verified: tests/traen/app/test_plan_write_ids.py::test_one_call_stamps_one_write_id_on_every_revision_it_cuts_and_returns_it
- AC-2: WHEN a single session is restored THEN its new revision carries a write id of its own.
  verified: tests/traen/app/test_plan_write_ids.py::test_a_single_session_revert_stamps_one_write_id
- AC-3: WHEN a reason names a session id that is not the athlete's THEN the whole write is refused.
  verified: tests/traen/app/test_plan_write_ids.py::test_an_unknown_session_id_in_the_reason_refuses_the_whole_write_and_nothing_lands
- AC-4: WHEN a reason names a live session THEN it is linked once, in order, and the reason is kept as given.
  verified: tests/traen/app/test_plan_write_ids.py::test_a_known_id_is_linked_once_in_order_and_the_reason_is_kept_word_for_word
- AC-5: WHEN a reason names a removed session, or one the same write creates THEN the write lands and links it.
  verified: tests/traen/app/test_plan_write_ids.py::test_a_removed_sessions_id_is_accepted_and_linked, tests/traen/app/test_plan_write_ids.py::test_an_id_created_in_the_same_write_is_accepted_and_linked
- AC-6: WHEN a reason names a plan item's id THEN it is linked, and an unknown one refuses every session write.
  verified: tests/traen/app/test_plan_tool_trails.py::test_an_item_id_in_a_session_reason_is_kept_as_a_link_in_the_order_named, tests/traen/app/test_plan_tool_trails.py::test_an_unknown_item_id_in_a_session_reason_refuses_every_session_write
