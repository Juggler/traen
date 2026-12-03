---
summary: "A recorded run's shoe and where it came from, changed on the activity."
intent: active
built: done
depends_on: [shoes-card, planned-run-shoe]
---

# A recorded run's shoe

A run's activity page names its shoe and where it came from: the athlete's own choice, the planned
session's shoe, or the planned session's shoe not yet confirmed, in the session's kit row. Its Change opens
a control that puts any of the athlete's shoes on the run, retired ones included, or takes the shoe off; a
confirm tap makes an unconfirmed shoe the athlete's. A run dated before the shoe was added says it adds
nothing to that shoe's distance. When the shoe has reached the limit set, its sentence shows. A ride, swim
or any other sport shows no shoe line.

## Works when

- AC-1: WHEN a run takes its shoe from its planned session THEN the page says so, and "not confirmed" for a
  pick the athlete has not made.
  verified: tests/traen/e2e/test_shoe_screens.py::test_the_activity_page_says_where_the_shoe_came_from_and_a_ride_has_none
- AC-2: WHEN the athlete puts a shoe on a run dated before that shoe was added THEN the page says it adds
  nothing to its distance.
  verified: tests/traen/pages/test_shoe_pages.py::test_a_run_before_the_shoes_first_day_adds_nothing_to_it
- AC-3: WHEN the activity is not a run THEN no shoe line shows.
  verified: tests/traen/pages/test_shoe_pages.py::test_the_activity_page_offers_every_shoe_and_a_ride_has_no_shoe_line
