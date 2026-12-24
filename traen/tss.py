"""The TSS formula: a training load from a duration and an intensity factor. A leaf: every layer may import it.

``hours × IF^exponent × 100``: one hour at threshold (IF 1) is 100. The exponent is 2 for power,
pace and an RPE's intensity, and ``SWIM_LOAD_EXPONENT`` (3) for a swim's pace against CSS
(E-S01), which only weighs a swim's pace: a swim's load is the flat rate (``traen/swim_load.py``).
Every executed scorer (the Garmin and manual transformers, the swim report's pace reading, the
overview's fixed yardstick) and the planned forecast (``analytics/forecast/estimator.py``) take
it here, so a planned bout and the recording that executes it score on one formula. A caller
rounds; the heart-rate load is another formula (``transformers/garmin.py``).

Here too, for the same reason, the per-hour rates a session scores when nothing better reads
it (:data:`DURATION_FALLBACK_TSS_PER_HOUR`): the Garmin transform's last rung, the planned
strength and "other" load, and a self-report with no load or RPE all read them.
"""

from __future__ import annotations

from traen.enums import SportType


def tss(hours: float, intensity: float, exponent: int = 2) -> float:
    """The load of ``hours`` at intensity factor ``intensity``, unrounded."""
    return hours * intensity**exponent * 100.0


def curve_load(seconds: float, weighted_power: float, ftp: float) -> float:
    """A ride's load on the FTP its power curve settled for the day, as stored (WORKLOG D311): one formula for its two
    writers, the transform and ``traen.sync.settled_loads``."""
    return round(tss(seconds / 3600, weighted_power / ftp), 1)


#: The load per hour of a session nothing better scores: the Garmin transform's duration
#: fallback (``transformers/garmin.py``, the load ladder's last rung).
DURATION_FALLBACK_TSS_PER_HOUR: dict[SportType, float] = {
    # No swim: its one rate is a rule, never a fallback (`traen/swim_load.py`).
    SportType.RUN: tss(1.0, 0.72),
    SportType.BIKE: tss(1.0, 0.65),
    # Strength and "other" have no source (E-S94, a heuristic): kept because a recording
    # carries no strength intensity and its sets are deliberately unscored. The planned
    # load reads these same two rates (`resolve_strength_tss`, the forecast's coarse
    # branch) and so does a self-report with no load or RPE (`manual.DEFAULT_TSS_PER_HOUR`),
    # so a session scores alike planned, recorded, logged or ticked.
    SportType.STRENGTH: 30.0,
    SportType.OTHER: 15.0,
}
