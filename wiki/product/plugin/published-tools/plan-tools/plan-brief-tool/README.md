---
summary: "The opening read: the dose and the weeks back and ahead, then the plan above the sessions, and the write token."
intent: active
built: done
---

# plan_brief

The plan above the sessions, as plain text. It opens with the athlete's input in the app since
the previous brief, counted by kind. Then the training dose of this week, next week and the last 28 days,
as a write answers it, and [the weeks back and ahead](brief-block/README.md). Then what is due and
waits, with [the check-ins](brief-check-ins/README.md), goals and the phase with their measures
then and now, rules in force (another phase's by id) and open episodes in full, this week and next
(intent and fact windows), drift, last changes and an index. The dose, the weeks, what is due, the
rules and the episodes are never cut, the check-ins aside. Cut, the index keeps each rule in force,
open gate and current fact window by id; a brief that left parts out says so at its top. Its token
gates the plan writes (brief-token). WORKLOG D200, D225.

## Works when

- AC-1: WHEN the tools are listed THEN plan_brief is first.
  verified: tests/traen/app/test_plan_tool_gate.py::test_the_brief_is_the_first_published_tool_and_the_three_are_published
- AC-2: WHEN a brief is built at any budget THEN the dose and the weeks back and ahead come second and third, whole, goals
  and phase come before the rules, and the week part prints no role, hours or minutes.
  verified: tests/traen/plan_items/test_brief_dose.py::test_the_dose_and_block_parts_come_second_and_third_and_are_never_cut, tests/traen/plan_items/test_brief.py::test_the_parts_come_in_order_and_a_rule_of_a_phase_not_current_goes_to_the_index, tests/traen/plan_items/test_brief_dose.py::test_this_week_and_next_keeps_intent_and_windows_and_prints_no_role_hours_or_minutes
- AC-3: WHEN the dose or the weeks back and ahead cannot be read THEN the brief stands with one line in its place.
  verified: tests/traen/plan_items/test_brief_dose.py::test_a_part_read_that_raises_leaves_the_brief_with_one_line_logged_by_type, tests/traen/plan_items/test_brief_dose.py::test_a_fallback_after_both_reads_raised_says_the_week_items_roles_went_too
- AC-4: WHEN the athlete gave input in the app since the previous brief THEN its top counts it by kind,
  and leaves out what Claude recorded.
  verified: tests/traen/app/test_brief_input_mark.py::test_part_one_counts_the_athletes_input_since_the_previous_brief_and_not_claudes, tests/traen/plan_items/test_brief.py::test_part_one_counts_input_that_landed_while_the_previous_brief_was_read
- AC-5: WHEN the brief is cut THEN each rule in force, open gate and current fact window keeps its id.
  verified: tests/traen/plan_items/test_brief_cuts.py::test_every_cut_and_the_fallback_still_name_each_rule_gate_and_window
- AC-6: WHEN parts are left out THEN the brief says so at its top.
  verified: tests/traen/plan_items/test_brief_cuts.py::test_the_fallback_says_in_part_1_what_it_left_out
