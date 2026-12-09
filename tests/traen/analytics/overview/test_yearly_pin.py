"""``athlete_overview``'s yearly table, pinned on the ten synthetic years (``years_seed``).

The Stats Years chapter shares the table's per-year helper (``traen.analytics.period_volume``), and the
table's output must not change for it (WP24): this is its text as the overview printed it before the
helper was shared, captured on the seed and held here. Two intended changes since: ``resc`` and its legend
count a flat swim as on the yardstick, the imported years' 45-min swims (WORKLOG D146), and the columns are
named as the overview names them now, ``fx_`` for the fixed yardstick and the stored load unprefixed (D228).
"""
from __future__ import annotations

import pytest
import time_machine

from tests.traen.pages.dashboard.years_seed import CLOCK, FAR, seed_years
from traen.analytics.overview.collect import collect
from traen.analytics.overview.models import OverviewDepth
from traen.analytics.overview.prepare import prepare
from traen.analytics.overview.sections_training import yearly
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.timezone import use_athlete_zone

_LEGEND = (
    "h_per_wk = average weekly hours over the observed part of the year; active_d = days with any activity; "
    "long_bike/long_run = longest single ride/run in minutes; fx_load = fixed-yardstick load (resc = share of it "
    "on that yardstick: re-scored from measured power/speed, or a swim's flat rate; the rest kept as stored); "
    "fx_ctl_peak/fx_ctl_end = highest CTL and CTL on "
    "31 Dec (today for this year) on the fixed yardstick; load/ctl_peak = the stored load and its "
    "CTL peak, on shifting bases (section 4). bike_in_h = indoor riding (virtual km, included in bike_km); "
    "oth_h = other activity types (section 1); load, ctl, atl, tsb = as stored; fx_ = on the FIXED yardstick "
    "(section 4), for comparing years; load_run, load_bike, load_swim, load_oth and fx_run, fx_bike, fx_swim, "
    "fx_oth = the split by sport, oth = strength + other. 120 sessions from 2016-2018 are imported from the "
    "athlete's own pre-device "
    # The seed's imported strength and other sessions carry no distance (WP42, F1): 72 of the 120 do.
    "log: a duration each, a distance for 72 of them, no HR, power or streams — their load, and the CTL built "
    "on it, is an estimate from what was typed."
)
_IMPORTED = ("30.3", "11.3", "120", "", "", "", "9", "26.4", "8", "2", "40", "0.6", "12", "", "62", "981", "32%",
             "4", "3", "981", "4")
_RECORDED = ("94", "22", "291.6", "38", "", "984", "20", "62.4", "14", "", "96", "1.8", "24", "95", "55", "5136",
             "0%", "18", "14", "5136", "18")
_ROWS = (
    ("year", "h", "run_h", "run_km", "bike_h", "bike_in_h", "bike_km", "swim_h", "swim_km", "str_h", "oth_h", "n",
     "h_per_wk", "active_d", "long_bike", "long_run", "fx_load", "resc", "fx_ctl_peak", "fx_ctl_end", "load",
     "ctl_peak"),
    ("2016", *_IMPORTED), ("2017", *_IMPORTED), ("2018", *_IMPORTED),
    # The far New Year's two runs: the one on the eve in 2019, the one after midnight in 2020.
    ("2019", "94.5", "22.5", "297.6", "38", "", "984", "20", "62.4", "14", "", "97", "1.8", "25", "95", "55", "5166",
     "0%", "18", "14", "5166", "18"),
    ("2020", "94.7", "22.7", "299.6", "38", "", "984", "20", "62.4", "14", "", "97", "1.8", "25", "95", "55", "5176",
     "0%", "18", "14", "5176", "18"),
    *((str(year), *_RECORDED) for year in range(2021, 2026)),
    ("2026 YTD", "70.5", "16.5", "216", "28.5", "", "738", "15", "46.8", "10.5", "", "72", "1.8", "18", "95", "55",
     "3852", "0%", "18", "14", "3852", "18"),
)
EXPECTED = _LEGEND + "\n" + "\n".join("\t".join(row) for row in _ROWS)


@pytest.fixture
def years_athlete():
    athlete = provision_user("years@example.com")
    with use_athlete_zone(FAR), time_machine.travel(CLOCK, tick=False):
        with use_athlete(athlete), open_session() as s:
            seed_years(s)
        yield athlete


def yearly_body(athlete) -> str:
    with use_athlete(athlete), open_session() as s:
        data = collect(s)
        return yearly(data, prepare(data), OverviewDepth()).body


def test_the_yearly_table_reads_as_it_did_before_the_years_cards_shared_its_helper(years_athlete):
    assert yearly_body(years_athlete) == EXPECTED
