---
summary: Each set's reps or time, load and effort as reported; a skipped set counts as not done.
intent: active
built: done
---

# Strength set log

A done strength session is logged set by set: the plan's exercise and set it was, reps or seconds, the
load and what it means (external weight, weight added to bodyweight, bodyweight or assistance), how reps
were counted per side, and optionally the set's effort as RPE or reps in reserve, in half points.

A set is done with its exact numbers, done as prescribed without inventing them, or skipped. A skipped
set carries no numbers and counts as not done. Each set is matched to the plan by the exercise's stable
identity, so a renamed or reordered exercise still matches, and reads on target, under, over, adjusted,
skipped, pending or extra. A log is saved whole, one entry per set. Volume sums within one exercise. A set's effort is context for progression and never raises a health warning.

## Works when

- AC-1: WHEN a set is logged done without its reps, skipped with numbers, or twice THEN the log is
  refused.
  verified: tests/traen/analytics/test_strength_execution.py::test_set_boundary_rejects_ambiguous_or_incompatible_actuals
- AC-2: WHEN a planned set is skipped and an unplanned one added THEN neither counts as a planned set
  done.
  verified: tests/traen/analytics/test_strength_execution.py::test_skips_and_extras_do_not_inflate_planned_completion_count
- AC-3: WHEN an exercise is renamed or moved in the log THEN its stable identity still matches the plan.
  verified: tests/traen/analytics/test_strength_execution.py::test_stable_identity_survives_rename_and_reorder
- AC-4: WHEN a logged exercise's identity differs from the plan's THEN it is an extra and its volume is
  never summed with the planned one.
  verified: tests/traen/analytics/test_strength_execution.py::test_identity_mismatch_is_separate_extra_and_never_cross_sums_volume
