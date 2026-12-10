---
summary: "One done activity in context: its plan, the days around it, wellness and the athlete's words."
intent: active
built: done
---

# session_context

Claude's first read when analysing one activity. It returns the activity's identity, load and
conditions (the weather, or why there is none); the planned session it matched, with its purpose and full
prescription, or why there is none; the day's other sessions and activities; the load of the 72 hours
before it, by sport; the morning-of and morning-after overnight readings (HRV, resting heart rate, sleep
duration) against the athlete's medians, each with the evening before's last finish; the recorded
illnesses of the 28 days to its day, by id and days ([days since](../../../../plan/plan-writes/write-dose/latest-readings/days-since-illness/README.md),
WORKLOG D237); the
athlete's own words verbatim (their report, notes and comments); and the newest three comparable
sessions.

Each section says where it came from and what it leaves to other reads. session_structure comes next.

## Works when

- AC-1: WHEN the activity key is unknown or matches more than one activity THEN the call is refused.
- AC-2: WHEN a morning is read THEN it names the evening before's last session to end: sport, type, minutes, end.
  verified: tests/traen/app/test_session_context_wellness.py::test_each_morning_names_the_evening_befores_last_finish
