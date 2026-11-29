---
summary: A session write's dose opens with what that write changed, before against after, as facts.
intent: active
built: done
depends_on: [write-dose]
---

# What the write changed

A session write's dose opens with what that write changed. For each week and sport a changed session was
in, before or after, so a move counts in both weeks: the planned minutes before and after with the
difference, the sessions, the longest, and the low, mid and high minutes that differ. For each week: the
hard and quality sessions added, removed or moved, dated, and the rest days and the most training days in a
row. The run's longest against the 30-day longest, before and after, when either moved. A last line says
later weeks' projected figures move too. A write that changed nothing says so in one line. Before and after
are read on one history, so an activity that syncs during the write is not counted as the write's. No load.
WORKLOG D201.

## Works when

- AC-1: WHEN a write lands THEN its dose opens with what it changed, before the state and the weeks.
  verified: tests/traen/app/test_put_sessions_dose.py::test_the_answer_opens_with_the_dose_of_the_week_it_wrote, tests/traen/app/test_put_sessions_dose.py::test_an_edit_answers_its_week_and_sport_before_and_after
- AC-2: WHEN a write changes nothing THEN what it changed reads "nothing: every session matched the store".
  verified: tests/traen/app/test_put_sessions_dose.py::test_an_unchanged_write_answers_with_the_dose_and_cuts_nothing
- AC-3: WHEN a session moves to another week THEN both weeks have their lines.
  verified: tests/traen/app/test_put_sessions_dose.py::test_a_move_answers_the_week_it_left_and_the_week_it_reached, tests/traen/test_dose_render.py::test_a_move_across_weeks_counts_in_both_weeks
- AC-4: WHEN an easy run turns into threshold work at the same minutes, or a move sets two hard days side by
  side THEN the hard sessions change, with the high minutes or the training days in a row.
  verified: tests/traen/test_dose_render.py::test_an_easy_run_turned_into_threshold_work_shows_though_the_minutes_do_not_move, tests/traen/test_dose_render.py::test_a_move_that_puts_two_hard_days_side_by_side_shows_in_hard_and_rest_not_in_minutes
- AC-5: WHEN the longest run goes from 70 to 88 min against a 30-day longest of 80 THEN it reads "13 % under → 10 % over".
  verified: tests/traen/test_dose_render.py::test_the_run_spike_before_and_after_is_in_the_spikes_own_words
- AC-6: WHEN an activity syncs while the write runs THEN it is not counted as the write's change.
  verified: tests/traen/app/test_put_sessions_dose.py::test_an_activity_that_syncs_while_the_write_runs_is_not_the_writes
