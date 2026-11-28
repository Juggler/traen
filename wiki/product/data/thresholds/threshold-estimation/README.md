---
summary: "Picks one value per anchor from the evidence, with one status: current, provisional, stale or unsupported."
intent: active
built: done
---

# Threshold estimation

The selection ranks each candidate by its source (a lab test, a protocol test, a race, a workout, traen's own
estimate, a vendor estimate, a bare declaration), then freshness, supporting efforts and recency. A fresh,
good race replaces a stale test. Each anchor gets one status. **Current**: it sets zones and targets.
**Provisional**: a bare number, an estimate or a disputed value, shown, setting no zone or target; only traen's
own LTHR estimate also scores load. **Stale**: the best evidence is past its band (from 99 days for FTP,
threshold pace and CSS); run, ride load fall back on it. **Unsupported**: nothing usable in a year.

With no LTHR on file or only a bare number, traen estimates one: the median best steady 20-min HR of 3 hard
sessions in 90 d; it scores load, classifies sessions.

## Works when

- AC-1: WHEN a lab test and a declared protocol result exist for one anchor THEN the lab test is selected.
  verified: tests/traen/analytics/threshold_state/test_declare_protocol.py::test_lab_test_still_outranks_a_declared_protocol_result
- AC-2: WHEN a test has aged past its band and a newer bare number exists THEN the anchor reads stale, and the
  number is named beside it.
  verified: tests/traen/app/test_toolkit_threshold_surface.py::test_a_stale_test_beside_a_newer_bare_number_is_stale_and_names_the_number
- AC-3: WHEN an anchor is stale THEN every tool states the same status for it.
  verified: tests/traen/app/test_toolkit_threshold_surface.py::test_the_stale_ftp_is_stated_the_same_way_by_every_tool
