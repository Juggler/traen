---
summary: "Each of the day's sessions as one compact card of the same size, opening the session; a done one in green."
intent: active
built: done
depends_on: []
---

# The day's sessions

Today heads the day with how many sessions are done and the time still to do ("1 of 3 done · 1:52 h
left"), then gives each session of the day the same compact card, in the plan's order (WORKLOG D161),
each as tall as the tallest. Short daily work goes to the daily work list.

A card shows the title, on at most two lines; the duration in figures, then the sport, a session still to
do's distance and "Key session" on one line; its state (a solid "Done" badge, or the status tag); a run's
shoe on its own line while it is to do; and the session's photo, curving out of its right edge. The whole
card opens the session, where the target, profile and purpose are. A finished session's card takes the
pale green done surface.

## Works when

- AC-1: WHEN the day holds several sessions over 15 minutes THEN each is a card of the same layout and height.
  verified: tests/traen/e2e/test_today_screen.py::test_the_days_cards_are_one_height_and_the_check_in_sits_at_the_pages_gap
- AC-2: WHEN a session is done THEN its card is in the done surface and says Done with a tick.
- AC-3: WHEN a session of 15 minutes or less, or untimed, is not key THEN it is a daily-work row.
- AC-4: WHEN sessions of the day are still to do THEN the day's head says how many are done and the time left.
  verified: web-tests
