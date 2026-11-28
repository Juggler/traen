---
summary: Best efforts and personal bests over time, plausibility-checked, broken recordings left out.
intent: active
built: done
depends_on: [glitch-flags, peak-efforts, activity-curve]
---

# Records

A record is the athlete's best observed effort at a standard duration or distance: on the bike, the best power
over 5 s, 30 s, 1, 3, 5, 12, 20 and 60 minutes; on foot, the best time over 400 m, 800 m, 1 km, a mile, 3, 5 and
10 km. Each names its date and its activity. They are read for a chosen window and for all time, so a recent
best stands beside the lifetime one. Swim records are not read yet.

An effort is left out when its recording is flagged as a glitch or carries a sensor artefact (a power spike, a
GPS jump), when a run's top speed passes 36 km/h, or when it beats the world record. The read counts what it left
out, in words of its own for a flagged recording. The values are observed, never modelled.

## Open questions

- A suspected bad point in the records waits on the athlete's word: flag it if they say so?

## Works when

- AC-1: WHEN a run's speed reads a GPS spike THEN its efforts leave the curve, and the read says one run was left
  out.
  verified: tests/traen/analytics/test_duration_curve_work.py::test_a_gps_speed_spike_leaves_the_run_out_of_the_curve
- AC-2: WHEN a ride carries a power spike THEN its efforts leave the curve.
  verified: tests/traen/analytics/test_duration_curve_work.py::test_a_power_spike_flag_leaves_the_ride_out_of_the_curve
- AC-3: WHEN a recording is flagged as a glitch THEN it is left out and counted apart from sensor artefacts.
  verified: tests/traen/analytics/test_duration_curve_work.py::test_a_recording_the_athlete_flagged_is_left_out_in_words_of_its_own
