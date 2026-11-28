---
summary: A readable one-line title for each Garmin activity, built from its laps and its label.
intent: active
built: done
depends_on: [intervals]
---

# Session titles

Each Garmin activity gets a title that says what was done, as a coach writes it on a whiteboard: a
structured session lists its parts ("Run: 15 min WU, 5x1km @3:55/km, P. 2:00, 10 min CD"), a steady one
its duration, label and average ("Bike: 72 min tempo @245w"). A swim's pace is per 100 m; a strength or
other session gives its duration only.

A run's or ride's parts come from what the recording states: the watch's workout steps, else the laps
the athlete pressed, else one steady part. The watch's auto-laps are never reps. Reps are written by
time when they agree more closely in time than in distance ("6x21s" strides). A duration under 10 minutes
reads as measured ("6x1:30"). A title is at most 200 characters.

## Works when

- AC-1: WHEN a ride holds a warm-up, three 10-minute reps at 310 W with 3-minute rests, and a cool-down
  THEN its title reads "Bike: 20 min WU, 3x10 min @310w, P. 3:00, 20 min CD".
  verified: tests/traen/transformers/test_title_generator.py::TestStructuredSessions::test_classic_bike_intervals
- AC-2: WHEN a varied run has no lap the athlete pressed THEN it is titled as a steady session.
  verified: tests/traen/transformers/test_title_generator.py::TestStructuredSessions::test_stochastic_no_manual_laps
- AC-3: WHEN a strength session lasted 45 minutes THEN its title reads "Strength: 45 min".
  verified: tests/traen/transformers/test_title_generator.py::TestStrengthAndOther::test_strength_session
- AC-4: WHEN an easy run has only the watch's auto-laps THEN it is titled as one steady part, whatever
  the laps' zones.
  verified: tests/traen/transformers/test_session_parts.py::TestNoRecordedStructure::test_an_easy_run_with_auto_laps_is_one_steady_part
- AC-5: WHEN a run holds the watch's steps for strides THEN the title lists the strides by time and the
  auto-laps inside the warm-up step are the warm-up.
  verified: tests/traen/transformers/test_session_parts.py::TestTheWatchsSteps::test_strides_are_reps_by_time_and_the_auto_laps_are_the_warm_up
- AC-6: WHEN the athlete pressed laps around reps THEN the auto-laps before a press merge into its part.
  verified: tests/traen/transformers/test_session_parts.py::TestPressedLaps::test_auto_laps_merge_into_the_lap_the_athlete_closed
