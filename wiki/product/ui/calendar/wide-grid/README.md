---
summary: "On a wide screen, four weeks as rows of days beside each week's figures; a session opens in a side sheet."
intent: active
built: done
depends_on: [session-screen]
---

# Wide grid

From 1360 px wide the Calendar shows four weeks as rows of seven days, the week before the shown one
first, each beside its week's figures (WORKLOG D220). Narrower screens keep the
[one-week column](../week-view/README.md).

Each day holds its sessions as tiles (time, distance, TSS, Key; once done, what was done), then the
unclaimed activities and standing commitments, each with its state in a word and a mark. Days ill are
a band under the dates. The week's column gives trained and planned time and load, sessions done, days
ill, and CTL, ATL and TSB at its end with the band's words; a week ahead shows the forecast, unbanded.
Every figure is Stats' for that week. Steps move four weeks; the address keeps the shown week. A tile
opens [its session](../../session-screen/README.md) in a sheet from the right; closing it returns to
the tile.

## Works when

- AC-1: WHEN the screen is 1360 to 3440 px wide THEN the grid fits with no sideways scroll and every
  figure whole.
  verified: tests/traen/e2e/test_calendar_grid.py::test_the_grid_fits_every_wide_screen_with_its_figures_whole
- AC-2: WHEN a tile is opened and the sheet closed with Escape THEN the focus is back on the tile.
  verified: tests/traen/e2e/test_calendar_grid.py::test_a_tile_opens_the_side_sheet_and_escape_gives_the_focus_back
- AC-3: WHEN the screen is narrower than 1360 px THEN the Calendar is one column and a row opens its page.
  verified: tests/traen/e2e/test_calendar_grid.py::test_below_1360_the_calendar_is_one_column_and_a_row_opens_its_page
- AC-4: WHEN a week holds today THEN its planned and trained figures equal Stats' Weekly volume.
  verified: tests/traen/pages/dashboard/test_calendar_grid.py::test_this_weeks_figures_are_what_weekly_volume_shows_for_it
- AC-5: WHEN a week is ahead and drafted THEN its load is the projection at its Sunday with no band.
  verified: tests/traen/pages/dashboard/test_calendar_grid.py::test_a_drafted_weeks_load_is_the_projection_at_its_sunday_with_no_band
- AC-6: WHEN a week holds days ill THEN they come as bands within it, never past today.
  verified: tests/traen/pages/dashboard/test_calendar_grid.py::test_a_weeks_days_ill_are_bands_within_it_never_past_today
