"""The session write path's transaction frame (the path's rules: ``traen.coach.write``).

What every verb's transaction is made of: the errors it refuses with, the readers it is handed
and the one anchor read it derives against, the past/done guard at a verb, the week locks, the
token comparison, the write transaction itself, and the stamp every revision of one write
carries, with the session and item ids its reason names.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from contextlib import contextmanager
from typing import Callable

import structlog
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from traen.analytics.forecast.estimator import DERIVED_DURATION_SPORTS
from traen.analytics.prediction.record import prediction_for_write
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.coach import past_guard
from traen.coach.derived import WriteAnchors
from traen.coach.items.checks import reason_refs
from traen.db.coach_models import PlanSession
from traen.db.errors import UNIQUE_VIOLATION, error_fields
from traen.db.scoped import bound_lock_wait, lock_week
from traen.db.session import session_scope
from traen.plan.file_io import PlanLoadError
from traen.plan.revision import stale_reason
from traen.plan.schema import PlannedSession
from traen.schemas.storable import CANNOT_BE_STORED, storable
from traen.timezone import athlete_today, athlete_zone

#: Reads the :class:`AnchorSnapshot` a write derives against — its minutes (W3e), its
#: effective intensity (W1b) and its prediction records (W2c), all from this one read —
#: through the selection pipeline: ``traen.analytics.zones_view.anchor_reader(engine)``.
#: Typed and narrow (anchor values with provenance, zone bands, table hashes). It is
#: INJECTED, and required on every verb that writes a session, because this module
#: may not reach the threshold pipeline itself: its import closure runs through the
#: week summary to ``traen.plan.commitments``, which gap 22's ``commitment-authorship``
#: guard keeps out of the plan write pipeline. Required rather than optional because an
#: optional one is P6e (session stimulus): only the CLI passed it, so every agent's
#: session kept the minutes the agent typed.
AnchorReader = Callable[[], AnchorSnapshot]


#: Reads which stored sessions already have their matched activity, for the past/done
#: guard (``traen.coach.past_guard``), in the session it is handed (the write transaction's,
#: under its week locks, or a first pass's own): ``{session_id: stored date}`` in, the
#: executed ids out. The week summary's matcher answers it
#: (``traen.analytics.executed_sessions.executed_session_ids_in``, the required read), and that
#: matcher reaches the commitment expander, which ``commitment-authorship`` keeps out of this
#: module's import closure — so it is INJECTED, and required on every verb that writes a
#: session, for the reason ``AnchorReader`` is: an optional guard is one some caller forgets.
ExecutedReader = Callable[[Session, Mapping[str, dt.date]], AbstractSet[str]]


log = structlog.get_logger(__name__)


class AnchorRead(BaseModel):
    """What one write's anchor read gave it: the snapshot it read (None when no session
    it authors has a derived duration, or when the read RAISED), the anchors to derive
    against in resolver form (the empty fallback after a failed read), and the
    exception's class name for :attr:`PutResult.anchor_read_failed`.

    A session is derived and forecast on the set of its own day (``AnchorSnapshot.for_day``):
    :meth:`on` and :meth:`prediction` take the session's date, so a session on the read day
    reads before that day's activities and a later one on them (E-S185)."""

    model_config = ConfigDict(frozen=True)

    snapshot: AnchorSnapshot | None = None
    anchors: WriteAnchors | None = None
    failed: str | None = None

    def on(self, day: dt.date | None) -> WriteAnchors | None:
        """The anchors a session dated ``day`` derives against, in resolver form."""
        if self.snapshot is None or self.snapshot.for_day(day) is self.snapshot:
            return self.anchors
        return self.snapshot.for_day(day).resolver()

    def prediction(self, model: PlannedSession, day: dt.date | None) -> Callable[[], dict | None]:
        """The prediction record (W2c) a revision cut for ``model``, dated ``day``, carries when
        the revision creates the session or changes its prediction input (``upsert_session``
        calls it then; otherwise it carries the record in force), from this same read."""
        snapshot = self.snapshot.for_day(day) if self.snapshot is not None else None
        return lambda: prediction_for_write(model, snapshot, failed=self.failed)


