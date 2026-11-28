---
summary: "The opening read: the plan above the sessions as text, and the token the two plan writes need."
intent: active
built: done
---

# plan_brief

Returns the plan above the sessions as plain text: what is due and waits, rules in force in full (another
phase's by id), open episodes in full, goals and the current phase with their measures then and now, this
week and next, drift, the last changes and an index of the rest. The first parts are never cut to fit. Cut,
the index keeps a line for each rule in force, open gate and fact window over these two weeks, and counts
the rest; a brief that left parts out says so at its top. It states facts and gives no instructions.

With it comes a token, good for 24 hours and until the next plan-item write. put_sessions and
put_plan_items refuse without it, so every plan write starts from a current read.

## Works when

- AC-1: WHEN the tools are listed THEN plan_brief is first.
  verified: tests/traen/app/test_plan_tool_gate.py::test_the_brief_is_the_first_published_tool_and_the_three_are_published
- AC-2: WHEN a plan write carries no token THEN it is refused, named and recorded, and nothing is written.
  verified: tests/traen/app/test_plan_tool_gate.py::test_a_write_without_a_brief_is_no_brief_and_writes_nothing
- AC-3: WHEN a token is stale, expired or another athlete's THEN the write is refused and recorded as stale.
  verified: tests/traen/app/test_plan_tool_gate.py::test_an_item_write_makes_an_earlier_token_stale, tests/traen/app/test_plan_tool_gate.py::test_a_token_older_than_a_day_is_stale, tests/traen/app/test_plan_tool_gate.py::test_another_athletes_token_reads_as_a_forged_one_and_writes_nothing
- AC-4: WHEN the plan holds an import of real size THEN the never-cut part fits its mark.
  verified: tests/traen/app/test_plan_import_rehearsal.py::test_the_import_works_at_real_size
- AC-5: WHEN the brief is cut THEN each rule in force, open gate and current fact window keeps its id.
  verified: tests/traen/plan_items/test_brief_cuts.py::test_every_cut_and_the_fallback_still_name_each_rule_gate_and_window
- AC-6: WHEN parts are left out THEN the brief says so at its top.
  verified: tests/traen/plan_items/test_brief_cuts.py::test_the_fallback_says_in_part_1_what_it_left_out
