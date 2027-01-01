"""How the app answers the athlete's own write on their Profile (``goals_api``, ``schedule_api``, ``profile_api``)."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Protocol, TypeVar

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from traen.app.interactions_api import busy_as_503
from traen.app.refusals import RefusalAnswer
from traen.coach.items.own_edit import OwnEditRefused
from traen.db.context import use_athlete
from traen.db.session import get_engine, open_session
from traen.timezone import athlete_today

Part = TypeVar("Part", covariant=True)


class Builds(Protocol[Part]):
    """What builds the part of the page the write changed, as the Profile shows it on the athlete's day."""

    def __call__(self, session: Session, /, *, as_of: dt.date) -> Part: ...


def own_edit_answer(athlete_id: uuid.UUID, write: Callable[[Engine], object], build: Builds[Part]) -> Part:
    """Make ``write`` as the athlete, and answer with the part of the page it changed as it stands after it. A refusal
    (``OwnEditRefused``) is a 4xx with its code and a sentence the athlete reads (``traen.app.refusals``); another
    athlete's goal or entry is simply not found."""
    try:
        with use_athlete(athlete_id), busy_as_503():
            write(get_engine())
            with open_session() as session:
                return build(session, as_of=athlete_today())
    except OwnEditRefused as exc:
        raise RefusalAnswer(exc) from exc
