---
summary: "An index sheet to jump to a card, and Choose and order to pick and sort the cards."
intent: active
built: done
---

# Index and order

Index opens a sheet listing every card under its chapter, and a row goes to its card. In it, Choose and
order lets the athlete pick which cards Stats shows and move them into their own order, by dragging or by
the arrow keys; Reset to the standard order brings the chapters back. The browser keeps the order apart
from the grid's size, so changing one leaves the other. The sheet closes like every sheet (Escape, its
close button, the backdrop) and gives focus back to Index.

Each card has its own address, so a link opens on its card, and a link to a card that is gone opens on
the first.

## Works when

- AC-1: WHEN the athlete picks a card in the index THEN Stats goes to it and the address names it.
  verified: tests/traen/e2e/test_stats_cards.py::test_the_index_lists_the_chapters_and_goes_to_a_card
- AC-2: WHEN a link names a card that no longer exists THEN Stats opens on the first card and the address
  follows.
  verified: tests/traen/e2e/test_stats_cards.py::test_a_link_to_a_card_that_is_gone_lands_on_the_default
- AC-3: WHEN the athlete resets to the standard order THEN the chapters come back and the grid keeps the
  size they chose, through a reload.
  verified: tests/traen/e2e/test_stats_cards.py::test_the_standard_order_again_keeps_the_size
