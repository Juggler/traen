---
summary: Best power and pace over set durations and distances, and where in the session each fell.
intent: active
built: done
---

# Peak efforts

Every ride with power gets its best average power over 5 and 30 seconds and 1, 3, 5, 12, 20 and 60
minutes. Every run gets its fastest 400 m, 800 m, 1 km, mile, 3 km, 5 km and 10 km.

Each best says where it fell: how many seconds of active recording came before it, so a 20-minute best
at the start of a ride and one after three hours are told apart. Paused time is not counted as work
before it. A tie goes to the earliest window, the weaker claim about durability. A best the session was
too short for is missing, never a zero. When a tenth or more of a ride's seconds were filled across
recording gaps, its 5-second, 1, 5 and 20-minute bests take Garmin's figure where higher. A flagged recording keeps
its bests stored, and every reader leaves them out.

## Works when

- AC-1: WHEN a ride's best 30 seconds starts after 300 seconds of riding THEN the best says it began at
  300 seconds.
  verified: tests/traen/transformers/test_peak_calculator.py::test_peak_power_start_offset_is_the_window_position
- AC-2: WHEN the same best occurs twice THEN the earlier one is credited.
  verified: tests/traen/transformers/test_peak_calculator.py::test_peak_power_start_offset_ties_go_to_the_earliest_window
- AC-3: WHEN a session is shorter than a window THEN that best is missing, not zero.
  verified: tests/traen/transformers/test_peak_calculator.py::test_peak_power_too_short
- AC-4: WHEN the athlete paused before a best THEN the paused time is not counted before it.
