"""``session_revisions``: one session's revisions, oldest first, as ``plan_history`` answers them
(the path's rules: ``traen.coach.write``)."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel
from sqlalchemy import Engine, select

from traen.coach import past_guard
from traen.db.coach_models import PlanRevision
from traen.db.session import session_scope
from traen.plan.drift import is_removal


class SessionRevision(BaseModel):
    """One revision of one session, as the session history reads it."""

    revision: int
    #: Where the session was at this revision (None when its content no longer resolves).
    date: dt.date | None = None
    author: str
    reason: str | None = None
    ts: str
    #: The revision is a removal: the session's last state, tombstoned.
    removed: bool = False
    #: The write that cut it, the same on every revision that write cut; None on a revision
    #: stored before write ids. No default, so ``plan_history`` shows the null.
    write_id: str | None


class SessionHistory(BaseModel):
    """One session's revisions, oldest first — what ``plan_history`` answers."""

    session_id: str
    revisions: list[SessionRevision]


def session_revisions(engine: Engine, session_id: str) -> list[SessionRevision]:
    """Every revision of one session, oldest first, each dated by the ``(iso_week, day)``
    its content held — over an adapter-owned engine."""
    with session_scope(engine) as s:
        rows = s.execute(
            select(PlanRevision)
            .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == session_id)
            .order_by(PlanRevision.revision)
        ).scalars().all()
        return [
            SessionRevision(
                revision=r.revision, date=_revision_date(r.content), author=r.author, reason=r.reason, ts=r.ts,
                removed=is_removal(r, rows[i - 1] if i else None), write_id=r.write_id,
            )
            for i, r in enumerate(rows)
        ]


def _revision_date(content: dict | None) -> dt.date | None:
    try:
        return past_guard.content_date(content or {})
    except (KeyError, TypeError, ValueError):
        return None
