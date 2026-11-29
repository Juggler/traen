---
summary: A changed rule reaches stored activities only when the operator re-runs the transforms.
intent: active
built: done
---

# Re-transform

A transform derives an activity's load, laps, bests, streams, labels and plan link from its recording
and summary. A sync transforms only new or changed activities, and the recent ones a declared
threshold [queues](../../thresholds/threshold-rescore/README.md); older or self-reported ones, a changed
rule or a new time zone wait for the operator's re-transform, from a date or over all history, one sport
if named, without Garmin.

Each activity is scored on its day's thresholds: an extracted test sets only later days (a declaration
counts from its own date); a re-transform repeats a first sync that held every earlier activity. A dry
run comes first, writing nothing: per athlete and sport, how load, fitness, labels, ratios, reps, zones
and each day's thresholds would change. The owner approves the real run, which keeps reports and
flags.

## Works when

- AC-1: WHEN a threshold dated in the past is added THEN scored activities keep their scores until
  transformed again, and a re-transform moves only those on or after its date.
  verified: tests/traen/test_sync_service.py::test_a_backdated_declaration_reaches_stored_rows_only_through_a_retransform
- AC-2: WHEN a dry run is made THEN it reports what would change and writes nothing.
  verified: tests/traen/commands/test_retransform_dry_run.py::test_dry_run_reports_the_reload_diff_and_writes_nothing
- AC-3: WHEN it is limited to one sport THEN no other sport's activity is re-derived unless it was already
  queued, and the dry run counts the same.
  verified: tests/traen/commands/test_db_command.py::test_retransform_sport_re_derives_that_sport_and_leaves_a_run_byte_identical, tests/traen/commands/test_db_command.py::test_a_run_already_queued_is_transformed_by_the_real_run_and_counted_by_the_dry_run
- AC-4: WHEN a dry run runs the same activities in reverse order THEN every figure it reports is the same.
  verified: tests/traen/commands/test_retransform_dry_run.py::test_a_dry_run_in_reverse_order_gives_the_same_figures_and_runs_the_real_passs_order
- AC-5: WHEN a full re-transform follows a first sync THEN no stored figure of any activity changes, a test
  day's included, and the test day stays scored on the threshold from before the test.
  verified: tests/traen/test_scoring_horizon_sync.py::test_a_retransform_after_a_first_sync_changes_nothing, tests/traen/test_scoring_horizon_sync.py::test_the_test_day_is_scored_on_the_ftp_before_it_and_the_next_day_on_the_test
