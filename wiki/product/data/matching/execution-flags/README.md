---
summary: Reads 28 days of done sessions as overreach, headroom or a low threshold; each a candidate.
intent: active
built: done
depends_on: [interval-adherence, wellness-baselines, glitch-flags, efficiency]
---

# Execution flags

Per sport, 28 days of done runs, rides and swims are read, effort against that output's usual cost:

- **Overreach**: sessions cost more than usual (three rated or more), and two steady ones show 5 % heart-rate
  drift, or two fall under target. Confirmed by an HRV concern within 7 days whose 7 nights hold no ill day.
- **Headroom**: three power or pace targets beaten at less cost than usual, wellness observed, no channel
  persistently adverse. Confirmed over two weeks, 90 % of due sessions done.
- **Low threshold**: three sessions beat power or pace targets at no extra reported cost or unrated; a retest
  follows.

Each flag carries dated evidence, marked inside an illness, and is a candidate, never a decision. A
glitch-flagged recording is no evidence. The cut-offs are heuristics.

## Works when

- AC-1: WHEN wellness is unobserved or any one channel is persistently adverse in the window THEN headroom is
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
