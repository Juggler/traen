---
summary: "Sensor problems named beside the numbers they touch, and the conditions when recorded."
intent: active
built: done
depends_on: [sensor-problems, conditions]
---

# Caveats and weather

A surprising number is often a sensor, so the screen says which sensor gave the heart rate: a paired
strap, the wrist, unidentified or unclassified. A sensor that is not trusted reads "read with care", and a
sentence beside the heart figures says why. On a hilly run another sentence says where the climbing fell. A caveat shows only when it qualifies something; a trusted sensor on
a flat run has nothing to add.

The weather shows when it was recorded: temperature and how it felt, wind and gusts, humidity and dew
point. Activities from before 2026 carry none, and then nothing shows. Which sensor problems count is
[Data's](../../../data/README.md).

## Works when

- AC-1: WHEN the heart rate came from an untrusted sensor THEN a sentence beside the heart figures says so.
- AC-2: WHEN an activity has no weather THEN no weather row shows.
