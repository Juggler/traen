---
summary: "What is due: overdue, today and the next 14 days; the plan's gaps; the check-ins waiting."
intent: active
built: done
---

# Due and open

The first section lists each open gate, hypothesis check, rule review, goal and injury or illness
check that is overdue, due today or due within 14 days, oldest first, each with its state in words
("5 days overdue", "Today", "In 8 days"). An injury or illness check is named by its type alone.

Then the plan's gaps: a coming week of the current phase with no role, a goal no phase covers, and
days between two phases. Last, the day's check-ins still to answer, counted from Today's own read,
with a way to Today. The same rules decide what the opening read for the athlete's Claude lists.

## Works when

- AC-1: WHEN an item falls due on or before today, or within 14 days THEN it is listed as the opening read lists it.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_the_due_and_gap_rules_equal_the_briefs
- AC-2: WHEN a due line shows THEN its state is said in words, not only by colour.
  verified: web-tests
