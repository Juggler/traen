---
summary: "The brief's block: the weeks around this one, a row each, planned beside done."
intent: active
built: done
depends_on: [plan-audit]
---

# Brief block

After the dose, the brief prints one row per week: the four before this one, this week, and the weeks to
the end of the current phase, at most eight ahead, four with no phase, the next week always. Each row
holds the week item's role and hours, the hours and load planned and done, the run, bike, swim and
strength minutes, the longest run and ride, the farthest run recorded, and the goals dated that week. A
week before this one reads done, a week after it planned, and this week done beside planned. Planned
counts the stored sessions and the commitments as the plan check counts a week. WORKLOG D225.

## Works when

- AC-1: WHEN the brief is built THEN the block holds four weeks back, this week and the weeks to the
  phase's end, at most eight ahead and four with no phase.
  verified: tests/traen/plan_items/test_brief_block.py::test_the_weeks_run_from_four_back_to_the_phase_end_at_most_eight_ahead_four_without_a_phase
- AC-2: WHEN a row is printed THEN a past week reads done, a week ahead planned, this week done/planned,
  and a goal's week names it.
  verified: tests/traen/plan_items/test_brief_block.py::test_a_row_reads_done_before_this_week_planned_after_it_and_both_in_it, tests/traen/plan_items/test_brief_block.py::test_the_block_reads_the_store_and_the_activities
- AC-3: WHEN a week holds commitments THEN its planned hours and load are the plan check's, and a
  commitment is never the longest ride.
  verified: tests/traen/plan_items/test_brief_block.py::test_the_planned_side_is_the_dated_audits_commitments_included
