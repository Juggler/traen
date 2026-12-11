"""Bout detector — Layer 2 of the session intent pipeline.

Isolates key work periods from per-second streams, strips warmup/cooldown/
recovery valleys, and classifies session structure. On a power or speed stream, two bouts are two
reps only by :func:`_two_bouts_are_reps` (D163), and three or more that never reach tempo are one
continuous aerobic effort (:func:`_one_aerobic_effort`, D239); a heart-rate stream keeps the
structure its bouts give.

The watch's own steps (WP15, :func:`bouts_from_watch_steps`) are the other source of bouts:
when a recording carries them, its interval analysis is built on them, not on this
detector's guess. The session label keeps :func:`detect_bouts`: it reads the band minutes of
sustained work, and on an easy run with strides the steps would leave it the strides alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from traen.enums import SportType
from traen.intensity_domains import SCHEMA_FOR_STREAM, domain_bands
from traen.transformers.base import SplitResult
from traen.transformers.threshold_resolver import ResolvedThresholds

_MAX_WARMUP_SECONDS = 1200  # Cap warmup/cooldown stripping at 20 minutes
_MIN_RECOVERY_GAP = 30
_MIN_BOUT_DURATION = 5
_SUSTAINED_ABOVE_LOWER = 30  # seconds above the operational lower boundary
_SPRINT_MAX_DURATION = 15
_SPRINT_INTENSITY_FACTOR = 1.20
_STOCHASTIC_CV_THRESHOLD = 0.7  # was 0.6
_MIN_BOUTS_FOR_STOCHASTIC = 7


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


@dataclass
class BoutDetectorResult:
    work_bouts: list[WorkBout]
    structure: str
    warmup_seconds: int = 0
    cooldown_seconds: int = 0
    lower_boundary_basis: str | None = None
    lower_boundary_source: str | None = None
    upper_boundary_source: str | None = None
    #: The watch's own steps the bouts came from (:func:`bouts_from_watch_steps`), in order;
    #: empty for bouts this detector found (:func:`detect_bouts`).
    watch_steps: list[WatchStep] = field(default_factory=list)

    def work_window(self, n: int) -> tuple[int, int]:
        """The work portion, warm-up and cool-down stripped, as ``[start, end)`` over a stream of
        ``n`` seconds (the detector's own stream, pause-fill included): what decoupling, the
        efficiency reading and the work portion's intensity are all read over."""
        start = min(max(self.warmup_seconds, 0), n)
        return start, max(start, n - max(self.cooldown_seconds, 0))


def detect_bouts(
    stream: list[int | float],
    thresholds: ResolvedThresholds,
    splits: list[SplitResult] | None = None,
    sport_type: SportType | None = None,
    zones: list | None = None,
    *,
    paused: list[bool] | None = None,
    observed: list[bool] | None = None,
    grade: list[float | None] | None = None,
) -> BoutDetectorResult:
    """Work bouts for one session, from the laps when they can be trusted and
    from the per-second stream otherwise.

    Each second of a bout is banded by the sport's one intensity table
    (:func:`band_cuts`); ``zones`` is the athlete's zone set for the thresholds'
    sport and metric, or None for the sport's default zones.

    ``grade`` is the run's grade in percent per second of the stream (the stored ``grade``
    channel, ``stream_builder.derive_grade``, spread over its bins), None where it has no
    value; only the aerobic merge reads it, and only on a run (:func:`_one_aerobic_effort`).
    Without it a run keeps the structure its bouts give.

    The stream is positional (one value per wall-clock second, a gap written as 0), and
    two masks, each as long as the stream, say what its zeros are:

    - ``paused`` marks the pause-filled seconds (``FitRecord.is_pause``). Inside a bout
      they are no intensity sample and no timer time, so its bands, mean and peak read
      its recorded seconds and its ``duration_seconds`` leaves them out; a pause inside a
      rep used to add easy seconds to it (BH-46, in part). They still count toward the
      recovery that ends a bout, as a standing stop's seconds do: the athlete stopped,
      so a paused standing rest still separates two reps (``TestPausedSession``).
    - ``observed`` marks the seconds that hold a reading. A second with none that is not
      a pause — a strap or power-meter dropout, or a hole the watch never filled (WP1's
      missing sample) — is unknown: no intensity sample, and no evidence of rest either.
      The segmentation passes over it, so a dropout neither ends a bout nor begins one.
      Inside a bout it still counts in ``duration_seconds``, because the timer ran; a
      bout read off the stream begins and ends on a reading, so the unread seconds at its
      edges stay out of it (a lap's bout keeps the lap's bounds).

    Without the masks every value is a reading, as for a rendered plan.

    **Swimming always uses the laps**, whatever triggered them. Everywhere else
    the stream is the better signal and a lap is a hint; in the water that is
    inverted. A watch counts lengths and rest reliably — the athlete's own
    intervals — while per-second swim speed is the least trustworthy stream this
    app ingests, which is the premise the manual swim-report feature exists on.
    Requiring ``lap_trigger == "manual"`` before believing the laps meant a pool
    swim whose laps were perfectly correct still had its structure guessed from
    that stream: a CSS test's 400 m and 200 m maximal efforts, each its own lap,
    never became bouts at all, so the session read as unmatched against a plan
    it had executed exactly.
    """
    def with_boundary_provenance(result: BoutDetectorResult) -> BoutDetectorResult:
        result.lower_boundary_basis = thresholds.lower_basis
        result.lower_boundary_source = thresholds.lower_source
        result.upper_boundary_source = thresholds.upper_source
        return result

    if not stream:
        return with_boundary_provenance(
            BoutDetectorResult(work_bouts=[], structure="continuous")
        )

    for name, mask in (("paused", paused), ("observed", observed), ("grade", grade)):
        if mask is not None and len(mask) != len(stream):
            raise ValueError(f"{name} has {len(mask)} values for a stream of {len(stream)}")
    masks = _Masks(paused=paused, observed=observed)

    cuts = band_cuts(thresholds, zones)
    # Two bouts become two reps only on an output stream (power, speed): on heart rate a
    # low-reading artefact could make the "recovery" that sets the structure, and the structure
    # gates the estimate that corrects that artefact (``_two_bouts_are_reps``). The aerobic merge
    # reads output streams only too (``_one_aerobic_effort``).
    output = thresholds.metric in ("power", "speed")
    terrain = _Terrain(sport=thresholds.sport, grade=grade)

    is_swim = sport_type == SportType.SWIM
    has_typed_splits = bool(splits) and any(s.split_type for s in splits)
    has_manual = bool(splits) and any(s.lap_trigger == "manual" and s.split_type for s in splits)

    if has_typed_splits and (is_swim or has_manual):
        result = _detect_from_manual_splits(stream, splits, cuts, masks, output=output and not is_swim)
        # Falling back to the stream is right when laps merely failed to
        # describe the session — but for a swim it would reinstate exactly the
        # signal this branch exists to avoid. A swim whose laps yield no work
        # is a continuous swim, and saying so is better than inventing structure
        # out of the least reliable stream we hold.
        if not result.work_bouts and not is_swim:
            result = _detect_from_stream(stream, cuts, masks, output=output, terrain=terrain)
        return with_boundary_provenance(result)

    return with_boundary_provenance(_detect_from_stream(stream, cuts, masks, output=output, terrain=terrain))


def bouts_from_watch_steps(
    stream: list[int | float],
    thresholds: ResolvedThresholds,
    steps: list[WatchStep],
    zones: list | None = None,
    *,
    paused: list[bool] | None = None,
    observed: list[bool] | None = None,
) -> BoutDetectorResult:
    """The work bouts the watch's own steps state (WP15): one bout per ``active`` step, whatever
    its length, over that step's bounds, its duration the step's own timer time and its distance
    the step's own distance, as a lap bout takes its lap's. ``recovery`` and ``rest`` steps are the
    recoveries between bouts, ``warmup`` and ``cooldown`` steps are the warm-up and cool-down
    (their seconds on the stream are ``warmup_seconds`` / ``cooldown_seconds``), and an ``other``
    step is none of these. Nothing is filtered by intensity or length: the watch said which
    stretch was which.

    The bouts' bands, mean and peak read the stream as :func:`detect_bouts`' do (``paused`` and
    ``observed`` mean what they mean there), and ``watch_steps`` carries the steps on, so the
    interval analysis can store every one of them.
    """
    for name, mask in (("paused", paused), ("observed", observed)):
        if mask is not None and len(mask) != len(stream):
            raise ValueError(f"{name} has {len(mask)} values for a stream of {len(stream)}")
    masks = _Masks(paused=paused, observed=observed)
    cuts = band_cuts(thresholds, zones)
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
    return BoutDetectorResult(
        work_bouts=bouts,
        structure=_classify_structure(bouts, cuts.upper),
        warmup_seconds=sum(max(0, s.end_sec - s.start_sec) for s in steps if s.kind == "warmup"),
        cooldown_seconds=sum(max(0, s.end_sec - s.start_sec) for s in steps if s.kind == "cooldown"),
        lower_boundary_basis=thresholds.lower_basis,
        lower_boundary_source=thresholds.lower_source,
        upper_boundary_source=thresholds.upper_source,
        watch_steps=list(steps),
    )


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


@dataclass(frozen=True)
class _Terrain:
    """What the aerobic merge needs beside the stream: the thresholds' sport and, on a run, the
    grade per second (``detect_bouts``' ``grade``; None = no grade channel)."""

    sport: str | None = None
    grade: list[float | None] | None = None


_NO_TERRAIN = _Terrain()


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


def _detect_from_stream(
    stream, cuts: BandCuts, masks: _Masks = _NO_MASKS, *, output: bool = True, terrain: _Terrain = _NO_TERRAIN
):
    lower, upper = cuts.lower, cuts.upper
    n = len(stream)
    work_runs = [run for run in _crossing_runs(stream, lower, upper, masks) if _is_work_crossing(run)]

    # Strip warmup (capped at _MAX_WARMUP_SECONDS): everything before the first
    # work crossing, provided that crossing begins inside the cap.
    warmup_end = 0
    warmup_scan_limit = min(n, _MAX_WARMUP_SECONDS)
    if work_runs and work_runs[0][0] < warmup_scan_limit:
        warmup_end = work_runs[0][0]

    # Strip cooldown (capped at _MAX_WARMUP_SECONDS): everything after the last
    # work crossing, provided that crossing reaches into the cap.
    cooldown_start = n
    cooldown_scan_limit = max(warmup_end, n - _MAX_WARMUP_SECONDS)
    for _start, end, _at_or_above_lower, _above_upper in reversed(work_runs):
        if end > cooldown_scan_limit:
            cooldown_start = end
            break

    warmup_seconds = warmup_end
    cooldown_seconds = n - cooldown_start
    work_stream_start = warmup_end
    work_stream_end = cooldown_start

    # Check for sustained work above the operational lower boundary. Brief
    # incidental crossings plus minimal time at/above the upper anchor become
    # one easy bout. This prevents
    # outdoor Z2 rides with scattered power spikes from fragmenting into
    # micro-bouts, while still allowing sprint-repeat and interval sessions.
    # A second without a reading neither extends nor breaks a run of work.
    max_consecutive_above = 0
    current_consecutive = 0
    total_at_or_above_upper = 0
    for i in range(work_stream_start, work_stream_end):
        if masks.is_unknown(i):
            continue
        if stream[i] >= lower:
            current_consecutive += 1
            max_consecutive_above = max(max_consecutive_above, current_consecutive)
            if stream[i] >= upper:
                total_at_or_above_upper += 1
        else:
            current_consecutive = 0

    readings_start, readings_end = _readings_span(work_stream_start, work_stream_end, masks)
    if (
        max_consecutive_above < _SUSTAINED_ABOVE_LOWER
        and total_at_or_above_upper < _SUSTAINED_ABOVE_LOWER
        and readings_end > readings_start
    ):
        bout = _create_bout(stream, readings_start, readings_end, cuts, masks)
        if bout.duration_seconds >= _MIN_BOUT_DURATION:
            structure = _classify_structure([bout], upper)
            return BoutDetectorResult(
                work_bouts=[bout],
                structure=structure,
                warmup_seconds=warmup_seconds,
                cooldown_seconds=cooldown_seconds,
            )

    # Segment into bouts. A recovery is _MIN_RECOVERY_GAP readings below the lower
    # boundary (pause-fill counts: the athlete stopped); a second without a reading is
    # passed over, so a dropout inside a rep does not end it and one inside a rest
    # does not shorten the rest to below the gap. A bout begins at a reading and ends
    # after its last work reading, so the seconds without one at its edges stay out.
    bouts = []
    in_recovery = False
    recovery_count = 0
    bout_start = work_stream_start
    last_work = work_stream_start - 1
    awaiting_first_reading = True

    for i in range(work_stream_start, work_stream_end):
        if masks.is_unknown(i):
            continue
        if awaiting_first_reading:
            bout_start, awaiting_first_reading = i, False
        below_lower = stream[i] < lower
        if below_lower:
            recovery_count += 1
            if recovery_count >= _MIN_RECOVERY_GAP and not in_recovery:
                bout_end = last_work + 1
                if bout_end > bout_start:
                    bout = _create_bout(stream, bout_start, bout_end, cuts, masks)
                    if bout.duration_seconds >= _MIN_BOUT_DURATION:
                        bouts.append(bout)
                in_recovery = True
        else:
            if in_recovery:
                bout_start = i
                in_recovery = False
            recovery_count = 0
            last_work = i

    if not in_recovery and not awaiting_first_reading and work_stream_end > bout_start:
        bout = _create_bout(stream, bout_start, work_stream_end, cuts, masks)
        if bout.duration_seconds >= _MIN_BOUT_DURATION:
            bouts.append(bout)

    # Below-lower-boundary fallback: if no bouts found but we have a work section,
    # treat the entire work section as one easy-band bout
    if not bouts and readings_end > readings_start:
        bout = _create_bout(stream, readings_start, readings_end, cuts, masks)
        if bout.duration_seconds >= _MIN_BOUT_DURATION:
            bouts.append(bout)

    # Three or more bouts that never reach tempo are one aerobic effort (WORKLOG D239).
    if (
        output
        and len(bouts) >= AEROBIC_MERGE_MIN_BOUTS
        and _one_aerobic_effort(bouts, stream, work_stream_start, work_stream_end, cuts, masks, terrain)
    ):
        bout = _create_bout(stream, readings_start, readings_end, cuts, masks)
        return BoutDetectorResult(
            work_bouts=[bout],
            structure="continuous",
            warmup_seconds=warmup_seconds,
            cooldown_seconds=cooldown_seconds,
        )

    two_reps = output and len(bouts) == 2 and _two_bouts_are_reps(bouts, stream, lower, masks)
    structure = _classify_structure(bouts, upper, two_reps=two_reps)
    return BoutDetectorResult(
        work_bouts=bouts,
        structure=structure,
        warmup_seconds=warmup_seconds,
        cooldown_seconds=cooldown_seconds,
    )


def _readings_span(start: int, end: int, masks: _Masks) -> tuple[int, int]:
    """``[start, end)`` narrowed to its first and last reading: a bout never begins or ends
    on seconds without one (:meth:`_Masks.is_unknown`). Unchanged without the masks."""
    while start < end and masks.is_unknown(start):
        start += 1
    while end > start and masks.is_unknown(end - 1):
        end -= 1
    return start, end


def _detect_from_manual_splits(stream, splits, cuts: BandCuts, masks: _Masks = _NO_MASKS, *, output: bool = False):
    upper = cuts.upper
    bouts = []
    warmup_seconds = 0
    cooldown_seconds = 0
    n = len(stream)

    # On paused rides the stream is wall-clock (gap-filled with rest records) while
    # lap durations are timer time (exclude pauses), so cumulative lap durations
    # drift from stream positions and bout windows slide off the real work segments.
    # When every split carries a stream_offset_s (its start index in the wall-clock
    # stream, derived from the lap start timestamp) we index the stream by those
    # offsets; otherwise we fall back to cumulative timer durations (1 Hz-aligned data).
    use_offsets = bool(splits) and all(s.stream_offset_s is not None for s in splits)

    offset = 0
    for i, split in enumerate(splits):
        if use_offsets:
            start = split.stream_offset_s
            end = splits[i + 1].stream_offset_s if i + 1 < len(splits) else n
        else:
            start = offset
            end = offset + split.duration_seconds
            offset = end

        s_start = min(max(start, 0), n)
        s_end = min(max(end, 0), n)
        span = max(0, s_end - s_start)

        if split.split_type == "warmup":
            warmup_seconds += span if use_offsets else split.duration_seconds
        elif split.split_type == "cooldown":
            cooldown_seconds += span if use_offsets else split.duration_seconds
        elif split.split_type == "work":
            if s_end > s_start:
                bout = _create_bout(stream, s_start, s_end, cuts, masks)
                # The lap's own timer duration, beside its own distance: the rep the
                # athlete ran. The wall-clock window stays the bout's bounds, but it
                # overstates the rep by any pause inside it, and dividing the lap's
                # distance by it read a paused rep long and slow (BH-19).
                if split.duration_seconds > 0:
                    bout.duration_seconds = split.duration_seconds
                if bout.duration_seconds >= _MIN_BOUT_DURATION:
                    bout.lap_distance_m = split.distance_meters
                    bouts.append(bout)

    # Two work laps are two reps on the same rule as two stream bouts (the laps' types are read
    # from heart-rate zones, so they state no more than the stream does).
    two_reps = output and len(bouts) == 2 and _two_bouts_are_reps(bouts, stream, cuts.lower, masks)
    structure = _classify_structure(bouts, upper, two_reps=two_reps)
    return BoutDetectorResult(
        work_bouts=bouts,
        structure=structure,
        warmup_seconds=warmup_seconds,
        cooldown_seconds=cooldown_seconds,
    )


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


#: The recovery between work bouts, as a share of the work time, from which two bouts at tempo or
#: above are two reps and not one effort the detector split at a stop (:func:`rest_fraction`).
#: traen's own measurement, on runs only (E-S118, whose record follows): on the 50 labelled runs
#: every multi-bout session carried at least 12.3 % and every value from 3 % to 12 % scored the
#: same; on synthetic run probes a steady run with one to three stops of 40 s to 3 min carried at
#: most 5 %. No bike and no longer stop was measured, and no published cut-off exists.
#:
#: The record, measured 2026-09-02 on the 50 labelled runs with streams rebuilt from their lap
#: splits (``test_session_intent_labeled_set``) and on synthetic runs at a threshold pace of
#: 4.0 m/s. It chose the gate of that day's label composite, in which the band reader owned a
#: session's label under the shipped row (d) and an archetype k-NN owned the rest (the k-NN left in
#: W4d, 2026-11-29, when the band reader alone read 44/50 against the composite's 41/50). The
#: second column is the label's agreement with the labelled runs under each gate; the third is a
#: 92 min run at 0.86 of threshold pace with one 40 s standing stop::
#:
#:   gate                                          labelled    92 min @0.86 + one 40 s stop
#:   bands always                                  32/50 64%
#:   k-NN always (rule-based below 0.40)           33/50 66%
#:   (a) >= 2 work bouts                           40/50 80%   flips to tempo (1.0)
#:   (b) structure != continuous                   37/50 74%   holds; three stops -> long_intervals -> tempo
#:   (c) >= 2 bouts, every gap >= 60 / 90 / 120 s  37/37/36    holds; flips at a 90 s (60 and 90 s variants) or
#:                                                 (74/74/72%) a 2 min stop
#:       >= 2 bouts, some gap >= 60 s              40/50 80%   holds; flips at a 90 s stop
#:       >= 2 bouts, rest >= 5 / 8 / 10 % of work  40/50 80%   holds, also at a 90 s, 2 min or 3 min stop and
#:                                                             at two or three 40 s stops in 60 min (5 % flips
#:                                                             at two 45 s stops in 3 x 10 min: 90 s over
#:                                                             1800 s = 5.0 %) — but hands cruise intervals at
#:                                                             >= 1.02 with short jogs to the k-NN: vo2max
#:   (d) >= 2 bouts AND (rest >= 10 % OR the band  40/50 80%   holds every stop probe above; threshold on every
#:       verdict is threshold / vo2max / sprint)               cruise probe — SHIPPED
#:       >= 2 bouts AND that band verdict alone    38/50 76%   no rest clause: loses the two easy two-bout
#:                                                             runs the k-NN reads as tempo (0.42)
#:
#: The rest fraction tells a stop from a recovery: every labelled multi-bout session carries >= 12 %
#: (the least, 09c140782dad, 12.3 %), a steady run with one to three stops <= 5 % in every probe
#: (0.7 % for the 40 s stop), and on the labelled set every value from 3 % to 12 % ties at 40/50. A
#: minimum gap (c) costs three labelled VO2max sessions whose lap-detected reps abut (0 s gaps):
#: 5f5d2f8c561d, a2f0566a7f95, df73f72df286. Bout count alone (a) makes the answer depend on the
#: watch: one 40 s standing stop splits a steady run into two bouts.
STRUCTURED_MIN_REST_FRACTION = 0.10

#: The bands a rep sits in for the rest clause: tempo or above. Endurance or easy bouts split by a
#: stop (a café stop on a long ride, a toilet stop on an easy run) stay one effort, whatever the
#: stop's length: the rest fraction was never measured on such a stop (the science pre-review, H3).
_REP_BOUT_BANDS = frozenset({"tempo", "near_threshold", "above_threshold", "sprint"})

#: The bands of a rep at the upper anchor or above: two bouts that both sit here are two reps across
#: a moving recovery of any length (cruise intervals with a short spin). The residual case: soft-
#: pedalling 30 s or more below the lower boundary inside one effort at FTP (rolling traffic) makes
#: two reps; that costs its decoupling figure, which reads None, and nothing in adherence, which
#: compares reps only where the plan prescribed them.
_UPPER_BOUT_BANDS = frozenset({"near_threshold", "above_threshold", "sprint"})


def rest_fraction(bouts) -> float:
    """Seconds between consecutive work bouts over the seconds inside them (0 without work)."""
    work_s = sum(bout.duration_seconds for bout in bouts)
    if work_s <= 0:
        return 0.0
    rest_s = sum(later.start_sec - earlier.end_sec for earlier, later in zip(bouts, bouts[1:]))
    return rest_s / work_s


#: A second of a recovery is ridden or run when its reading is at least this share of the lower
#: boundary: a spin of a quarter of LT1 power or more, a jog, even a walk (about 1.2 m/s against a
#: 2.9 m/s boundary) passes; a standing stop's GPS jitter (0.1 to 0.5 m/s) or a coast at a few watts
#: does not (the code review).
_MOVING_FRACTION_OF_LOWER = 0.25


def _moving_recovery(stream, start: int, end: int, lower: float, masks: _Masks) -> bool:
    """The seconds between two bouts were ridden or run: at least half of them are timer time with
    a reading of at least :data:`_MOVING_FRACTION_OF_LOWER` of the lower boundary. A stop is not
    (pause-fill, a standing rest, a standing stop's GPS jitter, coasting)."""
    seconds = end - start
    if seconds <= 0:
        return False
    floor = lower * _MOVING_FRACTION_OF_LOWER
    moving = sum(1 for i in range(start, end) if masks.is_sample(i) and stream[i] >= floor)
    return moving * 2 >= seconds


def _two_bouts_are_reps(bouts, stream, lower: float, masks: _Masks = _NO_MASKS) -> bool:
    """Two bouts on an output stream are two reps, not one effort split by a stop, when the athlete
    kept riding or running between them (:func:`_moving_recovery`) AND either both bouts sit at the
    upper anchor or above, or both sit at tempo or above and the recovery is at least
    :data:`STRUCTURED_MIN_REST_FRACTION` of the work. A 2x18 min sweet spot with a 5 min spin is two
    reps (14 %); a tempo run with a traffic stop, a long run with a 10 min toilet stop, an FTP test
    with a stop, an endurance ride with a café stop and a coasting descent are one effort. Before
    this rule every two-bout session was ``continuous``, so a two-rep ride had no interval
    analysis, no reps to compare with its plan, and a decoupling read across its recovery
    (WORKLOG D163).

    The known gaps: 2 x 20 min at tempo or sweet spot (below the upper anchor) with a recovery under
    10 % of the work (a 2 to 3 min spin) stays ``continuous``, and its decoupling then crosses that
    recovery, a biased figure; two reps with a standing rest stay ``continuous`` too. A ridden
    recovery alone was weighed as a third way to call reps and left out: descents and rolling
    traffic make the same shape inside a steady outdoor tempo ride. The other way round, two tempo
    climbs with a soft-pedalled descent of 10 % of the work between them read as two reps; that
    costs their decoupling figure (None) and their place in the EF trend, the safe direction. The
    watch's steps give such a session's interval analysis its reps when present (not its
    structure). On heart rate the rule does not apply (:func:`detect_bouts`); on pressed laps it
    reads the two work laps (:func:`_detect_from_manual_splits`)."""
    first, second = bouts
    if not _moving_recovery(stream, first.end_sec, second.start_sec, lower, masks):
        return False
    bands = {bout.dominant_band for bout in bouts}
    if bands <= _UPPER_BOUT_BANDS:
        return True
    return bands <= _REP_BOUT_BANDS and rest_fraction(bouts) >= STRUCTURED_MIN_REST_FRACTION


#: The fewest bouts the aerobic merge (:func:`_one_aerobic_effort`) reads: two bouts are D163's
#: case (:func:`_two_bouts_are_reps`), which already keeps two endurance or easy bouts one effort.
AEROBIC_MERGE_MIN_BOUTS = 3

#: The aerobic merge's tempo bar: the seconds at tempo or above (:data:`_REP_BOUT_BANDS`) must be
#: under this share of the work window's readings. A bout's dominant band is decided by its seconds,
#: so a progression or a tempo finish run on from a long endurance bout leaves that bout endurance;
#: this bar keeps out one with 10 % or more of its readings at tempo or above; a shorter finish merges
#: and its figure reads across it (the science pre-review of D239, claim 1). A product heuristic:
#: no source sets it, and the read-back of D239's retransform measures what it lets through (the
#: minutes at tempo or above in each newly continuous session).
AEROBIC_MERGE_MAX_TEMPO_SHARE = 0.10

#: The aerobic merge's climb bar on a run, read twice (:func:`_one_aerobic_effort`, bar 3): the
#: bouts' graded moving seconds and the gaps' must each hold under this share at
#: :data:`AEROBIC_MERGE_CLIMB_GRADE_PCT` or steeper. Raw speed cannot see hill reps: at +5 % and
#: +10 % a rep at the same metabolic power runs at about 0.77 and 0.60 of level speed (E-S163),
#: below tempo, so a hill-rep run reads all endurance on speed. A product heuristic, as is the grade
#: line: neither has a source, and the read-back of D239's retransform measures them.
AEROBIC_MERGE_MAX_CLIMB_SHARE = 0.25

#: Hill reps fast enough to stay above the lower boundary are bouts of their own, and when the
#: run's easy pace sits above it too, the long running before and after them joins the first and
#: last bouts and dilutes the bouts' share (:data:`AEROBIC_MERGE_MAX_CLIMB_SHARE`). So the merge is
#: refused, too, when this many bouts or more each hold that share of their own graded seconds at
#: :data:`AEROBIC_MERGE_CLIMB_GRADE_PCT` or steeper: repeated climbs are reps. A product heuristic,
#: unsourced (a rep set is three or more). The final code's production dry run of 2026-12-11 merged 33 of
#: 423 runs since 2024, every one a planned easy or long run (intensity 0.62-0.82); this rule kept two hilly
#: 20-25 min easy runs as reps, which carry no decoupling figure either way.
AEROBIC_MERGE_CLIMBING_BOUTS = 3

#: The grade, in percent, from which a run's second counts as climbing for
#: :data:`AEROBIC_MERGE_MAX_CLIMB_SHARE` (a heuristic, unsourced; the derived grade channel's own
#: noise is, by estimate, a point or two over its 100 m window, ``stream_builder.GRADE_SMOOTHING_M``:
#: 1-2 m of altimeter noise over 100 m, unmeasured). At this line a threshold-effort rep runs at about
#: 0.85 of threshold speed (E-S163), so threshold-effort reps on 2.4-3 % grades read endurance and are
#: not counted: a recorded gap.
AEROBIC_MERGE_CLIMB_GRADE_PCT = 3.0

#: A run's grade channel counts as available to the merge when it holds a value on at least this
#: share of the work window's moving seconds; a thinner one cannot say the run held no hill reps, so
#: the merge does not apply (an engineering choice).
_AEROBIC_MERGE_MIN_GRADE_COVERAGE = 0.5

#: The sports the aerobic merge reads: a ride and a run, the two whose decoupling and EF trend the
#: merge exists for. A swim on the stream path (one without typed laps) keeps its structure.
_AEROBIC_MERGE_SPORTS = frozenset({"bike", "run"})


def _one_aerobic_effort(
    bouts, stream, start: int, end: int, cuts: BandCuts, masks: _Masks, terrain: _Terrain
) -> bool:
    """Three or more stream bouts on an output stream are one continuous aerobic effort (WORKLOG
    D239), merged by the caller into one bout over the work window's readings, when:

    1. no bout's dominant band is tempo or above (:data:`_REP_BOUT_BANDS`);
    2. the seconds at tempo or above are under :data:`AEROBIC_MERGE_MAX_TEMPO_SHARE` of the
       readings in the work window ``[start, end)``;
    3. on a run, a grade channel is available (:data:`_AEROBIC_MERGE_MIN_GRADE_COVERAGE`) and no
       hill reps show in it (E-S163): the graded moving seconds inside the bouts, and those in the
       gaps (the work window's seconds between one bout and the next), are each under
       :data:`AEROBIC_MERGE_MAX_CLIMB_SHARE` at :data:`AEROBIC_MERGE_CLIMB_GRADE_PCT` or steeper (a
       part with no graded second shows none). On raw speed a hill rep is a gap (run uphill below
       the lower boundary) or a bout (fast enough uphill to stay above it, its jog down the gap), so
       each part is read on its own: one share over the whole window loosened as a run grew longer
       around its reps. Nor do :data:`AEROBIC_MERGE_CLIMBING_BOUTS` bouts or more each climb that
       share of their own seconds (fast reps whose flat running joins the first and last bouts). A
       run without a grade channel keeps the structure its bouts give. A rolling
       run whose every slow-down is uphill keeps its structure too: the safe direction, today's
       structure stands (no decoupling figure, no place in the EF trend).

    It extends D163's rule for two bouts (endurance or easy bouts split by a stop stay one effort)
    to any count: an easy run or ride that crosses the easy/endurance line many times is one aerobic
    effort, not intervals (E-S117: decoupling is defined on one steady aerobic effort; E-S120: an
    interval session is repeated bouts of high-intensity work). Such a session gets a decoupling
    figure and EF-trend eligibility (by its intensity window), loses the stochastic cap on its
    label's confidence, and reads ``continuous`` in adherence (a planned rep session run wholly
    below tempo then reads as modified). The three bars are product heuristics, unsourced, measured
    in D239's read-back.

    Recorded gaps: a session on heart rate keeps today's structure (the caller reads output streams
    only: the HR band lags the work, tau about 58 s, E-S63, and holds the drift, E-S65, so "all below
    tempo" would miss short reps and keep only the low-drift sessions; a run before its first
    threshold pace is on heart rate). A swim keeps its structure (:data:`_AEROBIC_MERGE_SPORTS`). A
    merged session's figure can read across a stop (a cafe stop, run/walk), which reads low (E-S226),
    as D163 accepted for two bouts. A stride run straight out of endurance pace, with no 30 s easy
    either side, stays inside its endurance bout and counts only toward bar 2; strides with their
    easy jog-back are bouts of their own at the top band and refuse the merge."""
    if terrain.sport not in _AEROBIC_MERGE_SPORTS:
        return False
    if any(bout.dominant_band in _REP_BOUT_BANDS for bout in bouts):
        return False
    readings = tempo = 0
    for i in range(start, end):
        if masks.is_sample(i):
            readings += 1
            if classify_band(stream[i], cuts) in _REP_BOUT_BANDS:
                tempo += 1
    if readings == 0 or tempo >= readings * AEROBIC_MERGE_MAX_TEMPO_SHARE:
        return False
    if terrain.sport != "run":
        return True
    grade = terrain.grade
    if grade is None:
        return False
    moving, graded, _steep = _climbing(grade, [(start, end)], masks)
    if graded == 0 or graded < moving * _AEROBIC_MERGE_MIN_GRADE_COVERAGE:
        return False
    in_bouts = [(bout.start_sec, bout.end_sec) for bout in bouts]
    in_gaps = [(earlier.end_sec, later.start_sec) for earlier, later in zip(bouts, bouts[1:])]
    for spans in (in_bouts, in_gaps):
        _moving, graded, steep = _climbing(grade, spans, masks)
        if graded and steep >= graded * AEROBIC_MERGE_MAX_CLIMB_SHARE:
            return False
    climbing_bouts = 0
    for span in in_bouts:
        _moving, graded, steep = _climbing(grade, [span], masks)
        climbing_bouts += bool(graded) and steep >= graded * AEROBIC_MERGE_MAX_CLIMB_SHARE
    return climbing_bouts < AEROBIC_MERGE_CLIMBING_BOUTS


def _climbing(grade: list[float | None], spans: list[tuple[int, int]], masks: _Masks) -> tuple[int, int, int]:
    """``(moving, graded, steep)`` seconds over ``spans`` (each ``[start, end)``): the timer
    seconds, those of them holding a grade, and those at :data:`AEROBIC_MERGE_CLIMB_GRADE_PCT` or
    steeper (:func:`_one_aerobic_effort`, bar 3)."""
    moving = graded = steep = 0
    for start, end in spans:
        for i in range(start, end):
            if not masks.is_timer(i):
                continue
            moving += 1
            if grade[i] is not None:
                graded += 1
                steep += grade[i] >= AEROBIC_MERGE_CLIMB_GRADE_PCT
    return moving, graded, steep


def _classify_structure(bouts, upper, *, two_reps: bool = False):
    """The session's structure from its bouts. ``two_reps`` says two bouts are two reps
    (:func:`_two_bouts_are_reps`, read on the stream path only); without it two bouts are one
    effort, ``continuous``."""
    if not bouts:
        return "continuous"

    count = len(bouts)
    if count <= 2:
        total_time = sum(b.duration_seconds for b in bouts)
        longest = max(b.duration_seconds for b in bouts)
        if longest >= total_time * 0.8:
            return "continuous"

    if count == 1 or (count == 2 and not two_reps):
        return "continuous"

    avg_duration = sum(b.duration_seconds for b in bouts) / count

    if avg_duration < _SPRINT_MAX_DURATION and all(
        bout.peak_intensity > upper * _SPRINT_INTENSITY_FACTOR for bout in bouts
    ):
        return "sprint_repeats"

    if count < _MIN_BOUTS_FOR_STOCHASTIC:
        # Too few bouts to reliably detect stochastic pattern
        pass
    else:
        durations = [b.duration_seconds for b in bouts]
        mean_dur = sum(durations) / len(durations)
        if mean_dur > 0:
            variance = sum((d - mean_dur) ** 2 for d in durations) / len(durations)
            cv = (variance**0.5) / mean_dur
            if cv > _STOCHASTIC_CV_THRESHOLD:
                return "stochastic"

    if avg_duration < 30:
        return "micro_intervals"
    elif avg_duration <= 180:
        return "short_intervals"
    else:
        return "long_intervals"
