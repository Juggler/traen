"""Interval detection — classifies split types using athlete training zones."""

from __future__ import annotations

import statistics
from typing import Any

from traen.clock_text import clock_seconds
from traen.db.models import ZoneMetricType
from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.zones import zone_fields, zone_set_for

#: The metric each zoned sport's laps are typed on first; heart rate is every one's fallback.
#: A sport outside this map has no zone surface of its own and reads no zones
#: (``zones.zone_set_for``).
_PREFERRED_METRIC: dict[SportType, ZoneMetricType] = {
    SportType.BIKE: ZoneMetricType.POWER,
    SportType.RUN: ZoneMetricType.PACE,
    SportType.SWIM: ZoneMetricType.PACE,
}

# Zone upper boundary at or below this fraction is considered "low" (recovery/endurance).
# Per-metric thresholds align with VT1/aerobic threshold relative to VT2/FTP/LTHR/CSS.
# Power: Z1+Z2 (< 75% FTP) are low; Z3 tempo (76%+) is work.
# HR:    Z1 (< 81-85% LTHR) is low; Z2+ is work (≥85% LTHR = meaningful effort).
# Pace:  Z1+Z2 (< 88% threshold speed) are low; Z3 tempo+ is work.
_LOW_ZONE_UPPER: dict[ZoneMetricType, float] = {
    ZoneMetricType.POWER: 0.76,
    ZoneMetricType.HEART_RATE: 0.85,
    ZoneMetricType.PACE: 0.89,
}

# Minimum split duration to classify
_MIN_DURATION = 30


def _zone_sets_tried(zone_sets, sport_type: SportType) -> list:
    """The athlete's sets a lap of this sport is typed against, in the order tried: the sport's
    preferred metric, then its heart rate, each only the sport's own (``zones.zone_set_for``).
    Empty for a sport with no zone surface, and for one with no set of its own: the zone-free
    rule types its laps instead."""
    metrics = (_PREFERRED_METRIC[sport_type], ZoneMetricType.HEART_RATE) if sport_type in _PREFERRED_METRIC else ()
    return [zone_set for metric in metrics if (zone_set := zone_set_for(zone_sets, sport_type, metric)) is not None]


def _get_metric_value(split: SplitResult, zone_set) -> float | None:
    """Extract the split's metric value for the given zone set's metric type."""
    mt = zone_set.metric_type
    if isinstance(mt, str):
        mt = ZoneMetricType(mt)

    if mt == ZoneMetricType.POWER:
        return float(split.avg_power) if split.avg_power is not None else None
    elif mt == ZoneMetricType.HEART_RATE:
        return float(split.avg_hr) if split.avg_hr is not None else None
    elif mt == ZoneMetricType.PACE:
        if split.avg_pace is None:
            return None
        sec_per_km = clock_seconds(split.avg_pace)
        if sec_per_km is None or sec_per_km <= 0:
            return None
        # Return speed in m/s for ratio calculation
        return 1000.0 / sec_per_km
    return None


def _compute_ratio(value: float, zone_set) -> float:
    """Compute the ratio of a metric value to its threshold.

    For pace zones, both value and threshold are converted to speed first,
    so the ratio is speed/threshold_speed (higher = harder = higher zone).
    For power and HR, ratio = value/threshold_value (higher = harder).
    """
    mt = zone_set.metric_type
    if isinstance(mt, str):
        mt = ZoneMetricType(mt)

    if mt == ZoneMetricType.PACE:
        # threshold_value is now stored as m/s
        return value / zone_set.threshold_value  # value is already speed in m/s
    else:
        return value / zone_set.threshold_value


def _resolve_zone(ratio: float, zones: list) -> str | None:
    """Find which zone a ratio falls into.

    Match: lower <= ratio < upper (or >= lower if upper is None).
    """
    for zone in zones:
        name, lower, upper = zone_fields(zone)
        if upper is None:
            if ratio >= lower:
                return name
        else:
            if lower <= ratio < upper:
                return name
    return None


