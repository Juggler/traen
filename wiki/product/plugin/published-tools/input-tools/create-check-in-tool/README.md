---
summary: "Schedules a question on the athlete's app, daily or on session days, from one day to another."
intent: active
built: done
depends_on: [check-ins]
---

# create_check_in

Claude schedules a question the athlete's app asks every day of a window, or only on the days the plan holds
a session such as a long run, from a first day (today by default) to a last: a 0 to 10 score, yes or no, or free text, with a line saying why it is asked. A
one-off question is a one-day window. It returns the check-in with its id; the answers show in
list_interactions.

Two conversations share no memory, so the same question of the same kind already scheduled is returned
instead of a second one, keeping its own window and days. A window that has passed or ends before it starts is
refused.

## Works when

- AC-1: WHEN the same question of the same kind is already scheduled THEN that check-in is returned, not
  a second.
  verified: tests/traen/app/test_checkin_tools.py::test_the_same_question_again_returns_the_one_already_scheduled
- AC-2: WHEN the window has passed or ends before it starts THEN it is refused and nothing is written.
  verified: tests/traen/app/test_checkin_tools.py::test_create_check_in_refuses_a_window_it_cannot_ask_and_writes_nothing
