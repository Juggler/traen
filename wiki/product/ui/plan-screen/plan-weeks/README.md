---
summary: "The weeks of the current phase: each week's role, intent, hours aimed for and sessions drafted."
intent: active
built: done
---

# Weeks of the phase

Each week of the current phase shows its number and dates, its intent, and a line with its role (step,
hold, unload, taper or an off week) or "No role", the hours it aims for and the sessions drafted in it.
This week and the next are named. A week opens on the Calendar, which shows its planned and done
time; the Plan screen does not repeat those numbers.

## Works when

- AC-1: WHEN the current phase holds weeks with and without a role THEN each shows, the ones without as "No role".
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_every_section_on_invented_items
- AC-2: WHEN the athlete opens a week by keyboard THEN the Calendar shows that week.
  verified: tests/traen/e2e/test_screen_floor.py::test_the_plan_screen_meets_the_floor
