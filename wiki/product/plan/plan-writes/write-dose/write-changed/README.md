---
summary: A session write's dose opens with what that write changed, before against after, as facts.
intent: active
built: done
depends_on: [write-dose]
---

# What the write changed

A session write's dose opens with what it changed. For each week and sport a changed session was in,
before or after, so a move counts in both weeks: the planned minutes with the difference, the sessions,
the longest, and the low, mid, high and unresolved minutes that differ. Each week's hard and quality
sessions added, removed, moved or retyped, dated, and its hard sessions' fewest days apart, planned rest days
and most training days in a row, where they differ: unchanged figures are left out, so only what moved
shows (an identical block is skimmed). The run's longest against the 30-day longest.
A last line says what later weeks are measured against can move. Before and after are what the write
read and stored, so a sync or another writer is not the write's change. No load. WORKLOG D201.

## Works when

- AC-1: WHEN a write lands THEN its dose opens with what it changed, before the state and the weeks.
  verified: tests/traen/app/test_put_sessions_dose.py::test_the_answer_opens_with_the_dose_of_the_week_it_wrote, tests/traen/app/test_put_sessions_dose.py::test_an_edit_answers_its_week_and_sport_before_and_after
- AC-2: WHEN a write changes nothing THEN what it changed is one line, "nothing: every session matched the store".
  verified: tests/traen/app/test_put_sessions_dose.py::test_an_unchanged_write_answers_with_the_dose_and_cuts_nothing
- AC-3: WHEN a session moves to another week THEN both weeks have their lines; WHEN to a week not shown THEN it
  reads moved to its date, never removed, and that week is named.
  verified: tests/traen/app/test_put_sessions_dose.py::test_a_move_answers_the_week_it_left_and_the_week_it_reached, tests/traen/test_dose_render.py::test_a_move_across_weeks_counts_in_both_weeks, tests/traen/app/test_put_sessions_dose.py::test_a_hard_session_moved_to_a_week_past_the_shown_four_reads_moved_and_names_the_week
- AC-4: WHEN an easy run turns into threshold work at the same minutes, or a move puts hard days closer THEN the
  hard sessions change, with the high minutes or their fewest days apart (Tue → Wed is 1).
  verified: tests/traen/test_dose_render.py::test_an_easy_run_turned_into_threshold_work_shows_though_the_minutes_do_not_move, tests/traen/test_dose_render.py::test_a_move_that_puts_two_hard_days_side_by_side_shows_in_hard_and_rest_not_in_minutes, tests/traen/test_dose_render.py::test_a_hard_day_moved_next_to_another_shows_in_the_days_apart_though_the_streak_does_not_move, tests/traen/test_audit_spacing.py::test_the_fewest_days_apart_counts_calendar_days_to_the_next_hard_session
- AC-5: WHEN the longest run goes from 70 to 88 min against a 30-day longest of 80 THEN it reads "13 % under → 10 % over"; against a projected one, each side says projected.
  verified: tests/traen/test_dose_render.py::test_the_run_spike_before_and_after_is_in_the_spikes_own_words, tests/traen/test_dose_render.py::test_a_projected_reference_is_labelled_projected_on_each_side
- AC-6: WHEN an activity syncs, or another writer edits a session, while the write runs THEN neither is counted as
  the write's change.
  verified: tests/traen/app/test_put_sessions_dose.py::test_an_activity_that_syncs_while_the_write_runs_is_not_the_writes, tests/traen/app/test_put_sessions_dose.py::test_a_second_writers_edit_between_the_commit_and_the_dose_read_is_not_the_writes
