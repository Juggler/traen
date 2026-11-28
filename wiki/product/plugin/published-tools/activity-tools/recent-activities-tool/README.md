---
summary: "The activities as a table, newest first, filtered by date, sport or title."
intent: active
built: done
---

# recent_activities

The list of what the athlete did, synced and self-reported alike, newest first. Each row has the activity
key, the athlete's local date, sport, title, minutes, kilometres, load, RPE, whether it has notes, and
the key of any row it may count twice with.

Claude can filter by first and last day (inclusive, on the athlete's calendar), by sport, and by part of
the title in any case. The filters apply before the row limit, so an old test is found in one call. When
the rows used heart-rate sensors that do not compare, such as a chest strap and a wrist sensor, a note
says so. activity_detail reads one row in full.

## Works when

- AC-1: WHEN a filter is given THEN it applies before the row limit.
  verified: tests/traen/app/test_toolkit_activity_reads.py::test_the_list_filters_by_day_sport_and_title_before_the_limit
- AC-2: WHEN the first day is after the last THEN the call is refused, naming both.
  verified: tests/traen/app/test_toolkit_activity_reads.py::test_since_after_until_is_refused
