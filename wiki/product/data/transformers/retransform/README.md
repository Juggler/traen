---
summary: A changed rule reaches stored activities only when the operator re-runs the transforms.
intent: active
built: done
---

# Re-transform

A transform reads an activity's stored recording and summary and writes all that derives from it: load,
laps, bests, streams, labels and the link to the plan. A sync transforms only new or changed activities,
and the recent ones a declared threshold [queues](../../thresholds/threshold-rescore/README.md); older or
self-reported ones, a changed rule or a new time zone wait for the operator's re-transform, from a
date or over all history, one sport if named, without Garmin.

Each activity is scored on the thresholds in force on its day. A dry run comes first: it
transforms in memory, writes nothing, and reports per athlete and sport how load, its basis, fitness and
labels would change. The owner approves the real run. What is kept about an activity, such as a
report or a flag, belongs to the activity itself, so a re-transform keeps it.

## Open questions

- A full re-transform depends on its order today: a day's threshold heart rate derives from activities
  the same pass rewrites. How should it run in two phases?

## Works when

- AC-1: WHEN a threshold dated in the past is added THEN scored activities keep their scores until
  transformed again, and a re-transform moves only those on or after its date.
  verified: tests/traen/test_sync_service.py::test_a_backdated_declaration_reaches_stored_rows_only_through_a_retransform
- AC-2: WHEN a dry run is made THEN it reports what would change and writes nothing.
  verified: tests/traen/commands/test_retransform_dry_run.py::test_dry_run_reports_the_reload_diff_and_writes_nothing
- AC-3: WHEN it is limited to one sport THEN no other sport's activity is re-derived unless it was already
  queued, and the dry run counts the same.
  verified: tests/traen/commands/test_db_command.py::test_retransform_sport_re_derives_that_sport_and_leaves_a_run_byte_identical, tests/traen/commands/test_db_command.py::test_a_run_already_queued_is_transformed_by_the_real_run_and_counted_by_the_dry_run
