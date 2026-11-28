"""IntensityTarget and resolve (``traen.intensity_resolver``), with coverage for the
threshold_pace -> threshold_speed normalisation (CHALLENGE B) and the explicit
watt-band the exporter consumes (CHALLENGE B/C)."""

import pytest

from traen.intensity_resolver import IntensityTarget, intensity_fraction, resolve


def _make_profile(**kwargs):
    # Keys match zones_view.build_threshold_dict output (resting_hr/max_hr are
    # carried harmlessly for parity with the source fixture; the resolver ignores
    # everything except the `of`-referenced threshold).
    defaults = {
        "ftp": 350,
        "lthr_bike": 168,
        "lthr_run": 175,
        "threshold_speed": 4.0,
        "css": 1.316,
        "resting_hr": 42,
        "max_hr": 190,
    }
    defaults.update(kwargs)
    return defaults


def _make_zone_sets():
    """Minimal zone set dicts in the to_resolver_dict shape (CHALLENGE C)."""
    return {
        ("bike", "power"): [
            {"name": "Z1", "lower": 0.0, "upper": 0.55},
            {"name": "Z2", "lower": 0.55, "upper": 0.75},
            {"name": "Z3", "lower": 0.75, "upper": 0.90},
            {"name": "Z4", "lower": 0.90, "upper": 1.05},
            {"name": "Z5", "lower": 1.05, "upper": 1.20},
            {"name": "Z6", "lower": 1.20, "upper": None},
        ],
    }


class TestResolveZoneMode:
    def test_zone_returns_range(self):
        target = IntensityTarget(zone="Z2", of="ftp")
        result = resolve(target, _make_profile(), _make_zone_sets())
        # Z2 = 55-75% of FTP 350 = 192.5 - 262.5
        assert result["lower"] == pytest.approx(192.5)
        assert result["upper"] == pytest.approx(262.5)

    def test_sub_zone_low(self):
        target = IntensityTarget(zone="Z2-low", of="ftp")
        result = resolve(target, _make_profile(), _make_zone_sets())
        z2_range = 262.5 - 192.5  # 70
        assert result["lower"] == pytest.approx(192.5)
        assert result["upper"] == pytest.approx(192.5 + z2_range / 3, abs=0.1)

    def test_sub_zone_high(self):
        target = IntensityTarget(zone="Z2-high", of="ftp")
        result = resolve(target, _make_profile(), _make_zone_sets())
        z2_range = 262.5 - 192.5
        assert result["lower"] == pytest.approx(192.5 + 2 * z2_range / 3, abs=0.1)
        assert result["upper"] == pytest.approx(262.5)


class TestResolvePercentMode:
    def test_percent_of_ftp(self):
        target = IntensityTarget(percent=87.8, of="ftp")
        result = resolve(target, _make_profile(), _make_zone_sets())
        assert result["value"] == pytest.approx(307.3)

    def test_percent_of_threshold_speed(self):
        target = IntensityTarget(percent=99.0, of="threshold_speed")
        result = resolve(target, _make_profile(), _make_zone_sets())
        # 0.99 * 4.0 m/s = 3.96 m/s
        assert result["value"] == pytest.approx(3.96)


class TestResolveOffsetMode:
    def test_offset_plus(self):
        target = IntensityTarget(offset="+5s/100m", of="css")
        profile = _make_profile()
        result = resolve(target, profile, _make_zone_sets())
        # CSS = 1.316 m/s → pace = 100/1.316 = 76.0s per 100m
        # +5s → 81.0s per 100m → speed = 100/81.0 = 1.2346 m/s
        assert result["value"] == pytest.approx(1.2346, abs=0.001)

    def test_offset_minus(self):
        target = IntensityTarget(offset="-3s/100m", of="css")
        profile = _make_profile()
        result = resolve(target, profile, _make_zone_sets())
        # 76.0s - 3 = 73.0s per 100m → 100/73.0 = 1.3699 m/s
        assert result["value"] == pytest.approx(1.3699, abs=0.001)


class TestResolveMissingThreshold:
    def test_missing_ftp_raises(self):
        target = IntensityTarget(percent=88.0, of="ftp")
        with pytest.raises(ValueError, match="ftp"):
            resolve(target, _make_profile(ftp=None), _make_zone_sets())


