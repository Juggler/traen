---
summary: "Every change to the plan above the sessions, newest first, with who, why, and before and after."
intent: active
built: done
---

# Changes

Each change to a goal, phase, week, gate, rule or hypothesis shows its day, who made it (named as on a
session's changes: "Your Claude" for the athlete's own Claude, "By hand" for a person at the command
line, else "Other source") and whether it added or withdrew the item, the item, the reason in two lines
and the fields it changed; opened, the whole reason and each field's value before (struck through and
said as "before") and after. The ids Claude cites read in words: a session or a shown item by its name,
any other item by its kind alone. Ten show; "All changes" shows up to fifty, and the total.

## Works when

- AC-1: WHEN a week's role changes THEN the change shows the role before and after, and the reason.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_every_section_on_invented_items
- AC-2: WHEN there are more than fifty changes THEN fifty are carried and the total is counted.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_the_changes_carry_fifty_and_count_the_rest
- AC-3: WHEN a change was stored by a known author THEN it reads the label a session's changes give that
  author, and an author the screen cannot name reads "Other source".
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_each_stored_author_reads_as_a_sessions_changes_name_it
- AC-4: WHEN a reason or a value cites the store's ids THEN a citation in brackets goes and each other id
  reads as what it names, a note, fact, review, question or injury note by its kind alone.
  verified: tests/traen/pages/dashboard/test_plan_page.py::test_a_changes_reason_names_what_it_cites_in_words, tests/traen/pages/test_cited.py::test_a_reasons_ids_read_as_words
- AC-5: WHEN a change named fields THEN its row names them and opens to each before and after.
  verified: tests/traen/e2e/test_screen_floor.py::test_the_plan_screen_meets_the_floor