def write_anchors(read_anchors: AnchorReader, models: Iterable[PlannedSession]) -> AnchorRead:
    """The anchors this write derives minutes against. A strength-only write reads
    nothing.

    A read that RAISES does not fail the write. A derived value never gates content:
    the fail-closed gates are about the content's validity, and a threshold read error
    is not a content problem, while failing closed would refuse every run, bike and
    swim write for the athlete, easing writes included. So the error is logged at
    warning with the exception, and the write goes on exactly as if no anchor were
    usable: percent and zone bouts derive from the prescription (W3a), distance and
    offset bouts keep their authored minutes. It is MARKED, never silent (a silent
    swallow is P6e's class of failure): the result names it in ``anchor_read_failed``,
    apart from a merely missing anchor (the estimator's ``anchor_unusable``).
    """
    if not any(m.sport in DERIVED_DURATION_SPORTS for m in models):
        return AnchorRead()
    try:
        snapshot = read_anchors()
        return AnchorRead(snapshot=snapshot, anchors=snapshot.resolver())
    except Exception as exc:  # noqa: BLE001 — a derived value never costs the write
        log.warning("plan write anchor read failed", error=type(exc).__name__, exc_info=exc)
        return AnchorRead(anchors=({}, {}), failed=type(exc).__name__)


class PlanWriteError(RuntimeError):
    """A plan write refused, nothing written; the message is the whole answer. ``code``, when the raise
    names one (``STALE_BASE_REVISION``, validation's first blocking code), is the refusal's stable code
    for the call record (``traen.app.mcp.calls.refusal_code_of``), carried apart from the message, which
    may also name it (validation's ``[STRUCTURE_IN_PROSE]``) or not; neither is read from the other."""

    def __init__(self, *args: object, code: str | None = None) -> None:
        super().__init__(*args)
        self.code = code


class PlanWriteConflict(PlanWriteError):
    """The entity moved underneath the caller (another writer) — nothing written.

    Always carries the CURRENT ``base_revision`` and the exact re-read that
    recovers, and never anything belonging to another athlete: it is built from
    this athlete's own RLS-scoped rows.
    """


class PastOrDoneRefused(PlanWriteError):
    """The write would change a session dated before the athlete's today, or one that
    already has its matched activity (``traen.coach.past_guard``) — nothing written.
    Only the test seeds pass ``allow_past_or_done`` (``past-done-override``); no command or tool can."""


def executed_in(s: Session, read_executed: ExecutedReader, *, verb: str) -> past_guard.ExecutedReader:
    """``read_executed`` bound to ``s``. A week it cannot load refuses the write, coded
    ``COMPLETION_UNREADABLE``: no session of it can be told done or open there
    (``traen.analytics.executed_sessions``)."""

    def read(candidates: Mapping[str, dt.date]) -> AbstractSet[str]:
        try:
            return read_executed(s, candidates)
        except PlanLoadError as exc:
            raise PastOrDoneRefused(
                f"{verb} refused: which sessions already have their matched activity cannot be read, because a "
                f"stored week does not load ({exc}). Nothing was written.", code="COMPLETION_UNREADABLE",
            ) from exc

    return read


def guard_past_or_done(
    touches: Iterable[past_guard.SessionTouch | None], *, verb: str, s: Session, read_executed: ExecutedReader,
    allow: bool, kept: Mapping[str, dt.date] | None = None, hint: str = "",
) -> frozenset[str]:
    """The past/done guard at one of this package's session verbs (``past_guard.judge``), its executed
    read in ``s`` (:func:`executed_in`): raise :class:`PastOrDoneRefused` with the first refusal, whoever
    writes; else return the sessions among ``kept`` (named, left as authored, by stored date) that are the
    record, which the write stores nothing for (``revisions.upsert_session``'s ``record``). A test seed's
    ``allow`` lifts the guard whole: nothing refused, nothing held as the record."""
    if allow:
        return frozenset()
    verdict = past_guard.judge(touches, verb=verb, today=athlete_today(),
                               read_executed=executed_in(s, read_executed, verb=verb), kept=kept, hint=hint)
    if verdict.refusal is not None:
        raise PastOrDoneRefused(verdict.refusal)
    return verdict.record


