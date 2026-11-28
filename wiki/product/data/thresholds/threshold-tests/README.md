---
summary: The protocol tests a plan can prescribe, and the gates a recorded test must pass before its value counts.
intent: active
built: done
depends_on: [threshold-estimation, declared-thresholds]
---

# Threshold tests

A test is a planned session that names its protocol: a 20-minute FTP test, a 30-minute threshold-pace run,
a 400 and 200 m CSS swim, a critical-power or critical-speed battery, among others. Once done, its recording
can be reviewed: traen recomputes the value from the samples and says whether it is usable.

A sustained test needs one clear work lap, at least 90 % sensor coverage, an effort rated 8 or more, even pacing
across its quarters and no material fade. Its LTHR also needs a paired heart-rate sensor and a steady
trace. A test more than 10 % at 0 W is refused as not sustained; when coasting alone tips a pacing gate, the
refusal says so and suggests a trainer, a flat road or a steady climb. A
battery counts only when complete, its trials at least 48 hours apart within 10 days.

## Open questions

- The ramp test can be prescribed but has no review rule: it is refused by name. Should it get one?
- Two durability protocols can be prescribed but nothing reads their result since WP30: keep, retire, or
  give them a reader?

## Works when

- AC-1: WHEN a ramp test is reviewed THEN it is refused, naming the rule the protocol lacks.
  verified: tests/traen/analytics/threshold_state/test_protocol_reviews.py::test_ftp_ramp_is_refused_with_the_missing_stage_rule_named
- AC-2: WHEN a battery is reviewed without one of its trials THEN it is refused, naming the missing trial.
  verified: tests/traen/analytics/threshold_state/test_protocol_reviews.py::test_a_partial_battery_is_refused_with_the_missing_trial_named
- AC-3: WHEN coasting alone tips a pacing gate THEN the test is refused, naming the coasting share and a
  trainer, a flat road or a steady climb.
  verified: tests/traen/analytics/threshold_state/test_coasting_refusal.py::test_a_hilly_outdoor_test_is_refused_as_ridden_with_coasting
