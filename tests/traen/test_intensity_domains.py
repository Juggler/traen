"""The one intensity-domain table per sport (session stimulus W4a, decision D4).

The table (`traen/intensity_domains.py`) maps every zone of every served zone system to
one domain and one label; the audit's distribution rolls up through it, and the executed
band reader bands every second through it. These tests pin the table to the alignment
doc's maps, the half-open reading of the bounds, and the band reader's boundaries per
sport (0.85 and 0.95 of CSS, 0.75 and 0.90 of FTP, 0.88 and 0.94 of threshold speed).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest

import traen.analytics.audit.constants as audit_constants
from traen.intensity_domains import (
    DOMAIN_TABLE,
    INTENSITY_LABELS,
    SCHEMA_FOR_STREAM,
    IntensityDomain,
    band_at,
    domain_bands,
    zone_class,
)
from traen.transformers.bout_detector import _classify_band, band_cuts, detect_bouts
from traen.transformers.garmin import _band_zones
from traen.transformers.threshold_resolver import ResolvedThresholds, resolve_thresholds
from traen.zone_defaults import _DEFAULTS_MAP

_REPO = Path(__file__).resolve().parents[2]

# The alignment doc's maps (WHAT › W4a), zone for zone: (domain, label).
_FRIEL = {
    "Z1": ("low", "endurance"),
    "Z2": ("low", "endurance"),
    "Z3": ("mid", "tempo"),
    "Z4": ("mid", "threshold"),
    "Z5a": ("high", "threshold"),
    "Z5b": ("high", "vo2max"),
    "Z5c": ("high", "vo2max"),
}
_DOC_MAPS = {
    ("bike", "power"): {
        "Z1": ("low", "endurance"),
        "Z2": ("low", "endurance"),
        "Z3": ("mid", "tempo"),
        "Z4": ("mid", "threshold"),
        "Z5": ("high", "vo2max"),
        "Z6": ("high", "vo2max"),
    },
    ("run", "pace"): _FRIEL,
    ("run", "heart_rate"): _FRIEL,
    ("bike", "heart_rate"): _FRIEL,
    ("swim", "pace"): {
        "Recovery": ("low", "endurance"),
        "Endurance": ("low", "endurance"),
        "Threshold": ("mid", "threshold"),
        "VO2max": ("high", "vo2max"),
        "Sprint": ("high", "sprint"),
    },
}


class TestTheTable:
    def test_every_zone_of_every_served_zone_set_has_exactly_one_domain_and_label(self):
        assert set(DOMAIN_TABLE) == set(_DEFAULTS_MAP)
        for key, defaults in _DEFAULTS_MAP.items():
            names = [zone["name"] for zone in defaults]
            assert list(DOMAIN_TABLE[key]) == names, key
            for name in names:
                klass = zone_class(key, name)
                assert klass.domain in get_args(IntensityDomain)
                assert klass.label in INTENSITY_LABELS

    def test_the_table_is_the_doc_s_maps(self):
        for key, expected in _DOC_MAPS.items():
            got = {name: (k.domain, k.label) for name, k in DOMAIN_TABLE[key].items()}
            assert got == expected, key

    def test_the_rollup_is_derived_from_the_table_and_no_copy_is_left(self):
        assert not hasattr(audit_constants, "THREE_ZONE_ROLLUP")
        offenders = [
            str(path.relative_to(_REPO))
            for path in (_REPO / "traen").rglob("*.py")
            if "THREE_ZONE_ROLLUP =" in path.read_text(encoding="utf-8")
            or "THREE_ZONE_ROLLUP:" in path.read_text(encoding="utf-8")
        ]
        assert offenders == []

    def test_a_sub_zone_keeps_its_zone_s_class(self):
        assert zone_class(("bike", "power"), "Z2-high") == zone_class(("bike", "power"), "Z2")

    def test_an_unknown_zone_name_is_a_key_error(self):
        with pytest.raises(KeyError):
            zone_class(("swim", "pace"), "Z3")
        with pytest.raises(KeyError):
            zone_class(("run", "pace"), "Z6")

    def test_bounds_are_half_open(self):
        bands = domain_bands(("bike", "power"))
        assert band_at(bands, 0.7499).name == "Z2"
        assert band_at(bands, 0.75).name == "Z3"
        assert band_at(bands, 0.755).name == "Z3"  # Coggan's published 75/76 gap leaves no hole
        assert band_at(bands, 1.05).name == "Z5"
        assert band_at(bands, 3.0).name == "Z6"

    def test_an_athlete_zone_set_supplies_the_bounds_and_keeps_the_classes(self):
        moved = [
            {"name": "Z1", "lower": 0.0, "upper": 0.55},
            {"name": "Z2", "lower": 0.55, "upper": 0.78},
            {"name": "Z3", "lower": 0.78, "upper": 0.90},
            {"name": "Z4", "lower": 0.90, "upper": 1.05},
            {"name": "Z5", "lower": 1.05, "upper": 1.20},
            {"name": "Z6", "lower": 1.20, "upper": None},
        ]
        bands = domain_bands(("bike", "power"), {("bike", "power"): moved})
        assert band_at(bands, 0.76).name == "Z2"
        assert band_at(bands, 0.76).label == "endurance"
        assert band_at(domain_bands(("bike", "power")), 0.76).label == "tempo"

    def test_every_band_reader_stream_reads_a_served_zone_system(self):
        assert set(SCHEMA_FOR_STREAM.values()) == set(DOMAIN_TABLE)


def _thresholds(sport: str, metric: str, upper: float, lower_fraction: float) -> ResolvedThresholds:
    return ResolvedThresholds(
        lower_boundary=upper * lower_fraction,
        upper_boundary=upper,
        metric=metric,  # type: ignore[arg-type]
        sport=sport,  # type: ignore[arg-type]
        upper_source="anchor",
        lower_source="proxy",
        lower_basis="fixed_fraction_proxy",
    )


def _band(thresholds: ResolvedThresholds, fraction: float) -> str:
    return _classify_band(thresholds.upper_boundary * fraction, band_cuts(thresholds))


class TestTheBandReaderPerSport:
    """The executed band reader reads the sport's table (D4), at each boundary."""

    def test_swim_at_0_85_and_0_95_of_css(self):
        swim = _thresholds("swim", "speed", 1.25, 0.85)
        assert _band(swim, 0.849) == "easy"
        assert _band(swim, 0.85) == "endurance"
        assert _band(swim, 0.90) == "endurance"  # the generic table read this tempo (P3)
        assert _band(swim, 0.949) == "endurance"
        assert _band(swim, 0.95) == "near_threshold"
        assert _band(swim, 1.019) == "near_threshold"
        assert _band(swim, 1.02) == "above_threshold"
        assert _band(swim, 1.08) == "sprint"

    def test_bike_power_at_0_75_and_0_90_of_ftp(self):
        bike = _thresholds("bike", "power", 280.0, 0.75)
        assert _band(bike, 0.749) == "easy"
        assert _band(bike, 0.75) == "tempo"
        assert _band(bike, 0.80) == "tempo"  # the generic table read this endurance (P3)
        assert _band(bike, 0.899) == "tempo"
        assert _band(bike, 0.90) == "near_threshold"
        assert _band(bike, 0.93) == "near_threshold"  # the generic table read this tempo (P3)
        assert _band(bike, 1.049) == "near_threshold"
        assert _band(bike, 1.05) == "above_threshold"
        assert _band(bike, 1.30) == "above_threshold"

    def test_run_speed_at_0_88_and_0_94_of_threshold(self):
        run = _thresholds("run", "speed", 4.0, 0.78)
        assert _band(run, 0.779) == "easy"
        assert _band(run, 0.85) == "endurance"  # the generic table read this tempo (P3)
        assert _band(run, 0.879) == "endurance"
        assert _band(run, 0.88) == "tempo"
        assert _band(run, 0.939) == "tempo"
        assert _band(run, 0.94) == "near_threshold"
        assert _band(run, 1.029) == "near_threshold"  # Z5a is threshold work by convention
        assert _band(run, 1.03) == "above_threshold"

    def test_the_hr_zone_sets_band_zone_for_zone_like_the_pace_zones(self):
        bike_hr = _thresholds("bike", "heart_rate", 170.0, 0.81)
        assert _band(bike_hr, 0.80) == "easy"
        assert _band(bike_hr, 0.85) == "endurance"
        assert _band(bike_hr, 0.92) == "tempo"
        assert _band(bike_hr, 0.97) == "near_threshold"
        assert _band(bike_hr, 1.02) == "near_threshold"
        assert _band(bike_hr, 1.04) == "above_threshold"
        run_hr = _thresholds("run", "heart_rate", 175.0, 0.85)
        assert _band(run_hr, 0.87) == "endurance"
        assert _band(run_hr, 0.92) == "tempo"
        assert _band(run_hr, 0.99) == "near_threshold"

    def test_an_individual_lt1_moves_the_easy_boundary(self):
        """Below the lower boundary a sample is easy whatever its zone; an individual LT1
        below the bike's Z2/Z3 cut makes its easy-zone seconds above it endurance."""
        thresholds = resolve_thresholds("bike", {"ftp": 300.0, "lt1_power": 210.0})
        assert thresholds is not None and thresholds.lower_basis == "individual_first_threshold_anchor"
        cuts = band_cuts(thresholds)
        assert _classify_band(205.0, cuts) == "easy"
        assert _classify_band(216.0, cuts) == "endurance"  # 0.72 of FTP: Z2, above LT1
        assert _classify_band(230.0, cuts) == "tempo"

    def test_a_relative_stream_bands_like_an_absolute_one(self):
        """The plan side renders a stream in relative units (1.0 = the anchor)."""
        relative = _thresholds("run", "speed", 1.0, 0.78)
        absolute = _thresholds("run", "speed", 4.2, 0.78)
        for fraction in (0.7, 0.8, 0.9, 0.97, 1.05, 1.2):
            assert _band(relative, fraction) == _band(absolute, fraction)

    def test_the_structural_sprint_rule_is_unchanged(self):
        bike = _thresholds("bike", "power", 250.0, 0.75)
        stream = [100.0] * 60 + [400.0] * 10 + [100.0] * 60
        result = detect_bouts(stream, bike)
        sprints = [bout for bout in result.work_bouts if bout.dominant_band == "sprint"]
        assert sprints and sprints[0].band_time["sprint"] == sprints[0].duration_seconds

    def test_an_athlete_zone_set_reaches_the_band_reader(self):
        bike = _thresholds("bike", "power", 200.0, 0.75)
        moved = [
            {"name": "Z1", "lower": 0.0, "upper": 0.55},
            {"name": "Z2", "lower": 0.55, "upper": 0.75},
            {"name": "Z3", "lower": 0.75, "upper": 0.85},
            {"name": "Z4", "lower": 0.85, "upper": 1.05},
            {"name": "Z5", "lower": 1.05, "upper": 1.20},
            {"name": "Z6", "lower": 1.20, "upper": None},
        ]
        assert _classify_band(176.0, band_cuts(bike)) == "tempo"
        assert _classify_band(176.0, band_cuts(bike, moved)) == "near_threshold"


class TestTheTransformerPassesTheServedZoneSet:
    def _set(self, sport, metric, zones, **extra):
        return SimpleNamespace(sport=sport, metric_type=metric, zones=zones, **extra)

    def test_the_matching_percent_set_is_used(self):
        zones = [dict(z) for z in _DEFAULTS_MAP[("run", "pace")]]
        sets = [self._set("bike", "power", []), self._set("run", "pace", zones)]
        assert _band_zones(sets, "run", "speed") == zones

    def test_no_set_or_an_absolute_bpm_set_reads_the_defaults(self):
        assert _band_zones(None, "run", "speed") is None
        karvonen = [{"name": "Light", "lower": 110, "upper": 130}]
        sets = [self._set("run", "heart_rate", karvonen, karvonen_max_hr=190)]
        assert _band_zones(sets, "run", "heart_rate") is None
