---
summary: "Unpublished; sets the time zone the athlete's calendar runs on."
intent: proposed
built: partial
depends_on: [athlete-calendar]
---

# set_athlete_timezone

Sets the time zone the athlete's calendar runs on, by its IANA name and never as an offset: which day an
activity falls on, daily load, ISO weeks, plan matching and "today". Claude would use it only when the
athlete says where they live or train. It returns the stored and the effective zone.

Reads apply the new zone at once. Links between activities and planned sessions made at sync keep the
old zone until the operator re-transforms. Today the operator sets the zone.

## Open questions

- Publish it? Today only the operator sets an athlete's time zone.

## Works when

- AC-1: WHEN the zone is set THEN it is stored and the athlete's calendar runs on it at once.
  verified: tests/traen/app/test_athlete_timezone_tool.py::test_the_tool_writes_the_validated_zone_and_the_scope_reads_it_at_once
- AC-2: WHEN the name is not an IANA zone THEN nothing is written.
  verified: tests/traen/app/test_athlete_timezone_tool.py::test_an_invalid_name_writes_nothing
