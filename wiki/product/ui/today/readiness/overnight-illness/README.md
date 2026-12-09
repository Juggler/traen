---
summary: One dated line on a recorded illness beside the overnight readings it could explain.
intent: active
built: done
depends_on: [illness-record]
---

# Illness on Overnight

While a recorded illness is open, the Overnight panel's lines start with "Ill since" its first day. Once it
has closed, the line gives its days ("Ill 8–11 Dec") until its last day leaves the 7-day readings of the day
read, or of today when no night could be read. One line: the newest illness speaks. It shows also when no
night could be read. No chip, mark or advice, and Off range keeps its own rule (WORKLOG D220).

## Works when

- AC-1: WHEN an illness is open THEN the panel says "Ill since" its first day, first among its lines, and marks no figure.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_an_open_illness_is_one_line_from_its_first_day, web-tests
- AC-2: WHEN an illness closed within the 7-day readings of the day read THEN its days are said, and once they leave, nothing.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_a_closed_illness_stays_while_its_last_night_is_in_the_7_day_readings, tests/traen/pages/dashboard/test_illness_screens.py::test_a_closed_illness_is_held_to_the_day_read_when_the_night_lags, tests/traen/pages/dashboard/test_illness_screens.py::test_an_illness_closed_over_a_week_ago_has_no_line
- AC-3: WHEN two illnesses qualify THEN the newest speaks, and a one-day illness reads its day.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_a_one_day_illness_reads_its_day_and_the_newest_of_two_speaks
- AC-4: WHEN no night could be read THEN the line still shows.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_the_line_shows_also_when_no_night_could_be_read
- AC-5: WHEN the onset was given in words, or no illness is recorded THEN there is no line.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_an_onset_in_words_or_no_illness_has_no_line
- AC-6: WHEN the plan store cannot be read THEN there is no line, and the panel stands.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_a_role_that_cannot_read_the_store_has_no_line_and_the_panel_stands
