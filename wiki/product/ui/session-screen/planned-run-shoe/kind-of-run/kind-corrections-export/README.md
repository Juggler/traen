---
summary: "The athlete's kind corrections, exported outside the repository as cases the shoe-pick eval reads."
intent: active
built: done
depends_on: [kind-of-run]
---

# The corrections as test data

An operator command writes one case per run whose kind the athlete corrected, while the correction still
stands: the session as the model saw it, the model's kind and the athlete's. The file goes outside the
repository, which the command refuses otherwise, and in the form the shoe-pick eval reads real sessions in.
It prints counts only and reads nothing it may not: it runs on the read-only role. The file is never
copied into the repository's corpus: the eval reads it from outside. It never carries shoe names or ids,
distances, the athlete's identity, or notes or reports beyond the planned session itself.

## Works when

- AC-1: WHEN the operator exports the corrections THEN each is one eval case and only counts are printed.
  verified: tests/traen/test_shoe_kind_export.py::test_the_command_writes_one_eval_case_per_corrected_run_and_prints_counts_only
- AC-2: WHEN the path is inside the repository THEN the command refuses and writes nothing.
  verified: tests/traen/test_shoe_kind_export.py::test_a_path_inside_the_repository_is_refused
- AC-3: WHEN it runs in a read-only transaction THEN it reads its cases, and no secret table.
  verified: tests/traen/test_shoe_kind_export.py::test_the_export_reads_in_a_read_only_transaction_and_no_secret_table
