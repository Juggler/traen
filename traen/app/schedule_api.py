"""The schedule REST endpoints: the athlete's own week on their Profile, written by the athlete.

Under the dashboard's own login (``require_athlete``) and row-level security; Pydantic at every boundary
(``traen.schemas.schedule_edits``). The write is ``traen.coach.items.schedule_edit``, a plan item's like a coach's,
authored :data:`~traen.interactions.input_log.APP`. Every answer is the week as the Profile now shows it. A refusal is
an ``OwnEditRefused``, answered as a 4xx with its code and a sentence the athlete reads (``traen.app.refusals``);
another athlete's entry is simply not found. **No route deletes an entry**: it is taken out of the week, and can be
brought back (``PATCH`` with ``removed``).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends
from sqlalchemy import Engine

from traen.app.interactions_api import busy_as_503
from traen.app.refusals import RefusalAnswer
from traen.app.web_auth import require_athlete
from traen.coach.items.own_edit import OwnEditRefused
from traen.coach.items.schedule_edit import add_entry, change_entry, undo_entry_change
from traen.db.context import use_athlete
from traen.db.session import get_engine, open_session
from traen.interactions.input_log import APP
from traen.pages.dashboard.schedule import build_my_week
from traen.schemas.dashboard import MyWeek
from traen.schemas.schedule_edits import ScheduleChange, ScheduleEntry, ScheduleUndo
from traen.timezone import athlete_today

router = APIRouter(prefix="/api/schedule", tags=["schedule"])


def _week_after(athlete_id: uuid.UUID, write: Callable[[Engine], object]) -> MyWeek:
    """Make ``write`` as the athlete, and read their week as the Profile shows it after it."""
    try:
        with use_athlete(athlete_id), busy_as_503():
            write(get_engine())
            with open_session() as s:
                return build_my_week(s, as_of=athlete_today())
    except OwnEditRefused as exc:
        raise RefusalAnswer(exc) from exc


@router.post("", status_code=201, response_model=MyWeek)
def add(payload: ScheduleEntry, athlete_id: uuid.UUID = Depends(require_athlete)) -> MyWeek:
    """Add an entry to the athlete's week. One that already says the same is not added twice."""
    return _week_after(athlete_id, lambda engine: add_entry(engine, payload, author=APP))


@router.patch("/{entry_id}", response_model=MyWeek)
def change(entry_id: str, payload: ScheduleChange, athlete_id: uuid.UUID = Depends(require_athlete)) -> MyWeek:
    """Change an entry, take it out of the week or bring it back. ``revision`` is the entry as the screen showed it:
    refused (``SCHEDULE_CHANGED``) when it changed since."""
    return _week_after(athlete_id, lambda engine: change_entry(engine, entry_id, payload, author=APP))


@router.post("/{entry_id}/undo", response_model=MyWeek)
def undo(entry_id: str, payload: ScheduleUndo, athlete_id: uuid.UUID = Depends(require_athlete)) -> MyWeek:
    """Take back the last change of an entry, whoever made it."""
    return _week_after(athlete_id, lambda engine: undo_entry_change(engine, entry_id, payload.revision, author=APP))
