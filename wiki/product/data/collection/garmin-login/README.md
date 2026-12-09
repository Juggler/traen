---
summary: "Each athlete's Garmin access, encrypted: the old sign-in the operator keeps, or a key they paste."
intent: active
built: done
---

# Garmin login

traen reads Garmin with each athlete's own access, stored encrypted; without its key it refuses to store
or read any of it rather than keep it in plain text. There are two routes.

The old sign-in: the operator signs the athlete in once, with their Garmin email, password and any
second-factor code. Garmin replaces the token whenever it is refreshed, so every pull stores the newest
one, and a separate job refreshes every token every 8 hours. When it lapses, about once a year, the
operator signs the athlete in again.

The [Personal API](../garmin-personal-api/README.md) key: the athlete creates it in Garmin Connect and
pastes it on Profile's [Garmin card](../../../ui/profile/garmin-card/README.md); a new one each year.

## Open questions

- Garmin login is operations as much as data. Does it belong here, or in a fifth place?

## Works when

- AC-1: WHEN the encryption key is missing THEN storing a credential is refused.
  verified: tests/traen/garmin/test_credentials.py::test_vault_refuses_without_a_key
- AC-2: WHEN a pull uses the token and Garmin replaces it THEN the new token is stored.
  verified: tests/traen/garmin/test_sync.py::test_sync_pulls_and_writes_back_the_rotated_token
- AC-3: WHEN an athlete stores a key with no sign-in THEN it is kept encrypted, with no password.
  verified: tests/traen/garmin/test_credentials.py::test_a_key_alone_makes_a_row_with_no_password
