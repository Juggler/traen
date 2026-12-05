---
summary: "Tells the phone, with the app closed, that Claude asked or changed something, or a check-in waits."
intent: active
built: done
depends_on: [notification-settings, put-sessions-tool, create-check-in-tool, check-ins]
---

# Push notifications

A push is a pointer back to the app. It tells the athlete's phone, with the app closed, that their Claude
asked something or changed the plan, and a tap opens where to look. What a push points at is already in the
app, but a plan change's line, Claude's reason, is shown nowhere in it. Besides the athlete's own test
there are a new or moved check-in, the evening [reminder](check-in-reminder/README.md) of one still
unanswered, and a plan change, under [two switches](../profile/notification-settings/README.md). A push
goes to every device the athlete enabled, and only to their own.

A push is sent after the write that caused it has landed, and never holds it up: a failed or slow push
costs the nudge, never the write. What triggers one is a write by [the plugin](../../plugin/README.md),
or, for the reminder, the evening's clock.

## Open questions

- A real phone test at traen.org is still the owner's to do. When?
- Boundary: the trigger is a plugin write or the evening reminder, and what the athlete gets is this page. Right?
- Should Claude's reason for a plan change also show in the app, where the push points?

## Works when

- AC-1: WHEN the push service fails THEN the plan write and the check-in still land.
  verified: tests/traen/app/test_push_producers.py::test_a_delivery_error_never_fails_the_tool
- AC-2: WHEN the push service is slow THEN the write answers before the push is sent.
  verified: tests/traen/app/test_push_producers.py::test_a_slow_push_service_never_holds_up_the_write
- AC-3: WHEN two athletes' Claudes write THEN each athlete's devices get only their own pushes.
  verified: tests/traen/app/test_push_producers.py::test_no_push_reaches_another_athlete_and_each_athletes_window_is_their_own
- AC-4: WHEN the athlete switched both kinds off THEN nothing is pushed and the writes still land.
  verified: tests/traen/app/test_push_producers.py::test_a_switched_off_kind_stays_quiet_and_the_write_still_lands
