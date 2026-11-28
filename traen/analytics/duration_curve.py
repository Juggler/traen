"""duration_curve — best observed efforts at standard durations/distances.

Queries PeakEffort synchronously from a SQLAlchemy Session, scoped to one athlete
by row-level security. Swim is not yet supported (CSS workout extraction too noisy).
"""

from __future__ import annotations

from datetime import UTC, date, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import Text, and_, case, cast, false, func, literal, or_, select, true
from sqlalchemy.orm import Session

from traen.analytics.sanity import (
    RUN_WR_SECONDS,
    SanityVerdict,
    check_pace,
    min_seconds_for_distance,
)
from traen.analytics.threshold_state.candidates import BLOCKING_ANOMALIES
from traen.clock_text import clock_text
from traen.db.models import ATHLETE_FLAGGED, ActivityResult, PeakEffort
from traen.enums import SportType
from traen.memo import memoized, tenant_key
from traen.timezone import athlete_day, athlete_today, athlete_zone, utc_bounds_for_local_days

#: The fastest a distance runner's GPS track can credibly move, in m/s (36 km/h).
#: Usain Bolt's top speed was ~12.4 m/s, and elite 400 m runners peak near 10;
#: an endurance athlete's run recording faster than this carries a GPS spike.
#: Peaks are integrated from the per-second speed channel (the transformer's
#: running sum), so a spike inflates distance and fabricates a "best" — the owner's
#: 400 m in 0:46, 800 m in 1:42 and 3 km in 7:38 all came from runs whose max speed
#: read 13.8–17.6 m/s (2026-09-29). World-record pace alone let all three through.
RUN_MAX_CREDIBLE_SPEED_MS = 10.0

# ── Constants ──────────────────────────────────────────────────────────

_SPORT_TYPE: dict[str, SportType] = {
    "bike": SportType.BIKE,
    "run": SportType.RUN,
}

_BIKE_DURATIONS = [5, 30, 60, 180, 300, 720, 1200, 3600]

_BIKE_LABELS: dict[int, str] = {
    5: "5s",
    30: "30s",
    60: "1min",
    180: "3min",
    300: "5min",
    720: "12min",
    1200: "20min",
    3600: "60min",
}

_RUN_DISTANCES = [400.0, 800.0, 1000.0, 1609.0, 3000.0, 5000.0, 10000.0]

_RUN_LABELS: dict[float, str] = {
    400.0: "400m",
    800.0: "800m",
    1000.0: "1km",
    1609.0: "1mile",
    3000.0: "3km",
    5000.0: "5km",
    10000.0: "10km",
}


# ── Helpers ────────────────────────────────────────────────────────────


def _build_bike_curve(rows: list) -> list[dict]:
    """Group by duration_seconds; pick highest power per anchor."""
    best: dict[int, tuple] = {}
    for pe, activity_dur in rows:
        dur = pe.duration_seconds
        if dur not in _BIKE_LABELS:
            continue
        if dur not in best or pe.value > best[dur][0]:
            best[dur] = (pe.value, pe, activity_dur)

    curve = []
    for dur in _BIKE_DURATIONS:
        if dur not in best:
            continue
        val, pe, activity_dur = best[dur]
        curve.append(
            {
                "anchor": _BIKE_LABELS[dur],
                "best_power_w": round(val),
                # `recorded_at` is a UTC instant; the date published beside it is
                # the day on the ATHLETE'S calendar, so a 23:00-local peak is not
                # named a day later than the session it came from (#282).
                "source_date": athlete_day(pe.recorded_at).isoformat(),
                "activity_duration_min": round(activity_dur) if activity_dur else None,
                "source_activity_id": str(pe.activity_result_id),
            }
        )
    return curve


def _build_run_curve(rows: list) -> tuple[list[dict], list[str]]:
    """Group by distance_meters; pick fastest time per anchor.

    Returns (curve_rows, sanity_messages).
    Drops impossibly fast efforts (faster than world-record pace).
    """
    best: dict[float, tuple] = {}
    sanity_msgs: list[str] = []
    for pe, activity_dur in rows:
        dist = pe.distance_meters
        if dist not in _RUN_LABELS:
            continue
        # Sanity check: drop impossibly fast paces
        if check_pace("run", dist, pe.value) == SanityVerdict.IMPOSSIBLE:
            d = athlete_day(pe.recorded_at).isoformat()
            sanity_msgs.append(f"{d} {_RUN_LABELS[dist]} effort dropped: faster than world-record pace")
            continue
        if dist not in best or pe.value < best[dist][0]:
            best[dist] = (pe.value, pe, activity_dur)

    curve = []
    for dist in _RUN_DISTANCES:
        if dist not in best:
            continue
        val, pe, activity_dur = best[dist]
        pace_secs_per_km = val / (dist / 1000)
        curve.append(
            {
                "anchor": _RUN_LABELS[dist],
                "best_time": clock_text(val, hours=True),
                "best_pace_per_km": clock_text(pace_secs_per_km),
                "source_date": athlete_day(pe.recorded_at).isoformat(),
                "activity_duration_min": round(activity_dur) if activity_dur else None,
                "source_activity_id": str(pe.activity_result_id),
            }
        )
    return curve, sanity_msgs


