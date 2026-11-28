"""The plan as a draft leaves it: the types of the overlay (``traen.coach.draft.overlay``), which lays
a ``put_sessions`` payload over the stored sessions with the write's own parse.

They sit here, below the analytics, because the plan audit reads them (``traen.analytics.audit.dated``),
while the overlay that builds them parses each item with the write path and so sits above the
analytics, in ``traen.coach``.
"""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict

from traen.plan.schema import PlannedSession, WeekFile


class OverlaidSession(BaseModel):
    """One session of the plan as the draft leaves it."""

    model_config = ConfigDict(frozen=True)

    session: PlannedSession
    iso_week: str
    date: dt.date
    #: Its place in the week: the stored ordinal, or after them for a session new to it.
    ordinal: int
    #: From the draft rather than the store.
    drafted: bool = False
    #: The draft item it came from (``items[i]``), for a finding to name.
    item: int | None = None
    #: An id-less item the write's duplicate guard finds already on record — a live session
    #: with its date, sport, title and content: that session's id. The write answers
    #: ``existing`` and creates nothing, so the item is not one of the plan's sessions.
    existing: str | None = None
    #: The write's refusal of an id-less item a live session holds with other content
    #: (``write.duplicate_refusal``), or of one repeating an earlier id-less item of the draft.
    #: The item is laid over as drafted all the same.
    refused: str | None = None
    #: The item as sent, when ``session`` is not it: a stored session sent back as authored that
    #: is the record, which the write keeps, so ``session`` is the stored one and carries its
    #: numbers (``traen.coach.draft``).
    as_sent: PlannedSession | None = None

    @property
    def judged(self) -> PlannedSession:
        """What the write's per-item guards judge, and so the audit's checks: the item as sent."""
        return self.as_sent or self.session


class PlanOverlay(BaseModel):
    """The stored sessions dated ``first`` … ``last`` with the draft laid over them."""

    model_config = ConfigDict(frozen=True)

    first: dt.date
    last: dt.date | None
    #: Every session of the plan in the span, in date order, then the week's own order.
    sessions: list[OverlaidSession]
    #: Every draft item as placed, inside the span or not; one the write would answer with
    #: a live session (``existing``) is here and not among ``sessions``.
    drafted: list[OverlaidSession]
    #: The ids the draft leaves out, each with the date it is on record for.
    removed: dict[str, dt.date]
    #: The dates a drafted session that names a stored one moves away from.
    moved_from: dict[str, dt.date]

    def touched_dates(self) -> list[dt.date]:
        """Every date the draft changes: where its sessions land, and where a moved or
        removed session was."""
        return sorted({*(o.date for o in self.drafted), *self.removed.values(), *self.moved_from.values()})

    def week(self, iso_week: str) -> WeekFile:
        """One ISO week of the overlaid plan, its sessions in the week's own order."""
        return WeekFile(iso_week=iso_week, sessions=[o.session for o in self.in_week(iso_week)])

    def in_week(self, iso_week: str) -> list[OverlaidSession]:
        return sorted((o for o in self.sessions if o.iso_week == iso_week), key=lambda o: (o.ordinal, o.date))
