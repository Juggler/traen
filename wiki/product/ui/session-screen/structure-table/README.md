---
summary: "Exact sets, targets and rests from the plan's fields, never parsed from prose."
intent: active
built: done
depends_on: [structured-authoring, expected-response, prediction-record]
---

# Structure table

The table lists a session's steps, numbered, each with its exact amount, its target and, for a set, the
rest between efforts. A regular set reads as one line ("8 × 100 m", its pace, "20 s rest between"); an
irregular one lists its steps under its name. The main set is marked, and the session card repeats its
work, target and rest. Every number is a structured field of [the plan](../../../plan/README.md),
never read from a description, so the table is exact.

Under a work step's target, an Expected line may give the response predicted when the session was
written: heart rate from minute 3, an approximate power or pace, an expected effort. It is quieter than
the target and says on request that it is a prediction from population tables, not a target, and is
never sent to the watch.

## Open questions

- Boundary: the table shows the plan's session format and holds no rule of its own. Right?

## Works when

- AC-1: WHEN a set repeats one rep THEN it reads as one line with its count, amount, target and rest.
- AC-2: WHEN a work step carries a recorded prediction THEN its Expected line shows under the target,
  never in its place.
