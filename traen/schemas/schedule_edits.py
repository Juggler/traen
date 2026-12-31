"""What the athlete sends when they add or change an entry of their own week on their Profile
(``traen.app.schedule_api``).

An entry is theirs whole, so a change sends it whole, as it should read from now on, with the revision they were
looking at. What each type of entry states is the format's rule (``plan_items.ScheduleFormat``).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from traen.schemas.goal_edits import Revision
from traen.schemas.plan_items import (
    SCHEDULE_NOTE_MAX_CHARS,
    SCHEDULE_WHEN_MAX_CHARS,
    SPORTS_MAX,
    TITLE_MAX_CHARS,
    Day,
    DayMinutes,
    ScheduleType,
    SportName,
    Weekday,
)
from traen.schemas.storable import StorableBody

EntryTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX_CHARS)]
EntryNote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=SCHEDULE_NOTE_MAX_CHARS)]
EntryWhen = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=SCHEDULE_WHEN_MAX_CHARS)]


class ScheduleEntry(StorableBody):
    """An entry of the athlete's week, whole: a field left out is not stated."""

    model_config = ConfigDict(extra="forbid")

    schedule_type: ScheduleType
    title: EntryTitle | None = None
    day_minutes: dict[Weekday, DayMinutes] | None = None
    weekday: Weekday | None = None
    sport: SportName | None = None
    minutes: DayMinutes | Literal["usual"] | None = None
    coached: bool = False
    starts_on: Day | None = None
    ends_on: Day | None = None
    when: EntryWhen | None = None
    sports_closed: Annotated[list[SportName], Field(max_length=SPORTS_MAX)] = []
    note: EntryNote | None = None


class ScheduleChange(StorableBody):
    """One change of an entry: ``entry`` is how it reads from now on; or ``removed``, true to take it out of the week
    and false to bring it back."""

    model_config = ConfigDict(extra="forbid")

    revision: Revision
    entry: ScheduleEntry | None = None
    removed: bool | None = None

    @model_validator(mode="after")
    def _one_change(self) -> ScheduleChange:
        if (self.entry is None) == (self.removed is None):
            raise ValueError("a change states either the entry or whether it is removed")
        return self


class ScheduleUndo(StorableBody):
    """Take back the last change of an entry."""

    model_config = ConfigDict(extra="forbid")

    revision: Revision
