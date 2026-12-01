---
summary: Six harder analysis questions over the read tools, each gap sorted by what caused it.
intent: active
built: done
---

# Hard tier

Six analysis questions a coach's analyst would ask (what changed in training exposure, how an interval
set held up, heart rate at matched power over twelve weeks of rides, a swim set rep by rep, the nights
after demanding sessions, and a check of the cycling answer's robustness) go to a Claude model over the
read tools on the athlete's own data (WORKLOG D205). The numbers a stored value can settle are checked
against it; a judge grades the rest against a rubric and sorts every gap by cause: missing in Garmin,
not kept by traen, kept but not shown, hard to retrieve, a calculation missing, the model's own reading,
or too few comparable sessions. The count per cause says which tool gaps matter.

## Open questions

- Does the judge sort a gap as a careful reader would? In the first run (12-01) mostly yes; the swim gap
  and the follow-up were mis-sorted for lack of facts, since fixed.

## Works when

- AC-1: WHEN the data cannot apply a check THEN the check is left out, never passed.
  verified: tests/traen/eval/test_data_quiz_hard.py::test_the_interval_session_and_its_reps_against_the_work_laps
- AC-2: WHEN a round ends THEN each gap is sorted by cause and the report counts them.
  verified: tests/traen/eval/test_data_quiz_hard.py::test_a_round_asks_the_follow_up_in_its_first_questions_conversation_and_reports_gaps_and_cost
- AC-3: WHEN the facts are built THEN they come from the stored rows, not a tool.
  verified: tests/traen/eval/test_data_quiz_hard.py::test_the_facts_are_read_from_the_stored_rows_and_an_answer_read_off_them_passes_every_check
- AC-4: WHEN the budget is spent THEN no further run starts.
  verified: tests/traen/eval/test_data_quiz_hard.py::test_no_run_starts_once_the_budget_is_spent_and_a_follow_up_needs_a_finished_first_question
- AC-5: WHEN a swim has no lengths THEN its repetitions are read from its work laps.
  verified: tests/traen/eval/test_data_quiz_hard.py::test_a_swim_without_lengths_is_read_from_its_work_laps_and_the_rests_after_them
