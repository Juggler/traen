---
summary: "CTL, ATL, TSB, monotony and strain per period, with how much of the load is measured."
intent: active
built: done
depends_on: [fitness-and-fatigue, load-descriptors]
---

# training_load

Claude reads this for the trend of training load. Per day, week or month over a look-back of up to two
years, newest first, it returns the load, CTL, ATL and TSB, and for ended weeks monotony and strain, as a
table with their definitions; no ratio against a baseline (WORKLOG D227). Narrowed to some sports, every
column is theirs alone, and each sport's own values are added.

The newest period is usually still running and is marked so, with how much of it is in. The mix of what
the load was scored from, notes, and each sport's load anchors with what the load does with each say how
much is measured: a stale anchor that still scores says so, and a sport with no anchor says its load
comes from duration. The outputs are context, never readiness thresholds on their own.

## Works when

- AC-1: WHEN the newest period is still running THEN its row says so and how many of its days are in.
- AC-2: WHEN part of the load comes from duration alone THEN the read says so in words.
- AC-3: WHEN the read is narrowed to sports THEN the rows' CTL, ATL and TSB are over those sports' load.
  verified: tests/traen/analytics/test_load_per_sport.py::test_a_filtered_table_carries_that_sports_own_curve
- AC-4: WHEN the week holding today is read, on its Sunday too, THEN it has no monotony or strain, as in
  athlete_overview's weekly table.
  verified: tests/traen/analytics/test_load_open_periods.py::test_read_on_its_sunday_the_week_is_still_running, tests/traen/analytics/overview/test_one_fitness_number.py::test_on_a_sunday_neither_prints_monotony_for_the_week_holding_today
