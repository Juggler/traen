---
summary: Sessions by ISO week, with time, count, and what changed since first written and why.
intent: active
built: done
---

# Training weeks

The plan is read by date range. A compact read gives each ISO week in the range: how many sessions it holds,
their planned minutes, and what changed since the week was first written; it also gives the whole plan's
first and last planned day and lists the sessions as a table. A full read returns each session in the format
the session write takes, with its token, so a read, an edit and a write round-trip.

What changed is the net difference per session between the week as first written and now: its minutes, a
step on the easy, quality and hard ladder, a new date, and the sessions removed or added since. Each changed
session carries the reason for its latest change. Three small cuts add up to a change no single edit looked
like; this shows it to the next conversation before it cuts again.

## Works when

- AC-1: WHEN no range is given THEN the read covers the athlete's current ISO week, Monday to Sunday.
- AC-2: WHEN the sessions of a full read are sent back unchanged to the session write THEN nothing is written
  and each keeps its token.
  verified: tests/traen/app/test_put_sessions.py::test_the_full_read_round_trips_into_put_sessions_unchanged
- AC-3: WHEN the read is compact THEN it issues no token, so changing a session needs a full read.
- AC-4: WHEN a session changed after its week was first written THEN the week names the net change and the
  reason for the session's latest change.
