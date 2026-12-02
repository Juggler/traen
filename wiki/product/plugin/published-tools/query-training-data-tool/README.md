---
summary: "One read-only SQL query over a snapshot of the athlete's own data, answered as rows."
intent: active
built: partial
---

# query_training_data

Claude counts, compares and lines up many sessions or days in one SQLite query, the calculations the
fixed reads cannot do (WORKLOG D206). The query reads a copy of the calling athlete's own data, taken in
one instant: their activities, laps and pool lengths, zones, mornings, load curve, plan, threshold
periods and best efforts, and a weekly summary by sport. A data dictionary table gives each column's
unit, grain and joins.

The tool's definition says what the answer and a refusal carry; the snapshot's rules are in its
module's docstring. Published in plugin 3.3.0 after the paired data quiz (WORKLOG D206 has the
result); each query runs in a process of its own, killed at its time limit.

## Works when
- AC-1: WHEN two athletes ask the same query THEN each reads only their own rows, from a fresh snapshot or the cache.
  verified: tests/traen/app/test_query_training_data.py::test_each_athlete_reads_only_its_own_rows, tests/traen/app/test_query_training_data.py::test_the_cache_serves_each_athlete_its_own_snapshot_until_its_version_moves
- AC-2: WHEN the athlete's data changes THEN the next query reads a new snapshot, and a change made during a build waits for the next.
  verified: tests/traen/app/test_query_training_data.py::test_the_cache_serves_each_athlete_its_own_snapshot_until_its_version_moves, tests/traen/app/test_query_training_data.py::test_a_write_during_a_build_reaches_the_next_snapshot_not_this_one
- AC-3: WHEN more rows exist than asked for, or the answer passes 40,000 characters THEN the note says so and the rows stop at a row boundary.
  verified: tests/traen/app/test_query_training_data.py::test_the_note_opens_with_today_and_the_data_time_and_says_when_more_rows_exist, tests/traen/app/test_query_training_data.py::test_an_answer_is_cut_at_a_row_boundary_at_40000_characters
- AC-4: WHEN a query returns no rows or fails THEN the answer names each table's date span, or the columns of the tables it named.
  verified: tests/traen/app/test_query_training_data.py::test_no_rows_names_each_tables_span_and_the_queried_tables_columns, tests/traen/app/test_query_training_data.py::test_an_error_names_the_columns_of_the_tables_the_query_named
- AC-5: WHEN a query reaches for a write, another database, the schema, an unlisted function, a runaway loop or unbounded memory THEN it is refused.
  verified: tests/traen/app/test_query_training_data.py::test_a_statement_that_is_not_one_select_is_refused, tests/traen/app/test_query_training_data.py::test_the_authorizer_refuses_what_a_select_reaches_for, tests/traen/app/test_query_training_data.py::test_a_runaway_recursion_and_a_huge_cross_join_are_stopped, tests/traen/app/test_query_training_data.py::test_memory_is_bounded
- AC-6: WHEN a snapshot table gains, loses or renames a column THEN the data dictionary changes with it.
  verified: query-dictionary, tests/traen/app/test_query_training_data.py::test_the_data_dictionary_covers_exactly_the_snapshots_columns
