---
summary: "Exact sets, targets and rests from the plan's fields, never parsed from prose."
intent: active
built: done
depends_on: [structured-authoring, expected-response, prediction-record]
---

# Structure table

The table lists a session's steps only, numbered, each led by its exact amount in a column of its own,
its name beside it, its target under that. The rest, a send-off and an effort without a target share one
quiet line, each said once; what a send-off is, is said once under the table. A regular set is one row
("8 × 100 m", its pace, "20 s rest between"); an irregular one lists its steps. The main set sits on a
panel. Every number is a structured field of [the plan](../../../plan/README.md), never read from a
description, so the table is exact.

Under a work step's target, an Expected line may give the response predicted when the session was
written (heart rate from minute 3, a power or pace, an effort), quieter than the target. It says on
request that it is a prediction, and is never sent to the watch.

## Open questions

- Boundary: the table shows the plan's session format and holds no rule of its own. Right?

## Works when

- AC-1: WHEN a set repeats one rep THEN it reads as one line with its count, amount, target and rest.
- AC-2: WHEN a work step carries a recorded prediction THEN its Expected line shows under the target,
  never in its place.
- AC-3: WHEN a set has a send-off THEN its row says it once, and the table says once what a send-off is.
