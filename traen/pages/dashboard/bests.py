"""The personal bests card (``tbl.bests``): five all-time records per sport, four from the duration
curve and the farthest session. The card's number is the newest of them, and its sentence counts how
many were set in the last 12 months.

Personal bests are all-time records. The curve's plausibility filter stands (GPS spikes, flagged
sensor anomalies, faster than world-record pace), so a record on this card is believable. Every date
is the session's day on the ATHLETE'S calendar (``athlete_day``): its UTC date filed a session after
local midnight under the day before (BH-61).
"""
from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.duration_curve import get_duration_curve
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.db.models import ActivityResult, RawActivity
from traen.pages.dashboard._card import chip_view
from traen.pages.dashboard._text import anchor_words, day_label
from traen.schemas.dashboard import BestRow, BestsPlot, CardOption, ViewPayload
from traen.timezone import athlete_day, athlete_zone

#: How far back a record counts as set lately.
_RECENT_DAYS = 365
#: The duration curve's anchors the short list keeps, in its order. The farthest session follows them.
_BIKE_ANCHORS = ("1min", "5min", "20min", "60min")
_RUN_ANCHORS = ("1km", "1mile", "5km", "10km")


class _Record(BaseModel):
    """One row of the list, and how it reads when it is the card's number."""

    model_config = ConfigDict(extra="forbid")
    row: BestRow
    number: str
    unit: str | None = None
    detail: str | None = None  # beside the metric in the caption: a run's pace


def _fmt_duration(minutes: float | None) -> str:
    if not minutes:
        return "—"
    hours, rest = divmod(round(minutes * 60), 3600)
    return f"{hours}:{rest // 60:02d} h" if hours else f"{rest // 60} min"


def _farthest(acts: list[ActivityResult], sport: str) -> ActivityResult | None:
    """By distance, with duration shown alongside it. Selecting on duration alone made a slow indoor
    or paused activity look like a distance record even when a farther session existed; the longest by
    time is the long-session card's."""
    best: ActivityResult | None = None
    for a in acts:
        if a.sport_type.value != sport or not a.distance_km or a.distance_km <= 0:
            continue
        if athlete_flagged(a.anomalies):  # a record, never a flagged glitch's (its distance stays in volume)
            continue
        if best is None or a.distance_km > (best.distance_km or 0):
            best = a
    return best


def _caption(record: _Record) -> str:
    """"20 min power, Mon 3 Aug 2026", "1 mile at 4:05 /km, Fri 9 May 2025": a record may be years old."""
    what = f"{record.row.metric} {record.detail}" if record.detail else record.row.metric
    return f"{what}, {day_label(record.row.date)} {record.row.date.year}"


def build_bests(session: Session, acts: list[ActivityResult], *, as_of: dt.date) -> ViewPayload:
    bike_curve = get_duration_curve(session, sport="bike", lookback_weeks=None)
    run_curve = get_duration_curve(session, sport="run", lookback_weeks=None)
    farthest_of = {sport: _farthest(acts, sport) for sport in ("bike", "run")}
    ids = {r["source_activity_id"] for curve in (bike_curve, run_curve) if curve for r in curve.rows}
    ids |= {str(a.id) for a in farthest_of.values() if a is not None}
    activity_keys = {
        str(activity_id): provider_key
        for activity_id, provider_key in session.execute(
            select(ActivityResult.id, RawActivity.provider_activity_id)
            .join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
            .where(ActivityResult.id.in_(ids))
        ).all()
    } if ids else {}
    zone = athlete_zone()

    bike: list[_Record] = []
    for r in bike_curve.rows if bike_curve else []:
        if r["anchor"] not in _BIKE_ANCHORS:
            continue
        bike.append(_Record(
            row=BestRow(
                metric=f"{anchor_words(r['anchor'])} power", value=f"{r['best_power_w']} W",
                date=dt.date.fromisoformat(r["source_date"]), activity_key=activity_keys.get(r["source_activity_id"]),
            ),
            number=str(r["best_power_w"]), unit="W",
        ))

    # Run anchors are distances, so show the time achieved over that distance. Pace remains useful
    # context, but it is not itself the named record.
    run: list[_Record] = []
    for r in run_curve.rows if run_curve else []:
        if r["anchor"] not in _RUN_ANCHORS:
            continue
        pace = f"{r['best_pace_per_km']} /km"
        one_km = r["anchor"] == "1km"  # its time is its pace: said once
        run.append(_Record(
            row=BestRow(
                metric=anchor_words(r["anchor"]), value=pace if one_km else f"{r['best_time']} · {pace}",
                date=dt.date.fromisoformat(r["source_date"]), activity_key=activity_keys.get(r["source_activity_id"]),
            ),
            number=r["best_time"], unit="h" if r["best_time"].count(":") == 2 else "min",
            detail=None if one_km else f"at {pace}",
        ))

    for records, sport, name in ((bike, "bike", "Farthest ride"), (run, "run", "Farthest run")):
        farthest = farthest_of[sport]
        if farthest is not None:
            km = farthest.distance_km or 0.0
            records.append(_Record(
                row=BestRow(
                    metric=name, value=f"{km:.1f} km · {_fmt_duration(farthest.duration_minutes)}",
                    date=athlete_day(farthest.started_at, zone), activity_key=activity_keys.get(str(farthest.id)),
                ),
                number=f"{km:.1f}", unit="km",
            ))

    cutoff = as_of - dt.timedelta(days=_RECENT_DAYS)
    options: list[CardOption] = []
    for key, records in (("bike", bike), ("run", run)):
        if not records:
            continue  # a chip with no data at all is left out
        recent = sum(record.row.date > cutoff for record in records)
        newest = max(records, key=lambda record: record.row.date)
        options.append(CardOption(
            key=key, chips={"sport": key}, value=newest.number, unit=newest.unit, caption=_caption(newest),
            takeaway=f"{recent or 'None'} set in the last 12 months.",
            plot=BestsPlot(rows=[record.row for record in records]),
        ))
    return chip_view(options, [("sport", "Sport", [("bike", "Bike"), ("run", "Run")])],
                     empty="No personal best data yet.")
