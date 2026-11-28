---
summary: Names a steady session's type by its likeness to reference sessions.
intent: active
built: done
depends_on: [primary-adaptation]
---

# Session type

Each session's label has one owner. A session structured on purpose is named from its bands by the
[primary adaptation detector](../primary-adaptation/README.md): at least two work periods, with
recovery adding up to a tenth of the work time or more, or with the work at threshold or harder.

Any other session, one steady effort or several with no real rest between them, has no structure to
read. Its type is named by its likeness to a set of reference sessions for its sport: its spread of
intensity, duration, load and drift are compared, and the closest references vote. When that reading is
less than 40 % sure, the band label stands. Every label says which reader gave it.

## Open questions

- The reference sessions are synthetic, and on the labelled test runs the band reader alone now scores
  better than the two together. Should the likeness reader stay?

## Works when

- AC-1: WHEN a session holds one steady work period THEN its label is the likeness reading, even where
  the bands disagree.
  verified: tests/traen/transformers/test_intent_knn.py::TestComposite::test_single_bout_session_is_the_knns_even_when_the_bands_disagree
- AC-2: WHEN two work periods have a real recovery between them THEN the bands name the session.
  verified: tests/traen/transformers/test_intent_knn.py::TestComposite::test_two_work_periods_with_a_real_recovery_between_them_hand_the_label_to_the_bands
- AC-3: WHEN a steady run is split by one standing stop THEN the likeness reading still names it.
  verified: tests/traen/transformers/test_intent_knn.py::TestComposite::test_two_work_periods_split_by_a_standing_stop_stay_the_knns
- AC-4: WHEN the likeness reading is less than 40 % sure THEN the band label stands.
  verified: tests/traen/transformers/test_intent_knn.py::TestComposite::test_a_low_confidence_knn_defers_to_the_bands_on_a_single_bout
