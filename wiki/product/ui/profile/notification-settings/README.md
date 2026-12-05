---
summary: "The Check-ins and Plan changes switches, turning this device on, and a test push."
intent: active
built: done
---

# Notification settings

Here the athlete decides whether their phone is told when their Claude adds a check-in or changes the
plan, and when a check-in is still unanswered at 8 pm. Enable on this device asks the browser's permission and registers the device; Turn off removes it.
Two switches, Check-ins ([new](../../push-notifications/check-in-push/README.md) and
[still unanswered](../../push-notifications/check-in-reminder/README.md)) and
[Plan changes](../../push-notifications/plan-change-push/README.md), choose what is sent. Send a test pushes a message to every
device the athlete enabled, whatever the switches say. Each device is listed with when it was last seen
and last notified, and whether its last push failed, and can be removed. The last message sent is named.
What a push points at is already in the app.

## Works when

- AC-1: WHEN the athlete flips one switch THEN the other stays as it was.
  verified: tests/traen/app/test_rest_notifications.py::test_preferences_flip_named_switches_only
- AC-2: WHEN the athlete sends a test with a device enabled THEN it is delivered and named as the last
  message sent.
  verified: tests/traen/app/test_rest_notifications.py::test_the_test_send_reaches_every_device_and_shows_in_recent
- AC-3: WHEN a kind is switched off THEN nothing of that kind is sent, and a test still goes.
  verified: tests/traen/notifications/test_dispatch.py::test_a_switched_off_kind_is_not_sent
