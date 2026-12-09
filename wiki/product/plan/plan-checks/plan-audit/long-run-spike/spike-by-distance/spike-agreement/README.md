---
summary: "A read-only count of how often planned minutes and estimated distance agree with recorded distance on runs done."
intent: active
built: done
---

# Spike agreement

For one athlete and year (by default their current one), every run planned and then done is read three ways
against the 30 days before it: its planned minutes, its estimated distance on what was known that day, and its
recorded distance, the source's. It counts the recorded spikes and how often each of the first two agrees with
them, on the same runs too, with the four cells, on every run and on each week's longest planned run; the runs
not measured by why (a session done as two recordings, one first written after its run started), and how each
estimate was made: counts only, never a name, a date or a note. It prints the basis the switch rule picks,
which decides the flag's; it never sets it. On the owner's 2026 runs it kept minutes. WORKLOG D229.

## Works when

- AC-1: WHEN runs were planned and done THEN the minutes and the estimate are each set against the recorded
  distance, with agreement and four cells.
  verified: tests/traen/commands/test_spike_agreement.py::test_each_reading_is_set_against_the_recorded_distance
- AC-4: WHEN the estimate agrees as often as the minutes and misses no more recorded spikes THEN the rule picks
  distance, and otherwise minutes.
  verified: tests/traen/commands/test_spike_agreement.py::test_the_switch_rule_moves_to_distance_only_when_it_agrees_at_least_as_often_and_misses_no_more
- AC-5: WHEN a session was done as two recordings, or first written after its run started THEN it is counted
  and not measured.
  verified: tests/traen/commands/test_spike_agreement.py::test_each_reading_is_set_against_the_recorded_distance
- AC-6: WHEN no year is given THEN the athlete's current year is read.
  verified: tests/traen/commands/test_spike_agreement.py::test_the_year_defaults_to_the_athlete_s_current_year
- AC-2: WHEN a run has no laps to estimate from THEN it is counted by reason and its minutes still count.
  verified: tests/traen/commands/test_spike_agreement.py::test_a_run_with_no_laps_to_read_has_no_estimate_and_its_minutes_still_count
- AC-3: WHEN it runs THEN it prints one line per section keyed by the athlete id and writes nothing.
  verified: tests/traen/commands/test_spike_agreement.py::test_the_cli_prints_one_line_per_section_and_writes_nothing, tests/traen/commands/test_spike_agreement.py::test_an_unknown_subject_is_refused_without_echoing_it
