"""``week_review``'s per-sport row (``traen.coach.week_sports``, WORKLOG D232).

Planned from the dated audit's ramp, the dose's own figures (sessions and commitments, the load with its
bases); done from every activity of the week; rehab on its own row on both sides; the time in zone through
today by ``intensity_done``'s one rule. A sport the ramp lists for its history alone has no row. A read that
does not answer (a stored session that no longer loads, a role fenced from the plan store, a read that
raises, in Python or in the database) reads its cells "not read", logged by type alone, and the rest stands.
Invented data.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import text
from structlog.testing import capture_logs

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_seed import seed_week
from traen.analytics.week import get_week_summary
from traen.coach.commitments import put_commitment
from traen.coach.dose import INTENSITY_DONE_RULE
from traen.coach.week_sports import COLUMNS, LEGEND, UNREAD, session_facts, week_sports
from traen.db.scoped import get_plan_session
from traen.enums import HrSource, SportType
from traen.memo import analytics_memo, bounded_reads
from traen.plan import items_read
from traen.plan.commitments import StandingCommitment

#: Wednesday of 2026-W48 (Monday 11-23).
TODAY = dt.date(2026, 11, 25)
WEEK = "2026-W48"
REHAB = "s_wsportreh1"


def _at(day: dt.date, hour: int = 7) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour), tzinfo=dt.UTC)


def _rows(db_session, iso_week: str = WEEK, *, today: dt.date = TODAY) -> dict[str, list[str]]:
    with analytics_memo(), bounded_reads():
        table = week_sports(db_session, get_week_summary(db_session, iso_week), today=today)
    head, *lines = table.splitlines()
    assert head.split("\t") == COLUMNS
    return {cells[0]: cells[1:] for cells in (line.split("\t") for line in lines)}


def _seed(db_session) -> None:
    """Runs on Monday, Wednesday and Friday, a rehab routine on Monday, a Tuesday commute; Monday's run
    and rehab done and linked, an unplanned strength session on Tuesday, a swim three weeks back."""
    seed_week(week_yaml(WEEK, [
        *(endurance_session(sport="run", day=day, minutes=40, workout_type="easy", sid=f"s_wsport{day}0")
          for day in ("mon", "wed", "fri")),
        strength_session(day="mon", minutes=20, workout_type="rehab", sid=REHAB),
    ]))
    put_commitment(db_session, StandingCommitment.model_validate({
        "label": "Made-up commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["tue"], "times_per_day": 1},
        "expected": {"duration_minutes": 60.0, "estimated_load": 30.0}, "load_basis": "device",
        "consumes_availability": False, "match_rule": {"duration_minutes_min": 50, "duration_minutes_max": 70},
    }))
    monday = dt.date(2026, 11, 23)
    add_activity(db_session, _at(monday), minutes=42, key="ws-run", distance_km=8.0, load_score=38.0,
                 planned_session_id="s_wsportmon0")
    add_activity(db_session, _at(monday, 18), sport=SportType.STRENGTH, minutes=20, key="ws-rehab",
                 planned_session_id=REHAB)
    add_activity(db_session, _at(monday + dt.timedelta(days=1)), sport=SportType.STRENGTH, minutes=30,
                 key="ws-gym", load_score=15.0)
    add_activity(db_session, _at(monday - dt.timedelta(days=20)), sport=SportType.SWIM, minutes=45, key="ws-swim")
    db_session.commit()


def test_each_sport_reads_planned_beside_done_with_rehab_apart_and_the_time_in_zone(db_session):
    _seed(db_session)
    rows = _rows(db_session)
    # The audit's sports first, then the done ones it does not plan; the swim done three weeks back has
    # history in the ramp and nothing this week, so no row.
    assert list(rows) == ["run", "bike", "rehab", "strength"]
    # Planned: the dose's figures, the load with its bases; the commitment's minutes named.
    assert rows["run"][:2] == ["120", "98 (pace)"]
    assert rows["bike"][:2] == ["60 (60 commitment)", "30 (commitment)"]
    assert rows["rehab"][:2] == ["20", "10 (flat)"]
    # Done: Monday's run on the run row, the rehab routine on the rehab row (its session's row, not
    # its strength sport), the unplanned strength on its own sport.
    assert rows["run"][2:6] == ["42", "38", "1", "8.0"]
    assert rows["bike"][2:6] == ["0", "0", "0", "-"]
    assert rows["rehab"][2:6] == ["20", "-", "1", "-"]
    assert rows["strength"] == ["0", "0", "30", "15", "1", "-", "-", "-"]
    # Time in zone through today, the dose's printing; strength has none.
    assert rows["run"][6] == "42 min unzoned" and rows["rehab"][6] == "-"
    # The run done for an easy plan, apart, with its counts (D245); none for rehab or strength.
    assert rows["run"][7] == "42 min unzoned, 1 session (reps 0, hr_finding 0, wrist 0)"
    assert rows["rehab"][7] == rows["bike"][7] == "-"


@pytest.mark.parametrize(("avg_hr", "said"), [(None, "strap, 20 of 42 min"), (141, None)])
def test_a_run_its_strap_measured_too_little_of_says_the_minutes(db_session, avg_hr, said):
    strap = {"measured_s": 1200 if avg_hr is None else 2400, "timer_s": 2520, "avg": 141, "max": 150,
             "speed_ratio": 1.0}
    run = add_activity(db_session, _at(dt.date(2026, 11, 23)), minutes=42, distance_km=8.0, avg_hr=avg_hr,
                       hr_source=HrSource.PAIRED_SENSOR, strap_hr=strap)
    db_session.commit()
    facts = session_facts(db_session, get_week_summary(db_session, WEEK), today=TODAY)
    assert facts.activities.get(str(run.id), {}).get("hr_sensor") == said


def test_a_week_ahead_reads_its_plan_and_nothing_done(db_session):
    _seed(db_session)
    rows = _rows(db_session, today=dt.date(2026, 11, 20))
    assert rows["run"][:2] == ["120", "98 (pace)"]
    # The week starts after today: its time in zone is not read.
    assert all(cells[6] == "-" for cells in rows.values())


def test_a_week_nothing_planned_or_done_in_says_so(db_session):
    assert week_sports(db_session, get_week_summary(db_session, WEEK), today=TODAY) == (
        "nothing planned or done this week")


def test_a_stored_session_that_no_longer_loads_leaves_the_done_side_standing(db_session):
    """The audit cannot read the week, so its planned cells say so; the activities count on their own
    sports, the linked rehab routine on strength, since its session's row is not read either."""
    _seed(db_session)
    get_plan_session(db_session, REHAB).prescription = {"description": "made-up broken prescription"}
    db_session.commit()
    rows = _rows(db_session)
    assert list(rows) == ["run", "strength"]
    assert rows["run"][:2] == [UNREAD, UNREAD]
    assert rows["strength"][:5] == [UNREAD, UNREAD, "50", "15", "2"]


