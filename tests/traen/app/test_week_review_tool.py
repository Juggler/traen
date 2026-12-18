"""``week_review(iso_week, detail)`` — the one week read of the MCP pivot (WP1).

It absorbed ``plan_compare``: by default each day's activities by their durable
``activity_key`` and each planned session ONCE by its ``s_`` id, with a status read
against the athlete's today; ``detail=true`` lays the execution report over those
sessions and adds the week's roll-up. The commute stays operator configuration
(runbook §1.5): a standing commitment's leg is never inferred as a planned ride, and
the detail labels it on its day rather than repeating the report's unplanned list.

The plan is seeded with the clock BEFORE the week (a past session is closed to every
writer) and read on its Wednesday, so every status has one session to prove it.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest
import time_machine
from sqlalchemy import event, select, text

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_week
from traen.app import tools
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType

SUBJECT = "week-review@example.invalid"
WEEK = "2026-W28"  # Monday 6 July .. Sunday 12 July 2026
SEEDED = dt.datetime(2026, 7, 1, 12, 0, tzinfo=dt.UTC)
WEDNESDAY = dt.datetime(2026, 7, 8, 12, 0, tzinfo=dt.UTC)
RUN_KEY, LEG_KEY = "g-review-run", "g-review-leg"


#: Each sport's own vocabulary: (workout_type, the work segment's activity).
_VOCABULARY = {"run": ("easy", "run"), "bike": ("endurance", "ride"), "swim": ("aerobic_endurance", "swim")}


def _session(sid: str, day: str, sport: str, title: str, minutes: float) -> str:
    workout_type, activity = _VOCABULARY[sport]
    return f"""\
  - id: {sid}
    day: {day}
    sport: {sport}
    title: "{title}"
    purpose: steady aerobic
    prescription:
      description: steady
      general_info:
        title: "{title}"
        purpose: steady aerobic
        workout_type: {workout_type}
        estimated_duration_minutes: {minutes}
        difficulty: 3
      session_structure:
        - type: segment
          name: Steady
          intent: work
          activity: {activity}
          prescription:
            mode: time
            time_minutes: {minutes}
