---
summary: "The day's questions from the athlete's Claude, answered in place."
intent: active
built: done
depends_on: [check-ins, check-in-window, answer-kinds]
---

# Check-ins

The athlete's Claude asks daily questions, the check-ins, and Today is where the athlete answers them.
Each card gives the question and, when Claude gave one, why it asks. It takes the answer its kind asks
for: a score from 0 to 10, yes or no, or free text, sent by an explicit action and never per keystroke. An answered card folds to one row showing the answer, and can be opened
and changed until the day ends.

A refused answer shows the reason as given. An answer just saved never turns blank when an older read
arrives after it. What a check-in is and its rules belong to [the plan](../../../plan/README.md).

## Open questions

- Boundary: the questions and their rules are the plan's, and answering them in place is this page's.
  Is that the split the owner wants?

## Works when

- AC-1: WHEN the athlete answers a check-in THEN the card folds over the answer, and a reload shows the
  stored answer.
  verified: tests/traen/e2e/test_dashboard_smoke.py::test_a_check_in_is_answered_by_keyboard_and_reads_back_after_reload
- AC-2: WHEN a card's answer breaks the check-in's rules (a day still to come, outside its window, a score
  over 10) THEN it is refused with the reason and nothing is stored.
  verified: tests/traen/app/test_rest_interactions.py::test_a_card_answer_the_tool_would_refuse_is_refused_and_stores_nothing
- AC-3: WHEN a read begun before an answer arrives after it THEN the card keeps the answer.
