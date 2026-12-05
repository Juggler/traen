"""Mobile push notifications — telling the athlete's phone that something changed for them.

The dashboard, added to a phone's Home Screen, subscribes through the browser's
push service; the server signs and encrypts one message per device
(``traen/integrations/webpush.py``) whenever a producer has something the athlete
should know about while they are NOT in the app: a check-in their Claude
scheduled, a check-in still unanswered in the evening, or a change to their training plan.

Four modules, one direction of dependency:

- ``kinds`` — the closed vocabulary (``NotificationKind``) and the athlete-facing
  copy for each switch on the profile card. The preference columns
  (``traen/db/notification_models.py``) are in lockstep with it.
- ``store`` — session-taking reads/writes over the three tables; knows nothing
  about HTTP or settings.
- ``dispatch`` — the orchestrator producers call: reads the switches and the
  devices in one short transaction, sends with NO transaction open, records the
  outcome in a second one, and never raises — a failed push must never break the
  plan write that caused it.
- ``evening`` — the evening Job's producer: one push when a check-in Today asks is still
  unanswered (``traen notify remind``).

A notification is a pointer back to the dashboard (its ``navigate`` URL), never a
store anything reads back. The live producers are five published tools in
``traen/app/tools/``: ``create_check_in`` (a new check-in asked today),
``update_check_in`` (a check-in moved so that it is asked today) and ``put_sessions`` /
``put_plan_items`` / ``plan_revert`` (a plan change, when the write changed something; a
plan item's push has a fixed body), each through ``dispatch.notify_later`` so the tool
never waits on a push service; and the evening Job (``evening``), which no write triggers.
The REST surface an athlete manages devices and switches through is
``traen/app/notifications_api.py``.
"""
