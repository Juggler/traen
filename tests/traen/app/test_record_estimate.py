"""An AI agent's estimate of the curve and the zones: stored, served, and never evidence (WORKLOG D318).

The write's refusals, the weekly median ``thresholds`` serves beside the latest real test, the query table's rows
and the export without the agents' words. Invented numbers only.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.training_query import snapshot
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport, CandidateSourceType, PeakEffort
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.refusal import Refused

pytestmark = pytest.mark.fail_closed

SUBJECT = "estimates@example.invalid"
#: A Wednesday on the athlete's clock.
NOW = dt.datetime(2026, 12, 9, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))
TODAY = NOW.date()
BIKE = {"5s": 800, "30s": 600, "1min": 450, "3min": 330, "5min": 300, "12min": 270, "20min": 260, "60min": 235,
        "2h": 210}
WATTS = [140, 190, 225, 262]
RUN = {"400m": "3:10/km", "800m": "3:25/km", "1km": "3:32/km", "1mile": "3:42/km", "3km": "3:58/km", "5km": "4:05/km",
       "10km": "4:16/km", "21.1km": "4:30/km", "42.2km": "4:48/km"}
PACES = ["5:40/km", "4:55/km", "4:30/km", "4:12/km"]
WORDS = "The invented Tuesday intervals and the long ride."


@pytest.fixture(autouse=True)
def _midday():
    snapshot.clear_cache()
    with time_machine.travel(NOW, tick=False), use_tool_caller("mcp"):
        yield
    snapshot.clear_cache()


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    with use_subject(SUBJECT):
        yield athlete_id


def _save(source: str = "opus-1", **sent) -> dict:
    return tools.record_estimate(**{"sport": "bike", "curve": BIKE, "zones": WATTS, "source": source,
                                    "evidence": WORDS} | sent)


def _ask(sql: str) -> list[list]:
    return tools.query_training_data(sql, 200)["rows"]


def test_a_saved_estimate_reads_back_as_a_row_per_point(athlete):
    assert _save() == {"saved": {"sport": "bike", "date": "2026-12-09", "source": "opus-1"}, "replaced": False}
    _save(sport="run", curve=RUN, zones=PACES, date=dt.date(2026, 12, 7))
    assert _ask("SELECT * FROM estimates WHERE point IN ('5s', '2h', 'Z1/Z2', '400m', 'Z4/Z5') "
                "ORDER BY date, kind, value DESC") == [
        ["2026-12-07", "run", "opus-1", "curve", "400m", 190, "s/km", WORDS],
        ["2026-12-07", "run", "opus-1", "zone", "Z1/Z2", 340, "s/km", WORDS],
        ["2026-12-07", "run", "opus-1", "zone", "Z4/Z5", 252, "s/km", WORDS],
        ["2026-12-09", "bike", "opus-1", "curve", "5s", 800, "W", WORDS],
        ["2026-12-09", "bike", "opus-1", "curve", "2h", 210, "W", WORDS],
        ["2026-12-09", "bike", "opus-1", "zone", "Z4/Z5", 262, "W", WORDS],
        ["2026-12-09", "bike", "opus-1", "zone", "Z1/Z2", 140, "W", WORDS],
    ]
    assert _ask("SELECT count(*) FROM estimates") == [[26]]


def test_the_same_agent_sport_and_date_replaces_and_another_adds(athlete):
    _save()
    with time_machine.travel(NOW + dt.timedelta(hours=1), tick=False):
        assert _save(curve=BIKE | {"20min": 262}, evidence="Other words.")["replaced"] is True
    _save("opus-2")
    _save(date=TODAY - dt.timedelta(days=7))
    assert _ask("SELECT date, source, value, evidence FROM estimates WHERE point = '20min' ORDER BY 1, 2") == [
        ["2026-12-02", "opus-1", 260, WORDS], ["2026-12-09", "opus-1", 262, "Other words."],
        ["2026-12-09", "opus-2", 260, WORDS]]


@pytest.mark.parametrize(("sent", "says"), [
    ({"curve": BIKE | {"5min": 340}}, "5min at 340 W beats 3min at 330 W"),
    ({"curve": {k: v for k, v in BIKE.items() if k != "2h"}}, "lacks 2h"),
    ({"curve": BIKE | {"40min": 245}}, "has no 40min"),
    ({"curve": BIKE | {"5s": 8000}}, "5s is 8000 W"),
    ({"curve": BIKE | {"5s": "nan"}}, "5s is nan W"),
    ({"curve": BIKE | {"5s": "4:15/km"}}, "a number of watts"),
    ({"zones": [140, 225, 190, 262]}, "Z3/Z4 at 190 W is no harder than Z2/Z3 at 225 W"),
    ({"zones": [140, 190, 190, 262]}, "Z3/Z4 at 190 W is no harder"),
    ({"zones": WATTS[:3]}, "4 limits"),
    ({"sport": "run", "curve": RUN | {"5km": "3:50/km"}, "zones": PACES}, "5km at 3:50/km beats 3km at 3:58/km"),
    ({"sport": "run", "curve": RUN | {"400m": "0:40/km"}, "zones": PACES}, "world record"),
    ({"sport": "run", "curve": RUN | {"42.2km": "4:75/km"}, "zones": PACES}, "a pace per km like '4:15/km'"),
    ({"sport": "run", "curve": RUN | {"42.2km": 4.48}, "zones": PACES}, "42.2km is 4.48"),
    ({"sport": "run", "curve": RUN, "zones": PACES[::-1]}, "easiest first"),
    ({"sport": "run", "curve": RUN, "zones": ["15:01/km", *PACES[1:]]}, "15:00/km"),
    ({"date": TODAY + dt.timedelta(days=1)}, "in the future"),
    ({"evidence": "  "}, "evidence is empty"),
])
def test_an_estimate_that_cannot_be_meant_is_refused_and_nothing_is_stored(athlete, sent, says):
    with pytest.raises(Refused, match=says.replace(".", r"\.")):
        _save(**sent)
    assert _ask("SELECT count(*) FROM estimates") == [[0]]


def test_a_longer_effort_may_equal_a_shorter_one_and_watts_may_come_as_text(athlete):
    _save(curve=BIKE | {"5min": "330 W"})
    assert _ask("SELECT value FROM estimates WHERE point IN ('3min', '5min')") == [[330], [330]]


def test_a_run_reads_back_what_the_query_table_serves(athlete):
    """An agent that moves last week's estimate a little reads it in seconds per km."""
    _save(sport="run", curve=RUN, zones=PACES)
    rows = _ask("SELECT kind, point, value FROM estimates")
    curve = {point: value for kind, point, value in rows if kind == "curve"}
    _save("opus-2", sport="run", curve=curve, zones=[value for kind, _point, value in rows if kind == "zone"])
    assert _ask("SELECT count(*) FROM estimates a JOIN estimates b USING (point, value) "
                "WHERE a.source = 'opus-1' AND b.source = 'opus-2'") == [[13]]


