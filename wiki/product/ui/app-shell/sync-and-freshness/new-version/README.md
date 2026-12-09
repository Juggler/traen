---
summary: "A page left open across an update reloads into the new version when the athlete comes back."
intent: active
built: done
---

# New version on return

A phone keeps traen open for days, so a page can outlive an update: the Garmin card went live on
2026-12-09 and could not be found until the app was closed and opened again. Now, when the athlete
comes back to an open page, the app checks whether a new version is live, at most every five minutes,
and reloads into it. If they have typed something a reload would lose, it waits for the next return.
Opening the app always checks for a new version, so a fresh open never shows an old one.

## Works when

- AC-1: WHEN a new version is live and the athlete comes back to an open page THEN it reloads into it.
  verified: web-tests
- AC-2: WHEN they have typed something on the page THEN it does not reload until a later return.
  verified: web-tests
- AC-3: WHEN the app is opened THEN the browser checks for a new version rather than keeping an old one.
  verified: tests/traen/app/test_spa_serving.py::test_the_shell_is_checked_on_every_load
