---
summary: Asked from a first to a last day; moved or ended, with its answers kept.
intent: active
built: done
---

# Check-in window

A check-in is asked from its first day, by default today, to its last: every day, or on its session days
([session check-ins](../session-check-ins/README.md)). Its status follows the
athlete's calendar: pending before the window, active inside it, ended after it. An asked day up to
yesterday with no answer is listed as missing; today is not missing yet. The window can be moved, and the
answers stay. Ending a check-in makes its last day yesterday, or keeps an earlier end, and ending it again
changes nothing. A check-in that ended before yesterday is not reopened, because the days since would read as
missing though they were never asked; asking again is a new check-in.

## Works when

- AC-1: WHEN the last day has passed, or comes before the first THEN scheduling is refused and nothing is
  written.
  verified: tests/traen/app/test_checkin_tools.py::test_create_check_in_refuses_a_window_it_cannot_ask_and_writes_nothing
- AC-2: WHEN the window is moved THEN its answers are kept.
  verified: tests/traen/app/test_checkin_tools.py::test_update_check_in_moves_the_window_and_keeps_the_answers
- AC-3: WHEN a check-in is ended twice THEN the second end changes nothing.
  verified: tests/traen/app/test_checkin_tools.py::test_ending_a_check_in_stamps_nothing_else_so_a_repeat_changes_nothing
- AC-4: WHEN a check-in that ended before yesterday is given a later end THEN the move is refused.
  verified: tests/traen/app/test_checkin_tools.py::test_an_ended_check_in_is_not_re_opened_over_the_days_it_stopped_asking
- AC-5: WHEN a day of the window up to yesterday has no answer THEN it is listed as missing.
  verified: tests/traen/app/test_checkin_tools.py::test_check_ins_carry_their_window_status_and_missing_days
