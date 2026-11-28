---
summary: "The newest 120 activities, newest first, filtered by sport."
intent: active
built: partial
depends_on: [activity-screen]
---

# Activity list

The activity list is where any activity is found again: newest first, each row with its sport, title, date,
duration and distance, opening its [Activity screen](../activity-screen/README.md). Filters narrow it to
runs, rides or swims. It opens from See all under [Today's recent activities](../today/today-activities/README.md), and a date shows its year only when it is not this year's.

Today it holds only the newest 120 activities; an older one is reached only through its session, its week
or a Stats record. Strength has no filter of its own.

Lists: [FEAT-003](../../../design-direction/evaluation/feature-inventory.md),
[UX-013](../../../design-direction/evaluation/ux-requirements.md).

## Open questions

- Should the list reach every activity (years of history), or is the newest 120 enough?
- Should strength, and other sports, get a filter?

## Works when

- AC-1: WHEN the athlete chooses a sport THEN only that sport's activities are listed, newest first.
