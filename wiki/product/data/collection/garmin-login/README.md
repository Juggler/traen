---
summary: The operator keeps each athlete's Garmin sign-in, encrypted and refreshed; there is no self-service.
intent: active
built: done
---

# Garmin login

traen reads Garmin with each athlete's own sign-in. The operator signs the athlete in once, with their
Garmin email, password and any second-factor code. traen stores the credentials and the token Garmin
grants encrypted, and without its key it refuses to store or read them rather than keep them in plain
text.

Garmin replaces the token whenever it is refreshed, so every pull stores the newest one. A separate job
refreshes every athlete's token every 8 hours, kept clear of the sync. When the sign-in lapses, about
once a year or after a password change, the operator signs the athlete in again. The athlete has no
screen to connect or disconnect Garmin.

## Open questions

- Garmin login is operations as much as data. Does it belong here, or in a fifth place?

## Works when

- AC-1: WHEN the encryption key is missing THEN storing a credential is refused.
  verified: tests/traen/garmin/test_credentials.py::test_vault_refuses_without_a_key
- AC-2: WHEN a pull uses the token and Garmin replaces it THEN the new token is stored.
  verified: tests/traen/garmin/test_sync.py::test_sync_pulls_and_writes_back_the_rotated_token
