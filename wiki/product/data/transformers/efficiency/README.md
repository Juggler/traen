---
summary: Efficiency factor, decoupling, and the effort reported against what that output usually costs.
intent: active
built: done
depends_on: [perceived-effort]
---

# Efficiency

Three descriptions of how a session went, none a verdict on its own.

The efficiency factor is output per heartbeat: a ride's weighted power or a run's speed (grade-adjusted
where Garmin sends it) over heart rate; swims and strength have none. Its trend compares steady
aerobic sessions of 30 minutes or more, three a side: higher, lower or stable (within 5 % for runs, 8 %
for rides), with medians. The runs' [HR at pace](easy-run-hr-at-pace/README.md) takes the pace mix out.

Decoupling is the fall in output per heartbeat between a steady effort's halves, less a cool-down whose
heart rate falls. Swims, intervals or under 40 paired minutes have none; no flag reads it.

The reported [effort](../../intensity/perceived-effort/README.md) is set against what that output
usually costs: higher reads as possible overreach, lower as headroom; a heart-rate-only session has none.

## Works when

- AC-1: WHEN a session is a swim or strength session, or has no heart rate THEN it has no efficiency
  factor.
  verified: tests/traen/analytics/test_efficiency.py::test_ef_none_without_hr_or_for_other_sports
- AC-2: WHEN a week holds only interval sessions THEN no efficiency trend is claimed.
  verified: tests/traen/analytics/test_efficiency.py::test_a_week_of_intervals_no_longer_reads_higher_against_an_easy_base
- AC-3: WHEN a side holds fewer than three steady sessions THEN no trend is claimed; else it reads higher, lower
  or stable with each side's medians.
  verified: tests/traen/analytics/test_efficiency.py::test_fewer_than_three_steady_sessions_on_a_side_is_insufficient_not_a_trend, tests/traen/analytics/test_efficiency.py::test_the_trend_reads_higher_lower_or_stable_and_says_both_ways_what_each_can_be, tests/traen/analytics/test_efficiency.py::test_the_stable_band_is_each_sports_measured_noise, tests/traen/analytics/test_efficiency.py::test_each_side_carries_the_medians_of_what_else_moves_ef
- AC-4: WHEN a run's decoupling was stored on the older formula THEN it reads the figure today's formula
  gives.
  verified: tests/traen/analytics/test_efficiency.py::test_a_legacy_run_and_a_new_run_read_the_same_decoupling
- AC-5: WHEN either half of a steady run holds fewer than 20 minutes of paired readings THEN it has no
  decoupling, and no drift raises a strain flag.
  verified: tests/traen/transformers/test_garmin_transformer.py::TestAerobicDecoupling::test_a_steady_run_needs_1200_pairs_in_each_half, tests/traen/transformers/test_garmin_transformer.py::TestAerobicDecoupling::test_a_heart_rate_dropout_in_one_half_takes_a_50_min_runs_figure_away, tests/traen/transformers/test_garmin_transformer.py::TestAerobicDecoupling::test_a_ride_with_8_pct_drift_stores_its_figure_over_40_paired_minutes_and_no_strain, tests/traen/transformers/test_domain_classifier.py::TestStrainFlag::test_a_3_h_ride_drifting_8_pct_stores_no_strain_label
- AC-6: WHEN the warm-up found is shorter than 10 minutes, or none was found, THEN the first 10 minutes stay
  out of the decoupling, and a steady start from standstill reads no drift.
  verified: tests/traen/transformers/test_garmin_transformer.py::TestAerobicDecoupling::test_a_warm_up_under_10_minutes_is_extended_to_10, tests/traen/transformers/test_garmin_transformer.py::TestAerobicDecoupling::test_a_standing_start_stores_no_drift
