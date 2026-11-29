"""Load on one fixed yardstick: every session re-scored from what was measured, against
TODAY's anchors, so that years can be compared with each other.

The stored ``load_score`` is the product's load: each session scored on the basis and the
reference in force when it synced — a flat per-hour estimate for years of rides, HR against
an LTHR that moved between ~154 and ~184 bpm, power and pace only since April 2026. Summed
into a CTL it puts 2024 and today on different scales. This module re-scores the same
sessions on one scale, with the same TSS convention (one hour at threshold = 100):

- a ride with power: hours x (NP / FTP)^2 x 100 — the TSS definition, NP from the stream;
- a run: the sum over its per-second speed histogram of seconds x (speed / threshold
  speed)^2 (standing left out), or its average speed when no histogram exists;
- a swim: its stored load stands. Full time times one constant (``traen/swim_load.py``)
  is already one scale for every year, so a flat swim counts as on the yardstick;
- anything else (strength, other, a ride without power, a sport with no anchor) keeps
  its stored load, and the tables say how much of a period that is.

It is a yardstick, not a history of how hard training felt: a year in which the athlete's
FTP was higher than today's reads harder on it than it was relative to that year's FTP.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import BaseModel, ConfigDict

from traen.analytics.load import DailyLoadPoint, compute_load_curve
from traen.analytics.overview.collect import OverviewData
from traen.enums import LoadBasis, SportType
from traen.transformers.histogram import bin_value
from traen.tss import tss


class FixedYardstick(BaseModel):
    """The anchors now, as the load model scores the next session against them (``transform_anchors``)."""

    ftp_w: float | None = None
    threshold_speed: float | None = None  # m/s


class _ScoredSession(BaseModel):
    """What ``compute_load_curve`` reads off a session: its sport, start and load."""

    model_config = ConfigDict(frozen=True)

    sport_type: SportType
    started_at: dt.datetime
    load_score: float


class FixedLoad(BaseModel):
    """Every session's fixed-yardstick load, which ones are on the yardstick (re-scored, or a
    flat swim), and the curve."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    yardstick: FixedYardstick
    load_of: dict[Any, float]
    on_yardstick: set[Any]
    curve: dict[dt.date, DailyLoadPoint]


def yardstick(data: OverviewData) -> FixedYardstick:
    anchors = data.load_anchors

    def value(field: str) -> float | None:
        anchor = anchors.get(field)
        return anchor.value if anchor is not None and anchor.value > 0 else None

    return FixedYardstick(ftp_w=value("ftp"), threshold_speed=value("threshold_speed"))


def moving_seconds(activity: Any) -> float | None:
    """An activity's moving seconds, else its recorded minutes as seconds, else None."""
    if activity.moving_duration_s:
        return float(activity.moving_duration_s)
    if activity.duration_minutes:
        return float(activity.duration_minutes) * 60.0
    return None


def _run_load(activity: Any, threshold_speed: float) -> float | None:
    hist = activity.intensity_histogram if isinstance(activity.intensity_histogram, dict) else None
    if hist and hist.get("metric") == "speed" and isinstance(hist.get("bins"), dict):
        width = float(hist.get("bin_width") or 0.1)
        weighted = 0.0
        for key, seconds in hist["bins"].items():
            if key.startswith("<"):
                continue  # standing or walking
            speed = bin_value(key, width)
            if speed is not None:
                weighted += seconds * (speed / threshold_speed) ** 2
        if weighted > 0:
            return tss(weighted / 3600.0, 1.0)  # each bin's seconds already carry their IF²
    seconds = moving_seconds(activity)
    if activity.distance_km and seconds:
        speed = activity.distance_km * 1000.0 / seconds
        return tss(seconds / 3600.0, speed / threshold_speed)
    return None


def rescore(activity: Any, yard: FixedYardstick) -> float | None:
    """The session's load on the fixed yardstick, or None when it cannot be re-scored."""
    sport = activity.sport_type.value
    if sport == "bike" and yard.ftp_w:
        power = activity.weighted_power or activity.avg_power
        if power and activity.duration_minutes:
            hours = activity.duration_minutes / 60.0
            return tss(hours, power / yard.ftp_w)
        return None
    if sport == "run" and yard.threshold_speed:
        return _run_load(activity, yard.threshold_speed)
    return None


def fixed_load(data: OverviewData, first_day: dt.date | None) -> FixedLoad:
    yard = yardstick(data)
    load_of: dict[Any, float] = {}
    on_yardstick: set[Any] = set()
    sessions: list[_ScoredSession] = []
    for a in data.activities:
        value = rescore(a, yard)
        if value is None:
            value = float(a.load_score or 0.0)
            if a.sport_type == SportType.SWIM and a.load_basis == LoadBasis.DURATION:
                on_yardstick.add(a.id)
        else:
            on_yardstick.add(a.id)
        load_of[a.id] = value
        sessions.append(_ScoredSession(sport_type=a.sport_type, started_at=a.started_at, load_score=value))
    curve: dict[dt.date, DailyLoadPoint] = {}
    if first_day is not None and (data.today - first_day).days >= 0:
        for point in compute_load_curve(sessions, data.today, lookback_days=(data.today - first_day).days + 1):
            curve[point.date] = point
    return FixedLoad(yardstick=yard, load_of=load_of, on_yardstick=on_yardstick, curve=curve)
