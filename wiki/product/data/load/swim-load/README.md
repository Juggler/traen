---
summary: Scores every swim at one flat rate on its full time, rests and pauses included.
intent: active
built: done
depends_on: [self-reports]
---

# Swim load

A swim's load is its full time times 50 an hour: rough and steady, so fitness and fatigue can add it (owner,
2026-11-22; WORKLOG D146, E-S107). A recording counts the longer of timer and elapsed time, unrounded, ignoring
an elapsed time over 12 h; a logged, ticked or planned swim its minutes; a described one the stated total, else
the longer of its minutes and its sets with rests.

Nothing else moves it: not pace, CSS, moving time, heart rate, an RPE or a stated load, which stays stored,
unused. The rate measures no intensity, so a swim's load reads as estimated and never enters its label: pace,
time in bands and duration decide that. A planned-against-done difference is one of duration.

## Open questions

- Known gap: whether stored minutes are partial is checked on the write day's CSS, so one swim can say
  no_duration at one CSS and read as whole at another; the execution report keeps its record.

## Works when

- AC-1: WHEN a recorded swim's elapsed time is longer than its timer THEN the elapsed time scores, and no
  other figure moves.
  verified: tests/traen/test_swim_load.py::test_a_recorded_swim_scores_the_longer_of_elapsed_and_timer, tests/traen/test_swim_load.py::test_only_the_load_uses_the_elapsed_time
- AC-2: WHEN a swim's pace, CSS, moving time or heart rate differs THEN its load does not.
  verified: tests/traen/test_swim_load.py::test_pace_css_moving_time_and_heart_rate_never_move_a_swim
- AC-3: WHEN a logged swim states a load, RPE, distance or report THEN its minutes score, and what it stated
  stays stored.
  verified: tests/traen/test_swim_load.py::test_every_logged_swim_is_its_minutes_times_the_rate, tests/traen/test_swim_load.py::test_a_parsed_swim_with_a_total_scores_its_logged_minutes_not_its_sets, tests/traen/test_swim_load.py::test_a_described_swim_with_no_total_scores_at_least_what_it_swam
- AC-4: WHEN a swim is planned and done for equal minutes THEN both loads are equal.
  verified: tests/traen/analytics/forecast/test_estimator.py::test_planned_equals_executed_for_equal_minutes
- AC-5: WHEN only a swim's load differs THEN its label does not.
  verified: tests/traen/test_swim_load.py::test_a_swims_label_reads_its_pace_and_does_not_move_with_its_elapsed_time, tests/traen/analytics/prescription/test_analysis.py::TestASwimsClassDoesNotMoveWithItsLoad::test_the_class_is_what_it_was_before_the_flat_load
