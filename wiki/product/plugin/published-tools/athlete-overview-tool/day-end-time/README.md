---
summary: "The overview's daily table says when each day's last session ended; a log with no clock time has none."
intent: active
built: done
depends_on: [late-evening-finish]
---

# Day end time

athlete_overview's daily table gains `end`, the clock time the day's last session ended on the athlete's
clock, `+1` when it ended after midnight: its start plus its timer or its elapsed time, whichever is
longer, so a pause counts. A self-report or import given no clock time is stored at noon as a placeholder: it
ends no day, and the session list prints no start for it, while a log given a clock time prints its own
(WORKLOG D237).

## Works when

- AC-1: WHEN a day holds sessions THEN `end` is when its last one ended, pauses counted, +1 past midnight, a log with no clock time left out; the session list prints a log's start only when given one.
  verified: tests/traen/analytics/overview/test_overview_brief.py::test_each_day_names_when_its_last_session_ended_and_a_log_with_no_clock_time_has_none
