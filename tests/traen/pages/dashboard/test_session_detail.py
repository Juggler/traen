"""Session detail enriches one match without narrowing the week that owns it."""
from __future__ import annotations

import re
from datetime import date, timedelta

import pytest
import time_machine
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session

from tests.traen.pages.dashboard.week_fixtures import NOW, SELECTED, TODAY, day_activity, mixed_week, run_week
from traen.analytics import execution
from traen.db.coach_models import PlanSession
from traen.db.models import ActivityResult
from traen.db.session import get_engine, session_scope
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.pages.dashboard import build_calendar_payload, build_session_payload, build_today_payload
from traen.pages.dashboard import plan_view as pv
from traen.plan.dates import iso_week_of


def _calendar(engine, day=TODAY):
    with session_scope(engine) as db, analytics_memo():
        return build_calendar_payload(db, as_of=day, iso_weeks=["2026-W27"])


def _detail(engine, session_id=SELECTED, day=TODAY):
    """The session page's view with its page-only list of changes taken off, so it compares with the
    Calendar's view of the same session (the changes: ``tests/traen/pages/test_session_changes.py``)."""
    with session_scope(engine) as db, analytics_memo():
        view = build_session_payload(db, session_id=session_id, as_of=day)
    if view is None:
        return None
    assert isinstance(view.changes, list)
    return view.model_copy(update={"changes": None})


@pytest.mark.parametrize(("minutes", "manual", "expected"), [
    (None, False, "missed"), (10, False, "partial"), (32, False, "completed"),
    (60, False, "modified"), (32, True, "completed"),
])
def test_detail_matches_calendar_for_complete_status_and_provenance(seed_coach_db, minutes, manual, expected):
    seed_coach_db(weeks={"2026-W27": mixed_week()})
    engine = get_engine()
    day = TODAY + timedelta(days=1)
    with session_scope(engine) as db:
        if minutes is not None:
            day_activity(db, day=TODAY - timedelta(days=1), minutes=minutes, sid=SELECTED, manual=manual)
        day_activity(db, day=TODAY, minutes=25, sid="s_detail0002", key="sibling")
    with time_machine.travel(NOW, tick=False):
        calendar = _calendar(engine, day)
        view = _detail(engine, day=day)
    expected_view = next(v for v in calendar.weeks[0].sessions if v.id == SELECTED)
    assert view == expected_view
    assert view.status == expected


def test_detail_keeps_whole_week_claims_and_finds_a_session_by_its_id_only(seed_coach_db):
    seed_coach_db(weeks={"2026-W27": mixed_week()})
    engine = get_engine()
    with session_scope(engine) as db:
        # A hole in the stored ordinals changes nothing a detail reads.
        db.scalar(select(PlanSession).where(PlanSession.id == "s_00000000ab")).ordinal = 12
        # Both Tuesday runs are plausible matches: only the canonical winner owns it.
        day_activity(db, key="unlinked")
    with time_machine.travel(NOW, tick=False):
        calendar = _calendar(engine)
        for expected in calendar.weeks[0].sessions:
            assert _detail(engine, expected.id) == expected
        # The place form a link took until 2026-11 names no session.
        session = calendar.weeks[0].sessions[4]
        slug = re.sub("[^a-z0-9]+", "-", session.title.lower()).strip("-")
        assert _detail(engine, f"2026-W27:4:{session.weekday.lower()}:{session.sport}:{slug}") is None
        assert _detail(engine, "s_missing001") is None
    runs = [v for v in calendar.weeks[0].sessions if v.sport == "run"]
    assert sum(v.activity_key == "unlinked" for v in runs) == 1


def test_a_session_carries_no_hold_or_readiness_line(seed_coach_db):
    """On the Calendar, Today and the session's detail a session carries no hold, readiness
    rule or no-step-up line (they left the payload with their display)."""
    seed_coach_db(weeks={"2026-W27": mixed_week()})
    engine = get_engine()
    with time_machine.travel(NOW, tick=False):
        calendar = _calendar(engine)
        view = _detail(engine)
        with session_scope(engine) as db, analytics_memo():
            today = build_today_payload(db, as_of=TODAY, generated_at=NOW)
    sessions = calendar.weeks[0].sessions
    assert {v.status for v in sessions} >= {"today", "planned"}  # the sessions a hold used to mark
    assert view == sessions[0]
    shown = [*sessions, view, *(v for w in today.plan.weeks for v in w.sessions)]
    assert not [v.id for v in shown if {"held", "rules", "no_step_up"} & set(v.model_dump())]


