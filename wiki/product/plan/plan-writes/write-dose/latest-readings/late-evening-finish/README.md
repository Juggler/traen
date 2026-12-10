---
summary: "Latest names the evening before the newest night when its last session ended within 4 h of habitual sleep onset."
intent: active
built: done
depends_on: [wellness-fields]
---

# Late evening finish

After the readings, the dose's latest names the evening before their newest night when its last session
ended under 4 hours before the athlete's habitual sleep onset: sport, linked session type, minutes, end
and onset on the athlete's clock, `after bike endurance 150 min to 22:40, onset 23:40`. Facts only
(WORKLOG D237, E-S220).

The evening runs from noon to the night's sleep start, else to the morning's noon. A session ends at its
start plus its timer or its elapsed time, whichever is longer; a log given no clock time is left out.
Habitual onset is the median sleep start of the 28 nights before, ill nights left out; with fewer than 14
there is none. session_context names each morning's evening before with its onset, late or not;
athlete_overview prints each day's end.

## Works when

- AC-1: WHEN the last session ends 4 h 00 min before habitual onset THEN nothing is named; at 3 h 59 min it is.
  verified: tests/traen/analytics/test_evening_finish.py::test_a_finish_4h00_before_the_habitual_onset_is_not_named_and_3h59_is
- AC-2: WHEN onset is read THEN it is the median of the 28 nights before on the athlete's clock, across midnight and a clock change, ill nights left out.
  verified: tests/traen/analytics/test_evening_finish.py::test_the_habitual_onset_is_the_median_of_the_28_nights_before_across_midnight, tests/traen/analytics/test_evening_finish.py::test_the_onset_is_wall_clock_on_the_athletes_zone, tests/traen/analytics/test_evening_finish.py::test_across_the_clock_change_the_onset_stays_on_the_wall_clock, tests/traen/analytics/test_evening_finish.py::test_on_the_evening_of_the_clock_change_a_finish_reads_on_the_wall_clock, tests/traen/analytics/test_evening_finish.py::test_the_nights_of_a_recorded_illness_leave_the_onset_and_it_reaches_back_for_28_outside_them, tests/traen/app/test_session_context_wellness.py::test_the_onset_leaves_a_recorded_illnesss_nights_out_and_counts_them_where_illness_is_not_read, tests/traen/analytics/test_evening_finish.py::test_a_nights_window_is_garmins_sleep_start_and_end_as_the_sync_stored_them
- AC-3: WHEN fewer than 14 of those nights hold a sleep window THEN no onset stands and no finish is named.
  verified: tests/traen/analytics/test_evening_finish.py::test_with_fewer_than_14_nights_no_onset_stands_and_no_finish_is_named, tests/traen/app/test_session_context_wellness.py::test_the_habitual_onset_stands_from_14_nights
- AC-4: WHEN a session starts after midnight before the night's sleep THEN it is that night's evening; one after the sleep start, or an untimed log, is none.
  verified: tests/traen/analytics/test_evening_finish.py::test_a_session_after_midnight_before_the_nights_sleep_is_that_nights_evening, tests/traen/analytics/test_evening_finish.py::test_a_night_with_no_window_runs_its_evening_to_the_mornings_noon, tests/traen/analytics/test_evening_finish.py::test_no_session_that_evening_names_nothing, tests/traen/analytics/test_evening_finish.py::test_a_log_with_no_clock_time_is_left_out_and_one_with_a_clock_time_counts
- AC-5: WHEN a session was paused THEN it ends at its start plus its elapsed time, one past the sanity bound ignored.
  verified: tests/traen/analytics/test_evening_finish.py::test_the_end_counts_the_elapsed_time_within_its_sanity_bound, tests/traen/analytics/test_evening_finish.py::test_a_self_report_ends_on_its_timer
- AC-6: WHEN a late finish is named THEN it is the last to end, with sport, type, minutes, clock end (+1 past midnight) and the onset.
  verified: tests/traen/analytics/test_evening_finish.py::test_the_last_to_end_is_named_with_its_linked_sessions_workout_type, tests/traen/analytics/test_evening_finish.py::test_a_finish_past_midnight_reads_on_the_next_day_and_is_late, tests/traen/test_dose_render.py::test_latest_names_a_closed_illnesss_days_and_activities_since_and_a_late_evening_after_the_readings, tests/traen/analytics/test_latest_readings.py::test_the_evening_before_the_newest_night_is_named_when_it_ended_late
