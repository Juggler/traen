"""Activity detail keeps scientific parity while enriching only its canonical match."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from statistics import median
from time import perf_counter

import pytest
import time_machine
import yaml
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session

from tests.traen import session_analysis_fixtures as fx
from tests.traen.pages.dashboard.week_fixtures import NOW, SELECTED, TODAY, day_activity, mixed_week, run_week
from tests.traen.prediction_fixtures import issue_predictions
from traen.analytics import execution
from traen.analytics.efficiency import internal_load
from traen.app import rest
from traen.app.server import build_app
from traen.db.coach_models import PlanSession
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, ActivityStream, PeakEffort, RawActivity
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.interactions.session_report import build_view, reports_by_raw_id
from traen.memo import analytics_memo, bounded_reads
from traen.pages.dashboard.activity_detail import build_activity_detail_payload
from traen.plan.dates import iso_week_of
from traen.schemas.streams import StreamPayload, encode_stream
from traen.timezone import athlete_day, athlete_today

CLOCK = NOW + timedelta(days=5)
KEYS = ["detail-run", "detail-second", "detail-bike", "detail-swim", "detail-strength", "detail-extra"]


def _seed(seed_coach_db, *, history=False):
    with use_athlete(DEFAULT_ATHLETE_ID):  # the suite's athlete, named: this folder runs fail-closed
        weeks = {"2026-W27": mixed_week()}
        if history:
            weeks |= {iso_week_of(date(2023, 1, 2) + timedelta(weeks=i)):
                      run_week(iso_week_of(date(2023, 1, 2) + timedelta(weeks=i)), f"s_old{i:07d}")
                      for i in range(60)}
        seed_coach_db(weeks=weeks)
        with open_session() as db:
            for index, (sid, sport, offset) in enumerate([
                (SELECTED, SportType.RUN, -1), ("s_detail0002", SportType.RUN, 0),
                ("s_detail0003", SportType.BIKE, 2), ("s_00000000aa", SportType.SWIM, 1),
                ("s_00000000ab", SportType.STRENGTH, 3), (None, SportType.RUN, 0),
            ]):
                activity = day_activity(db, day=TODAY + timedelta(days=offset), sid=sid,
                                     key=KEYS[index], manual=index in (3, 4))
                activity.sport_type = sport
                db.add(SessionReport(raw_activity_id=activity.raw_activity_id, session_rpe=6,
                                     feel=4, notes="Athlete's account", carbs_g=32,
                                     source="dashboard", updated_by="athlete"))
                if index == 2:
                    db.add(ActivityStream(activity_result_id=activity.id, step_s=5, start_ts=activity.started_at,
                                          payload=encode_stream(StreamPayload(step_s=5, channels={
                                              "power": [250.0] * 384, "hr": [140.0] * 384}))))
                    db.add(PeakEffort(activity_result_id=activity.id, sport_type=sport, effort_type="power",
                                      duration_seconds=300, value=250.0, recorded_at=activity.started_at))
            if history:
                for index in range(150):
                    activity = day_activity(db, day=date(2023, 1, 2) + timedelta(days=index), key=f"old-{index}")
                    db.add(SessionReport(raw_activity_id=activity.raw_activity_id, session_rpe=4,
                                         notes="Unrelated old report", source="dashboard"))


def _detail(key, athlete_id):
    """The route's JSON body: the route serves its page as a rendered response."""
    return json.loads(rest.activity_detail(key, athlete_id).body)


def _reference(key, athlete_id=DEFAULT_ATHLETE_ID):
    """The previous route: history memo + complete-week report, then one payload."""
    with use_athlete(athlete_id), analytics_memo(), open_session() as db:
        activity = db.scalars(select(ActivityResult).join(RawActivity).where(
            RawActivity.provider_activity_id == key)).one()
        stream = db.scalars(select(ActivityStream).where(
            ActivityStream.activity_result_id == activity.id)).one_or_none()
        peaks = list(db.scalars(select(PeakEffort).where(PeakEffort.activity_result_id == activity.id)))
        stored = reports_by_raw_id(db, [activity.raw_activity_id]).get(activity.raw_activity_id)
        raw = db.get(RawActivity, activity.raw_activity_id)
        week = execution.build_week_execution_report(db, iso_week_of(athlete_day(activity.started_at)),
                                                     as_of=athlete_today(), analyst_reads=False)
        report = next((row for row in week.sessions if row.matched_activity_id == str(activity.id)), None)
        return build_activity_detail_payload(
            activity, key=key, stream_row=stream, peaks=peaks, report=report,
            session_report=build_view(db, raw, stored) if stored else None,
            internal_load=internal_load(activity, stored), raw_row=raw,
        ).model_dump(mode="json")


