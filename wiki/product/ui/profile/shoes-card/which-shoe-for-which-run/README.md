---
summary: "The Shoes card's table: every kind of run, the shoe traen uses for it, and the athlete's own choice."
intent: active
built: done
depends_on: [shoe-pins]
---

# Which shoe for which run

Folded under its heading, the table opens by itself while a row carries news. A row per kind of run: its
label and its shoe; a tap opens its choice, one at a time: another active shoe, or traen's order. A row says
"Set by you", "Stand-in: you have no active <type>", or "Changed: <shoe> retired" until that shoe is back. A
test row keeps the last test's shoe if the athlete chose or confirmed it, else the athlete picks. Over the
rows the card says once that traen's order is a convention and the athlete's choice wins; with every kind
set, that the athlete set them all, and no row is marked. After an add or a retirement, the rows whose shoe
changed are marked until the card is read again. No word says a shoe is better for a run.

## Works when

- AC-1: WHEN the athlete opens a row and sets it THEN it shows at once, holds after a reload, and goes back to the order.
  verified: tests/traen/e2e/test_shoe_screens.py::test_the_shoes_card_table_pins_a_row_and_goes_back_to_the_order
- AC-2: WHEN a retired shoe is set on a row, or a test row is set THEN the server refuses it with a sentence.
  verified: tests/traen/app/test_rest_shoe_pins.py::test_a_retired_shoe_cannot_be_pinned, tests/traen/app/test_rest_shoe_pins.py::test_a_kind_that_cannot_be_pinned_is_refused_with_a_sentence
- AC-3: WHEN a shoe is retired THEN its rows refill and are marked as changed.
  verified: tests/traen/e2e/test_shoe_screens.py::test_the_shoes_card_table_pins_a_row_and_goes_back_to_the_order
- AC-4: WHEN any line of the table or the offer is shown THEN it holds no banned word and never "rotation".
  verified: tests/traen/test_shoe_wording.py::test_no_served_line_uses_a_banned_word, tests/traen/test_shoe_wording.py::test_no_shoe_screen_uses_a_banned_word
- AC-5: WHEN no row carries news THEN the table is folded, and a press opens it.
  verified: web-tests
