---
summary: "The week's role from the plan, its intent, the hours aimed for and its place in the phase."
intent: active
built: done
depends_on: [training-weeks]
---

# Week role card

Where the plan gives a week a role, a card below the days names it (Step, Hold, Unload, Taper or Off
week), with the plan's line of intent for the week and, as far as the plan says them, the hours the week
aims for and the phase it sits in ("Aimed for 7–8 h · Base 2, week 2 of 5"). The card says what the plan
holds for the week; it never judges the week's sessions against it.

A week the plan gives a role but no sessions is reachable like any planned week, and says that its
sessions are not written yet, or, once it is past, that none were. A note the week's row still stores
shows under the card. A week with no stored row still shows what was recorded in it and the standing
commitments due in it.

## Works when

- AC-1: WHEN a week has a role THEN the Calendar shows its role, intent, hours and phase.
  verified: tests/traen/pages/dashboard/test_today_startup.py::test_the_calendar_carries_roles_and_a_week_that_holds_only_an_item
- AC-2: WHEN a week holds only a role, past the last stored week THEN the Calendar can step to it.
  verified: web-tests
