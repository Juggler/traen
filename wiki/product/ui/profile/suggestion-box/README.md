---
summary: "Report a bug or suggest a change; a half-typed draft survives a reload."
intent: active
built: done
---

# Suggestion box

From Profile the athlete can tell the people building the app what is broken or what would make it
better. They mark it an idea, a bug or other, write as much as they like in plain text, and send. The
draft is kept on the device as it is typed, so leaving, navigating or reloading keeps it, and sending
clears it. Their own suggestions are listed below, newest first. A suggestion is stored in the app and
sent nowhere else.

## Works when

- AC-1: WHEN the athlete sends a suggestion THEN it is stored and no connection leaves the app.
  verified: tests/traen/app/test_rest_suggestions.py::test_submit_calls_nothing_outside_the_app_and_stores_the_row
- AC-2: WHEN the athlete has sent several THEN they are listed newest first.
  verified: tests/traen/app/test_rest_suggestions.py::test_newest_first_ordering
- AC-3: WHEN the page reloads with a suggestion half typed THEN the draft is still in the box.
