---
summary: "A sync control, pull-to-refresh and a freshness stamp; screens reread when the athlete returns."
intent: active
built: done
depends_on: [on-demand-sync]
---

# Sync and freshness

The athlete should never wonder whether what they see is current. The top bar holds a Sync control
that pulls their latest Garmin data at once and says what came of it: up to date, how many new
activities, or what stopped it (Garmin not connected, a sync already running, a Garmin error). Beside
it a stamp says when Today's data was last read, with the day when it is not today. How a sync runs is
in [the data pipeline](../../../../data-pipeline.md#sync-and-completeness).

On a phone, pulling the page down re-reads it. The screens also re-read on their own: after a sync,
after a session is [marked done](../../session-screen/completion-tick/README.md), when the day rolls over at midnight, and when the athlete comes back to
the app after more than a minute away. One re-read runs at a time, and a write made during it is read
once it ends.

## Works when

- AC-1: WHEN the athlete comes back to the app within a minute of the last read THEN nothing is re-read.
- AC-2: WHEN a sync is already running for the athlete, from another tab or their Claude THEN the control
  says so and starts no second pull.
- AC-3: WHEN the app stays open past midnight THEN the new day's screens and check-ins appear without a
  reload.
