"""Formatting for the athlete overview — compact, unit-explicit, LLM-readable.

Every number the overview prints goes through here, so a column means the same
thing in every table: minutes are whole minutes, hours carry one decimal, a pace
is ``m:ss``, and an absent value is the empty cell (never ``0``, never ``None``).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from typing import Any

from traen.clock_text import clock_text

#: One-letter sport codes for the dense day rows (``R2 B1`` = two runs, one ride).
SPORT_CODE = {"run": "R", "bike": "B", "swim": "S", "strength": "St", "other": "O"}


def cell(value: Any) -> str:
    """One TSV cell: empty for None, tabs and newlines flattened to spaces."""
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:g}"
    return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def tsv(columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    """A headered tab-separated block — the cheapest table a model reads reliably."""
    lines = ["\t".join(columns)]
    lines.extend("\t".join(cell(v) for v in row) for row in rows)
    return "\n".join(lines)


def r0(value: float | None) -> int | None:
    return None if value is None else int(round(value))


def r1(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def r2(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def hours(minutes: float | None) -> float | None:
    """Minutes as hours with one decimal; None and zero stay distinguishable."""
    if minutes is None:
        return None
    return round(minutes / 60.0, 1)


def mmss(seconds: float | None) -> str | None:
    """``m:ss`` (or ``h:mm:ss`` from an hour up) for a duration or a pace in seconds."""
    if seconds is None or seconds <= 0 or math.isinf(seconds):
        return None
    return clock_text(seconds, hours=True)


def pace_per_km(distance_km: float | None, seconds: float | None) -> str | None:
    if not distance_km or not seconds or distance_km <= 0:
        return None
    return mmss(seconds / distance_km)


def pace_per_100m(distance_km: float | None, seconds: float | None) -> str | None:
    if not distance_km or not seconds or distance_km <= 0:
        return None
    return mmss(seconds / (distance_km * 10.0))


def clip(text: str | None, limit: int) -> str | None:
    """One line of at most ``limit`` characters, marked with an ellipsis when cut."""
    if text is None:
        return None
    flat = " ".join(str(text).split())
    if not flat:
        return None
    if len(flat) <= limit:
        return flat
    return flat[: max(1, limit - 1)].rstrip() + "…"


def mean(values: Iterable[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) / len(present) if present else None
