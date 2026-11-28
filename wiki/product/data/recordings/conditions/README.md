---
summary: The temperature and weather of an outdoor session, described, never adjusted for.
intent: active
built: done
---

# Conditions

An outdoor session carries the weather Garmin returns for it: temperature, a feels-like figure, dew
point, humidity, wind speed and gusts, and a description. The conditions Claude reads leave out wind
direction, since without the route it cannot say headwind; the activity screen shows it. The feels-like
figure is a wind-chill reading, not a heat index.

When there is no weather, the session says why: it was indoors, virtual or in a pool; it had no
position; the lookup came back empty; or it is a self-report, which is never looked up. A threshold
test's repeats report the span of their temperatures and how many carried one.

Nothing is adjusted, corrected or explained by the weather. Not because its effect is small: heat
raises what a pace costs, but uncontrolled sessions cannot size it.

## Open questions

- Should the activity screen leave out the wind's direction too?

## Works when

- AC-1: WHEN a session is a virtual ride THEN it carries no outdoor weather, even with a position.
  verified: tests/traen/analytics/test_environment.py::test_a_virtual_ride_is_not_outdoor_even_though_it_has_a_position
- AC-2: WHEN a self-report has no weather THEN it is not counted as a missed observation.
  verified: tests/traen/analytics/test_environment.py::test_a_manual_self_report_is_no_lookup_and_is_not_a_miss
- AC-3: WHEN a session's conditions are read THEN wind direction is left out and wind speed kept.
  verified: tests/traen/analytics/test_environment.py::test_wind_DIRECTION_is_dropped_but_wind_SPEED_is_kept
