---
summary: When two activities claim one session, a fixed order picks one; the other reads unplanned.
intent: active
built: done
depends_on: [session-matching]
---

# Claim resolution

The sync matches each activity on its own and cannot see the next one, so two activities can claim one session.
The read decides: the activity on the planned day first, then the closest duration, then the earliest start. A
tie on all three goes to the log with more sets done, then the one logged first, then the provider's activity
key; never to row order (WORKLOG D43). The other claimants read unplanned.

A plan written after an activity synced could never be linked by the sync. So on read, a still unclaimed session
takes the best same-day, same-sport activity nobody owns, by duration fit then start. Same day only: moving a
session across days is the sync's judgement. A commute is never claimed so, and a link left dangling by a
reshaped week holds nothing back.

## Works when

- AC-1: WHEN two runs both carry one session's link THEN the one on the planned day completes it and the other
  reads unplanned.
  verified: tests/traen/analytics/test_week_summary.py::test_week_double_claim_same_plan_session
- AC-2: WHEN two strength logs tie on every fit THEN the one with more sets done claims the session.
  verified: tests/traen/analytics/test_week_summary.py::test_a_tied_claim_goes_to_the_log_with_more_sets_done
- AC-3: WHEN a commute falls on the day of a planned ride THEN it never claims the ride.
  verified: tests/traen/analytics/test_week_summary.py::test_commitment_shaped_activity_is_not_inference_claimed
