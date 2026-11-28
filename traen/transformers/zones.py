"""Zone utility functions — resolve values against stored zone boundaries.

Functions accept zone boundaries as either:
- a list of dicts (legacy): [{"name": "Z1", "lower": 0.0, "upper": 0.55}, ...]
- a list of `ZoneBoundary` Pydantic objects (current).

For Karvonen rows (basis=ABSOLUTE_BPM in the parent TrainingZones), boundaries
are absolute bpm and the parent's threshold_value is 1.0, so the standard
`pct = value / threshold` math still produces the right zone mapping.
"""

from __future__ import annotations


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


def compute_zone_percentages(zone_dist: dict[str, float]) -> dict[str, float]:
    """Convert zone minutes to percentages.

    Adds composite keys for low-intensity (Z1+Z2) and high-intensity grouping.
    Works with any zone naming scheme.
    """
    total = sum(zone_dist.values())
    if total == 0:
        return {}

    result: dict[str, float] = {}
    for zone, minutes in zone_dist.items():
        result[zone] = round((minutes / total) * 100, 1)

    # Composite keys — sum whatever Z1/Z2 zones exist
    z1 = result.get("Z1", 0.0)
    z2 = result.get("Z2", 0.0)
    result["Z1+Z2"] = round(z1 + z2, 1)

    # High intensity: Z4+ for power, Z4+Z5a-Z5c for HR
    high = sum(v for k, v in result.items() if k.startswith(("Z4", "Z5", "Z6")) and "+" not in k)
    result["Z4+"] = round(high, 1)

    return result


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
