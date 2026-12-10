---
summary: "Reads Garmin through the athlete's own Personal API key, live since 2026-12-10."
intent: active
built: partial
depends_on: [garmin-login, garmin-sync]
---

# Garmin Personal API

Garmin's official Personal API gives each Garmin Connect user their own data with a key they create. The
pull reads through it (WORKLOG D233) once a side-by-side check found the same activities, recordings
and wellness as the old sign-in. It has no weather, no Endurance Score and no device id: the first reads
as unknown, the second as not in the source, and the third comes from a Garmin recording file. A stored
row keeps the fields the official answer is known to lack. An athlete with no key keeps the old sign-in.

## Works when

- AC-1: WHEN a wellness day is read through the key THEN the same extractors give the same rows.
  verified: tests/traen/garmin/test_personal_api.py::test_a_wellness_day_reads_through_the_same_extractors
- AC-2: WHEN the check runs THEN it is clean only if something was compared and all agreed but weather
  and Endurance Score; a failed call or an edge day is no difference.
  verified: tests/traen/garmin/test_compare.py::test_agreeing_routes_are_clean_but_for_what_the_personal_api_lacks, tests/traen/garmin/test_compare.py::test_a_run_that_compared_nothing_is_not_clean, tests/traen/garmin/test_compare.py::test_a_failed_call_is_counted_apart_and_the_check_goes_on, tests/traen/garmin/test_compare.py::test_an_activity_on_the_windows_edge_days_is_not_held_against_either_side
- AC-3: WHEN they differ THEN the check names the fields and the side that lacks one, never a value.
  verified: tests/traen/garmin/test_compare.py::test_a_difference_is_named_by_field_never_by_value, tests/traen/garmin/test_compare.py::test_differing_paths_compares_numbers_as_numbers_and_names_the_side_that_lacks_a_field
- AC-4: WHEN the route is live and a key is stored THEN the pull reads through it and rotates no token.
  verified: tests/traen/garmin/test_sync.py::test_a_live_route_pulls_through_the_key_and_writes_no_token, tests/traen/garmin/test_sync.py::test_a_key_alone_is_a_route_only_while_the_switch_is_on
- AC-5: WHEN Garmin refuses the key on the live route THEN the pull fails as a failed sign-in.
  verified: tests/traen/garmin/test_sync.py::test_a_refused_key_on_the_live_route_is_a_failed_sign_in
- AC-6: WHEN the official answer lacks a field THEN a stored row keeps it unchanged, and a new row takes
  its device id from its recording.
  verified: tests/traen/garmin/test_personal_fetch.py::test_a_stored_row_keeps_what_the_official_answer_lacks_and_is_not_reprocessed, tests/traen/garmin/test_personal_fetch.py::test_a_new_activity_takes_its_device_from_a_garmin_fit_only
