---
summary: Garmin's summary of each activity; its own scores are shown beside traen's, never mixed in.
intent: active
built: done
---

# Activity fields

The summary gives an activity's type, start, duration, moving time, distance, heart rate, power, cadence,
speed, elevation and, for a run, running dynamics. Garmin's type decides the sport. A known running,
cycling, swimming or strength type takes its sport; an unknown child type takes its parent's sport and is
flagged; the rest are "other", among them walks, and e-bikes and hand cycling, whose numbers are not the
athlete's legs against their thresholds.

Beside these come Garmin's own judgements: its training load, aerobic and anaerobic training effect,
VO2max estimate, and time in its own heart-rate and power zones. They are kept apart and shown beside
traen's numbers, never used for them. A second fetch adds the watch's own effort rating and feel, and a
third the weather.

## Works when

- AC-1: WHEN Garmin's summary carries its own heart-rate zone times THEN they are kept apart, and the
  activity's zones and label are read on the athlete's thresholds alone.
  verified: tests/traen/transformers/test_garmin_summary_fields.py::test_a_summary_only_run_zones_on_traens_lthr_not_garmins_table
- AC-2: WHEN Garmin sends a cadence of 0 THEN it is kept as no reading.
  verified: tests/traen/transformers/test_garmin_summary_fields.py::test_a_cadence_of_zero_is_no_reading
