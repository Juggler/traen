"""What a planned day runs into in the athlete's own week: the one shape the audit, the training dose and the Calendar
say it in. Which days, and what counts, is ``traen.plan.my_week.days_outside``'s alone."""

from __future__ import annotations

from datetime import date as _date

from pydantic import BaseModel, ConfigDict

from traen.enums import SportName


class FixedNotPlanned(BaseModel):
    """A session the athlete has on that weekday which the plan does not hold yet."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    title: str
    minutes: int


class DayOutside(BaseModel):
    """A day from today on whose plan falls outside the athlete's own week: it holds more than their time for it, or a
    session of a sport that is closed to them then. Facts of the plan, never a flag; what does not apply is None."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    date: _date
    #: What counts against the day's time, and that time, in whole minutes: both, and only where the first is over it.
    counted_min: int | None = None
    time_min: int | None = None
    #: The stretch of days whose own time that is; None where it is the usual week's.
    stretch: str | None = None
    #: What ``counted_min`` holds beside what is planned.
    not_planned: list[FixedNotPlanned] | None = None
    #: The sports of the day's sessions that are closed.
    closed: list[SportName] | None = None
