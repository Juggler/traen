---
summary: "Unpublished; deletes a hand-logged activity the athlete says was a mistake."
intent: proposed
built: partial
depends_on: [untick-keeps]
---

# delete_logged_activity

Deletes an activity the athlete logged by hand, in a conversation or by ticking a session done in the
app, when they say it was a mistake. Its session report and set log are kept, out of every read, and
ticking its planned session again brings them back. A synced device activity cannot be deleted. To
correct a logged activity, Claude deletes it and logs it again.

## Open questions

- Publish it? Today the athlete's Claude cannot undo a mistaken log.

## Works when

- AC-1: WHEN the activity was synced from a device THEN it cannot be deleted.
  verified: tests/traen/test_manual_activity.py::test_delete_never_touches_garmin_rows
