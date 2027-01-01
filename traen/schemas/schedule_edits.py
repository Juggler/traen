"""An entry of their own week as the athlete sends it from their Profile (``traen.app.schedule_api``), to add it or as
it should read after a change (``entry_edits``). What each type of entry states is the format's rule
(``plan_items.ScheduleFormat``).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints

from traen.schemas.entry_edits import EntryNote, EntryTitle
from traen.schemas.plan_items import (
    SCHEDULE_WHEN_MAX_CHARS,
    SPORTS_MAX,
    Day,
    DayMinutes,
    ScheduleType,
    SportName,
    Weekday,
)
from traen.schemas.storable import StorableBody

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
