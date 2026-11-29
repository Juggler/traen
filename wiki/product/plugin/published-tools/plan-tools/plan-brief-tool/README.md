---
summary: "The opening read: the training dose, then the plan above the sessions as text, and the write token."
intent: active
built: done
---

# plan_brief

Returns the plan above the sessions as plain text. It opens with what is new: the athlete's own input in
the app since the previous brief, counted by kind. Then the training dose of this week, next week and the
last 28 days, as a session write answers it. Then what is due and waits, rules in force in full (another
phase's by id), open episodes in full, goals and the current phase with their measures then and now, this
week and next (role, hours, intent), drift, the last changes and an index of the rest. The first four parts
are never cut. Cut, the index keeps a line for each rule in force, open gate and fact window over these two
weeks, and counts the rest; a brief that left parts out says so at its top. It states facts, no
instructions. Its token gates the plan writes (brief-token).

## Works when

- AC-1: WHEN the tools are listed THEN plan_brief is first.
  verified: tests/traen/app/test_plan_tool_gate.py::test_the_brief_is_the_first_published_tool_and_the_three_are_published
- AC-2: WHEN a brief is built at any budget THEN the training dose is its second part, whole, as the
  session write prints it, and the week part prints no minutes.
  verified: tests/traen/plan_items/test_brief_dose.py::test_the_dose_part_comes_second_and_is_never_cut, tests/traen/plan_items/test_brief_dose.py::test_this_week_and_next_keeps_role_hours_and_intent_and_prints_no_minutes
- AC-3: WHEN the dose cannot be read THEN the brief stands with one line in its place.
  verified: tests/traen/plan_items/test_brief_dose.py::test_a_dose_read_that_raises_leaves_the_brief_with_one_line_logged_by_type, tests/traen/plan_items/test_brief_dose.py::test_a_fallback_after_a_dose_read_that_raised_says_the_week_items_roles_went_too
- AC-4: WHEN the athlete gave input in the app since the previous brief THEN its top counts it by kind,
  and leaves out what Claude recorded.
  verified: tests/traen/app/test_brief_input_mark.py::test_part_one_counts_the_athletes_input_since_the_previous_brief_and_not_claudes, tests/traen/plan_items/test_brief.py::test_part_one_counts_input_that_landed_while_the_previous_brief_was_read
- AC-5: WHEN the brief is cut THEN each rule in force, open gate and current fact window keeps its id.
  verified: tests/traen/plan_items/test_brief_cuts.py::test_every_cut_and_the_fallback_still_name_each_rule_gate_and_window
- AC-6: WHEN parts are left out THEN the brief says so at its top.
  verified: tests/traen/plan_items/test_brief_cuts.py::test_the_fallback_says_in_part_1_what_it_left_out
