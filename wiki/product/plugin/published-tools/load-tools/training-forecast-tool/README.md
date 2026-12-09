---
summary: "CTL, ATL and TSB projected over the planned weeks, in total and per sport; a draft shows a change first."
intent: active
built: done
depends_on: [load-forecast]
---

# training_forecast

Projects CTL, ATL and TSB week by week from the athlete's today to the last planned session, in total and
per sport (a `sports` table, one row per week and sport). It uses each session's estimated load, with the standing commitments' expected load beside them, and says
how confident each session's estimate is. It needs no season plan.

Claude can pass a draft, sessions as put_sessions would leave them, to see a change before writing it;
nothing is written. CTL, ATL and TSB describe the load: they are numbers, never flags or targets, and no
ratio against a baseline is printed. How the projection is made belongs to the plan.

## Works when

- AC-1: WHEN a draft is passed THEN it is projected as put_sessions would leave it and nothing is written.
  verified: tests/traen/app/test_training_forecast_dated.py::test_a_draft_is_projected_as_put_sessions_would_leave_it_and_nothing_is_written
- AC-2: WHEN a draft removes a session that is not on record THEN it is refused.
  verified: tests/traen/app/test_training_forecast_dated.py::test_a_draft_that_cannot_be_laid_over_the_plan_is_refused
- AC-3: WHEN nothing is planned ahead THEN it projects nothing and says so.
  verified: tests/traen/app/test_training_forecast_dated.py::test_with_nothing_planned_ahead_there_is_nothing_to_project
- AC-4: WHEN the athlete has history or a plan in several sports THEN the answer has a `sports` table whose
  rows sum to each week's.
  verified: tests/traen/app/test_training_forecast_dated.py::test_the_answer_has_a_sports_table_whose_rows_sum_to_each_week
- AC-5: WHEN a sport has no history and nothing planned THEN it has no row.
  verified: tests/traen/app/test_training_forecast_dated.py::test_without_history_or_plan_a_sport_has_no_row
