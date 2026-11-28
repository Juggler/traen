---
summary: Each exercise's top set and volume over time, followed by its stable identity, never its name.
intent: active
built: done
depends_on: [strength-set-log]
---

# Strength progression

An exercise is followed by the identity its program or prescription gives it, never by its free-text title, so
a renamed exercise stays one line and two exercises with one name stay two. Per session it reads the done sets
counted in reps with an external load: the top set (the heaviest load, then the most reps) and the volume load,
a set done on each side counting twice.

A trend appears only once at least two sessions in the last year hold such sets in one unit (kg or lb): mixed
units or a malformed set show nothing rather than a wrong line. The session screen shows the trend with one
sentence: the latest top set, and how its load has changed across the sessions logged. The sets never feed the
training load.

## Works when

- AC-1: WHEN two sessions log the same exercise THEN the trend shows each top set and a volume that counts each
  side.
  verified: tests/traen/analytics/test_strength_progression.py::test_progression_uses_exact_stable_identity_and_per_side_volume
- AC-2: WHEN only one session holds the exercise THEN no trend is shown.
  verified: tests/traen/analytics/test_strength_progression.py::test_progression_suppressed_until_two_comparable_sessions
- AC-3: WHEN the sessions log the exercise in kg and lb THEN no trend is shown.
  verified: tests/traen/analytics/test_strength_progression.py::test_progression_suppresses_mixed_units_and_ignores_malformed_rows
- AC-4: WHEN a session is logged just after the athlete's local midnight THEN its point falls on that local day.
  verified: tests/traen/analytics/test_strength_progression.py::test_progression_points_fall_on_the_athletes_local_day