# ── Public API ─────────────────────────────────────────────────────────


class DurationCurveResult(BaseModel):
    """Container returned by get_duration_curve."""

    sport: str
    rows: list[dict] = Field(default_factory=list)
    coverage: str
    missing: list[str] = Field(default_factory=list)
    sanity_messages: list[str] = Field(default_factory=list)
    #: How many recordings flagged as a glitch the curve left out (``athlete_flagged``), counted apart from
    #: the transform's artefacts; one of ``sanity_messages`` says so whenever it is above 0.
    flagged: int = 0
    #: Those recordings' ``ActivityResult`` ids, oldest first, so a reader can name each by its key; filled
    #: only when ``flagged`` is above 0, and never printed by :meth:`agent_view`.
    flagged_ids: list[str] = Field(default_factory=list)
    #: How many activities with a sensor artefact (a blocking anomaly, a run's speed spike) the curve left
    #: out, and how many runs had an effort dropped as faster than world-record pace: the counts behind
    #: the ``sanity_messages`` that say so. Never printed by :meth:`agent_view`.
    artefacts: int = 0
    too_fast: int = 0

    def agent_view(self) -> dict:
        """The token-efficient MCP / ``--json`` envelope over this result.

        Rows ship as one TSV block (header + one line per anchor) per the
        agent-output convention; scalars stay plain JSON fields.
        """
        from traen.output import tsv_table

        payload: dict = {"sport": self.sport, "coverage": self.coverage}
        if self.rows:
            payload["rows"] = tsv_table(self.rows)
        else:
            payload["rows"] = ""
            payload["note"] = f"no {self.sport} peak efforts at the standard anchors in the window"
        if self.missing:
            payload["missing"] = self.missing
        if self.sanity_messages:
            payload["sanity_messages"] = self.sanity_messages
        return payload


def get_duration_curve(
    session: Session,
    *,
    sport: str,
    lookback_weeks: int | None = 12,
    start: date | None = None,
    end: date | None = None,
) -> DurationCurveResult | None:
    """Return best efforts at standard durations/distances for `sport`.

    Returns None when swim is requested (unsupported) or no data exists.
    `sport` accepts 'bike' or 'run'. The window is ``lookback_weeks`` back from
    today, or ``start``..``end`` on the athlete's calendar when given (either end
    open), so two periods — this block and the last — can be compared.

    Efforts from an activity carrying a sensor artefact are left out and counted
    in ``sanity_messages``: one flagged with a blocking anomaly (the same set the
    threshold pipeline refuses), and a run whose speed channel spiked past
    ``RUN_MAX_CREDIBLE_SPEED_MS``. An activity the athlete flagged as a glitch
    (``ATHLETE_FLAGGED``) is counted in words of its own: nothing measured it.

    Memoised per request: the dashboard asks for the same window from two views.
    """
    if sport == "swim":
        return None
    return memoized(
        ("duration_curve", tenant_key(), sport, lookback_weeks, start, end),
        lambda: _duration_curve(session, sport=sport, lookback_weeks=lookback_weeks, start=start, end=end),
    )


def _efforts(sport: str):
    """A sport's peak efforts as six scalar values each, with their activity's artefact flags.

    An artefact makes every peak of its activity untrustworthy: a power spike or a GPS jump lands
    inside the short windows and inflates the long ones. The curve needs six scalar values, not an
    ORM instance for every peak: a mature history contains thousands of efforts per sport.
    """
    anomalies = func.coalesce(cast(ActivityResult.anomalies, Text), literal(""))
    artefact = or_(*[anomalies.like(f'%"{a}"%') for a in sorted(BLOCKING_ANOMALIES)])
    athlete_flagged = anomalies.like(f'%"{ATHLETE_FLAGGED}"%')
    if sport == "run":
        # A run with no recorded max speed is not an artefact: NULL must not
        # propagate, or every such run would silently vanish from the curve.
        artefact = or_(
            artefact, func.coalesce(ActivityResult.max_speed_ms, 0.0) > RUN_MAX_CREDIBLE_SPEED_MS,
        )
    return (
        select(
            PeakEffort.duration_seconds, PeakEffort.distance_meters,
            PeakEffort.value, PeakEffort.recorded_at, PeakEffort.activity_result_id,
            ActivityResult.duration_minutes, artefact.label("artefact"), athlete_flagged.label("athlete_flagged"),
        )
        .join(ActivityResult, PeakEffort.activity_result_id == ActivityResult.id)
        .where(
            PeakEffort.sport_type == _SPORT_TYPE[sport],
            PeakEffort.effort_type == ("power" if sport == "bike" else "pace"),
        )
    )


