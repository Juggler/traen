---
summary: "Marks a session done as a self-report; locked once a recording completes it."
intent: active
built: done
depends_on: [self-reports, untick-keeps]
---

# Completion tick

Mark completed records that the athlete did a session their watch did not record. It is a real
self-reported activity shaped like the planned session (its day, duration and estimated load), so it
counts in load and Stats like any other, by [Data's](../../../data/README.md) manual path. Unticking
removes that self-report and its load. The [words](../session-report-form/README.md) and
[sets](../strength-logging/README.md) the athlete recorded on it are kept aside, and a new tick brings
them back.

Pressed, the tick stays put, drawn calm, and the activity it made appears under it as a quieter control.
On a swim it sits in the report's card. Once a device recording has completed the session, the tick
becomes a line saying the watch recorded it. A session planned after today offers no tick, nor does a
strength session not yet done: it completes by its logged sets.

## Open questions

- An untick and re-tick has never been tried on production. Who tries it, and when?

## Works when

- AC-1: WHEN the athlete ticks a session planned after today THEN it is refused and nothing is written.
  verified: tests/traen/app/test_rest_interactions.py::test_a_session_planned_after_today_is_refused_and_writes_nothing
- AC-2: WHEN a synced recording has already completed the session THEN a tick is refused.
  verified: tests/traen/test_manual_activity.py::test_materialize_refused_when_device_recorded
- AC-3: WHEN the athlete unticks and ticks again THEN the words they wrote after the session come back.
  verified: tests/traen/e2e/test_unticking_keeps_the_report.py::test_a_report_card_comes_back_with_its_words_on_a_re_tick
- AC-4: WHEN the athlete taps Mark completed THEN the tick keeps its place, calm, and nothing in the accent
  lands under the thumb, whether or not the browser anchors its scroll.
  verified: tests/traen/e2e/test_screen_floor.py::test_marking_a_run_completed_lands_nothing_new_under_the_thumb
