---
summary: Monotony and strain, given as descriptions, never as verdicts; no ratio against a baseline.
intent: active
built: done
depends_on: [fitness-and-fatigue]
---

# Load descriptors

Two numbers describe how a week's load is spread:

- **Monotony**: Foster's measure of how evenly a week's load is spread over its seven days.
- **Strain**: the week's load multiplied by its monotony, unrounded; only the shown values are rounded.

Each is published with its definition and no cut-off: neither has a validated safe band or threshold, so
neither is read as good or bad, on a screen or in a tool. Only an ended week has them. No tool prints a
ratio against a baseline: no acute-to-chronic ratio and no change against the week or period before,
since neither predicts injury and a printed ratio invites a threshold (WORKLOG D227). The loads
themselves stand side by side.

## Works when

- AC-1: WHEN the newest period is still running THEN its note says what it covers and that it has no
  monotony or strain.
  verified: tests/traen/analytics/test_load_open_periods.py::test_the_open_period_says_what_it_covers
- AC-2: WHEN a week is read midweek, or rows are months or days THEN there is no monotony or strain.
  verified: tests/traen/analytics/test_load_open_periods.py::test_a_running_week_has_no_monotony_or_strain, tests/traen/analytics/test_load_open_periods.py::test_monotony_is_the_elapsed_weeks_mean_over_its_population_sd
- AC-3: WHEN the plan audit, training_load or training_forecast answers THEN no ratio against a baseline is
  in it.
  verified: audit-no-acwr, tests/traen/app/test_load_forecast_part_weeks.py::test_no_load_tool_answers_with_a_ratio_field
- AC-4: WHEN rows are days, weeks or months THEN none carries a change or a ratio column.
  verified: tests/traen/analytics/test_load_open_periods.py::test_no_row_prints_a_change_or_a_ratio_against_a_baseline
- AC-5: WHEN one week's daily loads are read as executed rows, as the overview's week or as a planned week THEN
  each read gives the same monotony and strain, strain on the unrounded monotony.
  verified: tests/traen/analytics/test_monotony_strain.py::test_the_rule_is_unrounded, tests/traen/analytics/test_monotony_strain.py::test_the_planned_week_reads_the_rule, tests/traen/analytics/test_monotony_strain.py::test_the_executed_rows_and_the_overview_read_the_same_week_alike
