---
summary: "One session exactly as a write takes it: its text and its revision token."
intent: active
built: done
---

# plan_session

Returns one session by its id as exactly one put_sessions item: its full content as text in the session
format, which holds its id and its day, and its revision token. Claude edits the text and sends the item
back whole; sent back unedited, it changes nothing. The token makes the write refuse if the session
changed after this read, so Claude never overwrites a change it has not seen.

## Works when

- AC-1: WHEN the answer is sent back whole THEN put_sessions takes it and nothing changes; WHEN its text
  is edited first THEN the session is updated.
  verified: tests/traen/app/test_put_sessions.py::test_a_plan_session_answer_sent_whole_is_a_put_sessions_item
- AC-2: WHEN a session is read THEN the answer holds only its text and its revision token.
  verified: tests/traen/app/test_put_sessions.py::test_a_read_item_holds_only_fields_the_write_takes
