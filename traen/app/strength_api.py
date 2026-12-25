"""The maxes the athlete types in on the Strength screen (WORKLOG D317); its page is ``traen.app.rest``'s.

A typed max is only added and taken back (``traen.db.strength_models.StrengthMax``): no route changes or deletes a row.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, update
from starlette.responses import Response

from traen.app.web_auth import require_athlete
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.strength_models import MOST_MAX_REPS, StrengthMax
from traen.pages.cache import PageName, PageRequest, serve_page
from traen.schemas.storable import StorableBody
from traen.timezone import athlete_today

router = APIRouter(prefix="/api/strength/maxes", tags=["strength"])


class MaxIn(StorableBody):
    """The most lifted for ``reps`` reps, none left, on ``lifted_on``."""

    model_config = ConfigDict(extra="forbid")

    exercise: str = Field(min_length=1, max_length=200)
    load: float = Field(gt=0, le=1000)
    unit: Literal["kg", "lb"]
    reps: int = Field(ge=1, le=MOST_MAX_REPS)
    lifted_on: dt.date


class MaxOut(BaseModel):
    id: uuid.UUID


@router.post("", status_code=201, response_model=MaxOut)
def add_max(body: MaxIn, athlete_id: uuid.UUID = Depends(require_athlete)) -> MaxOut:
    """Store a max for an exercise the page estimates one for. Typed again for the same day and reps, the new one
    stands and the earlier is withdrawn."""
    with use_athlete(athlete_id):
        if body.lifted_on > athlete_today():
            raise HTTPException(422, "That day has not come yet.")
        page = serve_page(PageRequest(page=PageName.STRENGTH), generated_at=dt.datetime.now(dt.timezone.utc)).document
        if not any(row["key"] == body.exercise and row["estimated"] for row in page["exercises"]):
            raise HTTPException(404, "No exercise of yours by that name takes a max.")
        typed = StrengthMax(exercise_key=body.exercise, reps=body.reps, load=body.load, load_unit=body.unit,
                            lifted_on=body.lifted_on)
        with open_session() as s:
            s.execute(_withdraw().where(StrengthMax.exercise_key == body.exercise, StrengthMax.reps == body.reps,
                                        StrengthMax.lifted_on == body.lifted_on))
            s.add(typed)
            s.flush()
            return MaxOut(id=typed.id)


@router.delete("/{max_id}", status_code=204)
def take_back(max_id: uuid.UUID, athlete_id: uuid.UUID = Depends(require_athlete)) -> Response:
    """Withdraw a typed max; the row stays."""
    with use_athlete(athlete_id), open_session() as s:
        if not s.execute(_withdraw().where(StrengthMax.id == max_id)).rowcount:
            raise HTTPException(404, "That max is not there any more.")
    return Response(status_code=204)


def _withdraw():
    return update(StrengthMax).where(StrengthMax.withdrawn_at.is_(None)).values(withdrawn_at=func.now())
