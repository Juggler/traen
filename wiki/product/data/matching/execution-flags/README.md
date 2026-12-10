---
summary: Reads 28 days of done sessions as overreach, headroom or a low threshold; each a candidate.
intent: active
built: done
depends_on: [interval-adherence, wellness-baselines, glitch-flags, efficiency]
---

# Execution flags

Per sport, 28 days of done runs, rides and swims are read against that output's usual cost:

- **Overreach**: sessions cost more than usual (three rated or more), and two fall under target or do their
  reps as one effort; heart-rate drift is no evidence. Confirmed by an HRV concern within 7 days, its 7 nights
  free of illness.
- **Headroom**: three power or pace targets beaten at less cost than usual, two wellness channels scored,
  none persistently adverse. Confirmed over two weeks, 90 % of due sessions done.
- **Low threshold**: three sessions beat power or pace targets at no extra reported cost or unrated; a retest
  follows.

Each flag carries dated evidence, marked inside an illness, and is a candidate, never a decision. A
glitch-flagged recording is no evidence. The cut-offs are heuristics.

## Works when

- AC-1: WHEN fewer than two channels were scored or one is persistently adverse in the window THEN headroom is
  not raised; a good-direction 7-day mean, a single night or a Garmin score does not withhold it.
  verified: tests/traen/analytics/test_execution_flags.py::test_headroom_needs_wellness_coverage_and_clean_wellness, tests/traen/analytics/test_execution_flags.py::test_headroom_fires_on_a_window_with_no_persistent_flag, tests/traen/analytics/test_execution_flags.py::test_any_one_channel_persistently_adverse_withholds_headroom, tests/traen/analytics/test_execution_flags.py::test_headroom_fires_beside_a_good_direction_a_single_night_or_a_garmin_score
- AC-2: WHEN an HRV concern falls within seven days of the costly sessions THEN overreach is confirmed, and not
  when it falls later.
  verified: tests/traen/analytics/test_execution_flags.py::test_overreach_confirmation_requires_contemporaneous_hrv
- AC-3: WHEN only heart-rate targets are beaten THEN no low-threshold flag is raised.
  verified: tests/traen/analytics/test_execution_flags.py::test_anchor_stale_low_ignores_hr_fallback_targets
- AC-4: WHEN the HRV concern's 7 nights hold a recorded ill day THEN overreach stays a candidate with the
  illness shown, and a persistent row inside an illness still withholds headroom.
  verified: tests/traen/analytics/test_execution_flags_illness.py::test_an_hrv_concern_inside_an_illness_leaves_the_overreach_a_candidate_with_the_illness_shown, tests/traen/analytics/test_execution_flags_illness.py::test_a_concern_in_the_week_after_an_illness_holds_its_ill_nights_and_confirms_nothing, tests/traen/analytics/test_execution_flags_illness.py::test_the_same_concern_seven_days_after_the_last_ill_day_confirms, tests/traen/analytics/test_execution_flags_illness.py::test_a_withdrawn_illness_gives_the_confirmation_back, tests/traen/analytics/test_execution_flags_illness.py::test_an_ill_persistent_row_still_withholds_headroom, tests/traen/analytics/test_execution_flags.py::test_an_hrv_concern_inside_a_recorded_illness_still_withholds_headroom
- AC-5: WHEN a 7-day mean has fewer than 14 nights before its seven, or an HRV trend fewer than 21, THEN that
  channel could not be scored and headroom waits; a reading scored adverse withholds it.
  verified: tests/traen/app/test_week_review_execution_flags.py::test_headroom_waits_for_a_reading_that_could_be_scored, tests/traen/app/test_week_review_execution_flags.py::test_at_21_nights_a_resting_hr_7_day_high_withholds_the_headroom_it_allowed, tests/traen/app/test_week_review_execution_flags.py::test_the_hrv_trend_counts_once_its_reference_holds_21_nights, tests/traen/app/test_week_review_execution_flags.py::test_each_channel_needs_its_seven_day_minimum_of_nights
- AC-6: WHEN two long rides drift 8 % beside sessions rated hard and none falls under target THEN no overreach is
  raised; two under target, or two whose planned reps were ridden as one effort, raise it.
  verified: tests/traen/analytics/test_execution_flags.py::test_long_rides_drifting_8_pct_beside_a_hard_rated_block_raise_no_overreach, tests/traen/analytics/test_execution_flags.py::test_the_under_target_leg_needs_two_sessions_beside_a_hard_rated_block, tests/traen/analytics/test_execution_flags.py::test_reps_ridden_as_one_effort_are_under_target_sessions_beside_a_hard_rated_block, tests/traen/app/test_week_review_execution_flags.py::test_tempo_reps_ridden_as_one_effort_beside_a_hard_rated_block_raise_overreach, tests/traen/analytics/test_status_ladder.py::test_reps_ridden_as_one_effort_carry_rule_6bs_verdict_whatever_rung_decides
