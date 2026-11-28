---
summary: A session changed since it was read is refused; re-read and fold the change in.
intent: active
built: done
---

# Stale revision guard

A session is sent whole, so a write made from an old read would quietly undo whatever landed since. Each full
read of a session therefore returns a token for the exact state it read, and the write hands it back. When
the session changed since, the write is refused, naming its current token. The refusal and the contract tell
the writer to re-read, fold its change into what came back and write again, never re-sending its copy
unchanged or inventing a token.
A token is never refreshed at write time: a stale write is refused, never quietly rebased. The check holds
against another write landing at the same moment. A compact read issues no token. A restore takes none, since
it re-applies the session's own history.

## Works when

- AC-1: WHEN one session in a write carries a stale token THEN the whole write is refused, naming the re-read,
  and no other session lands.
  verified: tests/traen/app/test_put_sessions.py::test_one_stale_token_refuses_the_whole_call
- AC-2: WHEN a session is sent without an id THEN its token must be "new", and any other token is refused.
  verified: tests/traen/app/test_put_sessions.py::test_the_gates_hold_on_every_submitted_session
