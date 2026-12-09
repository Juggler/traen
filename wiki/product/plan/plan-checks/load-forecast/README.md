---
summary: Projects CTL, ATL and TSB week by week from planned sessions and commitments.
intent: active
built: done
depends_on: [plan-drafts, fitness-and-fatigue]
---

# Load forecast

The forecast starts from the athlete's CTL, ATL and TSB today and projects them day by day to the last
planned session, from each session's planned load and the standing commitments' expected load. It gives one
row per ISO week: the planned load, authored and committed apart, and the week's closing CTL, ATL and TSB. A
session planned today with no activity yet is projected on today. Today's own week holds what is still to
come and names the load done so far. Commitment load is as declared, never fitted. Rows are numbers only,
with no ratio against a baseline (WORKLOG D227): they describe the load, they are not targets, and none
raises a flag. A projection is arithmetic over planned load, not a prediction of fitness.

## Works when

- AC-1: WHEN a session is planned today and has no activity yet THEN its load is projected on today.
  verified: tests/traen/analytics/forecast/test_projection.py::test_todays_session_with_no_activity_yet_is_projected_on_today
- AC-2: WHEN a week's planned load more than doubles on the week before THEN both loads are numbers, no ratio
  of them is printed and no flag is raised.
  verified: tests/traen/analytics/forecast/test_projection.py::test_a_steep_rise_in_planned_load_is_numbers_and_never_a_flag
- AC-3: WHEN the forecast is read mid-week THEN this week's row names its done load beside what is still to
  come.
  verified: tests/traen/analytics/forecast/test_projection.py::test_the_part_lived_week_names_its_executed_load_beside_what_is_to_come
