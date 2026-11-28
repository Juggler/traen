---
summary: Each session's targets; a type its structure contradicts, HR on short reps, stale anchors.
intent: active
built: done
depends_on: [intensity-targets, thresholds]
---

# Prescription check

For each run, ride and swim the audit gives one compact row: minutes per intensity domain, the work sets with
their targets and expected readouts, the class its structure computes to, whether its workout type agrees,
and its effective intensity. Three flags come from these rows. A workout type that a cleanly read structure
contradicts is a warning: revise the type or the structure, or leave the flag standing. A run or ride work
bout targeting heart rate on a rep of about 3 min or less, or above threshold, is information. Sessions whose
targets hang on a stale threshold are a warning per sport and threshold: retest, or declare one, before
precision work leans on it. A session too loosely written to read is marked unchecked, with the reason, and
not flagged.

## Works when

- AC-1: WHEN a run labelled tempo holds reps its structure reads as another class THEN a warning names the
  label and the session.
  verified: tests/traen/app/test_plan_audit_dated.py::test_a_workout_type_its_structure_contradicts_is_flagged
- AC-2: WHEN a ride targets a percent of a stale FTP THEN a warning names the threshold as stale.
  verified: tests/traen/app/test_plan_audit_dated.py::test_a_target_on_a_stale_anchor_is_flagged
- AC-3: WHEN a run or ride work bout targets heart rate on a short rep or above threshold THEN an information
  flag names the step and why.
  verified: tests/traen/test_one_measure_rule.py::test_hr_on_a_short_rep_or_above_threshold_is_flagged_info
- AC-4: WHEN heart rate targets steady work at or below threshold, or a step that is not work, THEN no flag is
  raised.
  verified: tests/traen/test_one_measure_rule.py::test_the_rule_leaves_its_allowed_cases_alone