def get_duration_curves(
    session: Session, *, sport: str, starts: tuple[date, ...], end: date,
) -> dict[date, list[dict]]:
    """The curve's rows (``DurationCurveResult.rows``'s shape) for each window from a day in
    ``starts`` through ``end`` (the snapshot's day, never the clock's), on the athlete's calendar, in
    ONE read: every effort of the deepest window once, then each window's bests among its own efforts,
    under ``get_duration_curve``'s rules
    (its artefacts left out, a run faster than world-record pace dropped). The Stats best efforts
    card reads its ranges here, so a range costs no statement of its own. Memoised per request.
    """
    if sport == "swim" or not starts:
        return {}
    return memoized(
        ("duration_curves", tenant_key(), sport, tuple(sorted(starts)), end),
        lambda: _duration_curves(session, sport=sport, starts=tuple(sorted(starts)), end=end),
    )


def _duration_curves(session: Session, *, sport: str, starts: tuple[date, ...], end: date) -> dict[date, list[dict]]:
    zone = athlete_zone()
    to_dt = utc_bounds_for_local_days(end, end, zone)[1]
    stmt = _efforts(sport).where(
        PeakEffort.recorded_at >= utc_bounds_for_local_days(starts[0], end, zone)[0],
        PeakEffort.recorded_at < to_dt,
    ).order_by(PeakEffort.recorded_at, PeakEffort.id)
    # The column holds naive UTC, as the bounds above are compared in SQL.
    efforts = [
        (row, row.recorded_at if row.recorded_at.tzinfo else row.recorded_at.replace(tzinfo=UTC))
        for row in session.execute(stmt) if not row.artefact
    ]
    curves: dict[date, list[dict]] = {}
    for start in starts:
        bound = utc_bounds_for_local_days(start, end, zone)[0]
        rows = [(row, row.duration_minutes) for row, at in efforts if at >= bound]
        curves[start] = _build_bike_curve(rows) if sport == "bike" else _build_run_curve(rows)[0]
    return curves


