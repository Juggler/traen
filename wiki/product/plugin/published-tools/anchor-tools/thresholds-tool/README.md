---
summary: "Each anchor's status, value and source, the zones targets name, and the actions due."
intent: active
built: done
depends_on: [zones]
---

# thresholds

Claude reads this before writing intensity targets. For bike, run, swim or all three, it returns each
anchor's status (current, provisional, stale or unsupported), its value, source and confidence, and
whether it sets zones. The status is the same word every other tool states. A stale anchor's row names
the stale evidence; it sets no zone or target, but load may still score on it.

It also returns the training zones a session target may name, with their bounds on today's anchors, and
the actions due: a retest, a candidate to promote, a gap in the data. declare_threshold records a new
value; test_review comes first for a recorded test.

## Works when

- AC-1: WHEN the zones are read THEN their names are exactly those a session target may use, with bounds
  on the athlete's anchors.
  verified: tests/traen/app/test_thresholds_tool.py::test_the_read_serves_the_zones_a_session_target_names
