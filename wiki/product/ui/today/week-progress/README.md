---
summary: "The week's role, planned and trained time, the day strip, and the week's intent."
intent: active
built: done
---

# This week

The "This week" card tells the athlete how the week stands. Its head is one line: the title, the week's
role from the plan (Step, Hold, Unload, Taper or Off week) and a meter of the sessions done as planned.
Under it stand planned and trained time (all training done, the unplanned too). A session with no minutes is named beside the planned time ("plus 1
untimed"); a week with no sessions yet says "No planned time" and the hours it aims for. The strip draws a
bar per day, as tall as its time; today is its letter in the accent, and a day partly done fills from
its foot by its done time. The legend names its colours and counts the key sessions. Last comes the plan's intent for the week,
on two lines with More for the rest. [The Calendar](../../calendar/week-view/README.md) counts the week the
same way.

## Works when

- AC-1: WHEN Today and the Calendar show the same week THEN both show the same planned and trained time.
- AC-2: WHEN a planned session has no minutes THEN the planned time names it as untimed.
- AC-3: WHEN the plan gives the present week a role THEN the card shows its role and its intent.
  verified: tests/traen/pages/dashboard/test_today_startup.py::test_todays_week_carries_its_role_intent_hours_and_phase, web-tests
- AC-4: WHEN a phone 375 px wide or wider shows the week THEN its title, role and meter stand on one line.
  verified: tests/traen/e2e/test_today_screen.py::test_the_week_head_and_the_check_in_scale_fit_a_phone
- AC-5: WHEN a day is partly done THEN its bar shows the done time from its foot and the time to do above, and says both.
  verified: web-tests
