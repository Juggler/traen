"""The athlete's rides as the power curve reads them (``ability_curve``): the one place the estimate meets the store.

A ride brings its stored best efforts and what the athlete said of its hardest part (``SessionReport``). Recordings
with a sensor artefact or flagged by the athlete bring nothing, as in ``duration_curve``. A ride the athlete called
all out is also read at :data:`ALL_OUT_DURATIONS` from its stored stream, since the stored best efforts jump from 20
to 60 minutes and a 50-minute climb would otherwise count as its best 20 minutes. A stop counts as time (D308).
"""

from __future__ import annotations

import datetime as dt
import uuid
from itertools import accumulate

from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from traen.analytics.ability_curve import AbilityCurve, Ride
from traen.analytics.streams import read_stream
from traen.analytics.threshold_state.candidates import BLOCKING_ANOMALIES
from traen.db.models import ActivityResult, ActivityStream, PeakEffort
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.memo import memoized, tenant_key
from traen.timezone import athlete_day

#: Durations read from the stream of an all-out ride beside the stored ones, seconds.
ALL_OUT_DURATIONS = (600, 900, 1800, 2400, 3000)


def best_means(power: list[float | None], step_s: int, durations: tuple[int, ...]) -> dict[int, float]:
    """The best mean power over each duration the recording is long enough for; a second without a reading is 0 W."""
    total = [0.0, *accumulate(w or 0.0 for w in power)]
    spans = {seconds: round(seconds / step_s) for seconds in durations}
    return {seconds: max(b - a for a, b in zip(total, total[n:], strict=False)) / n
            for seconds, n in spans.items() if 0 < n < len(total)}


def read_rides(session: Session) -> list[Ride]:
    """Every ride with power of the athlete in scope."""
    said = {report.raw_activity_id: report for report in session.execute(
        select(SessionReport.raw_activity_id, SessionReport.effort_label, SessionReport.fresh)
        .where(SessionReport.raw_activity_id.is_not(None), SessionReport.effort_label.is_not(None)))}
    rides: dict[uuid.UUID, tuple[dt.date, uuid.UUID]] = {}
    bests: dict[uuid.UUID, dict[int, float]] = {}
    for row in session.execute(
        select(ActivityResult.id, ActivityResult.raw_activity_id, ActivityResult.started_at, ActivityResult.anomalies,
               PeakEffort.duration_seconds, PeakEffort.value)
        .join(PeakEffort, PeakEffort.activity_result_id == ActivityResult.id)
        .where(ActivityResult.sport_type == SportType.BIKE, PeakEffort.effort_type == "power",
               PeakEffort.duration_seconds.is_not(None))
    ):
        if not BLOCKING_ANOMALIES.intersection(row.anomalies or []):
            rides[row.id] = (athlete_day(row.started_at), row.raw_activity_id)
            bests.setdefault(row.id, {})[row.duration_seconds] = row.value
    all_out = [key for key, (_day, raw) in rides.items() if raw in said and said[raw].effort_label == "all_out"]
    for stream in session.scalars(
        select(ActivityStream).where(ActivityStream.activity_result_id.in_(all_out))
        .options(undefer(ActivityStream.payload))
    ) if all_out else ():
        payload = read_stream(stream, hr_source=None).payload
        power = payload.channels.get("power")
        if power:
            longer = best_means(power, payload.step_s, ALL_OUT_DURATIONS)
            bests[stream.activity_result_id] = longer | bests[stream.activity_result_id]
    return [Ride(day, bests[key], *(said[raw][1:] if raw in said else ())) for key, (day, raw) in rides.items()]


def power_curve(session: Session) -> AbilityCurve:
    """The athlete's curve, on their whole record; memoised per request."""
    return memoized(("power_curve", tenant_key()), lambda: AbilityCurve(read_rides(session)))


def curve_day(today: dt.date) -> dt.date:
    """The day today's curve is asked for: tomorrow, so a ride of this morning is in it."""
    return today + dt.timedelta(days=1)
