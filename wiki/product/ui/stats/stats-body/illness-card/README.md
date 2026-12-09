---
summary: How often and when the athlete was ill, as recorded, year by year.
intent: active
built: done
depends_on: [illness-record]
---

# Illness card

The last Body card. Its number is the illnesses that began this year, its caption the days ill this year.
Its list gives each year its illnesses and days ill (an illness counts once, in its first day's year; its
days count where they fall), then each illness, newest first: its days, or "ongoing", what it was and its
days ill, opening its first day's Calendar week. An onset given in words closes the list as "Date not
stated", with no days. "Days ill", never time lost (E-S199); no month strip, since a month has no page
(D217). With no illness, the card says none is recorded; where the plan store cannot be read, there is no
card (WORKLOG D221).

## Works when

- AC-1: WHEN illnesses are recorded THEN this year's count and days ill lead, each year is counted by first day and days where they fall, and the list runs newest first.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_the_illness_card_counts_this_year_and_each_year_and_lists_each_newest_first, web-tests
- AC-2: WHEN a row is opened THEN its first day's week opens on the Calendar.
  verified: web-tests
- AC-3: WHEN an illness is open, or last year has one THEN the sentence gives its days so far, or this year's days ill against last year's.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_the_illness_card_counts_this_year_and_each_year_and_lists_each_newest_first, tests/traen/pages/dashboard/test_illness_screens.py::test_the_sentence_compares_with_last_year_else_names_the_newest
- AC-4: WHEN an onset was given in words THEN it is listed as date not stated, with no days.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_an_illness_given_only_in_words_is_listed_with_no_day
- AC-5: WHEN no illness is recorded THEN the card says so; WHEN the plan store cannot be read THEN there is no card.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_with_no_illness_the_card_says_so_and_no_chart_has_a_band, tests/traen/pages/dashboard/test_illness_screens.py::test_a_role_that_cannot_read_the_store_has_no_bands_and_no_illness_card
- AC-6: WHEN a phone shows the card THEN it fits one screen, every row a 44 px target.
  verified: tests/traen/e2e/test_stats_cards.py::test_every_card_chip_and_range_fits_a_phone
