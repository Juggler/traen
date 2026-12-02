---
summary: "The day's questions from the athlete's Claude, answered in place."
intent: active
built: done
depends_on: [check-ins, check-in-window, answer-kinds]
---

# Check-ins

The athlete's Claude asks daily questions, the check-ins, and Today is where the athlete answers them.
Each card gives the question and, when Claude gave one, why it asks. It takes the answer its kind asks
for: a score from 0 to 10, on two rows of answers each at least 44 px square (0 to 5, then 6 to 10; the
owner, 2026-12-02), yes or no, or free text, sent by an explicit action and never per keystroke. An answer
keeps its card open where it was, saying "Answered 3" and how to change it; on the next visit the card
is folded to one row showing the answer, and can be opened and changed until the day ends.

A refused answer shows the reason as given. An answer just saved never turns blank when an older read
arrives after it. What a check-in is and its rules belong to [the plan](../../../plan/README.md).

## Open questions

- Boundary: the questions and their rules are the plan's, and answering them in place is this page's.
  Is that the split the owner wants?

## Works when

- AC-1: WHEN the athlete answers a check-in THEN the card stays where it was over the answer, and a reload
  folds it over the stored answer.
  verified: tests/traen/e2e/test_dashboard_smoke.py::test_a_check_in_is_answered_by_keyboard_and_reads_back_after_reload, tests/traen/e2e/test_today_screen.py::test_an_answer_keeps_the_check_in_where_it_was_tapped_and_the_next_visit_folds_it
- AC-2: WHEN a card's answer breaks the check-in's rules (a day still to come, outside its window, a score
  over 10) THEN it is refused with the reason and nothing is stored.
  verified: tests/traen/app/test_rest_interactions.py::test_a_card_answer_the_tool_would_refuse_is_refused_and_stores_nothing
- AC-3: WHEN a read begun before an answer arrives after it THEN the card keeps the answer.
- AC-4: WHEN a phone 375 to 430 px wide shows a 0 to 10 check-in THEN its answers are two rows, each at least 44 by 44 px.
  verified: tests/traen/e2e/test_today_screen.py::test_the_week_head_and_the_check_in_scale_fit_a_phone