class TestThresholdPaceNormalisation:
    """CHALLENGE B: prescription models say `threshold_pace`; the threshold
    pipeline says `threshold_speed`. The resolver normalises the former so it
    lines up with the profile dict + zone_sets keys."""

    def test_of_threshold_pace_normalised_to_threshold_speed(self):
        target = IntensityTarget(percent=99.0, of="threshold_pace")
        assert target.of == "threshold_speed"
        result = resolve(target, _make_profile(), _make_zone_sets())
        assert result["value"] == pytest.approx(3.96)  # 0.99 * 4.0 m/s

    def test_threshold_pace_zone_uses_run_pace_zone_set(self):
        target = IntensityTarget(zone="Z3", of="threshold_pace")
        zone_sets = {
            ("run", "pace"): [
                {"name": "Z2", "lower": 0.78, "upper": 0.88},
                {"name": "Z3", "lower": 0.88, "upper": 0.94},
            ]
        }
        result = resolve(target, _make_profile(), zone_sets)
        # Z3 run-pace = 0.88-0.94 of threshold_speed 4.0 = 3.52 - 3.76
        assert result["lower"] == pytest.approx(3.52)
        assert result["upper"] == pytest.approx(3.76)


class TestExporterWattBand:
    """CHALLENGE B/C: the exact band a zone-mode FTP target yields for the
    exporter, with profile ftp=250 + a zone set."""

    def test_zone_z4_yields_expected_watt_band(self):
        target = IntensityTarget(zone="Z4", of="ftp")
        profile = {"ftp": 250.0}
        zone_sets = {
            ("bike", "power"): [
                {"name": "Z4", "lower": 0.90, "upper": 1.05},
            ]
        }
        result = resolve(target, profile, zone_sets)
        # Z4 = 90-105% of 250 = 225 - 262.5
        assert result["lower"] == pytest.approx(225.0)
        assert result["upper"] == pytest.approx(262.5)


class TestResolvedKind:
    """resolve() tags each band with the exporter target kind derived from `of`.
    The Garmin builder uses this so HR-referenced steps emit heart.rate.zone."""

    def test_ftp_band_kind_is_power(self):
        result = resolve(IntensityTarget(zone="Z2", of="ftp"), _make_profile(), _make_zone_sets())
        assert result["kind"] == "power"

    def test_lthr_run_band_kind_is_heart_rate(self):
        zone_sets = {("run", "heart_rate"): [{"name": "Z2", "lower": 0.85, "upper": 0.90}]}
        result = resolve(IntensityTarget(zone="Z2", of="lthr_run"), _make_profile(), zone_sets)
        assert result["kind"] == "heart_rate"

    def test_lthr_bike_band_kind_is_heart_rate(self):
        zone_sets = {("bike", "heart_rate"): [{"name": "Z3", "lower": 0.90, "upper": 0.94}]}
        result = resolve(IntensityTarget(zone="Z3", of="lthr_bike"), _make_profile(), zone_sets)
        assert result["kind"] == "heart_rate"

    def test_css_band_kind_is_speed(self):
        # css → swim/pace → speed (Garmin pace target is speed-based m/s).
        result = resolve(IntensityTarget(offset="+0s/100m", of="css"), _make_profile(), _make_zone_sets())
        assert result["kind"] == "speed"

    def test_threshold_speed_band_kind_is_speed(self):
        result = resolve(IntensityTarget(percent=99.0, of="threshold_speed"), _make_profile(), _make_zone_sets())
        assert result["kind"] == "speed"


class TestExactlyOneMode:
    def test_two_modes_raises(self):
        with pytest.raises(ValueError, match="Exactly one"):
            IntensityTarget(zone="Z2", percent=90.0, of="ftp")

    def test_no_mode_raises(self):
        with pytest.raises(ValueError, match="Exactly one"):
            IntensityTarget(of="ftp")


def test_intensity_fraction_percent_returns_percent():
    target = IntensityTarget(percent=85.0, of="ftp")
    assert intensity_fraction(target, {"ftp": 250.0}, {}) == pytest.approx(0.85)


def test_intensity_fraction_zone_returns_midpoint_fraction():
    target = IntensityTarget(zone="Z2", of="threshold_pace")  # normalises to threshold_speed
    profile = {"threshold_speed": 4.0}
    zone_sets = {("run", "pace"): [{"name": "Z2", "lower": 0.5, "upper": 0.75}]}
    # midpoint of (0.5, 0.75) = 0.625
    assert intensity_fraction(target, profile, zone_sets) == pytest.approx(0.625)


def test_intensity_fraction_open_top_zone_uses_lower():
    target = IntensityTarget(zone="Z5", of="ftp")
    profile = {"ftp": 200.0}
    zone_sets = {("bike", "power"): [{"name": "Z5", "lower": 1.2, "upper": None}]}
    assert intensity_fraction(target, profile, zone_sets) == pytest.approx(1.2)


# ── W3a: the IF of a percent or zone target needs no anchor value ─────────────


