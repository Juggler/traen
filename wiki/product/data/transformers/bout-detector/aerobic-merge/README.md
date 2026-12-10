---
summary: Reads three or more bouts below tempo on power or speed as one continuous effort.
intent: active
built: done
---

# One aerobic effort

An easy run or ride whose pace or power crosses the easy/endurance line again and again is one effort, not
intervals: three or more bouts, none at tempo or above, with under a tenth of the work's seconds at tempo or
above, become one continuous bout, so the session gets a decoupling figure and a place in the efficiency
trend (WORKLOG D239). A run needs its grade, since raw speed cannot see a hill rep: a slow one falls between
the bouts, a fast one is a bout. So a run is one effort only when under a quarter of its bouts' graded
seconds, and under a quarter of the seconds between them, climb at +3 % or steeper, and fewer than three of
its bouts each climb that much. Heart-rate streams and
swims keep their structure. The cut-offs are heuristics.

## Works when

- AC-1: WHEN an easy run's pace straddles the lower boundary on the flat THEN it reads as one effort and
  carries a decoupling figure; without a grade it keeps its structure.
  verified: tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_a_straddling_easy_run_reads_continuous_on_its_grade_channel, tests/traen/transformers/test_garmin_transformer.py::TestAerobicMergeEndToEnd::test_a_straddling_easy_run_reads_continuous_and_carries_a_figure
- AC-2: WHEN a run's slow uphill reps fall between its bouts THEN it keeps its structure, however long the
  run around them.
  verified: tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_hill_reps_on_raw_speed_keep_their_structure, tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_hill_reps_in_a_longer_run_keep_their_structure, tests/traen/transformers/test_garmin_transformer.py::TestAerobicMergeEndToEnd::test_a_hill_rep_run_does_not_read_continuous
- AC-3: WHEN a run's uphill reps are fast enough to be its bouts THEN it keeps its structure.
  verified: tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_hill_reps_run_above_the_lower_boundary_keep_their_structure, tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_fast_hill_reps_inside_an_easy_run_above_the_line_keep_their_structure
- AC-4: WHEN every slow-down of a rolling run is uphill THEN it keeps its structure.
  verified: tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_a_rolling_run_whose_every_slow_down_is_uphill_keeps_its_structure
- AC-5: WHEN a ride straddles the lower boundary THEN it reads as one effort, no grade needed; with a tempo
  finish over a tenth of its work, it keeps its structure.
  verified: tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_a_straddling_endurance_ride_reads_continuous_without_a_grade, tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_a_tempo_finish_inside_an_endurance_bout_keeps_the_structure
- AC-6: WHEN the stream is heart rate THEN the session keeps its structure.
  verified: tests/traen/transformers/test_bout_detector.py::TestAerobicMerge::test_a_straddling_run_on_heart_rate_keeps_todays_structure
