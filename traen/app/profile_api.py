"""The profile REST endpoints: what the athlete says of themselves, written by the athlete on their Profile.

Their own limits, preferences and equipment, an entry each, and the values they state: their day of birth, their height
and a weight of today. Under the dashboard's own login (``require_athlete``) and row-level security; Pydantic at every
boundary (``traen.schemas.profile_edits``). The write is ``traen.coach.items.profile_edit``, a plan item's like a
coach's, authored :data:`~traen.interactions.input_log.APP`. Every answer is the part of the page it changed
(:func:`own_edit_answer`). **No route deletes anything**: an entry is taken off the profile and can be brought back
(``PATCH`` with ``removed``), and a value is followed by the next one.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends
from sqlalchemy import Engine

from traen.app.own_edit_answer import own_edit_answer
from traen.app.web_auth import require_athlete
from traen.coach.items.entry_edit import add_entry, change_entry, undo_entry_change
from traen.coach.items.profile_edit import PROFILE, state_values
from traen.interactions.input_log import APP
from traen.pages.dashboard.profile import build_body
from traen.pages.dashboard.profile_entries import build_profile_entries
from traen.schemas.dashboard import ProfileBody, ProfileEntries
from traen.schemas.entry_edits import EntryChange, EntryUndo
from traen.schemas.profile_edits import ProfileEntryEdit, StatedValues

router = APIRouter(prefix="/api/profile", tags=["profile"])


def _entries_after(athlete_id: uuid.UUID, write: Callable[[Engine], object]) -> ProfileEntries:
    return own_edit_answer(athlete_id, write, build_profile_entries)


@router.post("/entries", status_code=201, response_model=ProfileEntries)
def add(payload: ProfileEntryEdit, athlete_id: uuid.UUID = Depends(require_athlete)) -> ProfileEntries:
    """Add a limit, a preference or equipment. One that already says the same is not added twice."""
    return _entries_after(athlete_id, lambda engine: add_entry(engine, PROFILE, payload, author=APP))


@router.patch("/entries/{entry_id}", response_model=ProfileEntries)
def change(entry_id: str, payload: EntryChange[ProfileEntryEdit],
           athlete_id: uuid.UUID = Depends(require_athlete)) -> ProfileEntries:
    """Change an entry, take it off the profile or bring it back. ``revision`` is the entry as the screen showed it:
    refused (``ENTRY_CHANGED``) when it changed since."""
    return _entries_after(athlete_id, lambda engine: change_entry(engine, PROFILE, entry_id, payload, author=APP))


@router.post("/entries/{entry_id}/undo", response_model=ProfileEntries)
def undo(entry_id: str, payload: EntryUndo, athlete_id: uuid.UUID = Depends(require_athlete)) -> ProfileEntries:
    """Take back the last change of an entry, whoever made it."""
    return _entries_after(athlete_id,
                          lambda engine: undo_entry_change(engine, PROFILE, entry_id, payload.revision, author=APP))


@router.patch("/you", response_model=ProfileBody)
def state(payload: StatedValues, athlete_id: uuid.UUID = Depends(require_athlete)) -> ProfileBody:
    """State a day of birth, a height or a weight of today."""
    return own_edit_answer(athlete_id, lambda engine: state_values(engine, payload, author=APP), build_body)
