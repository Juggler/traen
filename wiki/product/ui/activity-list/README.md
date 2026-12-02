---
summary: "The newest 120 activities by training week, newest first, filtered by sport."
intent: active
built: partial
depends_on: [activity-screen]
---

# Activity list

The activity list is where any activity is found again, by training week (Monday to Sunday), newest first.
Each week is named ("This week", "Last week", "16–22 Nov") with its time and load, and its distance when one
sport is shown; the four latest are open, the earlier fold. Each row has its sport, title, date, duration,
distance and load, opening its [Activity screen](../activity-screen/README.md). Filters narrow it to runs,
rides, swims or strength. It opens from See all under [Today's recent activities](../today/today-activities/README.md).

Today it holds only the newest 120 activities; an older one is reached only through its session, its week
or a Stats record.

Lists: [FEAT-003](../../../design-direction/evaluation/feature-inventory.md),
[UX-013](../../../design-direction/evaluation/ux-requirements.md).

## Open questions

- Should the list reach every activity (years of history), or is the newest 120 enough?
- Should other sports get a filter?

## Works when

- AC-1: WHEN the athlete chooses a sport THEN only that sport's activities are listed, newest first.
- AC-2: WHEN the list shows THEN its rows sit under their training week, named with its totals, the latest four open.
  verified: web-tests
