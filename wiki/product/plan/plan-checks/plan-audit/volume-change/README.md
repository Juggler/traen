---
summary: Each sport's planned volume beside last week's, and for run, ride and swim the last 28 days done.
intent: active
built: done
---

# Volume change

Per sport the audit gives the week's planned minutes and estimated load beside the week before's, with no
ratio of the two (WORKLOG D227); for a run, ride or swim it adds the 28-day average, the 52-week rank and the return note. The
average is the weekly minutes of the 28 days before the week; the rank, how many of the last 52 done weeks
held more. Standing commitments count, shown apart, because the days done hold every commute. The average is
a number beside the plan, never a ratio or a flag. A week before with no stored session reads as unknown.
Under 30 min a week done is noted as a return from a break. For a week after today the 28 days include the
plan after today, as if done, and the audit says how many are planned.

## Works when

- AC-1: WHEN a sport's planned minutes rise on the week before THEN the audit gives both weeks' minutes per
  sport, no ratio, and raises no flag.
  verified: tests/traen/test_audit_ramp.py::test_the_week_before_is_per_sport_context_a_number_and_raises_nothing
- AC-2: WHEN the week before holds no stored session THEN its planned total reads as unknown, not zero.
- AC-3: WHEN a sport's 28-day average is under 30 min a week THEN the audit notes a return from a break.
