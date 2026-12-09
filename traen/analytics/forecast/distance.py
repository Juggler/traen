"""Estimate a planned run's or ride's distance from the athlete's own recent laps.

The plan is written in minutes; nothing asks the planner for kilometres (the owner,
2026-11-28). The app reads the distance off the athlete's history instead, per planned
bout: the screens show it as an estimate beside the planned time, and the plan audit's running
spike and the session write's dose print it beside the minutes (WORKLOG D229). Nothing here is
written to the plan or enters load, duration or adherence.

**The speed book** (:func:`load_speed_book`) is the athlete's recorded laps of the sport
over the last ``WINDOW_DAYS`` of the athlete's days, the day read included
(``FALLBACK_WINDOW_DAYS`` when the short window holds less than ``MIN_BOOK_SECONDS`` of that
sport), each day bounded at the athlete's own midnights: each lap's timer seconds, its speed (distance
over those seconds) and its fraction of the sport's anchor on today's anchors (a run's
speed over threshold speed, a ride's average power over FTP; None without the anchor or
without power) and the intensity label that fraction falls in. Manual rows (no laps),
recordings with a blocking anomaly (an athlete-flagged glitch among them) and speeds outside
``_PLAUSIBLE_SPEED`` are left out: a run lap below the walk-run transition is a walk, which
a planned walk step covers at its own speed (E-S178). A lap's average power counts its
coasting at 0 W, so an outdoor ride's laps read below the power held while pedalling and a
target matched to them reads somewhat long; no field says which rides were indoors.

**A session that states its distance** (a run's ``general_info.estimated_distance_km``, authored)
reads it, before any bout: it is the plan's own distance, as a bout in metres is.

**A bout's speed** (:func:`bout_speed`), first rung that holds:

1. a bout authored in metres keeps its own distance;
2. a run bout targeted on pace runs at its prescribed speed (its fraction of threshold
   speed), the speed the estimator already times a distance bout with;
3. a ride bout targeted on FTP reads the duration-weighted median speed of the laps whose
   power fraction lies within ``_NEAR`` of its own (then twice that): power to speed is
   the athlete's own bike, position and routes, which no formula knows. With no laps that
   near, every lap with power is scaled to the bout's power by the flat-road cube root
   (speed about P^(1/3), Martin 1998) before the median is read (E-S179);
4. any other bout (RPE, HR, a zone of another system, untargeted) reads the median speed
   of the laps whose own fraction falls in the same intensity label (endurance, tempo,
   threshold, ...) of the one domain table (:mod:`traen.intensity_domains`): its fraction
   is a population reading, so only its label is compared with the laps;
5. else the median speed of all the sport's laps.

A rung needs ``MIN_RUNG_SECONDS`` of laps; the windows and floors are heuristics (E-S179). The
book's medians of rungs 4 and 5 are read once per book (:meth:`SpeedBook.median`).
A standing or stopped rest covers no distance and a walk covers ``WALK_SPEED_MPS``. A bout
with no time (an open step) leaves the session without an estimate rather than a partial sum.

**Two readers.** :func:`estimate_distance` is the estimate itself: unrounded metres, the rungs
that read it (:data:`Rung`) and the book's window, or why there is none (:data:`Missing`); a
session that states its distance, or whose every moving bout is written in metres, reads its own.
The plan audit's running spike compares it, unrounded, with the 30-day longest recorded distance
(E-S07, E-S210), its book read only once a run is to be estimated (:func:`speed_book_reader`).
:func:`estimate_distance_km` is the screens' label: a ride's estimate rounded to the kilometre,
since equal power on other routes spreads about 12 % in distance, a run's to the tenth, and none
for a session whose distance is the plan's own (stated, or all in metres), which the screens show.
"""

from __future__ import annotations

import datetime as dt
import functools
from collections.abc import Callable, Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict, PrivateAttr
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.forecast.estimator import bout_duration_hours, bout_if
from traen.analytics.threshold_state.candidates import BLOCKING_ANOMALIES
from traen.db.models import ActivityResult, ActivitySplit
from traen.enums import SportType
from traen.intensity_domains import IntensityLabel, band_at, domain_bands
from traen.plan.schema import PlannedSession
from traen.schemas.interval_adherence import PlannedBout
from traen.timezone import naive_utc, utc_bounds_for_local_days
from traen.transformers.plan_flattener import flatten_plan

_CFG = ConfigDict(extra="forbid", frozen=True)

