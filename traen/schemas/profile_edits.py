"""What the athlete sends from their Profile (``traen.app.profile_api``) of what they say of themselves: an entry of
theirs, a limit, a preference or equipment (``plan_items.ProfileFormat``, changed as ``entry_edits`` says), and the
values they state.
"""

from __future__ import annotations

from pydantic import ConfigDict, model_validator

from traen.schemas.entry_edits import EntryNote, EntryTitle
from traen.schemas.plan_items import BornOn, HeightCm, ProfileType, WeightKg
from traen.schemas.storable import StorableBody


class ProfileEntryEdit(StorableBody):
    """An entry of the athlete's profile, whole: a note left out is not stated."""

    model_config = ConfigDict(extra="forbid")

    profile_type: ProfileType
    title: EntryTitle
    note: EntryNote | None = None


class StatedValues(StorableBody):
    """What the athlete states of themselves now; a value left out stays as it is. Their weight is one of today."""

    model_config = ConfigDict(extra="forbid")

    born_on: BornOn | None = None
    height_cm: HeightCm | None = None
    weight_kg: WeightKg | None = None

    @model_validator(mode="after")
    def _states_something(self) -> StatedValues:
        if not self.model_dump(exclude_none=True):
            raise ValueError("no value is stated")
        return self
