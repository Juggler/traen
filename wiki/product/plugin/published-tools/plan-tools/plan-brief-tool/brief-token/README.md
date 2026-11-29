---
summary: "The brief's token: the two plan writes need a current one, and new plan items or athlete input end it."
intent: active
built: done
---

# Brief token

put_sessions and put_plan_items refuse without the token the latest brief returned, so every plan write
starts from a current read. It is good for 24 hours, until the next plan-item write, and until the
athlete's next input in the app: a check-in answer that changed, a session comment, a session report that
changed, an activity ticked, logged or taken back, or a capture that changed a ticked session. What
the athlete's Claude records itself, and a session write, leave it good. A refusal says which of the two
moved, and after the athlete's input names list_interactions and recent_activities before the new brief.

## Works when

- AC-1: WHEN a plan write carries no token THEN it is refused, named and recorded, and nothing is written.
  verified: tests/traen/app/test_plan_tool_gate.py::test_a_write_without_a_brief_is_no_brief_and_writes_nothing
- AC-2: WHEN a token is stale, expired or another athlete's THEN the write is refused and recorded as stale.
  verified: tests/traen/app/test_plan_tool_gate.py::test_an_item_write_makes_an_earlier_token_stale, tests/traen/app/test_plan_tool_gate.py::test_a_token_older_than_a_day_is_stale, tests/traen/app/test_plan_tool_gate.py::test_another_athletes_token_reads_as_a_forged_one_and_writes_nothing
- AC-3: WHEN the athlete gives input in the app after the brief THEN both writes are stale, name
  list_interactions and recent_activities, and write nothing.
  verified: tests/traen/app/test_brief_input_mark.py::test_the_athletes_input_in_the_app_makes_both_writes_stale_and_names_list_interactions
- AC-4: WHEN Claude records an answer, report or activity, or writes sessions THEN the token stays good.
  verified: tests/traen/app/test_brief_input_mark.py::test_what_claude_records_itself_leaves_the_token_good, tests/traen/app/test_plan_tool_gate.py::test_a_session_write_leaves_the_token_good_for_both_writes
- AC-5: WHEN the same answer or an unchanged report is sent again THEN it is no new input.
  verified: tests/traen/app/test_brief_input_mark.py::test_the_same_answer_again_or_an_unchanged_report_is_no_new_input
- AC-6: WHEN a token carries no input mark THEN it is stale.
  verified: tests/traen/app/test_brief_token.py::test_a_token_without_the_input_mark_is_stale
