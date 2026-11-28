"""Session title generator — human-readable one-liner for executed activities.

A run or ride is titled from its parts (``session_parts``): the watch's steps, the laps the
athlete pressed, or one steady part. Only a swim still passes its classified laps, under the
lap guards below (:func:`_is_structured` and the stochastic guard), since a pool watch's laps
are the athlete's own intervals.
"""

from __future__ import annotations

from collections import Counter

from traen.clock_text import clock_seconds, clock_text
from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.session_parts import SessionParts

_SPORT_NAMES: dict[SportType, str] = {
    SportType.RUN: "Run",
    SportType.BIKE: "Bike",
    SportType.SWIM: "Swim",
    SportType.STRENGTH: "Strength",
    SportType.OTHER: "Other",
}

_MAX_TITLE_LEN = 200

_DISPLAYABLE_INTENTS = {"endurance", "recovery", "tempo", "threshold", "vo2max", "sprint", "mixed"}


def _sport_name(sport_type: SportType) -> str:
    return _SPORT_NAMES.get(sport_type, "Other")


def _format_duration(seconds: int) -> str:
    """A measured duration as a title prints it: under a minute, ``Ns``; within 2 s of a whole
    minute, ``N min`` (a watch records each end to ±1 s, E-S131); otherwise under 10 min, ``m:ss``
    (as a rest prints); from 10 min, whole minutes rounded half up. A whole-minute rounding under
    10 min printed a 90 s rep as "2 min", a third long (D-3)."""
    if seconds < 60:
        return f"{seconds}s"
    minutes = (seconds + 30) // 60
    if seconds >= 600 or abs(seconds - minutes * 60) <= 2:
        return f"{minutes} min"
    return clock_text(seconds)


def _format_distance(meters: float) -> str:
    if meters >= 1000:
        km = meters / 1000
        if km == int(km):
            return f"{int(km)}km"
        return f"{km:.1f}km"
    return f"{int(round(meters))}m"


def _format_rest(seconds: int) -> str:
    return f"P. {clock_text(seconds)}"


def _format_rest_range(min_seconds: int, max_seconds: int) -> str:
    return f"P. {clock_text(min_seconds)}-{clock_text(max_seconds)}"


def _pace_km_to_100m(pace_per_km: str) -> str | None:
    """Convert a pace string from /km to /100m (divide by 10)."""
    secs = clock_seconds(pace_per_km)
    if secs is None:
        return None
    return clock_text(round(secs / 10))


def _format_avg_metric(sport_type: SportType, avg_power: int | None, avg_pace: str | None) -> str | None:
    if sport_type == SportType.BIKE:
        if avg_power is not None:
            return f"@{avg_power}w"
    elif sport_type == SportType.RUN:
        if avg_pace is not None:
            return f"@{avg_pace}/km"
    elif sport_type == SportType.SWIM:
        if avg_pace is not None:
            converted = _pace_km_to_100m(avg_pace)
            if converted:
                return f"@{converted}/100m"
    return None


def _intent_label(session_intent: dict | None) -> str | None:
    if session_intent is None:
        return None
    primary = session_intent.get("primary")
    if primary in _DISPLAYABLE_INTENTS:
        return primary
    return None


def _fallback_title(
    sport_type: SportType,
    duration_minutes: int,
    session_intent: dict | None,
    avg_power: int | None = None,
    avg_pace: str | None = None,
) -> str:
    sport = _sport_name(sport_type)
    intent = _intent_label(session_intent)
    metric = _format_avg_metric(sport_type, avg_power, avg_pace)

    parts = [f"{duration_minutes} min"]
    if intent:
        parts.append(intent)
    title = f"{sport}: {' '.join(parts)}"
    if metric:
        title += f" {metric}"
    return title


def _partition_splits(
    splits: list[SplitResult],
) -> tuple[list[SplitResult], list[SplitResult], list[SplitResult]]:
    warmup: list[SplitResult] = []
    cooldown: list[SplitResult] = []

    for s in splits:
        if s.split_type == "warmup":
            warmup.append(s)
        else:
            break

    remaining = splits[len(warmup) :]
    for s in reversed(remaining):
        if s.split_type == "cooldown":
            cooldown.insert(0, s)
        else:
            break

    main = remaining[: len(remaining) - len(cooldown)] if cooldown else remaining
    return warmup, main, cooldown


