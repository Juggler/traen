---
summary: "Unpublished; executed time in each zone per week or month and sport."
intent: active
built: done
depends_on: [intensity-domains]
---

# zone_distribution

Executed intensity by sport: the minutes in each heart-rate zone and each power zone per week or month,
with counts of sessions by their intent. Eight periods are the default; it can be narrowed to some
sports. It reads only what was done, never the plan.

It left the published set (WORKLOG D226): the time in zone of the last 28 days now opens every brief and
every session write's answer, and the zone minutes of any past period are a query_training_data read.
It had five calls in the sixty days before it left.

## Open questions

- Publish it again? Only if a real conversation needs a zone history that the brief and a
  query_training_data read do not give.