#: The sports whose planned distance is estimated.
ESTIMATED_SPORTS: tuple[str, ...] = ("run", "bike")
WINDOW_DAYS = 90
FALLBACK_WINDOW_DAYS = 365
#: The laps a sport's short window must hold before it is used alone (30 min).
MIN_BOOK_SECONDS = 1800.0
#: The laps one rung of the speed ladder must hold before it is read (10 min).
MIN_RUNG_SECONDS = 600.0
#: A lap shorter than this is a button press, not a pace.
MIN_LAP_SECONDS = 15
#: A ride bout's power neighbourhood, as a fraction of FTP (then twice it).
_NEAR = 0.05
#: Speeds a lap can hold (m/s): slower is a stop, faster a GPS or sensor glitch.
#: A run's floor sits just under the preferred walk-run transition (1.89-2.16 m/s, E-S178).
_PLAUSIBLE_SPEED = {"run": (1.8, 8.0), "bike": (2.0, 22.0)}
#: A walking step's speed: adults' comfortable walking pace (E-S178).
WALK_SPEED_MPS = 1.4
_STILL = frozenset({"rest", "mobility"})
_STILL_RECOVERY = frozenset({"standing", "full_stop"})
_PACE_ANCHORS = frozenset({"threshold_pace", "threshold_speed"})
#: The anchor each sport's lap fraction is read against.
_LAP_ANCHOR = {"run": "threshold_speed", "bike": "ftp"}


class LapSample(BaseModel):
    """One recorded lap: its timer seconds, its speed (m/s), its fraction of the sport's
    anchor and the intensity label that fraction falls in (both None without the anchor)."""

    model_config = _CFG
    seconds: float
    speed: float
    fraction: float | None = None
    label: IntensityLabel | None = None


#: How a distance was read, by the module docstring's ladder: the session's stated distance, a bout's own
#: metres (1), its pace target (2), the laps near its power or scaled to it (3), the laps of its intensity
#: label (4), all the sport's laps (5), and a walk at ``WALK_SPEED_MPS``. A rest in place covers nothing and
#: is no rung.
Rung = Literal["its stated distance", "its metres", "pace target", "laps near its power", "laps scaled to its power",
               "laps of its label", "all laps", "walking speed"]
_RUNG_ORDER: tuple[Rung, ...] = (
    "its stated distance", "its metres", "pace target", "laps near its power", "laps scaled to its power",
    "laps of its label", "all laps", "walking speed",
)
#: The rungs that read laps, and so the book's window.
_LAP_RUNGS = frozenset(_RUNG_ORDER[3:7])
#: The rungs that read the plan's own distance, which the screens show without an estimate.
_OWN_RUNGS = frozenset(_RUNG_ORDER[:2])
#: Why a run or ride has no estimate: no structure to read, a bout with no time, too few laps for a
#: moving bout's rung (under ``MIN_RUNG_SECONDS`` of them), or no step that covers ground.
Missing = Literal["no structure", "an open step", "too few laps", "no moving step"]


class DistanceEstimate(BaseModel):
    """A planned run's or ride's distance (:func:`estimate_distance`): unrounded ``metres``, the
    rungs that read it in ladder order, and the book's window when a rung read laps; or, with no
    metres, why (``missing``)."""

    model_config = _CFG
    metres: float | None = None
    rungs: tuple[Rung, ...] = ()
    window_days: int | None = None
    missing: Missing | None = None

    @property
    def method(self) -> str:
        """``pace target``, ``laps of its label + all laps``: the rungs, joined."""
        return " + ".join(self.rungs)


class SpeedBook(BaseModel):
    """The laps each estimated sport reads, and the window they came from."""

    model_config = _CFG
    laps: dict[str, list[LapSample]]
    window_days: dict[str, int]
    _medians: dict[tuple[str, IntensityLabel | None], float | None] = PrivateAttr(default_factory=dict)

    def median(self, sport: str, label: IntensityLabel | None = None) -> float | None:
        """The duration-weighted median speed of the sport's laps, or of those placed in ``label`` alone, once
        they hold ``MIN_RUNG_SECONDS`` (else None): rungs 4 and 5, read once per book and label."""
        key = (sport, label)
        if key not in self._medians:
            laps = self.laps.get(sport) or []
            if label is not None:
                laps = [s for s in laps if s.fraction and s.label == label]
            self._medians[key] = _enough(laps)
        return self._medians[key]


