---
summary: "Sent when a check-in asked for today is created or moved; a tap opens Today."
intent: active
built: done
depends_on: [check-in-answers, check-ins]
---

# Check-in push

When the athlete's Claude creates a check-in that is asked today, the phone gets "New check-in" with the
question as its text, and a tap opens Today, [where it is answered](../../today/check-in-answers/README.md). Asking for the same check-in again
sends nothing new. A check-in that starts on a later day is not pushed, since it is not on Today yet, and
no push follows when its first day comes.

When Claude moves a check-in's window and it is still asked today, the phone gets "Check-in changed" the
same way, folded into the earlier notification. A move that changes nothing, a move to a later start, and
an end send nothing.

## Open questions

- Should a check-in that starts on a later day push on its first day?

## Works when

- AC-1: WHEN Claude creates a check-in asked today THEN each enabled device gets one push titled New
  check-in that opens Today, and asking again sends nothing.
  verified: tests/traen/app/test_push_producers.py::test_a_new_check_in_pushes_once_to_every_device_and_a_repeat_does_not
- AC-2: WHEN a check-in starts on a later day THEN it is not pushed.
  verified: tests/traen/app/test_push_producers.py::test_a_check_in_that_starts_on_a_later_day_is_not_pushed
- AC-3: WHEN Claude moves a check-in onto today THEN each enabled device gets one push titled
  Check-in changed; moving the end of one already on today, a repeat, a later start or an end sends nothing.
  verified: tests/traen/app/test_push_producers.py::test_a_check_in_moved_onto_today_pushes_and_an_end_move_repeat_or_later_start_does_not
