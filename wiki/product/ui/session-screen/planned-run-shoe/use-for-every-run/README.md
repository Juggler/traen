---
summary: "After the athlete changes a planned run's shoe, one tap uses that shoe for every run of its kind."
intent: active
built: done
depends_on: [shoe-pins]
---

# Use this shoe for every such run

When the athlete changes a planned run's shoe on the session page, and the run has a kind that is
not a test and the new shoe is not already the one traen uses for that kind, the screen offers "Use <shoe>
for every <kind> run". One tap sets it for the kind, and the card's table shows it as set by you; ignored,
only that run changes. The kind is the one read for the run, kept when the athlete confirms or changes the
shoe. A run whose kind was never read gets no offer.

## Works when

- AC-1: WHEN the athlete changes a job-picked run's shoe THEN the answer offers its kind, and one tap pins it.
  verified: tests/traen/e2e/test_shoe_screens.py::test_the_offer_after_a_change_pins_the_kind_on_the_session_page, tests/traen/app/test_rest_shoe_pins.py::test_changing_a_job_picked_run_offers_its_kind_and_keeps_it
- AC-2: WHEN the chosen shoe is the table's own, or none THEN there is no offer.
  verified: tests/traen/app/test_rest_shoe_pins.py::test_no_offer_when_the_chosen_shoe_is_the_tables_or_none
- AC-3: WHEN the run has no kind, or is a test THEN there is no offer.
  verified: tests/traen/app/test_rest_shoe_pins.py::test_no_offer_on_a_run_with_no_kind_or_a_test
- AC-4: WHEN the athlete confirms or changes the shoe THEN the run keeps its kind.
  verified: tests/traen/test_shoe_pins.py::test_the_kind_survives_a_confirm_and_a_change
