"""Keep past rides' loads on the power curve as it now reads them (WORKLOG D311): the hourly sync's last reading.

A ride between two all-out efforts is costed on the FTP the curve settled for its day (``ability_outings.settled_ftp``).
The transform does that for the ride it is given (``transformers.garmin``), but one all-out effort, label, flag or
merged report moves the rides around it too, and nothing else would transform those again. Only the load and its basis
hang on the curve, so they are written here in place, by the transform's own formula, and a retransform changes nothing
after. ``traen db retransform`` ends with it too, since it may have changed an all-out effort's own best.
"""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from traen.analytics.ability_curve import AbilityCurve
from traen.analytics.ability_outings import read_outings, settled_ftp
from traen.db.context import use_athlete
from traen.db.errors import error_fields
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.enums import LoadBasis, SportType
from traen.timezone import athlete_day
from traen.tss import curve_load

logger = structlog.get_logger(__name__)


def settle(session: Session) -> int:
    """Write the load of every ride the curve reads otherwise than it is stored, and say how many there were. A ride it
    no longer settles (an all-out label taken back) is queued once for the next transform, which scores it as before."""
    curve = AbilityCurve(read_outings(session))
    moved, unsettled = [], []
    for ride in session.execute(
        select(ActivityResult.id, ActivityResult.raw_activity_id, ActivityResult.started_at,
               ActivityResult.weighted_power, ActivityResult.duration_minutes, ActivityResult.load_score,
               ActivityResult.load_basis, ActivityResult.anomalies,
               RawActivity.raw_data["duration"].as_float().label("seconds"))
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(ActivityResult.sport_type == SportType.BIKE, RawActivity.provider == "garmin",
               RawActivity.processed.is_(True), ActivityResult.weighted_power > 0)
    ):
        ftp = None if "power_spikes" in (ride.anomalies or []) else settled_ftp(curve, athlete_day(ride.started_at))
        if ftp is None:
            if ride.load_basis == LoadBasis.POWER_CURVE:
                unsettled.append(ride.raw_activity_id)
            continue
        load = curve_load(ride.seconds or ride.duration_minutes * 60, ride.weighted_power, ftp)
        if (load, LoadBasis.POWER_CURVE) != (ride.load_score, ride.load_basis):
            moved.append({"id": ride.id, "load_score": load, "load_basis": LoadBasis.POWER_CURVE,
                          "hr_load_model": None})
    if unsettled:  # a recording's raw before any result (``traen.db.locks``)
        session.execute(update(RawActivity).where(RawActivity.id.in_(unsettled)).values(processed=False))
    if moved:
        session.execute(update(ActivityResult), moved)
    return len(moved) + len(unsettled)


def settle_ride_loads(athlete_id: uuid.UUID) -> None:
    """:func:`settle` for one athlete, in its own scope and transaction. Never raises: the pull it follows stands, and
    the next sync settles what this one did not."""
    try:
        with use_athlete(athlete_id), open_session() as session:
            count = settle(session)
        if count:
            logger.info("settled_loads.moved", rides=count)
    except Exception as exc:  # noqa: BLE001 - an estimate never costs the sync
        # The type and SQLSTATE only: a driver's message can quote a connection string.
        error_type, sqlstate = error_fields(exc)
        logger.error("settled_loads.failed", error_type=error_type, sqlstate=sqlstate)
