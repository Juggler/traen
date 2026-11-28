---
summary: Removing a self-report keeps its words and sets; a new tick brings them back.
intent: active
built: done
depends_on: [report-supersession]
---

# Un-tick keeps words

Un-ticking a session, or deleting a self-report, removes the activity, and its load and stats go with
it. What the athlete wrote stays: the session report is kept detached, naming the session it was on, and
a strength set log is kept verbatim. Nothing reads them while they wait.

Ticking that session again brings back the newest report; a value the form sends wins its field, and a
blank clears nothing. It also brings back the newest set log that still fits the plan, its sets and its
duration, and a set the tick states wins. A recording of the session takes the kept report on its first
transform, if it would [replace](../report-supersession/README.md) a report for that session and holds
none of its own. A report already on an activity is never overwritten.

## Works when

- AC-1: WHEN the athlete un-ticks a session they reported on THEN the activity and its load are gone and
  the report is kept, detached.
  verified: tests/traen/test_session_report_detach.py::test_an_untick_deletes_the_activity_and_keeps_the_report_detached
- AC-2: WHEN that session is ticked again THEN the kept report comes back on it unchanged.
  verified: tests/traen/test_session_report_detach.py::test_a_re_tick_re_attaches_the_report_and_it_says_what_it_said
- AC-3: WHEN a logged strength session is un-ticked THEN its set log is kept verbatim.
  verified: tests/traen/test_strength_log_kept.py::test_an_untick_keeps_the_payload_verbatim_and_says_how_many_sets
- AC-4: WHEN it is ticked again with nothing stated THEN its sets, duration and load come back as they were.
  verified: tests/traen/test_strength_log_kept.py::test_a_plain_re_tick_restores_the_sets_and_the_duration_and_reads_as_it_did
