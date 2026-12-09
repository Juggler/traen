---
summary: "One planned session: what it asks, how to get ready, and what happened."
intent: active
built: done
---

# Session

The Session screen holds one planned session in the order the athlete needs it: its card (photo, title,
done state, key figures, main set or exercise counts (marked planned once done), intensity profile), then one sheet: the action first from its day on,
how it went once done (the activity at its foot), the steps, the kit, the purpose, the athlete's record,
notes and changes. It reads the same in the wide Calendar's side sheet.

One primary action: Send for a swim's report, logging the sets for strength, else Mark completed; none
once done or while ahead. Every planned number comes from [the plan's](../../plan/README.md) structured
fields, never its prose. A link to a session no longer planned says so and offers the week.

Lists: [FEAT-002, FEAT-004, FEAT-005, FEAT-006, FEAT-008](../../../design-direction/evaluation/feature-inventory.md),
[UX-003, UX-004, UX-005, UX-006, UX-008, UX-017](../../../design-direction/evaluation/ux-requirements.md).

## Works when

- AC-1: WHEN a session's title is short THEN its photo is as tall as the text beside it, down to a floor, and the figures follow with no band.
  verified: tests/traen/e2e/test_screen_floor.py::test_a_short_title_leaves_no_band_under_itself
- AC-2: WHEN the card's one figure has a long caption THEN the figure stays beside the photo.
  verified: tests/traen/e2e/test_screen_floor.py::test_a_long_caption_keeps_the_session_s_figure_beside_the_photo
