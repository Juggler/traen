"""Session parts: where a run's or ride's structure is read from, said once.

A completed run or ride is cut into parts (warm-up, work, recovery, cool-down, or one
steady part) from the first source the recording holds:

1. **The watch's own steps** (:func:`parts_from_watch_steps`): the workout the athlete ran on
   the watch, one part per step (WP15). An ``active`` step is work however short (a 20 s
   stride), a ``recovery`` or ``rest`` step is recovery, and the auto-laps inside a step are
   inside its part.
2. **The laps the athlete pressed** (:func:`parts_from_pressed_laps`). A lap's trigger says how
   it ENDED: a part is a run of laps closed by a press (``manual``) or by the end of the
   session, and the auto-laps before it (``distance``, ``time``, ``position_*``, ``unknown``)
   merge into it. Each part is typed by the
   per-lap zone rule (``interval_detector.classify_splits``), so a pressed-lap interval
   session, and a Zwift or bike-computer workout that closes one manual lap per step, read as
   they did.
3. **Otherwise one steady part**: nothing in the file marks a structure, so none is claimed.
   The watch's auto-laps are distance or time markers, never reps.

The title (``title_generator.generate_title``) renders these parts, and on a stepped session
the stored lap labels take their step's kind (:func:`label_laps`). Before, both read the zone
rule's guess for every lap,
which near the first threshold flips with heart-rate drift alone, so an easy run with 1 km
auto-laps read as intervals and its strides went missing (survey finding H2, 2026-11-23). The
session label and the interval analysis do not read these parts: the bout detector keeps the
zone labels it was given, and :func:`label_laps` runs after it. So on a stepped run (whose step
laps the watch closes as ``manual``) the detector's lap path reads the zone labels, while the
stored laps carry the step kinds; nothing recomputes from the stored labels.

Without steps the stored lap labels stay the zone rule's: the threshold-test lap match
(``threshold_state.candidates``), the battery review and the benchmarks read ``work`` laps,
and a test run alone without a press is one ``work`` lap there (the design review, 2026-11-23).

Swims and multisport files are not cut here: a pool watch's laps are the athlete's intervals,
and a multisport file has no leg cut yet; both keep the title's lap path.

A cheap model labelling parts was weighed and not taken: the file states the structure, and a
model would re-guess it differently on every retransform (the design, 2026-11-23).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Literal

from pydantic import BaseModel, ConfigDict

from traen.clock_text import pace_per_km
from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.bout_detector import WatchStep

#: The lap trigger that is the athlete's own boundary. A Garmin watch also closes a workout
#: step's lap as ``manual`` (production census, 2026-11-23: the stepped runs are exactly the
#: ones mixing distance, manual and session_end laps), and Zwift closes one manual lap per step.
PRESSED = "manual"

#: The triggers that end a part: a press, and the end of a session, which in a file of one
#: session closes only its last lap.
_PART_ENDS = frozenset({PRESSED, "session_end"})

#: The sports cut here (the two the watch's steps serve).
PART_SPORTS = frozenset({SportType.RUN, SportType.BIKE})

#: A watch step's kind as a part's label. ``other`` (and any kind FIT may add) claims no work:
#: FIT gives it no training meaning (E-S122). An ``active`` step is work only beside a recovery
#: or another active step (:func:`parts_from_watch_steps`).
_STEP_LABEL = {
    "warmup": "warmup",
    "active": "work",
    "recovery": "recovery",
    "rest": "recovery",
    "cooldown": "cooldown",
}

#: The label of a part that claims no role: a lone active step, an ``other`` step.
_NO_ROLE = "unclassified"

#: The pressed parts' typing (``classify_splits`` keywords, the science pre-review of
#: 2026-11-23): a part is zoned however short when pace or power reads it, by heart rate only
#: from a minute (HR lags a short effort, E-S63), and heart rate calls work from Friel's Z3
#: (0.90 of LTHR, E-S119), the line the pace and power rules already draw.
_PART_MIN_S = 10
_PART_HR_MIN_S = 60
_PART_HR_LOW_UPPER = 0.90

Source = Literal["watch_steps", "pressed_laps", "steady"]


class SessionParts(BaseModel):
    """A session's parts and the source they came from (the module docstring's order).
    ``parts`` are :class:`SplitResult` rows with ``split_type`` set, so the title's renderer
    takes them as it took laps; a steady session has none."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    source: Source
    parts: tuple[SplitResult, ...] = ()
    #: Where the last watch step ends on the stream: a lap that starts after it (the athlete ran
    #: on once the workout ended) lies in no step and keeps its zone label.
    steps_end_s: int | None = None


def _mean(values: list[float]) -> int | None:
    return round(sum(values) / len(values)) if values else None


