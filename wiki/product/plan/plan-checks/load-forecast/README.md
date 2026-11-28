---
summary: Projects fitness, fatigue and form week by week from planned sessions and commitments.
intent: active
built: done
depends_on: [plan-drafts, fitness-and-fatigue]
---

# Load forecast

The forecast starts from the athlete's real fitness, fatigue and form today and projects them day by day to
the last planned session, from each session's planned load and the standing commitments' expected load. It
gives one row per ISO week: the planned load, authored and committed apart, and the week's closing fitness,
fatigue, form, acute-to-chronic ratio and change on the week before. A session planned today with no activity
yet is projected on today. Today's own week holds what is still to come and names the load done so far.
Commitment load is as declared, never fitted. Rows are numbers only: the ratio, form and change describe the
load, they are not targets, and none raises a flag. A projection is arithmetic over planned load, not a
prediction of fitness.

## Works when

- AC-1: WHEN a session is planned today and has no activity yet THEN its load is projected on today.
  verified: tests/traen/analytics/forecast/test_projection.py::test_todays_session_with_no_activity_yet_is_projected_on_today
- AC-2: WHEN a week's planned load more than doubles on the week before THEN the change is a number and no
  flag is raised.
  verified: tests/traen/analytics/forecast/test_projection.py::test_a_steep_ramp_is_a_number_and_never_a_flag
- AC-3: WHEN the forecast is read mid-week THEN the next week's change compares with this week's done and
  planned load together.
  verified: tests/traen/analytics/forecast/test_projection.py::test_the_week_after_ramps_against_the_whole_of_the_part_lived_week
