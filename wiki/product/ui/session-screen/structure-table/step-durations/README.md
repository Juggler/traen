---
summary: A timed step, hold or rest reads in seconds, minutes and seconds or hours, never a decimal minute.
intent: active
built: done
---

# Step durations

A timed step, a strength hold and a rest read as a person says them: seconds under a minute ("20 s"),
whole minutes or minutes and seconds under an hour ("10 min", "1:30 min"), and hours from an hour
("4:35 h"). A run's or ride's step is stored in minutes, so a 20 s stride is a third of a minute; it
still reads "20 s", never "0.3333 min". The session card's main set and the intensity chart's caption
read the same way.

## Works when

- AC-1: WHEN a step is timed in a fraction of a minute THEN it reads in seconds or in minutes and
  seconds, and from an hour in hours.
  verified: tests/traen/pages/dashboard/test_plan_view.py::test_a_timed_step_reads_in_seconds_or_minutes_and_seconds_never_a_decimal_minute
- AC-2: WHEN a strength hold or rest is timed in seconds THEN a whole minute reads in minutes.
  verified: tests/traen/pages/dashboard/test_plan_view.py::test_formatting_helpers
