---
summary: Sleep, HRV, resting heart rate and the watch's other daily readings, kept as observed.
intent: active
built: done
---

# Wellness

Wellness is what the watch says about the athlete's nights and days: sleep, overnight HRV, resting heart rate,
stress, Body Battery, weight and Garmin's endurance score. traen keeps each reading as Garmin gave it, one per
metric per day, and reads it against the athlete's own usual range.

Kept as observed means: a reading replaces only a reading; a vendor failure (rate limit, server error, timeout)
never overwrites a stored row, and with no row yet it is stored as a hole, so the hole shows. A value Garmin
later withdraws stays. A day is fetched again until it is final. Wellness describes the athlete; it never
adjusts a load, a threshold or a plan. The stage's rules are in
[the data pipeline](../../../data-pipeline.md#wellness).

## Works when

- AC-1: WHEN a re-fetch fails at Garmin's end for a day already stored THEN the stored readings stay exactly as
  they were.
  verified: tests/traen/test_wellness_range.py::test_a_vendor_gap_writes_nothing_over_a_stored_row
- AC-2: WHEN a later answer has no value for a stored reading THEN the reading stays; a new value replaces it.
  verified: tests/traen/test_wellness_range.py::test_an_observed_row_is_replaced_only_by_an_observed_value
