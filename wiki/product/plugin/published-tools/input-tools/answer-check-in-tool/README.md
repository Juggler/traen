---
summary: "Records the athlete's answer for a day, when they give it in the conversation."
intent: active
built: done
depends_on: [check-ins]
---

# answer_check_in

When the athlete answers a check-in in the conversation ("knee's a 3 today"), Claude records it for that
day, today by default. Without it, a day they answered aloud reads as missed.

The day must be inside the check-in's window and not in the future. The value must fit the kind: a whole
number for a 0 to 10 check-in, yes or no, or the athlete's words. Answering a day again replaces its
answer and names what it replaced; the same answer again changes nothing.

## Works when

- AC-1: WHEN the day is outside the window or still to come THEN the answer is refused.
  verified: tests/traen/app/test_checkin_tools.py::test_the_day_must_be_in_the_window_and_not_ahead
- AC-2: WHEN a day is answered again with another value THEN the new answer replaces it and names the one
  it replaced.
  verified: tests/traen/app/test_checkin_tools.py::test_a_repeat_changes_nothing_and_a_revision_names_what_it_replaced
