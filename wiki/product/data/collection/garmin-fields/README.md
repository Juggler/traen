---
summary: The fields traen reads from Garmin, and what each means.
intent: active
built: done
---

# Garmin fields

traen reads three kinds of thing from Garmin: each activity's summary, the recording behind it, and the
athlete's daily wellness. A field is kept as Garmin sent it, in metric units. A value Garmin sends where
it has no reading, such as a cadence of 0 with no sensor, is kept as no reading, never as a number.

Garmin's own judgements (its training load, training effect, zones and scores) stay Garmin's. They are
kept in their own place and shown beside traen's numbers, never mixed into one.