def test_intensity_fraction_percent_needs_no_anchor():
    target = IntensityTarget(percent=105.0, of="ftp")
    assert intensity_fraction(target, {}, {}) == pytest.approx(1.05)
    assert intensity_fraction(target, {"ftp": None}, {}) == pytest.approx(1.05)


def test_intensity_fraction_zone_needs_no_anchor():
    target = IntensityTarget(zone="Z2", of="threshold_pace")
    zone_sets = {("run", "pace"): [{"name": "Z2", "lower": 0.5, "upper": 0.75}]}
    assert intensity_fraction(target, {}, zone_sets) == pytest.approx(0.625)


def test_intensity_fraction_sub_zone_needs_no_anchor():
    target = IntensityTarget(zone="Z2-high", of="threshold_pace")
    zone_sets = {("run", "pace"): [{"name": "Z2", "lower": 0.6, "upper": 0.9}]}
    # the top third of (0.6, 0.9) is (0.8, 0.9); midpoint 0.85
    assert intensity_fraction(target, {}, zone_sets) == pytest.approx(0.85)
    assert intensity_fraction(target, {"threshold_speed": 4.0}, zone_sets) == pytest.approx(0.85)


def test_intensity_fraction_zone_without_a_zone_set_reads_the_defaults():
    target = IntensityTarget(zone="Threshold", of="css")
    # SWIM_PACE_DEFAULTS Threshold is (0.95, 1.02)
    assert intensity_fraction(target, {}, {}) == pytest.approx(0.985)


def test_intensity_fraction_offset_still_needs_the_anchor():
    with pytest.raises(ValueError, match="css"):
        intensity_fraction(IntensityTarget(offset="+5s/100m", of="css"), {}, {})


# ── BH-03: the open-bottom rule (the owner's OD-10) ───────────────────────────
# Every Z1, and swim Recovery, starts at 0.0, so its band's midpoint is no intensity anyone
# trains at: run-pace Z1 read 0.39 of threshold speed (10:15/km at a 4:00/km threshold) and a
# distance-mode Z1 step derived about twice its real minutes. An open-bottomed zone reads at
# the midpoint of a band as wide as the next zone up, ending at its own upper bound.


def _served(sport: str, metric: str) -> dict:
    """One served zone set in resolver form (``zones_view.to_resolver_dict``)."""
    from traen.zone_defaults import get_defaults

    return {(sport, metric): [dict(zone) for zone in get_defaults(sport, metric)]}


@pytest.mark.parametrize(
    ("of", "zone", "key", "expected"),
    [
        ("threshold_pace", "Z1", ("run", "pace"), 0.73),  # Z2 is 0.78-0.88: 0.68-0.78
        ("ftp", "Z1", ("bike", "power"), 0.45),  # Z2 is 0.55-0.75: 0.35-0.55
        ("lthr_run", "Z1", ("run", "heart_rate"), 0.825),  # Z2 is 0.85-0.90: 0.80-0.85
        ("lthr_bike", "Z1", ("bike", "heart_rate"), 0.765),  # Z2 is 0.81-0.90: 0.72-0.81
        ("css", "Recovery", ("swim", "pace"), 0.80),  # Endurance is 0.85-0.95: 0.75-0.85
    ],
)
def test_an_open_bottomed_zone_reads_at_the_open_bottom_rule(of, zone, key, expected):
    target = IntensityTarget(zone=zone, of=of)
    assert intensity_fraction(target, {}, _served(*key)) == pytest.approx(expected)
    # An unusable anchor projects no zone set: the default zones give the same reading.
    assert intensity_fraction(target, {}, {}) == pytest.approx(expected)


def test_the_open_bottom_rule_is_read_off_the_zone_table_not_a_constant():
    """The band borrows the width of the zone above, so a different table reads differently."""
    target = IntensityTarget(zone="Z1", of="ftp")

    def zone_set(z2_upper: float) -> dict:
        return {("bike", "power"): [
            {"name": "Z2", "lower": 0.6, "upper": z2_upper},  # out of order on purpose
            {"name": "Z1", "lower": 0.0, "upper": 0.6},
        ]}

    assert intensity_fraction(target, {}, zone_set(0.7)) == pytest.approx(0.55)  # 0.50-0.60
    assert intensity_fraction(target, {}, zone_set(0.9)) == pytest.approx(0.45)  # 0.30-0.60


