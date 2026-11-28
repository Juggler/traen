"""Made-up recordings for the heart-rate quality tests (WP47 PR 1).

Not a test module: it defines no ``test_*`` function (the ``test-discovery`` harness check reconciles that).

Every number here is invented. A recording is a list of seconds, each with an output (power in W), a speed and
a heart rate. The "physiological" heart rate follows the first-order model the estimate assumes: a level
``REST + GAIN * output`` approached with a time constant ``TAU`` from a starting heart rate. An artefact is
then laid over the device's reading where a test needs one. Small deterministic wobbles stand in for noise.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone

from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession

#: The made-up athlete's heart rate against power: level = INTERCEPT + GAIN * watts.
INTERCEPT = 52.0
GAIN = 0.31
#: The first-order time constant the made-up heart follows (the model's, E-S63).
TAU = 57.6
#: Where the made-up heart starts at the first second.
START_BPM = 86.0

START = datetime(2026, 2, 3, 7, 15, 0, tzinfo=timezone.utc)


def hr_wobble(t: int) -> int:
    """A deterministic +/-3 bpm wobble."""
    return (t * 37) % 7 - 3


def power_wobble(t: int) -> int:
    """A deterministic +/-5 W wobble (under 2 % of the outputs used)."""
    return (t * 13) % 11 - 5


def physiological_hr(power: Sequence[float | None], *, start_bpm: float = START_BPM) -> list[float]:
    """The made-up heart: each second moves toward its level by the first-order step."""
    step = 1.0 - math.exp(-1.0 / TAU)
    out: list[float] = []
    hr = start_bpm
    for watts in power:
        level = INTERCEPT + GAIN * (watts or 0.0)
        hr += (level - hr) * step
        out.append(hr)
    return out


def recording(
    power: Sequence[float | None],
    *,
    hr: Sequence[float | None] | None = None,
    speed: Sequence[float | None] | None = None,
    sport: str = "cycling",
    laps: int = 4,
    paused: Sequence[bool] | None = None,
    cadence: Sequence[int | None] | None = None,
) -> FitData:
    """One FitData from per-second channels. ``hr`` defaults to the physiological heart plus the wobble;
    ``cadence`` to a constant 88 rpm (ride) or 176 steps per minute (run)."""
    n = len(power)
    if hr is None:
        hr = [h + hr_wobble(t) for t, h in enumerate(physiological_hr(power))]
    if speed is None:
        speed = [3.1 if sport == "running" else 8.4] * n
    if cadence is None:
        cadence = [88 if sport == "cycling" else 176] * n
    records = [
        FitRecord(
            timestamp=START + timedelta(seconds=t),
            hr=None if hr[t] is None else int(round(hr[t])),
            power=None if power[t] is None else int(round(power[t])),
            speed=speed[t],
            cadence=cadence[t],
            position=None,
            altitude=None,
            is_pause=bool(paused[t]) if paused is not None else False,
        )
        for t in range(n)
    ]
    size = n // laps
    fit_laps = []
    for j in range(laps):
        chunk = records[j * size : (j + 1) * size if j < laps - 1 else n]
        hrs = [r.hr for r in chunk if r.hr]
        watts = [r.power for r in chunk if r.power is not None]
        fit_laps.append(
            FitLap(
                start=START + timedelta(seconds=j * size),
                duration_s=len(chunk),
                distance_m=sum(r.speed or 0.0 for r in chunk),
                avg_hr=round(sum(hrs) / len(hrs)) if hrs else None,
                max_hr=max(hrs) if hrs else None,
                avg_power=round(sum(watts) / len(watts)) if watts else None,
                avg_cadence=88,
            )
        )
    distance = sum(r.speed or 0.0 for r in records)
    session = FitSession(sport=sport, total_time_s=n, total_distance_m=distance)
    return FitData(records=records, laps=fit_laps, session=session)


def steady_power(seconds: int, watts: float = 245.0) -> list[float]:
    return [watts + power_wobble(t) for t in range(seconds)]


def with_artefact(
    base: Sequence[float], start: int, end: int, offset: Callable[[int], float] | float
) -> list[float]:
    """``base`` with ``offset`` (bpm, or a function of the second) added on ``[start, end)``."""
    shift = offset if callable(offset) else (lambda _t, value=float(offset): value)
    return [h + shift(t) if start <= t < end and h is not None else h for t, h in enumerate(base)]


def dry_strap_start(seconds: int = 2700, *, plateau_end: int = 780, excess: float = 23.0, watts: float = 245.0):
    """A steady ride whose first ``plateau_end`` seconds read ``excess`` bpm high, ragged, then fall at once.

    Returns ``(power, device_hr, physiological_hr)``.
    """
    power = steady_power(seconds, watts)
    true = physiological_hr(power)
    ragged = [h + hr_wobble(t) for t, h in enumerate(true)]
    device = with_artefact(ragged, 0, plateau_end, lambda t: excess + (t * 5) % 9 - 4)
    return power, device, true


def paused_ride(seconds: int, pause: tuple[int, int], *, watts: float = 245.0):
    """A steady ride standing still over ``[pause)``: no power and no reading there, the made-up heart falling
    toward rest and rising again on the model's time constant after it.

    Returns ``(power, ragged_hr, paused)``."""
    power: list[float | None] = [
        None if pause[0] <= t < pause[1] else watts + power_wobble(t) for t in range(seconds)
    ]
    ragged: list[float | None] = [
        None if pause[0] <= t < pause[1] else h + hr_wobble(t) for t, h in enumerate(physiological_hr(power))
    ]
    paused = [pause[0] <= t < pause[1] for t in range(seconds)]
    return power, ragged, paused


def drifting(base: Sequence[float], *, bpm_per_min: float, from_s: int) -> list[float]:
    """``base`` with a linear drift of ``bpm_per_min`` from ``from_s`` on (flat before it)."""
    return [h + bpm_per_min * max(0, t - from_s) / 60.0 for t, h in enumerate(base)]


def json_safe(value):
    """A transform result's field in a comparable form."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    if hasattr(value, "__dataclass_fields__"):
        return {name: json_safe(getattr(value, name)) for name in value.__dataclass_fields__}
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if hasattr(value, "value") and not isinstance(value, (int, float, str)):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    return value
