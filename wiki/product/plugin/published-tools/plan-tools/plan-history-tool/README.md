---
summary: "One session's, plan item's or week item's revisions, oldest first, each with its author and reason."
intent: active
built: done
depends_on: [revision-history]
---

# plan_history

Takes exactly one of a session id, an item id or an ISO week, which names that week's week item. Returns
every revision, oldest first: its number, author, reason and time, the id of the write that cut it (null
before write ids), and a session's date and whether it was a removal, or an item's status. It is the
record of why a session or item is as it is, and of who changed it. plan_revert restores any of these
revisions.

## Works when

- AC-1: WHEN an item id or an ISO week is named THEN that item's revisions are returned.
  verified: tests/traen/app/test_plan_tool_trails.py::test_plan_history_reads_an_items_revisions_oldest_first, tests/traen/app/test_plan_tool_trails.py::test_plan_history_reads_a_weeks_item_by_its_iso_week
- AC-2: WHEN none or more than one is named THEN the call is refused.
  verified: tests/traen/app/test_plan_tool_trails.py::test_plan_history_takes_exactly_one