@pytest.mark.parametrize("key", KEYS)
def test_activity_payload_matches_previous_route_for_mixed_sports_and_manual(seed_coach_db, key):
    _seed(seed_coach_db)
    with time_machine.travel(CLOCK, tick=False):
        expected = _reference(key)
        actual = _detail(key, DEFAULT_ATHLETE_ID)
    assert actual == expected
    assert actual["session_report"]["notes"] == "Athlete's account"
    assert actual["internal_load"]["session_rpe_load"] == 6 * 32
    if key == "detail-bike":
        assert actual["streams"] and actual["peaks"]
    if key == "detail-extra":
        assert actual["linkage"] is None and actual["execution"] is None
    else:
        assert actual["linkage"] is not None


def test_one_activity_enriches_only_its_selected_match(seed_coach_db, monkeypatch):
    _seed(seed_coach_db)
    calls = {"reports": [], "revisions": [], "days": []}
    real_report, real_revisions = execution._session_report, execution.session_revisions
    real_metrics = execution.build_threshold_dict

    def report(entry, *args, **kwargs):
        calls["reports"].append(entry.id)
        return real_report(entry, *args, **kwargs)

    def revisions(db, ids):
        ids = list(ids)
        calls["revisions"].extend(ids)
        return real_revisions(db, ids)

    def metrics(db, *, as_of):
        calls["days"].append(as_of)
        return real_metrics(db, as_of=as_of)

    monkeypatch.setattr(execution, "_session_report", report)
    monkeypatch.setattr(execution, "session_revisions", revisions)
    monkeypatch.setattr(execution, "build_threshold_dict", metrics)
    with time_machine.travel(CLOCK, tick=False):
        result = _detail("detail-bike", DEFAULT_ATHLETE_ID)
    assert result["linkage"] is not None
    assert len(calls["reports"]) == 1
    assert calls["revisions"] == ["s_detail0003"]
    assert calls["days"] == [execution.scoring_horizon(TODAY + timedelta(days=2))]  # scored as on its own day


def test_unplanned_activity_does_not_enrich_siblings_or_resolve_thresholds(seed_coach_db, monkeypatch):
    _seed(seed_coach_db)

    def forbidden(*args, **kwargs):
        pytest.fail("Unplanned activity performed session enrichment")

    monkeypatch.setattr(execution, "_session_execution_reports", forbidden)
    monkeypatch.setattr(execution, "build_threshold_dict", forbidden)
    monkeypatch.setattr(execution, "session_revisions", forbidden)
    with time_machine.travel(CLOCK, tick=False):
        result = _detail("detail-extra", DEFAULT_ATHLETE_ID)
    assert result["linkage"] is None and result["execution"] is None


def test_inferred_competing_match_keeps_canonical_first_claim(seed_coach_db):
    with use_athlete(DEFAULT_ATHLETE_ID):
        seed_coach_db(weeks={"2026-W27": mixed_week()})
        with open_session() as db:
            day_activity(db, key="unlinked")
    with time_machine.travel(CLOCK, tick=False):
        expected = _reference("unlinked")
        actual = _detail("unlinked", DEFAULT_ATHLETE_ID)
    assert actual == expected and actual["linkage"] is not None


def test_old_activity_keeps_own_day_retest_targets_and_prediction():
    from sqlalchemy import update

    from traen.db.models import AnchorId, AnchorSport

    athlete = fx.seed_five_by_five()
    with use_athlete(athlete):
        issued = issue_predictions(fx.ISO_WEEK, {"ftp": fx.FTP}, at=datetime(2026, 7, 8, 12, tzinfo=UTC))
        issue_predictions(fx.ISO_WEEK, {"ftp": 300.0}, at=datetime(2026, 7, 23, 12, tzinfo=UTC))
    assert issued[fx.PLANNED_SESSION_ID]["status"] == "predicted"
    with use_athlete(athlete), open_session() as db:
        db.execute(update(ActivityResult).where(ActivityResult.planned_session_id == fx.PLANNED_SESSION_ID).values(
            interval_analysis=fx.five_by_five_interval_analysis(rep_w=270.0, dip=False)))
        fx.anchor_candidate(db, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=300.0, unit="W",
                            day=date(2026, 7, 23))
    with time_machine.travel(datetime(2026, 10, 23, 12, tzinfo=UTC), tick=False):
        expected = _reference(fx.KEY, athlete)
        actual = _detail(fx.KEY, athlete)
        with use_athlete(athlete), analytics_memo(), bounded_reads(), open_session() as db:
            activity = db.scalars(select(ActivityResult).where(
                ActivityResult.planned_session_id == fx.PLANNED_SESSION_ID)).one()
            report = execution.build_activity_execution_report(db, activity, as_of=athlete_today())
            assert report.prediction.status == "predicted"
            assert report.prediction.ref == f"s:{fx.PLANNED_SESSION_ID}@2"
            load = next(delta for delta in report.deltas if delta.metric == "load")
            assert load.planned == round(issued[fx.PLANNED_SESSION_ID]["load"]["tss"], 1)
    assert actual == expected
    assert [bout["outcome"] for bout in actual["execution"]["bouts"]] == ["over"] * 5


