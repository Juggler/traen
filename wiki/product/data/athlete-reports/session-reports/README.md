---
summary: RPE, feel, notes and fuelling totals on a done activity; a field left out stays as it was.
intent: active
built: done
depends_on: [perceived-effort]
---

# Session reports

The athlete reports on any done activity from the app's form, through their Claude, or when logging it.
A report holds the session's [effort](../../intensity/perceived-effort/README.md) from 1 to 10, the
overall feel from 1 (poor) to 5 (great), notes, and fuelling: the carbohydrate, fluid and sodium taken
during the session as totals, gut symptoms from 0 to 10, and a note. Only a report brings the athlete's
rating to a recorded activity.

A field left out stays as it was, an explicit empty clears it, and a blank form writes nothing.
Fuelling rates per hour are derived from the duration and shown beside that duration's planning band,
a reference and never a verdict on whether it was enough. Soreness and pain are not on
the form: soreness peaks a day or two later and would be charged to the wrong session; pain belongs to a
check-in.

## Works when

- AC-1: WHEN a report leaves a field out THEN that field stays as it was, and an explicit empty clears
  one.
  verified: tests/traen/test_session_report.py::test_an_explicit_null_clears_while_an_absent_field_is_left_alone
- AC-2: WHEN a blank form is saved on an activity with no report THEN no report is written.
  verified: tests/traen/test_session_report.py::test_a_BLANK_patch_in_the_clients_wire_shape_creates_NO_row
- AC-3: WHEN the athlete reports a 0 THEN it is kept as an answer.
  verified: tests/traen/test_session_report.py::test_a_zero_is_a_value_and_NOT_blank
- AC-4: WHEN fuelling totals are reported THEN rates per hour are derived and nothing judges them.
  verified: tests/traen/test_session_report.py::test_fuelling_rates_are_derived_and_the_band_is_context_not_a_verdict
- AC-5: WHEN the activity is transformed again THEN its report stays on it.
  verified: tests/traen/test_session_report.py::test_report_survives_a_retransform_AND_the_activity_id_actually_moved
