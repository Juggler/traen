---
summary: "How the body is answering, night by night."
intent: active
built: done
depends_on: [wellness-baselines, illness-record]
---

# Body

How the body is answering, night by night. Each night is a point; a range of a year or more draws weekly
means instead. A 7-day line breaks where too few nights stand behind it.

- HRV: nightly HRV with the watch's 7-day average, against the baseline.
- Resting heart rate: nightly resting heart rate with its 7-day mean, against the baseline.
- Sleep: nightly sleep with its 7-day mean, against the baseline.
- Weight: the readings alone, with no line drawn between them.

The baseline is the median of the 28 nights before the last seven, as on Today (WORKLOG D234).

Each recorded illness is a light band behind the HRV, resting heart rate and sleep charts, over its days at
every range, named Ill in a key under the plot and in the readout (WORKLOG
D221). The Illness card closes the chapter.

## Works when

- AC-1: WHEN an illness is recorded THEN HRV, resting heart rate and sleep draw it as a band behind the readings, and weight does not.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_each_illness_is_a_band_behind_the_three_night_charts_and_not_weight, web-tests
- AC-2: WHEN a range draws each week's mean THEN a band still covers its illness's days, and overlapping illnesses are one band.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_a_band_reaches_back_as_far_as_the_weekly_means_and_two_illnesses_on_one_day_are_one_band, web-tests
- AC-3: WHEN a band is drawn THEN Ill names it in the key under the plot and in the readout of a night inside it.
  verified: web-tests
- AC-4: WHEN no illness is recorded, or the plan store cannot be read THEN no band is drawn.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_with_no_illness_the_card_says_so_and_no_chart_has_a_band, tests/traen/pages/dashboard/test_illness_screens.py::test_a_role_that_cannot_read_the_store_has_no_bands_and_no_illness_card
- AC-5: WHEN a 7-day line is drawn THEN its baseline is the median of the 28 nights before its seven, the one Today reads that 7-day mean against.
  verified: tests/traen/pages/dashboard/test_stats_body.py::test_the_7_day_line_is_drawn_against_the_reference_today_reads_it_on
