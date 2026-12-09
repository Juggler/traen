---
summary: An illness the athlete reports, its days counted one way for every reader.
intent: active
built: partial
depends_on: [declared-facts, wellness-baselines, execution-flags]
---

# Illness record

An illness is recorded as the athlete reports it, on the report's fact, never from data alone. It covers each
day from its onset through its last day with symptoms, both included: an open one counts through today, a
resolved one with no last day stated, or a stored last day before the onset, its onset day, a withdrawn one or
an onset in words none; overlapping ones hold each day once, under the newest onset. A last day before the onset
is refused.

Every reader takes these days from one rule (WORKLOG D221): the wellness baselines, the week's overreach
reading, and what Claude sees by id and days, never words, in wellness, week_review and query data. A read
that cannot see the plan store says it left illness out; the advisors' export never holds it. Today, Stats
and Profile show it.

## Works when

- AC-1: WHEN an illness closes on its onset day, or is resolved with no last day stated, THEN it counts one day,
  and once by its onset; a withdrawn one counts none.
  verified: tests/traen/plan_items/test_illness_days.py::test_an_illness_closed_on_its_onset_day_counts_one_day, tests/traen/plan_items/test_illness_days.py::test_a_resolved_illness_closed_not_stated_counts_its_onset_day_alone, tests/traen/analytics/test_query_snapshot_illness.py::test_a_resolved_illness_with_no_last_day_stated_counts_once_by_its_onset_with_one_day, tests/traen/plan_items/test_illness_days.py::test_a_withdrawn_illness_counts_no_day_and_is_not_listed
- AC-2: WHEN an illness is open or monitored with no dated last day THEN it counts through today; a dated last
  day stops it there.
  verified: tests/traen/plan_items/test_illness_days.py::test_an_open_illness_counts_through_today_and_no_further, tests/traen/plan_items/test_illness_days.py::test_a_monitored_illness_with_no_dated_closing_counts_through_today, tests/traen/plan_items/test_illness_days.py::test_a_monitored_illness_with_a_dated_closing_stops_there
- AC-3: WHEN two illnesses overlap THEN each day counts once, under the newest onset.
  verified: tests/traen/plan_items/test_illness_days.py::test_overlapping_illnesses_hold_each_day_once_the_newest_onsets
- AC-4: WHEN a last day before the onset is written THEN the write is refused and the store is unchanged; an
  episode stored so still reads, the illness counting its onset day.
  verified: tests/traen/plan_items/test_illness_days.py::test_the_closing_order_check_refuses_a_closed_on_before_the_onset_only, tests/traen/plan_items/test_illness_days.py::test_the_write_refuses_a_closed_on_before_the_onset, tests/traen/plan_items/test_illness_days.py::test_a_stored_episode_closed_before_its_onset_still_parses_and_is_read
- AC-5: WHEN the wellness, week and query reads name ill days THEN they name the rule's days, and nothing else
  reads an illness's dates.
  verified: tests/traen/app/test_illness_tool_reads.py::test_the_wellness_week_and_query_readers_agree_on_the_ill_days, illness-days
- AC-6: WHEN the plan store cannot be read, or the advisors' export runs THEN illness is left out, and a read
  says so.
  verified: tests/traen/plan_items/test_illness_days.py::test_on_a_real_role_fenced_from_the_store_the_wellness_read_runs_without_illness, tests/traen/analytics/test_query_snapshot_illness.py::test_a_role_that_cannot_read_the_store_leaves_the_column_out_and_says_so, tests/traen/analytics/test_query_snapshot_illness.py::test_the_export_never_reads_the_store_and_holds_no_illness
