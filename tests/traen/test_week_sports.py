"""``week_review``'s per-sport row (``traen.coach.week_sports``, WORKLOG D232).

Planned from the dated audit's ramp, the dose's own figures (sessions and commitments, the load with its
bases); done from every activity of the week; rehab on its own row on both sides; the time in zone through
today by ``intensity_done``'s one rule. A sport the ramp lists for its history alone has no row, and a week
a stored session of which no longer loads reads its planned cells as not readable, the rest standing.
Invented data.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_seed import seed_week
from traen.analytics.week import get_week_summary
from traen.coach.commitments import put_commitment
from traen.coach.week_sports import COLUMNS, UNREADABLE, week_sports
from traen.db.scoped import get_plan_session
from traen.enums import SportType
from traen.memo import analytics_memo, bounded_reads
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
    assert rows["strength"] == ["0", "0", "30", "15", "1", "-", "-"]
    # Time in zone through today, the dose's printing; strength has none.
    assert rows["run"][6] == "42 min unzoned" and rows["rehab"][6] == "-"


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
    assert rows["run"][:2] == [UNREADABLE, UNREADABLE]
    assert rows["strength"][:5] == [UNREADABLE, UNREADABLE, "50", "15", "2"]
