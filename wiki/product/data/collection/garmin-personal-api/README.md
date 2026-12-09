---
summary: "Reads Garmin through the athlete's own Personal API key; a side-by-side check decides the switch."
intent: active
built: partial
depends_on: [garmin-login, garmin-sync]
---

# Garmin Personal API

Garmin's official Personal API gives each Garmin Connect user their own data with a key they create. The
pull reads the same activities, recordings and wellness through it, in the same form, so nothing after
the fetch changes. It has no activity weather and no Endurance Score: the first reads as unknown, the
second as not in the source, and readings already stored stay.

Until the switch (WORKLOG D219), a stored key only feeds a check each scheduled sync runs: the last two
weeks read through the key against what the old sign-in stored, reported as counts and field names. Once
it is clean the pull reads through the key.

## Open questions

- The official listing has no device id (first check, 2026-12-09); is the recording file's serial
  number that id, so it can fill it?

## Works when

- AC-1: WHEN a wellness day is read through the key THEN the same extractors give the same rows.
  verified: tests/traen/garmin/test_personal_api.py::test_a_wellness_day_reads_through_the_same_extractors
- AC-2: WHEN the two routes agree but for weather and Endurance Score, with something compared THEN the
  check is clean.
  verified: tests/traen/garmin/test_compare.py::test_agreeing_routes_are_clean_but_for_what_the_personal_api_lacks, tests/traen/garmin/test_compare.py::test_a_run_that_compared_nothing_is_not_clean
- AC-3: WHEN they differ THEN the check names the fields, never a value.
  verified: tests/traen/garmin/test_compare.py::test_a_difference_is_named_by_field_never_by_value
- AC-4: WHEN the route is live and a key is stored THEN the pull reads through it and rotates no token.
  verified: tests/traen/garmin/test_sync.py::test_a_live_route_pulls_through_the_key_and_writes_no_token
- AC-5: WHEN Garmin refuses the key on the live route THEN the pull fails as a failed sign-in.
  verified: tests/traen/garmin/test_sync.py::test_a_refused_key_on_the_live_route_is_a_failed_sign_in
- AC-6: WHEN a call to Garmin fails, or an activity sits on the window's first day or today THEN it is
  not counted as a difference, and the check goes on.
  verified: tests/traen/garmin/test_compare.py::test_a_failed_call_is_counted_apart_and_the_check_goes_on, tests/traen/garmin/test_compare.py::test_an_activity_on_the_windows_edge_days_is_not_held_against_either_side
