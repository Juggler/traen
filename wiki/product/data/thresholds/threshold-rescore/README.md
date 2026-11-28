---
summary: A newly declared threshold re-scores its sport's recorded activities of the last 180 days at the next sync.
intent: active
built: done
depends_on: [declared-thresholds, threshold-estimation, retransform]
---

# Re-scoring

Load (not a swim's), zones, session type and interval analysis rest on the anchors of each activity's own day. When a
threshold is declared, the recorded activities of that sport from the athlete's last 180 days are queued, and
the next sync re-scores each against the anchors of its own day. An activity dated before the new value keeps
the anchors it had; one on or after it takes the new value, if the selection takes it.

Self-reported activities and anything older keep their scores; an older activity is re-scored only when the
operator re-runs the transforms. 180 days leaves about 1.3 % of today's fitness on older activities. Until the
next sync, the sync status says a re-score is queued. Repeating a declaration already on file queues nothing.

## Works when

- AC-1: WHEN a bike threshold is declared THEN only recent rides are queued, not older rides or runs.
  verified: tests/traen/app/test_declare_threshold_tool.py::test_declaration_queues_only_recent_same_sport_rows_for_retransform
- AC-2: WHEN a declaration already on file is repeated THEN nothing is queued.
  verified: tests/traen/analytics/threshold_state/test_declare_protocol.py::test_a_replay_queues_nothing_for_rescoring