@pytest.mark.parametrize(
    ("zone", "expected"),
    [("Z1-low", 0.68 + 0.1 / 6), ("Z1-mid", 0.73), ("Z1-high", 0.78 - 0.1 / 6)],
)
def test_a_sub_zone_of_an_open_bottomed_zone_splits_the_band_it_reads(zone, expected):
    """Run-pace Z1 reads as 0.68-0.78, so its thirds are those of that band."""
    target = IntensityTarget(zone=zone, of="threshold_pace")
    assert intensity_fraction(target, {}, _served("run", "pace")) == pytest.approx(expected)


def test_an_open_bottomed_zone_with_no_bounded_zone_above_keeps_its_own_band():
    """No zone above to borrow a width from: the band's own midpoint, as before."""
    lone = {("bike", "power"): [{"name": "Z1", "lower": 0.0, "upper": 0.55}]}
    assert intensity_fraction(IntensityTarget(zone="Z1", of="ftp"), {}, lone) == pytest.approx(0.275)


def test_the_export_band_of_an_open_bottomed_zone_is_unchanged():
    """`resolve`, what the exporters send a device, keeps the zone's whole range."""
    band = resolve(IntensityTarget(zone="Z1", of="threshold_pace"), {"threshold_speed": 4.0}, _served("run", "pace"))
    assert band["lower"] == pytest.approx(0.0)
    assert band["upper"] == pytest.approx(0.78 * 4.0)


#: Every served zone system and the `of` its fractions are of.
_SERVED_OF = {("bike", "power"): "ftp", ("bike", "heart_rate"): "lthr_bike", ("run", "heart_rate"): "lthr_run",
              ("run", "pace"): "threshold_speed", ("swim", "pace"): "css"}


def test_every_served_table_is_listed():
    from traen.intensity_domains import DOMAIN_TABLE
    from traen.zone_defaults import _DEFAULTS_MAP

    assert set(_SERVED_OF) == set(_DEFAULTS_MAP) == set(DOMAIN_TABLE)


@pytest.mark.parametrize("key", sorted(_SERVED_OF))
@pytest.mark.parametrize("threshold", [1.25, 4.0, 168.0, 250.0, 283.0])
def test_resolve_exports_every_zone_of_every_served_table_as_its_own_range(key, threshold):
    """The open-bottom rule is for reading a zone, never for what a device is sent: on every
    served table, every zone and sub-zone resolves exactly (``==``, the arithmetic of the
    resolver before the rule) to its own range, an open bottom from 0 and an open top
    unbounded."""
    of = _SERVED_OF[key]
    profile = {of: threshold}
    zones = _served(*key)
    for zone in zones[key]:
        lower = float(zone["lower"])
        upper = float(zone["upper"]) if zone["upper"] is not None else None
        bands = {"": (lower, upper)}
        if upper is not None:
            third = (upper - lower) / 3
            bands |= {"-low": (lower, lower + third), "-mid": (lower + third, lower + 2 * third),
                      "-high": (lower + 2 * third, upper)}
        for suffix, (lo, hi) in bands.items():
            got = resolve(IntensityTarget(zone=zone["name"] + suffix, of=of), profile, zones)
            assert got == {"lower": lo * threshold, "upper": hi * threshold if hi is not None else None,
                           "kind": got["kind"]}, (zone["name"] + suffix)


@pytest.mark.parametrize(
    "bounds,expected",
    [
        # A bottom zone narrower than the zone above: the band never starts below 0.
        ([(0.0, 0.30), (0.30, 1.00), (1.00, None)], 0.15),
        # Two zones, the upper one open: no width to borrow, the zone keeps its own band.
        ([(0.0, 0.80), (0.80, None)], 0.40),
    ],
)
def test_the_rpe_table_and_the_resolver_read_any_bottom_zone_by_one_rule(bounds, expected):
    """H-5: the two were two copies of the rule, equal only on the default tables. On any other
    shape the RPE reading went its own way: -0.05 (a negative fraction) for the first table,
    0.76 for the second. One function on bounds now, so both read the same."""
    from traen import rpe
    from traen.intensity_domains import DomainBand
    from traen.intensity_resolver import zone_fraction

    zones = [{"name": f"Z{i + 1}", "lower": lo, "upper": hi} for i, (lo, hi) in enumerate(bounds)]
    bands = tuple(
        DomainBand(name=z["name"], lower=z["lower"], upper=z["upper"], domain="low", label="endurance")
        for z in zones
    )
    assert zone_fraction("Z1", zones) == pytest.approx(expected)
    assert rpe._representative(bands, 0, 0) == pytest.approx(expected)


