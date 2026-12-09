"""Stats reads canonical statuses for the weeks it draws, and nothing it no longer shows.

No execution score, no prediction revision, no session-detail hydration, and a stored week outside
plan completion's twelve costs nothing.
"""
from __future__ import annotations

import datetime as dt

import pytest
import structlog
import time_machine
import yaml
from sqlalchemy import event, inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tests.traen.analytics.test_benchmarks_pace_and_days import _laps
from tests.traen.analytics.test_benchmarks_pace_and_days import _run as _benchmark_run
from tests.traen.analytics.test_strength_execution import _actual, _session
from tests.traen.pages.dashboard.stats_seed import COMMUTE, ride_session
from tests.traen.pages.dashboard.stats_seed import run_session as _run
from tests.traen.pages.dashboard.week_fixtures import MIXED_WEEK_YAML, day_activity, run_week
from traen.analytics import benchmarks, execution
from traen.analytics.activity_columns import HEAVY_ACTIVITY_COLUMNS
from traen.coach.commitments import put_commitment
from traen.db.models import ActivityResult
from traen.db.session import get_engine, open_session, session_scope
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.pages import dashboard as dashboard
from traen.pages.dashboard import plan_view as pv
from traen.pages.dashboard import stats_plan as sp
from traen.plan.commitments import StandingCommitment
from traen.plan.dates import iso_week_of, week_monday
from traen.schemas.execution import ExecutionStatus

TODAY = dt.date(2026, 9, 29)
NOW = dt.datetime(2026, 9, 29, 12, tzinfo=dt.UTC)
MONDAY = TODAY - dt.timedelta(days=TODAY.weekday())
W41 = 'iso_week: "2026-W41"\nsessions:' + ride_session("s_mixfuture1", "sat", "FTP Test", 57.0, "test",
                                                      protocol="ftp_20min")


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(NOW, tick=False):
        yield


def _seed_mixed(seed_coach_db):
    weeks = {}
    for offset in range(-14, 1):
        monday = MONDAY + dt.timedelta(weeks=offset)
        iso = iso_week_of(monday)
        weeks[iso] = f'iso_week: "{iso}"\nsessions:' + _run(
            f"s_mix{offset + 14:07d}", "tue", "Threshold run", 32, "threshold",
        ) + _run(f"s_miss{offset + 14:06d}", "sun", "Long run", 70, "long")
    current = yaml.safe_load(weeks["2026-W40"])
    strength = _session().model_dump(mode="json")
    current["sessions"].append(strength)
    # A real swim prescription exercises the unused manual-swim/detail path.
    swim = yaml.safe_load(MIXED_WEEK_YAML)["sessions"][0]
    swim["day"] = "wed"
    current["sessions"].append(swim)
    weeks["2026-W40"] = yaml.safe_dump(current)
    weeks["2026-W41"] = W41  # a future key session
    weeks["2024-W10"] = run_week("2024-W10", "s_archive001")
    seed_coach_db(weeks=weeks)
    engine = get_engine()
    with session_scope(engine) as db:
        put_commitment(db, StandingCommitment.model_validate(COMMUTE))
        for offset in range(-14, 1):
            monday = MONDAY + dt.timedelta(weeks=offset)
            # Mix canonical same-day matching, explicit shifted links and manual completion.
            linked = offset % 2 == 0
            run = day_activity(db, day=monday if linked else monday + dt.timedelta(days=1),
                            sid=f"s_mix{offset + 14:07d}" if linked else None,
                            minutes=32, manual=offset == -1, key=f"run{offset}")
            run.distance_km = 6.4
            run.session_intent = {"primary": "threshold"}
            run.avg_hr = 155
            commute = day_activity(db, day=monday, minutes=31, key=f"commute{offset}")
            commute.sport_type = SportType.BIKE
            commute.distance_km = 13.2
            day_activity(db, day=monday + dt.timedelta(days=2), minutes=17, key=f"extra{offset}")
        strength_act = day_activity(db, day=MONDAY, sid=strength["id"], minutes=45,
                                 manual=True, key="strength")
        strength_act.sport_type = SportType.STRENGTH
        strength_act.strength_sets = [_actual(1, status="skipped", actual_reps=None, actual_load=None)]
        day_activity(db, day=dt.date(2024, 3, 5), sid="s_archive001", minutes=32, key="archive")
    return engine


def _statuses(plan) -> dict[str, str]:
    return {s.id: s.status for week in plan.weeks for s in week.sessions}


