---
summary: Catches arithmetic a model gets wrong, and paces past what CSS allows, before anything is kept.
intent: active
built: done
---

# Report checks

Every parsed report passes fixed checks, with no model, before any write. They catch what a
model gets wrong while reading fluently, such as a send-off read as a rest or a pace put on the wrong
distance. They bound paces and never compute them.

A stated work pace far from the athlete's CSS is refused as a slip. An estimated pace out of a wider band
is asked about only when it moves their pace-weighted measure. A rep of 50 m or
less may go up to 1.85 times CSS. Time the sets leave over is dead time; only swimming over a minute past the stated total is an
error. Much unaccounted time, or a missed stated distance, asks whether a set was missed. An
ambiguity reaches the athlete only when its readings differ in that measure or structure. A report with nothing
to ask is recorded at once.

## Works when

- AC-1: WHEN the sets swum add up to more than the stated time THEN the report is refused, and time left
  over refuses nothing.
  verified: tests/traen/test_swim_report.py::test_overrun_blocks_but_a_short_session_does_not
- AC-2: WHEN a stated work pace was put on the wrong distance THEN the report is refused.
  verified: tests/traen/test_swim_report.py::test_unit_slip_on_a_stated_work_pace_blocks
- AC-3: WHEN a send-off is shorter than the swim it starts THEN the report is refused.
  verified: tests/traen/test_swim_report.py::test_send_off_below_work_blocks
- AC-4: WHEN an estimated pace is implausible THEN the athlete is asked only if it moves the pace-weighted measure.
  verified: tests/traen/test_swim_report.py::test_an_out_of_band_inferred_pace_that_moves_no_load_only_informs, tests/traen/test_swim_report.py::test_an_out_of_band_inferred_pace_that_moves_load_is_asked
- AC-5: WHEN an ambiguity changes neither that measure nor structure THEN the athlete is not asked.
  verified: tests/traen/test_swim_report.py::test_load_neutral_ambiguity_is_downgraded_to_info
- AC-6: WHEN much of the stated time is unaccounted for THEN the athlete is asked whether a set was
  missed.
  verified: tests/traen/test_swim_report.py::test_large_dead_time_asks_about_a_missed_set
