---
summary: "Earlier and later weeks, a This week jump, and an address that keeps the week."
intent: active
built: done
---

# Week navigation

Two steps move a week back or on, through every week of the plan (a stored week, or a week the plan
gives a role) and this week, with an empty week filling any gap between them. A step with nowhere to go stays focusable and says why ("Your plan has no
earlier weeks"). Away from this week, a This week button returns to it and moves focus to the week's
heading. A week is named relative to today (This week, Next week, Last week, else its week number) above
its dates.

The shown week is in the address, so a reload or a shared link opens the same week. Stepping replaces the
address rather than adding to it, so Back leaves the Calendar in one step. A week with nothing planned
says so and offers a step to the plan's next week.

## Works when

- AC-1: WHEN the athlete reloads the Calendar on a later week THEN the same week opens.
- AC-2: WHEN the shown week is the plan's first THEN the earlier step says the plan has no earlier weeks
  and moves nowhere.
