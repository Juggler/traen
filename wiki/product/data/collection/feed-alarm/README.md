---
summary: Raises an alarm when an athlete's feed goes stale; muted for an athlete who no longer wears a watch.
intent: active
built: done
depends_on: [garmin-sync]
---

# Feed alarm

A completed sync is no proof that data arrived, so after each scheduled sync a check asks whether every
feed is complete, and fails the run if not. Three findings raise the alarm: no sync has
completed for 12 hours, every sync on record failed, at sign-in or later, or the watch has
reported no wellness for 3 days. Weight and Garmin's endurance score do not count: a scale
reports while the watch sits in a drawer.

A failed last attempt, activities waiting for their transform, a late arrival or a queued re-scoring
is reported without failing. A planned session with nothing recorded, or a self-report kept beside a
recording, is a question for the athlete, not an alarm. The operator mutes the alarm for an athlete who
no longer wears the watch: their findings are still shown, as not failing.

## Works when

- AC-1: WHEN every sync completes but the watch has reported no wellness for days running THEN the alarm
  is raised.
  verified: tests/traen/analytics/test_sync_health.py::test_silent_feed_is_caught_even_though_every_sync_succeeded
- AC-2: WHEN the watch misses a single wellness day THEN no alarm is raised.
  verified: tests/traen/analytics/test_sync_health.py::test_one_missed_wellness_day_is_not_a_dead_feed
- AC-3: WHEN no sync has completed for more than 12 hours THEN the feed is reported stale.
  verified: tests/traen/analytics/test_sync_health.py::test_stale_mirror_is_caught
- AC-4: WHEN an athlete's alarm is muted THEN their findings are shown and do not fail the run.
  verified: tests/traen/commands/test_doctor.py::test_a_paused_athletes_critical_is_reported_but_does_not_fail
- AC-5: WHEN an athlete's first sync fails at the Garmin sign-in THEN the alarm is raised.
  verified: tests/traen/garmin/test_sync.py::test_a_first_sync_whose_sign_in_fails_records_a_failed_run_and_the_feed_check_fails
