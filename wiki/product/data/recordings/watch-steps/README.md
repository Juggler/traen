---
summary: A structured workout's steps as the watch recorded them, used before any guessed bouts.
intent: active
built: done
---

# Watch steps

When the athlete runs a structured workout on the watch, through its interval feature or a workout sent
to it, the watch records each step: warm-up, each interval, each recovery or rest, cool-down. A run or
ride with at least two such steps takes them as its work and recovery periods. An active step is work
however short, and a step the watch cut into several auto-laps is still one step.

Without steps, or with only the single whole-run step a free run writes, the
[bout detector](../../transformers/bout-detector/README.md) finds the work instead, as it does for every
swim, strength session and multisport file. The steps shape the interval analysis, the comparison with the
plan, the [title](../../transformers/session-titles/README.md) and the stored lap labels (each lap takes
its step's kind): the load and the session's label are the same with them or without.

## Works when

- AC-1: WHEN a run carries the watch's steps THEN every active step is a work period, however short.
  verified: tests/traen/transformers/test_watch_steps.py::TestStepsBecomeBouts::test_every_active_step_is_a_bout_whatever_its_length
- AC-2: WHEN a free run carries one step for the whole run THEN it reads as having no steps.
  verified: tests/traen/transformers/test_watch_steps.py::TestNoStepData::test_a_free_run_reads_as_no_step_data
- AC-3: WHEN a recording carries steps THEN its load and label are what they would be without them.
  verified: tests/traen/transformers/test_watch_steps.py::TestStepsBecomeBouts::test_step_data_changes_no_load_and_no_label
- AC-5: WHEN a run carries steps THEN its title and its lap labels are the steps.
  verified: tests/traen/transformers/test_watch_steps.py::TestStepsBecomeBouts::test_the_title_and_the_lap_labels_are_the_steps
- AC-4: WHEN a swim, strength or other session carries steps THEN they are not read.
  verified: tests/traen/transformers/test_watch_steps.py::TestWhichRecordingsReadSteps::test_only_a_run_or_a_ride_reads_steps