def _is_structured(main_splits: list[SplitResult]) -> bool:
    has_recovery_between_work = False
    has_manual_laps = False
    seen_work = False

    for s in main_splits:
        if s.split_type == "work":
            if not seen_work:
                seen_work = True
            has_manual_laps = has_manual_laps or (s.lap_trigger == "manual")
        elif s.split_type == "recovery" and seen_work:
            has_recovery_between_work = True

    return has_recovery_between_work or has_manual_laps


# ---------------------------------------------------------------------------
# Metric extraction
# ---------------------------------------------------------------------------


def _get_split_metric(
    split: SplitResult,
    sport_type: SportType,
) -> tuple[str, object] | None:
    """Return (metric_type, value) for a work split.

    metric_type is one of "power", "pace", "zone".
    """
    if sport_type == SportType.BIKE:
        if split.avg_power is not None:
            return ("power", split.avg_power)
    elif sport_type in (SportType.RUN, SportType.SWIM):
        if split.avg_pace is not None:
            return ("pace", split.avg_pace)
    # Zone fallback for any sport
    if split.dominant_zone is not None:
        return ("zone", split.dominant_zone)
    return None


def _avg_metric_for_block(
    work_splits: list[SplitResult],
    sport_type: SportType,
) -> tuple[str, object] | None:
    """Compute the averaged metric for a repeat block."""
    if not work_splits:
        return None

    # Try primary metric first
    metrics = [_get_split_metric(s, sport_type) for s in work_splits]
    primary = [m for m in metrics if m is not None and m[0] in ("power", "pace")]
    zone_metrics = [m for m in metrics if m is not None and m[0] == "zone"]

    # >=50% have primary → average those
    if len(primary) >= len(work_splits) / 2:
        metric_type = primary[0][0]
        if metric_type == "power":
            # Duration-weighted average
            total_dur = sum(s.duration_seconds for s in work_splits if s.avg_power is not None)
            if total_dur == 0:
                return None
            weighted = sum(s.avg_power * s.duration_seconds for s in work_splits if s.avg_power is not None)
            return ("power", round(weighted / total_dur))
        elif metric_type == "pace":
            # Total time / total distance
            total_time = 0
            total_dist = 0.0
            for s in work_splits:
                if s.avg_pace is not None:
                    pace_secs = clock_seconds(s.avg_pace)
                    if pace_secs is not None:
                        total_time += s.duration_seconds
                        total_dist += s.distance_meters if s.distance_meters else 0
            if total_dist > 0:
                if sport_type == SportType.SWIM:
                    # pace per 100m
                    pace_per_unit = total_time / (total_dist / 100.0)
                else:
                    # pace per km
                    pace_per_unit = total_time / (total_dist / 1000.0)
                return ("pace", clock_text(round(pace_per_unit)))
            # Fallback: arithmetic mean of pace strings (stored as /km)
            pace_values = []
            for s in work_splits:
                if s.avg_pace:
                    ps = clock_seconds(s.avg_pace)
                    if ps is not None:
                        pace_values.append(ps)
            if pace_values:
                avg_pace_per_km = round(sum(pace_values) / len(pace_values))
                if sport_type == SportType.SWIM:
                    return ("pace", clock_text(round(avg_pace_per_km / 10)))
                return ("pace", clock_text(avg_pace_per_km))
            return None

    # <50% primary → try zone
    if zone_metrics:
        zones = [m[1] for m in zone_metrics]
        counter = Counter(zones)
        # Modal zone, highest if tied
        max_count = max(counter.values())
        candidates = [z for z, c in counter.items() if c == max_count]
        # Sort by zone number descending
        candidates.sort(key=lambda z: int(z[1:]) if z[1:].isdigit() else 0, reverse=True)
        return ("zone", candidates[0])

    return None


def _format_block_metric(
    metric: tuple[str, object] | None,
    sport_type: SportType,
) -> str:
    """Format the averaged metric for display."""
    if metric is None:
        return ""
    mtype, value = metric
    if mtype == "power":
        return f" @{value}w"
    elif mtype == "pace":
        if sport_type == SportType.RUN:
            return f" @{value}/km"
        elif sport_type == SportType.SWIM:
            return f" @{value}/100m"
    elif mtype == "zone":
        return f" @{value}"
    return ""


