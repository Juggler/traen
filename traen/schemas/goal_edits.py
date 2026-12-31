"""What the athlete sends when they add or change a goal on their Profile (``traen.app.goals_api``).

Only what is theirs (``plan_items.GOAL_OWN_FIELDS``, and whether the goal still stands) with, on a change, the
revision of the goal they were looking at. What a coach keeps on a goal has no field here, so a body that names it is
refused. What an event states and an ongoing goal does not is the format's rule (``plan_items.GoalFormat``).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from traen.schemas.plan_items import (
    GOAL_OWN_FIELDS,
    TEXT_MAX_CHARS,
    TITLE_MAX_CHARS,
    Day,
    GoalType,
    RaceSeconds,
)
from traen.schemas.storable import StorableBody

GoalTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX_CHARS)]
#: What the athlete wants of the goal, in their words.
GoalTarget = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TEXT_MAX_CHARS)]
Priority = Literal["A", "B", "C"]
#: The revision of the goal the screen showed (``ProfileGoal.revision``).
Revision = Annotated[int, Field(gt=0)]


class NewGoal(StorableBody):
    """A goal the athlete adds: an ``event`` with its day and priority, or an ongoing one with neither."""

    model_config = ConfigDict(extra="forbid")

    goal_type: GoalType = "event"
    title: GoalTitle
    on: Day | None = None
    priority: Priority | None = None
    target: GoalTarget | None = None
    target_time_s: RaceSeconds | None = None


class GoalChanges(StorableBody):
    """A change to one goal: a field left out is kept, and ``null`` clears the target or the target time.
    ``dropped`` true drops the goal, false brings it back."""

    model_config = ConfigDict(extra="forbid")

    revision: Revision
    title: GoalTitle | None = None
    on: Day | None = None
    priority: Priority | None = None
    target: GoalTarget | None = None
    target_time_s: RaceSeconds | None = None
    dropped: bool | None = None

    @model_validator(mode="after")
    def _only_the_target_clears(self) -> GoalChanges:
        cleared = [name for name in self.model_fields_set
                   if name not in ("target", "target_time_s") and getattr(self, name) is None]
        if cleared:
            raise ValueError(f"{', '.join(sorted(cleared))} cannot be cleared")
        return self

    def own(self) -> dict[str, Any]:
        """The athlete's own fields this change states, as the store writes them."""
        return self.model_dump(mode="json", include=self.model_fields_set & set(GOAL_OWN_FIELDS))


class GoalUndo(StorableBody):
    """Take back the last change of what is the athlete's own in a goal."""

    model_config = ConfigDict(extra="forbid")

    revision: Revision
