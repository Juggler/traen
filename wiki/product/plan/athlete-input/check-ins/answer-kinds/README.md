---
summary: A 0-10 score, yes or no, or free text; a day answered again replaces its answer.
intent: active
built: done
---

# Answer kinds

A check-in takes one kind of answer: a whole number from 0 to 10, yes or no, or the athlete's own words. One
answer is kept per check-in and day. The day must lie in the window and not after today, on the athlete's
calendar. The same value again changes nothing. A different value replaces the old one, and the reply names
what it replaced. The old one is kept, with where and when it was given, as it was; nothing reads it yet.
Each answer keeps where it came from: Today on the app, or a conversation with the athlete's Claude.

## Works when

- AC-1: WHEN a 0-10 answer is not a whole number from 0 to 10, or a yes-or-no answer is neither THEN it is
  refused and nothing is kept.
  verified: tests/traen/app/test_checkin_tools.py::test_a_value_that_does_not_fit_the_kind_is_refused
- AC-2: WHEN the day lies outside the window or after today THEN the answer is refused.
  verified: tests/traen/app/test_checkin_tools.py::test_the_day_must_be_in_the_window_and_not_ahead
- AC-3: WHEN a day is answered again with another value THEN the answer is replaced and the reply names the
  old one; the same value changes nothing.
  verified: tests/traen/app/test_checkin_tools.py::test_a_repeat_changes_nothing_and_a_revision_names_what_it_replaced
- AC-4: WHEN a day's answer is replaced, on Today or in a conversation THEN the old value, where it came from
  and when it was given are kept; the same value again keeps nothing.
  verified: tests/traen/app/test_checkin_tools.py::test_a_same_day_change_overwrites_the_answer_in_place, tests/traen/app/test_checkin_tools.py::test_the_same_answer_again_keeps_no_history, tests/traen/app/test_checkin_tools.py::test_an_answer_changed_through_the_mcp_tool_keeps_the_earlier_one, tests/traen/app/test_rest_interactions.py::test_a_card_answer_changed_on_the_dashboard_keeps_the_earlier_one
