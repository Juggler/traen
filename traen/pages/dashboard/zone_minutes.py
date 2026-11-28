"""Time in zone, folded into easy / moderate / hard — the Stats intensity view's arithmetic.

This was the dose model's (``traen.analytics.dose``, gap 3, ``b5ff3d60:wiki/history/improvement-pipeline/``); the
dose went with the owner's system report in the 2026-10 cleanup and these two pieces
came here, next to their one reader, ``traen.pages.dashboard.intensity``.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

_CFG = ConfigDict(extra="forbid")


class IntensityShare(BaseModel):
    """Time split into easy / moderate / hard, on ONE zone basis.

    The three bands are the three-zone model's domains, read off the plan audit's
    table (``traen.analytics.intensity_bands``): easy below the first threshold
    (Z1-Z2), moderate between the thresholds — tempo and threshold work, Z3-Z4 —
    and hard above the second (Z5 / Z5a up). "Hard" is time above threshold, not
    a count of hard sessions.

    Shares are fractions of ``classified_minutes``, so they sum to 1 whenever
    anything was classified. ``unclassified_minutes`` holds zone keys the band
    vocabulary does not recognise — counted, never folded into hard, because
    calling an unknown key hard would overstate the intensity of the window.
    """

    model_config = _CFG

    basis: str  # "hr" | "power"
    classified_minutes: float
    unclassified_minutes: float
    easy: float
    moderate: float
    hard: float
    #: Sessions that contributed any minutes on this basis — the denominator a
    #: reader needs before treating the split as describing the window.
    sessions: int


def intensity_share(
    zone_minutes: dict[str, float], *, basis: str, sessions: int, band_of
) -> IntensityShare | None:
    """Zone minutes folded into easy/moderate/hard on ``band_of``; an unknown zone
    key is unclassified, never hard."""
    if not zone_minutes or not sessions:
        return None
    classified = {"easy": 0.0, "moderate": 0.0, "hard": 0.0}
    unclassified = 0.0
    for zone, minutes in zone_minutes.items():
        band = band_of(zone)
        if band is None:
            unclassified += minutes
        else:
            classified[band] += minutes
    total = sum(classified.values())
    if not total and not unclassified:
        return None
    return IntensityShare(
        basis=basis,
        classified_minutes=round(total, 1),
        unclassified_minutes=round(unclassified, 1),
        easy=round(classified["easy"] / total, 4) if total else 0.0,
        moderate=round(classified["moderate"] / total, 4) if total else 0.0,
        hard=round(classified["hard"] / total, 4) if total else 0.0,
        sessions=sessions,
    )


def accumulate_zone_minutes(target: dict[str, float], source: dict | None) -> float:
    """Add a session's zone minutes into a running total. Returns minutes added.

    The MINUTES matter, not merely whether there were any: a two-hour ride with
    ten minutes of zone data describes ten minutes of intensity, not two hours.
    Crediting the session's whole duration is how a mostly-unknown window reports
    full coverage.
    """
    if not isinstance(source, dict):
        return 0.0
    added = 0.0
    for zone, minutes in source.items():
        if isinstance(minutes, (int, float)) and minutes:
            target[zone] = target.get(zone, 0.0) + float(minutes)
            added += float(minutes)
    return added
