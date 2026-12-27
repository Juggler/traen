"""The athlete's rides and runs as the ability curve reads them (``ability_curve``): the one place the two meet.

Each brings its stored best efforts and what the athlete said of its hardest part (``SessionReport``). Recordings with a
sensor artefact or flagged by the athlete bring no power and no speed, as in ``duration_curve``; nor does a run indoors,
whose speed the watch estimates, or on a trail, where the ground sets it (E-S296). One the athlete called all out is
also read at :data:`ALL_OUT_SIZES` from its stored stream: the stored best efforts jump from 20 to 60 minutes, where a
50-minute climb would count as its best 20, and from 1.6 to 3 km, past what many run in a twelve-minute test, and from 5
to 10, where a 10 km race whose speeds sum to 9.96 would count as its best 5. A stop counts as time (D308).
"""

from __future__ import annotations

import datetime as dt
import math
import uuid
from itertools import accumulate
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from traen.analytics.ability_curve import BIKE, RUN, AbilityCurve, Outing
from traen.analytics.duration_curve import RUN_MAX_CREDIBLE_SPEED_MS
from traen.analytics.sanity import SanityVerdict, check_pace
from traen.analytics.streams import read_stream
from traen.analytics.threshold_state.candidates import BLOCKING_ANOMALIES
from traen.analytics.threshold_state.config import PROTOCOL_EXTRACTION_RULES
from traen.db.models import ActivityResult, ActivityStream, PeakEffort, RawActivity
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.memo import memoized, tenant_key
from traen.schemas.conditions import INDOOR_RUN_TYPE_KEYS
from traen.timezone import athlete_day
from traen.transformers.garmin import TRAIL_RUN_TYPE_KEYS

SHAPES = {SportType.BIKE: BIKE, SportType.RUN: RUN}
#: Sizes read from the stream of an all-out effort beside the stored ones: seconds of a ride, metres of a run.
ALL_OUT_SIZES = {SportType.BIKE: (600, 900, 1800, 2400, 3000),
                 SportType.RUN: (2000, 2400, 2700, 4000, 8000, 15000, 21097.5)}
#: And where the effort itself is asked for (:func:`all_out_efforts`): with the stored ones no two are more than a third
#: apart, and the longest is past what any estimate is compared at (E-S307). The curve keeps its own few, since its
#: trial is frozen (D310).
EFFORT_SIZES = {
    SportType.BIKE: (75, 90, 120, 150, 240, 360, 480, 600, 900, 1500, 1800, 2400, 3000, 4500, 5400, 7200, 9000, 10800),
    SportType.RUN: (1200, 1500, 2000, 2400, 2700, 4000, 6000, 8000, 12000, 15000, 18000, 21097.5, 25000, 30000, 35000,
                    42195, 50000)}
#: The stored best under a shape's shortest, and how many times that one it is in an effort over before it: the usual
#: 30 seconds over a minute (E-S290), and a judgement for 400 m over 800.
_SOONER = {SportType.BIKE: (30, 1.3), SportType.RUN: (400, 1.09)}


def best_means(power: list[float | None], step_s: int, durations: tuple[float, ...]) -> dict[float, float]:
    """The best mean power over each duration the recording is long enough for; a second without a reading is 0 W."""
    total = [0.0, *accumulate(w or 0.0 for w in power)]
    spans = {seconds: round(seconds / step_s) for seconds in durations}
    return {seconds: max(b - a for a, b in zip(total, total[n:], strict=False)) / n
            for seconds, n in spans.items() if 0 < n < len(total)}


def best_speeds(speed: list[float | None], step_s: int, distances: tuple[float, ...]) -> dict[float, float]:
    """The best mean speed over each distance the recording covers; a second without a reading is no distance."""
    gone = [0.0, *accumulate((v or 0.0) * step_s for v in speed)]
    best: dict[float, float] = {}
    for distance in distances:
        end = 0
        for start, from_ in enumerate(gone):
            while end < len(gone) and gone[end] - from_ < distance:
                end += 1
            if end == len(gone):
                break
            unused = (gone[end] - from_ - distance) / (gone[end] - gone[end - 1])
            best[distance] = max(best.get(distance, 0.0), distance / ((end - start - unused) * step_s))
    return best


