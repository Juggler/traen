---
summary: "Rules in force, open gates with their measures, open hypotheses."
intent: active
built: done
---

# In force, gates and hypotheses

Each rule in force shows its title, whether it is a restriction or a plan rule, who set it, its
sports, its phase, what lifts it and its review day or "Standing". A lifted or superseded rule is not
shown.

Each open gate shows its title, check day and check in two lines, and opens to its whole check, what
follows if it passes and if not, and the measures it names: their values when it was written and, for a
threshold, today. A gate in Due and open is open from the start. Each open hypothesis shows its claim,
its check day and what would change it.

## Works when

- AC-1: WHEN rules, gates and hypotheses are open and closed THEN only the open ones show.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_every_section_on_invented_items
- AC-2: WHEN a gate is in Due and open THEN it shows open, what follows and its measures in view.
  verified: tests/traen/e2e/test_screen_floor.py::test_the_plan_screen_meets_the_floor
