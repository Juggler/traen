---
summary: "CTL, ATL and TSB by day, the past TSB bars coloured by how the last days' load stands against the longer average."
intent: active
built: done
depends_on: [load-forecast]
---

# Load chart

CTL (the 42-day load average) is a blue line and ATL (the 7-day one) a thin red line, through today and on
into the drafted weeks; TSB, their difference, is a bar a day. Each past bar wears its band on one
diverging scale: blue where the last days' load runs below the longer average, red above it, light grey
near it, darker the further out. The edges (+25, +5, −10, −30) are Joe Friel's coaching ranges, not
tested thresholds, and the note says so. A key names each band's range, and the tooltip its words. The
drafted days stay grey, since a forecast is not yet a load. No green and no traffic light: the chart
describes training, not fitness or readiness (WORKLOG D215).

## Works when

- AC-1: WHEN a day is past THEN its TSB bar wears its band's colour, and a drafted day's bar is grey.
  verified: tests/traen/e2e/test_stats_cards.py::test_each_past_tsb_bar_wears_its_band_and_the_drafted_days_are_a_dashed_line
- AC-2: WHEN TSB sits on an edge THEN it falls in the band nearer zero.
  verified: tests/traen/test_honest_estimates.py::test_a_tsb_edge_belongs_to_the_band_nearer_zero_on_the_printed_value
- AC-3: WHEN the chart is served THEN only the history carries a band, and every band is named.
  verified: tests/traen/pages/dashboard/test_stats_load.py::test_only_the_history_carries_a_tsb_band_and_the_plot_names_every_band
