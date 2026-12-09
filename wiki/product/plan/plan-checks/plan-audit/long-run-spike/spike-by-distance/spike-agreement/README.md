---
summary: "A read-only count of how often planned minutes and estimated distance agree with recorded distance on runs done."
intent: active
built: done
---

# Spike agreement

For one athlete and year, every run planned and then done is read three ways against the 30 days before it:
its planned minutes, its estimated distance on what was known that day, and its recorded distance, the
source's. It counts how often each of the first two agrees with the third, on the same runs too, the four
cells of each, the runs skipped and why, and how each estimate was made: counts only, never a name, a date
or a note. It decides which basis the spike flag compares on. WORKLOG D229.

## Works when

- AC-1: WHEN runs were planned and done THEN the minutes and the estimate are each set against the recorded
  distance, with agreement and four cells.
  verified: tests/traen/commands/test_spike_agreement.py::test_each_reading_is_set_against_the_recorded_distance
- AC-2: WHEN a run has no laps to estimate from THEN it is counted by reason and its minutes still count.
  verified: tests/traen/commands/test_spike_agreement.py::test_a_run_with_no_laps_to_read_has_no_estimate_and_its_minutes_still_count
- AC-3: WHEN it runs THEN it prints one line per section keyed by the athlete id and writes nothing.
  verified: tests/traen/commands/test_spike_agreement.py::test_the_cli_prints_one_line_per_section_and_writes_nothing, tests/traen/commands/test_spike_agreement.py::test_an_unknown_subject_is_refused_without_echoing_it
