"""Fit the athlete's own heart-rate line in the hourly sync (WORKLOG D307): the job behind
``traen.analytics.response.own_hr``, and the one reading of the recordings a line is fitted to, which the backtest
(``scripts/hr_model_backtest.py``) reads through too.

**What a line is fitted to**: the steady stretches (``response.steady``) of the rides of its 90 days, on the usable FTP
and LTHR and the median resting heart rate of the athlete's today. Left out: a self-report, a heart rate from the
wrist sensor, a recording flagged as a glitch, a stretch over a stored heart-rate finding, one at 30 C or hotter
(``expected.HEAT_MARK_C``; outdoors in effect, since a ride indoors carries no temperature) and a recorded illness's
days. It is replayed over :data:`REPLAY_DAYS` more.

The fit runs on every hourly sync, new ride or not, since a threshold, a flag or an illness also changes it, and the
row is written only when the line did.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session, undefer

from traen.analytics.activity_history import provenance_by_raw_id
from traen.analytics.hr_at_pace import resting_hr_median
from traen.analytics.hr_findings import findings_by_raw
from traen.analytics.response import personal
from traen.analytics.response.expected import HEAT_MARK_C
from traen.analytics.response.own_hr import OwnHr, fit_own_hr
from traen.analytics.response.steady import Stretch, steady_stretches
from traen.analytics.streams import read_stream
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.db.context import use_athlete
from traen.db.errors import error_fields
from traen.db.models import ActivityResult, ActivityStream
from traen.db.own_hr_models import OwnHrLine
from traen.db.session import open_session
from traen.enums import HrSource, SportType
from traen.schemas.conditions import NOT_OUTDOOR_TYPE_KEYS
from traen.timezone import athlete_day, athlete_today, naive_utc, utc_bounds_for_local_days
from traen.transformers.garmin import TRAIL_RUN_TYPE_KEYS

logger = structlog.get_logger(__name__)

#: How far back a line is replayed on the athlete's own rides: half a year holds enough indoor rides to judge by.
REPLAY_DAYS = 180
#: The shortest recording worth decoding, minutes.
MIN_MINUTES = 10
#: How many streams are held at a time (the job has 1 GB).
BATCH = 20


@dataclass(frozen=True, slots=True)
class Recording:
    """One ride or run whose heart rate and output can be read."""

    id: uuid.UUID
    sport: str
    day: dt.date
    indoor: bool
    sensor: str | None
    temp_c: float | None
    #: The stored heart-rate findings, seconds from the start.
    findings: tuple[tuple[float, float], ...]

    @property
    def session(self) -> str:
        return f"{self.day.isoformat()}/{self.id.hex[:8]}"

    def faulty(self, stretch: Stretch) -> bool:
        return any(start < stretch.end_s and end > stretch.start_s for start, end in self.findings)


def read_recordings(
    session: Session, sports: Collection[str], *, first: dt.date | None = None
) -> tuple[list[Recording], list[dt.date], Counter]:
    """The recordings of ``sports`` from ``first`` on (None: all) worth decoding, oldest first; every day with a run, a
    ride or a swim; and what was left out, counted by why."""
    a = ActivityResult
    query = select(
        a.id, a.raw_activity_id, a.sport_type, a.started_at, a.duration_minutes, a.hr_source, a.anomalies, a.weather,
        a.avg_hr,
    ).where(a.sport_type.in_([SportType.RUN, SportType.BIKE, SportType.SWIM])).order_by(a.started_at)
    if first is not None:
        query = query.where(a.started_at >= naive_utc(utc_bounds_for_local_days(first, first)[0]))
    rows = session.execute(query).all()
    mine = [r for r in rows if r.sport_type.value in sports and (r.duration_minutes or 0) >= MIN_MINUTES and r.avg_hr]
    raw_ids = [r.raw_activity_id for r in mine]
    provenance, findings = provenance_by_raw_id(session, raw_ids), findings_by_raw(session, raw_ids)
    recordings, left_out = [], Counter()
    for r in mine:
        provider, type_key, located = provenance.get(r.raw_activity_id, ("manual", None, False))
        sport, indoor = r.sport_type.value, type_key in NOT_OUTDOOR_TYPE_KEYS
        why = ("self-report" if provider == "manual" else "wrist sensor" if r.hr_source is HrSource.WRIST_OPTICAL
               else "flagged" if athlete_flagged(r.anomalies) else "trail run" if type_key in TRAIL_RUN_TYPE_KEYS
               else "run without a position" if sport == "run" and (indoor or not located) else None)
        if why:
            left_out[f"{sport}: {why}"] += 1
            continue
        recordings.append(Recording(
            id=r.id, sport=sport, day=athlete_day(r.started_at), indoor=indoor,
            sensor=r.hr_source.value if r.hr_source else None, temp_c=(r.weather or {}).get("temp_c"),
            findings=tuple((f.start_s, f.end_s) for f in findings.get(r.raw_activity_id, [])),
        ))
    return recordings, sorted({athlete_day(r.started_at) for r in rows}), left_out


def read_stretches(
    session: Session, recordings: Sequence[Recording], left_out: Counter
) -> Iterator[tuple[Recording, list[Stretch]]]:
    """Each recording's steady stretches, :data:`BATCH` streams in memory at a time; one with none is counted."""
    for at in range(0, len(recordings), BATCH):
        batch = recordings[at : at + BATCH]
        streams = {
            row.activity_result_id: row for row in session.execute(
                select(ActivityStream).where(ActivityStream.activity_result_id.in_([r.id for r in batch]))
                .options(undefer(ActivityStream.payload))
            ).scalars()
        }
        for recording in batch:
            row = streams.pop(recording.id, None)
            if row is None:
                left_out[f"{recording.sport}: no stream"] += 1
                continue
            payload = read_stream(row, hr_source=None).payload
            session.expunge(row)
            found = steady_stretches(recording.sport, payload.channels, payload.step_s)
            if not found:
                left_out[f"{recording.sport}: no steady stretch"] += 1
            yield recording, found