# ---------------------------------------------------------------------------
# Similarity checking
# ---------------------------------------------------------------------------


def _within_tolerance(a: float, b: float, pct: float, absolute: float) -> bool:
    """Check if a and b are within ±pct% OR ±absolute."""
    if b == 0 and a == 0:
        return True
    diff = abs(a - b)
    return diff <= absolute or diff <= max(abs(a), abs(b)) * pct


def _splits_similar(
    a: SplitResult,
    b: SplitResult,
    sport_type: SportType,
    use_distance: bool,
) -> bool:
    """Check if two work splits are similar enough to group into a repeat block."""
    if use_distance:
        da = a.distance_meters or 0
        db = b.distance_meters or 0
        if sport_type == SportType.SWIM:
            if not _within_tolerance(da, db, 0.05, 10):
                return False
        elif sport_type == SportType.RUN:
            if not _within_tolerance(da, db, 0.05, 50):
                return False
        else:
            if not _within_tolerance(da, db, 0.10, 0):
                return False
    else:
        # Duration similarity
        da = a.duration_seconds
        db = b.duration_seconds
        if sport_type == SportType.BIKE:
            if not _within_tolerance(da, db, 0.15, 15):
                return False
        elif sport_type == SportType.RUN:
            if not _within_tolerance(da, db, 0.10, 10):
                return False
        elif sport_type == SportType.SWIM:
            if not _within_tolerance(da, db, 0.10, 5):
                return False

    # Metric similarity
    if sport_type == SportType.BIKE:
        if a.avg_power is not None and b.avg_power is not None:
            if not _within_tolerance(a.avg_power, b.avg_power, 0.08, 25):
                return False
    elif sport_type == SportType.RUN:
        pa = clock_seconds(a.avg_pace) if a.avg_pace else None
        pb = clock_seconds(b.avg_pace) if b.avg_pace else None
        if pa is not None and pb is not None:
            if not _within_tolerance(pa, pb, 1.0, 10):  # ±10s absolute
                return False
    elif sport_type == SportType.SWIM:
        pa = clock_seconds(a.avg_pace) if a.avg_pace else None
        pb = clock_seconds(b.avg_pace) if b.avg_pace else None
        if pa is not None and pb is not None:
            if not _within_tolerance(pa, pb, 1.0, 3):  # ±3s absolute
                return False

    return True


def _spread(values: list[float]) -> float:
    """(max - min) / mean, 0 for one value or a zero mean."""
    mean = sum(values) / len(values) if values else 0
    return (max(values) - min(values)) / mean if mean > 0 else 0.0


def _near_round_distance(distances: list[float]) -> bool:
    """Whether the reps' mean lies within 3 % of a multiple of 100 m (200 m and up): a distance
    a coach sets. Strides of 85-105 m (mean about 93 m) are not."""
    mean = sum(distances) / len(distances)
    nearest = round(mean / 100) * 100
    return nearest >= 200 and abs(mean - nearest) <= 0.03 * nearest


def _should_use_distance(work_splits: list[SplitResult], sport_type: SportType) -> bool:
    """Check if a block should use distance-based reps: run or swim reps of one distance,
    unless their times agree more closely than their distances, which says the reps were
    timed (strides of 20 s cover 85-105 m and read ``6x21s``, not ``6x94m``; E-S121)."""
    if sport_type not in (SportType.RUN, SportType.SWIM):
        return False
    distances = [s.distance_meters for s in work_splits if s.distance_meters is not None]
    if len(distances) < len(work_splits):
        return False
    if not distances:
        return False
    if len(work_splits) > 1:
        by_time, by_distance = _spread([s.duration_seconds for s in work_splits]), _spread(distances)
        # Reps run to a round distance (track 400s with GPS noise: 392-412 m) stay by distance
        # however their times agree; otherwise the closer agreement says the unit, and a tie
        # goes to distance only for a distance a coach would write (a multiple of 50 m).
        if not _near_round_distance(distances):
            if by_time < by_distance:
                return False
            if by_time == by_distance and round(distances[0]) % 50:
                return False
    # Check consistency
    ref = distances[0]
    for d in distances[1:]:
        if sport_type == SportType.SWIM:
            if not _within_tolerance(d, ref, 0.05, 10):
                return False
        else:  # RUN
            if not _within_tolerance(d, ref, 0.05, 50):
                return False
    return True


