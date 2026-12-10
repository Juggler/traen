---
summary: Finds a session's work periods and strips the warm-up, cool-down and recoveries.
intent: active
built: done
depends_on: [intensity-domains]
---

# Bout detector

The bout detector reads a session's intensity second by second against the athlete's boundaries (first
threshold, threshold) and finds the periods of deliberate work. An easy start or end of up
to 20 minutes is stripped. An easy stretch of 30 seconds or more ends a bout.

On a run or ride, laps the athlete pressed mark the bouts, auto-laps never. A swim always takes its laps,
its per-second speed being the least trustworthy stream. A paused rest still separates two reps; a sensor
dropout neither ends a bout nor reads as easy.

Each bout gets its seconds in each [intensity band](../../intensity/intensity-domains/README.md), and the
session a structure: continuous, long, short or micro intervals, sprint repeats, or stochastic. On power or
speed, three or more bouts below tempo are one effort, a run's only if its grade shows no hills.

## Works when

- AC-1: WHEN a swim's laps are typed THEN they are its bouts, however each lap was started.
  verified: tests/traen/transformers/test_bout_detector.py::TestBoutDetection::test_swim_always_trusts_its_laps
- AC-2: WHEN a ride or run has only auto-laps THEN its bouts come from the stream, not the laps.
  verified: tests/traen/transformers/test_bout_detector.py::TestBoutDetection::test_non_swim_still_requires_manual_laps
- AC-3: WHEN a 30-minute easy warm-up precedes the work THEN the work is still found, and no more than
  20 minutes is counted as warm-up.
  verified: tests/traen/transformers/test_bout_detector.py::TestBoutDetection::test_warmup_capped_at_20_minutes
- AC-4: WHEN reps are separated by paused standing rests THEN each rep stays its own bout.
  verified: tests/traen/transformers/test_bout_detector.py::TestPausedSession::test_with_the_masks_a_paused_standing_rest_still_separates_the_reps
- AC-5: WHEN a sensor drops out inside a steady effort THEN the effort stays one bout and the lost seconds
  do not read as easy.
  verified: tests/traen/transformers/test_bout_detector.py::TestSecondsWithoutAReading::test_a_dropout_inside_a_steady_effort_neither_splits_it_nor_reads_as_easy
- AC-6: WHEN a ride holds two sweet-spot reps with a ridden recovery THEN its interval analysis holds them.
  verified: tests/traen/transformers/test_garmin_transformer.py::test_a_two_rep_sweet_spot_ride_has_its_reps_and_no_decoupling
