---
summary: "What the athlete or a clinician said: word for word or marked relayed, with the day it was said."
intent: active
built: done
---

# Declared facts

A fact is what the athlete or a clinician said, word for word or marked relayed, with the day it was said.
Undated history says "not stated": it is never given another day, and a day learned later makes a new
fact. A fact's words, speaker and day never change. A fact is kept apart from Claude's readings of the
data and from rules. A health record is closed or withdrawn only on the athlete's word. A concern Claude
raises from data is never written as a report: it is a [hypothesis](../hypotheses/README.md). Menstrual,
gynaecological, pregnancy, breast or pelvic-floor status is never asked about because of a profile; it is
recorded when the athlete raises it, in their words.

## Works when

- AC-1: WHEN a statement has no day THEN the fact prints "date not stated", and dating it later is refused.
  verified: tests/traen/plan_items/test_history_and_silence.py::test_an_undated_fact_round_trips_and_prints_and_is_never_given_a_day, tests/traen/plan_items/test_history_and_silence.py::test_dating_either_later_is_sealed
