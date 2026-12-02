---
summary: "With a planned run's shoe choice, the kind traen read it as, and a control to set another kind."
intent: active
built: done
depends_on: [shoe-pick]
---

# The kind of run, shown and corrected

Behind the shoe row's Change on the session page, with the shoe's own control, a run still to come says "Read as: <kind>" when the model read it, and "Kind: <kind>" when the kind came from the plan's workout type, from the athlete ("Set by you") or is a test. A kind from the plan's workout type keeps its sentence on the shoe's rule line; a test has no extra sentence.

"Kind of run" lists the kinds and "traen's reading", never "Test". A set kind holds until the session itself
changes, then it is read again. A shoe traen picked is re-picked at once, with no model call; a shoe the
athlete chose or confirmed stays. On a test, another kind drops the last test's shoe, and "traen's reading"
brings it back. A run already done keeps its kind. The offer names the athlete's kind.

## Works when

- AC-1: WHEN a run's kind was read, set by the athlete or taken from the plan THEN the run carries it, its label and who named it.
  verified: tests/traen/app/test_rest_session_kind.py::test_the_payload_carries_the_kind_its_label_and_who_named_it, tests/traen/app/test_rest_session_kind.py::test_a_test_shows_its_kind_with_no_extra_sentence
- AC-2: WHEN the athlete sets a kind THEN a job's shoe is re-picked at once with no call, and the athlete's or a confirmed shoe stays.
  verified: tests/traen/app/test_rest_session_kind.py::test_a_changed_kind_re_picks_the_shoe_at_once_with_no_model_call, tests/traen/app/test_rest_session_kind.py::test_an_athletes_own_or_confirmed_shoe_stays_and_only_the_kind_changes
- AC-3: WHEN the kind is "Test", unknown, or the run is done THEN it is refused.
  verified: tests/traen/app/test_rest_session_kind.py::test_test_and_an_unknown_kind_are_refused, tests/traen/app/test_rest_session_kind.py::test_a_done_runs_kind_cannot_be_changed
- AC-4: WHEN a test is set to another kind THEN it loses the last test's shoe, and traen's reading restores it.
  verified: tests/traen/app/test_rest_session_kind.py::test_a_test_changed_to_another_kind_loses_its_continuity_pick_and_traens_reading_restores_it
- AC-5: WHEN the sweep runs THEN the athlete's kind holds, until the session changes and is read again.
  verified: tests/traen/app/test_rest_session_kind.py::test_the_athletes_kind_holds_across_sweeps, tests/traen/app/test_rest_session_kind.py::test_a_job_in_flight_never_lands_over_the_athletes_kind, tests/traen/app/test_rest_session_kind.py::test_the_kind_is_read_again_when_the_session_changes
- AC-6: WHEN the screen shows a run's kind THEN it reads "Read as", "Set by you" and "Kind of run" as served.
  verified: tests/traen/e2e/test_shoe_screens.py::test_the_kind_is_read_changed_and_given_back_to_traens_reading
