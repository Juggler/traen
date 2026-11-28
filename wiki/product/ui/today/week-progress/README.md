---
summary: "The week strip, planned and done time, the counts, and the week's role and intent."
intent: active
built: done
---

# This week

The "This week" card tells the athlete how the week stands. Beside its title sits the week's role from
the plan (Step, Hold, Unload, Taper or Off week), and under it the plan's line of intent for the week. A
meter says how many sessions are done as planned. The strip draws a bar per day, as tall as its time and
filled when done; today is the one highlighted column.

Under the strip: planned time, done time, the session and key-session counts. A session with no minutes
is named beside the planned time ("plus 1 untimed"). A week with no sessions yet says "No planned time"
and the hours it aims for. [The Calendar](../../calendar/week-view/README.md) counts the week the same way.

## Works when

- AC-1: WHEN Today and the Calendar show the same week THEN both show the same planned and done time.
- AC-2: WHEN a planned session has no minutes THEN the planned time names it as untimed.
- AC-3: WHEN the plan gives the present week a role THEN the card shows its role and its intent.
  verified: tests/traen/pages/dashboard/test_today_startup.py::test_todays_week_carries_its_role_intent_hours_and_phase, web-tests
