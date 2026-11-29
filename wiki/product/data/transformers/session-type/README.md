---
summary: Names every session's type from the minutes of its work in each intensity band.
intent: active
built: done
depends_on: [primary-adaptation]
---

# Session type

Every recorded session's type is named from its bands by the
[primary adaptation detector](../primary-adaptation/README.md), a steady effort and a structured
session alike, read off the work periods the [bout detector](../bout-detector/README.md) finds. A
warm-up moves no label, and neither does a standing stop that splits one steady effort in two. With
too little work to read a band, duration and load decide recovery or endurance; on a swim its pace
stands in for its load.

A session known only by its summary is named from its average heart rate's zone, at one low
confidence. Every label says which reading gave it: the bands, the gate for too little work, or the
average.

## Open questions

- How well do the bands name rides and swims? Only runs were measured against the analysts' labels, so
  the ride and swim types changed unmeasured when the band reader took over every label.

## Works when

- AC-1: WHEN a run holds one steady effort after a warm-up THEN its type is the bands' reading of that
  effort.
  verified: tests/traen/transformers/test_garmin_transformer.py::test_a_detected_warmup_is_stripped_from_the_work_portion_and_the_label_reads_the_one_bout
- AC-2: WHEN a steady run is split by one standing stop THEN its type does not move.
  verified: tests/traen/transformers/test_garmin_transformer.py::test_one_standing_stop_does_not_move_a_steady_runs_label
- AC-3: WHEN eight 45-second reps run above threshold THEN the session reads VO2max, and four 8-minute
  reps just above threshold with 60-second jogs read threshold.
  verified: tests/traen/transformers/test_garmin_transformer.py::test_short_reps_above_threshold_read_vo2max_by_band, tests/traen/transformers/test_garmin_transformer.py::test_cruise_intervals_with_short_jogs_read_threshold_by_band
- AC-4: WHEN the 50 human-labelled runs are read THEN at least 43 get the analysts' type.
  verified: tests/traen/transformers/test_session_intent_labeled_set.py::test_band_reader_agreement
- AC-5: WHEN a run has only its summary THEN its type is its average heart rate's zone, marked as the
  average's.
  verified: tests/traen/transformers/test_summary_label.py::test_a_summary_run_reads_its_average_in_the_one_table
- AC-6: WHEN a session is labelled THEN the label names the reading that gave it.
  verified: tests/traen/transformers/test_domain_classifier.py::TestLabelSource::test_band_verdicts_say_so, tests/traen/transformers/test_domain_classifier.py::TestLabelSource::test_volume_gate_verdicts_say_so, tests/traen/transformers/test_session_intent_labeled_set.py::test_every_label_is_the_band_readers
