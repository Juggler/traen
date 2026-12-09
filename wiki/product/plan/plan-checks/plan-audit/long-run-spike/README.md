---
summary: "The only load-change flag: a planned long run well past the longest of the 30 days before the week."
intent: active
built: done
---

# Long-run spike

The audit compares the week's longest planned run with the longest run of the 30 days before the week, on one
basis both sides, named in each message: minutes standing in for the source's distance, the
[planned distance](spike-by-distance/README.md) printed beside them. Only authored runs count, and only running, as its evidence
does. Above 10 % and up to 100 % is one warning (E-S07 shows no rise between its bands); each warning says
what the source measured. It runs on thin history too. With no run in the 30 days it says it has no
reference; with none in 90, to treat every run as a return. For a week after today the 30 days include the
runs planned after today, as if done; when the check passes only because of one, an information flag names
it. The flag is a review prompt, never an injury prediction or a gate.

## Works when

- AC-1: WHEN the longest planned run is at most 1.10 times the reference THEN no flag is raised.
- AC-2: WHEN it is more than 1.10 and at most 2.00 times the reference THEN one warning names a
  single-session spike over 10 %.
  verified: tests/traen/test_audit_ramp.py::test_exactly_1_10_is_no_flag_and_1_30_and_2_00_are_one_warning_tier
- AC-3: WHEN it is more than 2.00 times the reference THEN a warning says it is over 100 % above it.
  verified: tests/traen/test_audit_ramp.py::test_long_run_spike_small_band_and_the_very_large_one, tests/traen/test_audit_ramp.py::test_the_spike_edges_by_ratio
- AC-4: WHEN no run falls in the 30 days before the week THEN an information flag says the check has no
  reference, whatever the 90 days hold.
  verified: tests/traen/test_audit_ramp.py::test_no_run_in_the_last_30_days_is_an_info_not_a_comparison_with_90_days
- AC-5: WHEN the audited week starts after today THEN the reference holds the runs planned after today and
  never a planned run before today that was not done.
  verified: tests/traen/test_audit_projected_baseline.py::test_the_old_long_run_leaves_the_window_and_the_planned_runs_are_the_reference, tests/traen/test_audit_projected_baseline.py::test_a_planned_run_before_today_that_was_not_done_is_not_in_the_reference