def _is_low_zone(
    dominant_zone: str,
    zones: list,
    metric_type: ZoneMetricType,
    *,
    karvonen_max_hr: int | None = None,
    hr_low_upper: float | None = None,
) -> bool:
    """Check if a zone is 'low' (upper boundary <= metric-specific threshold).

    For PERCENTAGE_OF_THRESHOLD zones the upper bound is already a fraction
    and compares directly. For ABSOLUTE_BPM (Karvonen) zones the upper bound
    is in bpm; we normalise by `karvonen_max_hr` before comparing to the
    fractional cutoff.
    """
    threshold = _LOW_ZONE_UPPER.get(metric_type, 0.85)
    if hr_low_upper is not None and metric_type == ZoneMetricType.HEART_RATE:
        threshold = hr_low_upper
    for zone in zones:
        name, _lower, upper = zone_fields(zone)
        if name != dominant_zone:
            continue
        if upper is None:
            return False
        if karvonen_max_hr is not None and karvonen_max_hr > 0:
            return (upper / karvonen_max_hr) <= threshold
        return upper <= threshold
    return False


def _is_hr_set(zone_set) -> bool:
    metric = zone_set.metric_type
    return (ZoneMetricType(metric) if isinstance(metric, str) else metric) == ZoneMetricType.HEART_RATE


def classify_splits(
    splits: list[SplitResult],
    sport_type: SportType,
    zone_sets: list,
    *,
    min_duration: int = _MIN_DURATION,
    hr_min_duration: int = _MIN_DURATION,
    hr_low_upper: float | None = None,
) -> list[SplitResult]:
    """Classify each split's dominant_zone and split_type using training zones.

    Zone sets should be the current TrainingZones view objects (or duck-typed
    equivalents with sport, metric_type, threshold_value, and zones attributes).
    Only sets belonging to the activity's own sport are used; when none apply,
    falls through to classify_splits_zonefree — another sport's zones say
    nothing about this activity, but the median heuristic still can.

    Mutates and returns the same list with dominant_zone and split_type populated.

    The keywords are the session parts' (``session_parts``), and their defaults are the lap
    rule above. ``min_duration`` is the shortest split zoned at all, ``hr_min_duration`` the
    shortest zoned by heart rate (HR lags a short effort by about a minute, E-S63), and
    ``hr_low_upper`` replaces the heart-rate low line of a threshold-percentage set (E-S119: HR
    Z2 is the aerobic zone; a Karvonen set keeps its line). Without zones for the sport, the
    median rule takes ``min_duration`` too.
    """
    if not splits:
        return splits

    zone_sets_tried = _zone_sets_tried(zone_sets, sport_type)
    if not zone_sets_tried:
        return classify_splits_zonefree(splits, sport_type, min_duration=min_duration)

    # --- Pass 1: Assign dominant_zone, and remember which set named it ---
    # A zone name means something only inside its own set: HR Z2 (81-90 % of LTHR) is
    # work by the HR rule, power Z2 (55-75 % of FTP) is low. A lap without the preferred
    # metric (a ride without a power meter) is zoned from the HR set, and checking that
    # name against the power list read its reps as recovery (BH-20).
    zoning_set: dict[int, Any] = {}
    for i, split in enumerate(splits):
        if split.duration_seconds < min_duration:
            split.dominant_zone = None
            continue

        zone_name = None

        # Try preferred metric, then fall back to HR if it didn't resolve.
        for zone_set in zone_sets_tried:
            if split.duration_seconds < hr_min_duration and _is_hr_set(zone_set):
                continue
            val = _get_metric_value(split, zone_set)
            if val is not None:
                zone_name = _resolve_zone(_compute_ratio(val, zone_set), zone_set.zones)
            if zone_name is not None:
                zoning_set[i] = zone_set
                break

        split.dominant_zone = zone_name

    # --- Pass 2: Derive split_type from dominant_zone + position ---
    low: dict[int, bool] = {}
    for i, split in enumerate(splits):
        if split.dominant_zone is None:
            continue
        zone_set = zoning_set[i]
        metric = zone_set.metric_type
        if isinstance(metric, str):
            metric = ZoneMetricType(metric)
        low[i] = _is_low_zone(
            split.dominant_zone,
            zone_set.zones,
            metric,
            # Karvonen rows carry karvonen_max_hr; legacy/percentage rows do not.
            karvonen_max_hr=getattr(zone_set, "karvonen_max_hr", None),
            # The override is a fraction of LTHR (E-S119); a Karvonen set's bounds are of max
            # heart rate, so it keeps its own line.
            hr_low_upper=None if getattr(zone_set, "karvonen_max_hr", None) else hr_low_upper,
        )
    # A low split is a warm-up, cool-down or recovery only beside work: with no work split in
    # the activity there is nothing to warm up for, and each zoned split is "unclassified"
    # (E-S155, the lap-side twin of E-S132). Never None: a swim whose laps carry no type
    # reads its swim-speed stream instead (``bout_detector.detect_bouts``). A single easy lap
    # was a "warmup" and ten easy laps a warm-up, eight blanks and a cool-down (D-5).
    some_work = not all(low.values())
    for i, split in enumerate(splits):
        if i not in low:
            split.split_type = "unclassified"
        elif not low[i]:
            split.split_type = "work"
        elif not some_work:
            split.split_type = "unclassified"
        elif i == 0:
            split.split_type = "warmup"
        elif i == len(splits) - 1:
            split.split_type = "cooldown"
        else:
            split.split_type = "recovery"

    # --- Pass 3: Reclassify recovery not adjacent to work ---
    for i, split in enumerate(splits):
        if split.split_type != "recovery":
            continue
        prev_is_work = i > 0 and splits[i - 1].split_type == "work"
        next_is_work = i < len(splits) - 1 and splits[i + 1].split_type == "work"
        if not (prev_is_work or next_is_work):
            split.split_type = "unclassified"

    return splits