# ---------------------------------------------------------------------------
# Segment detection and rendering
# ---------------------------------------------------------------------------


def _format_rest_for_block(recovery_splits: list[SplitResult]) -> str:
    """Format rest duration for a repeat block, handling range if varied."""
    if not recovery_splits:
        return ""
    durations = [s.duration_seconds for s in recovery_splits]
    min_d = min(durations)
    max_d = max(durations)
    # >±30% variation → range
    avg_d = sum(durations) / len(durations)
    if avg_d > 0 and (max_d - min_d) / avg_d > 0.30:
        return _format_rest_range(min_d, max_d)
    # Use average
    avg_rest = round(sum(durations) / len(durations))
    return _format_rest(avg_rest)


_INTER_SET_THRESHOLD_SECONDS = 300  # ≥5 min recovery with metric data = inter-set segment


def _is_inter_set_recovery(split: SplitResult, sport_type: SportType) -> bool:
    """Return True if this recovery split should be rendered as a standalone inter-set segment.

    Criteria: classified as recovery, duration ≥ _INTER_SET_THRESHOLD_SECONDS,
    AND carries metric data (power/pace) that makes it meaningful to display
    as its own segment.
    """
    if split.split_type != "recovery":
        return False
    if split.duration_seconds < _INTER_SET_THRESHOLD_SECONDS:
        return False
    return _get_split_metric(split, sport_type) is not None


def _render_inter_set_segment(split: SplitResult, sport_type: SportType) -> str:
    """Render an inter-set recovery split as a standalone steady segment."""
    metric = _get_split_metric(split, sport_type)
    metric_str = _format_block_metric(metric, sport_type)
    return f"{_format_duration(split.duration_seconds)}{metric_str}"


