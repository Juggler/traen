---
summary: Compares each planned rep and rest with what was done, by the watch's steps when present.
intent: active
built: done
depends_on: [session-matching, zones, watch-steps]
---

# Interval adherence

Where a plan prescribes repetitions, each planned rep is paired with a rep done, by order and size: a skipped
rep is one missed rep. An easy work step before or after the repeats is the
warm-up or cool-down. A rep outside half to twice its planned size never pairs. A rep is on
target within 10 % (at least 2 s) of its duration, 10 % of its distance and 5 % of its intensity, on its
anchor that day. Heart rate is judged only up to 105 % of LTHR, on reps of
2 min or more. A graded test is judged on its laps.

When the watch recorded the workout's steps, the whole plan is aligned to them. One continuous effort
is judged on its minutes and time in zone. Reads recompute on the sync's anchors (a dashboard week past the
plan window on today's); a failure serves the linked session's stored copy.

## Works when

- AC-1: WHEN one rep of a set is skipped THEN one rep reads missed and every other rep pairs on target.
  verified: tests/traen/analytics/test_adherence.py::TestSetAwareAlignment::test_mid_set_skip_does_not_cascade
- AC-2: WHEN a rep's heart-rate target is above 105 % of LTHR THEN its heart rate gives no verdict.
  verified: tests/traen/analytics/test_adherence.py::TestHrAnchoredTargets::test_hr_target_skipped_above_threshold_intensity
- AC-3: WHEN the watch's steps hold a skipped stride THEN that stride reads missed.
  verified: tests/traen/analytics/test_adherence_watch_steps.py::TestTheWholePlanAligns::test_a_stride_the_athlete_skipped_is_missed_and_the_block_is_still_found
- AC-4: WHEN an easy run is planned as an easy work step then six strides THEN six reps are counted.
  verified: tests/traen/analytics/test_easy_lead_in_reps.py::TestTheComparison::test_six_strides_after_an_easy_block_count_six_of_six
- AC-5: WHEN a 20 s stride lasts 22 s THEN it is on target.
  verified: tests/traen/analytics/test_easy_lead_in_reps.py::TestDurationTolerance::test_two_seconds_on_a_stride_is_on_target
