---
summary: "The season: phases and goals on one line with today marked; the current phase with its purpose."
intent: active
built: done
---

# Season

A line across the season shows each phase as a bar, the current one in orange and marked "Now" in
words, today as a mark, and each goal as a triangle (filled for an A goal). Under it, the phases in
date order, the current one with its dates, its length in weeks and its purpose; then the planned
goals by day, each with its priority, its day, its target and the measures it names, as they were
when it was written and, for a threshold, today.

## Works when

- AC-1: WHEN phases and goals are set THEN each shows on the line and in the list, a withdrawn one not at all.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_every_section_on_invented_items
- AC-2: WHEN a goal names a threshold THEN today's value is the threshold pipeline's own.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_a_threshold_reads_today_through_the_pipeline
