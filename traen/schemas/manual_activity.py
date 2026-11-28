"""The manual-activity log — the canonical payload behind a self-reported session.

A completed session the athlete reports without a device recording (``log_activity``:
"I just did a 60 min paddle match, log it"; dashboard: the completed-click) is stored
verbatim as ``RawActivity.raw_data`` with ``provider="manual"``, exactly like a
Garmin summary payload — the report is the raw source, the ``ActivityResult`` is
derived from it by :mod:`traen.transformers.manual` and rebuilt by
``traen db retransform``.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.enums import SportType
from traen.schemas.strength import (
    StrengthSetActual,
    validate_unique_strength_set_coordinates,
)
from traen.schemas.swim_report import SwimReport
from traen.timezone import athlete_zone, zone_from_name

# The rungs of the manual estimation ladder — the values the write path may
# freeze into ``load_basis`` on this payload: the transformer re-derives
# rpe/sport_default loads on retransform, while explicit/planned_session loads
# are frozen at log time. On a swim none of them is read: its load is its minutes
# times the flat rate (``traen/swim_load.py``), and what is frozen stays stored.
# ``swim_report`` and ``swim_totals`` are a swim's rungs before that rule, kept
# because payloads in production hold these names. The column every transformer
# writes speaks ``traen.enums.LoadBasis``, and
# ``transformers/manual.py::LOAD_BASIS_FOR_RUNG`` is the one mapping.
ManualLoadRung = Literal["explicit", "swim_report", "swim_totals", "planned_session", "rpe", "sport_default"]


#: A log's bounds, which a tick clamps a swim to (``sync/manual.py``).
MAX_LOGGED_MINUTES = 600
MAX_LOGGED_LOAD = 600.0


class ManualActivityLog(BaseModel):
    """One self-reported completed session, as the athlete stated it.

    ``load_score``/``load_basis`` are set only for the frozen ladder rungs
    (explicit value, or the linked planned session's estimate resolved at log
    time). When absent, the manual transformer derives the load
    (``transformers/manual.py::estimate_manual_load``: ``rpe`` or the sport
    default) — deliberately erring LOW: an unquantified easy session should
    barely move the load curve. A swim's load is always its minutes times the
    flat rate, whatever is stated here.
    """

    model_config = ConfigDict(extra="forbid")

    sport: SportType
    title: str = Field(min_length=1, max_length=120)  # "Paddle match", "Easy yoga"
    date: dt.date  # the day it happened (athlete-local)
    # Athlete-LOCAL clock time, as they would say it ("ran at 18:00"), in the
    # same calendar as ``date``; omitted → a 12:00-local placeholder. It was
    # documented as UTC while ``date`` was local, so a summer "18:00" would have
    # landed at 20:00 local — outside the device sync's overlap window, leaving
    # both the self-report and the synced ride standing (pipeline audit §2.13).
    start_time: dt.time | None = None
    # The IANA zone ``date`` + ``start_time`` were stated in, FROZEN when the row
    # was written. Without it ``started_at_utc()`` re-derived the instant from the
    # athlete's CURRENT zone, so `traen db retransform` after
    # `traen athlete set-timezone` MOVED every historical self-report's
    # ``started_at`` — a retransform is supposed to re-derive rows, not relocate
    # the sessions they record. None on rows written before this field existed
    # (and when the process zone is a bare UTC offset rather than a zone key):
    # those still read the current zone, exactly as they always did.
    timezone: str | None = None
    duration_minutes: int = Field(gt=0, le=MAX_LOGGED_MINUTES)
    distance_km: float | None = Field(default=None, gt=0, le=500)
    avg_hr: int | None = Field(default=None, ge=40, le=230)
    rpe: int | None = Field(default=None, ge=1, le=10)  # session RPE, 1 easy … 10 maximal
    feel: int | None = Field(default=None, ge=1, le=5)
    notes: str | None = Field(default=None, max_length=2000)
    strength_sets: list[StrengthSetActual] | None = Field(default=None, max_length=300)
    # The athlete's written set description plus its confirmed parse. Present
    # only for swim, where device data is unreliable enough that the athlete's
    # own account of the pace clock is the better source.
    swim_report: SwimReport | None = None
    load_score: float | None = Field(default=None, ge=0, le=MAX_LOGGED_LOAD)
    load_basis: ManualLoadRung | None = None
    # The planned session's `s_` id when materialised from a specific planned session
    # (dashboard completed-click); log_activity leaves it None and the normal
    # date+sport matching applies.
    planned_session_id: str | None = None
    # The athlete explicitly confirmed this is a SEPARATE session from an
    # overlapping one (log_activity's allow_duplicate). Device data normally wins on
    # overlap (sync supersedes the self-report); a confirmed-distinct row is
    # never superseded.
    confirmed_distinct: bool = False
    # "import": a bulk transcription of an athlete's own pre-device log
    # (`traen import-activities`), kept distinct so every imported row stays findable.
    # "chat" and "routine": older rows from the deleted in-app agents.
    source: Literal["chat", "dashboard", "routine", "mcp", "import"]

    @model_validator(mode="after")
    def freeze_the_reporting_zone(self) -> "ManualActivityLog":
        """Stamp the athlete's current zone on a NEW log; leave a stored one alone.

        Runs on construction (the write paths) and on ``model_validate`` of a
        stored payload — the latter already carries a name, so re-validating a
        row can never restamp it with today's zone.
        """
        if self.timezone is None:
            key = getattr(athlete_zone(), "key", None)
            if key:
                object.__setattr__(self, "timezone", str(key))
        return self

    @model_validator(mode="after")
    def validate_strength_capture_sport(self) -> "ManualActivityLog":
        if self.strength_sets and self.sport != SportType.STRENGTH:
            raise ValueError("strength_sets are only valid for strength activities")
        validate_unique_strength_set_coordinates(self.strength_sets or [])
        return self

    @model_validator(mode="after")
    def validate_swim_report_sport(self) -> "ManualActivityLog":
        if self.swim_report is not None and self.sport != SportType.SWIM:
            raise ValueError("swim_report is only valid for swim activities")
        return self

    def reporting_zone(self) -> dt.tzinfo:
        """The zone ``date`` + ``start_time`` were stated in: the one frozen on the
        row, else the athlete's current zone (rows written before the field, and
        deployments whose process zone is a bare offset). A stored name tzdata no
        longer knows falls back the same way rather than raising on a read."""
        if self.timezone:
            try:
                return zone_from_name(self.timezone)
            except ValueError:
                pass
        return athlete_zone()

    def started_at_utc(self) -> dt.datetime:
        """The row timestamp as a UTC instant: the reported athlete-local start
        (``date`` + ``start_time`` in :meth:`reporting_zone`), else 12:00 local.

        The placeholder sits at local noon so that it stays on the same UTC
        calendar date as ``date`` for any zone within eleven hours of UTC —
        the duplicate guard and the device sync's supersession both fall back
        to a same-day comparison (on the athlete's calendar) when no time was
        reported.

        Reading the FROZEN zone rather than the current one is what makes a
        retransform idempotent across a timezone change: the athlete ran at
        18:00 on the day they said, and that instant does not move because they
        later told the app where they live.
        """
        clock = self.start_time or dt.time(12, 0)
        return dt.datetime.combine(self.date, clock, tzinfo=self.reporting_zone()).astimezone(dt.timezone.utc)

    @property
    def start_time_defaulted(self) -> bool:
        return self.start_time is None
