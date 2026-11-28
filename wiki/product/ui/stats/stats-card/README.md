---
summary: "A title, one number, up to two rows of chips and a row of ranges, the plot, one factual sentence."
intent: active
built: done
---

# Card format

Every card reads in one order and holds little: its question as the title; one number with its unit and
caption; at most two rows of chips, each one way of choosing (a sport, a measure); a row of ranges (3m,
6m, 1y, 2y) as far back as the data reaches; the plot; one factual sentence with a number, answering the
title; and a note only where the card needs one. The chips choose, and the number, plot and sentence
follow. A chip the other row rules out stays where it is, struck through and inert, and says why, so no
row moves. A card with nothing to plot puts its sentence in the plot's place. The full rules are
[the Stats card](../../../../ui-ux.md#the-stats-card).

## Works when

- AC-1: WHEN the other row rules a chip out THEN it stays in place, takes no press, and the row does not
  move.
  verified: tests/traen/e2e/test_stats_cards.py::test_a_chip_the_others_rule_out_stays_put_and_does_nothing
- AC-2: WHEN the data does not reach back to a range THEN that range is not offered.
  verified: tests/traen/e2e/test_stats_cards.py::test_a_range_the_data_does_not_reach_is_left_out
- AC-3: WHEN the athlete chooses a range THEN the number's caption and the plot follow it, and the choice
  outlives a trip to another card.
  verified: tests/traen/e2e/test_stats_cards.py::test_a_range_chooses_the_words_and_how_far_the_plot_reaches
