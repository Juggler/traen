---
summary: Only a recording that corroborates a self-report replaces it; otherwise both stay, flagged.
intent: active
built: done
depends_on: [session-matching]
---

# Recording replaces report

When the watch records a session the athlete also reported, the recording replaces the report, so it
counts once. A wrong replacement is worse than a double count: it loses load silently and lends the
report's words to another session. So the two must agree.

A report tied to a planned session, such as a tick, is replaced only by a recording linked to that
session, lasting 0.6 to 1.67 times its planned minutes if the report has no start time. Any other untimed
report needs the recording within 35 % of its stated minutes. A timed report must overlap the recording.
An "other" report must name the recording's kind. A report two recordings could both be stays.

Otherwise both stand, the recording flagged as a possible double count. A replaced report's words move to
the recording.

## Works when

- AC-1: WHEN an untimed self-report and a same-day recording of its sport disagree on duration THEN both
  stand, the recording flagged.
  verified: tests/traen/test_manual_supersession.py::test_a_timeless_trainer_ride_and_a_same_day_watch_commute_both_stand
- AC-2: WHEN a recording linked to a ticked session lasts 0.6 to 1.67 times its planned minutes THEN it
  replaces the tick; outside that band both stand, flagged.
  verified: tests/traen/test_manual_supersession.py::test_a_ticked_session_is_judged_by_the_matchers_band
- AC-3: WHEN an untimed report's stated minutes and a recording's differ by more than 35 % THEN they are
  not read as one session.
  verified: tests/traen/test_manual_supersession.py::test_a_timeless_reports_duration_must_agree_within_35_percent
