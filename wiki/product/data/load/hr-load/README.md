---
summary: "Internal load from heart rate: a run's second figure beside its pace load, or the score where nothing better exists."
intent: active
built: done
depends_on: [threshold-estimation]
---

# Heart-rate load

Heart rate gives an internal load. One hour at the sport's LTHR scores 100. It follows Banister's method on the
sport's observed heart-rate maximum, weighted by recorded sex (its only use; men's weighting when none is
recorded, E-S34). Without an observed maximum above LTHR, an unpublished LTHR variant scores, with men's
weighting for everyone; each load names which (session-stimulus D6).

A recording needs heart rate on 80 % of its timer, or the next measure scores; a missing second is unknown, never
rest. A summary-only activity is scored on Garmin's average heart rate, whose coverage is unknown. Beside a run's
pace load it is the internal load, never summed into fitness. It scores a ride without power or a run without
threshold pace, never a swim or a strength session.

## Works when

- AC-1: WHEN heart rate covers less than 80 % of a run's timer THEN no heart-rate load is computed and the next
  measure scores the run.
  verified: tests/traen/transformers/test_fit_census_shapes.py::TestHrCoverageFloor::test_a_run_at_the_floor_keeps_its_hr_load_and_one_below_it_falls_back
- AC-2: WHEN the sport has no observed heart-rate maximum THEN the LTHR variant scores, and the load names it.
  verified: tests/traen/transformers/test_hr_load_model.py::test_a_run_without_an_observed_hrmax_names_todays_variant
