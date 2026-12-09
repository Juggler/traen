---
summary: "Which route the sync reads Garmin through, and where the athlete pastes their Garmin key."
intent: active
built: done
depends_on: [garmin-login, garmin-personal-api]
---

# Garmin card

The Garmin card on Profile says which route the sync reads Garmin through: the athlete's Garmin key, the
old sign-in, or none. The athlete creates a key in Garmin Connect (the card links there), pastes it with the
expiry they chose, and saves. traen asks Garmin to take the key before storing it: a key Garmin refuses is
not stored, and one Garmin cannot be asked about now is stored and tried at the next sync. A saved key is
never shown again. The card gives its expiry date, warns from 30 days before it, and says while the key is
still being checked against the old sign-in.

## Works when

- AC-1: WHEN the athlete saves a key Garmin takes THEN it is stored and the card says whether the sync uses it yet.
  verified: tests/traen/garmin/test_garmin_api.py::test_the_sign_in_is_the_route_until_a_key_is_live
- AC-2: WHEN Garmin refuses the key THEN nothing is stored and the card says so, never quoting the key.
  verified: tests/traen/garmin/test_garmin_api.py::test_a_refused_key_is_not_stored
- AC-3: WHEN Garmin cannot be asked THEN the key is stored and the card says it is checked at the next sync.
  verified: tests/traen/garmin/test_garmin_api.py::test_a_key_garmin_could_not_be_asked_about_is_stored_unchecked
- AC-4: WHEN the expiry has passed or the key is malformed (too short, or a character outside printable
  ASCII) THEN it is refused before Garmin is asked, and the card reads it as a paste slip.
  verified: tests/traen/garmin/test_garmin_api.py::test_a_past_expiry_and_a_short_key_are_refused_before_garmin_is_asked
