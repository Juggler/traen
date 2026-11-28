---
summary: Scored from duration, or a logged session's RPE or plan; never from the sets lifted.
intent: active
built: partial
depends_on: [logged-load, strength-set-log]
---

# Strength load

A strength session gets a load like any other activity, so it counts in the week's sum. A recorded strength
session is scored from its duration alone, at a flat 30 per hour, whatever the watch measured. A logged or
ticked session scores from its RPE when the athlete gave one; a tick without an RPE takes its planned session's
estimate; anything else takes the same 30 per hour, one rate on every path, the planned estimate included
(E-S94; issue #829). The exception: a planned session stored before 2026-11-21 may hold a frozen 40 per hour,
which it keeps while Claude's copies echo it.

The sets, reps and loads lifted never score a session. They measure progress within one exercise
([strength progression](../../performance/strength-progression/README.md)) and are not converted into a load
that is summed with endurance sessions.

## Open questions

- Is "the sets never score a session" the rule (then this is done) or the gap that makes it partial?
- A recorded session ignores an RPE the athlete reports afterwards. Should a session report's RPE score it?
- The rate has no source (E-S94); should duration score a strength session at all?
- A planned strength session's `difficulty` and an "other" session's `effort` do not change its estimate.
  Should they?

## Works when

- AC-1: WHEN a strength session is recorded THEN its load comes from its duration and is named as such.
- AC-2: WHEN a strength session is logged with sets and an RPE THEN its load comes from the RPE, never the sets.
- AC-3: WHEN an hour of planned strength is ticked done without an RPE THEN it scores what a recording of that
  hour without heart rate scores.
  verified: tests/traen/test_manual_activity.py::test_a_strength_tick_scores_what_a_recording_without_hr_scores
