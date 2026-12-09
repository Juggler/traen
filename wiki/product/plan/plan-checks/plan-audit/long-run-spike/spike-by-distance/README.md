---
summary: "The spike also reads the week's farthest planned run by its estimated distance against the farthest recorded run."
intent: active
built: done
---

# Spike by distance

The audit estimates each planned run's distance from the athlete's own lap speeds and compares the farthest
with the farthest run recorded in the 30 days before the week, unrounded, shown to the tenth, saying how the
estimate was made and over how many days of laps. With no estimate for the week's longest run it says which
run and why; recordings in the window with no distance are counted. The flag compares minutes until
[a measurement](spike-agreement/README.md) shows the distance agrees with the source's recorded distance at
least as often; every message names its basis, and the write's dose prints both, the flag's basis first.
WORKLOG D229.

## Works when

- AC-1: WHEN the farthest estimate is 11.001 km against 10.0 km THEN the spike by distance fires, and at
  11.00 km it does not.
  verified: tests/traen/test_audit_spike_distance.py::test_the_edges_on_the_flag_s_basis
- AC-2: WHEN a flag is raised THEN its message names the basis it compared on and prints the other beside it.
  verified: tests/traen/test_audit_spike_distance.py::test_each_message_names_its_basis_and_prints_the_other_beside_it
- AC-3: WHEN a shorter run is planned farther than the longest by minutes THEN the distance reads the farther run.
  verified: tests/traen/test_audit_spike_distance.py::test_the_farthest_estimate_is_read_when_the_longest_by_minutes_has_one
- AC-4: WHEN the longest run has no estimate THEN minutes are compared and the run and the reason are said.
  verified: tests/traen/test_audit_spike_distance.py::test_no_estimate_for_the_longest_run_compares_minutes_and_says_why, tests/traen/test_dose_render.py::test_a_run_with_no_estimate_says_which_and_why
- AC-5: WHEN the dose prints the run spike THEN it prints the minutes and the distance, the flag's basis first.
  verified: tests/traen/test_dose_render.py::test_the_run_spike_prints_the_distance_basis_beside_the_minutes
- AC-6: WHEN a run planned after today is farther than any recorded one THEN it is the reference, the recorded
  farthest beside it.
  verified: tests/traen/test_audit_spike_distance.py::test_a_projected_reference_holds_a_planned_run_s_estimate_with_the_recorded_one_beside_it, tests/traen/test_audit_spike_distance.py::test_a_planned_reference_that_raises_the_run_is_said
