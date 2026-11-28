---
summary: A new session matching a live one's date, sport and title is that session, or is refused.
intent: active
built: done
---

# Duplicate guard

Two conversations do not share memory, and a call may be retried. So a session sent without an id, whose
date, sport and title match a live session's (case, spacing and punctuation aside), is not created twice. With
the same content it is that session: nothing is written for it, and it answers as existing. With other
content the write is refused, naming the live session; to change that session, send it with its id. A
deliberate second copy says so and is created. Two in one call with the same date, sport and title are refused, even with the same content, unless the
second is a deliberate copy. A draft
the plan checks read follows it too, counting the match once and reporting a repeat within it.

## Works when

- AC-1: WHEN a create is retried with the same content THEN it answers the live session as existing and
  changes nothing.
  verified: tests/traen/app/test_put_sessions.py::test_a_retried_create_returns_the_live_session_instead_of_minting_a_second
- AC-2: WHEN a new session matches a live one's date, sport and title with other content THEN the write is
  refused, naming the live session.
  verified: tests/traen/app/test_put_sessions.py::test_a_retried_create_returns_the_live_session_instead_of_minting_a_second
- AC-3: WHEN it says it is a deliberate second copy THEN it is created beside the live one.
  verified: tests/traen/app/test_put_sessions.py::test_a_retried_create_returns_the_live_session_instead_of_minting_a_second
- AC-4: WHEN one call holds two new sessions with the same date, sport and title THEN it is refused.
  verified: tests/traen/app/test_put_sessions.py::test_a_retried_create_returns_the_live_session_instead_of_minting_a_second