def _detect_and_render_segments(
    main_splits: list[SplitResult],
    warmup_seconds: int,
    cooldown_seconds: int,
    sport_type: SportType,
) -> list[str]:
    """Detect repeat blocks and render segment strings.

    Walks through main_splits collecting work+recovery pairs, groups similar
    consecutive work splits into repeat blocks, and renders each segment.

    Inter-set recoveries (≥5 min with metric data) are extracted from the
    work-recovery pairing and rendered as standalone steady segments between
    interval blocks.
    """
    segments: list[str] = []

    # Add warmup
    if warmup_seconds > 0:
        segments.append(f"{_format_duration(warmup_seconds)} WU")

    # Build a sequence of "items" — either a (work, recovery|None) pair or an
    # inter-set segment split.  An inter-set recovery is a recovery split that
    # is ≥3 min AND carries metric data; it separates two distinct interval
    # sets and should be rendered as its own steady segment rather than
    # consumed as the rest period of the preceding work split.
    #
    # items elements: ("pair", work_split, recovery_split|None)
    #               | ("inter_set", recovery_split)
    items: list[tuple] = []
    i = 0
    while i < len(main_splits):
        s = main_splits[i]
        if s.split_type == "work":
            # Look ahead for a recovery
            if i + 1 < len(main_splits) and main_splits[i + 1].split_type == "recovery":
                rec = main_splits[i + 1]
                if _is_inter_set_recovery(rec, sport_type):
                    # The following recovery is an inter-set separator — don't
                    # attach it to this work split; flush it separately.
                    items.append(("pair", s, None))
                    items.append(("inter_set", rec))
                    i += 2
                else:
                    items.append(("pair", s, rec))
                    i += 2
            else:
                items.append(("pair", s, None))
                i += 1
        elif s.split_type == "recovery" and _is_inter_set_recovery(s, sport_type):
            # Standalone inter-set recovery not immediately following a work split
            items.append(("inter_set", s))
            i += 1
        else:
            i += 1

    # Extract work-recovery pairs only
    work_recovery_pairs: list[tuple[SplitResult, SplitResult | None]] = [
        (item[1], item[2]) for item in items if item[0] == "pair"
    ]

    if not work_recovery_pairs:
        if cooldown_seconds > 0:
            segments.append(f"{_format_duration(cooldown_seconds)} CD")
        return segments

    # Group similar consecutive work splits into repeat blocks, but break blocks
    # at inter-set boundaries.  We replay the items sequence to preserve ordering.
    #
    # Strategy: walk items in order; accumulate "pair" items into a current block;
    # when we hit an "inter_set" item, flush the current block, emit the
    # inter-set segment, then start a new block.

    def _flush_block(block: list[tuple[SplitResult, SplitResult | None]]) -> None:
        work_splits = [p[0] for p in block]
        recovery_splits = [p[1] for p in block if p[1] is not None]
        count = len(work_splits)
        use_dist = _should_use_distance(work_splits, sport_type)
        metric = _avg_metric_for_block(work_splits, sport_type)
        metric_str = _format_block_metric(metric, sport_type)

        if count == 1:
            if use_dist and work_splits[0].distance_meters:
                seg = f"{_format_distance(work_splits[0].distance_meters)}{metric_str}"
            else:
                seg = f"{_format_duration(work_splits[0].duration_seconds)}{metric_str}"
            segments.append(seg)
        else:
            if use_dist:
                avg_dist = sum(s.distance_meters for s in work_splits if s.distance_meters) / count
                seg = f"{count}x{_format_distance(round(avg_dist))}{metric_str}"
            else:
                avg_dur = round(sum(s.duration_seconds for s in work_splits) / count)
                seg = f"{count}x{_format_duration(avg_dur)}{metric_str}"
            segments.append(seg)

        if recovery_splits:
            segments.append(_format_rest_for_block(recovery_splits))

    current_block: list[tuple[SplitResult, SplitResult | None]] = []

    for item in items:
        if item[0] == "inter_set":
            # Flush accumulated block first, then emit inter-set segment
            if current_block:
                _flush_block(current_block)
                current_block = []
            segments.append(_render_inter_set_segment(item[1], sport_type))
        else:
            # item[0] == "pair"
            pair = (item[1], item[2])
            if not current_block:
                current_block = [pair]
            else:
                ref_work = current_block[0][0]
                cur_work = pair[0]
                use_dist = _should_use_distance([ref_work, cur_work], sport_type)
                if _splits_similar(ref_work, cur_work, sport_type, use_dist):
                    current_block.append(pair)
                else:
                    _flush_block(current_block)
                    current_block = [pair]

    if current_block:
        _flush_block(current_block)

    # Add cooldown
    if cooldown_seconds > 0:
        segments.append(f"{_format_duration(cooldown_seconds)} CD")

    return segments


def generate_title(
    sport_type: SportType,
    duration_minutes: int,
    splits: list[SplitResult],
    session_intent: dict | None,
    avg_power: int | None = None,
    avg_pace: str | None = None,
    *,
    parts: SessionParts | None = None,
) -> str:
    """Generate a human-readable one-liner title for an executed activity.

    ``parts`` (a run or ride, ``session_parts``) decide the structure: a steady session gets
    the steady title, and steps or pressed laps are rendered as they are, with no guard
    second-guessing them. Without ``parts`` (a swim) the classified ``splits`` are rendered
    under the lap guards.
    """
    if sport_type in (SportType.STRENGTH, SportType.OTHER):
        return f"{_sport_name(sport_type)}: {duration_minutes} min"

    if parts is not None:
        if parts.source == "steady" or not parts.parts:
            return _fallback_title(sport_type, duration_minutes, session_intent, avg_power, avg_pace)
        shown = [part for part in parts.parts if not _skipped_step(part, sport_type)]
        return _render(shown, sport_type, duration_minutes, session_intent, avg_power, avg_pace, guarded=False)

    if not splits:
        return _fallback_title(sport_type, duration_minutes, session_intent, avg_power, avg_pace)
    return _render(splits, sport_type, duration_minutes, session_intent, avg_power, avg_pace, guarded=True)


#: A work part shorter than this names no rep set: the watch's step of a second or so that the
#: athlete pressed through.
_MIN_REP_SECONDS = 2


