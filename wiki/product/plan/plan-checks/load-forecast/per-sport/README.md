---
summary: Each sport's planned load and closing CTL, ATL and TSB per week, summing to the week's.
intent: active
built: done
depends_on: [fitness-and-fatigue]
---

# Per sport

Beside the total, the forecast gives each sport's rows, `other` included: the week's planned load in that
sport, with what it stands on, and its closing CTL, ATL and TSB. Each sport starts from its own recorded
history as the `fitness` table counts it and takes only its own sessions and commitments, by the total's
arithmetic, so the sports' rows sum to the week's within rounding (E-S213). A sport is shown when its history
or its plan holds load. In the week under way, a sport's planned load is what is still to come. Strength holds the rehab and mobility sessions planned as strength; a swim's load is
its flat rate. No TSB band is named per sport: the bands were set for the total (WORKLOG D227).

## Works when

- AC-1: WHEN sessions and commitments of several sports are planned THEN each sport's rows, `other` included,
  sum to the week's planned load and closing CTL, ATL and TSB.
  verified: tests/traen/analytics/forecast/test_projection.py::test_each_sports_rows_sum_to_the_weeks_other_included
- AC-2: WHEN the forecast is read THEN each sport starts from its own column of the `fitness` table on today.
  verified: tests/traen/app/test_training_forecast_dated.py::test_each_sport_starts_from_its_row_of_the_fitness_table_on_the_anchor_date
- AC-3: WHEN other sports are planned beside a run THEN the run's rows are what the run alone would give.
  verified: tests/traen/analytics/forecast/test_projection.py::test_a_sports_curve_is_the_totals_arithmetic_on_its_own_load
- AC-4: WHEN a rehab session is planned as strength THEN its load is in the strength row, and the label says so.
  verified: tests/traen/analytics/forecast/test_projection.py::test_the_strength_row_holds_rehab_and_says_so
