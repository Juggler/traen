---
summary: A ticked or logged activity counts like a recorded one, until a recording replaces it.
intent: active
built: done
depends_on: [session-matching]
---

# Self-reported activities

An athlete can report a session with no recording: by ticking a planned session in the app or telling
their Claude. Older training comes the same way, through the [history import](../history-import/README.md).
A self-report is kept exactly as stated and read like a Garmin activity, into the same records, so it
counts in load and matches a planned session of its sport and day. A tick books the plan's minutes and
load; a strength log's RPE or a swim report's total replaces it.

A tick or log dated after the athlete's today is refused: it would book load on a future day. A log
overlapping a stored activity of its sport is refused unless the athlete confirms a separate session; a
tick is not, since a day can hold two such sessions. Deleting a self-report never touches a recording. The rules are in
[the manual path](../../../../data-pipeline.md#the-manual-path).

## Works when

- AC-1: WHEN a self-report is transformed again THEN it is replaced, not duplicated, and re-derives the same load.
  verified: tests/traen/test_manual_activity.py::test_retransform_reproduces_manual_result
- AC-2: WHEN a logged activity overlaps a stored one of the same sport THEN it is refused unless the
  athlete confirms a separate session.
  verified: tests/traen/test_manual_activity.py::test_duplicate_guard_same_day
- AC-3: WHEN a session planned after the athlete's today is ticked THEN it is refused and nothing is
  written.
  verified: tests/traen/test_manual_dates_and_echoes.py::test_a_session_planned_after_today_cannot_be_ticked_and_nothing_is_written
