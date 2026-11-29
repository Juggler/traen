---
summary: A recording marked broken leaves the records and evidence; its time, distance and load still count.
intent: active
built: done
---

# Glitch flags

A recording can be wrong in a way no rule catches, such as a GPS jump that sets a record. On the
athlete's word, the operator flags it as a glitch, with a reason. Its efforts then leave every reading
of efforts: personal bests and best efforts, threshold evidence, benchmarks and efficiency trends.

Its time, distance and load still count, scored like every activity on thresholds from the activities
before its day, so the flag leaves its own load alone. A threshold the athlete declared from it stays as
declared, with a warning. The days after it keep the load they were scored with until the transforms
are run again.

The flag outlives a re-transform and a re-sync, and is never deleted: taking it back stamps it, and the
efforts count again.

## Open questions

- The operator sets a flag, not the athlete. Should the athlete flag a recording in the app or through
  their Claude?
- The in-depth session reads do not mark a flagged recording yet. Should they?

## Works when

- AC-1: WHEN a recording is flagged THEN its efforts leave the records, and its time, distance and load
  still count.
  verified: tests/traen/test_activity_flag.py::test_a_flag_takes_the_glitch_out_of_the_records_and_keeps_its_training
- AC-2: WHEN a flagged recording is transformed or synced again THEN it stays flagged.
  verified: tests/traen/test_activity_flag.py::test_the_flag_survives_a_retransform_and_a_resync
- AC-3: WHEN a flag is taken back THEN the efforts count again and the flag stays as history.
  verified: tests/traen/test_activity_flag.py::test_unflagging_brings_the_efforts_back_and_keeps_the_flag_as_history
