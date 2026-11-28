"""Volume by the athlete's calendar: one sport's minutes, distance, sessions and stored load over a
period, summed the one way both readers sum it.

``athlete_overview``'s yearly table (section 3, ``overview/sections_training.py``) and the Stats
Years chapter (``pages/dashboard/years.py``) answer one question, how much was trained each
year, so they share this: the calendar years from the first with an activity to this one
(``calendar_years``) and a sport's totals over a period (``SportVolume``, ``add_activity``). A day is
the athlete's (``athlete_day``), so a late-evening session on 31 December stays in its year.

``estimated_load`` is the part of the stored load on a flat per-hour rate (``load_basis``
duration: every swim, and a session with nothing measured), split as ``load_basis_mix`` splits a
window's load for ``training_load``: a load that measured nothing, which the Years cards draw apart.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict

from traen.enums import LoadBasis, load_basis_key


class SportVolume(BaseModel):
    """One sport's totals over one period."""

    model_config = ConfigDict(extra="forbid")
    minutes: float = 0.0
    km: float = 0.0
    count: int = 0
    load: float = 0.0
    estimated_load: float = 0.0


#: What one activity adds to its sport's totals: its minutes, its kilometres, its stored load and the
#: part of that load on a flat per-hour rate.
Counts = tuple[float, float, float, float]


def counts_of(activity: Any) -> Counts:
    """What one activity adds to its sport's totals (``Counts``)."""
    load = activity.load_score
    duration = load is not None and load_basis_key(activity.load_basis) == LoadBasis.DURATION.value
    return float(activity.duration_minutes or 0), activity.distance_km or 0.0, load or 0.0, load if duration else 0.0


def add_activity(totals: dict[str, SportVolume], sport: str, activity: Any) -> None:
    """Count one activity into ``totals[sport]``."""
    minutes, km, load, estimated = counts_of(activity)
    volume = totals.get(sport)
    if volume is None:
        volume = totals[sport] = SportVolume()
    volume.minutes += minutes
    volume.km += km
    volume.count += 1
    volume.load += load
    volume.estimated_load += estimated


def volume_from(counts: Iterable[Counts]) -> SportVolume:
    """One sport's totals over a period at once, from each activity's ``counts_of`` in their order:
    the sums ``add_activity`` makes one activity at a time."""
    minutes = km = load = estimated = 0.0
    count = 0
    for m, k, ld, e in counts:
        minutes += m
        km += k
        load += ld
        estimated += e
        count += 1
    return SportVolume(minutes=minutes, km=km, count=count, load=load, estimated_load=estimated)


def calendar_years(first_day: dt.date | None, today: dt.date) -> list[tuple[int, dt.date, dt.date]]:
    """Each calendar year from the first with an activity through this one, with its first and last
    day; none before the first activity."""
    if first_day is None:
        return []
    return [(year, dt.date(year, 1, 1), dt.date(year, 12, 31)) for year in range(first_day.year, today.year + 1)]
