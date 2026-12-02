---
summary: "Effort, feel, notes and fuelling after the session, saved as typed; what the watch rated is filled in."
intent: active
built: done
depends_on: [session-reports]
---

# After the session

Once a session has an activity behind it, the athlete can say how it went: effort from 1 to 10, feel from
1 (poor) to 5 (great), and notes. From an hour, or when the plan prescribed a fuelling dose, it also offers
what they ate and drank (carbs, fluid, sodium) and any stomach trouble, folded behind one tap, with the
prescribed dose beside it as context. The same record sits on [the Activity screen](../../activity-screen/README.md)
for every activity, a synced one included. [A strength log](../strength-logging/README.md) collects the
same three fields beside its sets. What the watch rated is [filled in](watch-answers/README.md).

Each field saves as it is typed, and the record says Saving or Saved. A field changed leaves the others
alone, and a field cleared is cleared. Soreness and pain are not asked here: pain belongs to [a check-in](../../today/check-in-answers/README.md).
The record's rules are [Data's](../../../data/README.md).

## Works when

- AC-1: WHEN the athlete changes one field THEN the fields already saved stay as they were.
  verified: tests/traen/app/test_rest_session_report.py::test_a_partial_patch_leaves_the_other_fields_alone
- AC-2: WHEN the athlete clears a field THEN its stored value is cleared.
  verified: tests/traen/app/test_rest_session_report.py::test_an_explicit_null_clears_over_the_wire
- AC-3: WHEN a form saves with every field blank THEN no record is made.
  verified: tests/traen/app/test_rest_session_report.py::test_the_cards_BLANK_autosave_writes_NOTHING
- AC-4: WHEN an activity was synced from a device THEN the athlete can still record how it went.
  verified: tests/traen/app/test_rest_session_report.py::test_a_record_can_be_written_to_a_DEVICE_synced_activity
