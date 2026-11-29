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
the athlete's Claude records itself, and a session write, leave it good. After a plan-item write the
refusal names the brief to read again. After the athlete's input alone it lists that input, oldest
first, and hands out a fresh token, so one retry replaces a re-read; list_interactions and
recent_activities read more.

## Works when

- AC-1: WHEN a plan write carries no token THEN it is refused, named and recorded, and nothing is written.
  verified: tests/traen/app/test_plan_tool_gate.py::test_a_write_without_a_brief_is_no_brief_and_writes_nothing
- AC-2: WHEN a token is stale, expired or another athlete's THEN the write is refused and recorded as stale,
  with no new token.
  verified: tests/traen/app/test_brief_input_mark.py::test_an_item_write_between_brief_and_write_hands_out_no_token, tests/traen/app/test_plan_tool_gate.py::test_an_item_write_makes_an_earlier_token_stale, tests/traen/app/test_plan_tool_gate.py::test_a_token_older_than_a_day_is_stale, tests/traen/app/test_plan_tool_gate.py::test_another_athletes_token_reads_as_a_forged_one_and_writes_nothing
- AC-3: WHEN the athlete gives input in the app after the brief THEN both writes are stale, list it, at
  most ten lines, write nothing and hand out a token the retry writes with.
  verified: tests/traen/app/test_brief_input_mark.py::test_the_athletes_input_makes_both_writes_stale_and_hands_out_a_token_for_one_retry, tests/traen/app/test_brief_input_mark.py::test_an_answer_is_listed_with_its_question_and_value_and_the_retry_writes, tests/traen/app/test_brief_input_mark.py::test_more_than_ten_inputs_list_the_ten_oldest_and_count_the_rest
- AC-4: WHEN Claude records an answer, report or activity, or writes sessions THEN the token stays good.
  verified: tests/traen/app/test_brief_input_mark.py::test_what_claude_records_itself_leaves_the_token_good, tests/traen/app/test_plan_tool_gate.py::test_a_session_write_leaves_the_token_good_for_both_writes
- AC-5: WHEN the same answer or an unchanged report is sent again THEN it is no new input.
  verified: tests/traen/app/test_brief_input_mark.py::test_the_same_answer_again_or_an_unchanged_report_is_no_new_input
- AC-6: WHEN a token carries no input mark THEN it is stale.
  verified: tests/traen/app/test_brief_token.py::test_a_token_without_the_input_mark_is_stale
