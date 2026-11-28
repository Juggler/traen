---
summary: Checks planned weeks against the athlete's own history; it keeps the numbers and flags little.
intent: active
built: done
---

# Plan audit

The audit reads whole ISO weeks: those holding a date range, else the weeks a draft touches, else this week,
at most four at a time. Each week is set against the athlete's done history and the week before it. The
audit gives each section's numbers and four flags: the long-run spike, a workout type its structure
contradicts, heart rate targeted where it reads badly, and targets on a stale threshold. It also lists what
the write would refuse in the sessions and the lesser warnings. Each section names what it counts. A
threshold's staleness is judged on the athlete's today, not on the audited week. The audit needs no season
plan. It raises no flag on a week's planned volume against the last 28 days' average, a ratio that lacks
causal support.

## Works when

- AC-1: WHEN more than four ISO weeks are asked for THEN the audit is refused, naming the limit.
  verified: tests/traen/app/test_plan_audit_dated.py::test_more_than_four_iso_weeks_is_refused_naming_the_limit
- AC-2: WHEN a date range is given THEN the audit covers the whole ISO weeks holding it.
  verified: tests/traen/app/test_plan_audit_dated.py::test_a_range_covers_the_whole_iso_weeks_holding_it
- AC-3: WHEN two hard runs fall on consecutive days THEN the audit lists them and raises no flag for it.
  verified: tests/traen/app/test_plan_audit_dated.py::test_only_the_published_flags_are_served_and_the_numbers_stay
