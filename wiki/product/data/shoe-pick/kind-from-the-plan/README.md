---
summary: "When the model names no kind, the run's kind comes from the plan's workout type; a new prompt asks again."
intent: active
built: done
depends_on: [shoe-rules]
---

# Kind from the plan

When the model gives no kind of run (a refused, cut-off or invalid answer, or no answer after its retries),
the kind is read from the plan's own workout type by a fixed rule, a run with none reads as a general run,
and a test still keeps the shoe of the last test. The shoe comes from the table as usual and is not
confirmed, and the line beside it adds "Kind from the plan's workout type; the session's text was not
read." When the model later answers for the same run, its kind replaces the plan's; a failed answer never
replaces a kind the model already read. When the prompt changes, every run of the coming days that is not
done, and whose shoe the athlete has neither set nor confirmed, is asked again.
## Works when
- AC-1: WHEN the model gives no kind THEN the shoe comes from the plan's workout type, marked so on the screen.
  verified: tests/traen/test_shoe_pick_job.py::test_a_bad_answer_picks_from_the_plans_workout_type_and_is_not_asked_again, tests/traen/test_shoe_pick_job.py::test_a_transport_failure_is_retried_a_bounded_number_of_times_then_picks_from_the_plan
- AC-2: WHEN the model later answers THEN its kind replaces the plan's, and the line loses the sentence.
  verified: tests/traen/test_shoe_pick_job.py::test_a_pick_from_the_plan_is_replaced_when_the_model_answers
- AC-3: WHEN the plan says test THEN the test rule applies; WHEN the kind has no shoe yet THEN an added shoe is picked with no call.
  verified: tests/traen/test_shoe_pick_job.py::test_a_test_whose_kind_came_from_the_plan_still_goes_to_the_test_rule, tests/traen/test_shoe_pick_job.py::test_a_plan_kind_with_no_shoe_of_its_order_is_picked_when_a_shoe_is_added
- AC-4: WHEN the prompt changes THEN a run not done whose pick is neither the athlete's nor confirmed is asked again.
  verified: tests/traen/test_shoe_pick_job.py::test_a_job_answered_at_an_older_prompt_revision_is_asked_again, tests/traen/test_shoe_pick_job.py::test_a_changed_prompt_never_re_asks_a_done_run_or_the_athletes_or_a_confirmed_pick
- AC-5: WHEN a re-ask fails THEN the kind the model read for the same content stays.
  verified: tests/traen/test_shoe_pick_job.py::test_a_failed_re_ask_keeps_the_kind_the_model_read_for_the_same_content
