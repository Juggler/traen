---
summary: "Google sign-in, open only to the closed circle of athletes set up by hand."
intent: active
built: done
---

# App sign-in

The athlete signs in with their Google account. Only an account set up for them by hand gets in;
any other Google account is refused with a page that says it is not one of traen's and offers Google's
account chooser, and no session starts. An account whose
access is withdrawn later is sent from Today to the sign-in card, with a line saying it has no athlete
access.
Signed out, the app shows only the sign-in card and reads no training data. A sign-in lasts 14 days;
the app has no control to sign out.

An address Google marks unverified is refused even when it names an athlete.

Lists: [FEAT-003](../../../design-direction/evaluation/feature-inventory.md),
[UX-013](../../../design-direction/evaluation/ux-requirements.md).


The plugin connects through [Claude sign-in](../../plugin/plugin-install/claude-sign-in/README.md).

## Open questions

- Should a refused sign-in come back to the sign-in card and its line, not the server's bare error?
- Should the app offer a sign-out, and is 14 days the right length for a sign-in?

## Works when

- AC-1: WHEN a Google account that no athlete is set up for signs in THEN it is refused and no session
  starts.
  verified: tests/traen/app/test_web_login.py::test_establish_session_refuses_unprovisioned
- AC-2: WHEN Google marks the account's address unverified THEN it is refused, even when the address is
  an athlete's.
  verified: tests/traen/app/test_web_login.py::test_callback_refuses_unverified_email
- AC-3: WHEN the server's sign-out address is opened THEN the app's data reads refuse until the athlete
  signs in again.
  verified: tests/traen/app/test_web_login.py::test_login_flow_grants_rest_access
- AC-4: WHEN a signed-out visitor opens the app THEN they see the sign-in screen, not a data error.
  verified: tests/traen/e2e/test_dashboard_smoke.py::test_the_signed_out_and_empty_states_are_the_documented_ones
