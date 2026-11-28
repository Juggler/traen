---
summary: The audit and the forecast read a change as the write would leave it, writing nothing.
intent: active
built: done
---

# Drafts

A draft is a write's payload without its tokens: sessions in the write's format, and the ids of stored
sessions to leave out. The audit and the forecast lay it over the stored plan, each session where the write
would place it. A session with a stored id replaces it wherever it is, and a new date moves it.
One without an id is new, unless a live session holds its date, sport, title and content: then it
is that session, counted once. Minutes are derived as the write derives them; a past or done session sent
back unchanged reads as stored. Nothing is written. A draft is refused only when it cannot be laid over the
plan. The tokens, the past and done guard and the other rules [write blockers](../plan-audit/write-blockers/README.md) names are the write's alone, so a
draft that reads cleanly may still be refused when written.

## Works when

- AC-1: WHEN a draft is audited THEN its weeks read as the write would leave them, and nothing is written.
  verified: tests/traen/app/test_plan_audit_dated.py::test_a_draft_is_audited_as_put_sessions_would_leave_it_and_nothing_is_written
- AC-2: WHEN a draft item does not parse, names a session twice or removes one not on record THEN the draft is
  refused.
  verified: tests/traen/app/test_plan_audit_dated.py::test_a_draft_is_refused_only_when_it_cannot_be_laid_over_the_plan
- AC-3: WHEN a drafted move, new session and removal are then written THEN each lands where the draft put it.
  verified: tests/traen/app/test_draft_matches_put_sessions.py::test_a_move_a_new_session_and_a_removal_land_where_the_overlay_put_them
- AC-4: WHEN a draft sends a past or done session back unchanged after a threshold change THEN it reads the
  stored minutes and intensity, as the write keeps them.
  verified: tests/traen/app/test_draft_matches_put_sessions.py::test_a_past_or_done_session_sent_back_keeps_its_derived_values_on_both_sides
