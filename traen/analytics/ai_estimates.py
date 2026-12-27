"""What AI agents estimate the athlete could do now: the power or pace curve and five zones (WORKLOG D318).

traen runs no agent. A weekly task outside it starts a few, and each saves what it makes of the athlete's data through
``record_estimate``. This module holds the points an estimate has, the checks a new one passes, and its reads: the
weeks (what ``thresholds`` and Stats show) and every estimate as it was sent (the query table ``estimates``).

An estimate stands beside the tested thresholds and never replaces one: it is no candidate of the selection pipeline
and feeds no zone, no target and no load (``confined-names`` holds the readers). The agents read the data freely, so the
checks refuse only what cannot be meant: a longer effort over a shorter one, zone limits out of order, a unit slip.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Mapping, Sequence
from itertools import groupby, pairwise
from statistics import median
from typing import Literal, NamedTuple

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from traen.analytics.ability_outings import SHAPES, all_out_efforts
from traen.analytics.sanity import SanityVerdict, check_pace
from traen.analytics.threshold_state.service import latest_test_day
from traen.analytics.threshold_state.vocabulary import sport_for
from traen.clock_text import clock_seconds, clock_text
from traen.db.estimate_models import AiEstimate
from traen.enums import SportType
from traen.memo import memoized, tenant_key
from traen.plan.dates import monday_of
from traen.refusal import Refused
from traen.timezone import athlete_today

EstimateSport = Literal["bike", "run"]

#: Each sport's points, shortest first: seconds of riding, metres of running. Every stored estimate holds them all, so
#: a new point needs the stored rows given a value first.
POINTS: dict[str, dict[str, float]] = {
    "bike": {"5s": 5, "30s": 30, "1min": 60, "3min": 180, "5min": 300, "12min": 720, "20min": 1200, "60min": 3600,
             "2h": 7200},
    "run": {"400m": 400, "800m": 800, "1km": 1000, "1mile": 1609, "3km": 3000, "5km": 5000, "10km": 10000,
            "21.1km": 21097.5, "42.2km": 42195},
}
#: The limits between the five zones, easiest first.
ZONE_LIMITS = ("Z1/Z2", "Z2/Z3", "Z3/Z4", "Z4/Z5")
UNITS = {"bike": "W", "run": "s/km"}
#: From this point up an effort within a quarter of the point's size says how close its line was; under it the curve
#: falls too steeply for more than a tenth (E-S307).
_NEAR_FROM = {"bike": 180, "run": 1000}

#: What no estimate reaches, so a number outside is a slip (judgement): 2,500 W over 5 s is some 740 W over 20 min on
#: the usual shape (E-S290), and 15:00 /km is slower than a walk.
_CURVE_WATTS = (30, 2500)
_ZONE_WATTS = (30, 700)
_SLOWEST_PACE_S = 900
_PACE = re.compile(r"\s*([0-9]{1,2}:[0-5][0-9])\s*(?:/\s*km)?\s*")


def _watts(value: float | str, what: str, band: tuple[int, int]) -> int:
    try:
        watts = float(value.strip().removesuffix("W")) if isinstance(value, str) else float(value)
    except ValueError:
        raise Refused(f"{what} is a number of watts, not {value!r}") from None
    if not band[0] <= watts <= band[1]:
        raise Refused(f"{what} is {value} W; an estimate lies between {band[0]} and {band[1]:,} W")
    return round(watts)


def _pace(value: float | str, what: str, metres: float) -> int:
    """Seconds per km from ``4:15/km``, or from a number of them, as the query table ``estimates`` serves it."""
    said = _PACE.fullmatch(value) if isinstance(value, str) else None
    seconds = clock_seconds(said[1]) if said else value
    if isinstance(seconds, str):
        raise Refused(f"{what} is a pace per km like '4:15/km', not {value!r}")
    if not 0 < seconds <= _SLOWEST_PACE_S or (
            check_pace("run", metres, seconds * metres / 1000) is SanityVerdict.IMPOSSIBLE):
        raise Refused(f"{what} is {value}; an estimate lies between the world record and "
                      f"{clock_text(_SLOWEST_PACE_S)}/km (a pace reads '4:15/km')")
    return round(seconds)


def _shown(sport: str, value: float) -> str:
    return f"{value:.0f} W" if sport == "bike" else f"{clock_text(value)}/km"


def _harder(sport: str, a: float, b: float) -> bool:
    return a > b if sport == "bike" else a < b


def checked_curve(sport: str, curve: Mapping[str, float | str]) -> dict[str, int]:
    """A sent curve in the sport's unit, every point there and none beating a shorter one."""
    points = POINTS[sport]
    if missing := [point for point in points if point not in curve]:
        raise Refused(f"the {sport} curve lacks {', '.join(missing)}; it has every one of {', '.join(points)}")
    if unknown := [point for point in curve if point not in points]:
        raise Refused(f"the {sport} curve has no {', '.join(unknown)}; its points are {', '.join(points)}")
    read = {point: _watts(curve[point], point, _CURVE_WATTS) if sport == "bike" else _pace(curve[point], point, size)
            for point, size in points.items()}
    for shorter, longer in pairwise(read):
        if _harder(sport, read[longer], read[shorter]):
            raise Refused(f"{longer} at {_shown(sport, read[longer])} beats {shorter} at "
                          f"{_shown(sport, read[shorter])}: what is held for longer is held for the shorter one too")
    return read


