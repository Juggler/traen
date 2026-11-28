---
summary: Fetches every athlete's new activities, their recordings and their wellness from Garmin every 8 hours.
intent: active
built: done
depends_on: [garmin-login]
---

# Garmin sync

Every 8 hours the sync pulls each athlete's Garmin account in turn and transforms what arrived; then the
[feed alarm](../feed-alarm/README.md) checks it. An athlete's first pull reaches back 180 days.

Garmin lists activities by start date, but they arrive when the watch uploads, so each sync lists back
45 days and a late upload is still found. A new activity brings its summary, its recording, the watch's
rating and the weather; a stored recording is never downloaded again. A recording that fails to download
is tried up to five times in all.

Wellness costs several calls a day, so it is fetched from the day before the last sync, and a day is
fetched again until it is final. A sync that fails is recorded as failed, and the next one starts where it
did. One activity that fails to transform holds back no other.

## Works when

- AC-1: WHEN an athlete is synced for the first time THEN the pull reaches back 180 days.
  verified: tests/traen/test_sync_service.py::test_first_run_default_window_is_180_days
- AC-2: WHEN a session reaches Garmin days late, behind the last sync THEN the next sync still brings it
  in.
  verified: tests/traen/test_sync_service.py::test_late_uploaded_activity_is_still_ingested
- AC-3: WHEN a sync fails THEN it is recorded as failed and the next sync starts where it did.
  verified: tests/traen/test_sync_service.py::test_failed_sync_records_a_row_and_does_not_advance_window
- AC-4: WHEN a recording keeps failing to download THEN it is tried five times and then given up.
  verified: tests/traen/test_sync_service.py::test_failed_fit_download_is_retried_then_given_up_on
- AC-5: WHEN one activity fails to transform THEN the others in the same sync still land.
  verified: tests/traen/test_sync_service.py::test_transform_isolation_one_bad_activity
