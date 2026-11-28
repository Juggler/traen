---
summary: What the athlete tells their Claude through the app, read before any plan change.
intent: active
built: done
depends_on: [session-reports]
---

# Athlete input

The athlete's input is what they say through the app and to their Claude: check-in answers, comments on
sessions and their session reports. One read gives all of it since a day, by default from 14 days before the
athlete's today: the check-ins with their window, status and unanswered days, the answers with their
question, the comments with their session, the session reports, and flags over the athlete's own words.
Nothing wakes when the athlete writes. Their Claude reads the input when a conversation opens, and before it
changes the plan.

The rule across this group: the athlete's words are kept as they said them, and a flag points at them, never
a finding about the athlete.

## Open questions

- Check-ins, comments and health flags are here; session reports, set logs and swim reports are in Data. Is
  that the right split?

## Works when

- AC-1: WHEN no start day is given THEN the read starts 14 days before the athlete's today, on their calendar.
  verified: tests/traen/app/test_checkin_tools.py::test_it_reads_two_weeks_back_on_the_athletes_calendar_by_default, tests/traen/app/test_checkin_tools.py::test_the_default_window_is_on_the_athletes_calendar_not_utcs
