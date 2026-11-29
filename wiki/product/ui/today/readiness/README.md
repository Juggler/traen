---
summary: "The latest HRV, resting heart rate and sleep against the athlete's own range, marked by the week review's rule."
intent: active
built: done
depends_on: [wellness-baselines, adverse-wellness-day]
---

# Overnight

The Overnight panel shows the latest HRV trend, resting heart rate and sleep against the athlete's own
usual range. It reads the week review's [adverse wellness day](../../../data/wellness/adverse-wellness-day/README.md)
on the latest day with a reading, at most two days back, and dates that day when it is not today. Only on an
adverse day does a row carry the words Off range, on each channel that persists. One channel off on its own,
or one night beyond the band, is a factual line under its row, with no chip. A reading more than two days
old is greyed and dated. The sentence says what was read and names each channel it could not score; it says
all is in range only when all three were scored. It gives no score and no advice, and the load balance
(TSB) stays off it.

## Open questions

- How often does one channel off on its own show on a real athlete's days? The rate is unmeasured (E-S183).

## Works when

- AC-1: WHEN the newest reading is days old THEN it is greyed and dated, and the sentence says when the last one was.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_build_readiness_stale_when_old
- AC-2: WHEN the week review reads the day as adverse THEN exactly its persistent channels carry Off range, and on no other day.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_the_chips_are_the_adverse_days_channels_on_every_day_of_a_series, tests/traen/pages/dashboard/test_readiness.py::test_an_hrv_concern_alone_is_a_line_and_with_a_resting_hr_rise_both_rows_chip
- AC-3: WHEN one channel persists alone, or one night is beyond the band THEN its row has a factual line and no chip.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_one_extreme_night_is_a_dated_line_and_no_chip, tests/traen/pages/dashboard/test_readiness.py::test_a_low_7_day_sleep_score_makes_the_sleep_channel_and_the_line_names_the_score
- AC-4: WHEN last night is not synced yet THEN the day before is read, with its date.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_a_night_not_synced_yet_reads_the_day_before_with_its_date
- AC-5: WHEN a channel has too little history or no reading on the day read THEN the sentence names it and is no all-clear.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_a_channel_too_short_to_score_is_named_and_withholds_the_all_clear, tests/traen/pages/dashboard/test_readiness.py::test_a_channel_with_no_reading_on_the_day_read_is_named
- AC-6: WHEN the athlete has no wellness readings THEN Today shows no Overnight panel.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_build_readiness_none_on_empty_db
