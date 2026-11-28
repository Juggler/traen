"""World-record sanity thresholds for pace and speed observations.

Single source of truth for "physically impossible" pace / speed values.
The tables are at the world record, no margin: anything strictly faster is
reported as IMPOSSIBLE. The transform's swim guard
(:func:`swim_speed_impossible`, E-S176) is a whole-swim bound with a margin
over both pool courses, since a recording it flags is kept out of the
thresholds.
"""

from __future__ import annotations

from enum import Enum


class SanityVerdict(Enum):
    OK = "ok"
    IMPOSSIBLE = "impossible"


# Per-sport WR tables (distance_m -> seconds).
RUN_WR_SECONDS: dict[int, float] = {
    400: 43.03,
    800: 100.91,  # 1:40.91
    1000: 131.0,  # 2:11
    1600: 223.13,  # mile WR 3:43.13
    3000: 440.25,  # 7:20.25
    5000: 755.36,  # 12:35.36
    10000: 1571.0,  # 26:11
    21097: 3431.0,  # HM 57:31
    42195: 7180.0,  # M ~1:59:40
}

_BIKE_WR_SECONDS: dict[int, float] = {
    1000: 56.303,  # 1km TT WR
    4000: 222.0,  # 4km individual pursuit
}

_SWIM_WR_SECONDS: dict[int, float] = {  # long course free
    50: 20.91,
    100: 46.86,
    200: 102.0,
    400: 220.07,
    800: 452.12,
    1500: 871.02,
}

# Sustained speed ceilings (m/s). Bike intentionally excluded — long
# descents can legitimately exceed any reasonable sprint ceiling.
_SPEED_CEILINGS_MPS: dict[str, float] = {
    "run": 12.5,
    "swim": 2.5,
}


_RUN_ALIASES = {"run", "running"}
_BIKE_ALIASES = {"bike", "cycling", "ride", "biking"}
_SWIM_ALIASES = {"swim", "swimming"}


def _normalize_sport(sport: str) -> str | None:
    if sport is None:
        return None
    s = str(sport).lower()
    if s in _RUN_ALIASES:
        return "run"
    if s in _BIKE_ALIASES:
        return "bike"
    if s in _SWIM_ALIASES:
        return "swim"
    return None


def _table_for(sport_norm: str) -> dict[int, float]:
    return {
        "run": RUN_WR_SECONDS,
        "bike": _BIKE_WR_SECONDS,
        "swim": _SWIM_WR_SECONDS,
    }[sport_norm]


def min_seconds_for_distance(table: dict[int, float], distance_m: float) -> float:
    """Return minimum plausible seconds for ``distance_m`` against WR ``table``."""
    # Direct hit within 1 m
    for key, secs in table.items():
        if abs(key - distance_m) < 1.0:
            return secs

    sorted_keys = sorted(table.keys())
    # Below smallest: use smallest entry's m/s
    if distance_m < sorted_keys[0]:
        smallest = sorted_keys[0]
        wr_mps = smallest / table[smallest]
        return distance_m / wr_mps

    # Find nearest key below (greatest key <= distance_m); fall back to largest
    nearest = sorted_keys[0]
    for key in sorted_keys:
        if key <= distance_m:
            nearest = key
        else:
            break
    wr_mps = nearest / table[nearest]
    return distance_m / wr_mps


def check_pace(sport: str, distance_m: float, seconds: float) -> SanityVerdict:
    """Return IMPOSSIBLE if ``seconds`` is faster than WR pace for distance."""
    sport_norm = _normalize_sport(sport)
    if sport_norm is None:
        return SanityVerdict.OK
    if seconds is None or distance_m is None:
        return SanityVerdict.OK
    if seconds <= 0 or distance_m <= 0:
        return SanityVerdict.OK

    table = _table_for(sport_norm)
    min_seconds = min_seconds_for_distance(table, float(distance_m))
    if seconds < min_seconds:
        return SanityVerdict.IMPOSSIBLE
    return SanityVerdict.OK


def check_speed(sport: str, meters_per_second: float) -> SanityVerdict:
    """Return IMPOSSIBLE if sustained speed exceeds sport ceiling."""
    sport_norm = _normalize_sport(sport)
    if sport_norm is None:
        return SanityVerdict.OK
    if sport_norm not in _SPEED_CEILINGS_MPS:
        return SanityVerdict.OK
    if meters_per_second is None:
        return SanityVerdict.OK
    ceiling = _SPEED_CEILINGS_MPS[sport_norm]
    if meters_per_second > ceiling:
        return SanityVerdict.IMPOSSIBLE
    return SanityVerdict.OK


#: The fastest mean speed a recorded swim of :data:`SWIM_SPEED_BOUND_MIN_M` or more may show before
#: it is a recording error, in m/s (E-S176): above every 400 m and 1500 m freestyle world record,
#: long and short course (the nearest is the 400 m short course, 1.88 m/s), so a watch with the
#: wrong pool length set or a distance from nowhere reads as what it is.
SWIM_MAX_SPEED_MS = 1.90

#: The shortest swim :data:`SWIM_MAX_SPEED_MS` reads (E-S176): under 400 m the 200 m records
#: (1.96 and 2.03 m/s) are faster than the bound, so a short swim is never called too fast.
SWIM_SPEED_BOUND_MIN_M = 400.0


def swim_speed_impossible(distance_m: float, swum_seconds: float) -> bool:
    """Whether a recorded swim of at least :data:`SWIM_SPEED_BOUND_MIN_M` covered ``distance_m``
    faster than :data:`SWIM_MAX_SPEED_MS` over ``swum_seconds``, the clock its pace reads."""
    if distance_m < SWIM_SPEED_BOUND_MIN_M or swum_seconds <= 0:
        return False
    return distance_m / swum_seconds > SWIM_MAX_SPEED_MS
