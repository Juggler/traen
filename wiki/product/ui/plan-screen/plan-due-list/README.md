---
summary: "The check-ins waiting, then what is due: overdue, today and the next 14 days; the plan's gaps in one line."
intent: active
built: done
---

# Due and open

The first section opens on the day's check-ins still to answer, counted from Today's own read, with a
way to Today: the one thing the athlete does here. Then each open gate, hypothesis check, rule review,
goal and injury or illness check that is overdue, due today or due within 14 days, oldest first, each
with its state as a word ("5 days overdue", "Today", "In 8 days"); a gate, rule or hypothesis line
takes the athlete to it below, opened. An injury or illness check is named by its type alone.

Last, the plan's gaps fold into one line ("3 gaps in the plan") that Show opens: a coming week of the
current phase with no role, a goal no phase covers, and days between two phases. The same rules decide
what the opening read for the athlete's Claude lists.

## Works when

- AC-1: WHEN an item falls due on or before today, or within 14 days THEN it is listed as the opening read lists it.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_the_due_and_gap_rules_equal_the_briefs
- AC-2: WHEN a due line shows THEN its state is said in words, not only by colour.
  verified: web-tests
- AC-3: WHEN the athlete taps a due gate's line THEN its gate shows open, in view and focused.
  verified: tests/traen/e2e/test_screen_floor.py::test_the_plan_screen_meets_the_floor
