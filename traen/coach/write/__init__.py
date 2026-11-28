"""The plan write pipeline — every plan mutation goes through here.

    parse (Pydantic, YAML interchange) -> validate fail-closed -> one transaction
    (rows + *_revisions)

The package follows those steps. ``validate`` parses one dated session and holds the fail-closed
refusals the verbs run before their transactions; ``txn`` is the transaction's frame (the errors,
the injected readers and the one anchor read, the past/done guard at a verb, the week locks, the
token comparison, the write transaction, the stamp and the reason's links); ``revisions`` cuts the
rows (the content shapes, the container week, a session's place, every revision and tombstone).
Each verb has its module: ``put`` (``put_sessions``), ``restore`` (``revert``), ``undo`` (``undo_write``),
``repredict`` (``repredict_sessions``) and ``history`` (``session_revisions``, the one read). This
module names the package's public API (``__all__``). A name one module imports from another is
public in its own module and imported from there; a name only its own module reads is private.

Contracts (migration plan §5.2):
- ``put_sessions`` (the ``put_sessions`` tool) creates, replaces, moves and removes
  SESSIONS in one transaction: each item is one session dated by an ISO date, with its
  own token; nothing is removed unless named. Only the submitted sessions are validated.
  Storage keeps ``(iso_week, day)`` — a new or moved session is stored under its date's
  week and weekday code, and a session that keeps its date keeps its stored pair
  (``traen.plan.dates``).
- ``revert`` (the ``plan_revert`` tool) restores one session's earlier revision as a new
  one, validated as ``put_sessions`` validates what it writes, on the restored session only
  (``validate.refuse_structure_in_prose`` and the four submission guards; plan-store package 5):
  nothing else in the plan, and no season row, is read to judge it.
- ``undo_write`` (``plan_revert``'s ``write_id`` form) inverts every session change one
  write made, in one transaction, under the same checks and guard, as a write of its own
  that stamps ``reverts_write_id``; a repeat answers the undo already in force.
- A week row is a container: every session write creates the one it lands in when it
  has none (``revisions.ensure_week``). No code here writes a week's notes, structure or
  readiness rules; the rows on record are read as they stand.
- The past/done guard (``traen.coach.past_guard``) binds every session verb here,
  whoever calls: a session dated before the athlete's today, or one that already has
  its matched activity, is not changed. ``put_sessions``' ``allow_past_or_done`` is the
  one way past it, and only the test suite's seeds pass it: no command or tool can
  (``past-done-override``).
- Compare-and-write: ``base_revision`` is the token the caller's READ handed
  back (``traen.plan.revision``), and a write whose object has moved since
  raises ``PlanWriteConflict`` naming the current token and the re-read. The
  token is never refreshed at write time — a stale write is refused, not
  quietly re-based onto state the author never saw.
- The comparison is made under a ``SELECT … FOR UPDATE`` on the week row, so it
  is atomic against genuinely concurrent transactions rather than a Python check
  that a later UPDATE happily overwrites.
- Every write that cuts revisions stamps one write id on all of them (``coach_models.new_write_id``,
  minted inside its transaction): its sessions, removals and container weeks, for
  ``put_sessions`` and ``revert`` alike. The session and plan-item ids its reason names must exist
  (``txn.reason_links``): an unknown one refuses the write; the known ones are stored in
  ``reason_links``, and the reason itself word for word.
- Deletes are tombstoned (last state into ``plan_revisions``); a week row is
  NOT deleted when its last session goes — an empty planned week is
  meaningful: the Stats cards read a week on record as drafted, a planned bar of
  nothing where a week with no row draws none (``pages.dashboard.stats_context``),
  and the Calendar lists it (``plan.loader.stored_week_labels``).
- A ``general_info.key_session`` link is carried as stored, never authored
  (``put_sessions``).
- The deleted agents' governance is not here (the 2026-10 cleanup): no authority
  check, decision hook, evidence, expectation, acceptance, preservation or
  justification. The ``plan_revisions`` columns that recorded them keep their
  defaults.
"""

from traen.coach.write.history import SessionHistory, SessionRevision, session_revisions
from traen.coach.write.put import (
    SessionOutcome,
    SessionsResult,
    duplicate_matches,
    duplicate_refusal,
    keep_legacy_strength_tss,
    put_sessions,
)
from traen.coach.write.repredict import REPREDICT_AUTHOR, RepredictOutcome, RepredictResult, repredict_sessions
from traen.coach.write.restore import PutResult, revert
from traen.coach.write.revisions import WEEK_FIELDS, session_content, session_content_of, week_content
from traen.coach.write.txn import AnchorReader, ExecutedReader, PastOrDoneRefused, PlanWriteConflict, PlanWriteError
from traen.coach.write.undo import UndoneSession, UndoResult, undo_write
from traen.coach.write.validate import DatedSession, dated_session, derive_duration_checked, refuse_not_finite

__all__ = [
    # the verbs
    "put_sessions",
    "revert",
    "undo_write",
    "repredict_sessions",
    "session_revisions",
    # what they answer
    "SessionsResult",
    "SessionOutcome",
    "PutResult",
    "UndoResult",
    "UndoneSession",
    "RepredictResult",
    "RepredictOutcome",
    "REPREDICT_AUTHOR",
    "SessionHistory",
    "SessionRevision",
    # what they refuse with
    "PlanWriteError",
    "PlanWriteConflict",
    "PastOrDoneRefused",
    # what they are handed
    "AnchorReader",
    "ExecutedReader",
    # the parse and the duplicate guard, as the draft overlay reads a write (``traen.coach.draft``)
    "DatedSession",
    "dated_session",
    "derive_duration_checked",
    "refuse_not_finite",
    "duplicate_matches",
    "duplicate_refusal",
    "keep_legacy_strength_tss",
    # a week row's authored columns, and the content of its revision
    "WEEK_FIELDS",
    "week_content",
    # a session row's authored content, as its revision and the draft overlay read it
    "session_content",
    "session_content_of",
]
