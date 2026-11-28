---
summary: Recognises a commute as a standing commitment and keeps it out of plan matching.
intent: active
built: done
depends_on: [standing-commitments]
---

# Commitment matching

A standing commitment is recurring activity the plan does not author, such as a bike commute. It is declared
once as a rule: its sport, its weekdays and, where stated, its duration, distance and time of day. An activity
that fits is that commitment's occurrence: it counts in load, and is never linked to or judged against a planned
session.

The rule is applied on every read and never stored, so a corrected rule takes effect at once. Three rules settle
doubt, in order. An activity already linked to a planned session is that session. When two commitments fit, the
activity belongs to neither, and the read says it declined. Each answer lists what matched, never a confidence
number. A stated constraint the activity cannot show, such as a missing distance, fails it.

## Open questions

- The commitment rule is in Plan, recognising a commute is here, and its rows on the week are in the UI. One
  home or three?

## Works when

- AC-1: WHEN a commute-shaped ride falls on the day of a planned ride THEN the sync never links it to the session.
  verified: tests/traen/test_sync_service.py::test_commute_shaped_activity_never_claims_a_same_day_session
- AC-2: WHEN an activity is linked to a planned session THEN it is never a commitment.
  verified: tests/traen/test_commitment_attribution.py::test_an_activity_linked_to_a_planned_session_is_never_a_commitment
- AC-3: WHEN two commitments fit one activity THEN it is attributed to neither, and the read says so.
  verified: tests/traen/test_commitment_attribution.py::test_two_matching_commitments_attribute_to_neither_and_say_so
