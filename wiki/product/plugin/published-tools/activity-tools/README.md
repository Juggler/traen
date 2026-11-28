---
summary: "What came in, and each activity and week as done."
intent: active
built: done
---

# Sync and activities

These tools answer what the athlete did. They read synced and self-reported activities alike, say
whether the data is complete, and pull from Garmin when it is not.

An activity is named by its activity key, the one handle every activity tool takes, which survives a
re-transform; these tools publish no internal row id. A date is the athlete's day. An empty window is not
proof of rest until sync_status says the data arrived. How activities are collected and matched to the
plan is in [the data pipeline](../../../../data-pipeline.md).
