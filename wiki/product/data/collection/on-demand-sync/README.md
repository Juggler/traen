---
summary: Pulls the athlete's Garmin data now from the app or their Claude, re-fetching up to 14 days; one pull at a time.
intent: active
built: done
depends_on: [garmin-sync]
---

# On-demand sync

An athlete who has just finished a session need not wait for the schedule. The app's sync control and
the athlete's Claude both start the [scheduled sync's](../garmin-sync/README.md) pull for that athlete
alone, and wait about a minute for it. Asked for a number of days, it fetches each of them again,
wellness included, up to 14; a deeper repair is the operator's.

Only one pull per athlete runs at a time. A second one, from another tab, a retry or the schedule, is
refused rather than run beside it.

Claude's answer names each new activity, the wellness days fetched and any activity that could not be
transformed. When nothing is new it says that an activity reaches Garmin only once the watch uploads it.
A refusal says why: Garmin not connected, Garmin refusing, the sign-in unreadable, or a pull running.

## Works when

- AC-1: WHEN a pull for the athlete is already running THEN a second one is refused before any call to
  Garmin.
  verified: tests/traen/garmin/test_sync_endpoint.py::test_a_second_pull_is_refused_while_one_holds_the_athletes_lock
- AC-2: WHEN more than 14 days are asked for THEN the pull is refused.
  verified: tests/traen/garmin/test_sync_endpoint.py::test_a_repull_is_capped_where_the_sync_now_tool_caps_it
