---
summary: "Everything computed for one activity, against its planned session."
intent: active
built: done
depends_on: [interval-adherence]
---

# activity_detail

The full read of one activity, by its key. It returns the activity's zones, its intervals and how they
met the planned session's prescription, its load and what the load was scored from, Garmin's summary
stats, the athlete's RPE, feel and notes with where each came from, laps, pool lengths, which stream
channels it carries, and efficiency figures.

traen's load is the one load: Garmin's own load and zone splits are not served, and Garmin's training
effect is labelled as Garmin's. A field that is absent was not observed or not derived; a channel with no
sensor says so and is never a zero. Claude uses it for one session, week_review for a week, and
session_context to analyse one session in depth.

## Works when

- AC-1: WHEN an activity is read THEN traen's load is its one load and Garmin's training effect is
  labelled as Garmin's.
  verified: tests/traen/app/test_toolkit_activity_reads.py::test_activity_detail_serves_one_load_and_labels_garmins_training_effect