def test_the_statuses_are_the_full_plan_builders_and_no_detail_is_built(seed_coach_db, monkeypatch):
    engine = _seed_mixed(seed_coach_db)
    with session_scope(engine) as db, analytics_memo():
        full = pv.build_plan_payload(db, as_of=TODAY, requested_weeks=[
            iso_week_of(MONDAY + dt.timedelta(weeks=offset)) for offset in range(-14, 1)])
    expected = {s.id: s.status for week in full.weeks for s in week.sessions}

    details = []
    original = pv.build_session_view

    def detail(*args, **kwargs):
        details.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(pv, "build_session_view", detail)
    with session_scope(engine) as db, analytics_memo():
        snapshot = dashboard.build_dashboard_snapshot(db, as_of=TODAY, generated_at=NOW)
        plan = sp.build_stats_plan(db, as_of=TODAY)
    assert len(snapshot.views) == 19
    assert details == []  # Stats never hydrates a session-detail presentation
    actual = _statuses(plan)
    assert actual and all(expected[sid] == status for sid, status in actual.items())
    # A set log with neither planned set done (one skipped, one never logged) makes a session
    # partial, here as on the session page.
    assert actual["s_1234567890"] == expected["s_1234567890"] == "partial"
    assert {"s_mix0000014", "s_mix0000003"} <= set(actual)  # an own-day week and an older one


def test_plan_completion_reads_the_twelve_weeks_alone(seed_coach_db):
    engine = _seed_mixed(seed_coach_db)
    with session_scope(engine) as db, analytics_memo():
        plan = sp.build_stats_plan(db, as_of=TODAY)
    isos = [w.iso_week for w in plan.weeks]
    assert isos == sorted(isos) and isos[0] == "2026-W29" and isos[-1] == "2026-W40"
    assert "2024-W10" not in isos and "2026-W41" not in isos


