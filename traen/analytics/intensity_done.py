"""Intensity done: the time in zone of the days past, per sport, by domain, on each activity's one basis.

What the dose's ``time_in_zone_28d`` prints (``traen.coach.dose``, WORKLOG D224, E-S206), and the one place its rules
are said:

- **Time in zone, one basis per activity.** An activity's stored minutes per zone, as the sync bucketed its samples
  (``garmin._stream_distributions``), on the one basis that counts for it (:func:`primary_basis`, the rule
  ``query_training_data``'s ``zones.is_primary`` marks): its load's basis where it has those zones, else power on a
  ride with power zones, else heart rate. Its other basis is never added: a ride's heart rate and power are two
  readings of the same minutes. **What each basis reads** (the one statement; the brief's rule and
  ``week_review``'s legend say it short and point here): heart rate lags short hard work and reads it lower
  (tau about 58 s, E-S63; E-S242), and drifts up on long or hot work (E-S65), while the heart rate at the first
  threshold also rises after about 2 h; after about 2 h of riding, power at the first threshold falls (217 to
  196 W in one study, E-S241), so late power minutes read low. Power counts 1-s samples, coasting in Z1. It is
  time in zone, not the session's goal (they differ about threefold in zones 2 and 3 together, E-S188).
- **Domains from the one table** (``traen.intensity_domains.zone_class``), on the served zone system of the
  activity's own sport and metric, by zone name, so a declared zone set with moved bounds keeps its domains.
  Nothing here lists a zone. A zone name the table does not hold is counted unzoned, never as a domain.
- **A summary's heart rate apart.** An activity with only Garmin's summary (``garmin.SUMMARY_HR_TIER``) holds its
  whole duration in the zone of its average heart rate (``garmin._summary_zone_distribution``, E-S153): those
  minutes are counted apart, never in low, mid or high.
- **Unzoned**: the duration of an activity with no zone minutes on any basis (a swim, a strap left at home, a
  self-report), minutes on a zone the table does not hold, and a run's minutes its chest strap did not measure well
  (``schemas.strap_hr.StrapHr``) where HR is its basis.
- **Every anchor that zoned counted minutes is named.** Each activity was zoned on its own day's anchors (E-S185):
  the transform's set at that day's scoring horizon (``zones_view.transform_anchors``), the FTP for power and the
  sport's LTHR for heart rate, each with its value, its own date, its staleness band (``fresh``, ``aging``,
  ``stale``, ``very_stale``: an LTHR past its 182 fresh days still zones as the targeting pass's own) and, when the
  set did not admit it as fresh, how it did (``stale_admitted``, ``provisional_estimate``:
  ``zones_view.TransformStatus``, as the session toolkit publishes it beside an anchor, E-S192), both on the last
  day it zoned. An anchor whose value changed inside the window is named twice. Minutes whose day's set no longer
  holds their anchor (zones stored before the selected anchor changed, or before the next retransform after a
  declaration) are counted and said, never named on another anchor.

Only run, ride and swim are read (``ENDURANCE_SPORTS``): a strength session has no zone surface.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Mapping

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from traen.analytics.activity_history import activities_on_days
from traen.analytics.audit.constants import ENDURANCE_SPORTS
from traen.analytics.threshold_state.candidates import prime_threshold_reads
from traen.analytics.threshold_state.horizon import scoring_horizon
from traen.analytics.threshold_state.vocabulary import field_name
from traen.analytics.zones_view import RESOLVER_TO_ANCHOR, THRESHOLD_TO_ZONE, transform_anchors
from traen.db.models import ActivityResult
from traen.enums import LoadBasis, SportType
from traen.intensity_domains import IntensityDomain, zone_class
from traen.schemas.strap_hr import strap_hr_of
from traen.timezone import athlete_day, athlete_zone
from traen.transformers.garmin import SUMMARY_HR_TIER

_CFG = ConfigDict(extra="forbid")

#: The bases an activity stores zone minutes on, and the served zone system's metric each reads.
BASIS_METRIC: dict[str, str] = {"hr": "heart_rate", "power": "power"}


def zone_minutes(a: ActivityResult) -> dict[str, dict[str, float]]:
    """An activity's stored minutes per zone by basis (``hr``, ``power``), the zones with time only; a basis
    with none is left out."""
    bases = {
        basis: {str(zone): float(time) for zone, time in stored.items() if isinstance(time, (int, float)) and time > 0}
        for basis, stored in (("hr", a.zone_distribution), ("power", a.power_zone_distribution))
        if isinstance(stored, dict)
    }
    return {basis: zones for basis, zones in bases.items() if zones}


def primary_basis(a: ActivityResult, *, has_hr: bool, has_power: bool) -> str:
    """The one zone basis that counts for an activity: its load's where it has those zones, else power on a
    ride that has power zones, else hr."""
    if a.load_basis is LoadBasis.POWER and has_power:
        return "power"
    if a.load_basis is LoadBasis.HR and has_hr:
        return "hr"
    if a.sport_type is SportType.BIKE and has_power:
        return "power"
    return "hr" if has_hr else "power"


class ZoningAnchor(BaseModel):
    """One anchor that zoned counted minutes: its published name (``lthr_run``, ``ftp``), value and unit, its
    own date, its staleness band on the last day it zoned and how the transform's set admitted it
    (``zones_view.TransformStatus``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    value: float
    unit: str
    source_date: dt.date | None
    band: str | None
    status: str


class SportIntensity(BaseModel):
    """One sport's time in zone over the window."""

    model_config = _CFG
    sport: str
    #: Minutes by domain per basis (``power`` before ``hr``), the activities counted on that basis only.
    domains: dict[str, dict[IntensityDomain, float]] = Field(default_factory=dict)
    #: Minutes of summary-only activities, the whole duration in the zone of the average heart rate.
    average_hr_only: float = 0.0
    unzoned: float = 0.0
    #: The anchor fields (``ftp``, ``lthr_run`` …) that zoned counted minutes, with each day's minutes.
    zoned_on: dict[str, dict[dt.date, float]] = Field(default_factory=dict)
    anchors: list[ZoningAnchor] = Field(default_factory=list)
    #: Counted minutes whose day's anchor set no longer holds the field that zoned them (:func:`name_anchors`).
    anchor_gone: float = 0.0


def _anchor_field(sport: str, basis: str) -> str | None:
    """The transform's anchor field for a sport's basis: the one map from a zone surface to its threshold
    (``zones_view.THRESHOLD_TO_ZONE``), ``ftp`` for a ride's power, the sport's LTHR for heart rate."""
    metric = BASIS_METRIC[basis]
    return next((field for field, (zsport, zmetric, _) in THRESHOLD_TO_ZONE.items()
                 if zsport.value == sport and zmetric.value == metric), None)


def tally(activities: Iterable[ActivityResult], *, day_of: Callable[[ActivityResult], dt.date]) -> list[SportIntensity]:
    """The time in zone of ``activities`` per sport (the module docstring), sports in ``ENDURANCE_SPORTS``
    order, a sport with no activity left out. Pure: ``day_of`` is the athlete's day of an activity."""
    by_sport: dict[str, SportIntensity] = {}
    for a in activities:
        sport = a.sport_type.value
        if sport not in ENDURANCE_SPORTS:
            continue
        row = by_sport.setdefault(sport, SportIntensity(sport=sport))
        bases = zone_minutes(a)
        if not bases:
            row.unzoned += float(a.duration_minutes or 0)
            continue
        basis = primary_basis(a, has_hr="hr" in bases, has_power="power" in bases)
        zones = bases[basis]
        if basis == "hr" and (strap := strap_hr_of(a.strap_hr)) is not None:
            row.unzoned += (strap.timer_s - strap.measured_s) / 60
        field = _anchor_field(sport, basis)
        counted = 0.0
        if a.data_tier == SUMMARY_HR_TIER:
            counted = sum(zones.values())
            row.average_hr_only += counted
        else:
            domains = row.domains.setdefault(basis, {"low": 0.0, "mid": 0.0, "high": 0.0})
            for zone, minutes in zones.items():
                try:
                    domain = zone_class((sport, BASIS_METRIC[basis]), zone).domain
                except KeyError:  # a system or zone the one table does not hold: counted, never guessed
                    row.unzoned += minutes
                    continue
                domains[domain] += minutes
                counted += minutes
        if field is not None and counted:
            days = row.zoned_on.setdefault(field, {})
            day = day_of(a)
            days[day] = days.get(day, 0.0) + counted
    for row in by_sport.values():
        row.domains = {basis: row.domains[basis] for basis in ("power", "hr") if basis in row.domains}
    return [by_sport[sport] for sport in ENDURANCE_SPORTS if sport in by_sport]


def activity_intensity(a: ActivityResult) -> SportIntensity | None:
    """One activity's time in zone by the rule above (:func:`tally` over it alone), no anchor named: what
    ``week_review`` prints beside each run, ride and swim (D245). None for any other sport."""
    rows = tally([a], day_of=lambda _: dt.date.min)
    return rows[0] if rows else None


def name_anchors(rows: list[SportIntensity], sets: Mapping[dt.date, Mapping[str, object]]) -> None:
    """Name on each row every anchor that zoned its counted minutes, from ``sets``: the transform's anchor set
    at each day's scoring horizon (``zones_view.transform_anchors``), by day. Each distinct anchor once, newest
    first, with its band and admission on the last day it zoned. A day whose set no longer holds the field
    names nothing: its minutes go to ``anchor_gone``, since the anchor that zoned them is not one it can name."""
    for row in rows:
        found: dict[tuple, ZoningAnchor] = {}
        for field, days in row.zoned_on.items():
            for day in sorted(days):
                anchor = sets.get(day, {}).get(field)
                if anchor is None:
                    row.anchor_gone += days[day]
                    continue
                named = ZoningAnchor(name=field_name(field), value=anchor.value, unit=RESOLVER_TO_ANCHOR[field][2],
                                     source_date=anchor.source_date, band=anchor.staleness_band, status=anchor.status)
                found[(named.name, named.value, named.source_date)] = named
        row.anchors = sorted(found.values(), key=lambda a: (a.source_date or dt.date.min, a.name), reverse=True)


def intensity_done(session: Session, *, start: dt.date, end: dt.date) -> list[SportIntensity]:
    """The time in zone of the athlete's days ``start`` … ``end`` per sport, each anchor that zoned it named
    (the module docstring), read in the caller's athlete scope. The anchor sets are read once per day that
    zoned counted minutes, their sources primed in one batch."""
    zone = athlete_zone()
    rows = tally(activities_on_days(session, start, end), day_of=lambda a: athlete_day(a.started_at, zone))
    days = sorted({day for row in rows for zoned in row.zoned_on.values() for day in zoned})
    horizons = {day: scoring_horizon(day) for day in days}
    prime_threshold_reads(session, horizons.values())
    name_anchors(rows, {day: transform_anchors(session, as_of=horizon) for day, horizon in horizons.items()})
    return rows
