"""What Memory reads (``GET /api/memory``, ``traen.app.memory``): everything the coaching Claudes keep about the
athlete and read back."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from traen.schemas.dashboard import MeasureView


class MemoryField(BaseModel):
    """One named field of an entry: its text (lines apart by a line break), or the entries it names, by id."""

    model_config = ConfigDict(extra="forbid")
    label: str
    text: str | None = None
    items: list[str] = Field(default_factory=list)


class MemoryAnswer(BaseModel):
    """One day's answer to a check-in, in words."""

    model_config = ConfigDict(extra="forbid")
    on: date
    text: str


class MemoryTouch(BaseModel):
    """The latest write of an entry: its athlete day, who wrote it, why, and which version it made."""

    model_config = ConfigDict(extra="forbid")
    on: date
    author: str
    reason: str
    version: int


class MemoryEntry(BaseModel):
    """One thing the coach keeps. ``title`` and ``body`` are what it says; ``fields`` is every other field that
    says something, so nothing stored is left out. ``state`` is a word only where it tells the entry apart."""

    model_config = ConfigDict(extra="forbid")
    id: str
    #: An item's kind as the store spells it, or ``check_in``, ``second_opinion``, ``wake_up`` or ``conversation``; and
    #: ``stated_value`` for a fact that states a value the Profile shows and nothing else.
    kind: str
    title: str
    body: str | None = None
    state: str | None = None
    #: Whether it still counts: False for one lifted, closed, superseded, answered or past.
    in_use: bool = True
    #: The day it is about (said, raced, checked, started), and the last of a span's.
    on: date | None = None
    until: date | None = None
    fields: list[MemoryField] = Field(default_factory=list)
    measures: list[MeasureView] = Field(default_factory=list)
    #: A race's recording, by its key (the activity's screen).
    activity: str | None = None
    answers: list[MemoryAnswer] = Field(default_factory=list)
    changed: MemoryTouch | None = None


class MemoryFieldChange(BaseModel):
    """One named field a revision changed: its label, and the value before and after as text (None:
    not stated then)."""

    model_config = ConfigDict(extra="forbid")
    field: str
    before: str | None = None
    after: str | None = None


class MemoryChange(BaseModel):
    """One item revision: its athlete day, who wrote it, the item it changed (its label at that
    revision), the reason and the named fields that changed (none on a creation)."""

    model_config = ConfigDict(extra="forbid")
    on: date
    author: str
    item_id: str
    label: str
    reason: str
    created: bool = False
    #: The item is withdrawn now: its history stays the athlete's, marked.
    withdrawn: bool = False
    fields: list[MemoryFieldChange] = Field(default_factory=list)


class MemoryPayload(BaseModel):
    """The entries, each kind in the order the screen lists it (what counts first), and the latest changes."""

    model_config = ConfigDict(extra="forbid")
    generated_at: datetime
    today: date
    entries: list[MemoryEntry] = Field(default_factory=list)
    changes: list[MemoryChange] = Field(default_factory=list)
    changes_total: int = 0
    #: Said when today's thresholds could not be read (``_text.THRESHOLDS_UNREADABLE``).
    thresholds_note: str | None = None