@pytest.mark.parametrize("key", sorted(_SERVED_OF))
def test_no_served_table_reaches_either_edge_of_the_open_bottom_rule(key):
    """E-S148: the rule's two edges (a zone above wider than the bottom zone, so the band would
    start below 0; no bounded zone above, so the zone keeps its own band) have no source. On every
    served table the zone above the bottom one is bounded and no wider than the bottom zone's upper
    bound, so neither is reached. This fails the day a default change makes one reachable."""
    from traen.intensity_domains import served_zones

    zones = served_zones(key)
    (bottom,) = [z for z in zones if float(z["lower"]) <= 0.0]
    above = min((z for z in zones if float(z["lower"]) >= bottom["upper"]), key=lambda z: float(z["lower"]))
    assert above["upper"] is not None, above["name"]
    assert above["upper"] - above["lower"] <= bottom["upper"], above["name"]


@pytest.mark.parametrize("key", sorted(_SERVED_OF))
def test_the_rpe_table_reads_a_zone_as_the_resolver_does_on_every_served_table(key):
    """``traen.rpe`` reads a bottom zone by the resolver's open-bottom rule
    (``open_bottom_bounds``, imported). Held together here: on every served table the two
    read the bottom zone, and every zone bounded at both ends, at the same fraction. (The
    open top is not this rule; each module keeps its own reading of it.)"""
    from traen import rpe
    from traen.intensity_domains import domain_bands, served_zones
    from traen.intensity_resolver import zone_fraction

    bands, zones = domain_bands(key), served_zones(key)
    bottom = bands[0]
    assert bottom.lower == 0.0  # every served table opens at 0
    for index, band in enumerate(bands):
        if band.upper is None:
            continue
        assert rpe._representative(bands, index, index) == pytest.approx(zone_fraction(band.name, zones)), band.name
    # The public read: an RPE-1 bout (Coggan's L1) is read in the bottom zone, at the rule.
    assert rpe.bout_rpe_fraction(1.0, key) == pytest.approx(zone_fraction(bottom.name, zones), abs=1e-4)


@pytest.mark.parametrize(
    ("of", "resolvable"),
    [("css", True), ("threshold_pace", True), ("threshold_speed", True),
     ("ftp", False), ("lthr_bike", False), ("lthr_run", False), (None, False), ("vo2", False)],
)
def test_an_offset_is_read_only_against_a_speed_anchor(of, resolvable):
    """Phase 1 review P1-04: an offset is a pace band, so only CSS or a threshold pace has
    a pace to add it to."""
    from traen.intensity_resolver import offset_resolvable

    assert offset_resolvable(of) is resolvable


def test_an_offset_on_a_power_anchor_has_no_fraction_but_the_export_is_unchanged():
    """The analysis readers refuse the nonsense (a "+5s/100m" off 250 W read as 18.5 W,
    IF 0.074); `resolve`, what the exporters send, is not touched by the review."""
    target = IntensityTarget(offset="+5s/100m", of="ftp")
    with pytest.raises(ValueError, match="pace band"):
        intensity_fraction(target, {"ftp": 250.0}, {})
    assert resolve(target, {"ftp": 250.0}, {})["value"] == pytest.approx(100 / (100 / 250 + 5))


class TestResolveStillRefusesWithoutAnAnchor:
    """W3a changes the forecast only: `resolve`, the absolute target a session's
    intensity names, still refuses a percent or zone target without a usable anchor."""

    def test_resolve_percent_without_anchor_raises(self):
        with pytest.raises(ValueError, match="ftp"):
            resolve(IntensityTarget(percent=105.0, of="ftp"), {}, _make_zone_sets())

    def test_resolve_zone_without_anchor_raises(self):
        with pytest.raises(ValueError, match="threshold_speed"):
            resolve(IntensityTarget(zone="Z2", of="threshold_pace"), {"threshold_speed": None}, _make_zone_sets())


def test_the_resolver_is_a_leaf_over_the_zone_defaults_and_the_domain_table():
    """It sits at the top of ``traen/`` beside ``intensity_domains`` and ``zone_defaults``
    because the plan's target check, the analytics, the overview and the exporters all read
    it. The ``traen`` modules it may import are ``traen.zone_defaults`` and
    ``traen.intensity_domains`` (the sub-zone suffixes' home, itself a leaf that imports only
    the zone defaults, ``schemas-at-the-bottom``): so it reads no plan, no store and no
    expected response (what a device is sent stays the authored target), and every reader
    can import it without taking a layer above along."""
    import ast
    from pathlib import Path

    import traen.intensity_resolver as resolver

    tree = ast.parse(Path(resolver.__file__).read_text(encoding="utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert not any(isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(tree))
    assert {name for name in imported if name == "traen" or name.startswith("traen.")} == {
        "traen.zone_defaults", "traen.intensity_domains",
    }
