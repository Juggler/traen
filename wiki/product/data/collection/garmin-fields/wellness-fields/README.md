---
summary: HRV, sleep, resting heart rate, stress, Body Battery, weight and endurance score, one row per metric a day.
intent: active
built: done
---

# Wellness fields

Each day's wellness is read as eleven metrics: overnight HRV and its 7-day average, resting heart rate,
sleep duration, efficiency and score, stress, Body Battery's high and low, weight, and Garmin's endurance
score.

Every metric gets a row every day, holding a reading or why there is none: the watch was not worn, it was
worn but gave no signal, Garmin did not answer, the source does not carry the metric, or the reason is
unknown. A day Garmin marks as not measured is a hole, while a real 0 is a reading. Each row also says
how direct it is: HRV is the watch's sensor estimate, resting heart rate and sleep are Garmin's
derivations, and the sleep, stress and Body Battery scores are Garmin's composites, read as context.

## Works when

- AC-1: WHEN a day is fetched THEN each of the eleven metrics gets exactly one row.
  verified: tests/traen/test_wellness_ingest.py::test_every_metric_has_an_extractor
- AC-2: WHEN Garmin marks a day's stress as not measured THEN it is kept as a hole, and a stress of 0 is
  kept as a reading.
  verified: tests/traen/test_wellness_ingest.py::test_stress_not_measured_sentinel_is_a_hole_not_a_reading
