---
summary: "Moves a check-in's window or ends it; its answers are kept."
intent: active
built: done
depends_on: [check-ins]
---

# update_check_in

Claude moves a check-in's first or last day, or ends it: its last day becomes yesterday, and an earlier
end stays. The answers are kept either way. A repeated end changes nothing.

A check-in that ended before yesterday is not re-opened, because the days between were never asked and
would read as missed; Claude schedules it again with create_check_in. The tool returns the check-in with
its window and status.

## Works when

- AC-1: WHEN a check-in's window is moved THEN the answers already given are kept.
  verified: tests/traen/app/test_checkin_tools.py::test_update_check_in_moves_the_window_and_keeps_the_answers
- AC-2: WHEN a check-in that ended before yesterday would be extended THEN it is refused, pointing to a
  new check-in.
  verified: tests/traen/app/test_checkin_tools.py::test_an_ended_check_in_is_not_re_opened_over_the_days_it_stopped_asking
