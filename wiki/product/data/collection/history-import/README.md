---
summary: Brings in years of training kept outside Garmin, through the same path as a self-report.
intent: active
built: done
depends_on: [self-reports]
---

# History import

Training from before an athlete's watch, kept in a sheet or a log, comes in from a file the operator
loads, one activity per line. Each line is a [self-report](../self-reports/README.md) marked as an
import, so it counts in load and replays like any other activity. Nothing is estimated: durations,
distances and notes are the file's.

Unless told to apply, a run is dry: it checks every line and reports what would be written. One invalid
line refuses the whole file. A line is skipped and listed when an activity of its sport, stored or
earlier in the file, overlaps it or, for a line with no start time, falls on its day; so importing the
same file twice writes nothing the second time.

## Open questions

- One multisport race's legs are not imported yet: they wait on the athlete for its date.

## Works when

- AC-1: WHEN the import runs without being told to apply THEN it writes nothing and reports what it
  would write.
  verified: tests/traen/commands/test_import_activities.py::test_dry_run_writes_nothing_and_says_what_it_would
- AC-2: WHEN one line of the file is invalid THEN the whole file is refused and nothing is written.
  verified: tests/traen/commands/test_import_activities.py::test_one_invalid_line_refuses_the_whole_file
- AC-3: WHEN the same file is imported twice THEN the second run writes nothing.
  verified: tests/traen/commands/test_import_activities.py::test_apply_writes_through_the_manual_path_and_a_rerun_writes_nothing
