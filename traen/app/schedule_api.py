"""The schedule REST endpoints: the athlete's own week on their Profile, written by the athlete.

Under the dashboard's own login (``require_athlete``) and row-level security; Pydantic at every boundary
(``traen.schemas.schedule_edits``). The write is ``traen.coach.items.entry_edit``, a plan item's like a coach's,
authored :data:`~traen.interactions.input_log.APP`. Every answer is the week as the Profile now shows it
(:func:`own_edit_answer`). **No route deletes an entry**: it is taken out of the week, and can be brought back
(``PATCH`` with ``removed``).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends
from sqlalchemy import Engine

from traen.app.own_edit_answer import own_edit_answer
from traen.app.web_auth import require_athlete
from traen.coach.items.entry_edit import add_entry, change_entry, undo_entry_change
from traen.coach.items.schedule_edit import SCHEDULE
from traen.interactions.input_log import APP
from traen.pages.dashboard.schedule import build_my_week
from traen.schemas.dashboard import MyWeek
from traen.schemas.entry_edits import EntryChange, EntryUndo
from traen.schemas.schedule_edits import ScheduleEntry

router = APIRouter(prefix="/api/schedule", tags=["schedule"])


def _week_after(athlete_id: uuid.UUID, write: Callable[[Engine], object]) -> MyWeek:
    return own_edit_answer(athlete_id, write, build_my_week)


@router.post("", status_code=201, response_model=MyWeek)
def add(payload: ScheduleEntry, athlete_id: uuid.UUID = Depends(require_athlete)) -> MyWeek:
    """Add an entry to the athlete's week. One that already says the same is not added twice."""
    return _week_after(athlete_id, lambda engine: add_entry(engine, SCHEDULE, payload, author=APP))


@router.patch("/{entry_id}", response_model=MyWeek)
def change(entry_id: str, payload: EntryChange[ScheduleEntry],
           athlete_id: uuid.UUID = Depends(require_athlete)) -> MyWeek:
    """Change an entry, take it out of the week or bring it back. ``revision`` is the entry as the screen showed it:
    refused (``ENTRY_CHANGED``) when it changed since."""
    return _week_after(athlete_id, lambda engine: change_entry(engine, SCHEDULE, entry_id, payload, author=APP))


@router.post("/{entry_id}/undo", response_model=MyWeek)
def undo(entry_id: str, payload: EntryUndo, athlete_id: uuid.UUID = Depends(require_athlete)) -> MyWeek:
    """Take back the last change of an entry, whoever made it."""
    return _week_after(athlete_id,
                       lambda engine: undo_entry_change(engine, SCHEDULE, entry_id, payload.revision, author=APP))
