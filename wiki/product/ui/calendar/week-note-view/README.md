---
summary: "The plan's old word on a week, shown where a note is stored, under the week's role if any."
intent: proposed
built: partial
depends_on: [training-weeks]
---

# Week note

A week may carry a note stored with its row: what the week is for, or context to keep in mind. When one
is stored it shows below the days as "Week note", in the plan's own words.

Nothing writes one now: the plan's command line, the only writer, was removed (WORKLOG D84). A week's
role and intent, which the athlete's Claude writes, take its place: where the plan gives a week a role,
[the role card](../week-role-card/README.md) shows first, and a stored note still shows under it.

## Works when

- AC-1: WHEN a week's row stores a note THEN the Calendar's payload carries it as that week's note.
  verified: tests/traen/pages/dashboard/test_today_startup.py::test_a_weeks_stored_note_reaches_the_calendar_payload