def _duration_curve(
    session: Session,
    *,
    sport: str,
    lookback_weeks: int | None,
    start: date | None,
    end: date | None,
) -> DurationCurveResult:
    # A naive HOST-local `now()` compared against a naive-UTC column: under the
    # pinned Copenhagen process zone the lookback opened two hours late, and for
    # any other athlete's calendar somewhere else again. The window is a span of
    # the athlete's own days, so its bound is the instant the first one opens
    # (#282) — and being day-granular, the same read twice in one day agrees
    # with itself.
    zone = athlete_zone()
    today = athlete_today(zone)
    if start is not None:
        from_day = start
    else:
        from_day = today - timedelta(weeks=lookback_weeks) if lookback_weeks is not None else None
    from_dt = utc_bounds_for_local_days(from_day, today, zone)[0] if from_day is not None else None
    to_dt = utc_bounds_for_local_days(end, end, zone)[1] if end is not None else None
    stmt = _efforts(sport)
    if from_dt is not None:
        stmt = stmt.where(PeakEffort.recorded_at >= from_dt)
    if to_dt is not None:
        stmt = stmt.where(PeakEffort.recorded_at < to_dt)
    # Find winners next to the data instead of transferring every historical
    # effort to Python. Keep all ties, numbered in the Stats read's order
    # (`_duration_curves`: recorded_at, id), so the curve builders choose the same
    # first equal effort it does. Counts cover ALL source activities, including
    # unsupported anchors and rejects.
    numbered = func.row_number().over(order_by=(PeakEffort.recorded_at, PeakEffort.id))
    source = stmt.add_columns(numbered.label("input_order")).cte("curve_source")
    if sport == "bike":
        anchor = source.c.duration_seconds
        allowed = _BIKE_DURATIONS
        impossible = false()
        best = func.max(case((~source.c.artefact, source.c.value))).over(partition_by=anchor)
    else:
        anchor = source.c.distance_meters
        allowed = _RUN_DISTANCES
        # Same threshold function as check_pace, with the same <= 0 exception;
        # rejected rows must still reach _build_run_curve for its messages.
        floor = case(
            {d: min_seconds_for_distance(RUN_WR_SECONDS, d) for d in _RUN_DISTANCES},
            value=anchor,
        )
        impossible = and_(~source.c.artefact, source.c.value > 0, source.c.value < floor)
        best = func.min(case((and_(~impossible, ~source.c.artefact), source.c.value))).over(partition_by=anchor)
    ranked = select(source, best.label("best_value"), impossible.label("impossible")).cte("curve_ranked")
    winners = select(ranked).where(
        ranked.c.duration_seconds.in_(allowed) if sport == "bike" else ranked.c.distance_meters.in_(allowed),
        or_(and_(ranked.c.value == ranked.c.best_value, ~ranked.c.artefact), ranked.c.impossible),
    ).subquery()
    counts = select(
        func.count(func.distinct(source.c.activity_result_id)).label("activity_count"),
        func.count(func.distinct(case(
            (and_(source.c.artefact, ~source.c.athlete_flagged), source.c.activity_result_id)
        ))).label("artefacts"),
        func.count(func.distinct(case((source.c.athlete_flagged, source.c.activity_result_id)))).label("flagged"),
    ).subquery()
    selected = list(session.execute(
        select(winners, counts.c.activity_count, counts.c.artefacts, counts.c.flagged)
        .select_from(counts.outerjoin(winners, true()))
        .order_by(winners.c.input_order)
    ))
    activity_count = selected[0].activity_count
    artefacts = selected[0].artefacts or 0
    flagged = selected[0].flagged or 0
    # Which recordings the flag left out, read only when one did: a reader names each by its key.
    flagged_ids = [
        str(activity_id) for activity_id, _ in session.execute(
            select(source.c.activity_result_id, func.min(source.c.recorded_at))
            .where(source.c.athlete_flagged)
            .group_by(source.c.activity_result_id)
            .order_by(func.min(source.c.recorded_at), source.c.activity_result_id)
        )
    ] if flagged else []
    rows = [(row, row.duration_minutes) for row in selected if row.activity_result_id is not None]

    if not activity_count:
        return DurationCurveResult(sport=sport, rows=[], coverage="no data", missing=[])

    sanity_msgs: list[str] = []
    if sport == "bike":
        curve = _build_bike_curve(rows)
        anchors = [_BIKE_LABELS[d] for d in _BIKE_DURATIONS]
    else:
        curve, sanity_msgs = _build_run_curve(rows)
        anchors = [_RUN_LABELS[d] for d in _RUN_DISTANCES]
    # The runs (not the efforts) with an effort dropped as faster than world-record pace.
    too_fast = len({row.activity_result_id for row in selected if row.activity_result_id is not None
                    and row.impossible})
    if artefacts:
        what = "a GPS speed spike or a flagged sensor artefact" if sport == "run" else "a flagged sensor artefact"
        sanity_msgs.append(
            f"{artefacts} {sport} activit{'y' if artefacts == 1 else 'ies'} with {what} left out of the curve"
        )
    if flagged:
        from traen.analytics.flagged_recording import flagged_count_sentence

        sanity_msgs.append(flagged_count_sentence(flagged, f"left out of the {sport} curve"))

    if not curve:
        return DurationCurveResult(
            sport=sport,
            rows=[],
            coverage="no data",
            missing=anchors,
            sanity_messages=sanity_msgs,
            flagged=flagged,
            flagged_ids=flagged_ids,
            artefacts=artefacts,
            too_fast=too_fast,
        )

    source_sessions = len({r["source_activity_id"] for r in curve})
    if start is not None or end is not None:
        window = (
            f"from {from_day.isoformat() if from_day else 'the first record'} "
            f"to {(end or today).isoformat()}"
        )
    elif from_day is not None:
        window = f"over {lookback_weeks} weeks ({from_day.isoformat()} to {today.isoformat()})"
    else:
        window = "across all recorded history"
    coverage = (
        f"{activity_count} {sport} activities with peak efforts {window}; "
        f"best efforts drawn from {source_sessions} distinct sessions"
    )

    present = {r["anchor"] for r in curve}
    return DurationCurveResult(
        sport=sport,
        rows=curve,
        coverage=coverage,
        missing=[anchor for anchor in anchors if anchor not in present],
        sanity_messages=sanity_msgs,
        flagged=flagged,
        flagged_ids=flagged_ids,
        artefacts=artefacts,
        too_fast=too_fast,
    )
