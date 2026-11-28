---
summary: "Records a threshold the athlete tested or states; a bare number never sets zones."
intent: active
built: done
depends_on: [declared-thresholds]
---

# declare_threshold

Records an anchor's value as a candidate traen weighs. Claude names the sport, the anchor, the value in
its unit (watts, beats per minute, or a pace per km or per 100 m), the protocol the athlete ran, the test's
day and a note of what it weighed.

The evidence sets what the value can do. A bare number without a protocol is kept but never sets zones,
targets or load. A named protocol is a self-reported test: it sets zones and targets while
selected and not stale. With the reviewed activity, the value is recomputed from the samples and refused if it disagrees; LTHR is accepted only this way. An anchor and
protocol that do not pair are refused, naming the valid ones. A repeat is recognised and writes nothing.
The answer says how the anchor is selected now and which activities it reaches.

## Open questions

- Every declaration is stamped as made at the command line, whichever surface made it: keep or fix?

## Works when

- AC-1: WHEN a value is declared without a protocol THEN it is kept but sets no zones.
  verified: tests/traen/app/test_declare_threshold_tool.py::test_declare_without_protocol_stays_manual_entry_and_unusable
- AC-2: WHEN a reviewed value disagrees with the test's samples THEN it is refused.
  verified: tests/traen/app/test_declare_threshold_tool.py::test_a_reviewed_pace_that_disagrees_with_the_file_is_refused_by_the_tool
- AC-3: WHEN an LTHR is typed in rather than reviewed from a test THEN it is refused.
  verified: tests/traen/app/test_declare_threshold_tool.py::test_a_typed_in_lthr_is_refused_by_the_tool
