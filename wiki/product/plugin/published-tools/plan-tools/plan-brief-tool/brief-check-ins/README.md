---
summary: "The brief's check-ins: each active one on a line with its last seven days of answers, and whether today waits."
intent: active
built: done
depends_on: [check-ins, session-check-ins]
---

# Brief check-ins

Under what is due, the brief prints one line per active check-in: its id, the session days it is asked
on when it is not daily or "not on Today" for an older one-off Today never asks, "no answer today" when
Today asks it today and it has no answer, its answers of
the last seven days, then its question, cut to the line. Each answer is dated; a score or yes/no shows
as given, a written answer only as "text". A day with no answer is left out, and no answer is added to
or averaged with another. The newest answer day stays in the dose. When the brief cannot fit with the
lines whole, even with the goals and phase left out, they become one line: how many are active and
which wait today. WORKLOG D236.

## Works when

- AC-1: WHEN a session check-in's session is not on today THEN its line does not say "no answer today".
  verified: tests/traen/plan_items/test_brief_check_ins.py::test_a_session_check_in_has_no_answer_today_only_on_a_day_today_asks_it
- AC-2: WHEN a check-in has answers in the last seven days THEN each prints dated, a written one as "text".
  verified: tests/traen/plan_items/test_brief_check_ins.py::test_each_answer_is_dated_a_score_and_yes_no_as_stored_and_a_text_answer_as_text, tests/traen/plan_items/test_brief_check_ins.py::test_the_window_is_today_and_the_six_days_before
- AC-3: WHEN two check-ins are active THEN each keeps its own answers on its own line.
  verified: tests/traen/plan_items/test_brief_check_ins.py::test_two_check_ins_keep_their_answers_apart_and_nothing_is_summed_or_averaged
- AC-4: WHEN no check-in is active THEN no check-in line prints.
  verified: tests/traen/plan_items/test_brief_check_ins.py::test_no_line_is_printed_when_no_check_in_is_active
- AC-5: WHEN the brief is cut THEN the check-ins stay whole until the goals and phase are left out.
  verified: tests/traen/plan_items/test_brief_check_ins.py::test_the_fallback_keeps_the_check_ins_whole_before_the_goals_and_phase_and_cuts_them_last, tests/traen/plan_items/test_brief.py::test_the_check_ins_at_their_largest_keep_the_brief_within_its_budget
- AC-6: WHEN an older one-off Today never asks is active THEN its line says "not on Today", so its days without an answer do not read as skipped.
  verified: tests/traen/plan_items/test_brief_check_ins.py::test_an_older_one_off_today_never_asks_says_so_and_a_week_of_none_is_not_read_as_skipped
