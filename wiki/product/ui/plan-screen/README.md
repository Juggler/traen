---
summary: "The plan above the sessions on one screen: what is due, the season, the weeks, what is in force, gates, changes."
intent: active
built: done
depends_on: [navigation]
---

# Plan screen

The Plan screen shows what the athlete's Claude keeps above the sessions, in this order: what is due
and open, the season, the weeks of the current phase, the rules in force, the open gates, the open
hypotheses and the changes. A section with nothing in it is left out; with nothing at all, the screen
says there is no plan yet.

It shows and decides nothing: no verdict on a gate, a rule or a week. It leaves out what the athlete
said (facts), injury and illness notes, reviews, notes and questions, and closed items, which show
only as changes. Every word is the plan's own, shown as text.

## Works when

- AC-1: WHEN the plan holds every kind the screen shows THEN each section appears, in the order above.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_every_section_on_invented_items
- AC-2: WHEN the plan holds facts, episodes, reviews, notes or asks THEN none of their words reach the screen.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_no_text_of_a_kind_the_screen_leaves_out_reaches_the_page
- AC-3: WHEN another athlete has a plan THEN this athlete's screen shows none of it.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_the_route_serves_the_athletes_own_page
- AC-4: WHEN the screen is opened on a phone THEN nothing scrolls sideways and every control is named and 44 px.
  verified: tests/traen/e2e/test_screen_floor.py::test_the_plan_screen_meets_the_floor
