---
summary: Gets each athlete's training in without anyone starting it.
intent: active
built: done
---

# Collection

Collection brings in what the athlete did: Garmin's activities, their recordings and the athlete's
wellness, and the activities the athlete reports themselves. It runs on a schedule, so nobody has to
start it, and an athlete who wants a session in at once can pull it.

What comes in is kept as it came, and a hole stays a visible hole: a failed fetch is retried and never
written over a reading, a feed that stops raises an alarm, and every arrival lands on the athlete's own
calendar. The rules each stage keeps are in [the data pipeline](../../../data-pipeline.md#sync-and-completeness).
