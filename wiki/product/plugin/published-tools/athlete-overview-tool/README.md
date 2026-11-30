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

Power rides and runs are re-scored on today's anchors for the brief alone, so years compare on
output; the rest keep their stored load. The brief holds measured data only: nothing planned, and none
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
