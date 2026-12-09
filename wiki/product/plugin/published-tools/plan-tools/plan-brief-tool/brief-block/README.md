---
summary: "The brief's weeks back and ahead: the weeks around this one, a row each, planned beside done."
intent: active
built: done
depends_on: [plan-audit]
---

# Weeks back and ahead

After the dose, the brief prints a row per week: four back, this week, and the weeks to the current
phase's end, at most eight ahead (four with no phase). A row holds the week item's role and hours, hours
and load planned and done, each sport's minutes with rehab apart from strength, the longest run and
ride, the farthest run, and up to two goals dated that week, A first. Past weeks read done, later ones
planned, this week both. Planned counts sessions and commitments as the plan check does, its load on
today's thresholds; a week with nothing stored, or a session that no longer reads, shows `-` there.
A commitment, planned or recorded, is never a longest. Rehab is
[the dose's rule](../../../../../plan/plan-writes/write-dose/dose-days/README.md). WORKLOG D223, D225.

## Works when

- AC-1: WHEN the brief is built THEN the rows hold four weeks back, this week and the weeks to the
  phase's end, at most eight ahead and four with no phase.
  verified: tests/traen/plan_items/test_brief_block.py::test_the_weeks_run_from_four_back_to_the_phase_end_at_most_eight_ahead_four_without_a_phase
- AC-2: WHEN a row is printed THEN a past week reads done, a week ahead planned, this week done/planned,
  and a goal's week names it, at most two goals and the rest counted.
  verified: tests/traen/plan_items/test_brief_block.py::test_a_row_reads_done_before_this_week_planned_after_it_and_both_in_it, tests/traen/plan_items/test_brief_block.py::test_the_block_reads_the_store_and_the_activities, tests/traen/plan_items/test_brief_block.py::test_a_goal_cell_names_two_goals_a_first_and_counts_the_rest
- AC-3: WHEN a week holds commitments THEN its planned hours and load are the plan check's, and neither
  a commitment nor a recording shaped like one is ever the longest ride.
  verified: tests/traen/plan_items/test_brief_block.py::test_the_planned_side_is_the_dated_audits_commitments_included, tests/traen/plan_items/test_brief_block.py::test_a_commitment_shaped_recording_counts_its_minutes_but_is_never_a_longest
- AC-4: WHEN a week holds rehab THEN it counts in the rehab column, not strength, planned by its type
  and done when its recording completed it, and the week's hours keep it.
  verified: tests/traen/plan_items/test_brief_block.py::test_rehab_has_its_own_column_planned_by_type_and_done_when_its_recording_completed_one
- AC-5: WHEN a week has nothing stored, or a stored session there no longer reads THEN its planned side
  reads `-`, the unreadable one is counted below the table, and the other weeks stand.
  verified: tests/traen/plan_items/test_brief_block.py::test_nothing_stored_or_a_week_unread_reads_dash_on_the_planned_side, tests/traen/plan_items/test_brief.py::test_a_stored_session_whose_day_reads_as_no_date_leaves_the_drift_read_standing
- AC-6: WHEN the legend is printed THEN it names this week, today, and that a planned load is estimated
  on today's thresholds while a done load is as stored.
  verified: tests/traen/plan_items/test_brief_block.py::test_the_legend_names_this_week_today_and_how_each_load_is_had
