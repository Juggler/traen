"""The zones' intensity ranks are one table, read by the server and the dashboard alike (2026-12-04).

A zone is coloured by its rank (``zone_defaults.ZONE_RANKS``): on the Profile's tables and a session's
intensity profile from the server's rank, on every other screen (an activity's time in zone, a
session's planned against done) by ``zoneTone`` in ``web/src/lib/zones.js``. Both are held to
``tests/traen/fixtures/zone_ranks.json`` (the dashboard's side in ``zones.test.js``), so a renamed or
re-ranked band fails here before a swim's VO2max is drawn in Z2's colour again.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from traen.pages.dashboard.profile import _BAND_SETS
from traen.zone_defaults import _DEFAULTS_MAP, ZONE_RANKS, zone_containing

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "zone_ranks.json"


def test_the_ranks_are_the_fixtures_and_name_every_zone_a_table_holds():
    assert ZONE_RANKS == json.loads(FIXTURE.read_text())["ranks"]
    named = {str(z["name"]) for zones in _DEFAULTS_MAP.values() for z in zones}
    assert named == set(ZONE_RANKS)
    assert {name for _, meta in _BAND_SETS.values() for name in meta} == named


@pytest.mark.parametrize(("fraction", "zone"), [
    (0.0, "Z1"), (0.549, "Z1"), (0.55, "Z2"), (0.98, "Z4"), (2.0, "Z6"), (-0.1, None),
    # A bound counts in the zone above, as time in zone counts it (E-S198); Coggan's table puts 90 % and
    # 105 % of FTP in L3 and L4, one lower.
    (0.90, "Z4"), (1.05, "Z5"),
])
def test_a_fraction_falls_in_the_highest_zone_whose_floor_it_reaches(fraction, zone):
    assert zone_containing(fraction, _DEFAULTS_MAP[("bike", "power")]) == zone