def _skipped_step(part: SplitResult, sport_type: SportType) -> bool:
    """A work part no rep was run in: under :data:`_MIN_REP_SECONDS`, or a run's that covered
    0 m (a ride may record no distance at all, so 0 m says nothing there). It names no rep set in
    the title; the stored lap labels are not read from the title."""
    if part.split_type != "work":
        return False
    return part.duration_seconds < _MIN_REP_SECONDS or (sport_type == SportType.RUN and part.distance_meters == 0)


def _render(
    splits: list[SplitResult],
    sport_type: SportType,
    duration_minutes: int,
    session_intent: dict | None,
    avg_power: int | None,
    avg_pace: str | None,
    *,
    guarded: bool,
) -> str:
    """The title of typed laps or parts. ``guarded`` applies the lap guards (a swim's laps):
    no recovery between work and no pressed lap reads continuous, and so does a stochastic
    session with no pressed lap. Parts are already the structure, so they skip both."""

    # Step 1: Partition splits into WU / main / CD
    warmup_splits, main_splits, cooldown_splits = _partition_splits(splits)
    warmup_seconds = sum(s.duration_seconds for s in warmup_splits)
    cooldown_seconds = sum(s.duration_seconds for s in cooldown_splits)

    # Empty main set guard
    if not main_splits:
        return _fallback_title(sport_type, duration_minutes, session_intent, avg_power, avg_pace)

    # Step 2: Continuous vs structured detection
    work_count = sum(1 for s in main_splits if s.split_type == "work")
    structured = _is_structured(main_splits) if guarded else work_count > 0

    # Structured sessions OR single work split with WU/CD (tempo block)
    if structured or (work_count == 1 and (warmup_seconds > 0 or cooldown_seconds > 0)):
        segments = _detect_and_render_segments(
            main_splits,
            warmup_seconds,
            cooldown_seconds,
            sport_type,
        )
        if segments:
            # Confidence guard: stochastic intent with no manual laps → fallback
            if (
                guarded
                and session_intent is not None
                and session_intent.get("structure") == "stochastic"
                and not any(s.lap_trigger == "manual" for s in main_splits)
            ):
                return _fallback_title(sport_type, duration_minutes, session_intent, avg_power, avg_pace)
            sport = _sport_name(sport_type)
            title = f"{sport}: {', '.join(segments)}"
            if len(title) > _MAX_TITLE_LEN:
                title = _truncate_segments(sport, segments)
            return title

    return _fallback_title(sport_type, duration_minutes, session_intent, avg_power, avg_pace)


def _truncate_segments(sport: str, segments: list[str]) -> str:
    """Truncate a segment list to fit within _MAX_TITLE_LEN, never mid-segment.

    Preserves WU (first segment if it contains "WU") and CD (last segment if
    it contains "CD"), then includes as many middle segments as fit, replacing
    the rest with "...".
    """
    prefix = f"{sport}: "

    # Identify WU and CD bookend segments
    wu_seg = segments[0] if segments and "WU" in segments[0] else None
    cd_seg = segments[-1] if segments and "CD" in segments[-1] else None

    # Middle segments (excluding WU and CD if present)
    start_idx = 1 if wu_seg is not None else 0
    end_idx = len(segments) - 1 if cd_seg is not None else len(segments)
    middle = segments[start_idx:end_idx]

    # Build the title greedily: prefix [WU,] middle..., "...", [CD]
    # "..." replaces dropped middle segments
    fixed_parts: list[str] = []
    if wu_seg is not None:
        fixed_parts.append(wu_seg)
    fixed_parts.append("...")
    if cd_seg is not None:
        fixed_parts.append(cd_seg)

    # Minimum title with no middle segments
    candidate = prefix + ", ".join(fixed_parts)

    # Greedily insert middle segments (in order) before the "..."
    kept_middle: list[str] = []
    for seg in middle:
        test_parts: list[str] = []
        if wu_seg is not None:
            test_parts.append(wu_seg)
        test_parts.extend(kept_middle + [seg])
        test_parts.append("...")
        if cd_seg is not None:
            test_parts.append(cd_seg)
        test_title = prefix + ", ".join(test_parts)
        if len(test_title) <= _MAX_TITLE_LEN:
            kept_middle.append(seg)
            candidate = test_title
        else:
            break

    return candidate
