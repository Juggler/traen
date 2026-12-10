---
summary: "One done activity in context: its plan, the days around it, wellness and the athlete's words."
intent: active
built: done
---

# session_context

Claude's first read when analysing one activity. It returns the activity's identity, load and
conditions (the weather, or why there is none); the planned session it matched, with its purpose and
full prescription, or why there is none; the day's other sessions and activities; the load of the 72 hours
before it, by sport; the morning-of and morning-after overnight readings (HRV, resting heart rate, sleep)
against the athlete's medians, each with the evening before's last finish and the night's habitual onset;
the recorded illnesses of the 28 days to its day, by id and days ([days since](../../../../plan/plan-writes/write-dose/latest-readings/days-since-illness/README.md),
WORKLOG D237); the athlete's own words verbatim; and the newest three comparable sessions.

Each section says where it came from and what it leaves to other reads. session_structure comes next.

## Works when

- AC-1: WHEN the activity key is unknown or matches more than one activity THEN the call is refused.
- AC-2: WHEN a morning is read THEN it names the evening before's last session to end: sport, type, minutes, end, and the night's habitual onset.
  verified: tests/traen/app/test_session_context_wellness.py::test_each_morning_names_the_evening_befores_last_finish, tests/traen/app/test_session_context_wellness.py::test_the_habitual_onset_stands_from_14_nights
- AC-3: WHEN an activity is a log given no clock time THEN it carries no started_at, as the activity or as another of the day's.
  verified: tests/traen/app/test_session_context_wellness.py::test_a_log_given_no_clock_time_has_no_start
