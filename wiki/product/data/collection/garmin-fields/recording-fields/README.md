---
summary: The samples, laps, pool lengths and workout steps decoded from each recording.
intent: active
built: done
---

# Recording fields

A recording holds a sample per second: heart rate, power, speed, cadence, position, altitude and, from a
capable watch or strap, running dynamics. It also holds the laps, a pool swim's lengths with each
length's stroke and stroke count, the watch's own [workout steps](../../../recordings/watch-steps/README.md),
the devices that recorded it, which tell a paired sensor from the wrist, and the session's totals.

A file with several sports, such as a triathlon, keeps the sport with the most recorded time as its main
leg and says how many legs it held. Gaps are read for what they are: a pause stays a pause, a short
smart-recording gap is filled and counted as filled, and a forward jump of the watch's clock is cut out
rather than filled with samples.

## Works when

- AC-1: WHEN the watch's clock jumps forward mid-recording THEN the jump is cut out of the timeline.
  verified: tests/traen/transformers/test_fit_parser.py::TestClockJump::test_a_clock_jump_is_cut_out_of_the_timeline
- AC-2: WHEN the watch was paused for a long stop THEN the stop stays a pause, never a clock jump.
  verified: tests/traen/transformers/test_fit_parser.py::TestClockJump::test_a_long_pause_is_never_taken_for_a_clock_jump
- AC-3: WHEN a file holds several sports THEN its main leg is the sport with the most recorded time.
  verified: tests/traen/transformers/test_fit_parser.py::test_multisport_main_session_is_the_sport_owning_most_recorded_time
