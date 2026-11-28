---
summary: "traen's own OAuth, Google first; the closed circle is checked at consent, at each token and on each request."
intent: active
built: done
---

# Claude sign-in

When the athlete connects the plugin, Claude sends them to traen's own sign-in: the app is its own
authorization server. The consent page signs them in with Google first, as the app does, then asks once,
Allow or Deny, naming the client, the account and where the browser returns. Only Claude's own callback
and local addresses (for Claude Code) may register, so no other site can be handed a code.

An access token lasts an hour and a refresh token 30 days; each refresh issues a new pair. A single token
cannot be revoked, so membership of the closed circle is checked at consent, at every token and on every
call: removing a user cuts them off at once. Nothing about a connection is stored, so a redeploy signs no
one out. The trust boundary is in [security](../../../../security.md).

## Works when

- AC-1: WHEN a client registers a return address other than Claude's callback or a local address THEN
  registration is refused.
  verified: tests/traen/app/test_mcp_surface.py::test_registration_admits_claudes_callback_and_loopback_and_nothing_else
- AC-2: WHEN a Google account with no traen user reaches consent THEN the page refuses it.
  verified: tests/traen/app/test_mcp_surface.py::test_the_consent_page_refuses_an_unprovisioned_account
- AC-3: WHEN a user is removed THEN their unexpired token is refused on the next call.
  verified: tests/traen/app/test_mcp_surface.py::test_a_token_is_refused_when_it_is_for_another_resource_or_the_account_is_gone
- AC-4: WHEN an access token has expired THEN it is refused.
  verified: tests/traen/app/test_mcp_surface.py::test_an_expired_access_token_is_refused
