"""What the athlete sends when they change or take back an entry that is theirs whole, on their Profile: one of their
week (``schedule_edits``) or of their profile (``profile_edits``).

A change sends the entry whole, as it should read from now on, with the revision they were looking at.
"""

from __future__ import annotations

from typing import Annotated, Generic, TypeVar

from pydantic import ConfigDict, StringConstraints, model_validator

from traen.schemas.goal_edits import Revision
from traen.schemas.plan_items import OWN_NOTE_MAX_CHARS, TITLE_MAX_CHARS
from traen.schemas.storable import StorableBody

EntryTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX_CHARS)]
EntryNote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=OWN_NOTE_MAX_CHARS)]

Entry = TypeVar("Entry", bound=StorableBody)


class EntryChange(StorableBody, Generic[Entry]):
    """One change of an entry: ``entry`` is how it reads from now on; or ``removed``, true to take it out and false to
    bring it back."""

    model_config = ConfigDict(extra="forbid")

    revision: Revision
    entry: Entry | None = None
    removed: bool | None = None

    @model_validator(mode="after")
    def _one_change(self) -> EntryChange[Entry]:
        if (self.entry is None) == (self.removed is None):
            raise ValueError("a change states either the entry or whether it is removed")
        return self


class EntryUndo(StorableBody):
    """Take back the last change of an entry."""

    model_config = ConfigDict(extra="forbid")

    revision: Revision
