---
summary: What the write would refuse in the sessions, found before writing.
intent: active
built: done
depends_on: [session-faults]
---

# Write blockers

The audit runs the write's session rules over every session in its weeks, stored and drafted. An error is
listed as a blocker, what the write would refuse, with its name, place and repair, so they show at once
rather than one refusal at a time. A drafted effective intensity, a drafted copy of a live session
with other content and a drafted new session repeating an earlier one's date, sport and title are blockers too. A strength blocker gives the computed cost. A lesser finding is a
warning, never also a blocker. A stored session the write would refuse if sent again shows as a blocker, so
what is on record can be judged without trying a write. The tokens, the past and done guard, a done
session's place and a key-session link are the write's alone and are not read here.

## Works when

- AC-1: WHEN a draft holds prose reps, an untagged test and an authored effective intensity THEN each is a
  blocker, and none is repeated as a warning.
  verified: tests/traen/app/test_plan_audit_dated.py::test_the_session_checks_split_into_what_put_sessions_refuses_and_what_it_does_not
- AC-2: WHEN a stored session would be refused if sent again THEN it shows as a blocker.
  verified: tests/traen/app/test_plan_audit_dated.py::test_a_stored_session_the_write_would_refuse_shows_as_a_blocker
- AC-3: WHEN a drafted new session repeats a live one with other content THEN the audit reports it and the
  write refuses it.
  verified: tests/traen/app/test_draft_matches_put_sessions.py::test_a_changed_id_less_copy_is_refused_by_the_write_and_reported_by_the_audit
- AC-4: WHEN a draft holds two new sessions with the same date, sport and title THEN the audit reports the
  second and the write refuses the call.
  verified: tests/traen/app/test_draft_matches_put_sessions.py::test_an_id_less_item_repeated_in_one_draft_is_refused_as_the_write_refuses_it
