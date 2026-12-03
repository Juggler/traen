---
summary: "The Shoes card's table: every kind of run, the shoe traen uses for it, and the athlete's own choice."
intent: active
built: done
depends_on: [shoe-pins]
---

# Which shoe for which run

A row per kind of run: its label and its shoe. A tap opens that row's choice, one at a time, to set another
active shoe or go back to traen's order. A row the athlete set says "Set by you";
a shoe of a later type says "Stand-in: you have no active <type>"; a row whose set shoe was retired says
"Changed: <shoe> retired" until that shoe is brought back. A test row says it keeps the last test's shoe if the
athlete chose or confirmed it, else the athlete picks, with no control. The card says once that
traen's order is a convention and the athlete's choice always wins, or, with every kind set, that the athlete
set them all, and then marks no row. After a shoe is added or retired, the rows whose shoe changed are marked
until the card is read again. No word on it says a shoe is better for a run.

## Works when

- AC-1: WHEN the athlete opens a row and sets it THEN it shows at once, holds after a reload, and goes back to the order.
  verified: tests/traen/e2e/test_shoe_screens.py::test_the_shoes_card_table_pins_a_row_and_goes_back_to_the_order
- AC-2: WHEN a retired shoe is set on a row, or a test row is set THEN the server refuses it with a sentence.
  verified: tests/traen/app/test_rest_shoe_pins.py::test_a_retired_shoe_cannot_be_pinned, tests/traen/app/test_rest_shoe_pins.py::test_a_kind_that_cannot_be_pinned_is_refused_with_a_sentence
- AC-3: WHEN a shoe is retired THEN its rows refill and are marked as changed.
  verified: tests/traen/e2e/test_shoe_screens.py::test_the_shoes_card_table_pins_a_row_and_goes_back_to_the_order
- AC-4: WHEN any line of the table or the offer is shown THEN it holds no banned word and never "rotation".
  verified: tests/traen/test_shoe_wording.py::test_no_served_line_uses_a_banned_word, tests/traen/test_shoe_wording.py::test_no_shoe_screen_uses_a_banned_word
