---
summary: "The query snapshot's clock times: each activity's end, its heart-rate load, and each night's sleep window."
intent: active
built: done
depends_on: [late-evening-finish]
---

# Clock and sleep columns

The snapshot's activities carry `end_local`, their start plus their timer's minutes on the athlete's
clock, and `hr_load`, traen's heart-rate load where one is stored; a self-report or import given no clock
time has neither `start_local` nor `end_local`. Its mornings carry `sleep_start_local` and
`sleep_end_local`, the night's window as Garmin detected it and the sync stored it. Each comes from data
already stored, with no new history pull. Left out: Garmin's own training load, which no published read
serves, and an activity's elapsed time, which is not kept (WORKLOG D237).

## Works when

- AC-1: WHEN the snapshot is read THEN end_local, hr_load and the sleep window are typed, NULL where unknown, and each athlete's own.
  verified: tests/traen/app/test_query_training_data.py::test_clock_times_heart_rate_load_and_sleep_windows_are_typed_and_null_where_unknown