"""


WEEK_YAML = f'iso_week: "{WEEK}"\nsessions:\n' + "".join((
    _session("s_reviewrun1", "mon", "run", "Easy Run", 50.0),
    _session("s_reviewbik1", "tue", "bike", "Endurance Ride", 60.0),
    _session("s_reviewswm1", "wed", "swim", "Easy Swim", 40.0),
    _session("s_reviewrun2", "fri", "run", "Steady Run", 45.0),
))


def _activity(s, *, key: str, sport: SportType, started: dt.datetime, minutes: int, km: float,
              link: str | None = None, load: float = 40.0) -> str:
    act = add_activity(s, started, sport=sport, minutes=minutes, key=key, distance_km=km, load_score=load,
                       planned_session_id=link)
    return str(act.id)


@pytest.fixture
def week():
    """The four-session week, the Monday run done (sync-linked by the session's id, as the
    transform writes it), and a Tuesday bike commute leg beside the planned Tuesday ride."""
    return _seed_week()


def _seed_week(*, run_minutes: int = 48, run_load: float = 40.0) -> list[str]:
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    athlete = provision_user(SUBJECT)
    with time_machine.travel(SEEDED, tick=False), use_subject(SUBJECT):
        seed_week(WEEK_YAML, base_revision="new", reason="the week under review")
    with use_athlete(athlete), open_session() as s:
        put_commitment(s, StandingCommitment.model_validate({
            "label": "Bike commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
            "expected": {"duration_minutes": 31.0, "distance_km": 13.3, "estimated_load": 19.0},
            "load_basis": "device", "consumes_availability": False,
            "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45,
                           "distance_km_min": 10.0, "distance_km_max": 17.0},
        }))
        ids = [
            _activity(s, key=RUN_KEY, sport=SportType.RUN, started=dt.datetime(2026, 7, 6, 7, 0, tzinfo=dt.UTC),
                      minutes=run_minutes, km=8.5, link="s_reviewrun1", load=run_load),
            _activity(s, key=LEG_KEY, sport=SportType.BIKE, started=dt.datetime(2026, 7, 7, 6, 30, tzinfo=dt.UTC),
                      minutes=31, km=13.2),
        ]
    return ids


def _review(**kw) -> dict:
    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT):
        return tools.week_review(WEEK, **kw)


def test_each_planned_session_is_listed_once_by_its_durable_id_with_its_status(week):
    view = _review()

    assert [d["date"] for d in view["days"]][0] == "2026-07-06"
    assert all("planned" not in day for day in view["days"])  # never a second listing
    sessions = view["planned"]["sessions"]
    assert [(s["session_id"], s["date"], s["status"]) for s in sessions] == [
        ("s_reviewrun1", "2026-07-06", "completed"),
        ("s_reviewbik1", "2026-07-07", "missed"),
        ("s_reviewswm1", "2026-07-08", "today"),
        ("s_reviewrun2", "2026-07-10", "planned"),
    ]
    run = sessions[0]
    assert run["activity_key"] == RUN_KEY and run["title"] == "Easy Run" and run["sport"] == "run"
    assert "match_inferred" not in run  # the transform's own link, not a read-time guess
    assert all("activity_key" not in s for s in sessions[1:])
    # Counted by status: the future and today are not "missed".
    assert view["planned"]["counts"] == {"completed": 1, "missed": 1, "today": 1, "planned": 1}
    assert view["planned"]["unplanned_count"] == 1


def test_activities_carry_the_activity_key_and_their_session_never_a_transient_id(week):
    view = _review()

    (run,) = view["days"][0]["activities"]
    assert run["activity_key"] == RUN_KEY and run["session_id"] == "s_reviewrun1" and run["sport"] == "run"
    assert run["minutes"] == 48 and "unplanned" not in run
    (leg,) = view["days"][1]["activities"]
    assert leg["activity_key"] == LEG_KEY and leg["unplanned"] is True and "session_id" not in leg
    # The commute exclusion (§1.5): the leg is not inferred as the planned ride beside it.
    assert view["planned"]["sessions"][1]["status"] == "missed"
    # No handle that a transform re-mints, and no synthetic match id, anywhere.
    text = json.dumps(view)
    assert not any(result_id in text for result_id in week)
    assert f"{WEEK}:0:mon" not in text
    for retired in ('"activity_id"', '"matched_activity_id"', '"planned_session_id"', '"matched"'):
        assert retired not in text, retired
    # What the default always carried stays.
    assert {"totals", "wellness_flags", "efficiency", "execution_flags"} <= set(view)
    assert view["totals"]["session_count"] == 2


def test_each_sport_reads_planned_beside_done_in_one_row_with_its_legend(week):
    """The per-sport row (``traen.coach.week_sports``, D232): the ride's planned minutes hold the commute's
    ten legs, named; the leg done counts on the ride's row; the swim planned for today has nothing done."""
    totals = _review()["totals"]
    head, *lines = totals["by_sport"].splitlines()
    assert head.split("\t")[:4] == ["sport", "planned_min", "planned_load", "done_min"]
    rows = {cells[0]: cells[1:] for cells in (line.split("\t") for line in lines)}
    assert list(rows) == ["run", "bike", "swim"]
    assert rows["bike"][:4] == ["370 (310 commitment)", "232 (commitment 190, open 42)", "31", "40"]
    assert rows["run"][2:6] == ["48", "40", "1", "8.5"] and rows["swim"][2:4] == ["0", "0"]
    assert totals["by_sport_legend"].startswith("planned: stored sessions and commitments")
    # First in the totals, the legend beside it; the done totals per sport it holds are not repeated.
    assert list(totals)[:3] == ["by_sport", "by_sport_legend", "total_minutes"]


@pytest.fixture
def fenced_role(monkeypatch):
    """A scratch role granted what the read-only role is granted (``readonly_grants.grant_block``: every table
    but the secret and fenced ones, the plan store among them), set on every transaction of the shared engine
    for the test: the tool runs as that role reads, row-level security included."""
    from traen.db import readonly_grants
    from traen.db.session import get_engine

    name = f"wr_ro_{uuid.uuid4().hex[:10]}"
    engine = get_engine()
    monkeypatch.setattr(readonly_grants, "READONLY_ROLE", name)
    with engine.begin() as conn:
        conn.execute(text(f"CREATE ROLE {name} NOLOGIN"))
        conn.execute(text(f"GRANT {name} TO current_user WITH SET TRUE, INHERIT FALSE"))
        for statement in readonly_grants.grant_block():
            conn.execute(text(statement))

    def as_role(conn) -> None:
        conn.exec_driver_sql(f"SET LOCAL ROLE {name}")

    event.listen(engine, "begin", as_role)
    try:
        yield name
    finally:
        event.remove(engine, "begin", as_role)
        with engine.begin() as conn:
            conn.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {name}"))
            conn.execute(text(f"REVOKE ALL ON SCHEMA public FROM {name}"))
            conn.execute(text(f"DROP ROLE {name}"))


