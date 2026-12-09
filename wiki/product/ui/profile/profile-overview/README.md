---
summary: "Physiology, injuries and illnesses: the athlete's own records, what they declared, their episodes and the thresholds."
intent: active
built: partial
---

# Overview

The overview is one sheet: the athlete's name, then Physiology (their sex, what they declared: age,
height, weight, resting heart rate; their maximum heart rate and overnight HRV), their thresholds and
their injuries and illnesses, active and monitored first, then resolved. Each figure's day stands in a
column named once, "Declared" or "Since", in the screens' date form (D214); an episode's onset and end in
"Onset" and "Ended" (D221).

The name and sex are the athlete's own records. A declared value is the latest standing fact declaring it
(D167). Maximum heart rates and thresholds come from [Data](../../../data/README.md); injuries are the
athlete's episodes. The FTP's watts per kilo is over the measured weight of the week to the test, else
over the declared weight, said so (E-S89, E-S126).

## Open questions

- An episode's severity and training impact have no home on the episode; the card shows its type and
  current state instead. Keep it so?

## Works when

- AC-1: WHEN the athlete has declared nothing and has no episode THEN Profile shows their name from their own
  record, the sex row, the thresholds and the zone tables, and no other physiology row or injury.
  verified: tests/traen/pages/dashboard/test_profile.py::test_build_profile_payload_with_nothing_declared_is_the_athletes_own
- AC-2: WHEN the old season row is on record and changes later THEN Profile shows the declared values, each
  with the day it was said, the episodes in order, and nothing from the row.
  verified: tests/traen/pages/dashboard/test_profile.py::test_the_profile_is_the_plan_stores_facts_and_never_the_season_row
- AC-3: WHEN a measured weight lies in the 7 days to the FTP's test THEN the watts per kilo is over it, dated
  by the test's day; with only a declared weight, it says so, and both days are shown.
  verified: tests/traen/pages/dashboard/test_profile.py::test_the_ftp_ratio_is_over_the_measured_week_to_the_test_when_there_is_one, tests/traen/pages/dashboard/test_profile.py::test_the_profile_is_the_plan_stores_facts_and_never_the_season_row
- AC-4: WHEN a section's rows carry days THEN each day stands in one column named once, and no day repeats
  on a row.
  verified: web-tests
- AC-5: WHEN an episode has closed THEN its end stands in the Ended column (a day, or the words given), and an open one's is empty.
  verified: tests/traen/pages/dashboard/test_illness_screens.py::test_the_profile_lists_injuries_and_illnesses_each_with_its_end_day, web-tests
