---
summary: One 1 to 10 scale for how hard a session felt, and one order for which rating counts.
intent: active
built: done
---

# Perceived effort

The athlete rates a session from 1 (very easy) to 10 (maximal): Foster's modified CR-10 without its 0,
never Borg CR10 (E-S37). One rating counts per activity, in this order: the athlete's report on it, the
rating on a self-reported activity, then the watch's, scaled to 1 to 10. Every read names its source and
shows the watch's rating beside a differing one. Garmin's "feel" is a wellbeing score, never effort. The
watch's other effort fields stay unread (OD-2): they repeat its rating or use a scale that matches
neither.

Two tables translate a rating: a rated bout to a band, a rated session to a load per hour. Both are
population averages that one athlete's ratings can sit well off, so anything resolved from a rating stays
approximate and never counts as a measured load.

## Works when

- AC-1: WHEN the athlete reports a rating that differs from the watch's THEN the athlete's rating counts,
  named as theirs, with the watch's beside it.
  verified: tests/traen/analytics/test_efficiency.py::test_the_resolution_names_every_source_and_the_watch_beside_a_correction
