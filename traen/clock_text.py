"""Pace and clock text: seconds as ``m:ss`` (or ``h:mm:ss``) and back. A leaf: every layer may import it.

Every pace, lap, rest, send-off and best time traen prints or stores as text is written by
:func:`clock_text`, and every such text it reads back is read by :func:`clock_seconds`. A
stored pace is per km for every sport (:func:`pace_per_km`).

The total is rounded BEFORE it is split. Splitting first and rounding the seconds after read
119.6 s as "1:60", and truncating read 299.9 s as "4:59" (the pipeline bug hunt's BH-65): on
every swim-report lap, the manual swim's pace and the swim-parse prompt's CSS. The minutes may
pass 59 unless hours are asked for: a swim pace per km is 15–30 minutes, and
``ActivitySplit.avg_pace`` is written that way.
"""

from __future__ import annotations

import re

#: ``m:ss`` or ``h:mm:ss``, ASCII digits only.
_CLOCK = re.compile(r"(?:([0-9]+):)?([0-9]+):([0-9]+)")


def clock_text(seconds: float, *, hours: bool = False, tenths: bool = False) -> str:
    """``seconds`` as ``m:ss``, the total rounded first (Python's ``round``: a half to even).

    ``hours``: ``h:mm:ss`` from an hour up. ``tenths``: to the tenth instead of the second
    (``m:ss.t``, the tenth left off when it is 0): the whole seconds truncated and the rest
    rounded to one decimal, a tenth that rounds to 1.0 carried into the seconds.
    """
    if tenths:
        whole = int(seconds)
        tenth = round(seconds - whole, 1)
        if tenth >= 1.0:
            whole, tenth = whole + 1, 0.0
    else:
        whole, tenth = int(round(seconds)), 0.0
    h, rest = divmod(whole, 3600) if hours else (0, whole)
    m, s = divmod(rest, 60)
    text = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return f"{text}.{int(round(tenth * 10))}" if tenth else text


def duration_text(seconds: float) -> str:
    """``seconds`` as a duration read on its own, its unit beside it (``wiki/ui-ux.md``, Copy):
    "20 s" under a minute, "10 min" or "1:20 min" under an hour, "1:30 h" from an hour (to the
    minute). Every step, hold and rest of a planned session reads this way, never as a decimal
    minute (a 20 s stride is authored as 0.3333 min, which read "0.3333 min"). The total is
    rounded first, as in :func:`clock_text`, so 59.6 s reads "1 min". The dashboard's
    ``stepDuration`` (``web/src/lib/durations.js``) writes the same text.
    """
    whole = int(round(seconds))
    if whole < 60:
        return f"{whole} s"
    if whole < 3600:
        return f"{whole // 60} min" if whole % 60 == 0 else f"{clock_text(whole)} min"
    h, m = divmod(int(round(whole / 60)), 60)
    return f"{h}:{m:02d} h"


def pace_per_km(seconds: float, metres: float | None) -> str | None:
    """``metres`` covered in ``seconds`` as ``m:ss`` per km, or None without a positive distance
    and time: the one unit ``avg_pace`` is stored in, a swim's as a run's (the pipeline bug hunt's
    BH-13).

    The Garmin transform's laps, lengths, stream splits and summary and a session part
    (``transformers/session_parts.py``) write it here. Three writers still divide in another order:
    the manual transformer's run pace (seconds over kilometres) and swim pace, and
    ``swim_report._pace_label`` (``seconds * 1000 / metres``). Floating point rounds a pace that
    falls exactly on a half second differently in each order (203 s over 400 m reads 8:27 here and
    8:28 there), so moving them here would move those stored paces; that waits for a change that
    means to.
    """
    if not metres or metres <= 0 or seconds <= 0:
        return None
    return clock_text(seconds / metres * 1000)


def clock_seconds(text: str | None) -> int | None:
    """The seconds an ``m:ss`` or ``h:mm:ss`` text says; None for anything else (a sign, a
    space, a unit, a decimal, a fourth part, no text)."""
    found = _CLOCK.fullmatch(text) if isinstance(text, str) else None
    if found is None:
        return None
    h, m, s = found.groups()
    return int(h or 0) * 3600 + int(m) * 60 + int(s)
