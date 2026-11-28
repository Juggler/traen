---
summary: Names sessions planned but unrecorded, or possibly counted twice, as questions for the athlete.
intent: active
built: done
depends_on: [claim-resolution, report-supersession]
---

# Sessions to ask about

Two findings are questions only the athlete can answer, so they are asked, not concluded:

- **Planned, not recorded**: a session of the last two weeks with no activity matched to it, by the same
  matching the week review uses, once it is older than the normal two-day upload lag. Either it was not done, or
  it never uploaded.
- **Possibly counted twice**: a self-report kept beside a recording of its sport in the last two weeks, because
  the recording did not corroborate it. Both count in load until the athlete says whether it was one session or
  two; the activity list marks the pair whenever it shows them.

Both sit apart from the sync's own findings and never make the sync read as unhealthy, nor fail the operator's
feed alarm: a skipped session is legitimate, not a broken feed.

## Works when

- AC-1: WHEN a planned session three days old has nothing matched THEN it is named, as a warning, with its date.
  verified: tests/traen/analytics/test_sync_health.py::test_planned_session_with_nothing_recorded_is_flagged
- AC-2: WHEN a session from yesterday has nothing matched THEN it is not named yet.
  verified: tests/traen/analytics/test_sync_health.py::test_a_planned_session_inside_the_normal_upload_lag_is_not_yet_flagged
- AC-3: WHEN a self-report is kept beside a recording of its sport THEN it is asked about and the sync still
  reads healthy.
  verified: tests/traen/app/test_toolkit_activity_reads.py::test_a_kept_overlap_is_reported_with_adherence
