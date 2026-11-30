---
summary: "Check-ins, answers, comments and reports since a date, with health words flagged."
intent: active
built: done
depends_on: [health-flags]
---

# list_interactions

Claude reads the athlete's own input before changing the plan: everything since a date, two weeks back by
default on the athlete's calendar. It returns check-ins with their window, status and unanswered days;
answers by their question's id, with the question's text only when its check-in is not listed (WORKLOG
D203); the athlete's comments with their session's date and title; session
reports; and flags where the athlete's words name illness, pain or low energy availability.

A word the athlete negates ("no fever") raises no flag. Nothing else in traen escalates these words, so
the flags put them in front of Claude. Check-ins are managed with create_check_in, update_check_in and
answer_check_in.

## Open questions

- Should the health flags come first in the result? The owner's yes or no is open.

## Works when

- AC-1: WHEN the athlete's words name illness, pain or low energy availability THEN they are flagged, and a word the
  athlete negates raises no flag.
  verified: tests/traen/app/test_checkin_tools.py::test_the_flags_name_health_and_energy_words_and_skip_what_the_words_negate
- AC-2: WHEN no date is given THEN the read covers the last two weeks on the athlete's calendar.
  verified: tests/traen/app/test_checkin_tools.py::test_it_reads_two_weeks_back_on_the_athletes_calendar_by_default
- AC-3: WHEN an answer's check-in is listed in the same read THEN the answer names the question by id alone,
  and an answer to an unlisted check-in keeps the question's text.
  verified: tests/traen/test_interaction_answer_context.py::test_an_answer_names_its_question_once_and_keeps_it_when_its_check_in_is_not_listed
