---
summary: What each written session was predicted to be, kept unchanged and scored once it is done.
intent: active
built: done
---

# Prediction record

A prediction recomputed later is no prediction. So a write that creates a run, ride or swim,
or changes its sport or prescription, keeps with that revision what the session is expected to be: its
computed class, minutes per intensity domain, effective intensity, planned load and its basis, and the
expected heart rate, power, pace and RPE of its bouts. It also keeps what reproduces them: the thresholds and
their sources, the zone sets, the resting heart rate, the tables applied and the build. A record is never
edited or recomputed; a later change adds a new one beside it. A change that leaves sport and prescription
alone carries the record forward. Strength and other sessions are not predicted. Once done, a session is
scored on the record in force at its start.

## Open questions

- Is this function here (written with the session) or in Data (scored against the activity)?

## Works when

- AC-1: WHEN anyone edits or backfills a stored record THEN the database refuses.
  verified: tests/traen/test_prediction_record.py::test_the_database_refuses_to_edit_or_backfill_a_record
- AC-2: WHEN only a threshold changes THEN no record is issued and the one in force stands.
  verified: tests/traen/test_prediction_record.py::test_an_anchor_change_alone_issues_no_prediction
- AC-3: WHEN the threshold read fails THEN the write lands and the record reads not predicted.
  verified: tests/traen/test_prediction_record.py::test_a_failed_anchor_read_records_not_predicted_and_the_write_lands
- AC-4: WHEN a session was written only after its activity started THEN it reads not predicted.
  verified: tests/traen/test_prediction_record.py::test_a_session_written_after_the_activity_started_reads_not_predicted
- AC-5: WHEN a write is refused THEN it keeps no record.
  verified: tests/traen/test_prediction_record.py::test_a_refused_write_records_nothing
- AC-6: WHEN a threshold changed between the prediction and the session THEN the score says so and is left
  alone.
  verified: tests/traen/test_prediction_record.py::test_a_later_anchor_or_table_change_moves_no_record_and_no_score
