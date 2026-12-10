"""A swim's load: its full time times one constant. A heuristic (WORKLOG D146; E-S107).

The owner's rule: a swim's load is minutes times one rate, the pauses included, because a
load read from pace, CSS or RPE swung with whichever of them happened to be present. A
rough, stable number the fitness and fatigue curves can add, and no measure of how hard
the swim was: nothing that reads intensity (a label, a zone, a class) may read this load.

Every swim path takes :func:`swim_load`, on the seconds its own side holds: a Garmin
recording its clock (:func:`swim_clock_seconds`, unrounded, ``transformers/garmin.py``), a
self-report its logged minutes, or what its sets swam when it states no total and they
come to more (``transformers/manual.py``), a planned swim its planned minutes
(``analytics/forecast/estimator.py``). A leaf: every layer may import it.
"""

from __future__ import annotations

#: Training load per hour of a swim's full time, rests and pauses included (E-S107): a
#: chosen constant, not a measurement, at Friel's session RPE 4, read as 'somewhat hard' by
#: inference (E-S108).
SWIM_TSS_PER_HOUR = 50.0


#: A sanity bound on ``elapsedDuration``, not a cap on pauses: past half a day the field is
#: not a swim's clock but seconds handed over as milliseconds, or a watch left paused
#: overnight. The timer stands then.
SWIM_CLOCK_SANITY_SECONDS = 12 * 3600.0


def swim_clock_seconds(timer: float, elapsed: float | None) -> float:
    """A recorded swim's clock: the longer of its timer and its elapsed seconds, the latter
    only within :data:`SWIM_CLOCK_SANITY_SECONDS`. The load and the supersession rule read it,
    and so does every recording's end, of any sport (``analytics.activity_clock.activity_end``)."""
    # Written as "not within", so that a NaN fails it as an infinity does.
    if elapsed is None or not elapsed <= SWIM_CLOCK_SANITY_SECONDS:
        return timer
    return max(timer, float(elapsed))


def swim_load(seconds: float) -> float:
    """The load of a swim that lasted ``seconds``, to one decimal."""
    return round(seconds / 3600.0 * SWIM_TSS_PER_HOUR, 1)
