---
summary: A run, ride or swim's minutes and every session's effective intensity come from its structure.
intent: active
built: done
---

# Derived values

Two values on a session are derived, never authored. A run, ride or swim's minutes are the sum of its steps:
a timed step counts as written, and a distance step is timed from threshold pace or CSS at the step's
intensity. An open step with no time leaves the sum unresolved, and a typed total then stands. Strength
minutes are typed and checked instead ([strength sessions](../strength-sessions/README.md)). The effective
intensity places the session on the easy, quality and hard ladder: the stricter of what its workout type says
and what its structure reads as. A session labelled easy whose reps are hard counts as hard; the structure
never lowers the label. Both values are recomputed on every write against the thresholds in force. A
difference in derived values alone is no change.

## Works when

- AC-1: WHEN a session authors its effective intensity THEN the write is refused and nothing is written.
  verified: tests/traen/test_effective_intensity.py::test_a_caller_supplied_value_is_refused_and_nothing_is_written
- AC-2: WHEN a session's type is easier than its structure reads THEN its effective intensity is the
  structure's.
  verified: tests/traen/test_effective_intensity.py::test_the_derived_value_is_the_stricter_of_label_and_structure
- AC-3: WHEN only the thresholds changed and a session is resubmitted unchanged THEN no revision is cut and
  the refreshed minutes are stored quietly, unless it is past or done
  ([past and done guard](../../../plan-writes/past-done-guard/README.md)).
  verified: tests/traen/test_prediction_record.py::test_a_derived_only_week_writes_no_revision
- AC-4: WHEN a distance step's threshold is missing THEN its time is unknown and the label's intensity stands.