def test_only_selected_session_gets_expensive_builders_and_own_day_anchors(seed_coach_db, monkeypatch):
    seed_coach_db(weeks={"2026-W27": mixed_week()})
    engine = get_engine()
    with session_scope(engine) as db:
        day_activity(db, day=TODAY - timedelta(days=1), sid=SELECTED)
        day_activity(db, day=TODAY, sid="s_detail0002", key="sibling")
        bike = day_activity(db, day=TODAY + timedelta(days=2), sid="s_detail0003", key="bike")
        bike.sport_type = SportType.BIKE
    calls = {"report": [], "view": [], "revisions": [], "metrics": [], "zones": []}
    real_report, real_view = execution._session_report, pv.build_session_view
    real_revisions = pv.session_revisions
    real_metrics, real_zones = execution.build_threshold_dict, execution.get_current_training_zones

    def report(entry, *args, **kwargs):
        calls["report"].append(entry.id)
        return real_report(entry, *args, **kwargs)

    def view(monday, ps, *args, **kwargs):
        calls["view"].append(ps.id)
        return real_view(monday, ps, *args, **kwargs)

    def revisions(db, ids):
        ids = list(ids)
        calls["revisions"].extend(ids)
        return real_revisions(db, ids)

    def metrics(db, *, as_of):
        calls["metrics"].append(as_of)
        return real_metrics(db, as_of=as_of)

    def zones(db, *, as_of):
        calls["zones"].append(as_of)
        return real_zones(db, as_of=as_of)

    def forbidden(*args, **kwargs):
        pytest.fail("A run detail built sibling strength or whole-week presentation")

    monkeypatch.setattr(execution, "_session_report", report)
    monkeypatch.setattr(pv, "build_session_view", view)
    monkeypatch.setattr(pv, "session_revisions", revisions)
    monkeypatch.setattr(execution, "build_threshold_dict", metrics)
    monkeypatch.setattr(execution, "get_current_training_zones", zones)
    monkeypatch.setattr(pv, "build_strength_progressions", forbidden)
    monkeypatch.setattr(pv, "build_week_execution_report", forbidden)
    monkeypatch.setattr(pv, "_week_rollup", forbidden)
    with time_machine.travel(NOW, tick=False):
        result = _detail(engine, day=TODAY + timedelta(days=3))
    assert result.status == "completed"
    assert len(calls["report"]) == 1
    assert calls["view"] == calls["revisions"] == [SELECTED]
    assert calls["metrics"] == calls["zones"] == [execution.scoring_horizon(TODAY - timedelta(days=1))]


def test_detail_does_not_materialize_old_plan_and_activity_history(seed_coach_db):
    weeks = {iso_week_of(date(2024, 1, 1) + timedelta(weeks=i)):
             run_week(iso_week_of(date(2024, 1, 1) + timedelta(weeks=i)), f"s_old{i:07d}")
             for i in range(70)}
    weeks["2026-W27"] = mixed_week()
    seed_coach_db(weeks=weeks)
    engine = get_engine()
    with session_scope(engine) as db:
        for i in range(150):
            day_activity(db, day=date(2024, 1, 1) + timedelta(days=i), key=f"old{i}")
        day_activity(db, sid=SELECTED, key="selected")
    loaded, queries = [], []

    def record(session, instance):
        if isinstance(instance, (PlanSession, ActivityResult)):
            loaded.append(instance)

    def query(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    event.listen(Session, "loaded_as_persistent", record)
    event.listen(Engine, "before_cursor_execute", query)
    try:
        with time_machine.travel(NOW, tick=False):
            detail = _detail(engine)
    finally:
        event.remove(Session, "loaded_as_persistent", record)
        event.remove(Engine, "before_cursor_execute", query)
    assert detail.activity_key == "selected"
    assert {r.iso_week for r in loaded if isinstance(r, PlanSession)} == {"2026-W27"}
    assert {r.started_at.date() for r in loaded if isinstance(r, ActivityResult)} == {TODAY}
    # Fixed request budget, independent of 70 weeks / 150 unrelated activities.
    # Includes ownership resolution, canonical matching, selected evidence and anchors.
    assert len(queries) <= 30


def test_selected_detail_query_budget_against_whole_week_path(seed_coach_db, record_property):
    """Controlled baseline: the previous detail path constructed its containing week."""
    from statistics import median
    from time import perf_counter

    from traen.memo import bounded_reads
    from traen.plan.match_source import plan_sessions_for_links

    seed_coach_db(weeks={"2026-W27": mixed_week()})
    engine = get_engine()
    with session_scope(engine) as db:
        for index, (sid, sport, offset) in enumerate([
            (SELECTED, SportType.RUN, -1), ("s_detail0002", SportType.RUN, 0),
            ("s_detail0003", SportType.BIKE, 2), ("s_00000000aa", SportType.SWIM, 1),
            ("s_00000000ab", SportType.STRENGTH, 3),
        ]):
            activity = day_activity(db, day=TODAY + timedelta(days=offset), sid=sid, key=f"activity{index}")
            activity.sport_type = sport
    day = TODAY + timedelta(days=5)
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    def read_previous():
        with session_scope(engine) as db, analytics_memo(), bounded_reads():
            row = plan_sessions_for_links(db, [SELECTED])[SELECTED]
            plan = pv.build_plan_payload(db, as_of=day, requested_weeks=[row.iso_week])
            return next(view for week in plan.weeks for view in week.sessions if view.id == row.id)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        with time_machine.travel(NOW + timedelta(days=5), tick=False):
            readers = {"previous": read_previous, "selected": lambda: _detail(engine, day=day)}
            # Warm imports and both connection pools before comparing identical data.
            for read in readers.values():
                read()
            samples = {name: [] for name in readers}
            results = {}
            for iteration in range(5):
                for name in (list(readers) if iteration % 2 == 0 else list(reversed(readers))):
                    statements.clear()
                    started = perf_counter()
                    results[name] = readers[name]()
                    samples[name].append(((perf_counter() - started) * 1000, len(statements)))
            previous, selected = results["previous"], results["selected"]
            previous_ms, selected_ms = (median(s[0] for s in samples[name]) for name in readers)
            previous_count, selected_count = (samples[name][0][1] for name in readers)
            assert {s[1] for s in samples["previous"]} == {previous_count}
            assert {s[1] for s in samples["selected"]} == {selected_count}
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    assert selected == previous
    assert selected_count < previous_count
    assert selected_count <= 30
    # Durations are measurements only; SQL/build budgets, not a noisy wall clock, gate CI.
    record_property("previous_week_queries", previous_count)
    record_property("selected_detail_queries", selected_count)
    record_property("previous_week_local_median_ms", round(previous_ms, 2))
    record_property("selected_detail_local_median_ms", round(selected_ms, 2))
