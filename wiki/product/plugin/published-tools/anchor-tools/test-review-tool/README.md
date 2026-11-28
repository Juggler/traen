---
summary: "Recomputes a recorded threshold test: the value to declare, or why it cannot be."
intent: active
built: done
depends_on: [threshold-tests]
---

# test_review

After the athlete does a threshold test, Claude calls this with the test's activity key and protocol,
or for a battery one activity per trial. It recomputes the test from the recorded samples and returns,
for each anchor the protocol measures, the value to declare, whether it is usable, and the refusals and
flags behind that. Claude then declares a usable anchor at exactly that value, with the same activity.

The ramp test is refused, naming the rule it lacks. A protocol with no review is declared with the
athlete's own result instead. What the review checks is Data's. Claude weighs what it cannot see: the
weather, the athlete's feel, and a disagreement with the standing anchor.

## Open questions

- The ramp test is refused because traen has no rule for reading its stage. Should one be written, or the
  refusal kept?

## Works when

- AC-1: WHEN a ramp test is reviewed THEN it is refused with no value, naming the missing rule.
  verified: tests/traen/app/test_battery_review_tool.py::test_ftp_ramp_reviews_to_a_refusal_naming_the_missing_rule_not_an_error
