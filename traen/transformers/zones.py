"""Zone utility functions — resolve values against stored zone boundaries.

Functions accept zone boundaries as either:
- a list of dicts (legacy): [{"name": "Z1", "lower": 0.0, "upper": 0.55}, ...]
- a list of `ZoneBoundary` Pydantic objects (current).

For Karvonen rows (basis=ABSOLUTE_BPM in the parent TrainingZones), boundaries
are absolute bpm and the parent's threshold_value is 1.0, so the standard
`pct = value / threshold` math still produces the right zone mapping.

:func:`zone_set_for` is the one rule for which of the athlete's zone sets an activity reads.
"""

from __future__ import annotations

#: The sports with a zone surface of their own. Heart rate differs between exercise modes at
#: maximal and submaximal intensities alike (E-S158), so an activity of any other sport (a hike,
#: rowing, hand cycling) reads no sport's zones: no zone minutes, and its laps go to the zone-free
#: rule.
ZONED_SPORTS = frozenset({"bike", "run", "swim"})


def zone_set_for(zone_sets, sport: str, metric: str):
    """The athlete's zone set for the activity's own ``sport`` and ``metric`` (``power``,
    ``heart_rate`` or ``pace``; a ``SportType`` or ``ZoneSport`` compares as its word), or None.

    The one selector the transform's zone readers share: the lap typing
    (``interval_detector.classify_splits``), the band reader's set (``garmin._band_zones``) and the
    zone minutes (``garmin._sport_zone_tables``). Own sport only: an FTP says nothing about a swim
    and ``lthr_bike`` is not ``lthr_run``, and a sport outside :data:`ZONED_SPORTS` gets none. The
    first set of the pair wins (the zones view holds one per sport and metric).

    A Karvonen set (:func:`is_bpm_set`) is returned as it is: its bounds are bpm, so a reader that
    takes bounds as fractions of an anchor refuses it, and only the lap typing reads it, in bpm.
    """
    if sport not in ZONED_SPORTS:
        return None
    for zone_set in zone_sets or ():
        if zone_set.sport == sport and zone_set.metric_type == metric:
            return zone_set
    return None


def is_bpm_set(zone_set) -> bool:
    """Whether a zone set is a Karvonen set, its bounds absolute bpm (``karvonen_max_hr`` set)."""
    return getattr(zone_set, "karvonen_max_hr", None) is not None


def zone_fields(zone) -> tuple[str, float, float | None]:
    """Return (name, lower, upper) for either a dict or a Pydantic ZoneBoundary; a dict with no
    ``upper`` is an open top zone."""
    if isinstance(zone, dict):
        return zone["name"], zone["lower"], zone.get("upper")
    return zone.name, zone.lower, zone.upper


def value_to_zone(value: int | float, threshold: int | float, zones: list) -> str:
    """Map a value to a zone name using stored zone boundaries and a threshold.

    ``zones`` run low to high. A value no zone holds goes to the highest zone whose lower
    bound it reaches: below the first zone's lower bound, the first zone; in a gap between
    two zones, the zone below the gap; above every bound, the last. Every shipped default
    starts at 0.0 with no gaps, but a Karvonen-style or custom set does not, and the open
    top zone used to take a warm-up's HR below its first zone (BH-70).
    """
    if threshold <= 0:
        name, _, _ = zone_fields(zones[0])
        return name
    pct = value / threshold
    below, _, _ = zone_fields(zones[0])
    for zone in zones:
        name, lower, upper = zone_fields(zone)
        if pct < lower:
            return below
        if upper is None or pct < upper:
            return name
        below = name
    return below  # above all boundaries


def compute_zone_distribution(stream: list[int], threshold: int, zones: list) -> dict[str, float]:
    """Time in zone from second-by-second data, in minutes per zone: the seconds of
    :func:`compute_split_zone_distribution`, to the tenth of a minute."""
    return {z: round(s / 60, 1) for z, s in compute_split_zone_distribution(stream, threshold, zones).items()}


def compute_split_zone_distribution(stream: list[int], threshold: int | float, zones: list) -> dict[str, int]:
    """Seconds per zone of a per-second stream (a split's, or a session's), the zones that hold
    none left out; nothing without a threshold to read the stream against."""
    if threshold <= 0:
        return {}
    zone_seconds: dict[str, int] = {zone_fields(z)[0]: 0 for z in zones}
    for val in stream:
        zone_name = value_to_zone(val, threshold, zones)
        zone_seconds[zone_name] += 1
    return {z: s for z, s in zone_seconds.items() if s > 0}
