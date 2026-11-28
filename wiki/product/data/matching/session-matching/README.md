---
summary: Links an activity to a planned session of its sport, on its day, or a day off within a duration band.
intent: active
built: done
depends_on: [commitment-matching]
---

# Session matching

At each sync, an activity is offered the planned sessions of its own sport, never another's: a run done
instead of a planned swim leaves the swim missed and the run unplanned. On the planned day the link is trusted
on the calendar alone, so a bailed session still links and its poor execution is on record.

A day early or late is an inference that the session was moved, and it needs evidence: the activity's duration
within 0.6 to 1.67 times the planned minutes. A test is never claimed the day before its date, and a day-late
test needs a lap near its protocol's effort when the laps are known. A same-day session beats a moved one; then
the closest duration wins. A commute is set aside before matching; the duration band is not a commute filter and is never
narrowed for that.

## Open questions

- WP18 waits (owner, "not now"): short reps in the speed stream, swim sets out of order, a session claimed by
  two recordings, one word per meaning on screen.

## Works when

- AC-1: WHEN a run is done on the day of a planned ride THEN nothing links.
  verified: tests/traen/transformers/test_matching.py::test_cross_sport_same_day_no_match
- AC-2: WHEN a ride a day off the plan lasts under 0.6 of its planned minutes THEN it does not link.
  verified: tests/traen/transformers/test_matching.py::test_date_shifted_requires_plausible_duration
- AC-3: WHEN a ride falls the day before a planned test THEN it never claims the test.
  verified: tests/traen/transformers/test_matching.py::test_date_shifted_never_claims_a_future_test