def read_outings(session: Session, sport: SportType = SportType.BIKE, *, all_out_only: bool = False) -> list[Outing]:
    """Every ride (or run) of the athlete in scope, in the order they were done; one without a usable reading brings its
    day. ``all_out_only``: the few they called all out, at :data:`EFFORT_SIZES`, and nothing else read."""
    said = {report.raw_activity_id: report for report in session.execute(
        select(SessionReport.raw_activity_id, SessionReport.effort_label, SessionReport.fresh,
               SessionReport.minutes_in_reserve).where(SessionReport.raw_activity_id.is_not(None)))}
    # Nothing left says all out under any label (``EffortLabel``).
    spent = {raw for raw, r in said.items() if r.effort_label == "all_out" or r.minutes_in_reserve == 0}
    pushed = {raw for raw, r in said.items() if r.effort_label in ("race", "hard")}
    rows = session.execute(
        select(ActivityResult.id, ActivityResult.raw_activity_id, ActivityResult.started_at, ActivityResult.anomalies,
               ActivityResult.max_speed_ms, RawActivity.provider_activity_id,
               RawActivity.raw_data["activityType"]["typeKey"].as_string().label("kind"))
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(ActivityResult.sport_type == sport, ActivityResult.raw_activity_id.in_(spent) if all_out_only else True)
        .order_by(ActivityResult.started_at, ActivityResult.id)
    ).all()
    run = sport == SportType.RUN
    usable = {row.id for row in rows if not BLOCKING_ANOMALIES.intersection(row.anomalies or []) and not (
        run and (row.kind in INDOOR_RUN_TYPE_KEYS | TRAIL_RUN_TYPE_KEYS
                 or (row.max_speed_ms or 0) > RUN_MAX_CREDIBLE_SPEED_MS))}
    bests: dict[uuid.UUID, dict[float, float]] = {row.id: {} for row in rows}
    size = PeakEffort.distance_meters if run else PeakEffort.duration_seconds
    for key, over, value in session.execute(
        select(PeakEffort.activity_result_id, size, PeakEffort.value)
        .where(PeakEffort.effort_type == ("pace" if run else "power"), size.is_not(None),
               PeakEffort.activity_result_id.in_(usable) if all_out_only else True)
    ):
        if key not in usable:
            continue
        if not run:
            bests[key][over] = value
        elif value > 0:  # stored as seconds
            bests[key][over] = over / value
    all_out = [row.id for row in rows if row.id in usable and row.raw_activity_id in spent]
    sizes = EFFORT_SIZES if all_out_only else ALL_OUT_SIZES
    for stream in session.scalars(
        select(ActivityStream).where(ActivityStream.activity_result_id.in_(all_out))
        .options(undefer(ActivityStream.payload))
    ) if all_out else ():
        payload = read_stream(stream, hr_source=None).payload
        channel = payload.channels.get("speed" if run else "power")
        if channel:
            more = (best_speeds if run else best_means)(channel, payload.step_s, sizes[sport])
            bests[stream.activity_result_id] = more | bests[stream.activity_result_id]
    if run:
        bests = {key: {m: v for m, v in held.items() if v > 0 and check_pace("run", m, m / v) == SanityVerdict.OK}
                 for key, held in bests.items()}
    return [Outing(athlete_day(row.started_at), bests[row.id], raw in spent, raw in pushed,
                   raw in said and said[raw].fresh is True, row.provider_activity_id)
            for row in rows for raw in [row.raw_activity_id]]


class AllOutEffort(NamedTuple):
    """What the athlete held in an effort they called all out, over the size it was all out for."""

    day: dt.date
    size: float
    #: Watts, or m/s.
    value: float


def all_out_efforts(session: Session, sport: SportType) -> list[AllOutEffort]:
    """Every all-out effort, oldest first, at the size it was all out for: where it stands highest over the usual shape,
    drawn on past the shape's longest. Left out are one that stands highest at the longest size read, which may have
    gone on, and one over well before the shape's shortest (:data:`_SOONER`; three quarters of it still reads as it)."""
    shape = SHAPES[sport]
    shortest, longest = shape.sizes[0], EFFORT_SIZES[sport][-1]
    sooner, times = _SOONER[sport]
    found = []
    for outing in read_outings(session, sport, all_out_only=True):
        bests = outing.bests
        size = shape.gone_for({s: math.log(best) for s, best in bests.items() if best > 0 and s >= shortest})
        over = size == shortest and bests.get(sooner, 0) > times * bests[shortest]
        if size and size < longest and not over:
            found.append(AllOutEffort(outing.day, size, bests[size]))
    return found


def outings(session: Session, sport: SportType) -> list[Outing]:
    """:func:`read_outings`, memoised per request."""
    return memoized(("ability_outings", tenant_key(), sport), lambda: read_outings(session, sport))


def ability_curve(session: Session, sport: SportType = SportType.BIKE) -> AbilityCurve:
    """The athlete's curve, on their whole record; memoised per request."""
    return memoized(("ability_curve", tenant_key(), sport),
                    lambda: AbilityCurve(outings(session, sport), SHAPES[sport]))


def settled_ftp(curve: AbilityCurve, day: dt.date) -> float | None:
    """The FTP a ride of a past ``day`` is costed on (D311): the settled 20 minutes at the 20-minute test's own factor,
    so a load on it and one on a tested FTP are on one scale. None until an all-out effort has followed the day."""
    watts = curve.settled(day)
    return None if watts is None else watts * PROTOCOL_EXTRACTION_RULES["ftp_20min"].value_multiplier


def curve_day(today: dt.date) -> dt.date:
    """The day today's curve is asked for: tomorrow, so a ride of this morning is in it."""
    return today + dt.timedelta(days=1)
