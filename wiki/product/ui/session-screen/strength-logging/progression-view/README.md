---
summary: "Each exercise's top set over its earlier sessions, beside today's log."
intent: active
built: done
depends_on: [strength-progression]
---

# Progression

Under an exercise in the log, a small line shows its top set (the heaviest load, then the most reps)
across the sessions it was logged in over the last year, with one sentence: today's top set, and how the
load has changed across those sessions. An exercise is followed by its identity in the plan, never by a
free-text title, so two exercises with the same name are not mixed. The line shows only when there are at
least two comparable sessions, all in the same unit of load. How progression is counted is
[Data's](../../../../data/README.md).

## Works when

- AC-1: WHEN an exercise has fewer than two logged sessions with an external load THEN no progression
  line shows.
- AC-2: WHEN an exercise was logged in kilograms once and pounds another time THEN no progression line
  shows.
