"""What was looked at between two weekly reviews, for the brief: so that the other coach does not do it again.

A look (``traen.chat.looks``) is the coach in the app checking whether something that happened changes the days ahead.
The athlete's own Claude reads the same plan and has seen none of that conversation; these lines say what a look was
about and whether it changed the plan. What it changed is among the last changes, and why is on the change itself.
"""

from __future__ import annotations

import datetime as dt
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.coach_chat_models import CoachLook
from traen.timezone import athlete_day, athlete_zone, naive_utc

#: How far back the looks are listed: longer than one week between reviews.
SHOWN_FOR = dt.timedelta(days=8)


class Looked(NamedTuple):
    """A finished look: its day, its events as ``(kind, ref)``, and what came of it."""

    day: dt.date
    events: tuple[tuple[str, str], ...]
    outcome: str
    changes: int


def lately(s: Session, today: dt.date) -> list[Looked]:
    """The looks of the last days, newest first; one that failed and changed nothing settled nothing and is left out."""
    since = naive_utc(dt.datetime.combine(today, dt.time(), tzinfo=athlete_zone()) - SHOWN_FOR)
    rows = s.scalars(select(CoachLook).where(CoachLook.created_at >= since, CoachLook.outcome.is_not(None))
                     .order_by(CoachLook.created_at.desc(), CoachLook.id)).all()
    return [Looked(athlete_day(row.created_at), tuple((e["kind"], e["ref"]) for e in row.events), row.outcome,
                   row.changes)
            for row in rows if row.changes or row.outcome != "failed"]
