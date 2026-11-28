---
summary: "The brief's drift part: what a plan write would settle, one finding a line, in words."
intent: active
built: done
---

# Brief drift

The brief lists what a plan write would settle: gaps in the phases and weeks, items written before
their goal's or phase's dates moved, a threshold or test that moved under an item's measure, and loose
ends. Each finding is one line in words, its kind first; the first ten print and the rest are counted
per kind, fewer when the brief is cut. The authoring contract's "Drift" says once what each kind means
and what resolves it.

A loose end is something a write resolves: a link to a closed item, an item written twice (the same
title, question, claim, quote or site as another of its kind), or a hypothesis or episode with no day
to check it. Texts that repeat by design, and "not stated" where no write settles it, are none.

## Works when

- AC-1: WHEN the plan has drift THEN each finding is a line in words, its kind first, the first ten
  printed and the rest counted per kind.
  verified: tests/traen/plan_items/test_brief.py::test_the_drift_list_prints_its_first_findings_by_kind_and_counts_the_rest, tests/traen/plan_items/test_brief.py::test_the_drift_list_cut_down_keeps_its_first_findings_in_words_and_counts_the_rest
- AC-2: WHEN items share a text by design or say "not stated" where no write settles it THEN no loose
  end is listed.
  verified: tests/traen/plan_items/test_brief.py::test_stock_texts_and_silences_no_write_settles_are_no_loose_end
- AC-3: WHEN an item is written twice, links a closed item or has no day to check it THEN it is a loose end.
  verified: tests/traen/plan_items/test_brief.py::test_an_item_written_twice_and_a_check_never_due_are_loose_ends, tests/traen/plan_items/test_brief.py::test_every_kind_of_drift_is_listed_or_counted
