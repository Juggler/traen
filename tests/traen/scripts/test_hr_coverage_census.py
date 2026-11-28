"""BH-126's census: the stored runs and rides whose HR covers less than the HR load's floor, as
stored and as the next transform stores them. Read-only, and it says what a retransform moves.

Rows are planted the way the full retransform (R1) leaves them: transformed by BH-02's
observed-seconds TRIMP with no floor (``MIN_HR_COVERAGE`` patched to 0), from FIT bytes in the
census's shapes (``fit_factory``).
"""

from __future__ import annotations

import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
import time_machine
from sqlalchemy import select

from scripts.hr_coverage_census import census_for, read_only_engine
from tests.traen.activity_fixtures import add_raw
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.transformers import fit_factory as ff
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import (
    ActivityResult,
    AnchorId,
    AnchorSport,
    RawActivity,
)
from traen.db.session import open_session
from traen.enums import LoadBasis, SportType
from traen.sync.hr_coverage_census import coverage_band, longest_gap
from traen.sync.service import SyncService
from traen.timezone import use_athlete_zone
from traen.transformers import garmin
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR

NOW = dt.datetime(2026, 10, 15, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))  # the day after the shapes' day

LONG_RUN_S = 17_640
RUN_KEY, RIDE_KEY, LATE_STRAP_KEY, NO_STRAP_KEY = "21600000001", "21600000002", "21600000003", "21600000004"


@pytest.fixture(autouse=True)
def _copenhagen_midday():
    with time_machine.travel(NOW, tick=False), use_athlete_zone("Europe/Copenhagen"):
        yield


def _store(s, key: str, shape: ff.CensusFit) -> None:
    listing = {**shape.listing, "activityId": int(key)}
    SyncService(s).transform_one(add_raw(s, key=key, raw_data=listing, fit_data=shape.fit_bytes, processed=False))


@pytest.fixture()
def stored_as_r1_left_them(monkeypatch):
    """An LTHR for both sports and an FTP, no threshold pace; four sessions transformed with no floor."""
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        for sport, anchor, value, unit in ((AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 172.0, "bpm"),
                                           (AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 160.0, "bpm"),
                                           (AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W")):
            add_candidate(s, sport, anchor, value, unit, NOW.date() - dt.timedelta(days=21))
    monkeypatch.setattr(garmin, "MIN_HR_COVERAGE", 0.0)  # BH-02 alone: any share scaled to the timer
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        _store(s, RUN_KEY, ff.run_with_partial_hr(timer_s=LONG_RUN_S, hr_s=round(0.12 * LONG_RUN_S), every_s=4))
        _store(s, RIDE_KEY, ff.ride_with_strap_dropouts(timer_s=3600, dropouts=((600, 90), (1800, 150), (2700, 120))))
        _store(s, LATE_STRAP_KEY, ff.zwift_ride_with_a_late_strap(hr_s=900))
        _store(s, NO_STRAP_KEY, ff.zwift_ride_without_hr_strap())
    monkeypatch.undo()


def _stored() -> dict[str, tuple]:
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        rows = s.execute(
            select(RawActivity.provider_activity_id, ActivityResult.load_score, ActivityResult.load_basis,
                   ActivityResult.hr_load_score)
            .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
        ).all()
    return {key: (load, basis, hr_load) for key, load, basis, hr_load in rows}


def _census() -> dict:
    ro = read_only_engine(os.environ["DATABASE_URL"])  # the test database (conftest forces it)
    try:
        with ro.connect() as conn:
            assert conn.execute(sa.text("show transaction_read_only")).scalar() == "on"
        return census_for(ro, DEFAULT_ATHLETE_ID)
    finally:
        ro.dispose()


def test_the_census_lists_the_sessions_below_the_floor_as_stored_and_as_next_transformed(stored_as_r1_left_them):
    before = _stored()
    assert before[RUN_KEY][1] == LoadBasis.HR  # R1 scaled the run's eighth up to the timer

    census = _census()

    assert census["floor"] == garmin.MIN_HR_COVERAGE
    rows = {row["activity_key"]: row for row in census["rows"]}
    assert set(rows) == {RUN_KEY, LATE_STRAP_KEY}  # the ride's nine tenths stand; the strap-less ride read none

    run = rows[RUN_KEY]
    assert (run["day"], run["sport"]) == ("2026-10-14", "run")
    assert run["hr_coverage"] == pytest.approx(0.12, abs=0.001)
    assert run["timer_minutes"] == 294.0 and run["hr_minutes"] == pytest.approx(35.3, abs=0.1)
    assert run["longest_gap_minutes"] == pytest.approx(258.7, abs=0.1)  # the strap never came back
    assert (run["load_stored"], run["basis_stored"]) == (before[RUN_KEY][0], "hr")
    hours = LONG_RUN_S / 3600
    assert run["load_next"] == pytest.approx(round(hours * DURATION_FALLBACK_TSS_PER_HOUR[SportType.RUN], 1))
    assert (run["basis_next"], run["hr_load_stored"], run["hr_load_next"]) == ("duration", before[RUN_KEY][2], None)
    assert run["changes"] is True

    late = rows[LATE_STRAP_KEY]
    assert late["hr_coverage"] == 0.25
    assert late["basis_stored"] == late["basis_next"] == "power"  # the FTP scored it: HR never did
    assert late["load_stored"] == late["load_next"]
    assert late["changes"] is False

    assert census["coverage_bands"] == {"0.1-0.2": 1, "0.2-0.3": 1, "0.9-1.0": 1, "none": 1}
    assert census["changing"] == 1
    assert census["load_stored_total"] == pytest.approx(run["load_stored"] + late["load_stored"], abs=0.1)
    assert census["load_next_total"] == pytest.approx(run["load_next"] + late["load_next"], abs=0.1)
    assert census["unreadable"] == 0

    assert _stored() == before  # it reads; nothing changed


@pytest.mark.parametrize(
    ("coverage", "band"),
    [(0.0, "0.0-0.1"), (0.12, "0.1-0.2"), (0.7999, "0.7-0.8"), (0.8, "0.8-0.9"), (0.95, "0.9-1.0"), (1.0, "0.9-1.0")],
)
def test_a_coverage_falls_in_its_tenth(coverage, band):
    assert coverage_band(coverage) == band


def test_the_longest_gap_counts_seconds_without_a_reading():
    assert longest_gap([150, None, None, 0, 151, None, 152]) == 3
    assert longest_gap([150, 151]) == 0
    assert longest_gap([]) == 0


def test_a_failure_prints_the_type_and_sqlstate_never_the_text(monkeypatch, capsys):
    """libpq's message can quote the connection string with its password."""
    import scripts.hr_coverage_census as script

    class InvalidPassword(Exception):
        sqlstate = "28P01"

    def failing(*_args, **_kwargs):
        raise InvalidPassword('connection to "postgresql://claude_readonly:s3cret-pw@db/traen" failed')

    monkeypatch.setattr(sys, "argv", ["hr_coverage_census.py"])
    monkeypatch.setenv("TRAEN_CENSUS_DSN", "postgresql+psycopg://claude_readonly:s3cret-pw@db/traen")
    monkeypatch.setattr(script, "read_only_engine", failing)
    assert script.main() == 2
    out = capsys.readouterr()
    assert "s3cret-pw" not in out.out + out.err
    assert out.err.strip() == "census failed: InvalidPassword, SQLSTATE 28P01"
