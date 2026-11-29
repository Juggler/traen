---
summary: Names a session's main training stimulus from the minutes of its work in each intensity band.
intent: active
built: done
depends_on: [bout-detector]
---

# Primary adaptation detector

The detector reads the [bout detector's](../bout-detector/README.md) minutes of work in each band and
names the main stimulus: endurance, tempo, threshold, VO2max or sprint. A harder band's minutes weigh
more; a band needs 3 minutes to lead. A second stimulus is named when it holds enough time; two bands
within a tenth in weighted minutes, the second with 10 minutes or more, are mixed.

Above-threshold time inside one unbroken effort over 8 minutes counts as threshold for the label, as
VO2max intensity lasts only minutes; the stored minutes stay as measured. An easy session of at most an
hour, a load of at most 40 where one was measured and under 5 minutes above the lower boundary is
recovery; with too little work to read a band, the rest is endurance. A race is never inferred. It
names each recorded session's [type](../session-type/README.md).

## Works when

- AC-1: WHEN above-threshold work runs unbroken for 9 minutes THEN it reads threshold, and for exactly 8
  minutes VO2max.
  verified: tests/traen/transformers/test_vo2max_effort_rule.py::TestTheEffortRule::test_9_min_above_threshold_reads_threshold, tests/traen/transformers/test_vo2max_effort_rule.py::TestTheEffortRule::test_exactly_8_min_above_threshold_reads_vo2max
- AC-2: WHEN an hour's easy ride holds one 30-second surge THEN it still reads endurance.
  verified: tests/traen/transformers/test_domain_classifier.py::TestMinDomainThresholds::test_brief_severe_surge_ignored_for_primary
- AC-3: WHEN a 30-minute easy session carries little load THEN it reads recovery.
  verified: tests/traen/transformers/test_domain_classifier.py::TestVolumeGate::test_short_easy_ride_low_load_is_recovery
- AC-4: WHEN any session is read THEN it is never labelled a race.
  verified: tests/traen/transformers/test_domain_classifier.py::TestPrimaryLabel::test_no_race_label_exists_to_be_asked_for
