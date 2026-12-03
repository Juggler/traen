---
summary: "Sets logged one by one or all at once, against the plan's exercises."
intent: active
built: done
depends_on: [strength-set-log]
---

# Strength logging

On a strength session the log is the screen's action. Each exercise is a row of the sheet with its dose
and a dot per planned set. Opening one shows its sets, one line each, to confirm, change or skip; the
last one confirmed opens the next exercise waiting. A bar in view counts the sets logged, each saved as
confirmed; a set off the plan says how (under, over, adjusted).

"Log all sets" ("Log remaining sets" once some are) logs what is left as prescribed, never over a log
kept from an earlier tick. The session is done from its first logged set. The log also takes effort, feel
and notes. A session the watch recorded reads as the plan, headed Planned, with nothing to tick or open.
How a set log is stored is [Data's](../../../data/README.md).

## Works when

- AC-1: WHEN the athlete presses Log all sets with some sets already logged THEN only the pending sets are
  confirmed, as prescribed.
- AC-2: WHEN a strength session has sets still to log THEN its status names how many are logged of how many.
- AC-3: WHEN the watch recorded a strength session THEN its log reads as the plan and offers no set to tick or skip.
  verified: web-tests
