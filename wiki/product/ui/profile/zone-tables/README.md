---
summary: "Each sport's training zones with their bounds, in its prescribing metric and in heart rate."
intent: active
built: done
depends_on: [thresholds, threshold-estimation, zones]
---

# Zone tables

Zones shows a table for each sport in the metric it is prescribed in and in heart rate: swim pace, bike
power, run pace, and heart rate for the bike and the run. Each names the threshold it rests on and lists
every zone with its name, what it is for, and its bounds in the athlete's own units, from the thresholds
the estimate selects. Each zone wears the colour watches give its rank (grey, blue, green, amber, red, plum), the same
in every table and beside its name.

A table whose threshold is missing still shows, saying what would set it (the test, or that heart rate
needs its own test), so a missing table never looks like no table. Swim heart rate says swimming is not prescribed by heart rate. The zone model is
[Data's](../../../data/README.md).

## Works when

- AC-1: WHEN the athlete has no FTP THEN the bike power table still shows, naming the test that would set
  it.
