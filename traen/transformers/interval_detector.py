"""Interval detection — classifies split types using athlete training zones."""

from __future__ import annotations

import statistics
from typing import Any

from traen.clock_text import clock_seconds
from traen.db.models import ZoneMetricType, ZoneSport
from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.zones import zone_fields

# Sports with a zone surface of their own. An activity of one of these sports
# may only be classified against its own sport's zone sets — an FTP says
# nothing about a swim, and lthr_bike != lthr_run. Sports outside this map
# (strength, hike, ...) never get their own sets and may borrow any sport's
# HR set: HR is the only metric whose meaning survives the crossing.
_SPORT_TO_ZONE_SPORT: dict[SportType, ZoneSport] = {
    SportType.BIKE: ZoneSport.BIKE,
    SportType.RUN: ZoneSport.RUN,
    SportType.SWIM: ZoneSport.SWIM,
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


def _select_zone_sets(zone_sets, sport_type: SportType):
    """Pick preferred and fallback zone set for the activity's own sport.

    Selection is sport-scoped: the all-sport projection otherwise leaks one
    sport's zones onto another's activities (a run HR set classifying a bike
    ride), and a lone swim CSS set used to force every bike ride down the
    zoned path to come out all-unclassified. Sports without their own zone
    surface (see _SPORT_TO_ZONE_SPORT) still take any sport's HR set.

    Returns (preferred, fallback) — either may be None.
    """
    own_zone_sport = _SPORT_TO_ZONE_SPORT.get(sport_type)

    by_metric = {}
    for zs in zone_sets:
        if own_zone_sport is not None:
            zs_sport = zs.sport if not isinstance(zs.sport, str) else ZoneSport(zs.sport)
            if zs_sport != own_zone_sport:
                continue
        mt = zs.metric_type
        if isinstance(mt, str):
            mt = ZoneMetricType(mt)
        by_metric[mt] = zs

    preferred_metric = {
        SportType.BIKE: ZoneMetricType.POWER,
        SportType.RUN: ZoneMetricType.PACE,
        SportType.SWIM: ZoneMetricType.PACE,
    }.get(sport_type)

    preferred = by_metric.get(preferred_metric) if preferred_metric else None
    fallback = by_metric.get(ZoneMetricType.HEART_RATE)

    # If no preferred metric defined for this sport, use HR as primary
    if preferred is None and fallback is not None:
        return fallback, None

    return preferred, fallback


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

    preferred, fallback = _select_zone_sets(zone_sets, sport_type)

    if preferred is None and fallback is None:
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
        for zone_set in (preferred, fallback):
            if zone_set is None:
                continue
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
    for i, split in enumerate(splits):
        if split.dominant_zone is None:
            split.split_type = "unclassified"
            continue

        zone_set = zoning_set[i]
        metric = zone_set.metric_type
        if isinstance(metric, str):
            metric = ZoneMetricType(metric)
        is_low = _is_low_zone(
            split.dominant_zone,
            zone_set.zones,
            metric,
            # Karvonen rows carry karvonen_max_hr; legacy/percentage rows do not.
            karvonen_max_hr=getattr(zone_set, "karvonen_max_hr", None),
            # The override is a fraction of LTHR (E-S119); a Karvonen set's bounds are of max
            # heart rate, so it keeps its own line.
            hr_low_upper=None if getattr(zone_set, "karvonen_max_hr", None) else hr_low_upper,
        )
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
