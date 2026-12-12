"""A swim's average pace: one reading, which every surface serves (WORKLOG D264).

It is the stored ``ActivityResult.avg_pace`` (min:sec per km, the column's one unit), which each
transformer writes over the time the swim was swum: a pool swim's moving time when shorter than its
timer (``garmin._swum_seconds``, ``swim_report.recorded_swum_seconds``, E-S175), a parsed swim report's
work time, rests at the wall left out (``manual._swim_pace``), any other recorded swim's timer (an
open-water swim's moving time is GPS's, unchecked). A self-report or import with no swim report stores
none: no swum time is known, so it has no pace. The overview, the training query and the activity
screen read it here rather than dividing the distance by a moving or recorded time of their own,
which read a report's rests and an open-water swim's GPS stops into its pace. A swim's load reads its
clock, never this (``traen/swim_load.py``).
"""

from __future__ import annotations

from typing import Any

from traen.clock_text import clock_seconds
from traen.enums import SportType

#: What :func:`swim_pace_s_per_100m` holds, in the words a served table states it in (the overview's
#: legends, the training query's dictionary).
SWIM_PACE_BASIS = "swum time over distance, rest excluded (pool: moving time; parsed report: work time; else timer)"


def per_100m_seconds(pace: str | None) -> float | None:
    """A stored pace text (per km, ``ActivityResult.avg_pace``'s and ``ActivitySplit.avg_pace``'s unit)
    as seconds per 100 m; None without one that reads (``clock_seconds``)."""
    seconds = clock_seconds(pace)
    return seconds / 10.0 if seconds else None


def swim_pace_s_per_100m(activity: Any) -> float | None:
    """A swim's average pace in seconds per 100 m: its stored ``avg_pace`` (the module docstring). None
    off a swim, and on a swim that stores none."""
    if activity.sport_type != SportType.SWIM:
        return None
    return per_100m_seconds(activity.avg_pace)