#: A speed book read on its first call (:func:`speed_book_reader`).
SpeedBookReader = Callable[[], SpeedBook]


def speed_book_reader(session: Session, *, as_of: dt.date, profile: dict, zone_sets: dict) -> SpeedBookReader:
    """:func:`load_speed_book`, read on the first call and kept: the dated audit takes one, so an audit with no
    run to estimate reads no laps."""
    return functools.cache(lambda: load_speed_book(session, as_of=as_of, profile=profile, zone_sets=zone_sets))


def load_speed_book(session: Session, *, as_of: dt.date, profile: dict, zone_sets: dict) -> SpeedBook:
    """The athlete's laps of each estimated sport (module docstring). ``profile`` and
    ``zone_sets`` are the page's anchors and zones (``plan_view.target_context``)."""
    # One statement for the year of the athlete's days; the short window is a slice of it.
    start, end = utc_bounds_for_local_days(as_of - dt.timedelta(days=FALLBACK_WINDOW_DAYS - 1), as_of)
    year = _lap_rows(session, naive_utc(start), naive_utc(end))
    cut = naive_utc(utc_bounds_for_local_days(as_of - dt.timedelta(days=WINDOW_DAYS - 1), as_of)[0])
    short = [r for r in year if r[4] >= cut]
    laps: dict[str, list[LapSample]] = {}
    window: dict[str, int] = {}
    for sport in ESTIMATED_SPORTS:
        bands = domain_bands(DEFAULT_REFERENCE_FOR_SPORT[sport], zone_sets)
        days = WINDOW_DAYS
        samples = _samples(sport, short, profile, bands)
        if sum(x.seconds for x in samples) < MIN_BOOK_SECONDS:
            samples = _samples(sport, year, profile, bands)
            days = FALLBACK_WINDOW_DAYS
        laps[sport] = samples
        window[sport] = days
    return SpeedBook(laps=laps, window_days=window)


def _lap_rows(session: Session, start: dt.datetime, end: dt.datetime) -> list[tuple]:
    rows = session.execute(
        select(
            ActivityResult.sport_type, ActivitySplit.duration_seconds, ActivitySplit.distance_meters,
            ActivitySplit.avg_power, ActivityResult.anomalies, ActivityResult.started_at,
        )
        .join(ActivityResult, ActivitySplit.activity_result_id == ActivityResult.id)
        .where(
            ActivityResult.sport_type.in_([SportType.RUN, SportType.BIKE]),
            ActivityResult.started_at >= start,
            ActivityResult.started_at <= end,
            ActivitySplit.duration_seconds >= MIN_LAP_SECONDS,
            ActivitySplit.distance_meters > 0,
        )
    ).all()
    out = []
    for sport, seconds, metres, power, anomalies, started_at in rows:
        if any(str(a) in BLOCKING_ANOMALIES for a in (anomalies or [])):
            continue
        out.append((SportType(sport).value, float(seconds), float(metres), power, started_at))
    return out


def _samples(sport: str, rows: list[tuple], profile: dict, bands) -> list[LapSample]:
    lo, hi = _PLAUSIBLE_SPEED[sport]
    anchor = profile.get(_LAP_ANCHOR[sport])
    out = []
    for row_sport, seconds, metres, power, _started in rows:
        speed = metres / seconds
        if row_sport != sport or not lo <= speed <= hi:
            continue
        value = speed if sport == "run" else power
        fraction = value / anchor if anchor and value else None
        label = band_at(bands, fraction).label if fraction is not None else None
        out.append(LapSample(seconds=seconds, speed=speed, fraction=fraction, label=label))
    return out


def weighted_median(laps: Iterable[LapSample]) -> float | None:
    """The duration-weighted median speed of ``laps``, None for none."""
    ordered = sorted(laps, key=lambda s: s.speed)
    total = sum(s.seconds for s in ordered)
    if not total:
        return None
    half, run = total / 2.0, 0.0
    for s in ordered:
        run += s.seconds
        if run >= half:
            return s.speed
    return ordered[-1].speed


def _enough(laps: list[LapSample]) -> float | None:
    return weighted_median(laps) if sum(s.seconds for s in laps) >= MIN_RUNG_SECONDS else None


def _bout_key(sport: str, bout: PlannedBout) -> tuple[str, str]:
    """The zone system ``bout``'s fraction is read in: HR for an LTHR target, else the
    sport's own (a percent of FTP, a pace target, and an RPE reading all sit there)."""
    if (bout.intensity_of or "").startswith("lthr"):
        return (sport, "heart_rate")
    return DEFAULT_REFERENCE_FOR_SPORT[sport]


