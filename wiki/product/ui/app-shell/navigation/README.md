---
summary: "Today, Calendar, Plan, Stats and Profile: a bottom bar on a phone, a side bar on a wide screen."
intent: active
built: done
---

# Navigation

Five destinations reach everything: Today, Calendar, Plan, Stats and Profile. Plan shows once the athlete
has a goal, phase, week, gate or rule. On a phone they sit
in a bar along the bottom; on a wider screen, in a bar down the left side. The one selected is marked by weight
and a short bar (a dot on the side bar), not by colour alone. A session, an activity and the activity
list open over the page they came from, and Back, named for it, returns there.

Every screen has its own address, so a reload keeps the athlete where they were, a link can be shared,
and the phone's back button steps back through the app rather than leaving it. Stepping between Stats
cards or between weeks replaces the address instead of adding one, so Back leaves Stats or the week in
one step.

## Works when

- AC-1: WHEN a saved address names a screen that no longer exists THEN the app opens one that does and
  rewrites the address.
  verified: tests/traen/e2e/test_screen_floor.py::test_a_retired_route_lands_on_a_page_that_exists
- AC-2: WHEN the athlete swipes through several Stats cards and presses Back THEN they leave Stats.
- AC-3: WHEN the athlete has no goal, phase, week, gate or rule THEN the bar shows no Plan, and its address still opens it.
  verified: tests/traen/e2e/test_screen_floor.py::test_the_plan_tab_waits_for_a_plan
- AC-4: WHEN the athlete has one, in any status THEN Plan sits between Calendar and Stats.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_any_goal_phase_week_gate_or_rule_shows_the_tab_in_any_status
