---
summary: "The athlete's pins: one shoe for every run of a kind, ahead of traen's order."
intent: active
built: done
---

# Shoe pins

The athlete can say "this shoe for every run of that kind". A pin wins over the order while its shoe is
active, and may name any active shoe, an other shoe included; a test cannot be pinned, since it keeps the
shoe of the last test. Setting another shoe or going back to the order ends a pin; retiring its shoe ends
it for good, and bringing the shoe back revives nothing. A pin is never deleted. The card's table and the
pick a planned run gets come from the same rule. Changing a pin re-picks only the picks the athlete has not
confirmed, of runs not yet done, with no model call; a confirmed pick, the athlete's own, and a done run and
its kilometres stay. A pick that came from a pin says the kind and "set by you".

## Works when

- AC-1: WHEN a kind is pinned THEN its runs and its table row get the pinned shoe, an other shoe included.
  verified: tests/traen/test_shoe_pins.py::test_a_pin_wins_over_the_order, tests/traen/test_shoe_pins.py::test_a_pin_changes_both_the_table_and_the_sweeps_pick
- AC-2: WHEN a test is pinned THEN it is refused.
  verified: tests/traen/test_shoe_pins.py::test_test_cannot_be_pinned
- AC-3: WHEN a pinned shoe is retired THEN its pins end, the row refills, and bringing it back revives none.
  verified: tests/traen/test_shoe_pins.py::test_retiring_a_shoe_ends_its_pins_and_bringing_it_back_revives_nothing
- AC-4: WHEN a pin is set, replaced or removed THEN only unconfirmed picks of runs to come change, with no call.
  verified: tests/traen/test_shoe_pins.py::test_setting_replacing_and_removing_a_pin_remakes_only_unconfirmed_job_picks, tests/traen/test_shoe_pins.py::test_a_run_done_before_a_pin_keeps_its_job_picked_shoe_and_its_kilometres
- AC-5: WHEN a pick came from a pin THEN its line says the kind and "set by you", never "you have none".
  verified: tests/traen/test_shoe_pins.py::test_a_pick_from_a_pin_has_the_set_by_you_line_and_never_you_have_none
