---
summary: Retired in plan-store package 5; a restore now meets the session write's own rules.
intent: dropped
built: none
---

# Whole-plan checks

A restore used to check the whole plan as it would stand, the old season plan included, with nineteen checks
beyond the session rules; seven errors refused it and twelve warnings reached no one (E-S20, E-S22). Plan-store
package 5 retired them (WORKLOG D168, D169): a restore and an undo now validate what they restore by the
session write's rules ([restore](../plan-revisions/revision-restore/README.md)), and read no season row, so an
error stored there refuses nothing.

## Works when

- AC-1: WHEN the old season row holds two blocks with one name, or any of the five season errors THEN a
  restore lands.
  verified: tests/traen/app/test_plan_revert_gates.py::test_a_season_row_fault_no_longer_refuses_a_restore
- AC-2: WHEN a restore leaves a week's planned minutes more than 10 % above the week before's THEN it lands
  and no ramp warning is computed.
  verified: tests/traen/app/test_plan_revert_gates.py::test_a_revert_that_breaks_the_ten_percent_ramp_lands_with_no_ramp_warning
