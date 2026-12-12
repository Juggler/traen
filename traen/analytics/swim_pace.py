"""A swim's average pace: one reading, which every surface serves (WORKLOG D264).

It is the stored ``ActivityResult.avg_pace`` (min:sec per km, the column's one unit), which each
transformer writes over the time the swim was swum: a pool swim's moving time when shorter than its
timer (``garmin._swum_seconds``, ``swim_report.recorded_swum_seconds``, E-S175), a parsed swim report's
rep times over its distance, rests at the wall left out, only when the athlete timed every rep
(``swim_report.timed_swim``), any other recorded swim's timer (an open-water swim's GPS moving time
leaves out its stops but also drops on strokes, and is unchecked). A log with no swum time has no
pace: a self-report or import stores none unless a swim report times every rep. The one exception is a
swim typed into Garmin Connect by hand (``manualActivity``): it keeps the pace of its one typed
duration, a timer with the rest in, and :data:`SWIM_PACE_BASIS` names that clock. The overview, the
training query and the activity screen read it here rather than dividing the distance by a moving or
recorded time of their own, which put a report's rests into its pace and took an open-water swim's
over its GPS moving time. A swim's load reads its clock, never this (``traen/swim_load.py``).
"""

from __future__ import annotations

from typing import Any

from traen.clock_text import clock_seconds
from traen.enums import SportType

#: What :func:`swim_pace_s_per_100m` holds, in the words a served table states it in (the overview's
#: legends, the training query's dictionary).
SWIM_PACE_BASIS = (
    "swum time over distance: a pool recording's moving time or a parsed report's rep times (wall rest out; "
    "only when the athlete timed every rep), else the recorded timer, rest and stops in (open water, typed-in)"
)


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
