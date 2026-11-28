---
summary: "All seven days at once, each session with sport, title, duration, and done state by icon and word."
intent: active
built: done
depends_on: [session-status, interval-adherence]
---

# Week view

Each day, Monday first, shows its date beside what it holds: its planned sessions, then
[the activities no session claimed, then the standing commitments](../unplanned-rows/README.md). A day with none reads Rest, or "Not planned" in a week
with nothing planned, since nobody decided it was rest. A session row gives the sport, the title (with
Key), the planned time over the main target, and the state as a mark and a word: Done, Partial,
Modified, Missed. Today is marked by its band and its name. Every row is two lines, so a week's height
never depends on its titles or progress.

Above the days, the week in figures: planned time, done time, and sessions done of those planned, with
what the count leaves out ("1 modified, 1 missed"); planned time by sport; the seven-day strip; and a
slim photo of its key session.

## Works when

- AC-1: WHEN a week holds nine sessions THEN all seven days show on a 375 × 812 phone without scrolling.
  verified: tests/traen/e2e/test_screen_floor.py::test_a_nine_session_week_fits_a_phone
- AC-2: WHEN a session is done, partial or missed THEN its row says so in a word as well as a mark.
