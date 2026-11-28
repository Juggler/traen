---
summary: Every activity and day falls on the athlete's own calendar, in their time zone.
intent: active
built: done
---

# Athlete calendar

A start time is an instant, but the plan, wellness, check-ins and training weeks are days on the
athlete's calendar. So every "which day" is answered in the athlete's own time zone: a run at 00:30 on a
Monday in Copenhagen is Monday's, though it is still Sunday in UTC. "Today" is the athlete's today too.

The operator sets each athlete's zone; without one, the deployment's zone holds. Reads follow a new zone
at once, but links made when activities were transformed, such as plan matches and replaced
self-reports, move only when the transforms are run again. A self-report keeps the zone its time was
stated in. The rules are in [the athlete's calendar](../../../../data-pipeline.md#the-athletes-calendar).

## Open questions

- Every area asks "which day". Does the athlete calendar belong here, or in a fifth place?

## Works when

- AC-1: WHEN an activity starts just after the athlete's local midnight THEN it falls on their local day,
  not the UTC one.
  verified: tests/traen/test_timezone.py::test_athlete_day_stamps_naive_as_utc_and_converts
- AC-2: WHEN the athlete's date differs from UTC's THEN today is the athlete's date.
  verified: tests/traen/test_timezone.py::test_athlete_today_is_on_the_athletes_calendar
- AC-3: WHEN no zone is stored for the athlete THEN the deployment's zone is used.
  verified: tests/traen/test_timezone.py::test_nothing_stored_and_no_scope_reads_the_process_zone
