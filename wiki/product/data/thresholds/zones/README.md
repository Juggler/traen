---
summary: Training zones derived from the current thresholds, worked out on each read and never stored.
intent: active
built: done
depends_on: [threshold-estimation]
---

# Zones

A zone is a fraction of a current anchor. Five zone systems exist:

- bike power: six zones of FTP;
- bike and run heart rate: five zones each of that sport's LTHR, the fifth split into 5a, 5b and 5c;
- run pace: five zones likewise, the fifth split, as fractions of threshold speed, not of pace;
- swim: five zones of CSS speed, from Recovery to Sprint.

Zones are worked out on each read from the anchor the selection stands behind. A stale, provisional or
unsupported anchor gives no zones, so a target that names one has nothing to resolve against. The zone names
are the ones a planned session's target may use, and the app shows them on the athlete's profile.

## Works when

- AC-1: WHEN the FTP is current THEN power zones are built as fractions of it, and WHEN it has gone stale THEN
  none are.
  verified: tests/traen/analytics/test_zones_view.py::test_get_current_training_zones_projects_ftp
- AC-2: WHEN the only run LTHR is traen's own estimate THEN no run heart-rate zones are served, while sessions
  still classify on it.
  verified: tests/traen/analytics/test_zones_view.py::test_provisional_lthr_reaches_the_transform_pass_and_nothing_else
