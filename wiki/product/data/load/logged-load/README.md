---
summary: A self-report scores from a stated load, its plan, its RPE or a low default; a swim from its minutes.
intent: active
built: done
depends_on: [swim-load, self-reports]
---

# Logged load

A self-reported activity has no device evidence, so its load errs low: an easy hour of yoga should barely move
the curve (owner, 2026-07-09). A swim stands outside the ladder: it scores its minutes at the
[swim rate](../swim-load/README.md), whatever else it states. For any other sport the first of these that
applies scores it:

1. a load the athlete or their Claude states;
2. for a ticked planned session with no RPE, the plan's own estimate, fixed when it is logged;
3. its RPE, read three points lower on Friel's session table, so RPE 2, 5 and 8 for an hour score about 6, 30
   and 60;
4. a low flat rate per hour for the sport.

Each load names its basis. Rungs 3 and 4, and every swim, follow a changed rule once the transforms re-run.

## Works when

- AC-1: WHEN a land-sport self-report gives RPE 2, 5 or 8 for an hour THEN it scores about 6, 30 and 60.
  verified: tests/traen/test_rpe.py::test_the_three_rows_the_owner_signs_off
- AC-2: WHEN an RPE reaches a logged or ticked swim THEN its load stays, and so does what its log held.
  verified: tests/traen/test_manual_activity.py::test_an_rpe_on_a_ticked_swim_moves_no_load_and_keeps_what_was_frozen, tests/traen/test_manual_activity.py::test_an_rpe_never_nulls_a_load_a_swims_payload_states
