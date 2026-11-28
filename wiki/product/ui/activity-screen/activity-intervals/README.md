---
summary: "The detected work bouts and, when matched, each rep against the plan."
intent: active
built: done
depends_on: [session-status, interval-adherence]
---

# Intervals

Intervals shows the work bouts found in the recording, whether or not a plan asked for them: each bout's
duration, output and heart rate, and how steady and how drifting it was. When the activity completed a
planned session, a table sets each planned rep and its target against what was done. The tab shows only when bouts were found or reps were matched. Finding
the bouts and matching them to the plan is [Data's](../../../data/README.md).

## Works when

- AC-1: WHEN an unplanned activity holds intervals THEN the tab still shows the bouts found.
