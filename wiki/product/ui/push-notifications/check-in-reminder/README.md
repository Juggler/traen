---
summary: "At 8 pm, one push when a check-in on Today is still unanswered; a tap opens Today."
intent: active
built: done
depends_on: [check-ins, check-in-answers, notification-settings]
---

# Check-in reminder

At 8 pm Copenhagen time, all year, the phone gets one push when a check-in Today asks is still
unanswered: "Check-in still unanswered", or "2 check-ins still unanswered", with the questions as its
text; a tap opens Today, [where they are answered](../../today/check-in-answers/README.md). One push an
evening however many are open, since a daily ask wears response rates down (E-S125), and none when all
are answered or none is asked. What counts is what Today shows unanswered: a session check-in counts on
the day its session is on Today, done or not, since a run after the afternoon sync is not in the app by
8 pm. It goes under the Check-ins switch, once a day, and covers a check-in that started on a later
day, which no push announced (WORKLOG D216). An athlete whose own clock is not evening then is skipped.

## Works when

- AC-1: WHEN a check-in on Today is unanswered at 8 pm THEN each enabled device gets one push titled
  Check-in still unanswered, with its question, that opens Today.
  verified: tests/traen/notifications/test_evening.py::test_an_unanswered_check_in_is_pushed_once_and_opens_today
- AC-2: WHEN several are unanswered THEN it is one push naming how many, and an answered one is left out.
  verified: tests/traen/notifications/test_evening.py::test_several_open_check_ins_are_one_push_and_an_answered_one_is_left_out
- AC-3: WHEN every check-in on Today is answered, or none is asked THEN nothing is sent.
  verified: tests/traen/notifications/test_evening.py::test_nothing_is_pushed_when_every_check_in_is_answered_or_none_is_asked_today
- AC-4: WHEN the reminder runs again the same day THEN no second push is sent.
  verified: tests/traen/notifications/test_evening.py::test_a_second_run_the_same_day_is_not_a_second_buzz
- AC-5: WHEN the Check-ins switch is off THEN no reminder is sent.
  verified: tests/traen/notifications/test_evening.py::test_the_check_ins_switch_silences_the_reminder_too
- AC-6: WHEN two athletes are reminded THEN only the one with an open check-in is pushed, on their own
  devices, and one whose clock is not evening is not woken.
  verified: tests/traen/notifications/test_evening.py::test_the_command_reminds_only_the_athlete_with_an_open_check_in, tests/traen/notifications/test_evening.py::test_an_athlete_whose_clock_is_not_evening_is_not_woken