def parts_from_watch_steps(
    steps: list[WatchStep],
    *,
    power: list[float | None] | None = None,
    hr: list[float | None] | None = None,
) -> tuple[SplitResult, ...]:
    """One part per watch step, in order. Timer time and distance are the watch's own; the
    average power and heart rate are the readings over the step's window of the gap-filled
    stream (``power`` and ``hr``, one value per second, ``None`` where there is no reading or
    the timer was paused).

    An ``active`` step is work when the workout repeats work: it has another active step or a
    recovery or rest step (an interval session is repeated bouts with recovery between them,
    E-S120). A lone active step between a warm-up and a cool-down claims no role, so a stepped
    easy run is titled as a steady one."""
    kinds = [step.kind for step in steps]
    repeats_work = kinds.count("active") >= 2 or ("active" in kinds and ({"recovery", "rest"} & set(kinds)))
    parts: list[SplitResult] = []
    for order, step in enumerate(steps):
        label = _STEP_LABEL.get(step.kind, _NO_ROLE)
        if label == "work" and not repeats_work:
            label = _NO_ROLE
        window = slice(step.start_sec, step.end_sec)
        watts = [v for v in (power or [])[window] if v is not None]  # a coast's 0 W counts (BH-02)
        beats = [v for v in (hr or [])[window] if v is not None and v > 0]
        parts.append(SplitResult(
            split_order=order,
            duration_seconds=step.duration_seconds,
            distance_meters=step.distance_m,
            avg_pace=pace_per_km(step.duration_seconds, step.distance_m),
            avg_power=_mean(watts),
            avg_hr=_mean(beats),
            split_type=label,
            lap_trigger=PRESSED,
            stream_offset_s=step.start_sec,
        ))
    return tuple(parts)


def _merge(laps: list[SplitResult], order: int) -> SplitResult:
    """One part from the laps that make it: timer time and distance summed, power and heart
    rate weighted by timer time, pace recomputed from the sums."""
    if len(laps) == 1:
        return replace(laps[0], split_order=order, split_type=None, dominant_zone=None)
    seconds = sum(lap.duration_seconds for lap in laps)
    distances = [lap.distance_meters for lap in laps]
    metres = sum(distances) if all(d is not None for d in distances) else None

    def weighted(field: str) -> int | None:
        pairs = [(getattr(lap, field), lap.duration_seconds) for lap in laps if getattr(lap, field) is not None]
        total = sum(w for _, w in pairs)
        return round(sum(v * w for v, w in pairs) / total) if total > 0 else None

    return SplitResult(
        split_order=order,
        duration_seconds=seconds,
        distance_meters=metres,
        avg_hr=weighted("avg_hr"),
        max_hr=max((lap.max_hr for lap in laps if lap.max_hr is not None), default=None),
        avg_power=weighted("avg_power"),
        avg_cadence=weighted("avg_cadence"),
        avg_pace=pace_per_km(seconds, metres) if laps[0].avg_pace is not None else None,
        lap_trigger=laps[-1].lap_trigger,
        stream_offset_s=laps[0].stream_offset_s,
    )


def parts_from_pressed_laps(laps: list[SplitResult]) -> tuple[SplitResult, ...] | None:
    """The athlete's parts: each run of laps up to and including a pressed lap (or the last
    lap) merged into one, in order, untyped. None when no lap but the last was pressed, so the
    laps mark no structure."""
    if not any(lap.lap_trigger == PRESSED for lap in laps[:-1]):
        return None
    parts: list[SplitResult] = []
    pending: list[SplitResult] = []
    for i, lap in enumerate(laps):
        pending.append(lap)
        if lap.lap_trigger in _PART_ENDS or i == len(laps) - 1:
            parts.append(_merge(pending, len(parts)))
            pending = []
    return tuple(parts)


def session_parts(
    sport_type: SportType,
    laps: list[SplitResult],
    steps: list[WatchStep],
    zone_sets: list,
    *,
    power: list[float | None] | None = None,
    hr: list[float | None] | None = None,
) -> SessionParts | None:
    """A run's or ride's parts from the first source it holds (the module docstring). The
    pressed-lap parts are typed by ``classify_splits`` against ``zone_sets``; ``laps`` are not
    changed. None when, with no steps, a lap does not say how it ended (laps cut from the
    stream for a file without laps): the structure is then unknown, not absent, and the title
    keeps its lap path."""
    from traen.transformers.interval_detector import classify_splits

    if steps:
        return SessionParts(source="watch_steps", parts=parts_from_watch_steps(steps, power=power, hr=hr),
                            steps_end_s=steps[-1].end_sec)
    if any(lap.lap_trigger is None for lap in laps):
        return None
    pressed = parts_from_pressed_laps(laps)
    if pressed is not None:
        typed = classify_splits(
            list(pressed), sport_type=sport_type, zone_sets=zone_sets,
            min_duration=_PART_MIN_S, hr_min_duration=_PART_HR_MIN_S, hr_low_upper=_PART_HR_LOW_UPPER,
        )
        return SessionParts(source="pressed_laps", parts=tuple(typed))
    return SessionParts(source="steady")


def label_laps(laps: list[SplitResult], parts: SessionParts | None) -> None:
    """On a stepped session, set each lap's ``split_type`` to the kind of the step its start
    lies in, so the lap table agrees with the title: a stride lap is work however short, an
    auto-lap inside the warm-up step is warm-up. Any other session keeps the zone rule's labels
    (the module docstring says why). Run after the bout detector, which reads the zone labels."""
    if parts is None or parts.source != "watch_steps":
        return
    # A part that claims no role (a lone active step) leaves its laps the zone rule's labels: a
    # threshold test run as one active step keeps its work lap for the test's lap match.
    bounds = [(p.stream_offset_s or 0, None if p.split_type == _NO_ROLE else p.split_type) for p in parts.parts]
    for lap in laps:
        start = lap.stream_offset_s
        if start is None or (parts.steps_end_s is not None and start >= parts.steps_end_s):
            continue
        label = None
        for part_start, part_label in bounds:
            if part_start <= start + 1:  # a lap starts on its step's second, give or take one
                label = part_label
        if label is not None:
            lap.split_type = label
