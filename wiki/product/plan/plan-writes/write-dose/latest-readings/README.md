---
summary: "The dose's state gives the latest readings as values against the athlete's own band, each dated."
intent: active
built: done
depends_on: [wellness-baselines, illness-record, perceived-effort]
---

# Latest readings

Once per answer, the dose names any illness open or with a day in the last 28 days, by id and
its days, a closed one with the [days and sessions since](days-since-illness/README.md); then HRV,
resting HR and sleep, each as its 7-day mean and nights against the median and nights of the 28 nights
before its seven, the view's word (`provisional` too while a band is) and the last three nights' mean,
as the wellness read gives them on the same ill days, and a [late evening
before](late-evening-finish/README.md) their night. Their newest night is named once; a reading on an
older night names its own. Sleep is the watch's estimate. Garmin's 7-day HRV average is never read.
Then the three newest ratings, each with its feel, sport, the rated session's type, minutes and day;
in the brief alone, which prints the rest too, the [easy runs' HR at
pace](../../../../data/transformers/efficiency/easy-run-hr-at-pace/README.md); and the last check-in
answer's day. Values and the view's words only. WORKLOG D232, D234, D235, D237.

## Works when

- AC-1: WHEN readings are printed THEN each figure is the wellness read's own, an illness's nights left
  out of the 28-day references as there.
  verified: tests/traen/analytics/test_latest_readings.py::test_the_readings_are_the_wellness_tools_numbers_on_the_same_ill_days
- AC-2: WHEN too few nights stand THEN the view's word says so, insufficient or provisional; with only Garmin's 7-day HRV average stored, no HRV is printed.
  verified: tests/traen/analytics/test_latest_readings.py::test_four_of_seven_nights_read_insufficient, tests/traen/analytics/test_latest_readings.py::test_twenty_reference_nights_read_provisional, tests/traen/analytics/test_latest_readings.py::test_a_band_of_fewer_nights_than_a_full_reference_says_provisional_after_its_word, tests/traen/test_dose_render.py::test_a_provisional_band_prints_its_word_beside_the_bands_and_the_hrvs_alone, tests/traen/analytics/test_latest_readings.py::test_garmins_seven_day_hrv_average_is_never_read
- AC-3: WHEN a session write answers THEN its readings leave the easy runs' HR at pace out; the brief's print it.
  verified: tests/traen/test_dose_anchors.py::test_the_easy_runs_hr_at_pace_is_the_brief_s_alone, tests/traen/app/test_put_sessions_dose.py::test_the_answer_opens_with_the_dose_of_the_week_it_wrote
- AC-4: WHEN sessions were rated THEN the three newest print, each with its feel, sport, type, minutes and day.
  verified: tests/traen/analytics/test_latest_readings.py::test_the_newest_three_ratings_name_their_sport_the_linked_sessions_type_and_minutes, tests/traen/analytics/test_latest_readings.py::test_each_rating_carries_its_feel_resolved_as_everywhere
- AC-5: WHEN an illness is open or in the 28 days THEN it prints first by id and days; one that cannot be
  read is said so.
  verified: tests/traen/analytics/test_latest_readings.py::test_the_illnesses_open_or_in_the_28_days_and_none_before, tests/traen/analytics/test_latest_readings.py::test_the_listing_is_the_28_days_to_today_while_the_references_leave_out_the_nights_of_the_reach, tests/traen/analytics/test_latest_readings.py::test_a_role_that_cannot_read_the_plan_store_reads_no_illness_and_the_bands_count_every_night
- AC-6: WHEN the line is printed THEN the illness comes first, the newest night heads the readings, the head
  names each word's median, and a 3-night mean on fewer nights prints their count.
  verified: tests/traen/test_dose_render.py::test_latest_prints_the_illness_first_then_each_reading_against_its_band_then_the_ratings_each_dated, tests/traen/analytics/test_latest_readings.py::test_the_last_three_nights_are_their_mean_and_hrvs_is_back_transformed_from_its_ln_values, tests/traen/analytics/test_latest_readings.py::test_a_night_missing_from_the_three_leaves_the_mean_of_the_two_and_their_count
