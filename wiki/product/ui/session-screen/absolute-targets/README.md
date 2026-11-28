---
summary: "Watts, pace or heart rate from the athlete's thresholds; relative, and labelled, when none."
intent: active
built: done
depends_on: [thresholds, threshold-estimation, zones]
---

# Absolute targets

A target the athlete can hit is a number in their own units: watts on the bike, pace per kilometre on the
run, pace per 100 m in the pool, heart rate where the plan sets one. Wherever the estimate trusts the
athlete's threshold for targets, the session shows the target absolute, with the relative target beside
it ("245 W", "95% FTP"). Otherwise (none, or one held but untrusted) it shows the relative target,
labelled "no threshold yet", never a guessed number.

The conversion is done on the server from the threshold that [Data](../../../data/README.md) selects,
the same one the tools read, so the screen and the athlete's Claude never see two different numbers.

Lists: [FEAT-004](../../../../design-direction/evaluation/feature-inventory.md).

## Open questions

- Boundary: the targets rest on Data's thresholds, and this page only shows them. Right?

## Works when

- AC-1: WHEN the estimate trusts the threshold a target is written against THEN the session shows it in
  absolute units with the relative target beside it.
- AC-2: WHEN the threshold is missing, or held but untrusted THEN the target stays relative and no
  absolute number is given.
  verified: tests/traen/pages/dashboard/test_step_targets.py::test_no_thresholds_at_all_leaves_every_target_relative, tests/traen/pages/dashboard/test_step_targets.py::test_watts_follow_the_pipelines_verdict_not_a_stored_row
