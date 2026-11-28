---
summary: The heart rate, power, pace or RPE a planned bout should read, shown beside its target.
intent: active
built: done
depends_on: [intensity-targets, prediction-record]
---

# Expected response

A work bout names one measure. The expected response says what the others should read: a prediction for the
population, with wide individual error, shown as a secondary line beside the target and never part of the
prescription. An expected heart rate is a range for a steady power- or pace-authored bout of at least 6 min at or
below threshold, with a usable LTHR, never for a swim. It shows only for a sport and zone whose past bouts
fell within their range often enough; today that is the ride's zone 3 alone. An expected power or pace,
marked approximate, sits beside a heart-rate or RPE bout. An expected RPE sits beside a target bout with no
RPE of its own. The line reads the prediction kept with the session. After the session a matched steady
bout's heart rate is read against its range.

## Open questions

- Is this function here (written with the session) or in Data (scored against the activity)?
- Expected heart rate is on for one sport and zone, and runs get none. Is the build mark done or partial?

## Works when

- AC-1: WHEN a sport and zone is switched on THEN at least 70 % of at least 10 past bouts, from at least 5
  sessions, fell within their expected range.
- AC-2: WHEN heart rate is read against its range THEN it is the bout's mean from minute 3, and from minute 10
  the upper bound widens by 2 % per 30 min.
- AC-3: WHEN the air temperature is 30 °C or more THEN the reading is marked as affected by conditions and not
  scored.
- AC-4: WHEN a threshold changes after the session was written THEN its expected line stays as recorded.
  verified: tests/traen/test_prediction_record.py::test_the_session_views_expected_line_is_the_record_and_survives_an_anchor_change