def observed(recording: Recording, stretch: Stretch) -> personal.Observed:
    """A stretch as the line is fitted to it."""
    effort = personal.Effort(output=stretch.output, session_minutes=stretch.active_minutes,
                             bout_minutes=stretch.bout_minutes, indoor=recording.indoor)
    return personal.Observed(session=recording.session, day=recording.day, effort=effort, hr=stretch.hr)


def fit_current(session: Session, today: dt.date) -> OwnHr | None:
    """The line of the athlete in scope for the day after ``today``, today's rides included; None with no usable FTP,
    LTHR or resting heart rate, or too few rides."""
    from traen.analytics.zones_view import anchor_snapshot
    from traen.plan.items_read import illness_window

    snapshot = anchor_snapshot(session, as_of=today, same_day="never")
    ftp, lthr = snapshot.anchors.get("ftp"), snapshot.anchors.get("lthr_bike")
    replay_from = today - dt.timedelta(days=REPLAY_DAYS)
    first = replay_from - dt.timedelta(days=personal.Settings().window_days)
    illness = illness_window(session, first, today, today=today)
    ill = frozenset(illness.days) if illness is not None else frozenset()
    resting = resting_hr_median(session, today, ill)
    if ftp is None or lthr is None or resting is None:
        return None
    recordings, active_days, left_out = read_recordings(session, ["bike"], first=first)
    usable = [r for r in recordings if r.day not in ill and (r.temp_c or 0) < HEAT_MARK_C]
    rides = [observed(r, s) for r, found in read_stretches(session, usable, left_out) for s in found if not r.faulty(s)]
    anchors = personal.Anchors(lthr=lthr.value, output=ftp.value, resting=resting)
    return fit_own_hr(rides, today + dt.timedelta(days=1), anchors, active_days, replay_from=replay_from,
                      zone_sets=snapshot.zone_sets)


def refresh_own_hr(athlete_id: uuid.UUID) -> None:
    """Fit the athlete's line and store it, in its own scope and transaction. Never raises: an estimate never costs the
    sync, and a line left standing falls silent by itself (``own_hr.FURTHEST_AHEAD_DAYS``)."""
    try:
        with use_athlete(athlete_id), open_session() as session:
            own = fit_current(session, athlete_today())
            stored = session.execute(select(OwnHrLine)).scalar_one_or_none()
            fitted = own.model_dump(mode="json") if own is not None else None
            if stored is not None and fitted is None:
                session.delete(stored)
            elif stored is None and fitted is not None:
                session.add(OwnHrLine(fitted=fitted))
            elif stored is not None and stored.fitted != fitted:
                stored.fitted, stored.fitted_at = fitted, func.now()
    except Exception as exc:  # noqa: BLE001 - an estimate never costs the sync
        # The type and SQLSTATE only: a driver's message can quote a connection string.
        error_type, sqlstate = error_fields(exc)
        logger.error("own_hr.failed", error_type=error_type, sqlstate=sqlstate)