SECRET = "made-up stored title"


def _raises_in_python(*args, **kwargs):
    raise ValueError(f"a stored title {SECRET}")


def _raises_in_the_database(session, **kwargs):
    session.execute(text("SELECT no_such_column FROM plan_sessions"))


@pytest.mark.parametrize("reader", [_raises_in_python, _raises_in_the_database], ids=["python", "database"])
def test_a_planned_read_that_raises_reads_not_read_logged_by_type_and_the_rest_stands(db_session, monkeypatch,
                                                                                        reader):
    """The database error is contained in a savepoint: the time in zone, read after it in the same
    transaction, still answers."""
    from traen.coach import audit_read

    _seed(db_session)
    whole = _rows(db_session)
    monkeypatch.setattr(audit_read, "build_dated_audit", reader)
    with capture_logs() as logs:
        rows = _rows(db_session)
    assert list(rows) == ["run", "rehab", "strength"]  # the commitment's ride is planned only
    assert all(cells[:2] == [UNREAD, UNREAD] for cells in rows.values())
    assert rows["run"][2:] == whole["run"][2:] and rows["strength"][2:] == whole["strength"][2:]
    (logged,) = [entry for entry in logs if entry["event"] == "week_review per-sport read failed"]
    assert logged["part"] == "planned" and logged["error_type"] in ("ValueError", "ProgrammingError")
    assert set(logged) == {"event", "log_level", "part", "error_type"} and SECRET not in repr(logs)


def test_a_time_in_zone_read_that_raises_reads_not_read_and_the_planned_side_stands(db_session, monkeypatch):
    from traen.analytics import intensity_done

    _seed(db_session)
    whole = _rows(db_session)
    monkeypatch.setattr(intensity_done, "intensity_done", _raises_in_python)
    rows = _rows(db_session)
    assert {sport: cells[6] for sport, cells in rows.items()} == dict.fromkeys(rows, UNREAD)
    assert {sport: cells[:6] for sport, cells in rows.items()} == {sport: cells[:6] for sport, cells in whole.items()}


def test_a_role_that_cannot_read_the_plan_store_reads_no_planned_side_and_logs_nothing(db_session, monkeypatch):
    """The audit's commitments read the plan store's standing facts: asked first, not refused (the read-only
    role's own run: ``test_week_review_tool``)."""
    _seed(db_session)
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    with capture_logs() as logs:
        rows = _rows(db_session)
    assert rows["run"][:6] == [UNREAD, UNREAD, "42", "38", "1", "8.0"]
    assert rows["run"][6] == "42 min unzoned"
    assert not [entry for entry in logs if entry["log_level"] == "warning"]


def test_the_legend_says_the_marker_and_the_thresholds_once_and_reuses_the_doses_zone_rule():
    assert LEGEND.count(UNREAD) == 1 and LEGEND.count("today's thresholds") == 1
    assert f"time_in_zone through today, {INTENSITY_DONE_RULE}" in LEGEND
