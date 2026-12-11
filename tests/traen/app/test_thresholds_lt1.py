"""``thresholds`` in the order of use, with a current LT1 named beside its zones (WORKLOG D247).

One synthetic athlete in Copenhagen: a fresh FTP and LTHR on the bike, a talk test's LT1 power with its
staged ride recorded on the test day (three laps, the declared stage's among them), a fresh threshold pace and
a talk test's LT1 pace with no recording. Read through the handler ``/mcp`` runs, on the fixtures' clock.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen import threshold_fixtures as fx
from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.lt1_stage import stage_hr
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import ActivitySplit, AnchorId, AnchorSport, CandidateSourceType, ProtocolQuality
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import HrSource, LoadBasis, SportType

SUBJECT = "thresholds-lt1@example.invalid"
TALK_DAY = fx.TODAY - dt.timedelta(days=12)
#: (lap watts, lap HR): the talk test's stages, 186 W the declared one.
STAGES = ((168, 122), (186, 131), (206, 143))


def _candidate(s, sport, anchor, value, unit, days, protocol):
    add_candidate(
        s, sport, anchor, value, unit, fx.TODAY - dt.timedelta(days=days),
        source_type=CandidateSourceType.PROTOCOL_TEST, protocol_quality=ProtocolQuality.HIGH,
        derivation_method="test fixture", evidence_ref={"declared_via": "test_fixture", "test_protocol_id": protocol},
    )


@pytest.fixture
def athlete():
    athlete = provision_user(SUBJECT)
    with time_machine.travel(fx.CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
        _candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 260.0, "W", 20, "ftp_20min")
        _candidate(s, AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 176.0, "bpm", 20, "ftp_20min")
        _candidate(s, AnchorSport.CYCLING, AnchorId.LT1_POWER, 186.0, "W", 12, "lt1_power_talk")
        _candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", 10, "threshold_pace_30min")
        _candidate(s, AnchorSport.RUNNING, AnchorId.LT1_PACE, 3.2, "m/s", 10, "lt1_pace_talk")
        ride = add_activity(
            s, dt.datetime.combine(TALK_DAY, dt.time(9, 0), tzinfo=fx.CPH), sport=SportType.BIKE, minutes=45,
            key="24000000001", distance_km=22.0, avg_power=190, avg_hr=134, hr_source=HrSource.PAIRED_SENSOR,
            load_score=40.0, load_basis=LoadBasis.POWER, intensity_ratio=0.73,
        )
        s.add_all([
            ActivitySplit(activity_result_id=ride.id, split_order=i, duration_seconds=900, stream_offset_s=900 * i,
                          split_type="lap", avg_power=watts, avg_hr=hr)
            for i, (watts, hr) in enumerate(STAGES)
        ])
        s.commit()
    return athlete


def _thresholds(**args) -> dict:
    return fx.mcp(SUBJECT, "thresholds", **args)


def _zone(view: dict, of: str) -> dict:
    (row,) = [z for z in view["zones"] if z["of"] == of]
    return row


def test_it_reads_in_the_order_of_use(athlete):
    view = _thresholds()
    keys = list(view)
    head = keys[: keys.index("anchors")]
    assert head in (["zones"], ["actions", "zones"])


def test_the_bike_zones_name_the_current_lt1_with_its_stage_hr(athlete):
    line = _zone(_thresholds(sport="bike"), "ftp")["lt1"]
    # 186 W / 260 W = 0.72 of FTP; 131 / 176 = 0.74 of LTHR.
    assert line.startswith("lt1_power 186 W (talk test ")
    assert f"talk test {TALK_DAY.isoformat()}; stage mean HR 131 bpm, 0.74 of lthr_bike)" in line
    assert " sits in Z2 " in line


def test_a_talk_test_with_no_recorded_stage_says_so(athlete):
    line = _zone(_thresholds(sport="run"), "threshold_pace")["lt1"]
    assert line.startswith("lt1_pace ")
    assert "(talk test " in line and "stage mean HR not recorded)" in line
    assert " sits in " in line


def test_an_hr_system_names_no_lt1(athlete):
    assert "lt1" not in _zone(_thresholds(sport="bike"), "lthr_bike")


def test_the_anchor_rows_carry_a_short_repeat_error(athlete):
    rows = {row["anchor_id"]: row for row in _thresholds(sport="bike")["anchors"]}
    assert rows["lt1_power"]["repeat_error"] == "unmeasured"
    assert rows["ftp"]["repeat_error"] == "unmeasured"
    assert not any("measurement" in row for row in rows.values())


def test_the_stage_is_matched_within_two_percent(athlete):
    """The declared value finds its own lap (a value rounded to the watt still does) and never the next stage."""
    with use_athlete(athlete), open_session() as s:
        assert stage_hr(s, AnchorId.LT1_POWER, 184.0, TALK_DAY, "lt1_power_talk") == 131
        assert stage_hr(s, AnchorId.LT1_POWER, 196.0, TALK_DAY, "lt1_power_talk") is None
        # A DFA-alpha1 LT1 is no stage's output; another day holds no stage.
        assert stage_hr(s, AnchorId.LT1_POWER, 186.0, TALK_DAY, "lt1_power_dfa") is None
        assert stage_hr(s, AnchorId.LT1_POWER, 186.0, TALK_DAY - dt.timedelta(days=1), "lt1_power_talk") is None
