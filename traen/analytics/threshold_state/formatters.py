"""Display formatting helpers for threshold_state.

Canonical units are stored in the DB and used by all internal logic.
Display strings are produced at the boundary so the LLM sees
sport-appropriate values like ``4:15/km`` or ``1:16/100m`` rather than
raw m/s.
"""

from __future__ import annotations

from traen.clock_text import clock_text
from traen.db.models import AnchorId


def format_display(anchor_id: AnchorId, value: float, unit: str) -> tuple[str, str]:
    """Return (display_value, display_unit) for one canonical numeric value."""
    if anchor_id in (AnchorId.THRESHOLD_PACE, AnchorId.CRITICAL_SPEED, AnchorId.LT1_PACE):
        if value <= 0:
            return ("--:--", "min/km")
        return (clock_text(1000.0 / value), "min/km")
    if anchor_id in (AnchorId.CSS, AnchorId.LT1_PACE_SWIM):
        if value <= 0:
            return ("--:--", "min/100m")
        return (clock_text(100.0 / value), "min/100m")
    if unit in ("W", "bpm"):
        return (f"{round(value)}", unit)
    return (f"{value:g}", unit)


_PACE_PER_KM = (AnchorId.THRESHOLD_PACE, AnchorId.CRITICAL_SPEED, AnchorId.LT1_PACE)
_PACE_PER_100M = (AnchorId.CSS, AnchorId.LT1_PACE_SWIM)


def format_change(anchor_id: AnchorId, value: float, fraction: float, unit: str) -> str:
    """A change of ``fraction`` of ``value``, in the unit the athlete reads the anchor in.

    A power or heart-rate anchor in W or bpm; a speed anchor as seconds of pace (per km on
    the run, per 100 m in the pool), never as m/s: the same fraction of speed is, to first
    order, that fraction of the pace. So a CSS of 1:25 /100 m and 1 % reads "0.9 s per 100 m".
    """
    if anchor_id in _PACE_PER_KM or anchor_id in _PACE_PER_100M:
        if value <= 0:
            return "--"
        per, label = (1000.0, "km") if anchor_id in _PACE_PER_KM else (100.0, "100 m")
        return f"{_amount(per / value * fraction)} s per {label}"
    return f"{_amount(abs(value) * fraction)} {unit}".rstrip()


def format_pace_change(anchor_id: AnchorId, from_value: float, to_value: float) -> str | None:
    """A speed anchor's change as seconds of pace, signed as a pace is ("-10 s per km" is faster),
    with the pace's own percentage beside it, so it reads in the unit of its bar
    (:func:`format_change`, E-S174). None for any other anchor, or a speed at or below zero."""
    if anchor_id not in _PACE_PER_KM and anchor_id not in _PACE_PER_100M:
        return None
    if from_value <= 0 or to_value <= 0:
        return None
    per, label = (1000.0, "km") if anchor_id in _PACE_PER_KM else (100.0, "100 m")
    before = per / from_value
    seconds = per / to_value - before
    sign = "-" if seconds < 0 else "+"
    return f"{sign}{_amount(abs(seconds))} s per {label} ({seconds / before * 100.0:+.1f} %)"


def _amount(x: float) -> str:
    """One decimal below 10, whole numbers above, no trailing ``.0``."""
    text = f"{x:.1f}" if abs(x) < 10 else f"{x:.0f}"
    return text[:-2] if text.endswith(".0") else text