def test_thresholds_serves_the_median_of_the_latest_week_and_marks_it_as_an_estimate(athlete):
    assert "ai_estimates" not in tools.thresholds_state()
    _save(date=dt.date(2026, 11, 30), curve=BIKE | {"20min": 240})
    monday = dt.date(2026, 12, 7)
    _save("opus-1", date=monday, curve=BIKE | {"20min": 250})
    _save("opus-2", date=monday, curve=BIKE | {"20min": 258}, zones=[150, 190, 225, 262])
    _save("opus-3", date=monday, curve=BIKE | {"20min": 268}, zones=[120, 190, 225, 262])
    # an agent run again later in the week counts once, by its newest
    _save("opus-1", curve=BIKE | {"20min": 262})
    _save(sport="run", curve=RUN, zones=PACES)
    served = tools.thresholds_state()
    assert list(served)[-1] == "ai_estimates"
    bike = served["ai_estimates"]["bike"]
    assert bike == {
        "estimated_on": "2026-12-09", "agents": 3, "latest_test": None, "unit": "W",
        "curve": BIKE | {"20min": 262}, "zone_limits": dict(zip(("Z1/Z2", "Z2/Z3", "Z3/Z4", "Z4/Z5"), WATTS)),
    }
    assert list(bike["curve"]) == list(BIKE), "shortest first, whatever order the store keeps"
    run = served["ai_estimates"]["run"]
    assert (run["agents"], run["unit"], run["curve"]["5km"], run["zone_limits"]["Z4/Z5"]) == (1, "/km", "4:05", "4:12")
    assert list(tools.thresholds_state("run")["ai_estimates"]) == ["run"]
    assert "ai_estimates" not in tools.thresholds_state("swim")


def test_a_week_is_monday_to_sunday_and_two_agents_meet_in_the_middle(athlete):
    sunday = dt.date(2026, 12, 6)
    _save("opus-1", date=sunday - dt.timedelta(days=6), curve=BIKE | {"20min": 251})
    _save("opus-2", date=sunday, curve=BIKE | {"20min": 258})
    served = tools.thresholds_state("bike")["ai_estimates"]["bike"]
    assert (served["agents"], served["curve"]["20min"], served["estimated_on"]) == (2, 254, "2026-12-06")
    _save("opus-1", date=sunday + dt.timedelta(days=1), curve=BIKE | {"20min": 240})
    served = tools.thresholds_state("bike")["ai_estimates"]["bike"]
    assert (served["agents"], served["curve"]["20min"]) == (1, 240)


