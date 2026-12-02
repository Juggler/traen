---
summary: "Sets logged one by one or all at once, against the plan's exercises."
intent: active
built: done
depends_on: [strength-set-log]
---

# Strength logging

On a strength session the log is the screen's action. Each exercise is a row of the sheet, not a card, with
its dose and a dot per planned set. Opening one shows its sets, one line each, to confirm, change or
skip; confirming the last set opens the next exercise still waiting. A bar that stays in view counts the
sets logged. Each set saves as it is confirmed, and a set off the plan says how (under, over, adjusted).

"Log all sets", or "Log remaining sets" once some are logged, logs what is left as prescribed. It confirms
only sets still pending and never replaces a log kept from an earlier tick. The session counts as done
from its first logged set, and its status counts the sets logged until all are. It also takes effort,
feel and notes. How a set log is stored and counted is [Data's](../../../data/README.md).

## Works when

- AC-1: WHEN the athlete presses Log all sets with some sets already logged THEN only the pending sets are
  confirmed, as prescribed.
- AC-2: WHEN a strength session has sets still to log THEN its status names how many are logged of how many.
