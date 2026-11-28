---
summary: Every change to a session is a revision with its author and reason; earlier revisions are kept.
intent: active
built: done
---

# Revisions

Every write that changes a session cuts a new revision of it: its whole content, who wrote it, the reason and
the time. Earlier revisions are kept. A removal is a revision too: the session's last state, kept and marked
removed. A write that changes nothing, or only derived values, cuts no revision. The week that holds the
sessions is made when a write first needs it and is never deleted, since an empty planned week means
something. A week's change since first written, a session's history and a restore all read these revisions.
Each revision names the write that cut it ([write ids](write-ids/README.md)), and a whole write can be
[undone](write-undo/README.md) in one step.

## Works when

- AC-1: WHEN a session is removed THEN its history ends with a revision marked removed, with the reason.
  verified: tests/traen/app/test_put_sessions.py::test_only_a_named_session_is_removed_and_a_removal_can_be_reverted
