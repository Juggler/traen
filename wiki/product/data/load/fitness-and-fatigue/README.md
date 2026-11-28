---
summary: "The long and short load curves: 42-day and 7-day weighted averages of daily load, and their balance."
intent: active
built: done
---

# Fitness and fatigue

Each day's load is the sum of the activities on the athlete's own calendar day. Two weighted averages follow it,
in the Performance Management Chart's convention: the chronic load (CTL), with a 42-day time constant, and the
acute load (ATL), with a 7-day one. Their difference is the balance (TSB). Every sport's load goes into one curve;
a read can also draw each sport's curve on its own.

The three numbers describe recent training. None is a measure of fitness, fatigue or readiness, or a prediction
of performance, and every surface that shows them says so. A period still running covers only the days that have
happened. CTL, ATL, TSB and ACWR figures written down before 2026-09-02 came from an older, faster curve and do
not compare with today's; the curve itself is rebuilt on every read.

## Works when

- AC-1: WHEN the curve is built THEN CTL and ATL follow the chart's convention with time constants of 42 and 7
  days.
  verified: tests/traen/analytics/test_load_metrics.py::test_pmc_convention_alpha_is_one_over_tau
- AC-2: WHEN a session starts late in the evening THEN its load counts on the athlete's local day.
  verified: tests/traen/analytics/test_load_athlete_day.py::test_the_load_curve_charges_a_late_session_to_the_athletes_day
