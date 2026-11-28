---
summary: "Pulls the athlete's Garmin data now; says what came in, or why nothing could."
intent: active
built: done
depends_on: [garmin-sync, on-demand-sync, unrecorded-sessions]
---

# sync_now

Claude calls this when a session the athlete just did is missing. It runs the same pull as the app's
refresh button and the scheduled sync: new activities, and wellness since the last completed sync.
Claude can name a number of days to pull again, wellness included, which is slower. The call can take a
minute.

The answer names each new activity by its key, the wellness days fetched and any activity whose
transform failed; with nothing new it says so. A pull that cannot run is refused with its reason: Garmin
not connected, Garmin refused, the credential store unavailable, or a pull already running. It is the
only tool that fetches from outside traen; plan and check-in writes only send the athlete a push. It adds and refreshes; it deletes nothing the athlete entered.

## Works when

- AC-1: WHEN a pull is already running for the athlete THEN the call is refused, says so and pulls
  nothing.
  verified: tests/traen/app/test_sync_now_tool.py::test_a_call_made_while_a_pull_runs_is_refused_and_pulls_nothing
- AC-2: WHEN nothing new is on Garmin THEN the answer says so.
  verified: tests/traen/app/test_sync_now_tool.py::test_nothing_new_says_so
- AC-3: WHEN an activity arrives but its transform fails THEN the answer names it.
  verified: tests/traen/app/test_sync_now_tool.py::test_an_activity_whose_transform_failed_is_named
