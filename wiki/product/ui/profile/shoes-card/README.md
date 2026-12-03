---
summary: "The athlete's running shoes: how far each has run, its limit, and the runs with no shoe."
intent: active
built: done
---

# Shoes

The Shoes card lists each active shoe with its type, its distance in whole km, its runs, the runs that
carried no distance and its limit, and once it is reached the sentence "<shoe> has reached <n> km, the
limit you set." in its place. Retired
ones sit apart, folded. The athlete adds a shoe (name, one of seven types with its one line, the distance
it has already run, and a warn-at that starts empty because traen suggests no number). A shoe's row opens its
edit, which also marks it first choice of its type or retires it, to bring back later. No shoe is deleted. Below the list:
the km in runs with no shoe, with those runs one tap away to put a shoe on each, and the self-reports kept
beside a recording that may count a run twice. Then which shoe traen uses for each kind of run (its own
page).

## Works when

- AC-1: WHEN the athlete adds a shoe THEN warn-at is empty unless filled, and no control deletes a shoe.
  verified: tests/traen/e2e/test_shoe_screens.py::test_the_shoes_card_adds_retires_and_shoes_the_runs_with_none
- AC-2: WHEN a shoe reaches the limit set THEN the card shows the server's sentence exactly.
  verified: tests/traen/pages/test_shoe_pages.py::test_the_snapshot_carries_every_shoe_and_each_types_line
- AC-3: WHEN the athlete opens the runs with no shoe THEN their distances add up to the km shown.
  verified: tests/traen/pages/test_shoe_pages.py::test_the_runs_with_no_shoe_add_up_to_the_kilometres_with_no_shoe
- AC-4: WHEN a self-report is kept beside its recording THEN it is not listed as a run with no shoe.
  verified: tests/traen/pages/test_shoe_pages.py::test_a_kept_self_report_is_not_listed_as_a_run_with_no_shoe
- AC-5: WHEN the athlete taps a shoe's row THEN its edit opens there, with its first choice and Retire, and no other button stands on the row.
  verified: web-tests