def bout_speed(
    sport: str, bout: PlannedBout, fraction: float, reason: str | None, book: SpeedBook,
    profile: dict, zone_sets: dict,
) -> tuple[float, Rung | None] | None:
    """The speed (m/s) a timed ``bout`` is expected at, by the module docstring's ladder, with the rung
    that read it (None for a rest in place); ``fraction`` and ``reason`` are the estimator's
    (:func:`estimator.bout_if`). None when no rung holds enough laps."""
    if bout.activity in _STILL or bout.own_recovery_style in _STILL_RECOVERY:
        return 0.0, None
    if bout.activity == "walk" or bout.own_recovery_style == "walk":
        return WALK_SPEED_MPS, "walking speed"
    on_anchor = reason is None and bout.intensity_of is not None
    if sport == "run" and on_anchor and bout.intensity_of in _PACE_ANCHORS and profile.get("threshold_speed"):
        return fraction * profile["threshold_speed"], "pace target"
    if sport == "bike" and on_anchor and bout.intensity_of == "ftp" and fraction > 0:
        placed = [s for s in book.laps.get(sport) or [] if s.fraction]
        for near in (_NEAR, 2 * _NEAR):
            speed = _enough([s for s in placed if abs(s.fraction - fraction) <= near])
            if speed is not None:
                return speed, "laps near its power"
        scaled = [s.model_copy(update={"speed": s.speed * (fraction / s.fraction) ** (1 / 3)}) for s in placed]
        speed = _enough(scaled)
        if speed is not None:
            return speed, "laps scaled to its power"
    label = band_at(domain_bands(_bout_key(sport, bout), zone_sets), fraction).label
    speed = book.median(sport, label)
    if speed is not None:
        return speed, "laps of its label"
    speed = book.median(sport)
    return None if speed is None else (speed, "all laps")


def estimate_distance(
    planned: PlannedSession, book: SpeedBook, profile: dict, zone_sets: dict
) -> DistanceEstimate | None:
    """The planned run's or ride's distance, unrounded, with the rungs that read it and the book's
    window (:class:`DistanceEstimate`), or why there is none; None for any other sport. A distance the
    session states is its own and is read first (the module docstring)."""
    if planned.sport not in ESTIMATED_SPORTS:
        return None
    stated = getattr(planned.prescription.general_info, "estimated_distance_km", None)
    if stated:
        return DistanceEstimate(metres=float(stated) * 1000.0, rungs=("its stated distance",))
    structure = planned.prescription.model_dump().get("session_structure")
    if not structure:
        return DistanceEstimate(missing="no structure")
    metres, rungs = 0.0, set()
    for bout in flatten_plan(SportType(planned.sport), structure):
        if bout.distance_meters is not None:
            metres += float(bout.distance_meters)
            rungs.add("its metres")
            continue
        fraction, reason = bout_if(bout, profile, zone_sets, planned.sport)
        hours = bout_duration_hours(bout, fraction, profile, planned.sport)
        if hours is None:
            return DistanceEstimate(missing="an open step")
        read = bout_speed(planned.sport, bout, fraction, reason, book, profile, zone_sets)
        if read is None:
            return DistanceEstimate(missing="too few laps")
        speed, rung = read
        if rung is not None:
            rungs.add(rung)
        metres += speed * hours * 3600.0
    if metres <= 0:
        return DistanceEstimate(missing="no moving step")
    ordered = tuple(r for r in _RUNG_ORDER if r in rungs)
    window = book.window_days.get(planned.sport) if rungs & _LAP_RUNGS else None
    return DistanceEstimate(metres=metres, rungs=ordered, window_days=window)


def estimate_distance_km(
    planned: PlannedSession, book: SpeedBook, profile: dict, zone_sets: dict
) -> float | None:
    """The screens' label (the module docstring): the planned session's estimated distance in km, a
    run's to the tenth, a ride's to the kilometre, or None: not a run or a ride, no estimate, or a
    session whose distance is its own (stated, or every moving bout in metres)."""
    estimate = estimate_distance(planned, book, profile, zone_sets)
    if estimate is None or estimate.metres is None or set(estimate.rungs) <= _OWN_RUNGS:
        return None
    return round(estimate.metres / 1000.0, 1 if planned.sport == "run" else 0)
