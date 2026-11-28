---
summary: "Records what the athlete says about a done activity; their RPE outranks the watch's and the plan's."
intent: active
built: done
depends_on: [session-reports]
---

# record_session_report

After a done activity, synced or logged, Claude records what the athlete says of it: their session RPE
(1 to 10), feel (1 to 5), notes, and fuelling (carbohydrate, fluid, sodium and stomach trouble) as
totals for the session, not per hour. A synced activity is re-read from the device on every re-transform,
so this report, or the app's own form, carries the athlete's RPE to it; it outranks the watch's rating.

A field left out is untouched, a null clears it, and an empty report writes nothing. Claude records only
what the athlete said: an inferred RPE would count as observed.

## Works when

- AC-1: WHEN a report leaves a field out THEN that field keeps its value, and a null clears it.
  verified: tests/traen/app/test_session_report_tool.py::test_fields_set_stay_and_clear_as_the_patch_says
- AC-2: WHEN the report is empty THEN nothing is written and the answer says so.
  verified: tests/traen/app/test_session_report_tool.py::test_an_empty_object_writes_nothing
