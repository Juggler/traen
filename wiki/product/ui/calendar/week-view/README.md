---
summary: "All seven days at once, each session with sport, title, duration, and done state by icon and word."
intent: active
built: done
depends_on: [session-status, interval-adherence]
---

# Week view

Each day, Monday first, shows its date beside what it holds: its planned sessions, then
[the activities no session claimed, then the standing commitments](../unplanned-rows/README.md). A day with none reads Rest, or "Not planned" in a week
with nothing planned, since nobody decided it was rest. A session row is the sport's glyph, the title on the row's
width and a chevron; under the title, its time, distance, Key and target, and at the end its state as a mark and a
word (Done, Partial, Modified, Missed). Today has its band and name. Every row is two lines, so a week's height
never depends on its titles or progress.

Above the days, the week in figures: planned time (the sessions and the standing commitments due, as
Stats counts it) and trained time, sessions done of those planned with what
the count leaves out ("1 modified, 1 missed"), time by sport and each day's bar and time.

## Works when

- AC-1: WHEN a week holds nine sessions THEN all seven days show on a 375 × 812 phone without scrolling.
  verified: tests/traen/e2e/test_screen_floor.py::test_a_nine_session_week_fits_a_phone
- AC-2: WHEN a session is done, partial or missed THEN its row says so in a word as well as a mark.
- AC-3: WHEN a week shows sessions, unplanned activities and commitments THEN every row's first figure starts at one place,
  every row's end word ends at one place, and no row drops its time or distance.
  verified: tests/traen/e2e/test_screen_floor.py::test_the_week_s_days_are_whole_on_a_phone