def classify_splits_zonefree(
    splits: list[SplitResult],
    sport_type: SportType,
    *,
    min_duration: int = _MIN_DURATION,
) -> list[SplitResult]:
    """Classify splits without training zones using a median-based heuristic.

    Uses avg_power for BIKE, avg_pace (converted to speed) for RUN/SWIM.
    Mutates and returns the same list with split_type populated.
    """
    if not splits:
        return splits

    # --- Select metric extractor based on sport ---
    def _extract_metric(split: SplitResult) -> float | None:
        if sport_type == SportType.BIKE:
            return float(split.avg_power) if split.avg_power is not None else None
        elif sport_type in (SportType.RUN, SportType.SWIM):
            if split.avg_pace is None:
                return None
            sec_per_km = clock_seconds(split.avg_pace)
            if sec_per_km is None or sec_per_km <= 0:
                return None
            return 1000.0 / sec_per_km  # speed m/s — higher = harder
        return None

    # Collect metric values from qualifying splits
    metric_values: list[float] = []
    for split in splits:
        if split.duration_seconds >= min_duration:
            val = _extract_metric(split)
            if val is not None:
                metric_values.append(val)

    # Guard: need at least 3 values with variation
    if len(metric_values) < 3 or len(set(metric_values)) <= 1:
        for s in splits:
            s.split_type = "unclassified"
        return splits

    median_val = statistics.median(metric_values)

    # --- Pass 1: high/low classification ---
    for split in splits:
        if split.duration_seconds < min_duration:
            split.dominant_zone = None
            split.split_type = None
            continue

        val = _extract_metric(split)
        if val is None:
            split.dominant_zone = None
            split.split_type = None
            continue

        split.dominant_zone = "high" if val > median_val else "low"

    # --- Pass 2: positional split_type ---
    for i, split in enumerate(splits):
        if split.dominant_zone is None:
            split.split_type = "unclassified"
            continue

        is_low = split.dominant_zone == "low"
        is_first = i == 0
        is_last = i == len(splits) - 1

        if is_first and is_low:
            split.split_type = "warmup"
        elif is_last and is_low:
            split.split_type = "cooldown"
        elif is_low:
            split.split_type = "recovery"
        else:
            split.split_type = "work"

    # --- Pass 3: orphaned recovery reclassification ---
    for i, split in enumerate(splits):
        if split.split_type != "recovery":
            continue
        prev_is_work = i > 0 and splits[i - 1].split_type == "work"
        next_is_work = i < len(splits) - 1 and splits[i + 1].split_type == "work"
        if not (prev_is_work or next_is_work):
            split.split_type = "unclassified"

    return splits
