---
summary: "18 cards in four chapters on how training is going: swiped on a phone, a grid on a wider screen."
intent: active
built: done
---

# Stats

Stats answers how training is going, one question per card, in four chapters: Training, Progress, Body
and Years. Each card reads the same numbers the athlete's Claude reads through the tools, except
Efficiency (see [Progress](stats-progress/README.md)), so the two never give two answers, and [Data](../../data/README.md) computes them all.

The charts keep [the chart rules](../../../ui-ux.md#charts): the planned future on the same axis as the
past and nothing past the drafted weeks, no verdict the data cannot carry, one highlight per chart,
status never by colour alone, and no invented data. No block, race or target of the season plan is on any
card: the season is on the Plan screen (WORKLOG D121). No card has a photo.

Lists: [FEAT-002, FEAT-008](../../../design-direction/evaluation/feature-inventory.md),
[UX-003, UX-004, UX-005, UX-011, UX-016, UX-017](../../../design-direction/evaluation/ux-requirements.md).

## Open questions

- A chart's readout of a point works by pointer only, except on the four charts whose bars open a page
  ([Training](stats-training/README.md)), where the arrow keys move along the weeks. Should the others
  read by keyboard too?
- No real phone has seen the cards yet. Who checks them on one, and when?

## Works when

- AC-1: WHEN a screen's numbers are built THEN no block, goal race, target or exit criterion of the
  season plan is read.
  verified: season-row-dormant, tests/traen/pages/dashboard/test_stats_cards.py::test_no_payload_carries_the_season_plan
- AC-2: WHEN the athlete has no data yet THEN every card is there, its sentence in the plot's place, with
  no figure, chips or ranges.
  verified: tests/traen/e2e/test_stats_cards.py::test_an_empty_athlete_has_the_cards_each_saying_why
- AC-3: WHEN Stats is shown on a phone or a wide screen THEN no card shows a photo.
  verified: tests/traen/e2e/test_screen_floor.py::test_no_stats_card_shows_a_photo
