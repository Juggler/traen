import pytest

from traen.transformers.zones import (
    compute_split_zone_distribution,
    compute_zone_distribution,
    value_to_zone,
)

BIKE_POWER_ZONES = [
    {"name": "Z1", "lower": 0.0, "upper": 0.55},
    {"name": "Z2", "lower": 0.55, "upper": 0.75},
    {"name": "Z3", "lower": 0.75, "upper": 0.90},
    {"name": "Z4", "lower": 0.90, "upper": 1.05},
    {"name": "Z5", "lower": 1.05, "upper": 1.20},
    {"name": "Z6", "lower": 1.20, "upper": None},
]

FRIEL_HR_ZONES = [
    {"name": "Z1", "lower": 0.0, "upper": 0.81},
    {"name": "Z2", "lower": 0.81, "upper": 0.90},
    {"name": "Z3", "lower": 0.90, "upper": 0.94},
    {"name": "Z4", "lower": 0.94, "upper": 1.00},
    {"name": "Z5a", "lower": 1.00, "upper": 1.03},
    {"name": "Z5b", "lower": 1.03, "upper": 1.06},
    {"name": "Z5c", "lower": 1.06, "upper": None},
]


def test_value_to_zone_power_z2():
    assert value_to_zone(200, 350, BIKE_POWER_ZONES) == "Z2"  # 57%


def test_value_to_zone_power_z6():
    assert value_to_zone(450, 350, BIKE_POWER_ZONES) == "Z6"  # 128%


def test_value_to_zone_hr_z5a():
    assert value_to_zone(170, 168, FRIEL_HR_ZONES) == "Z5a"  # 101%


def test_value_to_zone_hr_z5c():
    assert value_to_zone(185, 168, FRIEL_HR_ZONES) == "Z5c"  # 110%


def test_value_to_zone_zero_threshold():
    assert value_to_zone(100, 0, BIKE_POWER_ZONES) == BIKE_POWER_ZONES[0]["name"]


def test_compute_zone_distribution_returns_minutes():
    # 120 seconds Z1-level HR, 60 seconds Z4-level HR
    hr_stream = [100] * 120 + [165] * 60  # lthr=168
    result = compute_zone_distribution(hr_stream, 168, FRIEL_HR_ZONES)
    assert result["Z1"] == pytest.approx(2.0)  # 120s = 2min
    assert result["Z4"] == pytest.approx(1.0)  # 60s = 1min


def test_compute_split_zone_distribution_returns_seconds():
    stream = [200] * 30 + [350] * 30  # ftp=350 → Z2 for 30s, Z4 for 30s
    result = compute_split_zone_distribution(stream, 350, BIKE_POWER_ZONES)
    assert result["Z2"] == 30  # 200W/350 = 57% → Z2
    assert result["Z4"] == 30  # 350W/350 = 100% → Z4


# --- BH-70: a value no zone holds -----------------------------------------------------
#: A set whose first zone does not start at 0 (a custom set), with a
#: gap between its second and third zones.
GAPPED_ZONES = [
    {"name": "Light", "lower": 0.30, "upper": 0.40},
    {"name": "Moderate", "lower": 0.40, "upper": 0.60},
    {"name": "Vigorous", "lower": 0.65, "upper": None},
]


def test_a_value_below_the_first_zone_is_in_the_first_zone():
    """Warm-up HR below a set's first zone used to land in its open TOP zone."""
    assert value_to_zone(20, 100, GAPPED_ZONES) == "Light"
    assert compute_zone_distribution([20] * 60, 100, GAPPED_ZONES) == {"Light": 1.0}


def test_a_value_in_a_gap_between_zones_is_in_the_zone_below_it():
    assert value_to_zone(62, 100, GAPPED_ZONES) == "Moderate"
