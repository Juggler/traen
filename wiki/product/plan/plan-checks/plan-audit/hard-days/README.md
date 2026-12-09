---
summary: Hard sessions across the week's seam, rest and easy days, monotony; a test is a hard day.
intent: active
built: done
---

# Hard days and recovery

The audit lists the week's hard sessions beside the week before's, so two hard days across Sunday and Monday
show. It counts rest days (no training session: rehab, other sports and commitments make none), those
holding only rehab or an other session or a commitment, easy days (no quality session), and the longest
run of training days into the week, recorded before today, on its own scope (WORKLOG D223). It counts
hard, quality and VO2max sessions by sport, and gives planned monotony and strain from the week's estimated
daily load. A hard session is at or above threshold, by its type or its structure, and a test is hard in every
sport. Quality is hard plus the ride's sweet spot. The counts read the effective intensity. Only authored
sessions count otherwise. This section raises no flag.

## Open questions

- What should the audit's week-seam marker mean? Today it is always true.

## Works when

- AC-1: WHEN a ride's type is threshold, VO2max, anaerobic, sprint or over-under, a run's threshold, VO2max,
  speed or hills, or a swim's CSS threshold, VO2 aerobic power or sprint speed THEN it is hard.
- AC-2: WHEN a session is a test THEN it is a hard day in every sport.
- AC-3: WHEN a ride is sweet spot THEN it counts as quality, never as hard.
  verified: tests/traen/test_effective_intensity.py::test_the_sweet_spot_rule_227_holds_in_the_published_audit
- AC-4: WHEN a session labelled easy is hard by its structure THEN it counts as hard.
