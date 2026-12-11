"""The Stats view bands zones on the one intensity-domain table.

Before 2026-10-01 ``intensity_bands`` kept its own zone lists and called Z4 hard,
while the plan audit's ``THREE_ZONE_ROLLUP`` called it mid. A 90 % FTP sweet-spot
bout was then moderate in the planned week and hard in the dose. These tests pin
the one reading: every zone of every served zone system bands the way the audit
rolls it up, and the module keeps no zone list of its own to drift. Since session
stimulus W4a the audit's table is ``traen.intensity_domains.DOMAIN_TABLE`` and
``THREE_ZONE_ROLLUP`` is gone.
"""

from __future__ import annotations

import ast
from pathlib import Path

import traen.analytics.intensity_bands as intensity_bands
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.distribution import build_distribution_section
from traen.analytics.intensity_bands import band_for, hr_band, power_band
from traen.intensity_domains import DOMAIN_TABLE
from traen.pages.dashboard.zone_minutes import intensity_share

# Written out here rather than read from the module, so the naming is pinned too.
_BAND = {"low": "easy", "mid": "moderate", "high": "hard"}


def test_every_zone_of_every_served_zone_system_bands_as_the_audit_rolls_it_up():
    for zone_system, zones in DOMAIN_TABLE.items():
        for zone, zone_class in zones.items():
            assert band_for(zone_system, zone) == _BAND[zone_class.domain], (zone_system, zone)


def test_hr_keys_mean_the_same_on_the_bike_and_the_run():
    """``hr_band`` reads an HR key without its sport; that is only sound while
    Friel's seven HR zones carry the same domains on both."""
    assert dict(DOMAIN_TABLE[("bike", "heart_rate")]) == dict(DOMAIN_TABLE[("run", "heart_rate")])
    for zone, zone_class in DOMAIN_TABLE[("bike", "heart_rate")].items():
        assert hr_band(zone) == _BAND[zone_class.domain], zone


def test_power_keys_are_coggan_s_as_the_audit_reads_them():
    for zone, zone_class in DOMAIN_TABLE[("bike", "power")].items():
        assert power_band(zone) == _BAND[zone_class.domain], zone


def test_threshold_work_is_moderate_and_only_above_threshold_is_hard():
    assert (hr_band("Z3"), hr_band("Z4"), hr_band("Z5a")) == ("moderate", "moderate", "hard")
    assert (power_band("Z3"), power_band("Z4"), power_band("Z5")) == ("moderate", "moderate", "hard")
    assert band_for(("run", "pace"), "Z4") == "moderate"


def test_swim_pace_zones_band_by_name():
    swim = ("swim", "pace")
    assert [band_for(swim, z) for z in ("Recovery", "Endurance", "Tempo", "Threshold", "VO2max", "Sprint")] == [
        "easy", "easy", "moderate", "moderate", "hard", "hard",
    ]
    # A Friel key is not a swim zone: unrecognised, never guessed.
    assert band_for(swim, "Z3") is None


def test_an_unrecognised_key_or_system_is_none():
    assert hr_band("Z9") is None
    assert power_band("Z5a") is None  # an HR key is not a power zone
    assert band_for(("row", "power"), "Z1") is None


def test_a_sweet_spot_bout_is_moderate_in_the_plan_and_in_the_stats_view():
    """The 2026-09-29 reproduction: 30 min at 90 % FTP is Z4 in the audit, which
    rolls it up to mid, and the Stats view's time in zone must read the same minutes
    as moderate."""
    week = parse_week_text(week_yaml("2026-W40", [
        endurance_session(sport="bike", day="wed", minutes=30, workout_type="sweet_spot",
                          sid="s_sweet00001", percent=90.0),
    ]))
    section = build_distribution_section(week=week, profile={"ftp": 250.0}, zone_sets={})
    bike = next(s for s in section.sports if s.sport == "bike")
    assert {z.zone: z.minutes for z in bike.zones} == {"Z4": 30.0}
    assert (bike.low_minutes, bike.mid_minutes, bike.high_minutes) == (0.0, 30.0, 0.0)

    for band_of, basis in ((power_band, "power"), (hr_band, "hr")):
        share = intensity_share({"Z4": 30.0}, basis=basis, sessions=1, band_of=band_of)
        assert (share.easy, share.moderate, share.hard) == (0.0, 1.0, 0.0), basis


def test_an_unknown_zone_key_is_unclassified_never_hard():
    """Counting a key the band vocabulary does not know as hard would overstate the
    intensity of the window, so it is counted apart and the shares stay over the
    classified minutes."""
    share = intensity_share({"Z1": 30.0, "Zx": 30.0}, basis="hr", sessions=1, band_of=hr_band)
    assert (share.classified_minutes, share.unclassified_minutes) == (30.0, 30.0)
    assert (share.easy, share.moderate, share.hard) == (1.0, 0.0, 0.0)

def test_the_module_keeps_no_zone_list_of_its_own():
    """A zone name written into this module is a second table, and two tables drift."""
    source = Path(intensity_bands.__file__).read_text(encoding="utf-8")
    zone_names = {z for zones in DOMAIN_TABLE.values() for z in zones}
    literals = {
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert literals & zone_names == set()