def test_activity_uses_athlete_local_week_at_utc_monday_boundary(seed_coach_db):
    from traen.coach.athlete import set_athlete_timezone

    week = yaml.safe_load(mixed_week())
    week["sessions"][0]["day"] = "sun"
    with use_athlete(DEFAULT_ATHLETE_ID):
        seed_coach_db(weeks={"2026-W27": yaml.safe_dump(week)})
        with open_session() as db:
            set_athlete_timezone(db, "America/Los_Angeles")
            activity = day_activity(db, day=date(2026, 7, 5), sid=SELECTED, key="sunday")
            activity.started_at = datetime(2026, 7, 6, 6, 30, tzinfo=UTC)
    with time_machine.travel(datetime(2026, 7, 7, 12, tzinfo=UTC), tick=False):
        actual = _detail("sunday", DEFAULT_ATHLETE_ID)
        assert actual == _reference("sunday")
    assert actual["date"] == "2026-07-05" and actual["linkage"] is not None


def test_activity_detail_is_athlete_scoped(seed_coach_db):
    _seed(seed_coach_db)
    other = provision_user("other-activity@example.test")
    with pytest.raises(HTTPException) as failure:
        _detail("detail-bike", other)
    assert failure.value.status_code == 404


def test_activity_query_and_materialization_budget_with_long_history(seed_coach_db, record_property):
    _seed(seed_coach_db, history=True)
    statements, loaded = [], []

    def query(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    def load(session, instance):
        if isinstance(instance, (PlanSession, ActivityResult, SessionReport)):
            loaded.append(instance)

    event.listen(Engine, "before_cursor_execute", query)
    event.listen(Session, "loaded_as_persistent", load)
    try:
        with time_machine.travel(CLOCK, tick=False):
            readers = {"previous": lambda: _reference("detail-bike"),
                       "selected": lambda: _detail("detail-bike", DEFAULT_ATHLETE_ID)}
            for read in readers.values():
                read()
            samples, results, selected_rows = {name: [] for name in readers}, {}, []
            for iteration in range(5):
                for name in (list(readers) if iteration % 2 == 0 else list(reversed(readers))):
                    statements.clear()
                    loaded.clear()
                    started = perf_counter()
                    results[name] = readers[name]()
                    samples[name].append(((perf_counter() - started) * 1000, len(statements)))
                    if name == "selected":
                        selected_rows = list(loaded)
    finally:
        event.remove(Engine, "before_cursor_execute", query)
        event.remove(Session, "loaded_as_persistent", load)
    assert results["selected"] == results["previous"]
    previous_count, selected_count = (samples[name][0][1] for name in readers)
    assert selected_count < previous_count
    assert selected_count <= 25
    assert {row.iso_week for row in selected_rows if isinstance(row, PlanSession)} == {"2026-W27"}
    assert all(row.started_at.year == 2026 for row in selected_rows if isinstance(row, ActivityResult))
    assert len([row for row in selected_rows if isinstance(row, SessionReport)]) == 1
    for name, measures in samples.items():
        assert len({count for _, count in measures}) == 1
        record_property(f"{name}_activity_queries", measures[0][1])
        record_property(f"{name}_activity_local_median_ms", round(median(ms for ms, _ in measures), 2))


def test_http_detail_preserves_the_athletes_report(monkeypatch):
    subject, key = "dev@example.com", "9911223344"
    athlete = provision_user(subject)
    monkeypatch.setenv("DEV_SUBJECT", subject)
    with use_athlete(athlete), open_session() as db:
        raw = RawActivity(provider="garmin", provider_activity_id=key, raw_data={"activityId": key},
                          generated_by="sync", processed=True)
        db.add(raw)
        db.flush()
        db.add(ActivityResult(raw_activity_id=raw.id, sport_type=SportType.RUN,
                              started_at=datetime(2026, 7, 9, 9, 0, tzinfo=UTC), duration_minutes=95,
                              distance_km=21.1, avg_hr=152, load_score=140.0, generated_by="sync",
                              data_tier="full"))
    with time_machine.travel(fx.CLOCK, tick=False):
        with TestClient(build_app()) as client:
            saved = client.put(f"/api/activities/{key}/report", json={"session_rpe": 8, "notes": "hot"})
            assert saved.status_code == 200
            response = client.get(f"/api/activity/{key}")
        assert response.status_code == 200
        assert response.json() == _reference(key, athlete)
    payload = response.json()
    assert payload["session_report"]["notes"] == "hot"
    assert payload["internal_load"]["session_rpe_load"] == 8 * 95
    assert "activity_build;dur=" in response.headers["server-timing"]
