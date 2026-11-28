---
summary: "Logs a session done without a recording; it counts and matches like a synced one."
intent: active
built: done
depends_on: [self-reports]
---

# log_activity

For a session the athlete did without a device recording. Claude gives the sport (an unlisted one as
other, named in the title), a short title, the date (not after today) and the duration, and only what the
athlete said of start time, distance, average heart rate, RPE, feel and notes; strength sets follow the
contract's format.

It is stored as an activity like a synced one: it counts in load and matches a planned session of the
same sport and date. A swim's load is its minutes at the swim rate, whatever else is sent. Any other's is Claude's
reasoned estimate, else the RPE read low, else a flat rate; the answer names the basis. An activity overlapping one
of its sport is refused unless the athlete confirms it was a separate session. A later recording of the
same session replaces it.

## Works when

- AC-1: WHEN an activity overlaps a stored one of its sport THEN it is refused, unless the athlete
  confirms it was separate.
  verified: tests/traen/test_manual_activity.py::test_duplicate_guard_same_day
- AC-2: WHEN a recording of the same session syncs later THEN it replaces the logged one and the load
  counts once.
  verified: tests/traen/test_manual_activity.py::test_synced_activity_supersedes_manual_report