def lock_weeks(s: Session, iso_weeks: Iterable[str], session_ids: Iterable[str | None] = ()) -> None:
    """Take the week-subtree write locks for this write, in a fixed order, each waited for no longer
    than ``db.scoped.LOCK_WAIT`` (:func:`~traen.db.scoped.bound_lock_wait`; a wait that runs out is
    ``BUSY`` at the tool).

    Every target week, plus every week that owns one of ``session_ids`` now (a session write can
    move a session into another week), locked in one sorted pass of iso weeks, so two writers
    touching the same pair of weeks can never take them in opposite orders and deadlock. The owner
    lookup is unlocked: it only ever ADDS a week to the set, so a target week's own guarantee does
    not depend on it. A write that takes the athlete's item lock (``put_sessions``' brief check)
    takes it first: the item lock, then the week rows."""
    bound_lock_wait(s)
    ids = [sid for sid in session_ids if sid]
    owners: set[str] = set()
    if ids:
        owners = {
            row[0]
            for row in s.execute(
                select(PlanSession.iso_week).where(PlanSession.id.in_(ids))
            ).all()
        }
    for week in sorted(set(iso_weeks) | owners):
        lock_week(s, week)


def raise_if_stale(base_revision: str | None, current: str, *, what: str, reread: str) -> None:
    message = stale_reason(base_revision, current, what=what, reread=reread)
    if message:
        raise PlanWriteConflict(message, code="STALE_BASE_REVISION")


@contextmanager
def write_txn(engine: Engine, *, conflict: str):
    """One write transaction whose unique-key violation reads as a conflict, :class:`PlanWriteConflict`
    with ``conflict``: the verb's own words for what landed first and how to recover, since a write
    with a token, a restore and an operator's command recover differently.

    Creating an object that does not exist yet has no row to lock, so its
    serialization point is the primary key: two writers inserting the same week,
    session id or revision both pass their guards and one loses at COMMIT.
    That loss is a conflict — the same answer, from the database's own guarantee
    rather than a check. Only a unique violation (SQLSTATE 23505) is that race: any
    other integrity error (a foreign key, a NOT NULL, a CHECK) is a fault of the write
    itself, and surfaces as itself rather than as "write again".

    The athlete's calendar zone is resolved before the transaction's connection is checked out: a
    scope's zone is read lazily through a session of its own (``traen.db.context.use_athlete``), and
    every read inside the transaction runs on its one connection.
    """
    athlete_zone()
    try:
        with session_scope(engine) as session:
            yield session
    except IntegrityError as exc:
        if error_fields(exc)[1] != UNIQUE_VIOLATION:
            raise
        raise PlanWriteConflict(conflict) from exc


class Stamp(BaseModel):
    """What every ``plan_revisions`` row one write cuts carries alike: who wrote it, the reason
    word for word, the write's id (minted once, inside the write's transaction) and the session
    and item ids the reason names (:func:`reason_links`)."""

    model_config = ConfigDict(frozen=True)

    author: str
    reason: str
    write_id: str
    reason_links: list[dict] | None = None
    #: On every row an undo of a whole write cuts (:func:`undo_write`): the write it undoes.
    reverts_write_id: str | None = None


def refuse_unstorable_reason(reason: str, *, verb: str) -> None:
    """A reason that cannot be stored is refused before any SQL (``traen.schemas.storable``)."""
    if not storable(reason):
        raise PlanWriteError(f"{verb} refused: the reason holds {CANNOT_BE_STORED}. Nothing was written.")


def reason_links(s: Session, reason: str, *, verb: str, creating: Iterable[str] = ()) -> list[dict] | None:
    """The session and plan-item ids ``reason`` names, as ``reason_links`` stores them, in order of
    first appearance; None when it names none. Resolved by ``items.checks.reason_refs``, which the
    item store's write shares (``creating``: the ids items of this same write carry). An unknown one
    refuses the whole write with :class:`PlanWriteError`, before anything lands: an unknown session
    id first, then an unknown item id. The item table is read only when the reason names such an id."""
    refs = reason_refs(s, reason, creating=creating)
    if refs.unknown_sessions:
        unknown = refs.unknown_sessions
        raise PlanWriteError(
            f"{verb} refused: the reason names {', '.join(unknown)}, which "
            f"{'is' if len(unknown) == 1 else 'are'} not a session of this plan (live, removed, or created by "
            "this call). Correct the id (plan_week lists the sessions) or leave it out of the reason. "
            "Nothing was written."
        )
    if refs.unknown_items:
        unknown = refs.unknown_items
        raise PlanWriteError(
            f"{verb} refused: the reason names {', '.join(unknown)}, which "
            f"{'is not an item' if len(unknown) == 1 else 'are not items'} of this plan. Correct the id "
            "(plan_items lists the items) or leave it out of the reason. Nothing was written."
        )
    return refs.links