@pytest.mark.parametrize("archive_weeks", [0, 45])
def test_archive_growth_adds_no_report_and_no_score_is_computed(seed_coach_db, monkeypatch, archive_weeks):
    dates = [MONDAY - dt.timedelta(weeks=i) for i in range(8)]
    dates += [dt.date(2024, 1, 1) + dt.timedelta(weeks=i) for i in range(archive_weeks)]
    dates += [MONDAY + dt.timedelta(weeks=1)]
    weeks = {iso_week_of(day): run_week(iso_week_of(day), f"s_budget{i:04d}")
             for i, day in enumerate(dates)}
    seed_coach_db(weeks=weeks)
    with open_session() as db:
        for i, day in enumerate(dates[:-1]):
            day_activity(db, day=day + dt.timedelta(days=1), sid=f"s_budget{i:04d}", key=f"budget{i}")
        unmatched = day_activity(db, day=MONDAY, minutes=17, key="unmatched")
        unmatched.interval_analysis = {"sentinel": "unplanned details are unused"}
        unmatched_id = unmatched.id
    calls = []
    scored_sessions = []
    loaded = []
    queries = []
    original = sp.build_week_execution_report
    original_score = execution._duration_score

    def report(db, iso, **kwargs):
        calls.append((iso, kwargs["summary_only"], kwargs["own_day_anchors"]))
        return original(db, iso, **kwargs)

    def forbidden(*args, **kwargs):
        pytest.fail("Stats hydrated a session-detail presentation")

    def score(*args, **kwargs):
        scored_sessions.append(1)
        return original_score(*args, **kwargs)

    def revisions(*args, **kwargs):
        pytest.fail("Stats read prediction revisions, which only an execution score needs")

    def record(db, instance):
        if isinstance(instance, ActivityResult):
            loaded.append(instance)

    def query(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    monkeypatch.setattr(sp, "build_week_execution_report", report)
    monkeypatch.setattr(execution, "_duration_score", score)
    monkeypatch.setattr(execution, "session_revisions", revisions)
    for name in ("build_session_view", "build_session_summary", "build_strength_progressions", "_structure_view"):
        monkeypatch.setattr(pv, name, forbidden)
    event.listen(Session, "loaded_as_persistent", record)
    event.listen(Engine, "before_cursor_execute", query)
    try:
        with open_session() as db, analytics_memo():
            plan = sp.build_stats_plan(db, as_of=TODAY)
            assert "interval_analysis" in inspect(next(a for a in loaded if a.id == unmatched_id)).unloaded
            unused = {c.key for c in HEAVY_ACTIVITY_COLUMNS} - {"interval_analysis"}
            assert all(unused <= inspect(a).unloaded for a in loaded)
    finally:
        event.remove(Session, "loaded_as_persistent", record)
        event.remove(Engine, "before_cursor_execute", query)
    assert len(plan.weeks) == len(calls) == 8  # the archive, and next week, cost no report
    assert all(summary for _iso, summary, _anchors in calls)
    assert scored_sessions == []
    # Additional archived matches must not add one deferred JSON query per week.
    assert len([q for q in queries if "activity_results.interval_analysis" in q]) == 1
    assert len(queries) <= 24
    for iso, _summary, anchors in calls:
        assert anchors == pv.in_plan_window(week_monday(iso), iso, today=TODAY, current_week="2026-W40")


def test_an_ended_plan_keeps_its_last_weeks_own_day_anchors(seed_coach_db, monkeypatch):
    """The anchor policy is the Calendar's, whatever window Stats draws: the plan's current week
    among all it holds, an ended plan's last one included."""
    last_week = iso_week_of(MONDAY - dt.timedelta(weeks=5))
    seed_coach_db(weeks={last_week: run_week(last_week, "s_ended00001")})
    calls = []
    original = sp.build_week_execution_report

    def report(db, iso, **kwargs):
        calls.append(kwargs["own_day_anchors"])
        return original(db, iso, **kwargs)

    monkeypatch.setattr(sp, "build_week_execution_report", report)
    with open_session() as db, analytics_memo():
        sp.build_stats_plan(db, as_of=TODAY)
    assert calls == [True]


def test_a_row_takes_the_status_of_the_report_entry_with_its_session_id(seed_coach_db, monkeypatch):
    seed_coach_db(weeks={"2026-W40": run_week("2026-W40", "s_identity01")})
    with open_session() as db, analytics_memo():
        report = sp.build_week_execution_report(db, "2026-W40", as_of=TODAY, summary_only=True)
    (entry,) = report.sessions
    assert entry.session_id == "s_identity01"
    missed = report.model_copy(update={"sessions": [entry.model_copy(update={"status": ExecutionStatus.MISSED})]})
    monkeypatch.setattr(sp, "build_week_execution_report", lambda *args, **kwargs: missed)
    with open_session() as db, analytics_memo():
        plan = sp.build_stats_plan(db, as_of=TODAY)
    row = plan.weeks[0].sessions[0]
    assert (row.id, row.date, row.status) == ("s_identity01", TODAY, "missed")


def test_a_bad_week_stays_fail_soft_and_a_database_failure_surfaces(seed_coach_db, monkeypatch):
    iso = iso_week_of(MONDAY - dt.timedelta(weeks=2))
    seed_coach_db(weeks={iso: run_week(iso, "s_archive001")})

    def broken(db, iso, **kwargs):
        raise ValueError("malformed legacy week")

    monkeypatch.setattr(sp, "build_week_execution_report", broken)
    with open_session() as db, analytics_memo():
        plan = sp.build_stats_plan(db, as_of=TODAY)
    assert plan.weeks[0].sessions[0].status == "missed"

    def db_error(*args, **kwargs):
        raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(sp, "build_week_execution_report", db_error)
    with open_session() as db, analytics_memo(), pytest.raises(SQLAlchemyError):
        sp.build_stats_plan(db, as_of=TODAY)


def test_no_stored_week_is_no_plan_and_a_plan_of_other_weeks_is_an_empty_one(seed_coach_db):
    with open_session() as db, analytics_memo():
        assert sp.build_stats_plan(db, as_of=TODAY) is None
    seed_coach_db(weeks={"2024-W10": run_week("2024-W10", "s_archive001")})
    with open_session() as db, analytics_memo():
        assert sp.build_stats_plan(db, as_of=TODAY).weeks == []


def test_benchmarks_keep_split_metrics_without_loading_heavy_activity_json(seed_coach_db, monkeypatch):
    seed_coach_db()
    with open_session() as db:
        for i in range(3):
            _benchmark_run(db, NOW - dt.timedelta(days=i), minutes=32,
                           splits=_laps((240, 1000.0, "4:00"), (360, 1000.0, "6:00")))
        for row in db.scalars(select(ActivityResult)):
            for column in HEAVY_ACTIVITY_COLUMNS:
                setattr(row, column.key, {"unused": ["payload"] * 100})
    with monkeypatch.context() as patch:
        patch.setattr(benchmarks, "defer_heavy_activity_columns", lambda: [])
        with open_session() as db:
            legacy = benchmarks.get_benchmarks(db, sport="run")
    loaded = []

    def record(db, instance):
        if isinstance(instance, ActivityResult):
            loaded.append(instance)

    event.listen(Session, "loaded_as_persistent", record)
    try:
        with open_session() as db:
            actual = benchmarks.get_benchmarks(db, sport="run")
            assert actual == legacy and actual.sessions_analyzed == 3
            assert len(loaded) == 3
            assert all(set(col.key for col in HEAVY_ACTIVITY_COLUMNS) <= inspect(row).unloaded for row in loaded)
            assert all(len(row.splits) == 2 for row in loaded)
    finally:
        event.remove(Session, "loaded_as_persistent", record)


def test_a_bad_week_keeps_a_done_session_done_and_is_logged(seed_coach_db, monkeypatch):
    """The fallback reads the week's summary, so a session an activity matched still reads done, and
    the failure is logged with its type and traceback."""
    iso = iso_week_of(MONDAY - dt.timedelta(weeks=2))
    seed_coach_db(weeks={iso: run_week(iso, "s_archive001")})
    with open_session() as db:
        day_activity(db, day=week_monday(iso) + dt.timedelta(days=1), key="done")

    def broken(db, iso, **kwargs):
        raise ValueError("malformed legacy week")

    monkeypatch.setattr(sp, "build_week_execution_report", broken)
    with open_session() as db, analytics_memo(), structlog.testing.capture_logs() as logs:
        plan = sp.build_stats_plan(db, as_of=TODAY)
    assert plan.weeks[0].sessions[0].status == "completed"
    (warning,) = [e for e in logs if e["log_level"] == "warning"]
    assert warning["error_type"] == "ValueError" and isinstance(warning["exc_info"], ValueError)
