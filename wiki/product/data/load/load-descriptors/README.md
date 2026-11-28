---
summary: Load change, ACWR, monotony and strain, given as descriptions, never as verdicts.
intent: active
built: done
depends_on: [fitness-and-fatigue]
---

# Load descriptors

Four numbers describe how load is changing, per period (a week or a month):

- **Load change**: the period's load against the one before, in per cent; not the PMC ramp rate.
- **ACWR**: acute load over chronic load on the period's last day.
- **Monotony**: Foster's measure of how evenly a week's load is spread over its seven days.
- **Strain**: the week's load multiplied by its monotony, unrounded; only the shown values are rounded.

Each is published with its definition and no cut-off: none has a validated safe band or threshold, so none is
read as good or bad, on a screen or in a tool. The plan audit uses no ACWR: the ratio lacks causal support. A
day, a running period and one after an empty period have no load change; only an ended week has monotony and
strain.

## Works when

- AC-1: WHEN the newest period is still running THEN it has no load change, and a note says why.
  verified: tests/traen/analytics/test_load_open_periods.py::test_the_open_period_has_no_ramp_against_a_whole_one
- AC-2: WHEN a week is read midweek, or rows are months or days THEN there is no monotony or strain.
  verified: tests/traen/analytics/test_load_open_periods.py::test_a_running_week_has_no_monotony_or_strain, tests/traen/analytics/test_load_open_periods.py::test_monotony_is_the_elapsed_weeks_mean_over_its_population_sd
- AC-3: WHEN the plan audit reads a plan THEN it computes no ACWR.
  verified: audit-no-acwr
- AC-4: WHEN rows are days, or the period before is empty THEN there is no load change.
  verified: tests/traen/analytics/test_load_open_periods.py::test_a_day_row_has_no_load_change_and_an_empty_week_before_gives_none
- AC-5: WHEN one week's daily loads are read as executed rows, as the overview's week or as a planned week THEN
  each read gives the same monotony and strain, strain on the unrounded monotony.
  verified: tests/traen/analytics/test_monotony_strain.py::test_the_rule_is_unrounded, tests/traen/analytics/test_monotony_strain.py::test_the_planned_week_reads_the_rule, tests/traen/analytics/test_monotony_strain.py::test_the_executed_rows_and_the_overview_read_the_same_week_alike