def test_on_the_read_only_role_the_planned_cells_read_not_read_and_the_review_stands(week, fenced_role):
    """The planned side reads the plan store (the commitments' closing facts), which the role is fenced from:
    asked first, its cells read "not read", never a refused query that aborts the review."""
    from traen.coach.week_sports import UNREAD

    view = _review()
    totals = view["totals"]
    rows = {cells[0]: cells[1:] for cells in (line.split("\t") for line in totals["by_sport"].splitlines()[1:])}
    assert list(rows) == ["run", "bike"]
    assert rows["run"][:6] == [UNREAD, UNREAD, "48", "40", "1", "8.5"] and rows["bike"][2:4] == ["31", "40"]
    assert UNREAD in totals["by_sport_legend"]
    # The rest of the review, read on after it in the same transaction.
    assert view["planned"]["counts"] == {"completed": 1, "missed": 1, "today": 1, "planned": 1}
    assert {"wellness_flags", "efficiency", "execution_flags"} <= set(view)


def test_a_planned_read_that_raises_in_the_database_leaves_the_review_standing(week, monkeypatch):
    from traen.coach import audit_read
    from traen.coach.week_sports import UNREAD

    def raises(session, **kwargs):
        session.execute(text("SELECT no_such_column FROM plan_sessions"))

    whole = _review()
    monkeypatch.setattr(audit_read, "build_dated_audit", raises)
    view = _review()
    run = next(line for line in view["totals"]["by_sport"].splitlines() if line.startswith("run\t"))
    assert run.split("\t")[1:3] == [UNREAD, UNREAD]
    assert view["execution_flags"] == whole["execution_flags"] and view["planned"] == whole["planned"]


def test_detail_lays_the_execution_report_over_each_session_and_adds_the_rollup(week):
    from traen.interactions.session_report_write import put_session_report
    from traen.schemas.session_report import SessionReportPatch

    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        put_session_report(s, RUN_KEY, SessionReportPatch(session_rpe=4, notes="legs fresh"), source="dashboard")
    view = _review(detail=True)

    run, ride, swim, later = view["planned"]["sessions"]
    assert run["session_id"] == "s_reviewrun1" and run["activity_key"] == RUN_KEY
    assert run["status"] == "completed" and run["provenance"] == "garmin_matched"
    deltas = {d["metric"]: d for d in run["deltas"]}
    assert deltas["duration_min"]["planned"] == 50.0 and deltas["duration_min"]["actual"] == 48.0
    assert run["purpose"] == "steady aerobic"
    # The athlete's own record of the session, beside the comparison.
    assert run["report"] == {"session_rpe": 4, "notes": "legs fresh"}
    for omitted in ("match_id", "key", "matched_activity_id", "schema_version", "weekday"):
        assert omitted not in run, omitted
    assert (ride["status"], ride["provenance"]) == ("missed", "none") and "report" not in ride
    assert (swim["status"], later["status"]) == ("today", "planned")
    assert view["planned"]["counts"] == {"completed": 1, "missed": 1, "today": 1, "planned": 1}

    rollup = view["planned"]["rollup"]
    assert rollup["duration"]["actual"] == 79.0  # every activity, the commute leg included
    assert rollup["commitment_count"] == 1
    assert "unplanned" not in view and "unplanned" not in view["planned"]
    # The commute leg is labelled on its day rather than read as extra training.
    (leg,) = view["days"][1]["activities"]
    assert leg["unplanned"] is True and leg["commitment"] == "Bike commute"
    assert "commitment" not in view["days"][0]["activities"][0]
    assert not any(result_id in json.dumps(view) for result_id in week)


def test_detail_is_the_execution_report(week):
    """The detail is the execution report's core, unchanged: the dashboard reads the same
    report the tool lays over its sessions."""
    from traen.analytics.execution import build_week_execution_report

    view = _review(detail=True)
    athlete = provision_user(SUBJECT)
    with time_machine.travel(WEDNESDAY, tick=False), use_athlete(athlete), open_session() as s:
        report = build_week_execution_report(s, WEEK, as_of=dt.date(2026, 7, 8))
        keys = dict(s.execute(
            select(ActivityResult.id, RawActivity.provider_activity_id)
            .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        ).all())
    by_session = {r.session_id: r for r in report.sessions}
    for entry in view["planned"]["sessions"]:
        r = by_session[entry["session_id"]]
        assert entry["status"] == r.status.value
        matched = keys[uuid.UUID(r.matched_activity_id)] if r.matched_activity_id else None
        assert entry.get("activity_key") == matched
    assert view["planned"]["rollup"]["per_sport_duration"]["run"]["planned"] == 95.0


