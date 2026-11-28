---
summary: "The athlete's today, the last sync, the newest data, feed health and sessions to ask about."
intent: active
built: done
depends_on: [garmin-sync, on-demand-sync, unrecorded-sessions]
---

# sync_status

Claude reads this before trusting an empty window: it tells "the athlete did nothing" from "the data
never arrived". It returns the athlete's today, ISO week and time zone, the last sync, and the newest
activity and watch-reading days.

Its health findings name a watch that sends nothing, a feed that is stale or failing (recent days are
missing, not empty), and activities stored but not yet transformed. Queued re-scores and late arrivals
are information and leave health OK. Apart from health it lists the sessions to ask the athlete about:
a planned session with no activity past the upload lag, and a self-report and a recording of its sport
that both stand and may count twice. Each finding says what it means and what to do; sync_now pulls new
data.

## Works when

- AC-1: WHEN a planned session has no activity past the upload lag THEN it is listed to ask about and
  health stays OK.
  verified: tests/traen/app/test_toolkit_activity_reads.py::test_a_skipped_session_is_adherence_and_leaves_ok_true
- AC-2: WHEN a self-report and a recording of its sport both stand THEN the pair is listed to ask about,
  not as a sync finding.
  verified: tests/traen/app/test_toolkit_activity_reads.py::test_a_kept_overlap_is_reported_with_adherence
