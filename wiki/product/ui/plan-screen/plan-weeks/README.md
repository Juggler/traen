---
summary: "The weeks of the current phase: each week's role, intent, hours aimed for and sessions drafted."
intent: active
built: done
---

# Weeks of the phase

Each week of the current phase is named as the Calendar names it (Last week, This week, Next week,
Week 51), its days beside the name and its role (step, hold, unload, taper or an off week) or "No role"
at the line's end; then its intent, the hours it aims for and the sessions drafted in it. A week opens on the Calendar, which shows its planned and done
time; the Plan screen does not repeat those numbers.

## Works when

- AC-1: WHEN the current phase holds weeks with and without a role THEN each shows, the ones without as "No role".
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_every_section_on_invented_items
- AC-2: WHEN the athlete opens a week by keyboard THEN the Calendar shows that week.
  verified: tests/traen/e2e/test_screen_floor.py::test_the_plan_screen_meets_the_floor
- AC-3: WHEN a week shows THEN its name is the Calendar's, with its days beside it.
  verified: web-tests
