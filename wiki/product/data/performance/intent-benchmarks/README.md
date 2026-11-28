---
summary: Typical power, pace and heart rate per kind of session, to judge whether a number is usual.
intent: active
built: partial
---

# Intent benchmarks

For each sport, the sessions of the last 12 weeks are grouped by their main stimulus (recovery, endurance,
tempo, threshold, VO2max, sprint). Each group gives the median and the middle half of power (on the bike) or pace
(run and swim) over the work periods, the median heart rate and the typical duration, with how many sessions it
rests on: under 3 is insufficient, 3 to 4 low, 5 to 6 usable, 7 or more sufficient.

A session with only a time and a distance, a recording flagged as a glitch, or one faster than the world record
is left out, and the read says how many. The read is built and tested, but today it reaches the athlete only
through an unpublished tool and the operator's terminal: no screen and no published tool shows it.

## Open questions

- Should the benchmarks be published to the athlete's Claude, shown on a screen, or left to the session context,
  which compares a session with its newest comparable ones?

## Works when

- AC-1: WHEN 8 endurance and 5 threshold runs fall in the window THEN each intent gets its median pace, rated
  sufficient and usable.
  verified: tests/traen/analytics/test_benchmarks.py::test_run_benchmark_rows_and_confidence
