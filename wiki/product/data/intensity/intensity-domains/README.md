---
summary: One table per sport that maps each training zone to an intensity band and a low, mid or high domain.
intent: active
built: done
depends_on: [zones]
---

# Intensity domains

A sport's zones are the athlete's own set where declared, else the sport's defaults. Every zone maps to
a band (endurance, tempo, threshold, VO2max or sprint) its work reads as, and a domain (low, mid or
high) that planned minutes roll up to.

The bounds stay in the zone set, as fractions of the sport's threshold, so moved bounds keep their
bands. A bound belongs to the zone above it.

Two rules sit beside the table. Below the athlete's lower boundary (their first threshold, else its
proxy) a second is easy, whatever its zone. A burst of at most 15 s peaking past 1.2 times
threshold is a sprint. Recovery is never a band, even for the swim zone of that name: it is read from
duration, load (not a swim's) and time above that boundary. The bands are conventions, not measured metabolic
domains.

## Works when

- AC-1: WHEN the athlete's own zone set moves a bound THEN a value is placed by the moved bound and its
  zone keeps its band.
  verified: tests/traen/test_intensity_domains.py::TestTheTable::test_an_athlete_zone_set_supplies_the_bounds_and_keeps_the_classes
- AC-2: WHEN a value sits exactly on a bound between two zones THEN it falls in the upper zone.
  verified: tests/traen/test_intensity_domains.py::TestTheTable::test_bounds_are_half_open
- AC-3: WHEN a second sits below the athlete's individual first threshold THEN it reads easy, whatever
  its zone.
  verified: tests/traen/test_intensity_domains.py::TestTheBandReaderPerSport::test_an_individual_lt1_moves_the_easy_boundary
