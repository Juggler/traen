---
summary: Puts a shoe on each planned run of the coming 7 days, by asking a model which kind of run it is.
intent: active
built: done
depends_on: [shoe-rules]
---

# Shoe pick

Every few minutes traen looks at the planned runs of the next 7 days. Each one with no shoe, or whose
content changed, gets one: a small model call, thinking on, names which of eleven kinds of run it is, and the
shoe rules take the shoe. The model is told nothing about the athlete's shoes. A run the athlete gave a shoe
is never touched. A refused or unclear answer is not asked again until the run or the prompt changes; the
kind then comes from the plan's workout type. A changed run shows no shoe until it is picked again; a change
of shoes or rules re-chooses with no new call. Measured on 2026-11-17: 99.3 % right on 840 made-up runs, and
99.2 % on a held-out set kept outside the repository (E-A77).
## Works when
- AC-1: WHEN the sweep runs THEN it looks at runs from the athlete's own today through 7 days ahead, runs only.
  verified: tests/traen/test_shoe_pick_job.py::test_the_window_is_today_through_seven_days_and_runs_only, tests/traen/test_shoe_pick_job.py::test_the_window_is_the_athletes_own_day
- AC-2: WHEN the athlete chose a run's shoe THEN no pick overwrites it.
  verified: tests/traen/test_shoe_pick_job.py::test_the_athletes_choice_is_never_overwritten, tests/traen/test_shoe_pick_job.py::test_a_choice_made_while_the_job_waits_is_not_overwritten
- AC-3: WHEN the model is asked THEN the request holds no shoe id, name, type, distance or limit.
  verified: tests/traen/test_shoe_pick_job.py::test_the_request_holds_no_shoe
- AC-4: WHEN the answer is refused, cut off or not a kind THEN the run is not asked again until it or the prompt changes.
  verified: tests/traen/test_shoe_pick_job.py::test_a_bad_answer_picks_from_the_plans_workout_type_and_is_not_asked_again
- AC-5: WHEN a run's content changes THEN it is picked again; WHEN it does not THEN no second call is made.
  verified: tests/traen/test_shoe_pick_job.py::test_a_changed_session_is_picked_again, tests/traen/test_shoe_pick_job.py::test_an_unchanged_session_makes_no_second_call
- AC-6: WHEN the athlete has one shoe THEN the model is still asked; WHEN the rules change THEN unconfirmed picks are re-made with no call and a done run keeps its shoe.
  verified: tests/traen/test_shoe_pick_job.py::test_one_active_shoe_is_picked_from_the_kind_the_model_read, tests/traen/test_shoe_pick_job.py::test_a_new_rules_version_remakes_only_unconfirmed_job_picks_with_no_call, tests/traen/test_shoe_pick_job.py::test_a_run_done_before_a_rules_change_keeps_its_job_picked_shoe_and_its_kilometres
