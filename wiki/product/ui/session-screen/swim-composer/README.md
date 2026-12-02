---
summary: "A swim typed in words comes back as a set table to confirm; a set in doubt is asked about."
intent: active
built: done
depends_on: [completion-tick, swim-reports]
---

# Swim report

On a planned swim no device has recorded, the athlete types what they swam and presses Send, the screen's
primary action, never drawn disabled (pressed empty, it asks for the words); the same card offers
[Mark completed](../completion-tick/README.md) without the sets. The reading runs on the server, so the
athlete can leave and find it where it stands. A clean reading is recorded on that one press, as a set
table. A reading in doubt comes back as a draft, one question per contested set, recorded once answered.
Sent for a session already ticked done, the report upgrades [the tick](../completion-tick/README.md) in place.

The athlete's words are never lost: they stay in the box while it is read, and come back with a reason
when the reading fails. A number is corrected by rewording and sending again. The reading and its checks
are [Data's](../../../data/README.md).

## Works when

- AC-1: WHEN the words read cleanly THEN the swim is recorded on the one press.
  verified: tests/traen/app/test_rest_swim_report.py::test_clean_report_is_written_on_one_press
- AC-2: WHEN the reading fails a check THEN it comes back as a draft and nothing is recorded yet.
  verified: tests/traen/app/test_rest_swim_report.py::test_a_report_the_gate_refuses_comes_back_as_a_draft
- AC-3: WHEN the reading fails THEN the athlete's words come back with the reason.
  verified: tests/traen/app/test_swim_parse_jobs.py::test_a_failed_parse_keeps_the_text_and_says_why
- AC-4: WHEN the swim is planned after today THEN Send is refused before anything is read.
  verified: tests/traen/app/test_rest_swim_report.py::test_refused_on_a_swim_planned_after_today_before_the_model_is_called