def _all_out(day: dt.date, seconds: int, watts: float, **said) -> None:
    with open_session() as s:
        ride = add_activity(s, dt.datetime.combine(day, dt.time(9), tzinfo=dt.UTC), sport=SportType.BIKE, minutes=75)
        s.add(PeakEffort(activity_result_id=ride.id, sport_type=SportType.BIKE, recorded_at=ride.started_at,
                         effort_type="power", duration_seconds=seconds, value=watts))
        s.add(SessionReport(raw_activity_id=ride.raw_activity_id, source="dashboard", **said))


def test_the_latest_real_test_is_a_test_or_a_long_all_out_effort_and_never_a_number_typed_in(athlete):
    _save()

    def tested() -> str | None:
        return tools.thresholds_state("bike")["ai_estimates"]["bike"]["latest_test"]

    tools.declare_threshold("bike", "ftp", 251, declared_date=dt.date(2026, 12, 8))
    assert tested() is None
    tools.declare_threshold("bike", "ftp", 247, protocol="ftp_20min", declared_date=dt.date(2026, 4, 14))
    assert tested() == "2026-04-14", "past its band, and still the latest test"
    with use_athlete(athlete):
        _all_out(dt.date(2026, 11, 3), 1200, 262, effort_label="hard", minutes_in_reserve=6)
        _all_out(dt.date(2026, 11, 20), 60, 480, effort_label="all_out")
        assert tested() == "2026-04-14", "minutes left, and one minute says too little of the hour"
        _all_out(dt.date(2026, 10, 6), 1200, 261, effort_label="race", minutes_in_reserve=0)
    assert tested() == "2026-10-06"


def test_the_latest_real_test_is_the_newest_whichever_the_pipeline_selects(athlete):
    """Selection ranks a lab test, and a result repeated by several efforts, before a newer test."""
    _save()
    _save(sport="run", curve=RUN, zones=PACES)
    with use_athlete(athlete), open_session() as s:
        ftp = (AnchorSport.CYCLING, AnchorId.FTP)
        add_candidate(s, *ftp, 255, "W", dt.date(2026, 10, 20), source_type=CandidateSourceType.LAB_TEST)
        add_candidate(s, *ftp, 250, "W", dt.date(2026, 12, 1))
        pace = (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE)
        add_candidate(s, *pace, 3.8, "m/s", dt.date(2026, 11, 20), supporting_efforts_count=3)
        add_candidate(s, *pace, 3.9, "m/s", dt.date(2026, 12, 3), supporting_efforts_count=1)
    served = tools.thresholds_state()
    selected = {row["anchor_id"]: row["source_date"] for row in served["anchors"] if row["source_date"]}
    assert selected == {"ftp": "2026-10-20", "threshold_pace": "2026-11-20"}
    assert {sport: view["latest_test"] for sport, view in served["ai_estimates"].items()} == {
        "bike": "2026-12-01", "run": "2026-12-03"}


def test_a_run_test_is_the_latest_real_test_of_the_run_alone(athlete):
    _save()
    _save(sport="run", curve=RUN, zones=PACES)
    tools.declare_threshold("run", "threshold_pace", "4:20/km", protocol="threshold_pace_30min",
                            declared_date=dt.date(2026, 11, 14))
    served = tools.thresholds_state()["ai_estimates"]
    assert {sport: view["latest_test"] for sport, view in served.items()} == {"bike": None, "run": "2026-11-14"}


def test_an_estimate_sets_no_zone_and_no_anchor(athlete):
    tools.declare_threshold("bike", "ftp", 247, protocol="ftp_20min", declared_date=dt.date(2026, 12, 1))
    before = tools.thresholds_state()
    _save(curve={point: watts * 1.2 for point, watts in BIKE.items()})
    after = tools.thresholds_state()
    assert after.pop("ai_estimates") and after == before


def test_the_advisors_export_keeps_the_numbers_and_leaves_out_the_agents_words(athlete):
    _save()
    with use_athlete(athlete), open_session() as s:
        exported = snapshot.current_snapshot(s, illness=False).data
    assert WORDS.encode() not in exported
    conn = sqlite3.connect(":memory:")
    conn.deserialize(exported)
    assert conn.execute("SELECT count(*), max(value) FROM estimates").fetchone() == (13, 800.0)
    assert conn.execute("SELECT count(*) FROM data_dictionary WHERE column_name = 'evidence'").fetchone() == (0,)


def test_one_athletes_estimates_are_not_anothers(athlete):
    _save()
    provision_user("other-estimates@example.invalid")
    with use_subject("other-estimates@example.invalid"):
        assert _ask("SELECT count(*) FROM estimates") == [[0]]
        assert "ai_estimates" not in tools.thresholds_state()
        assert _save()["replaced"] is False
