---
summary: One session's revisions, oldest first, each with its date, author and reason.
intent: active
built: done
---

# Revision history

A session's history lists its revisions oldest first. Each gives its number, the date the session was on at
that revision, who wrote it, the reason, when, and the id of the write that cut it (empty before write ids);
a removal is marked as one. A move shows as a new date. Any
listed revision can be restored ([restore](../revision-restore/README.md)). A session with no revisions is an
error, so a wrong id is caught rather than answered with an empty list.

## Works when

- AC-1: WHEN a session moved to another date THEN its history shows each date, and the move's reason on the
  latest revision.
  verified: tests/traen/app/test_put_sessions.py::test_a_date_in_another_week_moves_the_session_to_the_end_of_that_week
- AC-2: WHEN a revision was cut by a write THEN the history shows that write's id, and an empty one before write ids.
  verified: tests/traen/app/test_plan_write_ids.py::test_plan_history_shows_each_revisions_write_id_and_null_before_write_ids
