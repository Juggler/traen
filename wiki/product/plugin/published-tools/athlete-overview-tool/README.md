---
summary: "Everything measured about the athlete as one plain-text brief; the opening read."
intent: active
built: done
---

# athlete_overview

A new conversation knows nothing about the athlete, so Claude reads this first: one plain-text brief of
what traen measured, from the first recorded activity to today. It has a dozen sections, from coverage,
thresholds and zone names through years, weeks and days to single activities; Claude can name sections
or ask for all, and a default set comes otherwise.

Power rides and runs are re-scored on today's anchors for the brief alone, so years compare on
output, not effort felt then; the rest, swims too, keep their stored load. The brief
holds measured data only: nothing planned, and none of the athlete's own words, answers or profile. It
has a character budget; over it, windows shrink first and the brief says it was cut. Sessions
imported from the athlete's pre-device log are named as such.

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
