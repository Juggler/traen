"""The load census (the review follow-up's item 8): `traen db load-census` reads what one athlete's
stored load rests on, on a read-only connection, and writes nothing.

The fixture is a small history on the stored columns only (``add_activity``): the three rules the
stored ``duration`` basis holds, a measured run, two device rides recording one session, an FTP a
month before them, and a run matched to a plan session with a prediction recorded before it.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.execution_week import PLAN_WEEK_YAML, link_for, write_plan_week
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.prediction_fixtures import issue_predictions
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, AnchorId, AnchorSport
from traen.db.session import open_session
from traen.enums import LoadBasis, SportType
from traen.sync.load_census import basis_key, load_census, spread

WEEK = "2026-W24"
MONDAY = dt.date(2026, 6, 8)  # 2026-W24's Monday, the plan fixture's run day
FTP_DAY = MONDAY - dt.timedelta(days=30)


def _at(day: dt.date, hour: int = 7, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=dt.UTC)


@pytest.mark.parametrize(("sport", "basis", "provider", "load", "key"), [
    (SportType.SWIM, LoadBasis.DURATION, "garmin", 50.0, "duration_swim_rule"),
    (SportType.SWIM, LoadBasis.DURATION, "manual", 50.0, "duration_swim_rule"),
    (SportType.RUN, LoadBasis.DURATION, "garmin", 51.8, "duration_device_fallback"),
    (SportType.RUN, LoadBasis.DURATION, "manual", 35.0, "duration_self_report_default"),
    (SportType.BIKE, LoadBasis.POWER, "garmin", 60.0, "power"),
    (SportType.RUN, None, "garmin", 40.0, "not_derived"),
    (SportType.RUN, LoadBasis.PACE, "garmin", None, "no_load"),
])
def test_basis_key_tells_the_three_flat_rules_apart(sport, basis, provider, load, key):
    assert basis_key(sport.value, basis, provider, load) == key


def test_spread_is_empty_below_two_values():
    assert spread([]).p50 is None
    one = spread([42.0])
    assert one.p50 == 42.0 and one.p10 is None
    many = spread(float(v) for v in range(1, 102))  # 1..101
    assert (many.p10, many.p25, many.p50, many.p75, many.p90) == (11.0, 26.0, 51.0, 76.0, 91.0)


def _seed_history(s, *, planned_session_id: str | None = None) -> None:
    add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", FTP_DAY)
    run = SportType.RUN
    for start, sport, minutes, load, basis, key, extra in (
        (_at(MONDAY), run, 60, 70.0, LoadBasis.PACE, "101",
         {"session_intent": {"primary": "threshold"}, "planned_session_id": planned_session_id}),
        (_at(MONDAY + dt.timedelta(days=1)), run, 60, 51.8, LoadBasis.DURATION, "102", {}),
        (_at(MONDAY + dt.timedelta(days=2)), run, 60, 35.0, LoadBasis.DURATION, "m-103", {"provider": "manual"}),
        (_at(MONDAY + dt.timedelta(days=3)), SportType.SWIM, 60, 50.0, LoadBasis.DURATION, "104", {}),
        # One ride on two devices: the second starts five minutes in and is the shorter.
        (_at(MONDAY + dt.timedelta(days=4)), SportType.BIKE, 60, 60.0, LoadBasis.POWER, "105", {}),
        (_at(MONDAY + dt.timedelta(days=4), minute=5), SportType.BIKE, 50, 50.0, LoadBasis.POWER, "106", {}),
    ):
        add_activity(s, start, sport=sport, minutes=minutes, load_score=load, load_basis=basis, key=key, **extra)


def test_the_census_reads_the_basis_rates_anchors_and_duplicates(tmp_path):
    with use_athlete(DEFAULT_ATHLETE_ID):
        write_plan_week(tmp_path, WEEK, PLAN_WEEK_YAML)
        link = link_for(WEEK, PLAN_WEEK_YAML, sport="run")
        issue_predictions(WEEK, {"threshold_speed": 3.5, "lthr_run": 170}, at=_at(MONDAY - dt.timedelta(days=7)))
        with open_session() as s:
            _seed_history(s, planned_session_id=link)
        with open_session() as s:
            census = load_census(s)

    assert census.activities == 6
    run_2026 = census.basis_by_year["run"]["2026"]
    assert {k: (c.n, c.load) for k, c in run_2026.items()} == {
        "pace": (1, 70.0), "duration_device_fallback": (1, 51.8), "duration_self_report_default": (1, 35.0),
    }
    assert census.basis_by_year["swim"]["2026"].keys() == {"duration_swim_rule"}
    assert census.rates["run"]["duration_device_fallback"].per_hour == 51.8
    assert census.rates["bike"]["power"].per_hour == 60.0
    assert census.rates_by_label["run"]["threshold"]["pace"].n == 1
    assert "duration_device_fallback" not in census.rates_by_label["run"].get("none", {})

    # The ride's FTP is a month old on its day, and fresh (the 42-day band, E-S16).
    ftp = census.anchors["bike"]["2026"]["ftp"]
    assert ftp.status == {"fresh": 2} and ftp.age_days.p50 == 34.0
    assert census.anchors["run"]["2026"]["threshold_speed"].status == {"absent": 3}

    # One session on two devices; the shorter one's load is what is counted twice.
    assert census.duplicates["bike"]["2026"].n == 1 and census.duplicates["bike"]["2026"].load == 50.0
    assert census.duplicates_cross_sport == 0
    (pair,) = census.duplicate_pairs
    assert pair.keys == ("105", "106") and pair.overlap == 1.0

    matched = census.planned_vs_actual["run"]["pace"]
    assert (matched.n, matched.session_missing) == (1, 0)
    assert matched.record_n == 1 and matched.record_load > 0
    assert matched.actual_load_where_record == 70.0 and matched.actual_over_record.p50 is not None
    assert "run" in census.planned_reasons


def test_the_cli_prints_one_line_per_section_and_writes_nothing():
    from traen.db.tenancy import provision_user

    athlete = provision_user("load-census@example.com")
    with use_athlete(athlete), open_session() as s:
        _seed_history(s)
        stored = sorted(s.execute(select(ActivityResult.id, ActivityResult.load_score)).all())

    result = CliRunner().invoke(app, ["db", "load-census", "--athlete", "load-census@example.com"])
    assert result.exit_code == 0, result.output
    assert "load-census@example.com" not in result.output
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert {line["athlete"] for line in lines} == {str(athlete)}
    assert [line["section"] for line in lines][:3] == ["activities", "basis_by_year", "rates"]
    by_section = {line["section"]: line["data"] for line in lines}
    assert by_section["activities"] == 6 and by_section["duplicates_cross_sport"] == 0

    with use_athlete(athlete), open_session() as s:
        assert sorted(s.execute(select(ActivityResult.id, ActivityResult.load_score)).all()) == stored


def test_an_unknown_subject_is_refused_without_echoing_it():
    result = CliRunner().invoke(app, ["db", "load-census", "--athlete", "nobody@example.com"])
    assert result.exit_code == 3 and "nobody@example.com" not in result.output
