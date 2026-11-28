---
summary: One training-load number per activity, summed into fitness and fatigue.
intent: active
built: done
depends_on: [thresholds]
---

# Load

Every activity gets one load number, whatever the sport, so days and weeks can be summed and compared. One
hour at threshold scores 100. A run or ride is scored from its strongest measure, against the threshold in force
on the activity's own day: pace for a run, power for a ride. A swim takes a flat rate on its full time. Where
a run or ride's measure is missing, heart rate scores a run or a ride; beside a run's pace load it is a second, internal load that is
never summed. When nothing better exists, a flat rate per hour scores the activity, and the number names what
it was scored from. A self-reported activity scores on its own ladder, which errs low.

The rules in full are in [the data pipeline](../../../data-pipeline.md#load).

## Works when

- AC-1: WHEN an activity has no usable pace, power or heart rate THEN it still gets a load from its duration,
  named as such.
- AC-2: WHEN a load is given in a tool THEN it names what it was scored from; on a screen, a load not scored
  from a measured intensity reads as estimated.
