---
summary: Questions the athlete's Claude schedules, daily or on session days; the answers are kept for it.
intent: active
built: done
---

# Check-ins

A check-in is a question on Today, such as "Left knee pain 0-10?", asked daily or on the days of a planned
session ([session check-ins](session-check-ins/README.md)). The athlete's
Claude schedules it with its wording, the kind of answer, the days it is asked and, if it likes, why it is
asked, which shows under the question. The athlete answers on Today or tells their Claude, and both answers
meet the same rules. The answers are kept for the conversation that reads them; nothing else acts on them.
Two conversations do not share memory, so the same question and kind already scheduled is returned as it
stands rather than scheduled twice; case, spacing and closing marks aside, the wording is the same. An ended
check-in does not count. A new check-in asked today sends a push to the athlete's phone (WORKLOG D5).

## Open questions

- A check-in that starts on a later day sends no push, and nothing pushes when its window opens. Should it?

## Works when

- AC-1: WHEN a check-in is created with no first day THEN it shows on Today from today, with its why.
  verified: tests/traen/app/test_checkin_tools.py::test_create_check_in_puts_a_daily_card_on_the_dashboard_from_today
- AC-2: WHEN the same question and kind is already active THEN scheduling it again returns that check-in, its
  window unchanged.
  verified: tests/traen/app/test_checkin_tools.py::test_the_same_question_again_returns_the_one_already_scheduled
- AC-3: WHEN that check-in has ended THEN asking the same again schedules a new one.
  verified: tests/traen/app/test_checkin_tools.py::test_the_same_question_again_returns_the_one_already_scheduled
