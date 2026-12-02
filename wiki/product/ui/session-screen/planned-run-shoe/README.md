---
summary: "A planned run's shoe, named on Today's card and confirmed or changed in one tap on the session page."
intent: active
built: done
depends_on: [shoes-card]
---

# A planned run's shoe

A run still to come names its shoe in a line on Today's card (D161), and shows it as the first row of the
session's kit: the shoe's name and type, Change beside it, and for a pick the athlete has not made, the rule
that chose it ("Easy run → max-cushion shoe") and "Not confirmed" as an amber tag. Confirm turns the tag
into "Confirmed" in place. Change opens the choice: another active shoe, or none. A run with no shoe says
"No shoe yet", a test with none "Pick the shoe you test in." A shoe past the limit set shows its sentence.
The athlete's own choice carries no rule line and is never overwritten. A change shows at once and is
taken back, with the reason, when refused. A run already done shows its shoe on the activity instead.

## Works when

- AC-1: WHEN a run carries a pick the athlete has not made THEN it shows its rule line and "Not confirmed",
  and one tap makes it the athlete's, "Confirmed" in place, Change and the rows under it unmoved.
  verified: tests/traen/e2e/test_shoe_screens.py::test_a_planned_runs_shoe_is_confirmed_changed_and_a_refusal_taken_back
- AC-2: WHEN the server refuses a change THEN the screen takes it back and says why.
  verified: tests/traen/e2e/test_shoe_screens.py::test_a_planned_runs_shoe_is_confirmed_changed_and_a_refusal_taken_back
- AC-3: WHEN a test has no shoe THEN it says "Pick the shoe you test in."
  verified: tests/traen/e2e/test_shoe_screens.py::test_a_test_asks_for_its_shoe_and_an_athletes_pick_has_no_rule_line
- AC-4: WHEN the picked shoe was since retired THEN the run shows no shoe.
  verified: tests/traen/pages/test_shoe_pages.py::test_a_pick_of_a_shoe_since_retired_reads_as_no_shoe
- AC-5: WHEN the athlete owns no shoe of the kind's first type THEN the line names the type picked and calls it
  a stand-in ("Easy run → max-cushion shoe; you have none, so: daily shoe (stand-in)").
  verified: tests/traen/pages/test_shoe_pages.py::test_a_fallback_pick_names_the_shoe_type_it_picked
