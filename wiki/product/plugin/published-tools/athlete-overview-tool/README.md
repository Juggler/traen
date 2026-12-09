---
summary: "Everything measured about the athlete as one plain-text brief; the opening read."
intent: active
built: done
---

# athlete_overview

Claude reads this before planning: one plain-text brief of what traen measured, from the first activity
to today, in thirteen sections from coverage and thresholds to single activities. Claude names sections
or asks for all; otherwise a default set comes, which leaves the threshold evidence and tests one call
away (WORKLOG D203).

Its load, CTL, ATL and TSB are training_load's (WORKLOG D228); `fx_` columns, where years are compared,
re-score power rides and runs on today's anchors, so years compare on output. The brief holds measured data only: nothing planned, and none
of the athlete's words, answers or profile. Over its character budget, windows shrink first and the
brief says it was cut. Sessions imported from the pre-device log are named as such.

## Open questions

- The brief says how many imported pre-device sessions carry a distance (each has a duration). Should
  its note say what each imported session holds?

## Works when

- AC-1: WHEN the brief is built THEN none of the athlete's answers, comments, notes or profile reach it.
  verified: tests/traen/analytics/overview/test_overview_brief.py::test_nothing_declared_planned_or_said_reaches_the_brief
- AC-2: WHEN the brief would exceed its character budget THEN it is cut to fit and says so.
  verified: tests/traen/analytics/overview/test_overview_brief.py::test_the_budget_is_a_hard_ceiling_and_shrinks_the_windows_first
- AC-3: WHEN the brief is read THEN nothing is written.
  verified: tests/traen/analytics/overview/test_overview_brief.py::test_the_overview_writes_nothing
- AC-4: WHEN no section is named THEN the default set holds no threshold evidence table, and `tests` holds it.
  verified: tests/traen/app/test_tool_athlete_overview.py::test_the_threshold_history_is_one_call_from_the_default_set
- AC-5: WHEN the weekly or daily table is read THEN its load, CTL, ATL and TSB are training_load's and
  the `fitness` table's, with no yardstick beside them; the monthly table has it in its own `fx_` columns.
  verified: tests/traen/analytics/overview/test_one_fitness_number.py::test_the_weekly_table_prints_what_training_load_gives_and_no_yardstick, tests/traen/analytics/overview/test_one_fitness_number.py::test_the_daily_table_prints_the_fitness_tables_numbers_and_no_yardstick, tests/traen/analytics/overview/test_one_fitness_number.py::test_the_monthly_table_keeps_the_yardstick_apart
- AC-6: WHEN the weekly table is read on a Sunday THEN the week holding today has no monotony or strain, as in
  training_load.
  verified: tests/traen/analytics/overview/test_one_fitness_number.py::test_on_a_sunday_neither_prints_monotony_for_the_week_holding_today
