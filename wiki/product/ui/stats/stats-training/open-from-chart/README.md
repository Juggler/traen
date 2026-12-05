---
summary: "A week's bar opens that week on the Calendar; a long session's bar opens that session."
intent: active
built: done
depends_on: [calendar, session-screen, activity-screen]
---

# Open from a chart

A week's bar on Weekly volume, Plan completion and Intensity opens that week on the
[Calendar](../../../calendar/README.md), a week ahead included. A Long sessions bar opens the session it
stands for: a past week's longest as its [activity](../../../activity-screen/README.md), a week ahead's
planned one as its [session](../../../session-screen/README.md), and this week's whichever its bar draws
taller: the planned one while it is still ahead, the one done once that is as long. A mouse or a key opens a bar at once; on a phone the first
tap shows the bar's figures with "Tap again" and the second opens it, since a bar can be a few pixels
wide under a finger. The arrow keys move along a chart's weeks; Back returns to the card.

## Works when

- AC-1: WHEN the athlete clicks a week on Weekly volume, Plan completion or Intensity THEN that week
  opens on the Calendar, and Back returns to the card.
  verified: tests/traen/e2e/test_stats_cards.py::test_a_click_on_a_week_opens_it_on_the_calendar_and_back_returns
- AC-2: WHEN the athlete taps a bar on a phone THEN its figures show with "Tap again", and only a second
  tap on the same bar opens it.
  verified: tests/traen/e2e/test_stats_cards.py::test_a_finger_opens_a_week_on_its_second_tap
- AC-3: WHEN the athlete moves along a chart's weeks with the arrow keys and presses Enter THEN each week's
  figures show as it is reached, and Enter opens the week.
  verified: tests/traen/e2e/test_stats_cards.py::test_the_keys_move_along_the_weeks_and_enter_opens_one
- AC-4: WHEN the athlete opens a Long sessions bar THEN a past week's opens its longest activity, a week
  ahead's its longest planned session, and a week with none opens nothing.
  verified: tests/traen/pages/dashboard/test_stats_volume.py::test_a_long_session_bar_opens_the_session_it_stands_for, tests/traen/e2e/test_stats_cards.py::test_a_long_session_bar_opens_its_session
- AC-5: WHEN this week's long session is still ahead THEN its bar opens the planned session, and once a
  session done is as long, that one.
  verified: tests/traen/pages/dashboard/test_stats_volume.py::test_a_long_session_bar_opens_the_session_it_stands_for, tests/traen/pages/dashboard/test_stats_volume.py::test_this_weeks_long_session_bar_opens_the_run_done_once_it_is_as_long_as_the_plan