def checked_zones(sport: str, limits: Sequence[float | str]) -> dict[str, int]:
    """The four sent limits in the sport's unit, each harder than the one before."""
    if len(limits) != len(ZONE_LIMITS):
        raise Refused(f"zones holds {len(ZONE_LIMITS)} limits ({', '.join(ZONE_LIMITS)}), not {len(limits)}")
    # A limit has no distance, so its pace is held to the 1 km record.
    read = {name: _watts(value, name, _ZONE_WATTS) if sport == "bike" else _pace(value, name, 1000)
            for name, value in zip(ZONE_LIMITS, limits, strict=True)}
    for easier, harder in pairwise(read):
        if not _harder(sport, read[harder], read[easier]):
            raise Refused(f"{harder} at {_shown(sport, read[harder])} is no harder than {easier} at "
                          f"{_shown(sport, read[easier])}: send the limits easiest first")
    return read


def save(
    session: Session, *, sport: str, curve: Mapping[str, float | str], zones: Sequence[float | str], source: str,
    evidence: str, day: dt.date | None = None,
) -> dict:
    """Check one agent's estimate and store it, over the one it sent for that sport and day before."""
    today = athlete_today()
    day = day or today
    if day > today:
        raise Refused(f"date {day} is in the future; the athlete's today is {today}")
    if not evidence.strip():
        raise Refused("evidence is empty: name the sessions that counted most")
    said = {"curve": checked_curve(sport, curve), "zones": checked_zones(sport, zones), "evidence": evidence.strip()}
    new = session.execute(
        insert(AiEstimate).values(sport=sport, estimated_on=day, source=source, **said)
        .on_conflict_do_update(constraint="uq_ai_estimates_one_a_day", set_=said | {"updated_at": func.now()})
        .returning(literal_column("xmax = 0"))  # an updated row carries the transaction that locked it
    ).scalar_one()
    return {"saved": {"sport": sport, "date": day.isoformat(), "source": source}, "replaced": not new}


class Estimate(NamedTuple):
    """One agent's estimate, its points and limits in their own order."""

    sport: str
    day: dt.date
    source: str
    curve: dict[str, float]
    zones: dict[str, float]
    evidence: str


class Spread(NamedTuple):
    """Where the agents put one point or limit. ``low`` and ``high`` are how far they disagree, not how well the
    athlete's own number is known (E-S306)."""

    median: float
    low: float
    high: float


class EstimatedWeek(NamedTuple):
    """One ISO week's estimates of a sport, each agent's newest."""

    monday: dt.date
    #: The newest estimate's day.
    day: dt.date
    agents: int
    curve: dict[str, Spread]
    zones: dict[str, Spread]


def read_ai_estimates(session: Session) -> list[Estimate]:
    """Every estimate of the athlete in scope, oldest first; memoised per request, so two sports are one read."""
    rows = memoized(("ai_estimates", tenant_key()), lambda: list(session.scalars(
        select(AiEstimate).order_by(AiEstimate.estimated_on, AiEstimate.sport, AiEstimate.source))))
    return [Estimate(row.sport, row.estimated_on, row.source, {point: row.curve[point] for point in POINTS[row.sport]},
                     {name: row.zones[name] for name in ZONE_LIMITS}, row.evidence) for row in rows]


def nearest_point(sport: str, size: float) -> str | None:
    """The point whose line an effort of ``size`` (seconds ridden, metres run) can be read against; None when it lies
    between two."""
    point, at = min(POINTS[sport].items(), key=lambda known: abs(math.log(size / known[1])))
    within = 1.25 if at >= _NEAR_FROM[sport] else 1.1
    return point if max(size / at, at / size) <= within else None


def _spreads(held: list[dict[str, float]]) -> dict[str, Spread]:
    return {point: Spread(round(median(values)), min(values), max(values))
            for point in held[0] for values in [[one[point] for one in held]]}


def estimated_weeks(session: Session, sport: str) -> list[EstimatedWeek]:
    """Each week with an estimate of ``sport``, oldest first."""
    weeks = []
    found = [e for e in read_ai_estimates(session) if e.sport == sport]
    for monday, sent in groupby(found, key=lambda e: monday_of(e.day)):
        newest = {e.source: e for e in sent}  # an agent that estimated twice in a week counts once
        weeks.append(EstimatedWeek(
            monday, max(e.day for e in newest.values()), len(newest), _spreads([e.curve for e in newest.values()]),
            _spreads([e.zones for e in newest.values()])))
    return weeks


def latest_test(session: Session, sport: str, as_of: dt.datetime) -> dt.date | None:
    """The day of the latest real test of the sport: a test or a race of its threshold, or a later all-out effort long
    enough to say as much."""
    kind = SportType(sport)
    tested = latest_test_day(session, sport_for(sport), as_of)
    return max([*([tested] if tested else []), *(effort.day for effort in all_out_efforts(session, kind)
                                                 if effort.size >= SHAPES[kind].long_from)], default=None)


def latest_estimates(session: Session, sport: str, as_of: dt.datetime) -> dict | None:
    """The latest week as ``thresholds`` serves it, with :func:`latest_test`; None before the first estimate."""
    weeks = estimated_weeks(session, sport)
    if not weeks:
        return None
    week, tested = weeks[-1], latest_test(session, sport, as_of)

    def shown(spreads: dict[str, Spread]) -> dict[str, float | str]:
        return {name: clock_text(s.median) if sport == "run" else s.median for name, s in spreads.items()}

    return {
        "estimated_on": week.day.isoformat(),
        "agents": week.agents,
        "latest_test": tested.isoformat() if tested else None,
        "unit": "W" if sport == "bike" else "/km",
        "curve": shown(week.curve),
        "zone_limits": shown(week.zones),
    }
