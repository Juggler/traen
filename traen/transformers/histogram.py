"""Compute fine-grained intensity histograms from per-second FIT streams.

Produces a sparse dict of {bin_floor: seconds} for later aggregation
by the get_training_distribution tool.
"""

from __future__ import annotations

# Power: 5W bins, floor 50W, ceiling 600W
_POWER_BIN_WIDTH = 5
_POWER_FLOOR = 50
_POWER_CEILING = 600

# Speed: 0.1 m/s bins, floor 1.0, ceiling 6.5
_SPEED_BIN_WIDTH = 0.1
_SPEED_FLOOR = 1.0
_SPEED_CEILING = 6.5


def compute_intensity_histogram(
    stream: list[int] | list[float],
    metric: str,
) -> dict:
    """Compute a sparse intensity histogram from a per-second stream.

    Args:
        stream: Per-second values (watts for power, m/s for speed).
        metric: "power" or "speed".

    Returns:
        Dict with keys: metric, unit, bin_width, bins.
        bins is a sparse dict of {bin_floor_str: seconds_int}.
    """
    if metric == "power":
        bin_width = _POWER_BIN_WIDTH
        floor = _POWER_FLOOR
        ceiling = _POWER_CEILING
        unit = "watts"
    elif metric == "speed":
        bin_width = _SPEED_BIN_WIDTH
        floor = _SPEED_FLOOR
        ceiling = _SPEED_CEILING
        unit = "m/s"
    else:
        raise ValueError(f"Unknown metric: {metric}")

    floor_cap = f"<{floor}"
    ceiling_cap = f">{ceiling}"

    bins: dict[str, int] = {}
    for val in stream:
        if val < floor:
            key = floor_cap
        elif val > ceiling:
            key = ceiling_cap
        else:
            # Snap to bin floor
            if metric == "power":
                bin_floor = (int(val) // bin_width) * bin_width
                key = str(bin_floor)
            else:
                # Speed: round down to nearest 0.1
                bin_floor = int(round(val / bin_width, 8)) * bin_width
                key = str(round(bin_floor, 1))
        bins[key] = bins.get(key, 0) + 1

    return {
        "metric": metric,
        "unit": unit,
        "bin_width": bin_width,
        "bins": bins,
    }


def bin_value(key: str, width: float) -> float | None:
    """The value one bin of :func:`compute_intensity_histogram` stands for, the one reading of
    its keys: a bin's middle (floor + width / 2), the open top bin (``">ceiling"``) just past its
    edge (edge + width), and the open bottom bin (``"<floor"``) half its edge. A reader that
    treats the bottom bin as standing or walking skips a ``"<"`` key before it asks. None for a
    key this writer never writes."""
    try:
        if key.startswith("<"):
            return float(key[1:]) / 2
        if key.startswith(">"):
            return float(key[1:]) + width
        return float(key) + width / 2
    except ValueError:
        return None
