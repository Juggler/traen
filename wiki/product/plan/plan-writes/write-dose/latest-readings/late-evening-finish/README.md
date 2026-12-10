---
summary: "Latest names the evening before the newest night when its last session ended within 4 h of habitual sleep onset."
intent: active
built: done
depends_on: [wellness-fields]
---

# Late evening finish

After the readings, the dose's latest names the evening before their newest night when its last session
ended less than 4 hours before the athlete's habitual sleep onset: its sport, the linked session's type,
its minutes and its end on the athlete's clock, `after bike endurance 150 min to 22:40`. Facts only, no
word on the night (WORKLOG D237, E-S220).

Habitual onset is the median sleep start of the 28 nights before, each night's start as Garmin detected
it and the sync stored it. With fewer than 14 such nights there is no onset and nothing is named. A log
given no clock time has no end and is left out. session_context names the evening before each morning
whether late or not, and athlete_overview's daily table prints each day's end.

## Works when

- AC-1: WHEN the last session ends 4 h 00 min before habitual onset THEN nothing is named; at 3 h 59 min it is.
  verified: tests/traen/analytics/test_evening_finish.py::test_a_finish_4h00_before_the_habitual_onset_is_not_named_and_3h59_is
- AC-2: WHEN onset is read THEN it is the median of the 28 nights before, on the athlete's clock, across midnight.
  verified: tests/traen/analytics/test_evening_finish.py::test_the_habitual_onset_is_the_median_of_the_28_nights_before_across_midnight, tests/traen/analytics/test_evening_finish.py::test_the_onset_is_wall_clock_on_the_athletes_zone, tests/traen/analytics/test_evening_finish.py::test_a_nights_window_is_garmins_sleep_start_and_end_as_the_sync_stored_them
- AC-3: WHEN fewer than 14 of those nights hold a sleep window THEN no onset stands and no finish is named.
  verified: tests/traen/analytics/test_evening_finish.py::test_with_fewer_than_14_nights_no_onset_stands_and_no_finish_is_named
- AC-4: WHEN no session that evening has a clock time THEN nothing is named; an untimed log is left out.
  verified: tests/traen/analytics/test_evening_finish.py::test_no_session_that_evening_names_nothing, tests/traen/analytics/test_evening_finish.py::test_a_log_with_no_clock_time_is_left_out_and_one_with_a_clock_time_counts
- AC-5: WHEN a late finish is named THEN it is the last to end, with its sport, type, minutes and clock end, +1 past midnight.
  verified: tests/traen/analytics/test_evening_finish.py::test_the_last_to_end_is_named_with_its_linked_sessions_workout_type, tests/traen/analytics/test_evening_finish.py::test_a_finish_past_midnight_reads_on_the_next_day_and_is_late, tests/traen/test_dose_render.py::test_latest_names_a_closed_illnesss_days_and_sessions_since_and_a_late_evening_after_the_readings, tests/traen/analytics/test_latest_readings.py::test_the_evening_before_the_newest_night_is_named_when_it_ended_late
