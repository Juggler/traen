---
summary: "Whether the athlete is getting fitter: thresholds, best efforts, efficiency, Garmin's scores, records."
intent: active
built: done
depends_on: [thresholds, threshold-estimation, zones, peak-efforts, efficiency, records]
---

# Progress

Whether the athlete is getting fitter.

- Thresholds: each threshold's steps over time as the estimate selected them, how old the current one
  is, and its next drafted test.
- Best efforts: the best power or pace curve over the chosen range beside all time, recording glitches
  filtered out; a point opens [its activity](../../activity-screen/README.md).
- Efficiency: each week's mean efficiency factor over steady aerobic runs and rides of 30 minutes or more only, as the
  tools' trend reads it (watts or metres per heartbeat); a flagged recording is left out.
- Endurance score and VO2max: Garmin's endurance score and VO2max readings over time.
- Personal bests: five all-time records per sport (four best efforts and the farthest session), each
  opening its activity.

## Works when

- AC-1: WHEN a week holds an interval ride and a steady aerobic ride THEN its efficiency is the steady
  ride's alone.
  verified: tests/traen/pages/dashboard/test_stats_progress.py::test_efficiency_counts_only_steady_aerobic_sessions