@pytest.mark.parametrize(("minutes", "load", "status"), [(30, 24.0, "partial"), (48, 40.0, "completed")])
def test_a_shortened_session_reads_partial_with_or_without_detail(minutes, load, status):
    """One status per session, as every screen reads it (D297). Before, the review without
    detail read the ladder's first rung alone: a run cut to 30 of its 50 minutes read
    ``completed`` there, ``partial`` in detail and on the screens (the report). The near-miss,
    48 of 50 minutes, is done on all three."""
    from traen.analytics.execution import build_week_execution_report

    _seed_week(run_minutes=minutes, run_load=load)
    plain, detail = _review(), _review(detail=True)
    with time_machine.travel(WEDNESDAY, tick=False), use_athlete(provision_user(SUBJECT)), open_session() as s:
        report = build_week_execution_report(s, WEEK, as_of=dt.date(2026, 7, 8))
    reads = {
        "week_review": plain["planned"]["sessions"][0]["status"],
        "week_review(detail)": detail["planned"]["sessions"][0]["status"],
        "screens": next(r.status.value for r in report.sessions if r.session_id == "s_reviewrun1"),
    }
    assert reads == dict.fromkeys(reads, status)
    counts = {status: 1, "missed": 1, "today": 1, "planned": 1}
    assert plain["planned"]["counts"] == detail["planned"]["counts"] == counts


def test_each_status_is_read_on_the_athletes_calendar_not_the_servers(monkeypatch):
    """Read at Tuesday 12:00 UTC, an athlete on +14 is already into Wednesday: Tuesday's ride
    is missed and Wednesday's swim is today. The process zone is pinned to UTC and the
    athlete's zone is the stored one, so only a read on the athlete's calendar passes, in
    both modes; ``sync_status`` names the same calendar (the review's F2)."""
    import traen.timezone as tzmod
    from traen.coach.athlete import set_athlete_timezone

    monkeypatch.setattr(tzmod, "local_zone", lambda: dt.timezone.utc)
    athlete = provision_user(SUBJECT)
    with time_machine.travel(SEEDED, tick=False), use_subject(SUBJECT):
        seed_week(WEEK_YAML, base_revision="new", reason="the week under review")
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, "Pacific/Kiritimati")

    with time_machine.travel(dt.datetime(2026, 7, 7, 12, 0, tzinfo=dt.UTC), tick=False), use_subject(SUBJECT):
        views = (tools.week_review(WEEK), tools.week_review(WEEK, detail=True))
        status = tools.sync_status()

    for view in views:
        assert [(s["session_id"], s["status"]) for s in view["planned"]["sessions"]] == [
            ("s_reviewrun1", "missed"), ("s_reviewbik1", "missed"),
            ("s_reviewswm1", "today"), ("s_reviewrun2", "planned"),
        ]
        assert view["planned"]["counts"] == {"missed": 2, "today": 1, "planned": 1}
    assert (status["today"], status["iso_week"], status["timezone"]) == ("2026-07-08", WEEK, "Pacific/Kiritimati")


def test_an_unplanned_week_reads_a_note_and_no_sessions():
    provision_user(SUBJECT)
    view = _review()
    assert view["planned"]["sessions"] == [] and view["planned"]["counts"] == {}
    assert "no plan" in view["planned"]["note"]
    assert view["note"] == f"no activities recorded for week {WEEK}"
    detail = _review(detail=True)
    assert detail["planned"]["sessions"] == [] and detail["planned"]["rollup"]["commitment_count"] == 0


def test_status_on_is_the_one_ladder_both_reads_start_from():
    from traen.analytics.execution import _status_for
    from traen.analytics.week import status_on
    from traen.schemas.execution import ExecutionStatus

    today = dt.date(2026, 7, 8)
    cases = {
        (dt.date(2026, 7, 6), True): "completed",
        (dt.date(2026, 7, 10), True): "completed",
        (dt.date(2026, 7, 6), False): "missed",
        (today, False): "today",
        (dt.date(2026, 7, 10), False): "planned",
    }
    for (day, executed), status in cases.items():
        assert status_on(day, executed, today) == status
        assert _status_for(day, executed, today) is ExecutionStatus(status)
