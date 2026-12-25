"""The Strength screen (``GET /api/strength``, WORKLOG D317): every exercise done, with its rep max and its sessions."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from traen.schemas.strength import BodyPart, MaxBasis


class _Page(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RepMax(_Page):
    """An estimate and its 80 % range, in the exercise's unit."""

    load: float
    low: float
    high: float


class DatedLoad(_Page):
    load: float
    reps: int
    date: date


class EstimatePoint(RepMax):
    """The one rep max as estimated on a day that said something of it; ``tested`` when it was lifted that day."""

    date: date
    tested: bool


class TypedMax(DatedLoad):
    """A max the athlete typed in, as they typed it; its ``id`` takes it back."""

    id: uuid.UUID
    unit: str


class ExerciseSession(_Page):
    date: date
    activity_key: str
    session_id: str | None
    #: The sets as the screen prints them: "60 kg × 8 · 80 kg × 5, 5, 4".
    sets: str
    #: The heaviest load of the day against an outside weight.
    top: float | None


class MaxTestSet(_Page):
    reps: int
    load: float


class MaxTest(_Page):
    """``strength_max.Ladder``, for a lift done often enough of late to be tested."""

    warm_up: list[MaxTestSet]
    first: float
    step: float
    last_step: float


class ExerciseRow(_Page):
    key: str
    title: str
    body_part: BodyPart
    unit: str | None
    #: Whether a rep max is estimated for this kind of lift, so whether a max can be typed in.
    estimated: bool
    one: RepMax | None
    three: RepMax | None
    #: What the latest set behind the estimate rests on, and its day.
    est_from: MaxBasis | None
    est_on: date | None
    tested: DatedLoad | None
    best: DatedLoad | None
    #: Whether a one rep max test fits the lift, and the test when it is ready for one.
    testable: bool
    test: MaxTest | None
    #: Oldest first.
    curve: list[EstimatePoint] = Field(default_factory=list)
    #: Latest first, both.
    maxes: list[TypedMax] = Field(default_factory=list)
    sessions: list[ExerciseSession] = Field(default_factory=list)


class StrengthPayload(_Page):
    generated_at: datetime
    today: date
    #: The most recently done first, warm-ups left out.
    exercises: list[ExerciseRow] = Field(default_factory=list)
