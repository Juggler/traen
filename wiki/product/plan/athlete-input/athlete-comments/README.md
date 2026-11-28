---
summary: The athlete's words on a session, kept with its date and title for their Claude.
intent: active
built: done
---

# Athlete comments

The athlete can comment on a planned session in the app. The comment is kept as written, with its time; an
empty one is refused. Their Claude reads it in the athlete's input with the session's date, title and sport,
so it knows which session the words are about. A comment wakes no one: it is read when a conversation opens.
Comments are written in the app only; the plugin reads them and never writes them.

The athlete reads and writes them on the session screen: [Session comments](../../../ui/session-screen/session-comments/README.md).

## Works when

- AC-1: WHEN a comment's session is on the plan THEN the read gives the session's date, title and sport with
  the words.
  verified: tests/traen/app/test_checkin_tools.py::test_a_comment_carries_the_session_it_is_on_and_says_so_when_that_is_gone
- AC-2: WHEN its session is no longer on the plan THEN the comment is still listed, without that session's
  fields.
  verified: tests/traen/app/test_checkin_tools.py::test_a_comment_carries_the_session_it_is_on_and_says_so_when_that_is_gone
