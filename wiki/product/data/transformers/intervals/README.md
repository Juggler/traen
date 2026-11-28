---
summary: Classifies each lap by the athlete's zones as warm-up, work, recovery or cool-down.
intent: active
built: done
depends_on: [zones]
---

# Intervals

Each lap of at least 30 seconds is placed in one of the athlete's zones for its sport: power on a ride
with a power meter, pace on a run or swim, heart rate otherwise. Another sport's zones are never
borrowed, and a sport other than ride, run or swim reads none.

A lap is low when its zone tops out at or below 76 % of FTP, 89 % of threshold speed or 85 % of
threshold heart rate, so a heart-rate Z2 or swim Endurance lap is work. When some lap is work, a low
first lap is the warm-up, a low last lap the cool-down and a low lap beside work a recovery; with no work
lap every lap stays unclassified, and so does a low lap next to no work. Without zones,
laps are read against the session's own median. A set's band is the one most of its efforts were in,
and a tie goes to the band seen first.

## Open questions

- A heart-rate Z2 or swim Endurance lap reads as work here. Should those laps read low, as the intensity
  table has them? (The title's pressed-lap parts draw heart rate's line at Z3, E-S119.)

## Works when

- AC-1: WHEN laps run easy, hard, easy, hard, easy, hard, easy THEN they read warm-up, work, recovery,
  work, recovery, work, cool-down.
  verified: tests/traen/transformers/test_interval_detector.py::TestSplitTypeDerivation::test_classic_interval_session
- AC-2: WHEN a low lap sits between two other low laps THEN it is unclassified, not a recovery.
  verified: tests/traen/transformers/test_interval_detector.py::TestSplitTypeDerivation::test_recovery_not_adjacent_to_work_becomes_unclassified
- AC-3: WHEN a lap lasts under 30 seconds THEN it gets no zone.
  verified: tests/traen/transformers/test_interval_detector.py::TestSplitTypeDerivation::test_short_split_unclassified
- AC-4: WHEN a ride has only another sport's heart-rate zones THEN its laps are not classified on them.
  verified: tests/traen/transformers/test_interval_detector.py::TestPerSportZoneScoping::test_bike_does_not_classify_against_another_sports_hr_zones
- AC-5: WHEN no lap of an activity is work THEN no lap is a warm-up, cool-down or recovery.
  verified: tests/traen/transformers/test_interval_detector.py::TestNoWorkNoFrame::test_ten_easy_laps_have_no_warmup_cooldown_or_recovery
