"""The work bouts of a session, and what its label is read from.

**Bouts.** A run's or ride's reps come from the best source the recording holds:

1. the watch's own steps (:class:`WatchStep`, WP15): every ``active`` step is a bout, whatever its
   length or intensity, because the watch said which stretch was which;
2. the laps the athlete pressed, and Zwift's one lap per step: each lap is a level, and the reps are
   the ones that stand above the laps around them;
3. the recorded output itself, cut into levels (:mod:`traen.transformers.rep_finder`).

2 and 3 read the same rule, contrast with recovery (``rep_finder.find_reps``), on power or speed and
never on heart rate, which lags the work by about a minute (E-S63). A session without reps is
``continuous`` and holds one bout, when it was held at one level or was mostly one effort;
``stochastic`` when it was neither steady nor regular (a hilly or stop-and-go ride); ``unread`` when
there was no output to read. A swim's bouts are its laps: a pool watch counts lengths and rest
reliably, and its per-second speed is the least trustworthy stream there is.

**The label's reading** (:class:`IntensityReading`) is separate for a run or ride: the seconds in each
intensity band of the stretches held at or above the lower boundary (:func:`_work_reading`), so a rep
the finder splits or joins never moves a session's label. The reps the athlete stated (steps, pressed
laps) are read instead, without the warm-up around them, unless they are incidental: four strides at
the end of an easy run (:data:`_STATED_SHARE`).
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from traen.intensity_domains import SCHEMA_FOR_STREAM, domain_bands
from traen.transformers import rep_finder
from traen.transformers.base import SplitResult
from traen.transformers.rep_finder import Level
from traen.transformers.threshold_resolver import ResolvedThresholds

_MAX_WARMUP_SECONDS = 1200  # Cap warmup/cooldown stripping at 20 minutes
#: A dip shorter than this breaks no stretch of the label's reading and no effort in it.
_MIN_RECOVERY_GAP = 30
_MIN_BOUT_DURATION = 5
_SUSTAINED_ABOVE_LOWER = 30  # seconds above the operational lower boundary
#: A set read off the stream has reps of about 30 s or more (the edges can be 5 s off), or is run or
#: ridden at the threshold or above: a stride or a sprint is short and hard, a 20 s surge at tempo is
#: traffic.
_SHORT_REP = 25
_SPRINT_MAX_DURATION = 15
_SPRINT_INTENSITY_FACTOR = 1.20
#: Stated reps are what the label reads when they fill this share of the session's timer time.
_STATED_SHARE = 0.10
#: A session without reps is one steady effort when this share of its work window's moving seconds
#: was held at levels no further than ``rep_finder.CONTRAST`` apart: D239's bar, at most a tenth
#: elsewhere.
_STEADY_SHARE = 0.90
#: An effort this long is what a session was about whatever was ridden around it: a 20 min test, less
#: what its edges can be off by (E-S261).
_LONG_EFFORT = 1080


#: The bands an effort is made of: the threshold band and everything above it.
_EFFORT_BANDS = frozenset({"near_threshold", "above_threshold", "sprint"})


@dataclass(frozen=True)
class Effort:
    """One unbroken effort inside a work bout: a stretch of samples in the threshold band
    or above it, which a dip shorter than ``_MIN_RECOVERY_GAP`` (the gap that ends a bout)
    does not break. ``seconds`` spans the effort from its first such sample to its last,
    dips included; ``above_threshold_seconds`` counts its samples in the band labelled
    vo2max.

    A measurement, like ``band_time``: the classifier decides what it means for the label
    (``domain_classifier.VO2MAX_MAX_EFFORT_MINUTES``). An effort is never longer than its
    bout, and the reps of an interval session are separate efforts even when their
    recoveries keep them one bout (a jog that holds heart rate above LT1).
    """

    seconds: int
    above_threshold_seconds: int


@dataclass
class WorkBout:
    """One work period. ``start_sec`` and ``end_sec`` bound it in the wall-clock stream;
    ``duration_seconds`` is its timer time: the seconds inside those bounds that are not
    pause-fill (a second without a reading still counts: the clock ran), or, for a bout
    read off a lap, the lap's own timer duration (BH-19). ``band_time`` holds its
    readings alone, so it can sum to less."""

    start_sec: int
    end_sec: int
    duration_seconds: int
    avg_intensity: float
    peak_intensity: float
    dominant_band: str
    band_time: dict[str, float] = field(default_factory=dict)
    # The lap's OWN distance, when this bout came from a lap. Bout distance is
    # otherwise integrated from the per-second speed stream, which for a pool
    # swim is the number least worth trusting — the watch counts lengths, and
    # that count is what the athlete sees and what the lap carries. Left None
    # for stream-derived bouts, where the integration is the only source there
    # is and is perfectly good.
    lap_distance_m: float | None = None
    #: The bout's efforts in the threshold band or above (:class:`Effort`), in order.
    #: The detector fills it; a bout built by hand has none.
    efforts: tuple[Effort, ...] = ()


#: The band reader's band for each label of the one intensity table
#: (:mod:`traen.intensity_domains`). ``easy`` is not a label: it is everything below
#: the lower boundary, whatever zone it falls in (see :func:`band_cuts`).
_BAND_FOR_LABEL: dict[str, str] = {
    "endurance": "endurance",
    "tempo": "tempo",
    "threshold": "near_threshold",
    "vo2max": "above_threshold",
    "sprint": "sprint",
}

#: A stream whose ``(sport, metric)`` no served zone system holds (a run power
#: stream, say — nothing produces one today) reads its sport's primary system.
_SPORT_DEFAULT_SCHEMA: dict[str, tuple[str, str]] = {
    "bike": ("bike", "power"),
    "run": ("run", "pace"),
    "swim": ("swim", "pace"),
}

_BANDS = ("easy", "endurance", "tempo", "near_threshold", "above_threshold", "sprint")


@dataclass(frozen=True)
class BandCuts:
    """The sport's band table in the stream's own units, built once per session.

    ``lower`` and ``upper`` are the resolved boundaries (absolute: watts, m/s or
    bpm; or relative, 1.0 = the anchor, for a rendered plan). ``cuts`` is the
    served zone system's bands as ``(upper fraction of the anchor, band)``, low to
    high, the open top as ``None``; adjacent zones with the same band are merged.
    """

    lower: float
    upper: float
    cuts: tuple[tuple[float | None, str], ...]


def band_cuts(thresholds: ResolvedThresholds, zones: list | None = None) -> BandCuts:
    """The band table for a session: the one intensity table
    (:mod:`traen.intensity_domains`) for the thresholds' sport and metric, over
    ``zones`` — the athlete's zone set for that system, or None for the sport's
    defaults (the served zone system, session stimulus W4a).

    Each zone's label becomes its band (:data:`_BAND_FOR_LABEL`); below
    ``thresholds.lower_boundary`` (an individual LT1 anchor, else its labelled
    proxy) a sample is ``easy`` whatever zone it is in.
    """
    key = SCHEMA_FOR_STREAM.get((thresholds.sport, thresholds.metric)) or _SPORT_DEFAULT_SCHEMA[thresholds.sport]
    bands = domain_bands(key, {key: zones} if zones else None)
    cuts: list[tuple[float | None, str]] = []
    for band in bands:
        name = _BAND_FOR_LABEL[band.label]
        if cuts and cuts[-1][1] == name:
            cuts[-1] = (band.upper, name)
        else:
            cuts.append((band.upper, name))
    return BandCuts(lower=thresholds.lower_boundary, upper=thresholds.upper_boundary, cuts=tuple(cuts))


@dataclass(frozen=True)
class WatchStep:
    """One of the watch's own steps, placed on the detector's stream: ``[start_sec, end_sec)``
    in the wall-clock stream (pause-fill included), ``duration_seconds`` the step's own timer
    time and ``distance_m`` its own distance, both as the watch summarised them. The auto-laps
    inside one step are inside its bounds: a step is one bout however many laps the watch cut
    it into.

    ``kind`` is FIT's ``interval_*`` split type without the prefix
    (``fit_parser.STEP_SPLIT_TYPES``): ``active`` is work; ``recovery`` and ``rest`` are the
    recoveries between work; ``warmup``, ``cooldown`` and ``other`` are themselves."""

    kind: Literal["warmup", "active", "recovery", "rest", "cooldown", "other"]
    start_sec: int
    end_sec: int
    duration_seconds: int
    distance_m: float | None = None


@dataclass(frozen=True)
class IntensityReading:
    """What the session label reads: ``seconds`` of work, the seconds in each band, and the efforts
    in the threshold band or above."""

    seconds: int
    band_seconds: dict[str, float]
    efforts: tuple[Effort, ...]


@dataclass(frozen=True)
class Output:
    """A recording's own output per second of the stream: ``values`` in watts or m/s (a run's level
    speed, ``rep_finder.level_speed``), None where the second has no reading and 0 while the
    athlete had paused."""

    values: Sequence[float | None]
    metric: Literal["power", "speed"]


@dataclass
class BoutDetectorResult:
    work_bouts: list[WorkBout]
    structure: str
    warmup_seconds: int = 0
    cooldown_seconds: int = 0
    lower_boundary_basis: str | None = None
    lower_boundary_source: str | None = None
    upper_boundary_source: str | None = None
    #: The watch's own steps the bouts came from, in order; empty for bouts from any other source.
    watch_steps: list[WatchStep] = field(default_factory=list)
    #: What the label reads; None: the bouts' own (:meth:`label_reading`).
    reading: IntensityReading | None = None

    def work_window(self, n: int) -> tuple[int, int]:
        """The work portion, warm-up and cool-down stripped, as ``[start, end)`` over a stream of
        ``n`` seconds (the detector's own stream, pause-fill included): what decoupling, the
        efficiency reading and the work portion's intensity are all read over."""
        start = min(max(self.warmup_seconds, 0), n)
        return start, max(start, n - max(self.cooldown_seconds, 0))

    def label_reading(self) -> IntensityReading:
        """:attr:`reading`, or the work bouts' own for a result that names none."""
        return self.reading or _bouts_reading(self.work_bouts)


def detect_bouts(
    stream: list[int | float],
    thresholds: ResolvedThresholds,
    *,
    output: Output | None = None,
    pressed: Sequence[SplitResult] = (),
    steps: Sequence[WatchStep] = (),
    zones: list | None = None,
    paused: list[bool] | None = None,
    observed: list[bool] | None = None,
) -> BoutDetectorResult:
    """A recorded run's or ride's bouts, from the best source it holds (the module docstring).

    ``stream`` is one value per wall-clock second on the thresholds' metric: it bands every bout
    and makes the label's reading. ``output`` is what the reps are read on: the recorded power or
    speed, which can be there on a day whose only threshold was a heart rate. ``pressed`` are the
    parts the pressed laps cut (``session_parts.parts_from_pressed_laps``), each with its stream
    offset; ``steps`` the watch's steps. ``zones`` is the athlete's zone set for the thresholds'
    sport and metric, None for the sport's defaults (:func:`band_cuts`).

    Two masks, each as long as the stream, say what its zeros are: ``paused`` marks the pause-fill,
    ``observed`` the seconds that hold a reading. Inside a bout neither a paused second nor one
    without a reading is an intensity sample; a paused one is no timer time either, so it leaves
    ``duration_seconds`` (BH-46). Without the masks every value is a reading.
    """
    for name, mask in (("paused", paused), ("observed", observed), ("output", output and output.values)):
        if mask is not None and len(mask) != len(stream):
            raise ValueError(f"{name} has {len(mask)} values for a stream of {len(stream)}")
    n = len(stream)
    masks = _Masks(paused=paused, observed=observed)
    cuts = band_cuts(thresholds, zones)
    unit = rep_finder.typical_output(output.values, output.metric) if output is not None else 0.0
    floor = rep_finder.moving_floor(unit, output.metric) if output is not None else 0.0
    least: float | None = None
    levels: list[Level] = []
    lap_reps: list[Level] = []
    reps: list[Level] = []
    if output is not None and unit > 0:
        least = _tempo_line(cuts) if thresholds.metric == output.metric else None
        levels = rep_finder.stream_levels(output.values, unit)
        found = rep_finder.find_reps(levels, unit, output.metric, least)
        lap_reps = _lap_reps(pressed, found, output, unit, least, masks, n)
        for group in rep_finder.rep_sets(found):
            hard = least is not None and statistics.median(rep.mean for rep in group) >= cuts.upper
            if hard or statistics.median(rep.seconds for rep in group) >= _SHORT_REP:
                reps += group

    result = BoutDetectorResult(
        work_bouts=[], structure="continuous", watch_steps=list(steps),
        lower_boundary_basis=thresholds.lower_basis,
        lower_boundary_source=thresholds.lower_source,
        upper_boundary_source=thresholds.upper_source,
    )
    step_bouts = _step_bouts(stream, steps, cuts, masks)
    start, end = _work_window(stream, cuts, masks)
    stated: list[WorkBout] = []
    if _repeats_work(steps):
        stated = step_bouts
    elif lap_reps:
        stated = [_lap_bout(stream, r, pressed, cuts, masks) for r in lap_reps]
    bouts = stated
    if not bouts and (
        _repeats(reps, levels, floor)
        or least is not None and _hard_efforts(reps, levels, floor, cuts) and not _steady(levels, 0, n, floor)
    ):
        bouts = [_create_bout(stream, r.start, r.end, cuts, masks) for r in reps]
    if stated and sum(bout.duration_seconds for bout in bouts) >= _STATED_SHARE * sum(map(masks.is_timer, range(n))):
        result.reading = _bouts_reading(bouts)
    else:
        result.reading = _work_reading(stream, start, end, cuts, masks)
    if bouts:
        result.structure = _named(bouts, cuts.upper)
    else:
        if not levels:
            result.structure = "unread"
        elif not _steady(levels, start, end, floor):
            effort = _main_effort(reps, levels, start, end, floor)
            if effort is not None:
                start, end = effort.start, effort.end
            else:
                result.structure = "stochastic"
        first, last = _readings_span(start, end, masks)
        bouts = [_create_bout(stream, first, last, cuts, masks)] if last > first else []
    result.warmup_seconds, result.cooldown_seconds = start, n - end
    result.work_bouts = step_bouts if steps else bouts
    return result


def bouts_from_typed_laps(
    stream: list[int | float],
    thresholds: ResolvedThresholds,
    laps: Sequence[SplitResult],
    zones: list | None = None,
    *,
    paused: list[bool] | None = None,
    observed: list[bool] | None = None,
) -> BoutDetectorResult:
    """One bout per lap typed ``work``: a swim's laps, a rendered plan's steps, and the pressed laps
    of a session with no output to read (their types come from the heart-rate zones). The label reads
    those bouts, and the stream of a run or ride whose laps name no work.

    A lap is placed by its stream offset when every lap has one (a paused session's stream is wall
    clock while the laps are timer time), else by the laps before it. Its bout keeps the lap's own
    duration and distance: dividing a lap's distance by its wall-clock window read a paused rep long
    and slow (BH-19)."""
    masks = _Masks(paused=paused, observed=observed)
    cuts = band_cuts(thresholds, zones)
    n = len(stream)
    placed = bool(laps) and all(lap.stream_offset_s is not None for lap in laps)
    bouts: list[WorkBout] = []
    edges = {"warmup": 0, "cooldown": 0}
    offset = 0
    for i, lap in enumerate(laps):
        if placed:
            start, end = lap.stream_offset_s, laps[i + 1].stream_offset_s if i + 1 < len(laps) else n
        else:
            start, end = offset, offset + lap.duration_seconds
            offset = end
        start, end = min(max(start, 0), n), min(max(end, 0), n)
        if lap.split_type in edges:
            edges[lap.split_type] += max(0, end - start) if placed else lap.duration_seconds
        elif lap.split_type == "work" and end > start:
            bout = _create_bout(stream, start, end, cuts, masks)
            if lap.duration_seconds > 0:
                bout.duration_seconds = lap.duration_seconds
            bout.lap_distance_m = lap.distance_meters
            if bout.duration_seconds >= _MIN_BOUT_DURATION:
                bouts.append(bout)
    return BoutDetectorResult(
        work_bouts=bouts,
        structure=_named(bouts, cuts.upper) if _recovers(bouts) else "continuous",
        warmup_seconds=edges["warmup"],
        cooldown_seconds=edges["cooldown"],
        lower_boundary_basis=thresholds.lower_basis,
        lower_boundary_source=thresholds.lower_source,
        upper_boundary_source=thresholds.upper_source,
        reading=None if bouts or thresholds.sport == "swim"
        else _work_reading(stream, *_work_window(stream, cuts, masks), cuts, masks),
    )


def _tempo_line(cuts: BandCuts) -> float:
    """The output the tempo band starts at: the least a rep is run or ridden at."""
    below = [top for top, band in cuts.cuts if band == "endurance" and top is not None]
    return max(below) * cuts.upper if below else cuts.lower


def _lap_reps(
    laps: Sequence[SplitResult], found: Sequence[Level], output: Output, unit: float, least: float | None,
    masks: _Masks, n: int,
) -> list[Level]:
    """The reps the pressed laps state, each part one level: the mean of the output recorded on its
    timer (a pause inside a rep takes nothing from it), 0 for a part the athlete stood through. None
    when they hold two or more of the reps the stream shows (``found``) each: a lap pressed once a
    rep holds the rest too, and says nothing about where the rep ended."""
    if any(lap.stream_offset_s is None for lap in laps):
        return []
    starts = [min(max(lap.stream_offset_s, 0), n) for lap in laps]
    levels = []
    for start, end in zip(starts, [*starts[1:], n]):
        timer = [i for i in range(start, end) if masks.is_timer(i)]
        values = [output.values[i] for i in timer if output.values[i] is not None]
        if values or not timer:
            levels.append(Level(start, end, statistics.fmean(values) if values else 0.0, len(values) or end - start))
    reps = rep_finder.find_reps(levels, unit, output.metric, least)
    inside = sum(rep.start <= (x.start + x.end) // 2 < rep.end for x in found for rep in reps)
    return reps if len(reps) >= 2 and inside < 2 * len(reps) else []


def _lap_bout(stream, rep: Level, laps: Sequence[SplitResult], cuts: BandCuts, masks: _Masks) -> WorkBout:
    """The bout of a rep read off the laps: their own duration and distance, summed (BH-19)."""
    bout = _create_bout(stream, rep.start, rep.end, cuts, masks)
    inside = [lap for lap in laps if rep.start <= lap.stream_offset_s < rep.end]
    bout.duration_seconds = sum(lap.duration_seconds for lap in inside) or bout.duration_seconds
    distances = [lap.distance_meters for lap in inside]
    bout.lap_distance_m = sum(distances) if all(d is not None for d in distances) else None
    return bout


def _repeats_work(steps: Sequence[WatchStep]) -> bool:
    """The workout repeats work: two active steps with a recovery or rest step between them
    (E-S120). A lone active step, or a long run cut into active steps, is no interval session."""
    active = [i for i, step in enumerate(steps) if step.kind == "active"]
    return any(step.kind in ("recovery", "rest") for step in steps[active[0]:active[-1]]) if active else False


def _step_bouts(stream, steps: Sequence[WatchStep], cuts: BandCuts, masks: _Masks) -> list[WorkBout]:
    """One bout per ``active`` step over the step's bounds, its duration and distance the watch's
    own. Nothing is filtered by intensity or length: the watch said which stretch was which."""
    n = len(stream)
    bouts: list[WorkBout] = []
    for step in steps:
        start, end = min(max(step.start_sec, 0), n), min(max(step.end_sec, 0), n)
        if step.kind != "active" or end <= start:
            continue
        bout = _create_bout(stream, start, end, cuts, masks)
        if step.duration_seconds > 0:
            bout.duration_seconds = step.duration_seconds
        bout.lap_distance_m = step.distance_m
        bouts.append(bout)
    return bouts


def _moved_between(first: Level, second: Level, levels: Sequence[Level], floor: float) -> bool:
    """The athlete rode or ran for half the time between two reps: two halves of a tempo run either
    side of a standing stop are one effort (D163)."""
    between = [x for x in levels if first.end <= x.start and x.end <= second.start]
    return 2 * sum(x.seconds for x in between if x.mean >= floor) >= sum(x.seconds for x in between)


def _repeats(reps: Sequence[Level], levels: Sequence[Level], floor: float) -> bool:
    """Reps read off the stream alone are an interval session when they repeat: every one is in a set
    of three or more alike, or of two with movement between them; or most of them are in sets of three
    or more, or hold half the time there (a long block before six short reps is no reason to lose the
    six). A hilly ride's climbs do not repeat."""
    if not reps:
        return False
    sets = rep_finder.rep_sets(reps)
    if all(len(group) >= 3 or len(group) == 2 and _moved_between(*group, levels, floor) for group in sets):
        return True
    repeated = [rep for group in sets if len(group) >= 3 for rep in group]
    return 3 * len(repeated) >= 2 * len(reps) or 2 * sum(r.seconds for r in repeated) >= sum(r.seconds for r in reps)


def _hard_efforts(reps: Sequence[Level], levels: Sequence[Level], floor: float, cuts: BandCuts) -> bool:
    """Efforts that do not repeat are reps all the same when every one was in the threshold band or
    above: a ladder, a pyramid, a 5 min and a 20 min test."""
    line = max((top for top, band in cuts.cuts if band == "tempo" and top is not None), default=1.0) * cuts.upper
    return all(rep.mean >= line for rep in reps) and (
        len(reps) >= 3 or len(reps) == 2 and _moved_between(*reps, levels, floor)
    )


def _main_effort(reps: Sequence[Level], levels: Sequence[Level], start: int, end: int, floor: float) -> Level | None:
    """The one effort a session without a set was about: the longest, when it holds most of the work
    done and is :data:`_LONG_EFFORT` long, or half the work window, or all else was steady. A test in
    an easy hour is one; the longest of a hilly ride's climbs is none."""
    longest = max(reps, key=lambda rep: rep.seconds, default=None)
    if longest is None or 2 * longest.seconds < sum(rep.seconds for rep in reps):
        return None
    around = [x for x in levels if x.end <= longest.start or x.start >= longest.end]
    if longest.seconds >= _LONG_EFFORT or 2 * longest.seconds >= end - start or _steady(around, start, end, floor):
        return longest
    return None


def _steady(levels: Sequence[Level], start: int, end: int, floor: float) -> bool:
    """:data:`_STEADY_SHARE` of the window's moving seconds held at levels no further than
    ``rep_finder.CONTRAST`` apart. Stops count for nothing: a cafe stop leaves an endurance ride one
    effort. A run that steps up through three paces is not steady."""
    held = sorted(
        (x.mean, min(x.end, end) - max(x.start, start))
        for x in levels if x.mean >= floor and min(x.end, end) > max(x.start, start)
    )
    share = _STEADY_SHARE * sum(seconds for _, seconds in held)
    return not held or any(
        sum(seconds for mean, seconds in held if (1 - rep_finder.CONTRAST) * top < mean <= top) >= share
        for top, _ in held
    )


def _recovers(bouts: Sequence[WorkBout]) -> bool:
    """Two or more bouts with a recovery between some two of them (``rep_finder.least_recovery``). A
    pool lap can hold its rest, so a bout ends when its timer time does."""
    return any(
        later.start_sec - (earlier.start_sec + earlier.duration_seconds)
        >= rep_finder.least_recovery(earlier.duration_seconds, later.duration_seconds)
        for earlier, later in zip(bouts, bouts[1:])
    )


def _named(bouts: Sequence[WorkBout], upper: float) -> str:
    """An interval session's structure, named by the length of its main set: the reps alike in
    length that hold the most work, so four strides before 2 x 10 min do not make it short."""
    if not bouts:
        return "continuous"
    main: list[WorkBout] = []
    for bout in bouts:
        like = [b for b in bouts if max(b.duration_seconds, bout.duration_seconds)
                <= 1.5 * max(1, min(b.duration_seconds, bout.duration_seconds))]
        if sum(b.duration_seconds for b in like) > sum(b.duration_seconds for b in main):
            main = like
    seconds = statistics.fmean(b.duration_seconds for b in main)
    if seconds <= _SPRINT_MAX_DURATION and all(b.peak_intensity > upper * _SPRINT_INTENSITY_FACTOR for b in main):
        return "sprint_repeats"
    if seconds < _SHORT_REP:
        return "micro_intervals"
    return "short_intervals" if seconds <= 180 else "long_intervals"


def _bouts_reading(bouts: Sequence[WorkBout]) -> IntensityReading:
    """The label's reading of the work bouts alone."""
    band_seconds = dict.fromkeys(_BANDS, 0.0)
    for bout in bouts:
        for band, seconds in bout.band_time.items():
            band_seconds[band] = band_seconds.get(band, 0.0) + seconds
    return IntensityReading(
        seconds=sum(bout.duration_seconds for bout in bouts),
        band_seconds=band_seconds,
        efforts=tuple(effort for bout in bouts for effort in bout.efforts),
    )


def _work_reading(stream, start: int, end: int, cuts: BandCuts, masks: _Masks) -> IntensityReading:
    """What a run's or ride's label reads: its stretches at or above the lower boundary in the work
    window, a dip shorter than :data:`_MIN_RECOVERY_GAP` readings inside them (a pause counts, a second
    without a reading does not). A session that holds neither the lower boundary nor the anchor for
    :data:`_SUSTAINED_ABOVE_LOWER` seconds is one easy stretch, its traffic lights and all."""
    runs = [run for run in _crossing_runs(stream, cuts.lower, cuts.upper, masks) if start <= run[0] < end]
    spans: list[tuple[int, int]] = []
    if any(run[2] >= _SUSTAINED_ABOVE_LOWER for run in runs) or sum(run[3] for run in runs) >= _SUSTAINED_ABOVE_LOWER:
        for first, last, _, _ in runs:
            if spans and sum(not masks.is_unknown(i) for i in range(spans[-1][1], first)) < _MIN_RECOVERY_GAP:
                spans[-1] = (spans[-1][0], last)
            else:
                spans.append((first, last))
    bouts = [_create_bout(stream, first, last, cuts, masks) for first, last in spans or [(start, end)]]
    return _bouts_reading([bout for bout in bouts if bout.duration_seconds >= _MIN_BOUT_DURATION])


@dataclass(frozen=True)
class _Masks:
    """``detect_bouts``' two masks (its docstring says what each means); None = none given."""

    paused: list[bool] | None = None
    observed: list[bool] | None = None

    def is_timer(self, i: int) -> bool:
        """Second ``i`` is timer time: anything but pause-fill."""
        return self.paused is None or not self.paused[i]

    def is_sample(self, i: int) -> bool:
        """Second ``i`` holds an intensity reading: timer time with a value."""
        return self.is_timer(i) and (self.observed is None or self.observed[i])

    def is_unknown(self, i: int) -> bool:
        """Second ``i`` is timer time without a reading: the segmentation passes over it."""
        return self.observed is not None and not self.observed[i] and self.is_timer(i)


_NO_MASKS = _Masks()


def _crossing_runs(stream, lower, upper, masks: _Masks = _NO_MASKS) -> list[tuple[int, int, int, int]]:
    """Maximal runs of consecutive samples at/above the lower boundary, passing over the
    seconds without a reading (:meth:`_Masks.is_unknown`).

    One ``(start, end, seconds_at_or_above_lower, seconds_at_or_above_upper)`` per run,
    ``end`` exclusive (one past the run's last such sample), in stream order. Without an
    unknown second inside a run, ``seconds_at_or_above_lower == end - start``.
    """
    runs: list[tuple[int, int, int, int]] = []
    start: int | None = None
    last = at_or_above_lower = above_upper = 0
    for i, value in enumerate(stream):
        if masks.is_unknown(i):
            continue
        if value >= lower:
            if start is None:
                start, at_or_above_lower, above_upper = i, 0, 0
            at_or_above_lower += 1
            last = i
            if value >= upper:
                above_upper += 1
        elif start is not None:
            runs.append((start, last + 1, at_or_above_lower, above_upper))
            start = None
    if start is not None:
        runs.append((start, last + 1, at_or_above_lower, above_upper))
    return runs


def _is_work_crossing(run: tuple[int, int, int, int]) -> bool:
    """A crossing that begins (or ends) the work, as opposed to a spike.

    Sustained means ``_SUSTAINED_ABOVE_LOWER`` seconds at/above the lower
    boundary — the bar the one-easy-bout gate already applies to a whole
    session — or, for efforts too short to sustain anything (sprint reps,
    micro-intervals), at least ``_MIN_BOUT_DURATION`` seconds at/above the upper
    anchor, the smallest effort the segmentation itself keeps as a bout. A one-
    to three-second spike at second 3 satisfies neither, so it no longer ends a
    15-minute warm-up and feeds that warm-up into the work-portion intensity
    ratio (audit 2.15). Seconds without a reading inside the run count for neither.
    """
    _start, _end, at_or_above_lower, above_upper = run
    return at_or_above_lower >= _SUSTAINED_ABOVE_LOWER or above_upper >= _MIN_BOUT_DURATION


def _work_window(stream, cuts: BandCuts, masks: _Masks) -> tuple[int, int]:
    """``[start, end)`` of a session without reps, its warm-up and cool-down stripped: from the first
    work crossing (:func:`_is_work_crossing`) to the last, each only within
    :data:`_MAX_WARMUP_SECONDS` of its end of the session."""
    n = len(stream)
    crossings = [run for run in _crossing_runs(stream, cuts.lower, cuts.upper, masks) if _is_work_crossing(run)]
    start, end = 0, n
    if crossings and crossings[0][0] < _MAX_WARMUP_SECONDS:
        start = crossings[0][0]
    if crossings and crossings[-1][1] > max(start, n - _MAX_WARMUP_SECONDS):
        end = crossings[-1][1]
    return start, end


def _readings_span(start: int, end: int, masks: _Masks) -> tuple[int, int]:
    """``[start, end)`` narrowed to its first and last reading: a bout never begins or ends
    on seconds without one (:meth:`_Masks.is_unknown`). Unchanged without the masks."""
    while start < end and masks.is_unknown(start):
        start += 1
    while end > start and masks.is_unknown(end - 1):
        end -= 1
    return start, end


def classify_band(value, cuts: BandCuts) -> str:
    """One sample's band: ``easy`` below the lower boundary, else the band of the
    served zone its fraction of the anchor falls in (half-open, :func:`band_cuts`)."""
    if value < cuts.lower:
        return "easy"
    fraction = value / cuts.upper if cuts.upper > 0 else 0.0
    for top, band in cuts.cuts:
        if top is None or fraction < top:
            return band
    return cuts.cuts[-1][1]


def _create_bout(stream, start, end, cuts: BandCuts, masks: _Masks = _NO_MASKS):
    """The bout over ``stream[start:end]``: its ``duration_seconds`` the timer seconds in
    that span, its bands, mean and peak its readings alone — a pause-filled second or one
    without a reading is no sample of the effort (see :func:`detect_bouts`)."""
    upper = cuts.upper
    duration = sum(1 for i in range(start, end) if masks.is_timer(i))
    segment = [stream[i] for i in range(start, end) if masks.is_sample(i)]
    band_seconds = dict.fromkeys(_BANDS, 0)

    bands = [classify_band(val, cuts) for val in segment]
    for band in bands:
        band_seconds[band] += 1

    avg_intensity = sum(segment) / len(segment) if segment else 0
    peak_intensity = max(segment) if segment else 0

    # The structural sprint rule: a bout of at most 15 s peaking above 1.20 of the
    # anchor is a sprint, whatever its seconds' bands say.
    if duration <= _SPRINT_MAX_DURATION and peak_intensity > upper * _SPRINT_INTENSITY_FACTOR:
        dominant = "sprint"
        band_seconds = dict.fromkeys(_BANDS, 0)
        band_seconds["sprint"] = len(segment)
    else:
        dominant = max(_BANDS, key=lambda band: band_seconds[band])

    return WorkBout(
        start_sec=start,
        end_sec=end,
        duration_seconds=duration,
        avg_intensity=avg_intensity,
        peak_intensity=peak_intensity,
        dominant_band=dominant,
        band_time=band_seconds,
        efforts=_efforts(bands),
    )


def _efforts(bands: list[str]) -> tuple[Effort, ...]:
    """The unbroken efforts (:class:`Effort`) in a bout's per-second bands."""
    efforts: list[Effort] = []
    start: int | None = None
    last = 0
    above = 0
    for i, band in enumerate(bands):
        if band not in _EFFORT_BANDS:
            continue
        if start is not None and i - last - 1 >= _MIN_RECOVERY_GAP:
            efforts.append(Effort(seconds=last - start + 1, above_threshold_seconds=above))
            start = None
        if start is None:
            start, above = i, 0
        last = i
        if band == "above_threshold":
            above += 1
    if start is not None:
        efforts.append(Effort(seconds=last - start + 1, above_threshold_seconds=above))
    return tuple(efforts)
