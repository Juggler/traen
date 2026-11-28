---
summary: "Physiology and injuries: the athlete's own records, what they declared, their episodes and the thresholds."
intent: active
built: partial
---

# Overview

The overview opens with the athlete's name, marked read-only. Physiology lists their sex, then what they
declared (age, height, weight, resting heart rate), their maximum heart rate and their overnight HRV. Then
their thresholds, and then their injuries: active and monitored ones first, each with its onset, type and
current state, then the resolved ones.

The name and sex are the athlete's own records. A declared value is the latest standing fact declaring it
(WORKLOG D167), with the day it was said or "date not stated". Maximum heart rates and thresholds come from
[Data](../../../data/README.md); injuries are the athlete's episodes. The FTP's watts per kilo is over the
measured weight of the week to the test, else the declared one, each dated (E-S89, E-S126). The old season
row is not read (D166).

## Open questions

- An episode's severity and training impact have no home on the episode; the card shows its type and
  current state instead. Keep it so?

## Works when

- AC-1: WHEN the athlete has declared nothing and has no episode THEN Profile shows their name from their own
  record, the sex row, the thresholds and the zone tables, and no other physiology row or injury.
  verified: tests/traen/pages/dashboard/test_profile.py::test_build_profile_payload_with_nothing_declared_is_the_athletes_own
- AC-2: WHEN the old season profile was carried over and the row changes later THEN Profile shows the carried
  values, each with its first day on record, the episodes in order, and nothing from the row.
  verified: tests/traen/pages/dashboard/test_profile.py::test_the_profile_is_the_carried_facts_and_never_the_season_row
- AC-3: WHEN a measured weight lies in the 7 days to the FTP's test THEN the watts per kilo is over it, dated;
  with only a declared weight, both days are shown.
  verified: tests/traen/pages/dashboard/test_profile.py::test_the_ftp_ratio_is_over_the_measured_week_to_the_test_when_there_is_one, tests/traen/pages/dashboard/test_profile.py::test_the_profile_is_the_carried_facts_and_never_the_season_row
