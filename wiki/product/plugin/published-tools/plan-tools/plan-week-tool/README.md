---
summary: "The planned sessions over a date range, by week, with what changed and why."
intent: active
built: done
---

# plan_week

Claude reads the plan here, from a start date to an end date: this week by default, at most 92 days. It
returns the whole plan's first and last planned days; each ISO week's session count and minutes, with
what changed in it since it was first written and the reason for each change; and the sessions as a
table of date, weekday, id, sport, title, minutes and workout type.

A new conversation reads that drift before it cuts again, because small cuts add up to a week-level
change. Asked for the full form (at most 14 days), it gives each session as exactly one put_sessions item,
its text and its revision token, so a read is edited and sent back whole.

## Works when

- AC-1: WHEN a week was changed after it was first written THEN its row lists each change with its
  reason.
  verified: tests/traen/app/test_plan_reads_dated.py::test_each_week_shows_its_drift_since_it_was_first_written_and_why
- AC-2: WHEN a range is longer than 92 days, or 14 in the full form, THEN the call is refused, naming the
  limit.
  verified: tests/traen/app/test_plan_reads_dated.py::test_the_ranges_are_bounded_and_ordered
- AC-3: WHEN the full form's sessions are sent back whole THEN nothing changes; WHEN one's text is edited
  first THEN that session is updated.
  verified: tests/traen/app/test_put_sessions.py::test_the_full_read_round_trips_into_put_sessions_unchanged
