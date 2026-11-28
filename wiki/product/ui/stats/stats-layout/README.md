---
summary: "One card per screen on a phone, full screen held sideways; above 720 px a grid, sized Small to Large."
intent: active
built: done
---

# Reel and grid

A phone swipes the cards one at a time, and each fits one screen with the page not scrolling: the plot
takes what the card's words leave. Held sideways, the plot fills the screen alone, without chips, and
turned back the same choices hold.

Wider than 720 px the same cards lay out in a grid under their chapters' headings, with a size control
beside [the index](../stats-index/README.md). Small fits as many columns as the window has room for, Medium at most two and Large
one; each size draws its plots taller while the text keeps its size. The browser keeps the size. Neither
the phone's reel nor the sideways view has the control. Sizes and heights are in
[the Stats card](../../../../ui-ux.md#the-stats-card).

## Works when

- AC-1: WHEN any card, chip or range shows on a 390 × 844 phone THEN nothing scrolls the page and every
  control is a 44 px target.
  verified: tests/traen/e2e/test_stats_cards.py::test_every_card_chip_and_range_fits_a_phone
- AC-2: WHEN the athlete picks a size THEN the grid's columns and plot heights follow, and a reload keeps
  it.
  verified: tests/traen/e2e/test_stats_cards.py::test_the_size_control_sets_the_columns_and_the_plots_and_the_browser_keeps_it
- AC-3: WHEN a phone turns sideways and back THEN the plot fills the screen without chips, and the same
  chips and range are chosen after.
  verified: tests/traen/e2e/test_stats_cards.py::test_a_phone_turned_sideways_hides_the_chips_and_keeps_the_choice
