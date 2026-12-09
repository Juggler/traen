---
summary: A run or ride still to come shows its distance, estimated from the athlete's own recent laps.
intent: active
built: done
depends_on: [structured-authoring]
---

# Estimated distance

A run or ride is planned in minutes, and the planner is never asked for kilometres. The app reads the
distance off the athlete's own history instead: each planned step's time at the speed the athlete has
recently held at that intensity, from their own laps (WORKLOG D191 says how). Today, the week view and the
session show it as an estimate ("≈ 32 km", "Distance, estimated") until the session is done. A session that
states its own distance shows that instead. It enters no load or duration; the
[spike by distance](../../plan-checks/plan-audit/long-run-spike/spike-by-distance/README.md) reads it.

## Open questions

- A Zwift ride's distance follows the route as much as the power; the estimate does not know the route.
- A heart-rate step reads laps by pace label, not by the laps' own heart rate.

## Works when

- AC-1: WHEN a ride step targets a share of FTP THEN it reads the laps whose power lies nearest it.
  verified: tests/traen/analytics/forecast/test_distance.py::test_a_ride_reads_the_laps_nearest_its_power
- AC-2: WHEN a run step is rated by RPE THEN it reads the athlete's laps of its intensity label.
  verified: tests/traen/analytics/forecast/test_distance.py::test_an_rpe_easy_run_reads_the_speed_of_the_athletes_easy_laps
- AC-3: WHEN a session is done, is a swim, or states its own distance THEN no estimate shows.
  verified: tests/traen/pages/dashboard/test_planned_distance.py::test_a_run_with_its_own_distance_and_a_done_ride_show_none
- AC-4: WHEN a ride is still to come THEN Today, the week and the session show the same estimate.
  verified: tests/traen/pages/dashboard/test_planned_distance.py::test_a_ride_to_come_shows_its_distance_on_every_screen
- AC-5: WHEN the laps are too few, glitches, flagged or outside the athlete's own days of the window THEN they
  are not read.
  verified: tests/traen/analytics/forecast/test_distance.py::test_the_book_reads_recent_plausible_unflagged_laps, tests/traen/analytics/forecast/test_distance.py::test_too_few_laps_give_no_estimate, tests/traen/analytics/forecast/test_distance.py::test_the_book_s_days_are_the_athlete_s
- AC-6: WHEN a run states its distance THEN the spike reads that distance before any estimate.
  verified: tests/traen/analytics/forecast/test_distance.py::test_a_run_that_states_its_distance_reads_it_first
