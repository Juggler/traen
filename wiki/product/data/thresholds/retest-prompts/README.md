---
summary: Says when an anchor is due a retest, can be promoted, should be rejected or waits on missing data.
intent: active
built: done
depends_on: [threshold-estimation, execution-flags]
---

# Retest prompts

The thresholds read lists the actions due, most urgent first:

- **Retest**: an FTP, critical power, threshold pace, critical speed or CSS is stale (very stale is more
  urgent); sessions keep beating their targets ([execution flags](../../matching/execution-flags/README.md));
  or a repeat moved the anchor by a worthwhile amount still inside the test's measured error. An aged-out test
  is named as the result to replace.
- **Promote**: a fresh test result outranks an earlier one. A same-protocol repeat below the smallest worthwhile
  change or inside its measured error gets no promote prompt; zones and load follow the new value (D77).
- **Reject**: a likely high outlier is set aside.
- **Coarse use only**: the anchor rests on a provisional value that is also stale.
- **Data gap**: a sport has no threshold evidence in the last 120 days.

## Open questions

- The 1 % smallest worthwhile change is sourced for cycling power only (E-S29). What bar should pace and CSS use?

## Works when

- AC-1: WHEN an anchor's only test has aged out THEN a retest is listed, naming the result on file, more urgent
  once very stale.
  verified: tests/traen/app/test_thresholds_tool.py::test_a_test_that_aged_out_of_the_read_is_a_retest_naming_what_is_on_file
- AC-2: WHEN a bare number is declared after the test aged out THEN the retest of that test is still listed.
  verified: tests/traen/app/test_thresholds_tool.py::test_a_bare_number_does_not_hide_the_retest_of_the_test_it_cannot_replace
- AC-3: WHEN a sport has no threshold evidence in the last 120 days THEN a high data gap is listed for it.
  verified: tests/traen/app/test_thresholds_tool.py::test_a_sport_with_no_evidence_in_120_days_publishes_its_data_gap_first
