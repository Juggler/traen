---
summary: "On a wide screen, four weeks as rows of days beside each week's figures; a session opens in a side sheet."
intent: active
built: done
depends_on: [session-screen]
---

# Wide grid

From 1360 px wide the Calendar shows four weeks at once, the week before the shown one first, as rows of
seven days beside a column for each week, the way a training calendar on a desktop reads (WORKLOG
D220). Narrower screens, a tablet's and a small laptop's included, keep the one-week column, and a row
opens [its session](../../session-screen/README.md) on its own page.

Each day holds its sessions as tiles (time, distance, load in TSS and Key; once done, what was done;
a partial or modified one also the plan's time), then the activities no session claimed and the
standing commitments, each saying its state in a word and a mark as the phone's rows do. The week's
column gives its trained and planned time and load, its sessions done, and CTL, ATL and TSB at its end
with the band's words beside its colour; a week ahead shows the forecast's values, unbanded. Every
figure there is the one Stats shows for the same week. Two steps move four weeks at a time, and the
address keeps the shown week.

A tile opens its session in a sheet from the right, over the grid; closing it returns to the tile.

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
