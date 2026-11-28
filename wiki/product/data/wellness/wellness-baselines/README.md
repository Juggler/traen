---
summary: Each metric against the athlete's own usual range; a missing day says why.
intent: active
built: done
---

# Wellness baselines

Each reading is compared, on read, with the athlete's own range: the median and a robust spread of the
last 28 days (the chronic band) and of the last 7 (the acute band), HRV on a log scale. Each metric's spread has
a floor, so a metric stuck on one value does not turn an ordinary dip into an extreme. A reading is normal, or
mildly, strongly or extremely high or low.

A band's standing grows with days observed: unavailable below 14 of 28, then provisional, established from
21, strong from 26. HRV also has a 7-day trend against its 28-day reference, with watch, concern and alarm
states. A whole-day reading (stress, the day's lowest Body Battery) is not scored until the day ends. A hole
names its recorded reason: not worn, worn with no signal, not available at Garmin, or a vendor failure.

## Works when

- AC-1: WHEN a band holds 13, 14, 21 or 26 observed days THEN it reads unavailable, provisional, established or
  strong.
  verified: tests/traen/analytics/test_wellness_baselines.py::test_ladder_boundaries
- AC-2: WHEN a metric has had no spread for 28 days THEN a reading is scored against the metric's floor.
  verified: tests/traen/analytics/test_wellness_baselines.py::test_a_band_with_no_spread_is_scored_against_the_floor_neither_refused_nor_forced_normal
- AC-3: WHEN days in a row were not worn THEN the hole is one span naming that reason.
  verified: tests/traen/analytics/test_wellness_unobserved.py::TestTheHoleIsNamed::test_a_contiguous_hole_becomes_one_span_with_its_recorded_reason
