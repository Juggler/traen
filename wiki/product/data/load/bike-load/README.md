---
summary: Scores a ride from its power against FTP; without power, from heart rate.
intent: active
built: done
depends_on: [threshold-estimation, hr-load]
---

# Bike load

A ride with power is scored from its normalised power against the FTP of its day, one hour at FTP scoring 100.
Garmin's own normalised power is used unless it sits below the average power, which no true normalised power
can; then traen's own figure from the samples stands. A summary-only ride without normalised power is scored on
its average power. A second without a power reading is left out, never read as 0 W; a recorded 0 W (coasting)
counts.

Without power or an FTP, the heart-rate load scores the ride, when heart rate covers enough of it. Without that
too, a flat rate per hour does. A ride carries one load only: unlike a run, no second, internal figure is kept
beside a power load.

## Works when

- AC-1: WHEN a ride has power and an FTP THEN power scores it, on both the summary and the recording.
  verified: tests/traen/transformers/test_load_basis.py::test_bike_power_load_is_basis_power_on_both_paths
- AC-2: WHEN a ride has no FTP THEN heart rate scores it, and without an LTHR the flat rate does.
  verified: tests/traen/transformers/test_load_basis.py::test_bike_without_ftp_falls_to_hr_then_duration
- AC-3: WHEN a ride has power THEN no separate heart-rate load is kept beside it.
  verified: tests/traen/transformers/test_run_load_pace_first.py::test_bike_keeps_its_ladder_and_carries_no_separate_internal_load
