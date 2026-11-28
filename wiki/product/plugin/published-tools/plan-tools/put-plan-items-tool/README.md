---
summary: "Writes plan items all or nothing; a refusal names its code and the repair."
intent: active
built: done
depends_on: [plan-brief-tool]
---

# put_plan_items

Each item is a kind's text and its revision token, or a new item without an id. At most 50 land together
or none do. There is no delete: an item is closed by its status. The write needs the brief's token and,
after a change, returns a fresh one; also its write id, what each item became, the items and sessions that hang on a parent
whose dates moved, and warnings.

History is recorded closed and unstamped. A change tells the athlete's phone "Plan updated", never the
text or the reason.

## Works when

- AC-1: WHEN one item is wrong THEN nothing is written and the refusal names its code and repair.
  verified: tests/traen/app/test_plan_tool_gate.py::test_another_refusal_is_recorded_as_a_plain_refusal
- AC-2: WHEN history is created closed THEN it gets no stamp.
  verified: tests/traen/plan_items/test_history_and_silence.py::test_a_historical_item_is_created_without_a_stamp
- AC-3: WHEN a write changed something THEN the push says only "Plan updated".
  verified: tests/traen/app/test_plan_tool_push.py::test_no_item_text_reason_or_caller_value_reaches_a_push_a_log_or_the_record
- AC-4: WHEN a write changed nothing THEN it returns no token.
  verified: tests/traen/app/test_plan_tool_gate.py::test_a_write_that_changed_nothing_hands_out_no_token
- AC-5: WHEN an undone past week is corrected THEN that week is set again, unstamped, and frozen.
  verified: tests/traen/plan_items/test_undone_week.py::test_undo_then_correct_then_rewrite
