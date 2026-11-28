---
summary: "Statistics per segment and channel from a closed list, each with its sample count."
intent: active
built: done
---

# session_stats

Computes only what Claude asks for. Claude names segments (from session_structure, or a span in seconds),
channels (heart rate, power, speed, cadence, altitude, ground contact and others) and statistics from a
closed list: mean, median, extremes, spread, slope, halves and quarters, the value at a moment, time above
or below a value, and time in a band, by default the prescribed target ±5 % or its zone. They are computed over the
recording's 5-second bins.

Each value carries its sample count and a status: a missing channel, too few samples or no target says
so, never a silent zero. Targets resolve on the anchors of the session's day. A segment or statistic
outside the grammar is refused before anything is read.

## Open questions

- It fails with an error on two production sessions, not yet read. What do those sessions lack, and
  should they get a clear refusal?

## Works when

- AC-1: WHEN a segment or statistic is outside its grammar THEN the call is refused before any read,
  naming the forms it takes.
  verified: tests/traen/app/test_session_toolkit_tools.py::test_session_stats_publishes_its_two_grammars_and_refuses_a_typo_before_the_read
